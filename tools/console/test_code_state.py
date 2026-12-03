#!/usr/bin/env python3
"""code_state.py: a console that serves code older than its checkout says so. No network, no git needed.

    python3 tools/console/test_code_state.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import code_state as cs  # noqa: E402

try:  # the hint's other half lives in the MCP client; `mcp` itself is not needed for it
    from mcp_layer.client import Console, ConsoleError
except ModuleNotFoundError:  # pragma: no cover
    Console = ConsoleError = None


def module(path: Path | None) -> types.ModuleType:
    mod = types.ModuleType("fake")
    if path is not None:
        mod.__file__ = str(path)
    return mod


class Tree:
    """A checkout in a temp dir: files written at chosen times relative to a process start."""

    def __init__(self, tmp: str):
        self.root = Path(tmp).resolve()
        self.started = 1_800_000_000.0

    def file(self, rel: str, age_s: float) -> Path:
        """`age_s` seconds BEFORE the start when positive, after it when negative."""
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n")
        os.utime(path, (self.started - age_s, self.started - age_s))
        return path


class ChangedModules(unittest.TestCase):
    def test_only_loaded_modules_written_after_the_start_count(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as elsewhere:
            t = Tree(tmp)
            mods = {
                "old": module(t.file("tools/console/old.py", 3600)),
                "new": module(t.file("tools/console/new.py", -60)),
                "core": module(t.file("tools/fleetcore/views.py", -5)),
                "venv": module(t.file(".venv-console/lib/python3.12/site-packages/dep.py", -60)),
                "outside": module(Tree(elsewhere).file("x.py", -60)),
                "builtin": module(None),
            }
            self.assertEqual(cs.changed_modules(t.root, t.started, mods), ["tools/console/new.py", "tools/fleetcore/views.py"])

    def test_a_write_in_the_starting_second_is_not_a_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            mods = {"edge": module(t.file("tools/a.py", -cs.SLACK_S + 0.5)), "past": module(t.file("tools/b.py", -cs.SLACK_S - 0.5))}
            self.assertEqual(cs.changed_modules(t.root, t.started, mods), ["tools/b.py"])

    def test_a_loaded_module_gone_from_disk_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            gone = t.file("tools/console/removed.py", 3600)
            mods = {"gone": module(gone)}
            gone.unlink()
            self.assertEqual(cs.changed_modules(t.root, t.started, mods), ["tools/console/removed.py"])


class Document(unittest.TestCase):
    def test_a_fresh_process_is_not_stale_and_runs_no_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            with mock.patch.object(cs, "head", side_effect=AssertionError("no git on the healthy path")):
                doc = cs.document(t.root, t.started, {"old": module(t.file("tools/console/old.py", 3600))})
        self.assertEqual((doc["schema"], doc["stale"], doc["changed"], doc["files"]), ("code-state/v1", False, 0, []))
        self.assertNotIn("hint", doc)
        self.assertEqual(doc["started_at"], "2027-01-15T08:00:00Z")

    def test_stale_names_the_files_both_heads_and_the_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            mods = {f"m{i}": module(t.file(f"tools/console/m{i:02d}.py", -60)) for i in range(cs.MAX_FILES + 3)}
            with mock.patch.object(cs, "LOADED_HEAD", "88d3718b"), mock.patch.object(cs, "head", return_value="e276b65d"):
                doc = cs.document(t.root, t.started, mods)
        self.assertTrue(doc["stale"])
        self.assertEqual(doc["changed"], cs.MAX_FILES + 3)
        self.assertEqual(len(doc["files"]), cs.MAX_FILES, "the list is capped; the count is not")
        self.assertEqual((doc["loaded_head"], doc["head"]), ("88d3718b", "e276b65d"))
        for part in (f"{cs.MAX_FILES + 3} loaded module(s)", "started on 88d3718b", "checkout is at e276b65d", "docker compose restart console"):
            self.assertIn(part, doc["hint"])

    def test_an_uncommitted_edit_is_stale_without_a_moved_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            with mock.patch.object(cs, "LOADED_HEAD", "e276b65d"), mock.patch.object(cs, "head", return_value="e276b65d"):
                doc = cs.document(t.root, t.started, {"m": module(t.file("tools/console/app.py", -60))})
        self.assertTrue(doc["stale"])
        self.assertNotIn("started on", doc["hint"])

    def test_the_live_document_is_cached_and_fresh_reads_again(self):
        cs._CACHE.clear()
        with mock.patch.object(cs, "changed_modules", return_value=[]) as read:
            first = cs.document()
            self.assertIs(cs.document(), first)
            self.assertEqual(read.call_count, 1)
            cs.document(fresh=True)
            self.assertEqual(read.call_count, 2)
        cs._CACHE.clear()

    def test_this_process_started_on_what_is_on_disk(self):
        cs._CACHE.clear()
        self.assertFalse(cs.document(fresh=True)["stale"], "a test process loads the files as they are")
        cs._CACHE.clear()


@unittest.skipIf(Console is None, "the MCP client module is not importable")
class MissingRouteHint(unittest.TestCase):
    """mcp_layer/client.py: what the MCP layer adds to a 404 for a route the console does not have."""

    def console(self, health):
        c = Console(url="http://fake", token="t")
        c.request = lambda method, path, query=None, body=None, timeout=None: health() if callable(health) else health
        return c

    MISSING = None if ConsoleError is None else ConsoleError("console GET /api/prs/plans -> 404: no such API route", 404)

    def test_a_stale_console_explains_itself(self):
        hint = self.console({"ok": True, "code": {"stale": True, "hint": "3 loaded module(s) changed on disk: restart"}}).missing_route_hint(self.MISSING)
        self.assertEqual(hint, " — 3 loaded module(s) changed on disk: restart")

    def test_a_console_that_is_not_stale_runs_other_code(self):
        for health in ({"ok": True}, {"ok": True, "code": {"stale": False}}, []):
            self.assertIn("restart the console from the checkout this server runs in", self.console(health).missing_route_hint(self.MISSING))

    def test_only_a_missing_route_gets_a_hint(self):
        stale = self.console({"ok": True, "code": {"stale": True, "hint": "restart"}})
        self.assertEqual(stale.missing_route_hint(ConsoleError("console GET /api/prs/plan/x -> 404: no such plan", 404)), "")
        self.assertEqual(stale.missing_route_hint(ConsoleError("console GET /api/x -> 400: no such API route", 400)), "")
        self.assertEqual(stale.missing_route_hint(ConsoleError("console unreachable at http://fake: refused")), "")

    def test_a_console_that_stops_answering_adds_nothing(self):
        def down():
            raise ConsoleError("console unreachable at http://fake: refused")
        self.assertEqual(self.console(down).missing_route_hint(self.MISSING), "")


if __name__ == "__main__":
    unittest.main()
