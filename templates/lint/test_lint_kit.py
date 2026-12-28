#!/usr/bin/env python3
"""Contract test for the lint kit. Run: python3 templates/lint/test_lint_kit.py"""
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
HUB = KIT.parents[1]
sys.path.insert(0, str(KIT))
import lint_kit  # noqa: E402
from lint_kit import align  # noqa: E402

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
        self.assertIn("rule.\n\n## Next\n\ny\n", out)

    def test_adds_the_section_when_there_is_none(self):
        out = align("# x\n\nprose\n")
        self.assertTrue(out.startswith("# x\n\nprose\n\n## Conventions\n\n- **Checks:**"))
        self.assertEqual(align(out), out)

    def test_leaves_everything_else(self):
        text = "## Conventions\n\nUse pre-commit. Subtrees are squashed.\n"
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

    def test_a_private_key_is_key_material_not_the_words(self):
        rx = re.compile(hooks(CONFIG)["private-key"]["entry"], re.M)
        head, body = "-----BEGIN {}PRIVATE KEY-----", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIB"
        for text in (head.format("") + "\n" + body, head.format("RSA ") + "\r\n" + body, '"' + head.format("") + "\\n" + body,
                     head.format("RSA ") + "\nProc-Type: 4,ENCRYPTED\n\n" + body,
                     head.format("PGP ").replace("KEY", "KEY BLOCK") + "\n\n" + body):
            self.assertTrue(rx.search(text), text)
        for text in (head.format("").strip("-") + '" in source', head.format("") + "\\nx\\n-----END PRIVATE KEY-----",
                     "hands you a key (`" + head.format("RSA ") + "`), which must be converted before use"):
            self.assertFalse(rx.search(text), text)

    def test_no_rule_refuses_the_docs_index_the_hub_generates(self):
        source = (HUB / "tools/docs_index.py").read_text(encoding="utf-8")
        self.assertIn('"# %s documentation', source)
        self.assertIn('"### Repository root"', source)  # an h3 straight after the h1
        self.assertIn("MD001", hooks(CONFIG)["markdownlint"]["args"])

    def test_a_template_is_not_checked_as_the_language_of_its_extension(self):
        self.assertTrue(re.search(hooks(CONFIG)["check-yaml"]["exclude"], "charts/app/templates/deployment.yaml"))
        self.assertFalse(re.search(hooks(CONFIG)["check-yaml"]["exclude"], "charts/app/values.yaml"))
        files = {"search.json": ("---\nlayout: none\n---\n[]\n", False), "wiki.json": ("{% for p in site.pages %}\n", False),
                 "deploy.yaml": ("{{- if .Values.on }}\n", False), "a b.json": ("{}\n", True), "docs.yaml": ("---\na: 1\n", True),
                 "view.jsx": ("<i style={{ top: 0 }} />\n", True)}
        entry = shlex.split(hooks(CONFIG)["prettier"]["entry"])
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp, "bin/prettier")
            stub.parent.mkdir()
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            stub.chmod(0o755)
            for name, (text, _) in files.items():
                Path(tmp, name).write_text(text)
            env = {**os.environ, "PATH": f"{stub.parent}:{os.environ['PATH']}"}
            run = subprocess.run([*entry, *files], cwd=tmp, env=env, capture_output=True, text=True, check=True).stdout.splitlines()
            self.assertEqual({n for n in files if n in run}, {n for n, (_, formatted) in files.items() if formatted})
            only = subprocess.run([*entry, "search.json"], cwd=tmp, env=env, capture_output=True, text=True, check=True).stdout
            self.assertEqual(only, "", "Prettier must not run with no file left: it would read the whole directory")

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

    LINT = yaml.safe_load((HUB / ".github/workflows/standard-lint.yml").read_text(encoding="utf-8"))

    def run_gate(self, config, **env):
        step = next(s for s in self.WF["jobs"]["ci"]["steps"] if s.get("name") == "Require at least one test")
        with tempfile.TemporaryDirectory() as tmp:
            if config:
                (Path(tmp) / ".pre-commit-config.yaml").write_text(config, encoding="utf-8")
            return subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], env={"PATH": "/usr/bin:/bin", **env},
                                  cwd=tmp, capture_output=True, text=True, timeout=30)

    def test_no_test_fails_a_repo_that_carries_the_kit_and_warns_any_other(self):
        self.assertEqual(self.run_gate(lint_kit.render([]), TESTS_RAN="true").returncode, 0)
        self.assertEqual(self.run_gate(lint_kit.render([])).returncode, 1)
        for config in ("", "repos: []\n"):
            told = self.run_gate(config)
            self.assertEqual(told.returncode, 0)
            self.assertIn("::warning::", told.stdout)

    def test_nothing_switches_the_checks_off(self):
        """No input, variable or job condition: the kit's stamp in the repo is the only thing that decides."""
        self.assertEqual(self.WF["jobs"]["lint"], {"uses": "./.github/workflows/standard-lint.yml"})
        self.assertIsNone(self.LINT[True]["workflow_call"])
        self.assertNotIn("if", self.LINT["jobs"]["hooks"])
        script = self.LINT["jobs"]["hooks"]["steps"][-1]["run"]
        self.assertIn("grep -q '^# kit: lint v' .pre-commit-config.yaml", script)


class Apply(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def put(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", name], check=True)

    def test_replaces_a_repos_own_files_and_then_changes_nothing(self):
        self.put(".pre-commit-config.yaml", "repos: []\n")
        self.put(".prettierrc.json", "{}\n")
        self.put(".markdownlint.json", "{}\n")
        self.put("app.py", "x = 1\n")
        self.put("AGENTS.md", AGENTS)
        self.assertFalse(lint_kit.check(self.repo)[0])
        self.assertEqual(set(lint_kit.apply(self.repo)),
                         {".pre-commit-config.yaml", ".prettierrc.json removed", ".markdownlint.json removed", ".prettierrc", "ruff.toml", "AGENTS.md"})
        self.assertEqual(lint_kit.check(self.repo), (True, ""))
        self.assertEqual(lint_kit.apply(self.repo), [])

    def test_ruff_settings_only_where_there_is_python_without_them(self):
        self.put("tools/docs_index.py", "x = 1\n")  # the hub's, not the repo's
        self.assertNotIn("ruff.toml", lint_kit.apply(self.repo))
        self.put("app.py", "x = 1\n")
        self.put("pyproject.toml", "[tool.ruff]\nline-length = 88\n")
        self.assertNotIn("ruff.toml", lint_kit.apply(self.repo))

    def test_an_extension_does_not_ship_the_kit(self):
        self.put(".vscodeignore", "src/**\n.pre-commit-config.yaml")
        self.put("app.py", "x = 1\n")
        self.assertIn(".vscodeignore", lint_kit.apply(self.repo))
        self.assertEqual((self.repo / ".vscodeignore").read_text(encoding="utf-8"), "src/**\n.pre-commit-config.yaml\nruff.toml\n")
        self.assertEqual(lint_kit.apply(self.repo), [])

    def test_a_repo_lists_paths_and_cannot_change_a_rule(self):
        self.put(".github/lint-exclude", "# recordings a test compares byte for byte\ntests/recordings/.*\n")
        lint_kit.apply(self.repo)
        config = yaml.safe_load((self.repo / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
        rx = re.compile(config["exclude"])
        self.assertTrue(rx.search("tests/recordings/a.json"))
        self.assertTrue(rx.search("CHANGELOG.md"))
        self.assertFalse(rx.search("tests/test_a.py"))
        self.assertEqual(config["repos"], CONFIG["repos"])
        self.assertEqual(lint_kit.check(self.repo), (True, ""))
        path = self.repo / ".pre-commit-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("--severity=warning", "--severity=error"), encoding="utf-8")
        ok, detail = lint_kit.check(self.repo)
        self.assertFalse(ok)
        self.assertIn("edited by hand", detail)

    def test_an_exclude_that_covers_everything_is_refused(self):
        for pattern in (".*", "^.*$", ".+", "a b"):
            self.put(".github/lint-exclude", pattern + "\n")
            with self.assertRaises(ValueError):
                lint_kit.apply(self.repo)


if __name__ == "__main__":
    unittest.main()
