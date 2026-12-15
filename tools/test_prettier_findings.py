#!/usr/bin/env python3
"""Tests for tools/prettier_findings.py: `-U0` hunks become findings that meet
pr-review's fleet-findings contract (exactly six keys, a positive line in the
PR's version, the cap), one per unformatted file under a whole-file rule, and
the summary names every file and its hunk count.

Usage: python3 tools/test_prettier_findings.py   (run by python-tests.yml and run-all-tests.sh)
"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prettier_findings as pf  # noqa: E402

DIFF = """\
diff --git a/docs/GUIDE.md b/docs/GUIDE.md
index 1111111..2222222 100644
--- a/docs/GUIDE.md
+++ b/docs/GUIDE.md
@@ -3 +3 @@ Intro
-Some *emphasis* here.
+Some _emphasis_ here.
@@ -10,3 +10,2 @@ Usage
-- one
-- two
-- three
+- one two three
+- four
@@ -0,0 +1 @@
+<!-- header -->
diff --git a/.github/workflows/x.yml b/.github/workflows/x.yml
--- a/.github/workflows/x.yml
+++ b/.github/workflows/x.yml
@@ -7,0 +8,1 @@ jobs:
+
"""


class ParseTests(unittest.TestCase):
    def test_hunks_in_the_prs_version(self):
        self.assertEqual(pf.parse_hunks(DIFF), {
            "docs/GUIDE.md": [(3, 1), (10, 3), (1, 0)],
            ".github/workflows/x.yml": [(7, 0)],
        })

    def test_empty_diff(self):
        self.assertEqual(pf.parse_hunks(""), {})


class FindingsTests(unittest.TestCase):
    def test_contract(self):
        found = pf.findings(pf.parse_hunks(DIFF))
        self.assertEqual(len(found), 2)
        for f in found:
            self.assertEqual(set(f), {"path", "line", "rule", "severity", "message", "kind"})
            self.assertGreaterEqual(f["line"], 1)
            self.assertIn(f["severity"], ("error", "warning", "note"))
            self.assertTrue(1 <= len(f["message"]) <= 1000)
            self.assertFalse(f["path"].startswith("/"))
            self.assertTrue(f["rule"].endswith(":file"), "pr-review keys a :file rule without its line")
        self.assertEqual([f["kind"] for f in found], ["code", "docs"])

    def test_one_finding_per_file_on_its_first_rewritten_line(self):
        """#1224: promote.yml's 8 hunks were 8 inline reviews; a file is one finding now."""
        found = {f["path"]: f for f in pf.findings(pf.parse_hunks(DIFF))}
        guide = found["docs/GUIDE.md"]
        self.assertEqual(guide["line"], 1, "the first line Prettier rewrites, whatever order the hunks came in")
        self.assertIn("in 3 places (line 1, line 3, lines 10-12)", guide["message"])
        self.assertIn("Run: pre-commit run prettier --files docs/GUIDE.md", guide["message"])
        self.assertIn("in 1 place (line 7)", found[".github/workflows/x.yml"]["message"])

    def test_a_file_with_many_hunks_names_a_few_and_counts_the_rest(self):
        [f] = pf.findings({"w/promote.yml": [(n * 10, 1) for n in range(1, 30)]})
        self.assertEqual(f["line"], 10)
        self.assertIn("in 29 places", f["message"])
        self.assertIn(f"and {29 - pf.SHOWN} more", f["message"])
        long_path = "d/" * 255 + "x.md"  # 514 characters: past pr-review's path limit, the message still fits
        [f] = pf.findings({long_path: [(n * 10_000_000, 5) for n in range(1, 30)]})
        self.assertLessEqual(len(f["message"]), 1000)

    def test_the_key_does_not_move_with_the_first_line(self):
        a = pf.findings({"a.md": [(3, 1), (9, 2)]})[0]
        b = pf.findings({"a.md": [(5, 1), (11, 2)]})[0]  # two lines added above both hunks
        self.assertEqual((a["path"], a["rule"]), (b["path"], b["rule"]))
        self.assertNotEqual(a["line"], b["line"])

    def test_cap(self):
        many = {f"f{i:03}.md": [(n, 1) for n in range(1, 30)] for i in range(pf.TOTAL + 60)}
        found = pf.findings(many)
        self.assertEqual(len(found), pf.TOTAL)
        self.assertEqual(len({f["path"] for f in found}), pf.TOTAL, "one per file")


class MainTests(unittest.TestCase):
    def test_writes_jsonl_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, summ = Path(tmp, "f.jsonl"), Path(tmp, "s.md")
            sys.stdin = io.StringIO(DIFF)
            try:
                pf.main(["--findings", str(out), "--summary", str(summ)])
            finally:
                sys.stdin = sys.__stdin__
            lines = out.read_text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0])["path"], ".github/workflows/x.yml")
            text = summ.read_text()
            self.assertIn("| `docs/GUIDE.md` | 3 | 1 |", text, "every file, its hunk count and its first line")
            self.assertIn("| `.github/workflows/x.yml` | 1 | 7 |", text)
            self.assertNotIn("past the cap", text)

    def test_summary_lists_every_file_past_the_cap(self):
        many = {f"f{i:03}.md": [(1, 1)] for i in range(pf.TOTAL + 2)}
        text = pf.summary(many, len(pf.findings(many)))
        self.assertEqual(text.count(".md` |"), pf.TOTAL + 2)
        self.assertIn("2 more file(s) past the cap", text)

    def test_clean_summary(self):
        self.assertIn("already formatted", pf.summary({}, 0))


if __name__ == "__main__":
    unittest.main()
