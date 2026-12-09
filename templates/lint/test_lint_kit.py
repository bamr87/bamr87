#!/usr/bin/env python3
"""Contract tests for the lint kit (templates/lint/).

The kit seeds lint and format CONFIGURATION into a fleet repo and nothing else
(docs/LINTING.md). These checks hold that:

  * VERSION lists every kit file, and every template parses;
  * Prettier is never given Markdown, YAML or HTML, by hook type and by ignore;
  * the markdownlint hook takes no arguments (its rules live in the config: a
    variadic `--disable` swallowed the file names and the hub linted nothing
    for months);
  * the vendored hub payloads are excluded from Ruff and Prettier, so a format
    never breaks their byte-identity across the fleet;
  * `seed_lint` (tools/fanout.sh) is additive: it seeds what is missing, leaves
    a tool the repo already configures under any name, never seeds pre-commit
    beside Husky, seeds ruff.toml only where there is Python, and a second run
    changes nothing.

Stdlib + PyYAML; bash and git for the seeding tests:

    python3 templates/lint/test_lint_kit.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
HUB = KIT.parent.parent
BASH = shutil.which("bash") or "/bin/bash"
SEEDS = {  # template -> where it lands
    "pre-commit-config.yaml": ".pre-commit-config.yaml",
    "prettierrc.json": ".prettierrc",
    "prettierignore.txt": ".prettierignore",
    "markdownlint-cli2.jsonc": ".markdownlint-cli2.jsonc",
    "yamllint.yml": ".yamllint.yml",
    "ruff.toml": "ruff.toml",
}
# Sources the seeding functions out of fanout.sh and runs seed_lint in the cwd.
SEED = r'''
set -euo pipefail
HUB="$1"; UPGRADE="${2:-0}"
kit_version() { awk '/^version:/{print $2; exit}' "$HUB/templates/$1/VERSION"; }
LINT_VERSION="$(kit_version lint)"
eval "$(sed -n '/^render_kit_template()/,/^}/p; /^machine_seeded()/,/^}/p; /^seed_version()/,/^}/p; /^seed_workflow_artifact()/,/^}/p; /^seed_once()/,/^}/p; /^seed_lint()/,/^}/p' "$HUB/tools/fanout.sh")"
seed_lint demo main
'''


def jsonc(text: str) -> dict:
    return json.loads(re.sub(r"(?m)//.*$", "", text))  # no string in the file holds `//`


def hooks() -> dict[str, dict]:
    doc = yaml.safe_load((KIT / "pre-commit-config.yaml").read_text(encoding="utf-8"))
    return {h["id"]: h for repo in doc["repos"] for h in repo["hooks"]}


class TemplateTests(unittest.TestCase):
    def test_version_lists_every_file(self):
        listed = (KIT / "VERSION").read_text(encoding="utf-8")
        for f in sorted(p.name for p in KIT.iterdir() if p.is_file() and p.name != "VERSION"):
            self.assertIn(f, listed, f"VERSION files: does not list {f}")
        self.assertEqual(set(SEEDS) - {p.name for p in KIT.iterdir()}, set())

    def test_every_template_parses(self):
        yaml.safe_load((KIT / "yamllint.yml").read_text(encoding="utf-8"))
        tomllib.loads((KIT / "ruff.toml").read_text(encoding="utf-8"))
        json.loads((KIT / "prettierrc.json").read_text(encoding="utf-8"))
        cfg = jsonc((KIT / "markdownlint-cli2.jsonc").read_text(encoding="utf-8"))
        self.assertIs(cfg["config"]["MD013"], False)
        self.assertGreaterEqual(len(hooks()), 15)

    def test_prettier_is_never_given_markdown_yaml_or_html(self):
        types = set(hooks()["prettier"]["types_or"])
        self.assertEqual(types & {"markdown", "yaml", "html"}, set())
        ignore = (KIT / "prettierignore.txt").read_text(encoding="utf-8").splitlines()
        for pattern in ("*.md", "*.yml", "*.yaml", "*.html"):
            self.assertIn(pattern, ignore)

    def test_markdownlint_rules_live_in_the_config_not_the_hook(self):
        self.assertNotIn("args", hooks()["markdownlint-cli2"])

    def test_ruff_is_the_standards_rule_set_and_the_only_python_tool(self):
        ruff = tomllib.loads((KIT / "ruff.toml").read_text(encoding="utf-8"))
        self.assertEqual(ruff["line-length"], 120)
        self.assertEqual(ruff["lint"]["select"], ["E", "F", "I", "B", "UP"])
        self.assertEqual({"ruff-check", "ruff-format"} - set(hooks()), set())
        self.assertEqual({"black", "flake8", "isort", "pylint"} & set(hooks()), set())

    def test_vendored_hub_payloads_keep_their_bytes(self):
        ruff = tomllib.loads((KIT / "ruff.toml").read_text(encoding="utf-8"))
        for payload in ("tools/schema_lint.py", "tools/unwrap-prose.py", "tools/docs_index.py"):
            self.assertIn(payload, ruff["extend-exclude"])
            self.assertTrue((HUB / payload).is_file(), f"{payload} is no longer a hub payload")
        ignore = (KIT / "prettierignore.txt").read_text(encoding="utf-8")
        for payload in ("fleet-feedback.js", "fleet-assist.js"):
            self.assertIn(payload, ignore)

    def test_stamped_templates_carry_the_placeholder_not_a_number(self):
        for name in ("pre-commit-config.yaml", "yamllint.yml", "markdownlint-cli2.jsonc", "ruff.toml"):
            first = (KIT / name).read_text(encoding="utf-8").splitlines()[0]
            self.assertIn("kit: lint v__KIT_VERSION__", first, name)


@unittest.skipUnless(shutil.which("git"), "git not installed")
class SeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def seed(self, upgrade: bool = False) -> str:
        proc = subprocess.run([BASH, "-c", SEED, "seed", str(HUB), "1" if upgrade else "0"],
                              cwd=self.repo, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_an_empty_repo_gets_everything_but_ruff(self):
        out = self.seed()
        for dest in (".editorconfig", ".pre-commit-config.yaml", ".prettierrc", ".prettierignore",
                     ".markdownlint-cli2.jsonc", ".yamllint.yml"):
            self.assertTrue((self.repo / dest).is_file(), dest)
        self.assertFalse((self.repo / "ruff.toml").exists())
        self.assertIn("no Python here", out)
        self.assertEqual((self.repo / ".prettierrc").read_bytes(), (HUB / ".prettierrc").read_bytes())
        self.assertEqual((self.repo / ".editorconfig").read_bytes(), (HUB / ".editorconfig").read_bytes())
        seeded = (self.repo / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        self.assertNotIn("__KIT_VERSION__", seeded)
        self.assertRegex(seeded.splitlines()[0], r"^# kit: lint v\d+\.\d+\.\d+ ")

    def test_a_second_run_changes_nothing(self):
        self.seed()
        before = {p.name: p.read_bytes() for p in self.repo.iterdir() if p.is_file()}
        out = self.seed()
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.repo.iterdir() if p.is_file()})
        self.assertIn(".pre-commit-config.yaml: current", out)
        self.assertIn(".prettierignore: present", out)

    def test_python_gets_ruff_unless_it_configures_ruff_already(self):
        (self.repo / "requirements.txt").write_text("pyyaml\n")
        self.assertIn("ruff.toml: seeded", self.seed())
        self.assertEqual(tomllib.loads((self.repo / "ruff.toml").read_text())["lint"]["select"], ["E", "F", "I", "B", "UP"])
        (self.repo / "ruff.toml").unlink()
        (self.repo / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n")
        self.assertIn("its own Ruff config", self.seed())
        self.assertFalse((self.repo / "ruff.toml").exists())

    def test_a_tool_the_repo_already_configures_keeps_its_config(self):
        own = {".prettierrc.json": '{"semi": false}\n', ".markdownlint.yaml": "MD013: false\n",
               ".yamllint": "extends: relaxed\n", ".prettierignore": "mine\n", ".editorconfig": "root = true\n"}
        for name, text in own.items():
            (self.repo / name).write_text(text)
        out = self.seed()
        for name, text in own.items():
            self.assertEqual((self.repo / name).read_text(), text, name)
        for dest in (".prettierrc", ".markdownlint-cli2.jsonc", ".yamllint.yml"):
            self.assertFalse((self.repo / dest).exists(), dest)
        self.assertEqual(out.count("left alone"), 4)

    def test_husky_keeps_the_hook_slot(self):
        (self.repo / ".husky").mkdir()
        self.assertIn("uses Husky", self.seed())
        self.assertFalse((self.repo / ".pre-commit-config.yaml").exists())

    def test_a_hand_modified_seed_is_never_overwritten(self):
        self.seed()
        cfg = self.repo / ".pre-commit-config.yaml"
        cfg.write_text(cfg.read_text() + "# ours\n")
        self.assertIn(".pre-commit-config.yaml: hand-modified", self.seed(upgrade=True))
        self.assertTrue(cfg.read_text().endswith("# ours\n"))

    @unittest.skipUnless(shutil.which("pre-commit"), "pre-commit not installed")
    def test_pre_commit_accepts_the_seeded_config(self):
        self.seed()
        proc = subprocess.run(["pre-commit", "validate-config", ".pre-commit-config.yaml"],
                              cwd=self.repo, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
