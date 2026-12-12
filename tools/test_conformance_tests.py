#!/usr/bin/env python3
"""Fixture tests for UPS-QA-10 ("tests present") in tools/conformance.py: each
stack's test-file convention passes it, and a repo with no tests still fails.
Go keeps `*_test.go` beside the code with no tests directory, which the check
once missed (netprobe, issue #1002). Offline, no pytest:

    python3 tools/test_conformance_tests.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conformance as c  # noqa: E402

HUB = Path(__file__).resolve().parent.parent
ROW = "UPS-QA-10"


def verdict(files: dict[str, str]) -> tuple:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, body in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        r = c.Repo(root, HUB)
        r.registry_entry = {"name": "x"}
        return c.CHECKS[ROW](r, ["app"])


class TestsPresent(unittest.TestCase):
    def test_each_stack_convention_passes(self):
        cases = {
            "go at the root": {"go.mod": "module x\n", "main.go": "package main\n", "main_test.go": "package main\n"},
            "go in a package": {"go.mod": "module x\n", "pkg/probe/probe_test.go": "package probe\n"},
            "rust tests dir": {"Cargo.toml": "[package]\n", "tests/it.rs": "#[test] fn t() {}\n"},
            "java": {"pom.xml": "<project/>\n", "src/test/java/x/AppTest.java": "class AppTest {}\n"},
            "java, Spring's plural": {"pom.xml": "<project/>\n", "src/test/java/x/DemoApplicationTests.java": "class DemoApplicationTests {}\n"},
            "kotlin": {"build.gradle.kts": "\n", "app/src/test/kotlin/x/FooTest.kt": "class FooTest\n"},
            "kotlin, plural": {"build.gradle.kts": "\n", "app/src/test/kotlin/x/FooTests.kt": "class FooTests\n"},
            "go in a tests dir, any name": {"go.mod": "module x\n", "test/e2e/run.go": "package e2e\n"},
            "kotlin in a tests dir, any name": {"build.gradle.kts": "\n", "tests/Smoke.kt": "class Smoke\n"},
            "python": {"tests/test_app.py": "def test(): pass\n"},
            "js": {"package.json": "{}", "src/app.test.js": "test('x', () => {})\n"},
        }
        for name, files in cases.items():
            with self.subTest(name):
                self.assertTrue(verdict(files)[0], f"{name}: {verdict(files)}")

    def test_a_repo_without_tests_still_fails(self):
        ok, why = verdict({"go.mod": "module x\n", "main.go": "package main\n", "README.md": "# x\n"})[:2]
        self.assertFalse(ok)
        self.assertIn("no test files", why)


if __name__ == "__main__":
    unittest.main()
