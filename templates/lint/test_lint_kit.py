#!/usr/bin/env python3
"""Contract test for the lint kit. Run: python3 templates/lint/test_lint_kit.py"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
HUB = KIT.parents[1]
sys.path.insert(0, str(KIT))
from align_agents import align  # noqa: E402

CONFIG = yaml.safe_load((KIT / "pre-commit-config.yaml").read_text(encoding="utf-8"))
HUB_CONFIG = yaml.safe_load((HUB / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
AGENTS = """# demo

## Conventions

- **Commits:** Conventional Commits (`feat fix`). The PR title is the squash subject.
- **Branches:** `feature/`.

## Fleet context

text
"""


def hooks(config):
    return {h["id"]: h for r in config["repos"] for h in r["hooks"]}


class Align(unittest.TestCase):
    def test_replaces_the_squash_sentence_and_names_the_checks_once(self):
        out = align(AGENTS)
        self.assertNotIn("squash", out)
        self.assertIn("land with a merge commit", out)
        self.assertEqual(out.count("**Checks:**"), 1)
        self.assertLess(out.index("**Checks:**"), out.index("**Branches:**"))
        self.assertEqual(align(out), out)

    def test_semicolon_form(self):
        out = align("## Conventions\n\n- **Commits:** CC; the PR title is the squash subject. release-please writes it.\n")
        self.assertIn("CC. Pull requests land with a merge commit", out)
        self.assertIn("release-please writes it.", out)

    def test_adds_only_the_line_when_there_is_no_commits_bullet(self):
        out = align("# x\n\n## Conventions\n\n- one\n\n## Next\n\ny\n")
        self.assertIn("- one\n- **Checks:**", out)
        self.assertIn("\n\n## Next", out)

    def test_leaves_everything_else(self):
        for text in ("# x\n\nno conventions\n", "## Conventions\n\nUse pre-commit. Subtrees are squashed.\n"):
            self.assertEqual(align(text), text)
        added = [ln for ln in align(AGENTS).splitlines() if ln not in AGENTS.splitlines()]
        self.assertEqual(len(added), 2)


class Config(unittest.TestCase):
    def test_exclude_covers_hub_vendored_files_and_nothing_hand_written(self):
        rx = re.compile(CONFIG["exclude"])
        for path in ("tools/unwrap-prose.py", "tools/docs_index.py", "CHANGELOG.md", "a/vendor/x.js", "app/x.min.js",
                     # copies other kits compare byte for byte; a formatter would make them read as hand-modified
                     "public/fleet-feedback.js", "assets/js/fleet-feedback-capture.js", "docs/assets/js/fleet-assist.js",
                     "components/FeedbackButton.tsx", "verify/runner.mjs", "verify/mcp.json", ".claude/settings.json",
                     "release-please-config.json", "tests/fixtures/broken.yaml"):
            self.assertTrue(rx.search(path), path)
        for path in ("tools/build.py", "README.md", "src/distance.py", "docs/archived.md", "verify/verify.yml"):
            self.assertFalse(rx.search(path), path)

    def test_prettier_is_pinned_and_skips_markdown_and_kit_files(self):
        h = hooks(CONFIG)["prettier"]
        self.assertRegex(h["additional_dependencies"][0], r"^prettier@\d+\.\d+\.\d+$")
        self.assertNotIn("markdown", h["types_or"])
        self.assertTrue(re.search(h["exclude"], ".github/workflows/ci.yml"))
        self.assertIs(h["require_serial"], True)

    def test_the_hub_runs_the_kit_versions(self):
        """One version per tool, so a file means the same thing in the hub and in a spoke."""
        hub = {r["repo"]: r.get("rev") for r in HUB_CONFIG["repos"]}
        for repo in CONFIG["repos"]:
            if repo["repo"] in hub:
                self.assertEqual(hub[repo["repo"]], repo["rev"], repo["repo"])
        self.assertEqual(hooks(HUB_CONFIG)["markdownlint"]["args"], hooks(CONFIG)["markdownlint"]["args"])


class Gate(unittest.TestCase):
    """The two gates of standard-ci.yml, run as the shell GitHub runs."""
    WF = yaml.safe_load((HUB / ".github/workflows/standard-ci.yml").read_text(encoding="utf-8"))

    def run_gate(self, **env):
        step = next(s for s in self.WF["jobs"]["ci"]["steps"] if s.get("name") == "Require at least one test")
        return subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], env={"PATH": "/usr/bin:/bin", **env},
                              capture_output=True, text=True, timeout=30)

    def test_no_test_fails_only_when_required(self):
        self.assertEqual(self.run_gate(REQUIRED="true", TESTS_RAN="true").returncode, 0)
        self.assertEqual(self.run_gate(REQUIRED="true").returncode, 1)
        advisory = self.run_gate(REQUIRED="false")
        self.assertEqual(advisory.returncode, 0)
        self.assertIn("::warning::", advisory.stdout)

    def test_both_gates_default_to_the_repo_variable_then_off(self):
        text = (HUB / ".github/workflows/standard-ci.yml").read_text(encoding="utf-8")
        for name, var in (("require-lint", "REQUIRE_LINT"), ("require-tests", "REQUIRE_TESTS")):
            self.assertIn(f"${{{{ inputs.{name} || vars.{var} || 'false' }}}}", text)


if __name__ == "__main__":
    unittest.main()
