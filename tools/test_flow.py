#!/usr/bin/env python3
"""Tests for tools/flow.py — the flow rules (constitution § 36). Offline: a
throwaway git repository stands in for the hub; nothing reads GitHub.

  python3 tools/test_flow.py
"""
from __future__ import annotations

import datetime as dt
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow  # noqa: E402

AGENTS = "schema: agents/v1\ntotals:\n  agents: {n}\n"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "t@example.com")
        git(self.root, "config", "user.name", "t")
        (self.root / "_data").mkdir()
        (self.root / "_data" / "agents.yml").write_text(AGENTS.format(n=10))
        (self.root / "docs" / "amendments" / "proposed").mkdir(parents=True)
        (self.root / ".github" / "workflows").mkdir(parents=True)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        git(self.root, "checkout", "-qb", "work")
        self.cfg = {**flow.DEFAULTS, "freeze": {"until": "2027-01-31", "exempt": ["flow-first"]}}

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def commit(self, files: dict[str, str]) -> None:
        for rel, text in files.items():
            (self.root / rel).write_text(text)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "change")

    def test_a_clean_change_passes(self):
        self.commit({"README.md": "x\n"})
        self.assertEqual(flow.freeze_breaches(self.root, "main", self.cfg), [])

    def test_a_new_proposal_a_scheduled_workflow_and_a_new_agent_breach_it(self):
        self.commit({"docs/amendments/proposed/more-rules.md": "x\n",
                     ".github/workflows/nightly.yml": "on:\n  schedule:\n    - cron: '7 3 * * *'\n",
                     ".github/workflows/on-push.yml": "on: push\n",
                     "_data/agents.yml": AGENTS.format(n=11)})
        found = flow.freeze_breaches(self.root, "main", self.cfg)
        self.assertEqual(len(found), 3, found)
        self.assertTrue(any("more-rules" in f for f in found))
        self.assertTrue(any("nightly.yml" in f for f in found))
        self.assertFalse(any("on-push.yml" in f for f in found))
        self.assertTrue(any("1 new agent" in f for f in found))

    def test_the_exempt_slug_and_retiring_agents_pass(self):
        self.commit({"docs/amendments/proposed/flow-first.md": "x\n", "_data/agents.yml": AGENTS.format(n=8)})
        self.assertEqual(flow.freeze_breaches(self.root, "main", self.cfg), [])

    def test_the_freeze_ends(self):
        self.assertTrue(flow.frozen(self.cfg, dt.date(2027, 1, 31)))
        self.assertFalse(flow.frozen(self.cfg, dt.date(2027, 2, 1)))
        self.assertFalse(flow.frozen({**self.cfg, "freeze": {"until": None}}, dt.date(2027, 1, 1)))


class ConfigTests(unittest.TestCase):
    def test_hub_block_loads_and_limits_resolve(self):
        cfg = flow.config()
        self.assertGreater(cfg["wip"]["hub"], cfg["wip"]["per_repo"])
        self.assertEqual(flow.limit_for("bamr87/bamr87", cfg), cfg["wip"]["hub"])
        self.assertEqual(flow.limit_for("bamr87/README", cfg), cfg["wip"]["per_repo"])
        self.assertIn("flow-first", cfg["freeze"]["exempt"])
        self.assertIn("needs-amr", cfg["labels"]["held"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
