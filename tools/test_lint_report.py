#!/usr/bin/env python3
"""Tests for tools/lint_report.py: the hook list comes from the config, a hook
that rewrites is a format finding and one that fails without rewriting is a
defect, both meet pr-review's fleet-findings contract (exactly six keys, a
positive line in the PR's version, the caps), the tree is restored between
hooks, and only --gate turns a defect into a failing exit.

Usage: python3 tools/test_lint_report.py   (run by python-tests.yml and run-all-tests.sh)
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_report as lr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

BEFORE = 'const a = "x"\n\n\none(\n  two\n)\nlast\n'
AFTER = "// header\nconst a = 'x';\n\n\none(two);\nlast\n"

RUFF = "tools/x.py:12:5: F821 Undefined name `Job`\nFound 1 error.\n"
YAMLLINT = '_data/a.yml:4:3: [error] duplication of key "name" in mapping (key-duplicates)\n'
ACTIONLINT = '.github/workflows/w.yml:9:15: property "foo" is not defined [expression]\n'
MARKDOWNLINT = "docs/GUIDE.md:25:346 error MD056/table-column-count Table column count [Expected: 2]\n"
SHELLCHECK = """\
In tools/x.sh line 7:
alias a="${B}/x"
         ^--^ SC2139 (warning): This expands when defined, not when used.

For more information:
"""


class FakeRun:
    """Stands in for `sh`: each pre-commit call pops (exit code, output, {path: new text to write})."""

    def __init__(self, steps):
        self.steps, self.calls = list(steps), []

    def __call__(self, cmd):
        self.calls.append(cmd)
        rc, out, writes = self.steps.pop(0)
        for path, text in writes.items():
            Path(path).write_text(text)
        return rc, out


class InTmp(unittest.TestCase):
    def setUp(self):
        self._cwd, self._tmp = os.getcwd(), tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        for d in ("web", "tools"):
            Path(d).mkdir()
        Path("web/app.ts").write_text(BEFORE)
        Path("tools/x.py").write_text("x\n")

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()


class ConfigTests(unittest.TestCase):
    def test_hook_ids_in_order_once(self):
        text = "repos:\n  - repo: x\n    hooks:\n      - id: a\n      - id: b-c\n  - repo: local\n    hooks:\n      - id: a\n"
        self.assertEqual(lr.hook_ids(text), ["a", "b-c"])

    def test_reads_the_hubs_own_config(self):
        ids = lr.hook_ids((ROOT / ".pre-commit-config.yaml").read_text())
        for hook in ("prettier", "ruff-check", "yamllint", "actionlint", "markdownlint-cli2", "shellcheck"):
            self.assertIn(hook, ids)


class ParseTests(unittest.TestCase):
    def test_spans_in_the_prs_version(self):
        # line 1 replaced, an insertion before it anchored on line 1, lines 4-6 replaced
        self.assertEqual(lr.changed_spans(BEFORE, AFTER), [(1, 1), (4, 3)])
        self.assertEqual(lr.changed_spans("a\nb\n", "a\nb\nc\n"), [(2, 0)])
        self.assertEqual(lr.changed_spans("a\n", "a"), [(1, 0)])

    def test_defects_from_each_tool(self):
        files = ["tools/x.py", "_data/a.yml", ".github/workflows/w.yml", "docs/GUIDE.md", "tools/x.sh"]
        got = lr.parse_defects(RUFF + YAMLLINT + ACTIONLINT + MARKDOWNLINT + SHELLCHECK, files)
        self.assertEqual([(p, n) for p, n, _ in got], [
            ("tools/x.py", 12), ("_data/a.yml", 4), (".github/workflows/w.yml", 9), ("docs/GUIDE.md", 25), ("tools/x.sh", 7)])
        self.assertIn("F821", got[0][2])
        self.assertTrue(got[4][2].startswith("SC2139"))

    def test_a_message_with_no_line_is_anchored_on_line_one(self):
        got = lr.parse_defects("a.json: Failed to json decode (Expecting value: line 1 column 9)\n", ["a.json"])
        self.assertEqual(got, [("a.json", 1, "Failed to json decode (Expecting value: line 1 column 9)")])

    def test_a_located_line_about_another_file_is_not_a_finding(self):
        self.assertEqual(lr.parse_defects("other.py:1:1: F401 unused\nnote: 3:4: nope\n", ["tools/x.py"]), [])

    def test_ansi_colour_is_stripped(self):
        got = lr.parse_defects("\x1b[1mtools/x.py\x1b[0m:3:1: E999 bad\n", ["tools/x.py"])
        self.assertEqual(got, [("tools/x.py", 3, "E999 bad")])


class FindingsTests(unittest.TestCase):
    def _contract(self, found):
        for f in found:
            self.assertEqual(set(f), {"path", "line", "rule", "severity", "message", "kind"})
            self.assertGreaterEqual(f["line"], 1)
            self.assertIn(f["severity"], ("error", "warning", "note"))
            self.assertTrue(1 <= len(f["message"]) <= 1000)
            self.assertFalse(f["path"].startswith("/"))
            self.assertRegex(f["rule"], r"^[A-Za-z0-9._:/-]{1,80}$")

    def test_format_findings(self):
        found = lr.format_findings("prettier", {"web/app.ts": [(1, 1), (4, 3)], "docs/GUIDE.md": [(7, 0)]})
        self._contract(found)
        self.assertEqual([(f["path"], f["line"], f["kind"], f["severity"]) for f in found], [
            ("docs/GUIDE.md", 7, "docs", "warning"), ("web/app.ts", 1, "code", "warning"), ("web/app.ts", 4, "code", "warning")])
        self.assertIn("lines 4-6", found[2]["message"])
        self.assertIn("pre-commit run prettier --files web/app.ts", found[1]["message"])

    def test_defect_findings_are_errors_and_capped_per_file(self):
        found = lr.defect_findings("ruff-check", [("tools/x.py", n, "F401 unused " + "x" * 2000) for n in range(1, 30)])
        self._contract(found)
        self.assertEqual(len(found), lr.PER_FILE)
        self.assertEqual({f["severity"] for f in found}, {"error"})


class RunHookTests(InTmp):
    def test_pass(self):
        run = FakeRun([(0, "", {})])
        self.assertEqual(lr.run_hook("prettier", ["web/app.ts"], run)["status"], "pass")
        self.assertEqual(len(run.calls), 1)

    def test_a_rewrite_is_a_format_finding_and_the_file_is_put_back(self):
        run = FakeRun([(1, "files were modified", {"web/app.ts": AFTER}), (0, "", {})])
        got = lr.run_hook("prettier", ["web/app.ts", "tools/x.py"], run)
        self.assertEqual((got["status"], got["defects"]), ("format", []))
        self.assertEqual(got["hunks"], {"web/app.ts": [(1, 1), (4, 3)]})
        self.assertEqual(Path("web/app.ts").read_text(), BEFORE)

    def test_a_failure_with_no_rewrite_is_a_defect(self):
        run = FakeRun([(1, RUFF, {})])
        got = lr.run_hook("ruff-check", ["tools/x.py"], run)
        self.assertEqual(got["status"], "defect")
        self.assertEqual(got["defects"], [("tools/x.py", 12, "F821 Undefined name `Job`")])
        self.assertEqual(len(run.calls), 1)

    def test_what_still_fails_after_the_fix_is_a_defect_too(self):
        run = FakeRun([(1, "fixed 2\n" + RUFF, {"tools/x.py": "y\n"}), (1, RUFF, {})])
        got = lr.run_hook("ruff-check", ["tools/x.py"], run)
        self.assertEqual(got["status"], "format")
        self.assertEqual(len(got["defects"]), 1)
        self.assertEqual(Path("tools/x.py").read_text(), "x\n")

    def test_a_defect_with_no_located_line_still_counts(self):
        run = FakeRun([(1, "Failed, and named no file", {})])
        got = lr.run_hook("check-json", ["tools/x.py"], run)
        self.assertEqual((got["status"], got["defects"]), ("defect", []))

    def test_an_environment_that_will_not_install_is_an_error_not_a_defect(self):
        run = FakeRun([(3, "An unexpected error has occurred", {})])
        self.assertEqual(lr.run_hook("prettier", ["web/app.ts"], run)["status"], "error")


class MainTests(InTmp):
    def _main(self, steps, extra=()):
        Path("changed.txt").write_text("web/app.ts\ntools/x.py\ngone.md\n")
        Path("cfg.yaml").write_text("repos:\n  - repo: local\n    hooks:\n      - id: prettier\n      - id: ruff-check\n      - id: unwrap-prose\n")
        run = FakeRun(steps)
        rc = lr.main(["--files-from", "changed.txt", "--findings", "f.jsonl", "--summary", "s.md",
                      "--config", "cfg.yaml", "--skip", "unwrap-prose", *extra], run)
        lines = [json.loads(line) for line in Path("f.jsonl").read_text().splitlines()]
        return rc, lines, Path("s.md").read_text(), run

    def test_reports_both_kinds_defects_first_and_stays_green_without_the_gate(self):
        rc, lines, summ, run = self._main([(1, "modified", {"web/app.ts": AFTER}), (0, "", {}), (1, RUFF, {})])
        self.assertEqual(rc, 0)
        self.assertEqual([f["rule"] for f in lines], ["ruff-check", "prettier", "prettier"])
        self.assertEqual(lines[0]["severity"], "error")
        self.assertIn("| `prettier` | would reformat |", summ)
        self.assertIn("| `ruff-check` | **defect** |", summ)
        self.assertIn("do not fail this check yet", summ)
        # A file the pull request deleted is never passed to a hook, and a skipped hook never runs.
        self.assertTrue(all("gone.md" not in c and c[2] != "unwrap-prose" for c in run.calls))

    def test_the_gate_fails_on_a_defect_only(self):
        rc, _lines, summ, _run = self._main([(0, "", {}), (1, RUFF, {})], ["--gate"])
        self.assertEqual(rc, 1)
        self.assertIn("A defect fails this check.", summ)
        rc, lines, _summ, _run = self._main([(1, "modified", {"web/app.ts": AFTER}), (0, "", {}), (0, "", {})], ["--gate"])
        self.assertEqual((rc, len(lines)), (0, 2))

    def test_clean(self):
        rc, lines, summ, _run = self._main([(0, "", {}), (0, "", {})])
        self.assertEqual((rc, lines), (0, []))
        self.assertIn("Every hook passed", summ)


if __name__ == "__main__":
    unittest.main()
