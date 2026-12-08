#!/usr/bin/env python3
"""Tests for tools/prettier_findings.py: `-U0` hunks become findings that meet
pr-review's fleet-findings contract (exactly six keys, a positive line in the
PR's version, the caps), and the summary names every file.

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
        self.assertEqual(len(found), 4)
        for f in found:
            self.assertEqual(set(f), {"path", "line", "rule", "severity", "message", "kind"})
            self.assertGreaterEqual(f["line"], 1)
            self.assertIn(f["severity"], ("error", "warning", "note"))
            self.assertTrue(1 <= len(f["message"]) <= 1000)
            self.assertFalse(f["path"].startswith("/"))
        self.assertEqual([f["kind"] for f in found], ["code", "docs", "docs", "docs"])
        self.assertIn("lines 10-12", found[2]["message"])
        self.assertIn("line 3 ", found[1]["message"])

    def test_caps(self):
        many = {f"f{i}.md": [(n, 1) for n in range(1, 30)] for i in range(60)}
        found = pf.findings(many)
        self.assertEqual(len(found), pf.TOTAL)
        self.assertEqual(sum(f["path"] == "f0.md" for f in found), pf.PER_FILE)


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
            self.assertEqual(len(lines), 4)
            self.assertEqual(json.loads(lines[0])["path"], ".github/workflows/x.yml")
            self.assertIn("`docs/GUIDE.md` | 3", summ.read_text())

    def test_clean_summary(self):
        self.assertIn("already formatted", pf.summary({}, 0))


if __name__ == "__main__":
    unittest.main()
