#!/usr/bin/env python3
"""Tests that hold the hub's lint and format configuration together (docs/LINTING.md).

Each check stands for a way this configuration has already failed:

  * one owner per file type: Prettier is never given Markdown, YAML or HTML
    (its Markdown printer drops the spaces around inline code that holds
    `${{ }}`), by hook type and by .prettierignore;
  * the markdownlint hook takes no arguments: `--disable MD013 MD033 MD041`
    before the file names swallowed them, so the hook linted nothing and passed;
    the rule set lives in one config file, and no second copy of it exists;
  * a hook's `files:` or `exclude:` matches a tracked file: black and flake8
    were scoped to `projects/README/`, a submodule pre-commit never descends
    into, and ran on nothing;
  * no retired tool is a hook: black, flake8 and isort are Ruff's job
    (UPS-QA-02), and the Prettier hook is not the archived mirror or an alpha;
  * every tool skips the same vendored paths, so one that is refreshed from
    upstream is never rewritten by the tool somebody forgot;
  * the kit (templates/lint/) carries the hub's pins and rule sets: one bump
    moves both;
  * lint.yml runs every hook through tools/lint_report.py and skips only a
    hook that exists, and the shared gate's `lint` input defaults to report.

Stdlib + PyYAML; git for the tracked-file checks:

    python3 tools/test_lint_config.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path

import yaml

HUB = Path(__file__).resolve().parent.parent
KIT = HUB / "templates" / "lint"
VENDORED = (".claude/skills/archify/", ".agents/skills/archify/")
RETIRED = {"black", "flake8", "isort", "pylint", "check-yaml", "markdownlint", "pretty-format-yaml"}


def read(rel: str) -> str:
    return (HUB / rel).read_text(encoding="utf-8")


def jsonc(text: str) -> dict:
    return json.loads(re.sub(r"(?m)//.*$", "", text))  # no string in these files holds `//`


def config(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def hooks(path: Path) -> dict[str, dict]:
    return {h["id"]: h for repo in config(path)["repos"] for h in repo["hooks"]}


def pins(path: Path) -> dict[str, str]:
    """{repo url or hook id: pinned version} for every pin a config carries."""
    out = {}
    for repo in config(path)["repos"]:
        if repo["repo"] != "local":
            out[repo["repo"]] = repo["rev"]
        for hook in repo["hooks"]:
            for dep in hook.get("additional_dependencies", []):
                if "@" in dep:
                    out[f"{hook['id']}:{dep.rsplit('@', 1)[0]}"] = dep.rsplit("@", 1)[1]
    return out


HUB_CONFIG = HUB / ".pre-commit-config.yaml"


class OwnershipTests(unittest.TestCase):
    def test_prettier_is_never_given_markdown_yaml_or_html(self):
        self.assertEqual(set(hooks(HUB_CONFIG)["prettier"]["types_or"]) & {"markdown", "yaml", "html"}, set())
        ignore = read(".prettierignore").splitlines()
        for pattern in ("*.md", "*.markdown", "*.yml", "*.yaml", "*.html"):
            self.assertIn(pattern, ignore)

    def test_the_prettier_pin_is_a_release(self):
        pin = pins(HUB_CONFIG)["prettier:prettier"]
        self.assertRegex(pin, r"^\d+\.\d+\.\d+$", "an exact stable version, not a range, an alpha or a mirror tag")
        self.assertNotIn("mirrors-prettier", read(".pre-commit-config.yaml").replace("(mirrors-prettier)", ""))

    def test_no_retired_tool_is_a_hook(self):
        self.assertEqual(RETIRED & set(hooks(HUB_CONFIG)), set())
        self.assertIn("ruff-check", hooks(HUB_CONFIG))

    def test_markdownlint_rules_live_in_one_config_file(self):
        self.assertNotIn("args", hooks(HUB_CONFIG)["markdownlint-cli2"])
        cfg = jsonc(read(".markdownlint-cli2.jsonc"))
        for rule in ("MD013", "MD033", "MD041"):  # docs/specs/QUALITY.md UPS-QA-05
            self.assertIs(cfg["config"][rule], False, rule)
        for stale in (".markdownlintignore", ".markdownlint.json", ".github/config/.markdownlint-cli2.jsonc"):
            self.assertFalse((HUB / stale).exists(), f"{stale}: a second markdownlint config")

    def test_yaml_is_checked_never_formatted(self):
        self.assertIn("yamllint", hooks(HUB_CONFIG))
        rules = config(HUB / ".yamllint.yml")["rules"]
        for defect in ("key-duplicates", "anchors", "octal-values"):
            self.assertEqual(rules[defect], "enable", defect)
        for layout in ("indentation", "line-length", "comments"):
            self.assertEqual(rules[layout], "disable", layout)


class IgnoreTests(unittest.TestCase):
    def test_every_tool_skips_the_vendored_paths(self):
        top = re.compile(config(HUB_CONFIG)["exclude"])
        prettier = read(".prettierignore").splitlines()
        markdown = jsonc(read(".markdownlint-cli2.jsonc"))["ignores"]
        ruff = tomllib.loads(read("ruff.toml"))["extend-exclude"]
        yamllint = config(HUB / ".yamllint.yml")["ignore"].split()
        for path in VENDORED:
            self.assertTrue(top.match(path + "x.py"), f"pre-commit exclude: {path}")
            self.assertIn(path, prettier, f".prettierignore: {path}")
            self.assertIn(path + "**", markdown, f".markdownlint-cli2.jsonc: {path}")
            self.assertIn(path.rstrip("/"), ruff, f"ruff.toml: {path}")
            self.assertIn(path, yamllint, f".yamllint.yml: {path}")

    def test_submodules_and_kit_payloads_are_nobodys_to_format(self):
        self.assertIn("projects/*/", read(".prettierignore").splitlines())
        self.assertIn("templates/", read(".prettierignore").splitlines())
        ruff = tomllib.loads(read("ruff.toml"))["extend-exclude"]
        self.assertTrue({"projects", "templates"} <= set(ruff))
        self.assertTrue(re.compile(config(HUB_CONFIG)["exclude"]).match("templates/prose/archive/markdown-oneline-0.1.0.yml"))

    def test_generated_markdown_is_not_linted(self):
        ignores = jsonc(read(".markdownlint-cli2.jsonc"))["ignores"]
        for path in ("CATALOG.md", "CHANGELOG.md", "docs/README.md", "README.md", "PRD.md", "docs/DASH.md", "**/SCHEMA.md"):
            self.assertIn(path, ignores)

    @unittest.skipUnless(shutil.which("git") and (HUB / ".git").exists(), "not a git checkout")
    def test_every_hook_filter_matches_a_tracked_file(self):
        tracked = subprocess.run(["git", "-C", str(HUB), "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n")
        for hook_id, hook in hooks(HUB_CONFIG).items():
            for key in ("files", "exclude"):
                if key in hook:
                    rx = re.compile(hook[key])
                    self.assertTrue(any(rx.search(f) for f in tracked),
                                    f"{hook_id} `{key}: {hook[key]}` matches no tracked file: a filter for nothing")


class KitParityTests(unittest.TestCase):
    def test_the_kit_carries_the_hubs_pins(self):
        hub, kit = pins(HUB_CONFIG), pins(KIT / "pre-commit-config.yaml")
        self.assertEqual(kit, hub, "bump templates/lint/pre-commit-config.yaml with .pre-commit-config.yaml (and archive the outgoing kit shape)")

    def test_the_kit_carries_the_hubs_prettier_style(self):
        self.assertEqual((KIT / "prettierrc.json").read_bytes(), (HUB / ".prettierrc").read_bytes())

    def test_the_kit_carries_the_hubs_rule_sets(self):
        self.assertEqual(config(KIT / "yamllint.yml")["rules"], config(HUB / ".yamllint.yml")["rules"])
        self.assertEqual(jsonc((KIT / "markdownlint-cli2.jsonc").read_text(encoding="utf-8"))["config"],
                         jsonc(read(".markdownlint-cli2.jsonc"))["config"])

    def test_shared_hooks_take_the_same_arguments(self):
        hub, kit = hooks(HUB_CONFIG), hooks(KIT / "pre-commit-config.yaml")
        for hook_id in sorted(set(hub) & set(kit)):
            for key in ("args", "types_or", "entry", "additional_dependencies"):
                mine = hub[hook_id].get(key)
                if hook_id == "ruff-check" and key == "args":
                    # The hub names its own ruff.toml: templates/lint/ holds the
                    # kit's, and Ruff would read the nearest one for files there.
                    self.assertEqual(mine[:2], ["--config", "ruff.toml"])
                    mine = mine[2:]
                self.assertEqual(kit[hook_id].get(key), mine, f"{hook_id}.{key}")


class WorkflowTests(unittest.TestCase):
    def test_lint_yml_runs_every_hook_and_skips_only_real_ones(self):
        text = read(".github/workflows/lint.yml")
        self.assertIn("tools/lint_report.py", text)
        doc = yaml.safe_load(text)
        triggers = doc.get("on") or doc.get(True)
        self.assertEqual(triggers, {"pull_request": None}, "no paths: filter, so the check always reports")
        skipped = re.search(r"--skip (\S+)", text)
        for hook_id in (skipped.group(1).split(",") if skipped else []):
            self.assertIn(hook_id, hooks(HUB_CONFIG), f"lint.yml skips `{hook_id}`, which is not a hook")
        self.assertIn("vars.LINT_GATE == 'true'", text)
        self.assertNotIn("git push", text)
        self.assertFalse((HUB / ".github/workflows/prettier.yml").exists())

    def test_the_shared_gate_reports_by_default(self):
        doc = yaml.safe_load(read(".github/workflows/standard-ci.yml"))
        inputs = (doc.get("on") or doc.get(True))["workflow_call"]["inputs"]
        self.assertEqual(inputs["lint"]["default"], "report")
        step = next(s for s in doc["jobs"]["ci"]["steps"] if str(s.get("name", "")).startswith("Lint"))
        self.assertIn(".pre-commit-config.yaml", step["if"])
        self.assertEqual(step["continue-on-error"], "${{ inputs.lint != 'gate' }}")


if __name__ == "__main__":
    unittest.main()
