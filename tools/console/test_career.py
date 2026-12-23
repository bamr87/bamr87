#!/usr/bin/env python3
"""_data/career.yml, the facts behind the interactive profile pages: every id it
names exists, the long form tells the same career, and nothing private is in it."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import site_docs  # noqa: E402

PROFILE = site_docs.REPO_ROOT / "pages" / "profile"


class CareerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = site_docs.data("career")

    def test_schema(self):
        self.assertEqual(self.doc["schema"], "career/v1")

    def test_every_reference_resolves(self):
        d, themes = self.doc, set(self.doc["themes"])
        roles, services = {r["id"] for r in d["roles"]}, {s["id"] for s in d["services"]}
        self.assertEqual(len(roles), len(d["roles"]), "a role id is used twice")
        for r in d["roles"]:
            self.assertLessEqual({h["theme"] for h in r["highlights"]} | set(r.get("projects", {})), themes, r["id"])
        for c in d["path"]:
            self.assertLessEqual(set(c["roles"]), roles, c["title"])
        for x in d["problems"] + d["cases"]:
            self.assertTrue(x["services"])
            self.assertLessEqual(set(x["services"]), services, x["text"])

    def test_dates_read_and_run_forward(self):
        for r in self.doc["roles"]:
            for key in ("start", "end"):
                if key in r:
                    self.assertRegex(r[key], r"^\d{4}-(0[1-9]|1[0-2])$", r["id"])
            self.assertLessEqual(r["start"], r.get("end", "9999-12"), r["id"])

    def test_the_long_form_names_the_same_employers_and_answers(self):
        experience = (PROFILE / "experience.md").read_text(encoding="utf-8")
        for r in self.doc["roles"]:
            self.assertIn(r["company"], experience)
        self.assertIn(self.doc["contact"]["work"], (PROFILE / "contact.md").read_text(encoding="utf-8"))

    def test_no_phone_number_is_published(self):
        texts = [(site_docs.DATA / "career.yml")] + sorted(PROFILE.glob("*.md"))
        for path in texts:
            self.assertIsNone(re.search(r"\d{3}\D{0,2}\d{3}[-. ]\d{4}", path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()
