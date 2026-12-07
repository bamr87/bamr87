#!/usr/bin/env python3
"""Tests for the console's door to the loop index (tools/console/orchestration_api.py,
docs/ORCHESTRATION.md): the two routes, the console's additions (a cron in words,
whether the Config page can edit a setting), the degraded answer when the index
does not load, and the Loops page's rows read from the index.

    python3 tools/console/test_orchestration_api.py      (needs the console's venv: fastapi)
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import core  # noqa: E402
import orchestration_api  # noqa: E402
from fleetcore import orchestration as forch  # noqa: E402

try:
    from fastapi.testclient import TestClient
    import app as console_app
    HAS_APP = True
except ImportError:  # pragma: no cover - the console's venv has fastapi
    HAS_APP = False


class LoopsPage(unittest.TestCase):
    """core.LOOPS is the index's projection, never a second list."""

    def test_loops_are_the_index_projection(self) -> None:
        self.assertEqual(core.LOOPS, forch.console_loops(core.REPO_ROOT))
        self.assertTrue(core.LOOPS)

    def test_every_loop_op_is_a_console_operation(self) -> None:
        unknown = sorted({op for loop in core.LOOPS for op in loop["local_ops"] if op not in core.OPS})
        self.assertEqual(unknown, [], "orchestration.loops.*.console.ops names an operation core.OPS lacks")

    def test_every_schedule_key_exists(self) -> None:
        schedule = (core.load_yaml(core.REPO_ROOT / "_data" / "fleet.yml") or {}).get("schedule") or {}
        for loop in core.LOOPS:
            if loop["schedule_key"]:
                self.assertIn(loop["schedule_key"], schedule, loop["id"])


class IndexDoc(unittest.TestCase):
    def test_available(self) -> None:
        doc = orchestration_api.index_doc()
        self.assertTrue(doc["available"])
        self.assertEqual(doc["schema"], forch.SCHEMA)
        scout = next(lp for lp in doc["loops"] if lp["id"] == "repo-scout")
        self.assertTrue(scout["schedule"]["human"])
        self.assertEqual(forch.check(doc), [])

    def test_degraded_when_the_index_does_not_load(self) -> None:
        """The answer is a fixed sentence (CodeQL: no exception text in a response); the log has the reason."""
        err = io.StringIO()
        with mock.patch.object(forch, "view", side_effect=forch.ConfigError("no index")), contextlib.redirect_stderr(err):
            doc = orchestration_api.index_doc()
        self.assertEqual((doc["available"], doc["error"], doc["loops"]), (False, core.LOOPS_UNREADABLE, []))
        self.assertIn("no index", err.getvalue())

    def test_reads_the_instance_shown(self) -> None:
        """As /api/graph and /api/learn do (ADR 0011); the public snapshot names the checkout itself."""
        other = Path("/nonexistent-instance")
        with mock.patch.object(core, "INSTANCE", other), mock.patch.object(forch, "view", side_effect=forch.ConfigError("x")) as view, \
                contextlib.redirect_stderr(io.StringIO()):
            orchestration_api.index_doc()
            orchestration_api.index_doc(core.REPO_ROOT)
        self.assertEqual([c.args[0] for c in view.call_args_list], [other, core.REPO_ROOT])


@unittest.skipUnless(HAS_APP, "needs the console's venv (fastapi)")
class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")

    def test_index(self) -> None:
        r = self.client.get("/api/orchestration")
        self.assertEqual(r.status_code, 200)
        self.assertIn("repo-scout", [lp["id"] for lp in r.json()["loops"]])

    def test_one_loop_with_its_settings(self) -> None:
        r = self.client.get("/api/orchestration/repo-scout")
        self.assertEqual(r.status_code, 200)
        loop = r.json()["loop"]
        rows = {s["path"]: s for s in loop["settings"]}
        self.assertTrue(rows["schedule.repo_scout"]["editable"])
        self.assertEqual(rows["schedule.repo_scout"]["kind"], "cron")
        self.assertFalse(rows["scout.model"]["editable"])  # deliberately not a Config field
        self.assertEqual(self.client.get("/api/orchestration/repo_scout").json()["loop"]["id"], "repo-scout")

    def test_unknown_and_malformed(self) -> None:
        self.assertEqual(self.client.get("/api/orchestration/nope").status_code, 404)
        self.assertEqual(self.client.get("/api/orchestration/..%2Fstate").status_code, 404)
        self.assertEqual(self.client.get("/api/orchestration/Repo-Scout").status_code, 422)

    def test_a_broken_index_is_a_server_error_with_its_reason_in_the_log(self) -> None:
        err = io.StringIO()
        with mock.patch.object(forch, "view", side_effect=forch.ConfigError("orchestration.loops.x: unknown key(s) y")), \
                contextlib.redirect_stderr(err):
            r = self.client.get("/api/orchestration/repo-scout")
        self.assertEqual((r.status_code, r.json()["detail"]), (500, core.LOOPS_UNREADABLE))
        self.assertIn("unknown key", err.getvalue())

    def test_the_state_document_says_why_there_are_no_loops(self) -> None:
        self.assertIsNone(self.client.get("/api/state").json()["loops_error"])


if __name__ == "__main__":
    unittest.main()
