#!/usr/bin/env python3
"""Tests for tools/fleetcore/modelplane.py — the hub's reader of the Hugging Face model plane, which runs
the projects/model-plane submodule's own command and composes fleet-model-plane-view/v1 for the console's
/api/model-plane and the MCP tool `model_plane`. A stand-in `bin/model-plane` prints made-up documents, so
everything but the last case runs offline with no plane checked out.
Offline, no pytest:  python3 tools/test_fleetcore_modelplane.py"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import modelplane as mp  # noqa: E402

HUB = Path(__file__).resolve().parent.parent

STATUS = {
    "schema": "fleet-hf-models/v1", "node": "test-node",
    "store": {"hf_home": "/store", "exists": True, "free_bytes": 10, "floor_bytes": 1},
    "runtimes": {"server-a": {"kind": "server", "status": "active", "answering": True, "served": ["m-present", "m-absent"]},
                 "lib": {"kind": "library", "status": "active", "answering": None, "served": []}},
    "models": [
        {"id": "m-present", "runtime": "server-a", "disk": "present", "bytes": 5},
        {"id": "m-absent", "runtime": "server-a", "disk": "absent", "bytes": 7},
        {"id": "m-unlisted", "runtime": "server-a", "disk": "absent", "bytes": 9},
        {"id": "m-lib", "runtime": "lib", "disk": "absent", "bytes": 1}],
    "repos": [{"repo": "law-ai", "state": "conflict"}], "findings": [], "summary": {"models": 4},
}
PLAN = {"user": "someone", "collections": [
    {"specialization": "legal", "title": "Fleet · Law", "description": "d", "private": True,
     "items": [{"repo": "org/a", "roles": ["reason"], "note": "n"}, {"repo": "org/b", "roles": ["embed"], "note": "n"}]},
    {"specialization": "media", "title": "Fleet · Media", "description": "d", "private": True, "items": []}]}
PROFILE = {"schema": "fleet-hf-profile/v1", "repo": "law-ai", "state": "conflict", "roles": []}

STUB = """#!/bin/sh
here="$(cd "$(dirname "$0")/.." && pwd)"
printf '%s|%s\\n' "$FLEET_HOME" "$*" >> "$here/calls.log"
case "$1" in
  json) [ -f "$here/fail-json" ] && { echo "model-plane: the catalog is unreadable" >&2; exit 1; }; cat "$here/status.json" ;;
  account) [ -f "$here/fail-account" ] && { echo "model-plane: no account file" >&2; exit 2; }; cat "$here/plan.json" ;;
  profile) if [ "$2" = law-ai ]; then cat "$here/profile.json"; else echo "model-plane: $2 has no profile (known: law-ai)" >&2; exit 1; fi ;;
  *) echo "unknown" >&2; exit 2 ;;
esac
"""


class Plane(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.plane = self.root / mp.PLANE
        (self.plane / "bin").mkdir(parents=True)
        cmd = self.root / mp.BIN
        cmd.write_text(STUB)
        cmd.chmod(0o755)
        for name, doc in (("status.json", STATUS), ("plan.json", PLAN), ("profile.json", PROFILE)):
            (self.plane / name).write_text(json.dumps(doc))

    def calls(self) -> list[str]:
        log = self.plane / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def test_the_document_carries_the_plane_the_account_and_what_cannot_load(self):
        doc = mp.document(self.root)
        self.assertEqual(doc["schema"], mp.SCHEMA)
        self.assertTrue(doc["available"])
        self.assertEqual(doc["plane"]["node"], "test-node", "the plane's own document passes through")
        self.assertEqual(doc["account"]["user"], "someone")
        self.assertEqual([c["count"] for c in doc["account"]["collections"]], [2, 0])
        # Advertised by its runtime and not whole in the store: only m-absent. m-unlisted is absent but not
        # advertised; a library's models are never "advertised".
        self.assertEqual([u["model"] for u in doc["unloadable"]], ["m-absent"])
        self.assertEqual(self.calls(), [f"{self.root}|json", f"{self.root}|account collections --json"],
                         "the plane runs with the hub as FLEET_HOME")

    def test_probe_off_asks_the_plane_not_to_reach_the_servers(self):
        doc = mp.document(self.root, probe=False)
        self.assertFalse(doc["source"]["probed"])
        self.assertIn(f"{self.root}|json --offline", self.calls())

    def test_a_collection_links_to_the_hub_once_its_slug_is_recorded(self):
        (self.plane / "account").mkdir()
        (self.plane / "account" / "collections.yml").write_text("schema: x\ncollections:\n  legal: someone/fleet-law-abc\n")
        rows = {c["specialization"]: c for c in mp.document(self.root)["account"]["collections"]}
        self.assertEqual(rows["legal"]["url"], "https://huggingface.co/collections/someone/fleet-law-abc")
        self.assertIsNone(rows["media"]["slug"])
        self.assertIsNone(rows["media"]["url"])

    def test_a_plane_not_checked_out_says_how_to_check_it_out(self):
        shutil.rmtree(self.plane)
        doc = mp.document(self.root)
        self.assertFalse(doc["available"])
        self.assertIn("git submodule update --init projects/model-plane", doc["reason"])
        with self.assertRaises(mp.PlaneUnavailable):
            mp.profile(self.root, "law-ai")

    def test_a_failing_plane_is_unavailable_with_its_own_message(self):
        (self.plane / "fail-json").touch()
        doc = mp.document(self.root)
        self.assertFalse(doc["available"])
        self.assertEqual(doc["reason"], "model-plane: the catalog is unreadable")

    def test_the_account_failing_leaves_the_rest_of_the_page(self):
        (self.plane / "fail-account").touch()
        doc = mp.document(self.root)
        self.assertTrue(doc["available"])
        self.assertEqual(doc["account"]["collections"], [])
        self.assertEqual(doc["account"]["reason"], "model-plane: no account file")

    def test_a_profile_is_read_and_an_unknown_repo_is_no_profile(self):
        self.assertEqual(mp.profile(self.root, "law-ai")["state"], "conflict")
        with self.assertRaises(mp.NoProfile):
            mp.profile(self.root, "ghost")
        mp.profile(self.root, "law-ai", probe=False)
        self.assertIn(f"{self.root}|profile law-ai --json --offline", self.calls())

    def test_a_name_that_is_not_a_repo_never_reaches_the_plane(self):
        for bad in ("../etc", "-rf", "a b", "", "x/y"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mp.profile(self.root, bad)
        self.assertEqual(self.calls(), [])

    def test_compact_drops_the_items_and_keeps_their_count(self):
        doc = mp.compact(mp.document(self.root))
        self.assertTrue(all("items" not in c for c in doc["account"]["collections"]))
        self.assertEqual([c["count"] for c in doc["account"]["collections"]], [2, 0])
        self.assertEqual(mp.compact({"available": False, "reason": "r"}), {"available": False, "reason": "r"})

    @unittest.skipUnless((HUB / mp.BIN).is_file(), "projects/model-plane is not checked out here")
    def test_the_checked_out_plane_reads(self):
        doc = mp.document(HUB, probe=False)
        self.assertTrue(doc["available"], doc.get("reason"))
        self.assertEqual(doc["plane"]["schema"], "fleet-hf-models/v1")
        self.assertTrue(all(m.get("id") for m in doc["plane"]["models"]))


if __name__ == "__main__":
    unittest.main()
