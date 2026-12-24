#!/usr/bin/env python3
"""Tests for tools/jev/value/ — what each loop achieved and what one accepted result cost: a clean-up's closes
are undecided, estimated spend never reads as measured, a shared item is counted once in the totals, an unknown
is never zero, periods come from the spend record's own history and stop at a gap, an old record says so, and
nothing here can reach a model or the network.

    python3 tools/test_jev_value.py
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))

from tools.fleetcore import learn, yamlio  # noqa: E402
from tools.jev.value import evaluate as V  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
FLEET = {"hub": {"repo": "o/hub", "owners": ["o"]}, "harness": {"sources": {"ai-usage": {"slo_days": 3}}}, "learning": {
    "mode": "shadow", "window_days": 90, "horizon_days": 14, "working_labels": ["agent:ready"], "loops": {
        "scout": {"kind": "issue", "labels": ["ai-scout"], "workflow": "scout.yml"},
        "pipeline": {"kind": "issue", "any_labels": ["agent:done"], "workflow": "pipeline.yml"},
        "fix": {"kind": "pr", "labels": ["doctor"]}}}}


def row(workflow, runs, cost, est=0.0, idle=0):
    return {"workflow": workflow, "runs": runs, "cost_usd": cost, "est_cost_usd": est, "no_spend_runs": idle}


def snapshot(generated, *rows):
    return json.dumps({"generated": generated, "window_days": 14, "by_workflow": list(rows)}, ensure_ascii=False)


def item(number, day, label, state="closed", reason="completed", closed=None, pr=False):
    """Filed on 2026-12-<day>; `closed` is a time that day-and-later, as hours after noon on 12-19."""
    at = (dt.datetime(2026, 12, 19, 12, tzinfo=UTC) + dt.timedelta(hours=closed or 0)).isoformat() if state == "closed" else None
    return learn.normalise({"nwo": "o/a", "number": number, "is_pr": pr, "state": state, "labels": label.split(","),
                            "state_reason": reason if state == "closed" and not pr else None, "closed_at": at,
                            "merged_at": at if pr else None, "created_at": f"2026-12-{day:02d}T00:00:00Z"})


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "_data").mkdir()
        (self.root / ".github" / "workflows").mkdir(parents=True)
        (self.root / "_data" / "fleet.yml").write_text(json.dumps(FLEET))
        for name, title in (("scout.yml", "🔭 Scout"), ("pipeline.yml", '"Pipeline"')):
            (self.root / ".github" / "workflows" / name).write_text(f"# a comment\nname: {title}\non: push\n")
        self.usage("2026-12-19 06:00 UTC", row("hub/🔭 Scout", 12, 6.0, 2.0, idle=2), row("hub/Pipeline", 5, 40.0),
                   row("hub/PR review", 900, 0.0, 9.0, idle=800), row("hub/Tiny", 3, 0.5))
        self.items = [
            item(1, 10, "ai-scout", closed=1), item(2, 10, "ai-scout,agent:done", closed=2),       # accepted; #2 by both loops
            item(3, 10, "ai-scout", reason="not_planned", closed=-40),                             # a verdict
            *[item(n, 10, "ai-scout", reason="not_planned", closed=8 + n / 100) for n in range(4, 9)],  # a clean-up of five
            item(9, 10, "ai-scout", state="open"), item(10, 6, "ai-scout,agent:ready", state="open"),   # young; working
            item(11, 5, "doctor", pr=True, closed=3), item(12, 4, "ai-scout", closed=1),            # #12: filed before the period
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def usage(self, *a):
        (self.root / V.USAGE).write_text(snapshot(*a))

    def report(self, **kw):
        kw = {"periods": 1, "items": self.items, "now": NOW} | kw
        return V.report(self.root, **kw)

    def test_a_loop_is_counted_priced_and_never_flattered(self):
        doc = self.report()
        self.assertEqual((doc["schema"], doc["available"], doc["advisory"]), ("loop-evaluation/v1", True, True))
        self.assertEqual(doc["period"], {"start": "2026-12-05", "end": "2026-12-19", "days": 14})
        loops = {x["loop"]: x for x in doc["loops"]}
        scout = loops["scout"]
        self.assertEqual({k: scout[k] for k in ("filed", "accepted", "rejected", "stale", "undecided", "bulk_closed", "shared")},
                         {"filed": 10, "accepted": 2, "rejected": 1, "stale": 0, "undecided": 7, "bulk_closed": 5, "shared": 1})
        self.assertEqual(scout["success"], {"low": 0.25, "high": 0.667})
        self.assertEqual(scout["model_cost"], {"runs": 10, "usd": 8.0, "measured_share": 0.75})    # the estimate stays one
        self.assertEqual(scout["unit_cost_usd"], 4.0)
        self.assertIn("median of other runs", " ".join(scout["missing"]))
        self.assertEqual((loops["pipeline"]["unit_cost_usd"], loops["pipeline"]["model_cost"]["measured_share"]), (40.0, 1.0))

    def test_an_unknown_is_said_and_is_never_zero(self):
        fix = next(x for x in self.report()["loops"] if x["loop"] == "fix")
        self.assertEqual((fix["accepted"], fix["model_cost"], fix["unit_cost_usd"]), (0, None, None))
        self.assertIn("names no workflow", fix["missing"][0])
        self.assertIsNone(fix["success"])
        for lp in self.report()["loops"]:
            self.assertIn("what one accepted output is worth", lp["missing"][-1])

    def test_the_totals_count_a_shared_item_once_and_keep_unjudged_spend_apart(self):
        doc = self.report()
        self.assertEqual(sum(x["accepted"] for x in doc["loops"]), 3)
        self.assertEqual((doc["totals"]["filed"], doc["totals"]["accepted"], doc["totals"]["model_cost"]["usd"]), (10, 2, 48.0))
        self.assertEqual([(x["workflow"], x["model_cost"]) for x in doc["no_outcomes"]],          # $0.50 is below the floor
                         [("hub/PR review", {"runs": 100, "usd": 9.0, "measured_share": 0.0})])

    def test_one_loop_and_an_unknown_one(self):
        doc = self.report(loop="pipeline")
        self.assertEqual(([x["loop"] for x in doc["loops"]], doc["totals"]["accepted"], doc["no_outcomes"]), (["pipeline"], 1, []))
        with self.assertRaises(learn.ConfigError):
            self.report(loop="nope")

    def test_an_old_record_and_a_short_history_say_so(self):
        self.assertEqual(self.report()["notes"], [])
        doc = self.report(now=NOW + dt.timedelta(days=5), periods=3)
        self.assertTrue(doc["sources"][0]["stale"])
        self.assertIn("1 period(s) of spend could be read, not the 3", doc["notes"][0])
        self.assertIn("say nothing about the days since", doc["notes"][1])

    def test_a_record_that_cannot_be_read_is_an_answer(self):
        doc = self.report(items=None, lake=self.root / "none.sqlite")
        self.assertEqual((doc["available"], doc["loops"]), (False, []))
        self.assertIn("lake sync", doc["reason"])
        for text in ("{}", "[", json.dumps({"generated": "yesterday", "window_days": 14, "by_workflow": []})):
            (self.root / V.USAGE).write_text(text)
            yamlio.forget()
            self.assertIn("ai_usage.yml", self.report()["reason"])
        (self.root / V.USAGE).unlink()
        self.assertFalse(self.report()["available"])

    def test_a_broken_lake_is_an_answer_and_a_short_period_reads_the_whole_clean_up(self):
        broken = self.root / "lake.sqlite"
        broken.write_bytes(b"not a database" * 100)
        self.assertIn("the lake cannot be read", self.report(items=None, lake=broken)["reason"])
        asked = []
        with mock.patch.object(learn, "read_lake", side_effect=lambda path, since: asked.append(since) or (self.items, {"outcome_columns": True})):
            self.report(items=None)
        self.assertEqual(asked, [NOW - dt.timedelta(days=learn.load_config(FLEET)["window_days"])])

    def test_the_same_records_give_the_same_bytes(self):
        self.assertEqual(json.dumps(self.report()), json.dumps(self.report()))

    def test_it_prints(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            V.print_report(self.report())
            V.print_report({"available": False, "reason": "no lake"})
        self.assertIn("$4.00", out.getvalue())
        self.assertIn("no evaluation: no lake", out.getvalue())


class History(unittest.TestCase):
    """Earlier periods are earlier versions of the same file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "_data").mkdir()
        self.git("init", "-q")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, at="2026-01-01T00:00:00Z"):
        env = {"PATH": os.environ["PATH"], "HOME": self.tmp.name, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
               "GIT_COMMITTER_DATE": at, "GIT_AUTHOR_DATE": at}
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.root, env=env,
                       check=True, capture_output=True)

    def commit(self, day, cost):
        (self.root / V.USAGE).write_text(snapshot(f"{day} 06:00 UTC", row("hub/A", 1, cost)))
        self.git("add", ".")
        self.git("commit", "-q", "-m", day, at=f"{day}T07:00:00Z")

    def test_periods_join_end_to_end_and_never_overlap(self):
        for day, cost in (("2026-11-21", 1), ("2026-12-04", 90), ("2026-12-05", 2), ("2026-12-12", 90), ("2026-12-19", 4)):
            self.commit(day, cost)
        got = V.read_snapshots(self.root, 3)
        self.assertEqual([float(s.spend["hub/A"].usd) for s in got], [4, 2, 1])
        self.assertEqual([got[0].start, got[1].start], [got[1].end, got[2].end])
        self.assertEqual(len(V.read_snapshots(self.root, 6)), 3)        # history ran out

    def test_a_gap_in_the_history_ends_the_period(self):
        for day, cost in (("2026-11-28", 1), ("2026-12-19", 4)):
            self.commit(day, cost)
        self.assertEqual(len(V.read_snapshots(self.root, 2)), 1)


class Boundaries(unittest.TestCase):
    def test_it_cannot_reach_a_model_or_the_network(self):
        code = ("import sys; from tools.jev.value import evaluate; "
                "print(sorted(m for m in sys.modules if m.startswith('tools.jev.') or m in ('urllib.request', 'http.client', 'socket')))")
        out = subprocess.run([sys.executable, "-c", code], cwd=HUB, capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), "['tools.jev.value', 'tools.jev.value.evaluate']")

    def test_the_hubs_own_records_are_an_answer(self):
        doc = V.report(HUB, periods=1, items=[])
        self.assertTrue(doc["available"], doc.get("reason"))
        named = {x["loop"] for x in doc["loops"] if x["model_cost"] and x["model_cost"]["runs"]}
        self.assertTrue(named, "no loop's workflow name matches a row of the spend record any more")


if __name__ == "__main__":
    unittest.main()
