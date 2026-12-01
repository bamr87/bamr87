#!/usr/bin/env python3
"""The framework's side of instance alignment (ADR 0011): what `tools/dash init`
generates must pass `fleetcore.instance check`, `upgrade` must move an
instance's untouched kit files and leave edited ones, and the checker must
catch the drifts it exists for. A framework change that would break a fresh
instance fails here, before any instance pins it.
Offline, no pytest:  python3 tools/test_instance_kit.py"""
from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import instance_kit as kit  # noqa: E402
from fleetcore import instance as fi  # noqa: E402

import yaml  # noqa: E402

OWNER = "bash-365"   # an owner the framework's registry lists: the contract runs on real rows


def run(*argv: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = kit.main(list(argv))
    assert rc == 0, buf.getvalue()
    return buf.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.inst = Path(self.tmp.name) / "instance"
        run("init", "--owner", OWNER, "--name", "Test Org", "--site", "https://example.org",
            "--out", str(self.inst), "--write")

    def tearDown(self):
        self.tmp.cleanup()

    def codes(self, level: str | None = None) -> list[str]:
        return [f["code"] for f in fi.check(self.inst) if level is None or f["level"] == level]


class InitTests(Fixture):
    def test_a_fresh_instance_is_aligned(self):
        self.assertEqual(self.codes("error"), [])
        self.assertEqual(self.codes("warn"), [])

    def test_it_holds_the_owners_rows_and_the_pin(self):
        rows = yaml.safe_load((self.inst / "_data" / "projects.yml").read_text())
        self.assertTrue(rows)
        self.assertTrue(all(fi._slug(r["repo_url"]).startswith(f"{OWNER}/") for r in rows))
        self.assertFalse(any("submodule_path" in r for r in rows))
        pin = yaml.safe_load((self.inst / "_data" / "fleet.yml").read_text())["framework"]
        self.assertEqual(pin, {"repo": kit.framework_repo(), "ref": "v2", "kit": fi.kit_version()})
        caller = (self.inst / ".github" / "workflows" / "instance-check.yml").read_text()
        self.assertIn(f"instance-check.yml@v2", caller)
        self.assertNotIn("__", caller)  # every placeholder answered
        self.assertIn("AUTO:projects START", (self.inst / "profile" / "README.md").read_text())

    def test_dry_run_writes_nothing_and_init_never_overwrites(self):
        other = Path(self.tmp.name) / "dry"
        run("init", "--owner", OWNER, "--out", str(other))
        self.assertFalse(other.exists())
        (self.inst / "_data" / "profile.yml").write_text("name: Mine\n")
        out = run("init", "--owner", OWNER, "--out", str(self.inst), "--write")
        self.assertIn("keep", out)
        self.assertEqual((self.inst / "_data" / "profile.yml").read_text(), "name: Mine\n")

    def test_an_unknown_repo_is_refused(self):
        with self.assertRaises(SystemExit):
            run("init", "--owner", OWNER, "--repo", "nobody/nothing", "--out", str(Path(self.tmp.name) / "x"))


class CheckTests(Fixture):
    def test_an_unknown_setting_is_an_error(self):
        p = self.inst / "_data" / "fleet.yml"
        p.write_text(p.read_text() + "bugdet:\n  monthly_usd: 5\n")
        self.assertIn("settings-unknown-key", self.codes("error"))

    def test_a_row_that_disagrees_with_the_frameworks_is_drift(self):
        p = self.inst / "_data" / "projects.yml"
        rows = yaml.safe_load(p.read_text())
        rows[0]["description"] = "edited only here"
        p.write_text(yaml.safe_dump(rows, sort_keys=False))
        self.assertIn("registry-diverged", self.codes("warn"))

    def test_a_malformed_or_duplicate_row_is_an_error(self):
        p = self.inst / "_data" / "projects.yml"
        rows = yaml.safe_load(p.read_text())
        p.write_text(yaml.safe_dump(rows + [rows[0], {"name": "half"}], sort_keys=False))
        self.assertIn("registry-duplicate", self.codes("error"))
        self.assertIn("registry-row", self.codes("error"))

    def test_an_old_kit_and_a_missing_pin_are_drift(self):
        with mock.patch.object(fi, "kit_version", return_value="9.0.0"):
            self.assertIn("kit-behind", self.codes("warn"))
        p = self.inst / "_data" / "fleet.yml"
        p.write_text(p.read_text().split("framework:")[0])
        self.assertIn("framework-pin", self.codes("warn"))

    def test_strict_fails_on_warnings(self):
        p = self.inst / "_data" / "projects.yml"
        rows = yaml.safe_load(p.read_text())
        rows[0]["status"] = "archived-here"
        p.write_text(yaml.safe_dump(rows, sort_keys=False))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fi.main(["check", "--instance", str(self.inst)]), 0)
            self.assertEqual(fi.main(["check", "--instance", str(self.inst), "--strict"]), 1)


class UpgradeTests(Fixture):
    """A kit release: 0.1.0 is archived, the kit moves to 0.2.0 with a changed .gitignore."""

    def setUp(self):
        super().setUp()
        self.kit = Path(self.tmp.name) / "kit"
        shutil.copytree(kit.KIT, self.kit)
        shutil.copytree(kit.KIT, self.kit / "archive" / fi.kit_version())
        (self.kit / "gitignore").write_text((self.kit / "gitignore").read_text() + "*.local\n")
        self.patches = [mock.patch.object(kit, "KIT", self.kit),
                        mock.patch.object(fi, "kit_version", return_value="0.2.0")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def test_untouched_files_move_edited_ones_are_named_and_kept(self):
        caller = self.inst / ".github" / "workflows" / "instance-check.yml"
        caller.write_text(caller.read_text() + "# a local edit\n")
        self.assertIn("kit-behind", self.codes("warn"))
        out = run("upgrade", "--instance", str(self.inst), "--write")
        self.assertIn("*.local", (self.inst / ".gitignore").read_text())
        self.assertIn("v0.2.0", (self.inst / ".gitignore").read_text())
        self.assertIn("# a local edit", caller.read_text())
        self.assertIn("skip", out)
        self.assertEqual(yaml.safe_load((self.inst / "_data" / "fleet.yml").read_text())["framework"]["kit"], "0.2.0")
        self.assertNotIn("kit-behind", self.codes())

    def test_ref_moves_only_when_asked_and_the_project_list_follows_the_registry(self):
        p = self.inst / "_data" / "projects.yml"
        rows = yaml.safe_load(p.read_text())
        rows.append({"name": "new-thing", "repo_url": f"https://github.com/{OWNER}/new-thing",
                     "category": "dev-tools", "status": "active", "description": "Fresh."})
        p.write_text(yaml.safe_dump(rows, sort_keys=False))
        run("upgrade", "--instance", str(self.inst), "--ref", "v3", "--write")
        self.assertEqual(yaml.safe_load((self.inst / "_data" / "fleet.yml").read_text())["framework"]["ref"], "v3")
        self.assertIn("@v3", (self.inst / ".github" / "workflows" / "instance-check.yml").read_text())
        self.assertIn("new-thing", (self.inst / "profile" / "README.md").read_text())

    def test_a_dry_run_changes_nothing(self):
        before = {f: f.read_bytes() for f in self.inst.rglob("*") if f.is_file()}
        run("upgrade", "--instance", str(self.inst))
        self.assertEqual(before, {f: f.read_bytes() for f in self.inst.rglob("*") if f.is_file()})


if __name__ == "__main__":
    unittest.main()
