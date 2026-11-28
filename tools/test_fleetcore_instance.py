#!/usr/bin/env python3
"""Tests for tools/fleetcore/instance.py — the two roots of ADR 0011 decision 1:
the framework this checkout is, and the instance whose data a surface shows.
Offline, no pytest:  python3 tools/test_fleetcore_instance.py"""
from __future__ import annotations

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import instance as fi  # noqa: E402

HUB = Path(__file__).resolve().parent.parent

OVERLAY = textwrap.dedent("""\
    hub:
      repo: acme/.github
      owners: [acme]
      bot_name: acme-bot
    switches:
      acme/site: {evolve: false}
    budget:
      monthly_usd: 5
""")
REGISTRY = "- {name: site, repo_url: https://github.com/acme/site}\n"


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.inst = Path(self.tmp.name).resolve()
        (self.inst / "_data").mkdir()
        (self.inst / "_data" / "fleet.yml").write_text(OVERLAY)
        (self.inst / "_data" / "projects.yml").write_text(REGISTRY)

    def tearDown(self):
        self.tmp.cleanup()


class RootTests(Fixture):
    def test_default_is_this_checkout(self):
        self.assertEqual(fi.root({}), fi.FRAMEWORK)
        self.assertTrue(fi.is_framework(fi.FRAMEWORK))

    def test_fleet_home_names_the_instance(self):
        self.assertEqual(fi.root({"FLEET_HOME": str(self.inst)}), self.inst)
        self.assertFalse(fi.is_framework(self.inst))


class DataTests(Fixture):
    def test_instance_data_is_never_borrowed_from_the_framework(self):
        self.assertEqual(fi.data_path("projects.yml", self.inst), self.inst / "_data" / "projects.yml")
        # the instance has no snapshot: it is absent, not bamr87's
        self.assertIsNone(fi.load("fleet_triage.yml", self.inst))
        self.assertIsNone(fi.load("profile.yml", self.inst))
        self.assertEqual(fi.load("projects.yml", self.inst)[0]["name"], "site")

    def test_framework_data_comes_from_this_checkout(self):
        self.assertEqual(fi.data_path("specs.yml", self.inst), fi.FRAMEWORK / "_data" / "specs.yml")
        self.assertEqual(fi.data_path("voices/voices.yml", self.inst), fi.FRAMEWORK / "_data" / "voices" / "voices.yml")


class SettingsTests(Fixture):
    def test_overlay_over_defaults_without_the_frameworks_instance_blocks(self):
        merged = fi.settings(self.inst)
        self.assertEqual(merged["hub"], {"repo": "acme/.github", "owners": ["acme"], "bot_name": "acme-bot"})
        self.assertEqual(merged["switches"], {"acme/site": {"evolve": False}})
        self.assertEqual(merged["budget"]["monthly_usd"], 5)               # overlay wins
        framework = fi._yaml(fi.FRAMEWORK / "_data" / "fleet.yml")
        self.assertEqual(merged.get("toolchain"), framework.get("toolchain"))  # defaults kept
        for key in ("nodes", "content", "api_keys"):                       # never borrowed
            self.assertNotIn(key, merged)

    def test_this_checkout_reads_its_own_file_unchanged(self):
        self.assertEqual(fi.settings(fi.FRAMEWORK), fi._yaml(fi.FRAMEWORK / "_data" / "fleet.yml"))

    def test_identity_and_description(self):
        ident = fi.identity(self.inst)
        self.assertEqual((ident.repo, ident.owners, ident.bot_name), ("acme/.github", ("acme",), "acme-bot"))
        self.assertTrue(ident.owned("https://github.com/acme/site"))
        self.assertFalse(ident.owned("bamr87/bamr87"))
        doc = fi.describe(self.inst)
        self.assertEqual((doc["schema"], doc["title"], doc["is_framework"]),
                         ("fleet-instance/v1", "acme Harness Console", False))

    def test_this_checkout_is_still_bamr87(self):
        self.assertEqual(fi.describe(fi.FRAMEWORK)["title"], "bamr87 Harness Console")


if __name__ == "__main__":
    unittest.main()
