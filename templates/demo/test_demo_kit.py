#!/usr/bin/env python3
"""Contract test of the demo kit (templates/demo/): what a repo receives is valid and matches the hub's tool.

Offline: a throwaway repository, `tools/demo.py init`, and the files of this folder. It builds no image. Run:
    python3 templates/demo/test_demo_kit.py
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
HUB = KIT.parents[1]
sys.path.insert(0, str(HUB / "tools"))
import demo  # noqa: E402


def repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    for cmd in (["init", "-q", "-b", "main"], ["add", "-A"],
                ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x"]):
        subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
    return root


class Kit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="demo-kit-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def draft(self, files: dict[str, str]) -> demo.Demo:
        root = repo(self.tmp / "r", files)
        self.assertEqual(demo.main(["init", str(root), "--write"]), 0)
        return demo.Demo(root)

    def test_draft_is_valid_as_it_stands(self):
        """Whatever the repo is made of, the drafted manifest has no error and leaves nothing out."""
        shapes = {
            "python": {"README.md": "# Tool\n\n> Does one thing: well.\n", "src/tool.py": "x = 1\n", "tests/test_tool.py": "def test(): pass\n"},
            "node": {"README.md": "# App\n", "package.json": '{"scripts": {"test": "node --test"}}', "lib/a.js": "1\n"},
            "dotfiles": {"README.md": "# Dots\n", ".bashrc": "true\n"},
            "bare": {"notes.txt": "hello\n"},
        }
        for name, files in shapes.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = repo(Path(tmp), files)
                demo.main(["init", str(root), "--write"])
                d = demo.Demo(root)
                self.assertEqual(demo.validate(d), ([], []))
                self.assertTrue(demo.make_plan(d)["runs"])

    def test_draft_quotes_what_yaml_would_misread(self):
        d = self.draft({"README.md": "# A: B # C\n\n> \"Quoted\": yes\n", "src/a.py": ""})
        self.assertEqual(d.data["title"], "A: B # C, end to end")
        self.assertEqual(d.data["summary"], '"Quoted": yes')

    def test_init_leaves_a_manifest_alone(self):
        d = self.draft({"README.md": "# A\n", "src/a.py": ""})
        d.path.write_text("mine\n", encoding="utf-8")
        self.assertEqual(demo.main(["init", str(d.repo), "--write"]), 0)
        self.assertEqual(d.path.read_text(encoding="utf-8"), "mine\n")

    def test_a_feature_with_no_proof_is_a_gap(self):
        """The reason the kit exists: nothing in the index can be left out quietly."""
        index = ("schema: features/v1\nfeatures:\n  - {id: APP-001, title: Shown, implemented: true, tests: [tests/test_a.py]}\n"
                 "  - {id: APP-002, title: Hidden, implemented: true, tests: [{na: later}]}\n"
                 "  - {id: APP-003, title: Planned, implemented: false}\n")
        d = self.draft({"README.md": "# A\n", "src/a.py": "", "tests/test_a.py": "def test(): pass\n", "features/features.yml": index})
        _, gaps = demo.validate(d)
        self.assertEqual(len(gaps), 1, gaps)
        self.assertIn("APP-002", gaps[0])

    def test_the_hubs_caller_passes_only_inputs_the_workflow_has(self):
        read = lambda name: yaml.safe_load((HUB / ".github/workflows" / name).read_text(encoding="utf-8"))  # noqa: E731
        job = read("demo.yml")["jobs"]["demo"]
        self.assertEqual(job["uses"], "./.github/workflows/fleet-demo.yml")
        self.assertLessEqual(set(job["with"]), set(read("fleet-demo.yml")[True]["workflow_call"]["inputs"]))

    def test_the_fan_out_knows_the_kit_and_every_tier_gets_it(self):
        sh = (HUB / "tools/fanout.sh").read_text(encoding="utf-8")
        self.assertIn("seed_demo()", sh)
        refused = re.search(r"case \"\$KIT\" in\n\s+(governance\|[a-z|-]+)\)", sh)
        self.assertIsNotNone(refused)
        self.assertNotIn("demo", refused[1].split("|"))
        choices = yaml.safe_load((HUB / ".github/workflows/fanout.yml").read_text(encoding="utf-8"))[True]["workflow_dispatch"]["inputs"]["kit"]["options"]
        self.assertIn("demo", choices)

    def test_version(self):
        self.assertRegex((KIT / "VERSION").read_text(encoding="utf-8"), r"(?m)^version: \d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main(verbosity=2)
