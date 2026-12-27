#!/usr/bin/env python3
"""Tests for tools/evals_lpic1.py: the LPIC-1 role, with a script in the place of the course's harness."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HUB), str(HUB / "tools")]

import eval_runs  # noqa: E402
import evals  # noqa: E402
import evals_lpic1  # noqa: E402

CASES = HUB / "test" / "evals" / "lpic1-labs" / "cases.yml"

HARNESS = """#!/usr/bin/env python3
import json, pathlib, sys
pathlib.Path(__file__).with_name("called.json").write_text(json.dumps(sys.argv[1:]))
labs = [word for word in sys.argv[3:sys.argv.index("--read")]]
item = {"tries": 3, "calls": 4, "tokens_in": 100, "tokens_out": 10, "seconds": 2.0, "points": 4, "detail": "missing: x"}
print(json.dumps({"harness": "abc123", "items": [item | {"id": lab, "done": at % 5, "passed": at % 5 == 4} for at, lab in enumerate(labs)]}))
"""


class Lpic1Labs(unittest.TestCase):
    def setUp(self):
        self.data, self.cfg = evals.load_set(CASES), evals.fleet_config()
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.course = Path(place.name)
        for case in self.data["cases"]:
            lab = self.course / "labs" / case["input"]["lab"]
            lab.mkdir(parents=True)
            (lab / "check.sh").write_text("")
        (self.course / "agents").mkdir()
        (self.course / "agents" / "pupil.py").write_text("")
        (self.course / "lab").write_text(HARNESS)
        (self.course / "lab").chmod(0o755)
        patch = mock.patch.dict(os.environ, {"LPIC1_COURSE": str(self.course)})
        patch.start()
        self.addCleanup(patch.stop)

    def run_set(self, data=None, *, problem=None, **options):
        res = eval_runs.RoleResult("lpic1-labs", "model")
        with mock.patch("tools.jev.conflicts.local_pin_problem", return_value=problem), \
                mock.patch.object(eval_runs, "served_digest", return_value="sha256:served"):
            evals.ADAPTERS["lpic1-labs"](data or self.data, res, cfg=self.cfg, **{"dry_run": False, **options})
        return res

    def test_the_committed_set_is_well_formed(self):
        res = self.run_set(dry_run=True)
        self.assertEqual((res.errors, res.passed), ([], len(self.data["cases"])))

    def test_a_case_passes_at_its_share_of_the_work(self):
        res = self.run_set()
        self.assertEqual(res.errors, [])
        self.assertEqual([c.passed for c in res.cases[:5]], [False, False, True, True, True])
        self.assertEqual(res.cases[2].actual, {"work": 0.5, "whole": False, "tries": 3})
        self.assertEqual((res.runner, res.digest, res.min_pass), ("lpic1-pupil abc123", "sha256:served", self.data["min_pass"]))

    def test_the_harness_is_held_to_the_pin(self):
        self.run_set()
        called = json.loads((self.course / "called.json").read_text())
        pin = self.cfg["ai_models"]["local"][self.data["model"]]
        self.assertEqual(called[called.index("--digest") + 1], pin["digest"])
        self.assertEqual(called[called.index("--url") + 1], pin["endpoint"])

    def test_nothing_is_asked_of_an_unpinned_or_changed_model(self):
        self.assertIn("not an ai_models.local pin", self.run_set(model="another").errors[0])
        self.assertIn("served", self.run_set(problem="another digest is served").errors[0])
        self.assertFalse((self.course / "called.json").exists())

    def test_a_lab_of_the_tuned_half_is_refused(self):
        wrong = {**self.data["cases"][0], "input": {"lab": "103.7-regular-expressions"}}
        res = self.run_set({**self.data, "cases": [wrong], "min_pass": 1}, dry_run=True)
        self.assertIn("tuned", res.errors[0])

    def test_a_failure_of_the_harness_is_an_error_and_no_score(self):
        (self.course / "lab").write_text("#!/bin/sh\necho 'pupil: no model server answers' >&2\nexit 2\n")
        res = self.run_set()
        self.assertIn("no model server answers", res.errors[0])
        self.assertEqual(res.cases, [])


if __name__ == "__main__":
    unittest.main()
