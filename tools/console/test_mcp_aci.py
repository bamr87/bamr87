#!/usr/bin/env python3
"""The fleet MCP server's tool interface (mcp_layer/aci.py) — what a model is told about each tool.

The lint over the published tools (every tool and parameter described, every closed set an enum, no
stale value list in prose, similar tools named), proof that it fails when one of those is taken away,
each closed set held equal to the constant its owner keeps, and the behaviour the interface promises:
a wrong value is refused with the valid ones listed, a repository is named either way, a cut answer
says how to ask for less, and an error names what to do next. Mocked HTTP, no console, no network.

    python3 tools/console/test_mcp_aci.py      (needs the `mcp` package: without it, a skip here and a failure in CI)
"""
from __future__ import annotations

import copy
import inspect
import json
import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "tools"), str(ROOT / ".github" / "scripts" / "dash-gen")]

try:
    import anyio
    import test_mcp_layer as base
    from mcp_layer import aci
    from mcp_layer import server as srv
    from mcp_layer.client import Console, ConsoleError
except ModuleNotFoundError as e:  # pragma: no cover
    print(f"skip: {e} (pip install -r tools/console/requirements-mcp.txt)")
    sys.exit(1 if os.environ.get("CI") else 0)    # a skip in CI is a suite that never ran: fail there

FakeConsole, call, payload, BOARD = base.FakeConsole, base.call, base.payload, base.BOARD


# A registry of three, two owners: what `reg` reads when a caller names an owner (legacy.t_apps).
REGISTRY = {"rows": [{"name": "zer0-mistakes", "repo_url": "https://github.com/bamr87/zer0-mistakes"},
                     {"name": "it-journey", "repo_url": "https://github.com/bamr87/it-journey"},
                     {"name": "bash-365.com", "repo_url": "https://github.com/bash-365/bash-365.com.git"}]}


def is_error(res) -> bool:
    return bool(res.is_error if hasattr(res, "is_error") else res.isError)


def full_server(console=None):
    """Every tool this checkout can register: write tools, every scope, the page tools."""
    return srv.build_server(console or FakeConsole(), allow_writes=True, fleet_compat=True,
                            scopes=",".join(srv.SCOPES), page=True)


def published(server) -> list:
    return anyio.run(server.list_tools)


def copies(tools) -> list:
    """The published tools as plain objects the lint reads, safe to change."""
    return [SimpleNamespace(name=t.name, description=t.description, input_schema=copy.deepcopy(t.input_schema))
            for t in tools]


def one(tools, name):
    return next(t for t in tools if t.name == name)


class Lint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = published(full_server())

    def test_every_tool_of_the_fullest_server_is_clean(self):
        self.assertEqual(aci.lint(self.tools), [])
        self.assertGreaterEqual(len(self.tools), 70)

    def test_the_default_read_only_server_is_clean_too(self):
        with mock.patch.dict(os.environ, {"HARNESS_MCP_ALLOW_WRITES": "", "HARNESS_MCP_SCOPES": "",
                                          "HARNESS_MCP_FLEET_COMPAT": "", "HARNESS_MCP_PAGE_SESSION": ""}):
            tools = published(srv.build_server(FakeConsole()))
        self.assertEqual(aci.lint(tools), [])
        self.assertNotIn("run_op", {t.name for t in tools})

    def test_every_parameter_carries_a_description_in_the_schema(self):
        bare = [f"{t.name}.{p}" for t in self.tools for p, spec in (t.input_schema.get("properties") or {}).items()
                if not spec.get("description")]
        self.assertEqual(bare, [])

    def test_a_short_description_fails(self):
        tools = copies(self.tools)
        one(tools, "fleet_status").description = "Fleet status."
        self.assertTrue(any(f.startswith("fleet_status: its description is") for f in aci.lint(tools)))

    def test_a_parameter_without_a_description_fails(self):
        tools = copies(self.tools)
        del one(tools, "job_log").input_schema["properties"]["offset"]["description"]
        self.assertIn("job_log.offset: no description in the schema: add it to aci.PARAMS", aci.lint(tools))

    def test_a_closed_set_without_its_enum_fails(self):
        tools = copies(self.tools)
        del one(tools, "work_board").input_schema["properties"]["lane"]["enum"]
        self.assertTrue(any(f.startswith("work_board.lane: the schema's enum is None") for f in aci.lint(tools)))

    def test_an_enum_that_differs_from_the_table_fails(self):
        tools = copies(self.tools)
        one(tools, "fleet_status").input_schema["properties"]["sort"]["enum"] = ["featured", "name"]
        self.assertTrue(any(f.startswith("fleet_status.sort: the schema's enum is") for f in aci.lint(tools)))

    def test_a_value_list_in_prose_that_left_the_set_fails(self):
        # the defect that started this: work_board's description listed lanes the code never had
        tools = copies(self.tools)
        one(tools, "work_board").description += " Filter with lane (triage|ready|building|review|blocked|done)."
        found = [f for f in aci.lint(tools) if "triage|ready|building|review|blocked|done" in f]
        self.assertEqual(len(found), 1, found)

    def test_a_string_parameter_that_lists_values_must_be_an_enum_or_named_open(self):
        tools = copies(self.tools)
        one(tools, "refine_library").input_schema["properties"]["loop"]["description"] = "The loop: repo-scout|doctor|evolve."
        self.assertTrue(any(f.startswith("refine_library.loop: its description lists values") for f in aci.lint(tools)))

    def test_a_tool_that_does_not_name_its_twin_fails(self):
        tools = copies(self.tools)
        t = one(tools, "work_board")
        t.description = t.description.replace("fleet_work", "the other board tool")
        self.assertIn("work_board: its description does not name fleet_work: say which of the two to use (aci.NOTES)",
                      aci.lint(tools))

    def test_a_documented_parameter_the_tool_does_not_take_fails(self):
        with mock.patch.dict(aci.PARAMS["fleet_status"], {"ghost": "A parameter that was removed."}):
            self.assertIn("fleet_status.ghost: documented in aci.PARAMS but not a parameter of the tool",
                          aci.lint(self.tools))

    def test_the_open_parameters_are_real_and_say_why(self):
        names = {(t.name, p) for t in self.tools for p in (t.input_schema.get("properties") or {})}
        for key, why in aci.OPEN.items():
            self.assertIn(key, names)
            self.assertGreater(len(why), 20, key)
            self.assertNotIn(key, aci.ENUMS)

    def test_the_command_line_check_passes(self):
        with mock.patch("builtins.print") as out:
            self.assertEqual(aci.main(), 0)
        self.assertIn("every tool and parameter is described", out.call_args[0][0])


class ClosedSets(unittest.TestCase):
    """Each literal set in aci.py equals the constant its owner keeps: a new value there fails here."""

    def test_the_fleet_views(self):
        from fleetcore import fleet
        self.assertEqual(aci.SORTS, tuple(fleet.SORTS))
        self.assertEqual(aci.LEVELS, tuple(fleet.LEVELS))

    def test_the_work_board(self):
        import work_board
        self.assertEqual(aci.LANES, tuple(lane["id"] for lane in work_board.LANES))
        kinds = re.match(r"\^\(([a-z|]+)\)", srv.WORK_KEY_RX.pattern).group(1).split("|")
        self.assertEqual(aci.WORK_KINDS, tuple(kinds))
        self.assertEqual(aci.PRIORITIES, tuple(p for p in srv.WORK_PRIORITIES if p))

    def test_the_jobs(self):
        src = (HERE / "core_jobs.py").read_text(encoding="utf-8")
        self.assertEqual(set(aci.JOB_STATUSES), set(re.findall(r'\.status = "([a-z]+)"', src)))
        state = one(published(full_server()), "jobs_list").input_schema["properties"]["state"]["enum"]
        declared = re.search(r"^JOB_STATES = \(([^)]*)\)", src, re.M).group(1)
        self.assertEqual(state, [""] + re.findall(r'"([a-z]+)"', declared))

    def test_the_graph_the_radar_and_the_pr_queue(self):
        from fleetcore import graph, prqueue, space, stars
        import pr_queue
        self.assertEqual(aci.GRAPH_ACTIONS, tuple(graph.ACTIONS))
        self.assertEqual(aci.GRAPH_KINDS, tuple(graph.KINDS))
        self.assertEqual(set(aci.STAR_KINDS), set(stars.KINDS))
        self.assertEqual(aci.SPACE_RULES, tuple(space.RULES))
        self.assertEqual(aci.PR_KINDS, tuple(prqueue.KINDS))
        self.assertEqual(aci.AGENT_TASKS, tuple(pr_queue.AGENT_TASKS))

    def test_the_page_keys(self):
        import page_bridge
        self.assertEqual(aci.PAGE_KEYS, tuple(page_bridge.KEYS))

    def test_the_agents_observe_sets(self):
        import agents_observe as ao
        self.assertEqual(aci.OBSERVE_WINDOWS, tuple(ao.WINDOWS))
        self.assertEqual(aci.OBSERVE_HOSTS, tuple(ao.HOSTS))
        self.assertEqual(aci.OBSERVE_STATES, tuple(ao.STATES))
        self.assertEqual(aci.OBSERVE_GROUP, tuple(ao.GROUP_BY))

    def test_the_stdlib_fallback_server_declares_the_same_sets(self):
        """tools/fleetcore/mcp_server.py serves these tools when the SDK is missing: one tool, one set."""
        from fleetcore import mcp_server as legacy
        checked = 0
        for name, tool in legacy.TOOLS.items():
            for param, spec in (tool["schema"].get("properties") or {}).items():
                if "enum" in spec:
                    self.assertEqual([v for v in aci.ENUMS[(name, param)] if v], list(spec["enum"]), (name, param))
                    checked += 1
        self.assertGreaterEqual(checked, 6)


class Refusals(unittest.TestCase):
    """A value outside a closed set is refused with the valid ones listed, never matched to nothing."""

    def test_work_board_refuses_a_lane_that_does_not_exist(self):
        res, text = call(srv.build_server(FakeConsole({"/api/work": BOARD(12)})), "work_board", {"lane": "building"})
        self.assertTrue(is_error(res))
        for lane in aci.LANES:
            self.assertIn(f"'{lane}'", text)

    def test_fleet_status_refuses_an_unknown_sort(self):
        fc = FakeConsole({"/api/fleet": {"rows": []}})
        res, text = call(srv.build_server(fc), "fleet_status", {"sort": "nope"})
        self.assertTrue(is_error(res))
        for sort in aci.SORTS:
            self.assertIn(f"'{sort}'", text)
        self.assertFalse([c for c in fc.calls if c[1] == "/api/fleet"])       # refused before the console is asked

    def test_harness_scorecard_names_the_repos_it_has(self):
        res, text = call(srv.build_server(FakeConsole()), "harness_scorecard", {"repo": "no-such-repo"})
        self.assertTrue(is_error(res))
        self.assertIn("no harness entry for 'no-such-repo'; one of: it-journey", text)

    def test_the_other_closed_sets_refuse_too(self):
        s = full_server()
        for tool, args in (("jobs_list", {"status": "done"}), ("fleet_graph", {"action": "find", "kind": "workflows"}),
                           ("fleet_stars", {"kind": "stars"}), ("pr_queue", {"kind": "deps"}),
                           ("fleet_apps", {"health": "ok"}), ("page_press", {"key": "Return"})):
            res, text = call(s, tool, args)
            self.assertTrue(is_error(res), tool)
            self.assertIn("Input should be", text, tool)

    def test_an_error_from_a_checkout_tool_names_no_internal_function(self):
        res, text = call(srv.build_server(FakeConsole()), "fleet_graph", {"action": "show", "node": "no-such-node-anywhere"})
        self.assertTrue(is_error(res))
        self.assertIn("no node matches", text)
        self.assertNotRegex(text, r"\bt_[a-z_]+:")        # it used to begin `t_graph: `


class RepoNames(unittest.TestCase):
    """One rule: a repository is its registry name or owner/name, and both find the same rows."""

    def test_the_rule(self):
        self.assertEqual(aci.short("bamr87/zer0-mistakes"), "zer0-mistakes")
        self.assertEqual(aci.short(" zer0-mistakes/ "), "zer0-mistakes")
        self.assertEqual(aci.short(None), "")
        self.assertTrue(aci.same_repo("", "anything"))                      # no filter
        self.assertTrue(aci.same_repo("zer0-mistakes", "bamr87/zer0-mistakes"))
        self.assertTrue(aci.same_repo("bamr87/zer0-mistakes", "zer0-mistakes"))
        self.assertTrue(aci.same_repo("BAMR87/Zer0-Mistakes", "bamr87/zer0-mistakes"))
        self.assertTrue(aci.same_repo("r1", None, "bamr87/r1"))
        self.assertFalse(aci.same_repo("other/zer0-mistakes", "bamr87/zer0-mistakes"))   # two owners are two repos
        self.assertFalse(aci.same_repo("mistakes", "bamr87/zer0-mistakes"))              # a name is matched whole

    def test_the_rule_where_a_read_is_keyed_by_the_name_alone(self):
        def rows():
            return REGISTRY["rows"]
        self.assertEqual(aci.registry_name("zer0-mistakes", self.fail), "zer0-mistakes")   # no owner: no registry read
        self.assertEqual(aci.registry_name("", self.fail), "")
        self.assertEqual(aci.registry_name("BAMR87/Zer0-Mistakes", rows), "Zer0-Mistakes")
        self.assertEqual(aci.registry_name("bash-365/bash-365.com", rows), "bash-365.com")
        self.assertEqual(aci.registry_name("bamr87/bamr87", rows), "bamr87")              # the hub is in no registry row
        with self.assertRaisesRegex(ValueError, "the registry's bash-365.com is bash-365/bash-365.com"):
            aci.registry_name("bamr87/bash-365.com", rows)                                # the usual wrong guess

    def test_work_board_finds_the_same_items_either_way(self):
        s = srv.build_server(FakeConsole({"/api/work": BOARD(64)}))
        by_name = payload(*call(s, "work_board", {"repo": "r3"}))
        by_nwo = payload(*call(s, "work_board", {"repo": "bamr87/r3"}))
        self.assertEqual(by_name["matched"], 8)
        self.assertEqual([i["key"] for i in by_nwo["items"]], [i["key"] for i in by_name["items"]])
        self.assertEqual(payload(*call(s, "work_board", {"repo": "someone-else/r3"}))["matched"], 0)

    def test_switches_and_workflow_lines_take_a_name_or_owner_name(self):
        doc = {"repos": [{"repo": "bamr87/a", "loops": [{"key": "a/x"}]}, {"repo": "bamr87/b", "loops": [{"key": "b/z"}]}]}
        lines = [{"nwo": "bamr87/a", "workflow": "ci"}, {"nwo": "bamr87/b", "workflow": "ci"}]
        s = srv.build_server(FakeConsole({"/api/switches": doc, "/api/lake/lines": lines}))
        for want in ("a", "bamr87/a", "BAMR87/A"):
            self.assertEqual([r["repo"] for r in payload(*call(s, "switches_list", {"repo": want}))["repos"]], ["bamr87/a"], want)
            self.assertEqual(payload(*call(s, "workflow_lines", {"repo": want}))["total"], 1, want)

    def test_harness_scorecard_and_project_detail_take_owner_name(self):
        fc = FakeConsole({"/api/project/it-journey": {"name": "it-journey"}})
        s = srv.build_server(fc)
        self.assertEqual(payload(*call(s, "harness_scorecard", {"repo": "bamr87/it-journey"}))["score"], 3)
        self.assertEqual(payload(*call(s, "project_detail", {"name": "bamr87/it-journey"}))["name"], "it-journey")

    def test_the_checkout_tools_are_handed_the_registry_name(self):
        from fleetcore import mcp_server as legacy
        seen: list[tuple[str, dict]] = []
        s = srv.build_server(FakeConsole())
        with mock.patch.object(legacy, "t_inbox", lambda a: seen.append(("inbox", a)) or {"items": []}), \
                mock.patch.object(legacy, "t_work", lambda a: seen.append(("work", a)) or {"items": []}), \
                mock.patch.object(legacy, "t_apps", lambda a: REGISTRY):
            call(s, "fleet_inbox", {"repo": "bamr87/zer0-mistakes", "limit": 9000})
            call(s, "fleet_work", {"repo": "bamr87/zer0-mistakes"})
        self.assertEqual(seen[0], ("inbox", {"repo": "zer0-mistakes", "limit": 150}))
        self.assertEqual(seen[1][1]["repo"], "zer0-mistakes")

    def test_lake_recall_asks_for_the_folder_name(self):
        from fleetcore import mcp_server as legacy
        fc = FakeConsole({"/api/lake/recall": {"results": []}})
        with mock.patch.object(legacy, "t_apps", lambda a: REGISTRY):
            call(srv.build_server(fc), "lake_recall", {"query": "postgres upgrade", "repo": "bamr87/zer0-mistakes"})
        self.assertEqual(fc.calls[-1][2]["repo"], "zer0-mistakes")

    def test_another_owner_is_refused_where_the_read_is_keyed_by_the_name(self):
        """These five reads are keyed by the registry name, so the owner would otherwise be dropped unseen."""
        from fleetcore import mcp_server as legacy
        fc = FakeConsole({"/api/project/zer0-mistakes": {"name": "zer0-mistakes"}, "/api/lake/recall": {"results": []}})
        s = srv.build_server(fc)
        asked: list[str] = []
        with mock.patch.object(legacy, "t_apps", lambda a: REGISTRY), \
                mock.patch.object(legacy, "t_inbox", lambda a: asked.append("inbox") or {"items": []}), \
                mock.patch.object(legacy, "t_work", lambda a: asked.append("work") or {"items": []}):
            for tool, args in (("project_detail", {"name": "other/zer0-mistakes"}),
                               ("fleet_inbox", {"repo": "other/zer0-mistakes"}),
                               ("fleet_work", {"repo": "other/zer0-mistakes"}),
                               ("lake_recall", {"query": "postgres", "repo": "other/zer0-mistakes"}),
                               ("harness_scorecard", {"repo": "other/it-journey"})):
                res, text = call(s, tool, args)
                self.assertTrue(is_error(res), tool)
                self.assertIn("no fleet repository 'other/", text, tool)
                self.assertIn("the registry's", text, tool)
        self.assertEqual(asked, [])                                              # refused before the read
        self.assertFalse([c for c in fc.calls if c[1].startswith(("/api/project", "/api/lake/recall"))])

    def test_a_bare_name_reads_no_registry(self):
        from fleetcore import mcp_server as legacy
        fc = FakeConsole({"/api/project/zer0-mistakes": {"name": "zer0-mistakes"}})
        with mock.patch.object(legacy, "t_apps", side_effect=AssertionError("the registry was read")):
            p = payload(*call(srv.build_server(fc), "project_detail", {"name": "zer0-mistakes"}))
        self.assertEqual(p["name"], "zer0-mistakes")


class Bounds(unittest.TestCase):
    """A count outside the bounds its description gives is brought inside them, never passed on."""

    def test_the_checkout_tools_hold_a_count_to_its_bounds(self):
        from fleetcore import mcp_server as legacy
        seen: dict[str, dict] = {}

        def record(name):
            return lambda a: seen.__setitem__(name, a) or {}
        s = srv.build_server(FakeConsole())
        with mock.patch.multiple(legacy, t_apps=record("apps"), t_work=record("work"), t_graph=record("graph"),
                                 t_learning=record("learning")):
            call(s, "fleet_apps", {"limit": 0})                 # 0 used to mean "the default", never "no rows"
            self.assertEqual(seen["apps"]["limit"], 1)
            call(s, "fleet_apps", {"limit": 9000})
            self.assertEqual(seen["apps"]["limit"], 100)
            call(s, "fleet_work", {"limit": -3})                # a negative count used to slice from the end
            self.assertEqual(seen["work"]["limit"], 1)
            call(s, "fleet_graph", {"depth": 99, "limit": -4})  # 0 is documented: the `graph:` setting's value
            self.assertEqual((seen["graph"]["depth"], seen["graph"]["limit"]), (6, 0))
            call(s, "fleet_learning", {"slots": 0, "limit": 9000})
            self.assertEqual((seen["learning"]["slots"], seen["learning"]["limit"]), (1, 200))

    def test_every_clamped_count_says_so_in_its_description(self):
        for tool, param in (("fleet_apps", "limit"), ("fleet_inbox", "limit"), ("fleet_work", "limit"),
                            ("fleet_graph", "depth"), ("fleet_graph", "limit"), ("fleet_learning", "slots"),
                            ("fleet_learning", "limit")):
            self.assertRegex(aci.PARAMS[tool][param], r"\d+–\d+ \(clamped\)", f"{tool}.{param}")


class Wrapper(unittest.TestCase):
    """`aci.Server.tool` stands between the SDK and every tool: it must not change what either expects."""

    def test_tool_takes_what_the_sdk_tool_takes(self):
        from mcp.server.mcpserver import MCPServer
        def shape(fn):
            return [(p.name, p.kind, p.default) for p in inspect.signature(fn).parameters.values()]
        self.assertEqual(shape(aci.Server.tool), shape(MCPServer.tool),
                         "the MCP SDK changed tool(): mirror it in mcp_layer/aci.py Server.tool")

    def test_an_async_tool_is_awaited_and_its_cut_answer_still_says_how_to_narrow(self):
        s = aci.Server("wrapper-test")

        @s.tool()
        async def later(limit: int = 5) -> dict:
            """An async tool whose answer was cut to fit the client."""
            return {"truncated": True, "json_prefix": "{", "limit": limit}
        p = payload(*call(s, "later", {"limit": 2}))
        self.assertEqual(p["limit"], 2)
        self.assertEqual(p["how_to_narrow"], "narrow it with later's own parameters: limit")


class AnswerSize(unittest.TestCase):
    """What a model pays for before it learns anything (docs/mcp-layer.md, "Result size")."""

    def test_an_answer_is_one_line_of_json_with_the_same_content(self):
        doc = {"items": [{"name": "zér0", "n": 1}, {"at": None}], "count": 2}
        s = aci.Server("size-test")

        @s.tool()
        def read() -> dict:
            """A document as a console route returns it, nested and with a letter outside ASCII."""
            return doc
        res, text = call(s, "read")
        self.assertEqual(payload(res, text), doc)
        self.assertEqual(text, '{"items":[{"name":"zér0","n":1},{"at":null}],"count":2}')
        for given in ("plain text", None, 3, ["a"]):
            self.assertIs(aci.compact(given), given)

    def test_the_schemas_carry_no_derived_titles_and_keep_a_parameter_called_title(self):
        def titles(schema) -> int:
            if isinstance(schema, dict):
                return isinstance(schema.get("title"), str) + sum(titles(v) for v in schema.values())
            return sum(titles(v) for v in schema) if isinstance(schema, list) else 0
        self.assertEqual({t.name: n for t in published(full_server()) if (n := titles(t.input_schema))}, {})
        named = {"title": "Args", "properties": {"title": {"title": "Title", "type": "string"}}}
        self.assertEqual(aci.untitled(named), {"properties": {"title": {"type": "string"}}})

    def test_the_tool_list_stays_inside_its_budget(self):
        """A client that loads every schema at once pays this on every session. Shorten a description, or
        give one tool a parameter instead of adding a second tool, before raising it."""
        server = srv.build_server(FakeConsole(), fleet_compat=True)
        size = sum(len(json.dumps(t.model_dump(mode="json", by_alias=True, exclude_none=True), separators=(",", ":")))
                   for t in published(server))
        self.assertLess(size, 90_000)


class Addresses(unittest.TestCase):
    def test_an_id_is_one_segment_of_the_address(self):
        fc = FakeConsole()
        s = srv.build_server(fc)
        call(s, "job_status", {"job_id": "../ops"})
        self.assertEqual(fc.calls[-1][1], "/api/jobs/..%2Fops/status")
        call(s, "job_log", {"job_id": "a?offset=9"})
        self.assertEqual(fc.calls[-1][1], "/api/jobs/a%3Foffset%3D9")
        call(s, "project_detail", {"name": "x?y=1"})
        self.assertEqual(fc.calls[-1][1], "/api/project/x%3Fy%3D1")


class CutAnswers(unittest.TestCase):
    """An answer cut to fit the client says how to ask this tool for less."""

    def test_a_tool_with_filters_names_its_own(self):
        s = srv.build_server(FakeConsole({"/api/work": BOARD(60)}))
        with mock.patch.dict(os.environ, {"HARNESS_MCP_MAX_CHARS": "2000"}):
            p = payload(*call(s, "work_board", {"summary": False, "limit": 25}))
        self.assertTrue(p["truncated"])
        self.assertTrue(p["how_to_narrow"].startswith("narrow it with work_board's own parameters: limit, offset, summary"))
        for name in ("repo", "kind", "lane"):
            self.assertIn(name, p["how_to_narrow"])

    def test_a_tool_without_one_says_what_to_read_instead(self):
        big = {**base.STATE, "loops": [{"id": f"loop-{i}", "note": "x" * 200} for i in range(40)]}
        s = srv.build_server(FakeConsole({"/api/state": big}))
        with mock.patch.dict(os.environ, {"HARNESS_MCP_MAX_CHARS": "2000"}):
            p = payload(*call(s, "loops"))
        self.assertEqual(p["how_to_narrow"], aci.NARROW["loops"])

    def test_an_answer_that_fits_is_left_alone(self):
        p = payload(*call(srv.build_server(FakeConsole()), "loops"))
        self.assertNotIn("how_to_narrow", p)

    def test_every_tool_without_a_narrowing_parameter_has_its_advice(self):
        bare = [t.name for t in published(full_server())
                if not set(t.input_schema.get("properties") or {}) & set(aci.NARROWING)]
        # these return a job, a pairing or one small record: nothing to narrow
        small = {"page_attach", "page_click", "page_highlight", "page_navigate", "page_fill", "page_press", "pr_detail",
                 "pr_plans", "switch_preview", "work_item", "work_preview", "work_apply", "run_op", "console_run",
                 "cancel_job", "console_cancel", "job_cancel", "job_dispatch", "job_status", "job_log", "console_job_log",
                 "switch_apply", "workflow_kill_switch", "pr_queue_plan", "pr_queue_apply", "workflow_lint",
                 "lake_status", "index_coverage", "observability", "code_search", "prom_query"}
        self.assertEqual(sorted(set(bare) - small - set(aci.NARROW)), [])


class NoConsole(unittest.TestCase):
    def test_an_unreachable_console_says_which_tools_still_work(self):
        fc = FakeConsole({"/api/state": ConsoleError("console unreachable at http://fake: [Errno 61] Connection refused")})
        res, text = call(srv.build_server(fc), "harness_health")
        self.assertTrue(is_error(res))
        self.assertIn("console unreachable at http://fake", text)
        self.assertIn("These still work: fleet_overview, fleet_apps", text)
        self.assertIn("tools/dash up", text)

    def test_another_console_error_carries_no_such_advice(self):
        res, text = call(srv.build_server(FakeConsole()), "lake_status")       # the fake console's 404
        self.assertTrue(is_error(res))
        self.assertNotIn("These still work", text)

    def test_a_reply_that_is_not_json_is_an_error_that_says_so(self):
        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return b"<html><title>502 Bad Gateway</title></html>"

        with mock.patch("urllib.request.urlopen", return_value=Reply()):
            with self.assertRaises(ConsoleError) as ctx:
                Console(url="http://127.0.0.1:9", token="t").get("/api/state")
        self.assertIn("not JSON", str(ctx.exception))
        self.assertIn("502 Bad Gateway", str(ctx.exception))
        self.assertNotIn("t0ken", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=1)
