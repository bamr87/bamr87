#!/usr/bin/env python3
"""assist_briefs.py: every console page has a brief, and a brief names only what exists.

A prompt that names a tool or a resource that does not exist sends every session down a dead end (#1056: the
assistant was told to read `fleet://` resources nobody served). So the registry is held, offline, to the MCP
layer's read tools, the hub's files, the console's operations and the site's navigation.

    python3 tools/console/test_assist_briefs.py
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import assist_briefs as ab  # noqa: E402


def read_tools() -> set[str]:
    """The MCP layer's read tools, by their decorator: a write tool is not the assistant's to name."""
    names = set()
    for f in (HERE / "mcp_layer").glob("*.py"):
        names |= set(re.findall(r"@mcp\.tool\(annotations=(?:kit\.)?READ\)\s*\n\s*(?:async\s+)?def (\w+)", f.read_text(encoding="utf-8")))
    return names


def console_ops() -> set[str]:
    return set(re.findall(r'^    "([a-z0-9-]+)": dict\(', (HERE / "core.py").read_text(encoding="utf-8"), re.M))


#: The nav entries written as link helpers instead of literal paths (web/src/lib/links.ts).
HELPERS = {"to.switches()": "/switches", "to.desktop()": "/desktop", "to.home()": "/"}


def nav_pages() -> dict[str, str]:
    """Every console page of the site's navigation (web/src/nav.ts), path → section; the Profile section is the
    public site, where no assistant runs."""
    src = (HERE / "web" / "src" / "nav.ts").read_text(encoding="utf-8")
    pages: dict[str, str] = {}
    for block in re.split(r"\n  \{\s*\n?\s*label: '", src)[1:]:
        section = block.split("'", 1)[0]
        if section == "Profile":
            continue
        for lit, helper in re.findall(r"to: (?:'([^']+)'|(to\.\w+\(\)))", block):
            pages[lit or HELPERS[helper]] = section
    # one-line sections (Overview) open with `{ label: 'Overview', items: [...] }`
    for section, body in re.findall(r"\{ label: '([^']+)', items: \[(.*?)\] \}", src):
        for lit, helper in re.findall(r"to: (?:'([^']+)'|(to\.\w+\(\)))", body):
            pages[lit or HELPERS[helper]] = section
    return pages


class Registry(unittest.TestCase):
    def test_ids_are_unique_and_every_brief_has_what_the_dock_and_prompt_need(self):
        ids = [b["id"] for b in ab.BRIEFS]
        self.assertEqual(len(ids), len(set(ids)))
        for b in ab.BRIEFS:
            self.assertTrue(b["paths"] and all(p.startswith("/") and not p.endswith("/") for p in b["paths"]), b["id"])
            self.assertTrue(b["focus"] and b["asks"], b["id"])
            self.assertTrue(b.get("tools") or b.get("files"), f"{b['id']}: a brief points at a tool or a file")
            self.assertTrue(all(a.endswith(("?", ".")) and "<" not in a for a in b["asks"]), b["id"])

    def test_every_tool_is_a_read_tool_the_mcp_layer_registers(self):
        tools = read_tools()
        self.assertGreater(len(tools), 30, "the decorator pattern still finds the read tools")
        for b in ab.BRIEFS:
            for name, why in b.get("tools") or []:
                self.assertIn(name, tools, f"{b['id']}: {name} is not a read tool of mcp_layer/")
                self.assertTrue(why, f"{b['id']}: {name} says why")

    def test_every_file_and_operation_exists(self):
        ops = console_ops()
        for b in ab.BRIEFS:
            for f in b.get("files") or []:
                self.assertTrue((ROOT / f).exists(), f"{b['id']}: {f} is not in the hub")
            for o in b.get("ops") or []:
                self.assertIn(o, ops, f"{b['id']}: {o} is not a console operation")

    def test_every_console_page_has_a_brief_and_every_brief_a_page(self):
        pages = nav_pages()
        self.assertIn("/prs", pages)
        self.assertIn("/switches", pages)
        self.assertNotIn("/about", pages, "the Profile section is the public site")
        for path, section in pages.items():
            b = ab.brief_for(path)
            self.assertIsNotNone(b, f"{path} ({section}) has no brief")
            self.assertEqual(b["section"], section, path)
        for b in ab.BRIEFS:
            for p in b["paths"]:
                self.assertIn(p, pages, f"{b['id']}: {p} is not a page of the navigation")


class Matching(unittest.TestCase):
    def test_the_longest_whole_segment_prefix_wins(self):
        self.assertEqual(ab.brief_for("/harnesses/health")["id"], "harness-health")
        self.assertEqual(ab.brief_for("/harnesses")["id"], "harnesses")
        self.assertEqual(ab.brief_for("/projects/zer0-mistakes?tab=ci — zer0-mistakes · Harness Console")["id"], "projects")
        self.assertEqual(ab.brief_for("/jobs/3f2a9c")["id"], "jobs")
        self.assertIsNone(ab.brief_for("/prsx"), "a prefix matches whole segments only")
        self.assertIsNone(ab.brief_for("/"))
        self.assertIsNone(ab.brief_for("the console, no page named"))

    def test_both_context_shapes_name_the_page(self):
        self.assertEqual(ab.brief_for("/prs?pr=bamr87%2Fbamr87%231061 — PR queue · Harness Console")["id"], "prs")
        self.assertEqual(ab.brief_for("Harnesses · Health (/harnesses/health)")["id"], "harness-health")

    def test_the_section_block_names_the_tools_in_order_and_stays_short(self):
        text = ab.section_of("/switches — Switches · Harness Console")
        self.assertIn("The person is on Switches (Harnesses)", text)
        self.assertLess(text.index("`switches_list`"), text.index("`switch_preview`"))
        self.assertIn("`switches-apply`", text)
        self.assertIn("you cannot run it", text)
        for b in ab.BRIEFS:
            self.assertLessEqual(len(ab.section_of(b["paths"][0])), ab.MAX_BLOCK_CHARS, b["id"])
        self.assertTrue(ab.section_of("/").startswith("No section brief covers this page"))

    def test_the_document_carries_no_prompt_text(self):
        doc = ab.document()
        self.assertEqual(doc["schema"], ab.SCHEMA)
        self.assertEqual(len(doc["briefs"]), len(ab.BRIEFS))
        self.assertEqual(set(doc["briefs"][0]), {"id", "section", "title", "paths", "asks"})


if __name__ == "__main__":
    unittest.main()
