"""Advisory resource accounting, backed only by temporary databases."""
import os
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS), str(TOOLS / "console")]
from fleetcore import resources as res  # noqa: E402

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)


def meters(day="2026-12-19", used=80):
    stamp = day + " 06:00 UTC"
    actions = dict(generated_at=stamp, billing=dict(scope="account", fetched_at=day,
                   this_month=day[:7], minutes_this_month=used), window_days=14,
                   totals=dict(total_min=1.5, truncated=True), minutes_basis="job-minutes")
    registry = dict(generated_at=stamp, trends=dict(actions_minutes=dict(
        source="billing", billed_this_month=used, budget_monthly=100)))
    ai = dict(generated=stamp, window_days=14, totals=dict(ci_cost_usd=1.23, ci_estimated_usd=2),
              by_repo=[dict(repo="a", input_tokens=21), dict(repo="b", input_tokens=9)])
    nodes = dict(generated_at=stamp, nodes=[dict(name="one", enabled=True, probed=True, status="up",
                 reachable=True, capacity=dict(mem_available=64, disk_free=0))])
    return actions, registry, ai, nodes


class Resources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "resource-ledger.sqlite3"

    def capture(self, *args):
        return res.record(self.db, res.readings(*meters(*args), now=NOW))

    def test_units_scope_and_netting(self):
        d = self.capture()
        rows = {r["resource"]: r for r in d["resources"]}
        self.assertEqual(len(d["master"]), len(rows))
        self.assertEqual(rows["ai.input_tokens"]["value"], 30)
        self.assertIsNone(rows["ai.output_tokens"]["value"])
        self.assertEqual(rows["actions.jobs"]["value"], 90)
        self.assertEqual(rows["actions.jobs"]["quality"], "partial")
        self.assertEqual(rows["ai.ci_cost_usd"]["value"], 123)
        self.assertIsNone(rows["ai.ci_estimated_usd"]["supply"])
        plan = res.preview(rows["actions.billed"], 9, 5)
        self.assertEqual((plan["feasible"], plan["remaining"]), (4, 5))
        self.assertTrue(plan["stale"])
        self.assertEqual(res.preview(rows["ai.input_tokens"], 8, 10)["status"], "unknown")
        self.assertEqual(res.preview(rows["ai.input_tokens"], 8, 10, 70)["feasible"], 4)
        self.assertEqual(res.preview(rows["node.one.mem_available"], 10, 8)["feasible"], 8)
        self.assertEqual(res.preview(rows["node.one.disk_free"], 1, 8)["status"], "deferred")

    def test_conflict_corrections_and_rollover(self):
        self.capture("2026-11-30", 90)
        self.capture()
        self.assertEqual(self.capture("2026-12-19", 99)["resources"][0]["quality"], "conflict")
        d = self.capture("2026-12-20", 79)
        self.assertEqual([e["delta"] for e in d["entries"] if e["resource"] == "actions.billed"],
                         [-1, None, None])
        self.assertEqual(self.capture()["resources"][0]["quality"], "conflict")
        self.assertTrue(all(e["delta"] is None for e in d["entries"] if e["resource"] != "actions.billed"))

    def test_concurrent_replay(self):
        with ThreadPoolExecutor(4) as workers:
            docs = list(workers.map(lambda _: self.capture(), range(8)))
        self.assertTrue(all(d == docs[0] for d in docs))
        self.assertEqual(len(docs[0]["entries"]), 7)

    def test_rollback(self):
        self.capture()
        rows = res.readings(*meters("2026-12-20"), now=NOW)
        rows[-1]["unit"] = "minutes"
        with self.assertRaises(ValueError):
            res.record(self.db, rows)
        self.assertEqual(len(self.capture()["entries"]), 7)

    def test_untrusted_or_missing_measurements(self):
        a, r, ai, n = meters()
        a["billing"]["this_month"] = "2026-11"
        n["nodes"][0]["reachable"] = False
        ai["by_repo"] *= 2
        for i in (0, 2, -1, -2):
            self.assertIsNone(res.readings(a, r, ai, n, NOW)[i]["value"])
        a, r, ai, n = meters()
        r["trends"]["actions_minutes"]["source"] = "proxy"
        self.assertIsNone(res.readings(a, r, ai, n, NOW)[0]["supply"])
        self.assertTrue(all(row["value"] is None for row in res.readings(None, None, None, None)))
        self.assertTrue(all(row["value"] is None for row in res.readings(*meters("2027-01-01"), now=NOW)))

    def test_console(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("requires Console dependencies")
        import app
        a, r, ai, nodes = meters()
        docs = dict(actions_usage=a, harness_registry=r, ai_usage=ai)
        with (patch.dict(os.environ, DASH_CONSOLE_STATE=str(self.db.parent), DASH_CONSOLE_TOKEN="fixture"),
              patch.object(app.core, "load_yaml", side_effect=lambda path: docs[path.stem]),
              patch.object(app.core, "_NODES", {"doc": nodes}),
              patch.object(app.core, "nodes_doc") as probe, patch.object(app.core, "work_board") as work):
            client = TestClient(app.app, base_url="http://127.0.0.1:4001")
            record, replay = "/api/capacity/record", "/api/capacity/replay"
            for path in (record, replay):
                self.assertEqual(client.post(path, json={}).status_code, 401)
            client.headers["Authorization"] = "Bearer fixture"
            self.assertEqual(client.post(record, json={"apply": True}).status_code, 422)
            self.assertFalse(self.db.exists())
            d = client.post(record, json={}).json()
            req = dict(entry=d["resources"][0]["entry"], perJob=5, quantity=9)
            for bad in (dict(req, apply=True), dict(req, allowance=4000), dict(req, perJob=False)):
                self.assertEqual(client.post(replay, json=bad).status_code, 422)
            self.assertEqual(client.post(replay, json=req).json()["feasible"], 4)
            probe.assert_not_called()
            work.assert_not_called()
            with sqlite3.connect(self.db) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 7)


if __name__ == "__main__":
    unittest.main()
