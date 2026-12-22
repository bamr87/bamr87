#!/usr/bin/env python3
"""Tests for `tools/dash hf`: the Hugging Face model plane lives in its own
repository, the projects/model-plane submodule (ADR 0033, docs/HUGGINGFACE.md),
and the dash runs its `bin/model-plane` with FLEET_HOME set to the hub. The
plane's own suites live in that repository.
Offline, no pytest:  python3 tools/test_dash_hf.py"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
PLANE = Path("projects") / "model-plane" / "bin" / "model-plane"

STUB = """#!/bin/sh
printf '%s|%s\\n' "$FLEET_HOME" "$*"
exit 7
"""


class DashHfTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "tools").mkdir()
        shutil.copy2(HUB / "tools" / "dash", self.root / "tools" / "dash")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def dash(self, *args: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "FLEET_HOME"}
        return subprocess.run(["bash", str(self.root / "tools" / "dash"), "hf", *args],
                              capture_output=True, text=True, env=env, timeout=60)

    def test_runs_the_submodule_with_the_hub_as_fleet_home(self):
        stub = self.root / PLANE
        stub.parent.mkdir(parents=True)
        stub.write_text(STUB)
        stub.chmod(0o755)
        r = self.dash("profile", "law-ai", "--json")
        self.assertEqual(r.stdout.strip(), f"{self.root}|profile law-ai --json", r.stderr)
        self.assertEqual(r.returncode, 7, "the plane's exit code is the dash's")

    def test_says_how_to_check_the_submodule_out_when_it_is_not(self):
        (self.root / "projects" / "model-plane").mkdir(parents=True)   # an uninitialized submodule leaves an empty dir
        r = self.dash("status")
        self.assertEqual(r.returncode, 1)
        self.assertIn("git submodule update --init projects/model-plane", r.stderr)
        self.assertEqual(r.stdout, "")

    @unittest.skipUnless((HUB / PLANE).is_file(), "projects/model-plane is not checked out here")
    def test_the_checked_out_plane_is_sound_against_this_hub(self):
        r = subprocess.run([str(HUB / "tools" / "dash"), "hf", "check"], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
