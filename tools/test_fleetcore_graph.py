#!/usr/bin/env python3
"""Tests for tools/fleetcore/graph.py — the fleet graph: the model, the builders
over a fixture checkout, the surface parsers, the checks, and the hub's own
graph (no dangling edge, every input read). Offline, no pytest:
python3 tools/test_fleetcore_graph.py"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import graph as fg  # noqa: E402

HUB = Path(__file__).resolve().parent.parent


def tiny() -> fg.Graph:
    """file ← source ← agent → workflow → action, a loop that runs the workflow, and a repo that owns it all."""
    g = fg.Graph("o/hub")
    g.node("repo:o/hub", "o/hub", hub=True)
    for nid in ("workflow:o/hub:pulse", "action:o/hub:cost", "agent:ci:pulse", "source:usage", "file:_data/usage.yml",
                "loop:hub/pulse", "var:PULSE_ENABLED", "workflow:o/hub:other"):
        kind = nid.split(":")[0]
        g.node(nid, file=f".github/{nid.split(':')[-1]}.yml" if kind in ("workflow", "action") else None,
               writer="pulse.yml" if kind == "source" else None, repo="o/hub" if kind == "loop" else None)
        if nid.split(":")[0] in ("workflow", "action", "agent", "loop"):
            g.edge("repo:o/hub", "owns", nid)
    g.edge("workflow:o/hub:pulse", "uses", "action:o/hub:cost")
    g.edge("workflow:o/hub:pulse", "publishes", "file:_data/usage.yml")
    g.edge("source:usage", "stored_at", "file:_data/usage.yml")
    g.edge("agent:ci:pulse", "reads", "source:usage")
    g.edge("agent:ci:pulse", "defined_in", "workflow:o/hub:pulse")
    g.edge("loop:hub/pulse", "runs", "workflow:o/hub:pulse")
    g.edge("loop:hub/pulse", "gated_by", "var:PULSE_ENABLED")
    return g


class ModelTests(unittest.TestCase):
    def test_the_vocabulary_is_closed(self):
        g = fg.Graph()
        with self.assertRaises(KeyError):
            g.node("widget:x")
        g.node("repo:a")
        g.node("repo:b")
        with self.assertRaises(KeyError):
            g.edge("repo:a", "likes", "repo:b")
        for rel, (_, dep) in fg.RELS.items():
            self.assertIn(dep, ("src", "dst", None), rel)

    def test_a_node_keeps_its_first_attributes_and_gains_later_ones(self):
        g = fg.Graph()
        g.node("workflow:o/r:x", "X", file=".github/workflows/x.yml")
        g.node("workflow:o/r:x", crons=["1 2 * * *"], model=None)
        n = g.nodes["workflow:o/r:x"]
        self.assertEqual((n["label"], n["attrs"]), ("X", {"file": ".github/workflows/x.yml", "crons": ["1 2 * * *"]}))

    def test_resolve_takes_an_id_a_unique_tail_or_says_what_is_ambiguous(self):
        g = tiny()
        self.assertEqual(g.resolve("agent:ci:pulse"), "agent:ci:pulse")
        self.assertEqual(g.resolve("usage.yml"), "file:_data/usage.yml")
        self.assertEqual(g.resolve("cost"), "action:o/hub:cost")
        with self.assertRaises(KeyError) as amb:
            g.resolve("pulse")
        self.assertIn("matches", str(amb.exception))
        with self.assertRaises(KeyError) as none:
            g.resolve("nothing-here")
        self.assertIn("no node matches", str(none.exception))

    def test_impact_follows_dependency_in_each_relations_own_direction(self):
        g = tiny()
        # the action breaks -> the workflow that uses it -> the file it publishes, the agent defined in it, the loop
        hit = {r["id"]: r["depth"] for r in g.walk("action:o/hub:cost", "impact", depth=4)["nodes"]}
        self.assertEqual(hit["workflow:o/hub:pulse"], 1)
        self.assertEqual((hit["file:_data/usage.yml"], hit["agent:ci:pulse"], hit["loop:hub/pulse"]), (2, 2, 2))
        self.assertEqual(hit["source:usage"], 3)
        # nothing is reached through containment: the repo owns everything and is never in an impact
        self.assertNotIn("repo:o/hub", hit)
        self.assertNotIn("workflow:o/hub:other", hit)
        self.assertNotIn("var:PULSE_ENABLED", hit)

    def test_lineage_is_the_reverse_walk(self):
        g = tiny()
        need = {r["id"] for r in g.walk("agent:ci:pulse", "lineage", depth=5)["nodes"]}
        self.assertEqual(need, {"source:usage", "file:_data/usage.yml", "workflow:o/hub:pulse", "action:o/hub:cost"})
        # the variable gates the loop, so the loop needs it; the agent does not
        self.assertIn("var:PULSE_ENABLED", {r["id"] for r in g.walk("loop:hub/pulse", "lineage")["nodes"]})

    def test_depth_limits_the_walk_and_each_row_names_how_it_was_reached(self):
        g = tiny()
        one = g.walk("action:o/hub:cost", "impact", depth=1)
        self.assertEqual([r["id"] for r in one["nodes"]], ["workflow:o/hub:pulse"])
        self.assertEqual(one["nodes"][0]["via"], {"rel": "uses", "from": "action:o/hub:cost"})
        self.assertEqual(one["by_kind"], {"workflow": 1})
        with self.assertRaises(ValueError):
            g.walk("action:o/hub:cost", "sideways")

    def test_a_path_avoids_containment_unless_nothing_else_connects(self):
        g = tiny()
        p = g.path("var:PULSE_ENABLED", "source:usage")
        self.assertEqual([h["rel"] for h in p["hops"]], ["gated_by", "runs", "publishes", "stored_at"])
        self.assertFalse(p["containment"])
        far = g.path("workflow:o/hub:other", "source:usage")
        self.assertTrue(far["containment"])
        self.assertEqual(far["hops"][0]["rel"], "owns")
        g.node("req:FR1")
        self.assertIsNone(g.path("req:FR1", "source:usage")["length"])

    def test_show_groups_edges_by_relation_and_export_is_sorted(self):
        g = tiny()
        doc = g.show("workflow:o/hub:pulse")
        self.assertEqual(sorted(doc["out"]), ["publishes", "uses"])
        self.assertEqual(sorted(doc["in"]), ["defined_in", "owns", "runs"])
        out = g.to_doc()
        self.assertEqual(out["schema"], "fleet-graph/v1")
        self.assertEqual([n["id"] for n in out["nodes"]], sorted(g.nodes))
        self.assertEqual(json.loads(json.dumps(out))["rels"]["uses"]["dependent"], "src")
        self.assertEqual(out["families"]["workflow"], "code")

    def test_every_kind_has_one_family_and_every_family_a_place(self):
        self.assertEqual(set(fg.FAMILIES), set(fg.KINDS))
        self.assertEqual(set(fg.FAMILIES.values()), set(fg.FAMILY_ORDER))
        self.assertEqual(len(fg.FAMILY_ORDER), len(set(fg.FAMILY_ORDER)))

    def test_kind_links_count_edges_by_kind_relation_and_kind(self):
        g = tiny()
        links = {(x["from"], x["rel"], x["to"]): x["count"] for x in g.kind_links()}
        self.assertEqual(links[("repo", "owns", "workflow")], 2)
        self.assertEqual(links[("workflow", "uses", "action")], 1)
        self.assertEqual(sum(links.values()), len(g.edges))
        doc = fg.view(action="summary", graph=g)
        self.assertEqual(doc["kind_links"], g.kind_links())
        self.assertEqual((doc["families"]["loop"], doc["family_order"][0]), ("control", "repos"))

    def test_a_path_names_every_node_it_passes_in_order(self):
        g = tiny()
        p = g.path("var:PULSE_ENABLED", "source:usage")
        self.assertEqual([n["id"] for n in p["nodes"]],
                         ["var:PULSE_ENABLED", "loop:hub/pulse", "workflow:o/hub:pulse", "file:_data/usage.yml", "source:usage"])
        self.assertEqual(p["nodes"][1]["kind"], "loop")
        g.node("req:FR1")
        self.assertEqual([n["id"] for n in g.path("req:FR1", "source:usage")["nodes"]], ["req:FR1", "source:usage"])


def configured(block: dict) -> fg.Config:
    """The config a fleet.yml with this `graph:` block gives."""
    return fg.Config.read(fg.settings.Settings({"graph": block}, []))


class CheckTests(unittest.TestCase):
    def rules(self, g):
        return sorted({f["rule"] for f in fg.check(g)})

    def test_a_clean_tiny_graph_has_no_finding(self):
        self.assertEqual(fg.check(tiny()), [])

    def test_an_edge_to_an_undeclared_node_is_the_one_error(self):
        g = tiny()
        g.edge("agent:ci:pulse", "reads", "source:ghost")
        found = fg.check(g)
        self.assertEqual([(f["rule"], f["severity"], f["node"]) for f in found], [("dangling-edge", "error", "source:ghost")])
        self.assertEqual(fg.tally(found), {"error": 1, "warn": 0, "info": 0})

    def test_a_source_someone_reads_needs_a_writer_and_an_unread_one_does_not(self):
        g = tiny()
        g.node("source:orphan")  # nobody reads it: not a finding
        self.assertEqual(self.rules(g), [])
        g.node("source:stale")
        g.edge("agent:ci:pulse", "reads", "source:stale")
        self.assertEqual([f["node"] for f in fg.check(g)], ["source:stale"])

    def test_tiny_sources_carry_no_writer_yet_are_fine_only_when_declared(self):
        g = fg.Graph("o/hub")
        g.node("source:s")
        g.node("agent:a")
        g.edge("agent:a", "reads", "source:s")
        self.assertEqual(self.rules(g), ["source-without-writer"])

    def test_a_scheduled_hub_workflow_needs_a_loop_entry(self):
        g = fg.Graph("o/hub")
        g.node("workflow:o/hub:nightly", file=".github/workflows/nightly.yml", crons=["7 3 * * *"])
        g.node("workflow:o/other:nightly", file=".github/workflows/nightly.yml", crons=["7 3 * * *"])
        self.assertEqual([(f["rule"], f["node"]) for f in fg.check(g)], [("scheduled-without-loop", "workflow:o/hub:nightly")])
        g.node("loop:hub/nightly", repo="o/hub")
        g.edge("loop:hub/nightly", "runs", "workflow:o/hub:nightly")
        self.assertEqual(fg.check(g), [])

    def test_a_hub_loop_or_a_caller_that_names_a_missing_file_is_found(self):
        g = fg.Graph("o/hub")
        g.node("loop:hub/gone", repo="o/hub")
        g.node("workflow:o/hub:gone")  # declared by the switches map only: no `file`
        g.edge("loop:hub/gone", "runs", "workflow:o/hub:gone")
        g.node("workflow:o/hub:caller", file=".github/workflows/caller.yml")
        g.node("action:o/hub:missing")
        g.edge("workflow:o/hub:caller", "uses", "action:o/hub:missing")
        self.assertEqual(self.rules(g), ["loop-without-workflow", "uses-missing"])

    def test_route_exemptions_are_exact_unless_they_end_in_a_star(self):
        ex = {"/api": "the index", "/api/health": "liveness", "/api/auth*": "credentials"}
        self.assertIsNotNone(fg.route_exempt("/api", ex))
        self.assertIsNone(fg.route_exempt("/api/work", ex))  # `/api` must not exempt everything under it
        self.assertIsNotNone(fg.route_exempt("/api/auth/credential", ex))
        self.assertIsNone(fg.route_exempt("/api/healthz", ex))
        g = fg.Graph(config=configured({"route_exempt": ex}))
        for path in ("/api/work", "/api/health", "/api/auth"):
            g.node(f"route:GET {path}", f"GET {path}")
        g.node("route:POST /api/jobs", "POST /api/jobs")  # only reads are owed a tool
        self.assertEqual([f["node"] for f in fg.check(g)], ["route:GET /api/work"])
        g.node("tool:work_board")
        g.edge("tool:work_board", "calls", "route:GET /api/work")
        self.assertEqual(fg.check(g), [])

    def test_a_command_with_no_operation_is_a_note_unless_exempt(self):
        g = fg.Graph(config=configured({"command_exempt": {"console": "starts the console itself"}}))
        for c in ("agents", "console", "status"):
            g.node(f"cmd:{c}", f"dash {c}")
        g.node("op:status")
        g.edge("op:status", "runs", "cmd:status")
        found = fg.check(g)
        self.assertEqual([(f["rule"], f["severity"], f["node"]) for f in found],
                         [("command-without-operation", "info", "cmd:agents")])


LAYER = textwrap.dedent('''
    def build_server(c):
        def state():
            return c.get("/api/state")

        @mcp.tool(annotations=READ)
        def loops():
            return state().get("loops")

        @mcp.tool(annotations=READ)
        def job_log(job_id: str):
            def run():
                return c.get(f"/api/jobs/{job_id}")
            return run()

        @mcp.tool(annotations=READ)
        def code_search(mode: str):
            return c.get(f"/api/index/{mode}")

        @mcp.tool(annotations=READ)
        def alias():
            return loops()

        @mcp.tool(annotations=READ)
        def fleet_overview():
            return local("t_overview", {})

        if writes:
            @mcp.tool(annotations=WRITE)
            def run_op(op: str):
                return c.post("/api/jobs", {"op": op})

        def not_a_tool():
            return c.get("/api/secret")
''')


class ConfigTests(unittest.TestCase):
    """The `graph:` block of _data/fleet.yml: what each value does, and what a bad one falls back to."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_fixture(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def with_graph(self, block: str) -> None:
        p = self.root / "_data/fleet.yml"
        p.write_text(p.read_text(encoding="utf-8") + textwrap.dedent(block), encoding="utf-8")

    def test_the_default_covers_every_rule_and_every_builder(self):
        d = fg.default_config()
        self.assertEqual(set(d.severity), set(fg.RULES))
        self.assertEqual(d.parts, tuple(fg.BUILDERS))
        self.assertEqual((d.depth, d.limit, d.diff_base), (3, 40, "origin/main"))

    def test_no_block_is_the_default(self):
        self.assertEqual(fg.build(self.root).config, fg.default_config())

    def test_a_count_is_clamped_and_a_bad_value_is_the_default(self):
        self.with_graph("graph: {depth: 99, limit: 0, cache_s: soon, diff_base: 7}\n")
        c = fg.load_config(self.root)
        self.assertEqual((c.depth, c.limit, c.cache_s, c.diff_base), (6, 1, 30.0, "origin/main"))

    def test_severity_is_merged_over_the_default_and_an_unknown_level_is_ignored(self):
        self.with_graph("graph: {severity: {source-without-writer: error, dangling-edge: loud}}\n")
        g = fg.build(self.root, parts=("switches", "agents"))
        self.assertEqual(g.config.severity["dangling-edge"], "error")
        self.assertEqual(g.config.severity["uses-missing"], "warn")
        found = {f["rule"]: f["severity"] for f in fg.check(g)}
        self.assertEqual(found["source-without-writer"], "error")
        self.assertEqual(fg.check_doc(g)["tally"]["error"], 1)

    def test_an_exemption_in_the_file_silences_its_finding(self):
        g = fg.Graph("o/hub")
        g.node("route:GET /api/x", "GET /api/x")
        before = [f["rule"] for f in fg.check(g)]
        g.config = configured({"route_exempt": {"/api/x": "why"}})
        self.assertIn("route-without-tool", before)
        self.assertNotIn("route-without-tool", [f["rule"] for f in fg.check(g)])

    def test_the_view_takes_depth_and_limit_from_the_block(self):
        self.with_graph("graph: {depth: 1, limit: 2}\n")
        g = fg.build(self.root, parts=("registry", "switches", "fleet", "agents"))
        doc = fg.view(self.root, "impact", node="var:NIGHTLY_ENABLED", graph=g)
        self.assertEqual(doc["depth"], 1)
        self.assertEqual(len(fg.view(self.root, "find", graph=g)["nodes"]), 2)
        self.assertEqual(fg.view(self.root, "impact", node="var:NIGHTLY_ENABLED", depth=2, graph=g)["depth"], 2)
        self.assertEqual(fg.view(self.root, "summary", graph=g)["config"]["depth"], 1)

    def test_parts_choose_the_builders(self):
        self.with_graph("graph: {parts: [registry, bogus]}\n")
        g = fg.build(self.root)
        self.assertTrue(any("bogus" in p for p in g.problems))
        self.assertFalse([n for n in g.nodes.values() if n["kind"] == "agent"])
        with self.assertRaises(KeyError):
            fg.build(self.root, parts=("bogus",))


class SurfaceParserTests(unittest.TestCase):
    def test_tools_and_the_routes_they_reach_are_read_from_the_layers_source(self):
        tools = fg.mcp_tools(LAYER)
        self.assertEqual(sorted(tools), ["alias", "code_search", "fleet_overview", "job_log", "loops", "run_op"])
        self.assertEqual(tools["loops"], {"routes": ["/api/state"], "write": False})           # through a helper
        self.assertEqual(tools["alias"]["routes"], ["/api/state"])                             # through another tool
        self.assertEqual(tools["job_log"]["routes"], ["/api/jobs/{}"])                         # an f-string, nested def
        self.assertEqual(tools["fleet_overview"]["routes"], [])                                # reads the checkout
        self.assertEqual(tools["run_op"], {"routes": ["/api/jobs"], "write": True})            # registered under an `if`

    def test_route_shapes_match_segment_by_segment(self):
        self.assertTrue(fg._same_shape("/api/index/{}", "/api/index/search"))
        self.assertTrue(fg._same_shape("/api/data/deep_dive", "/api/data/{}"))
        self.assertFalse(fg._same_shape("/api/jobs/{}", "/api/jobs/{}/cancel"))
        self.assertFalse(fg._same_shape("/api/jobs", "/api/work"))
        self.assertEqual(fg._route_key("/api/jobs/{job_id}/cancel"), "/api/jobs/{}/cancel")

    def test_repo_urls_in_every_spelling_give_one_id(self):
        for url in ("https://github.com/Bamr87/Zer0-CMS", "https://github.com/Bamr87/Zer0-CMS.git",
                    "git@github.com:Bamr87/Zer0-CMS.git", "https://github.com/Bamr87/Zer0-CMS/"):
            self.assertEqual(fg.repo_id(fg.nwo_of(url)), "repo:bamr87/zer0-cms", url)
        self.assertIsNone(fg.nwo_of("https://example.com/x"))


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")


def write_fixture(root: Path) -> None:
    """A fixture checkout with one of everything the hub-independent builders read."""
    write(root, "_data/fleet.yml", """
        hub: {repo: o/hub, owners: [o]}
        schedule: {nightly: "7 3 * * *"}
        switches:
          groups: {hub-loops: {state: "on"}}
          loops:
            hub/nightly:
              repo: o/hub
              workflow: .github/workflows/nightly.yml
              group: hub-loops
              gate: {kind: repo_variable, name: NIGHTLY_ENABLED, semantics: opt_out}
              default: "on"
              cron: "7 3 * * *"
    """)
    write(root, "_data/projects.yml", """
        - {name: site, repo_url: "https://github.com/o/Site", category: sites, status: active, auto_evolve: true}
        - {name: upstream, repo_url: "https://github.com/else/upstream", status: active}
    """)
    write(root, "_data/agents.yml", """
        sources:
          usage: {path: _data/usage.yml, writer: "nightly.yml (dash-gen usage)", slo_days: 3}
          lake: {path: .dash-lake/fleet.sqlite, writer: "local:review", slo: 2d}
          conformance: {path: _data/conformance.yml, writer: null, slo: 14d}
        agents:
          - id: ci:hub:nightly
            kind: ci-scheduled
            repo: o/hub
            where: .github/workflows/nightly.yml
            switch: {variable: NIGHTLY_ENABLED, loop: hub/nightly}
            reads: {usage: x, conformance: x}
            counterparts: [loop:nightly/step]
            gaps: ["R1:model"]
          - {id: "loop:nightly/step", kind: loop-step, repo: o/hub, where: tools/jev/steps/nightly/step.yml,
             reads: {lake: x}}
          - {id: "local:review", kind: local-job, repo: o/hub, where: tools/install-review.sh}
          - {id: "ci:Site:claude", kind: ci-mention, repo: o/Site, where: .github/workflows/claude.yml}
    """)
    write(root, "_data/harness_registry.yml", """
        repos:
          - repo: site
            nwo: o/Site
            harnesses:
              - {workflow: claude, path: .github/workflows/claude.yml, kind: mention-handler, crons: [],
                 switch: null, model: claude-x}
        schedule:
          - {repo: site, workflow: deploy, path: .github/workflows/deploy.yml, cron: "5 4 * * *", ai: false}
    """)
    write(root, "docs/features/features.yml", """
        features:
          - {id: HUB-001, title: One, status: shipped, surface: ui, link: /work, docs: "docs/ONE.md#top",
             prd: [FR1, NFR2, TBD], tests: [tools/test_one.py, {na: none yet}], scenarios: [verify/one.yml]}
          - {id: HUB-002, title: Two, status: planned, link: tools/two.py}
    """)
    write(root, "tools/two.py", "x = 1\n")
    write(root, "_data/roadmap.yml", """
        - {id: FF-0001, title: Idea, status: proposed, priority: P2, repo_url: "https://github.com/o/site",
           issue_url: "https://github.com/o/hub/issues/12"}
    """)
    write(root, "docs/adr/0001-first.md", """
        # ADR 0001 — The first decision

        - **Status**: accepted
        - **Tracking**: #77
    """)
    write(root, "docs/adr/0000-template.md", "# ADR NNNN — Title\n")
    write(root, "docs/amendments/0001-rule.md", """
        # 0001 — A rule

        - **Status:** ratified
        - **Affects:** constitution § 9; FR1; HUB-001; HUB-999
    """)


class BuilderTests(unittest.TestCase):
    """A fixture checkout with one of everything the hub-independent builders read."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_fixture(self.root)
        self.g = fg.build(self.root, parts=("registry", "switches", "fleet", "agents", "governance"))

    def tearDown(self):
        self.tmp.cleanup()

    def edges(self, rel):
        return sorted((s, d) for (s, r, d) in self.g.edges if r == rel)

    def test_the_registry_gives_repos_under_one_spelling(self):
        self.assertEqual(self.edges("manages"), [("repo:o/hub", "repo:else/upstream"), ("repo:o/hub", "repo:o/site")])
        self.assertTrue(self.g.nodes["repo:else/upstream"]["attrs"]["external"])
        self.assertNotIn("external", self.g.nodes["repo:o/site"]["attrs"])
        # the registry says o/Site, the roadmap o/site, the agent o/Site: one node
        self.assertEqual([n for n in self.g.nodes if n.lower().startswith("repo:o/site")], ["repo:o/site"])

    def test_a_loop_joins_its_workflow_its_gate_and_its_group(self):
        self.assertEqual(self.edges("runs"), [("loop:hub/nightly", "workflow:o/hub:nightly")])
        self.assertIn(("loop:hub/nightly", "var:NIGHTLY_ENABLED"), self.edges("gated_by"))
        self.assertEqual(self.edges("in_group"), [("loop:hub/nightly", "group:hub-loops")])

    def test_agents_read_sources_and_sources_name_their_writers(self):
        self.assertEqual(self.edges("reads"), [("agent:ci:hub:nightly", "source:conformance"),
                                               ("agent:ci:hub:nightly", "source:usage"),
                                               ("agent:loop:nightly/step", "source:lake")])
        # a writer that is an agent id, and one that names a hub workflow file; `null` writes nothing
        self.assertEqual(self.edges("writes"), [("agent:local:review", "source:lake"),
                                                ("workflow:o/hub:nightly", "source:usage")])
        self.assertEqual(self.edges("twin_of"), [("agent:ci:hub:nightly", "agent:loop:nightly/step")])
        self.assertEqual(self.edges("part_of"), [("agent:ci:hub:nightly", "loop:hub/nightly")])
        self.assertIn(("agent:ci:Site:claude", "workflow:o/site:claude"), self.edges("defined_in"))
        self.assertIn(("agent:loop:nightly/step", "file:tools/jev/steps/nightly/step.yml"), self.edges("defined_in"))
        self.assertEqual(self.g.nodes["source:usage"]["attrs"]["slo"], "3d")

    def test_a_missing_writer_is_what_the_check_finds(self):
        found = [(f["rule"], f["node"]) for f in fg.check(self.g) if f["severity"] != "info"]
        self.assertIn(("source-without-writer", "source:conformance"), found)
        # features name three files this fixture does not have, and one it does
        missing = sorted(n for r, n in found if r == "feature-file-missing")
        self.assertEqual(missing, ["file:docs/ONE.md", "file:tools/test_one.py", "file:verify/one.yml"])
        self.assertFalse([f for f in fg.check(self.g) if f["severity"] == "error"])

    def test_the_fleet_scan_adds_other_repos_workflows(self):
        self.assertEqual(self.g.nodes["workflow:o/site:claude"]["attrs"]["models"], ["claude-x"])
        self.assertEqual(self.g.nodes["workflow:o/site:deploy"]["attrs"]["crons"], ["5 4 * * *"])
        self.assertIn(("repo:o/site", "workflow:o/site:deploy"), self.edges("owns"))

    def test_features_requirements_and_records_are_joined(self):
        self.assertEqual(self.edges("serves"), [("feature:HUB-001", "req:FR1"), ("feature:HUB-001", "req:NFR2")])
        self.assertEqual(self.edges("implemented_in"), [("feature:HUB-001", "page:/work"), ("feature:HUB-002", "file:tools/two.py")])
        self.assertEqual(self.edges("tested_by"), [("feature:HUB-001", "file:tools/test_one.py")])
        self.assertEqual(self.edges("targets"), [("roadmap:FF-0001", "repo:o/site")])
        self.assertEqual(self.edges("tracked_by"), [("adr:0001", "issue:o/hub#77"), ("roadmap:FF-0001", "issue:o/hub#12")])
        self.assertEqual(self.g.nodes["adr:0001"]["label"], "The first decision")
        self.assertNotIn("adr:0000", self.g.nodes)
        # an amendment governs what it names, when the hub has it
        self.assertEqual(self.edges("affects"), [("amendment:0001", "feature:HUB-001"), ("amendment:0001", "req:FR1")])

    def test_an_absent_or_broken_input_is_recorded_not_raised(self):
        (self.root / "_data/roadmap.yml").unlink()
        write(self.root, "_data/agents.yml", "agents: [unclosed\n")
        g = fg.build(self.root, parts=("registry", "agents", "governance"))
        inputs = {i["path"]: i for i in g.inputs}
        self.assertFalse(inputs["_data/roadmap.yml"]["present"])
        self.assertIn("unreadable", inputs["_data/agents.yml"]["problem"])
        self.assertEqual(len(g.problems), 1)
        with self.assertRaises(KeyError):
            fg.build(self.root, parts=("nonsense",))


class HubGraphTests(unittest.TestCase):
    """The hub's own graph: every input read, nothing dangling, the joins a reader relies on present."""

    @classmethod
    def setUpClass(cls):
        cls.g = fg.build(HUB)
        cls.findings = fg.check(cls.g)

    def test_every_input_is_read_without_a_problem(self):
        self.assertEqual(self.g.problems, [])
        self.assertEqual([i["path"] for i in self.g.inputs if not i["present"]], [])
        self.assertEqual([i["path"] for i in self.g.inputs if not i["count"]], [])

    def test_rebuilding_does_not_grow_the_import_path(self):
        before = len(sys.path)
        fg.build(HUB, parts=("workflows",))
        fg.build(HUB, parts=("workflows",))
        self.assertEqual(len(sys.path), before)

    def test_no_edge_dangles(self):
        self.assertEqual([f for f in self.findings if f["severity"] == "error"], [])

    def test_every_kind_and_most_relations_are_used(self):
        s = self.g.summary()
        self.assertEqual(sorted(set(fg.KINDS) - set(s["by_kind"])), [])
        self.assertGreater(s["nodes"], 800)
        for rel in ("uses", "runs", "reads", "writes", "serves", "calls", "gated_by", "publishes"):
            self.assertGreater(s["by_rel"].get(rel, 0), 0, rel)

    def test_the_summary_names_the_most_connected_nodes(self):
        hubs = self.g.summary()["hubs"]
        self.assertEqual(len(hubs), 8)
        self.assertEqual([h["edges"] for h in hubs], sorted((h["edges"] for h in hubs), reverse=True))
        for h in hubs:
            self.assertEqual(h["edges"], h["in"] + h["out"], h["id"])
            self.assertEqual(h["out"], len(list(self.g.out(h["id"]))), h["id"])
            self.assertEqual((h["kind"], bool(h["label"])), (h["id"].split(":", 1)[0], True))
        self.assertEqual(self.g.hubs(3), hubs[:3])
        self.assertEqual(self.g.hubs(0), [])

    def test_the_pulse_loop_is_joined_end_to_end(self):
        out = dict((rel, dst) for rel, dst in self.g.out("loop:hub/fleet-pulse"))
        self.assertEqual(out["runs"], "workflow:bamr87/bamr87:fleet-pulse")
        self.assertEqual(out["gated_by"], "var:FLEET_PULSE_ENABLED")
        need = {r["id"] for r in self.g.walk("agent:ci:bamr87:fleet-pulse", "lineage", depth=2)["nodes"]}
        self.assertTrue({"action:bamr87/bamr87:claude-cost", "source:actions-usage", "file:_data/actions_usage.yml"} <= need)
        hit = {r["id"] for r in self.g.walk("action:bamr87/bamr87:claude-cost", "impact", depth=2)["nodes"]}
        self.assertIn("workflow:bamr87/bamr87:fleet-pulse", hit)
        self.assertIn("agent:ci:bamr87:fleet-pulse", hit)

    def test_every_operation_is_parsed_and_most_name_their_command(self):
        ops = [n for n in self.g.nodes if n.startswith("op:")]
        with_cmd = [o for o in ops if any(rel == "runs" for rel, _ in self.g.out(o))]
        self.assertGreater(len(ops), 50)
        self.assertGreater(len(with_cmd) / len(ops), 0.8)
        self.assertIn(("runs", "cmd:lake"), self.g.out("op:lake-sync"))

    def test_every_exemption_names_something_that_exists(self):
        routes = {n["label"].split(" ", 1)[1] for n in self.g.nodes.values() if n["kind"] == "route"}
        cfg = self.g.config  # the hub's `graph:` block: the exemptions are data, reviewed by pull request
        self.assertTrue(cfg.route_exempt and cfg.command_exempt)
        for key in cfg.route_exempt:
            stem = key.rstrip("*")
            self.assertTrue(any(r == stem or (key.endswith("*") and r.startswith(stem)) for r in routes), key)
        cmds = {n.split(":", 1)[1] for n in self.g.nodes if n.startswith("cmd:")}
        self.assertEqual(sorted(set(cfg.command_exempt) - cmds), [])

    def test_the_hub_reads_its_own_graph_block(self):
        self.assertEqual(self.g.config, fg.load_config(HUB))
        self.assertEqual(self.g.config.parts, tuple(fg.BUILDERS))
        self.assertEqual(self.g.summary()["config"]["block"], "graph")

    def test_the_merged_fleet_tools_are_in_the_graph(self):
        for tool in ("fleet_overview", "fleet_work", "fleet_workflows", "workflow_lint", "work_board", "console_run"):
            self.assertIn(f"tool:{tool}", self.g.nodes)
        self.assertTrue(self.g.nodes["tool:console_run"]["attrs"].get("write"))
        self.assertIn(("calls", "route:GET /api/work"), self.g.out("tool:work_board"))

    def test_tools_and_routes_in_a_sibling_module_are_in_the_graph_too(self):
        """The PR queue's tools and two of its routes live beside server.py and app.py (they outgrew them):
        the graph reads those files as well, so a moved tool is still joined to its route."""
        self.assertIn(("calls", "route:GET /api/prs"), self.g.out("tool:pr_queue"))
        self.assertIn(("calls", "route:GET /api/prs/detail"), self.g.out("tool:pr_detail"))
        self.assertIn(("calls", "route:GET /api/prs/plans"), self.g.out("tool:pr_plans"))
        self.assertTrue(self.g.nodes["tool:pr_queue_apply"]["attrs"].get("write"))
        self.assertFalse(self.g.nodes["tool:pr_queue_plan"]["attrs"].get("write"))
        self.assertEqual([f["message"] for f in self.findings if f["rule"] == "route-without-tool" and "/api/prs" in f["message"]], [])


class ReportTests(unittest.TestCase):
    def test_a_file_names_the_hub_nodes_defined_in_it_and_no_other_repos(self):
        g = tiny()
        g.node("workflow:o/else:cost", file=".github/cost.yml")  # another repo's file of the same name
        self.assertEqual(g.starts(".github/cost.yml"), ["action:o/hub:cost"])
        self.assertEqual(g.starts("file:_data/usage.yml"), ["file:_data/usage.yml"])
        self.assertEqual(g.starts("hub/pulse"), ["loop:hub/pulse"])  # not a file: one node by its tail
        with self.assertRaises(KeyError):
            g.starts("no/such/file.yml")

    def test_the_report_groups_impact_names_what_to_regenerate_and_the_findings(self):
        g = tiny()
        g.nodes["source:usage"]["attrs"].pop("writer")  # so the report carries one finding
        doc = fg.report(g, ".github/cost.yml", depth=3)
        self.assertEqual([n["id"] for n in doc["nodes"]], ["action:o/hub:cost"])
        self.assertEqual(doc["by_kind"], {"agent": 1, "file": 1, "loop": 1, "source": 1, "workflow": 1})
        self.assertEqual([(r["node"], r["how"], r["by"]) for r in doc["regenerate"]],
                         [("file:_data/usage.yml", "published by", "workflow:o/hub:pulse"),
                          ("source:usage", "declared writer: none", "nobody")])
        self.assertEqual([(f["rule"], f["node"]) for f in doc["findings"]], [("source-without-writer", "source:usage")])
        md = doc["markdown"]
        self.assertTrue(md.startswith("### Change impact: `.github/cost.yml`"))
        self.assertIn("- `file:_data/usage.yml`: published by `workflow:o/hub:pulse`", md)
        self.assertIn("<summary>workflow (1)</summary>", md)
        self.assertIn("`tools/dash graph report .github/cost.yml --depth 3`", md)

    def test_a_finding_names_the_file_its_fix_is_made_in(self):
        g = tiny()
        g.nodes["source:usage"]["attrs"].pop("writer")
        g.node("workflow:o/hub:caller", file=".github/workflows/caller.yml")
        g.node("action:o/hub:gone")
        g.edge("workflow:o/hub:caller", "uses", "action:o/hub:gone")
        files = {f["rule"]: f["file"] for f in fg.check(g)}
        self.assertEqual(files["source-without-writer"], "_data/fleet.yml")
        self.assertEqual(files["uses-missing"], ".github/workflows/caller.yml")  # the caller, not the rule's default
        self.assertEqual(set(fg.RULE_FILES), set(fg.RULES))
        self.assertTrue(all(r["file"] for r in fg.check_doc(g)["rules"]))

    def test_an_export_of_one_kind_keeps_its_nodes_and_the_edges_that_touch_them(self):
        doc = tiny().to_doc("loop")
        self.assertEqual([n["id"] for n in doc["nodes"]], ["loop:hub/pulse"])
        self.assertEqual(sorted((e["from"], e["rel"]) for e in doc["edges"]),
                         [("loop:hub/pulse", "gated_by"), ("loop:hub/pulse", "runs"), ("repo:o/hub", "owns")])

    def test_the_view_serves_report_and_export(self):
        g = tiny()
        self.assertEqual(fg.view(action="report", node="action:o/hub:cost", graph=g)["count"], 5)
        self.assertEqual(len(fg.view(action="export", kind="var", graph=g)["nodes"]), 1)
        with self.assertRaises(ValueError):
            fg.view(action="report", graph=g)  # needs a node


class DiffTests(unittest.TestCase):
    """The fixture checkout, then a change to it: a workflow added, an edge dropped, a finding new."""

    PARTS = ("registry", "switches", "fleet", "agents", "governance")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_fixture(self.root)
        self.base = fg.build(self.root, parts=self.PARTS)
        reg = yaml.safe_load((self.root / "_data/harness_registry.yml").read_text())
        reg["schedule"].append({"repo": "site", "workflow": "audit", "path": ".github/workflows/audit.yml",
                                "cron": "9 5 * * 1", "ai": False})
        (self.root / "_data/harness_registry.yml").write_text(yaml.safe_dump(reg))
        agents = yaml.safe_load((self.root / "_data/agents.yml").read_text())
        agents["agents"][0]["reads"] = {"conformance": "x"}                      # no longer reads usage
        (self.root / "_data/agents.yml").write_text(yaml.safe_dump(agents))
        feats = yaml.safe_load((self.root / "docs/features/features.yml").read_text())
        feats["features"][1]["tests"] = ["tools/test_two.py"]                     # a test that is not there
        (self.root / "docs/features/features.yml").write_text(yaml.safe_dump(feats))
        self.head = fg.build(self.root, parts=self.PARTS)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_diff_lists_what_was_added_dropped_and_newly_found(self):
        d = fg.diff(self.base, self.head)
        self.assertFalse(d["same"])
        self.assertIn("workflow:o/site:audit", [n["id"] for n in d["nodes"]["added"]])
        self.assertIn({"from": "repo:o/site", "rel": "owns", "to": "workflow:o/site:audit"}, d["edges"]["added"])
        self.assertEqual(d["edges"]["removed"], [{"from": "agent:ci:hub:nightly", "rel": "reads", "to": "source:usage"}])
        self.assertEqual([(f["rule"], f["node"]) for f in d["findings"]["added"]],
                         [("feature-file-missing", "file:tools/test_two.py")])
        self.assertEqual(d["findings"]["removed"], [])
        self.assertEqual(d["by_kind"]["workflow"], {"added": 1, "removed": 0, "changed": 0})
        self.assertEqual(d["tally"]["edges"]["removed"], 1)

    def test_a_diff_the_other_way_round_swaps_added_and_removed(self):
        d, back = fg.diff(self.base, self.head), fg.diff(self.head, self.base)
        self.assertEqual(d["edges"]["added"], back["edges"]["removed"])
        self.assertEqual(d["findings"]["added"], back["findings"]["removed"])

    def test_a_changed_attribute_is_named_with_both_values(self):
        head = fg.build(self.root, parts=self.PARTS)
        head.nodes["source:usage"]["attrs"]["slo"] = "9d"
        changed = fg.diff(self.head, head)["nodes"]["changed"]
        self.assertEqual(changed, [{"id": "source:usage", "kind": "source", "label": "usage",
                                    "changes": {"slo": {"base": "3d", "head": "9d"}}}])

    def test_a_saved_export_is_a_base_and_a_graph_is_the_same_as_its_own_export(self):
        again = fg.Graph.from_doc(json.loads(json.dumps(self.base.to_doc())))
        self.assertTrue(fg.diff(again, self.base)["same"])
        d = fg.view(action="diff", graph=self.head, base_graph=again)
        self.assertEqual((d["base"]["label"], d["head"]["label"]), ("a saved export", "this checkout"))
        self.assertEqual(d["tally"]["findings"]["added"], 1)
        for bad in ({"schema": "other/v1"}, [], {"schema": fg.SCHEMA, "nodes": [{"label": "no id"}]},
                    {"schema": fg.SCHEMA, "nodes": [{"id": "widget:x"}]}):
            with self.assertRaises(ValueError):
                fg.Graph.from_doc(bad)

    def test_lists_are_cut_at_the_limit_and_say_so(self):
        d = fg.diff(fg.Graph("o/hub"), self.head, limit=2)
        self.assertEqual(len(d["nodes"]["added"]), 2)
        self.assertGreater(d["tally"]["nodes"]["added"], 2)
        self.assertTrue(d["truncated"])


class BaseTests(unittest.TestCase):
    """The base of a diff read from git objects: the fixture committed, then changed in the working tree."""

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                              capture_output=True, text=True, check=True).stdout

    def setUp(self):
        from fleetcore import graph_base
        self.gb = graph_base
        fg._atlas(HUB)  # the checkout's atlas, as the console has it loaded
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_fixture(self.root)
        write(self.root, ".gitignore", ".dash-lake/\n")  # the lake the fixture's `lake` source is stored at
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fixture")
        agents = self.root / "_data/agents.yml"
        self.changed = agents.read_text().replace("reads: {usage: x, conformance: x}", "reads: {conformance: x}")
        agents.write_text(self.changed)
        write(self.root, ".dash-lake/fleet.sqlite", "local state\n")  # this machine's only: never in a commit

    def tearDown(self):
        self.tmp.cleanup()
        fg._CACHE.pop(str(self.root.resolve()), None)

    def test_a_diff_against_a_commit_reads_git_objects_and_leaves_the_tree_alone(self):
        status = self.git("status", "--porcelain")
        path_before = list(sys.path)
        d = fg.view(self.root, action="diff", base="main")
        self.assertTrue(d["base"]["label"].startswith("main ("))
        self.assertIn({"from": "agent:ci:hub:nightly", "rel": "reads", "to": "source:usage"}, d["edges"]["removed"])
        self.assertEqual(d["edges"]["added"], [])
        # the ignored lake exists here and can never be in a commit: listed as local, not as a change
        self.assertEqual(d["nodes"]["changed"], [])
        self.assertEqual(d["local"], ["file:.dash-lake/fleet.sqlite"])
        # nothing checked out: the change is still in the working tree, and nothing else moved
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.assertEqual((self.root / "_data/agents.yml").read_text(), self.changed)
        self.assertEqual(sys.path, path_before)
        sha, again = self.gb.at(self.root, "HEAD")
        self.assertIs(again, self.gb.at(self.root, sha)[1])  # one build per commit

    def test_a_ref_that_is_an_option_a_range_or_unknown_is_refused(self):
        for ref in ("--output=/tmp/x", "-p", "main..HEAD", "a b", "main;rm"):
            with self.assertRaises(ValueError, msg=ref):
                self.gb.commit_of(self.root, ref)
        with self.assertRaises(self.gb.BaseError) as caught:
            self.gb.commit_of(self.root, "no-such-branch")
        self.assertIn("fetch it first", str(caught.exception))


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fg.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_summary_is_the_default_and_json_is_one_document(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("fleet graph · "))
        code, out, _ = self.run_cli("--json", "summary")
        self.assertEqual((code, json.loads(out)["schema"]), (0, "fleet-graph/v1"))
        code, after, _ = self.run_cli("summary", "--json")          # the flag reads the same after the subcommand
        self.assertEqual((code, json.loads(after)["nodes"]), (0, json.loads(out)["nodes"]))

    def test_show_impact_and_path_read_one_node(self):
        code, out, _ = self.run_cli("show", "loop:hub/fleet-pulse")
        self.assertEqual(code, 0)
        self.assertIn("—runs→ 1", out)
        code, out, _ = self.run_cli("--json", "impact", "action:bamr87/bamr87:claude-cost", "--depth", "1")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["by_kind"].keys(), {"workflow"})
        code, out, _ = self.run_cli("path", "loop:hub/fleet-pulse", "source:actions-usage")
        self.assertEqual(code, 0)
        self.assertIn("source:actions-usage", out.splitlines()[-1])

    def test_an_unknown_or_ambiguous_node_exits_2_on_stderr(self):
        code, out, err = self.run_cli("show", "no-such-node-anywhere")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no node matches", err)
        code, _, err = self.run_cli("show", "claude")
        self.assertEqual(code, 2)
        self.assertIn("matches", err)

    def test_check_passes_on_the_hub_and_a_rule_filter_counts_only_its_own(self):
        code, out, _ = self.run_cli("check")
        self.assertEqual(code, 0)
        self.assertIn("graph check: 0 error(s)", out.splitlines()[-1])
        code, out, _ = self.run_cli("--json", "check", "--rule", "dangling-edge")
        doc = json.loads(out)
        self.assertEqual((code, doc["findings"], doc["tally"]), (0, [], {"error": 0, "warn": 0, "info": 0}))

    def test_export_writes_the_whole_graph_only_when_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "graph.json"
            code, out, _ = self.run_cli("export", "--out", str(target))
            self.assertEqual(code, 0)
            doc = json.loads(target.read_text())
            self.assertEqual(doc["schema"], "fleet-graph/v1")
            self.assertEqual(len(doc["nodes"]), len({n["id"] for n in doc["nodes"]}))
            ids = {n["id"] for n in doc["nodes"]}
            self.assertEqual([e for e in doc["edges"] if e["from"] not in ids or e["to"] not in ids], [])


    def test_report_prints_markdown_and_json_carries_it_too(self):
        code, out, _ = self.run_cli("report", ".github/workflows/fleet-pulse.yml", "--depth", "1")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("### Change impact: `.github/workflows/fleet-pulse.yml`"))
        self.assertIn("published by `workflow:bamr87/bamr87:fleet-pulse`", out)
        code, out, _ = self.run_cli("--json", "report", "loop:hub/fleet-pulse")
        self.assertEqual(json.loads(out)["markdown"].splitlines()[0], "### Change impact: `loop:hub/fleet-pulse`")

    def test_diff_against_a_saved_export_of_the_same_checkout_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "graph.json"
            self.assertEqual(self.run_cli("export", "--out", str(saved))[0], 0)
            code, out, _ = self.run_cli("diff", "--base-file", str(saved))
            self.assertEqual(code, 0)
            self.assertEqual(out.splitlines()[1].strip(), "nodes +0 −0 ~0 · edges +0 −0 · findings +0 −0")
            saved.write_text("{}")
            code, _, err = self.run_cli("diff", "--base-file", str(saved))
            self.assertEqual(code, 2)
            self.assertIn("not a fleet-graph/v1 export", err)

    def test_export_of_one_kind(self):
        code, out, _ = self.run_cli("export", "--kind", "loop")
        self.assertEqual(code, 0)
        self.assertEqual({n["kind"] for n in json.loads(out)["nodes"]}, {"loop"})

class ModulesTests(unittest.TestCase):
    """The module scorecard (fleetcore/modules.py): its parsers over a fixture console, and the hub's own card."""

    FILES = {
        "tools/console/web/src/nav.ts": """
            export const NAV: NavSection[] = [
              { label: 'Fleet', items: [
                  { label: 'Map', to: '/map', icon: IconMap },
                  { label: 'Desk', to: to.desk(), icon: IconDesk },
              ] },
              { label: 'Profile', items: [
                  { label: 'Home', to: '/', icon: IconHome },
              ] },
            ];
            """,
        "tools/console/web/src/lib/links.ts": """
            export const to = {
              map: () => '/map',
              desk: () => (FIRST ? '/' : '/desk'),
            };
            """,
        "tools/console/web/src/main.tsx": """
            import { Map } from './pages/Map';
            const Desk = lazy(() => import('./pages/Desk'));
            const desk = <ErrorBoundary resetKey="desk"><Desk /></ErrorBoundary>;
            <Route path="map" element={<Map />} />
            <Route path="desk" element={desk} />
            """,
        "tools/console/web/src/pages/Map.tsx": "import { Flow } from '../components/Flow';\n",
        "tools/console/web/src/components/Flow.tsx": "import { ReactFlow } from '@xyflow/react';\n",
        "tools/console/web/src/pages/Desk.tsx": "import { Bars } from '../components/Charts';\n",
        "tools/console/assist_briefs.py": """
            BRIEFS = [{"id": "map", "paths": ["/map"], "focus": "the map", "files": ["docs/MAP.md"],
                       "tools": [("fleet_graph", "the graph")], "ops": ["graph-check"]}]
            """,
        "schemas/settings/fleet.schema.json": json.dumps({
            "properties": {"map": {"$ref": "#/$defs/Map"}},
            "$defs": {"Map": {"x-docs": "docs/MAP.md", "properties": {"depth": {"x-edit": "console"}}}}}),
        ".claude/commands/harness/map.md": "---\nmetadata:\n  ops: [graph-check]\n---\nbody\n",
        ".vscode/launch.json": '{"configurations": [{"command": "tools/dash graph check"}]}',
        "tools/tui/app.py": 'TAB_PAGES = {"tab-map": "/map"}\n',
        "test/verify/scenarios/map.yml": "id: map\nsteps:\n  - goto: /map?tab=x\n",
        "test/evidence/map/README.md": "# map\n",
    }

    def fixture(self, tmp: str) -> Path:
        root = Path(tmp)
        for rel, text in self.FILES.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(textwrap.dedent(text).lstrip())
        return root

    def graph(self) -> fg.Graph:
        g = fg.Graph("o/hub")
        for nid in ("page:/map", "page:/desk", "op:graph-check", "cmd:graph", "feature:HUB-1", "file:docs/DESK.md"):
            g.node(nid)
        g.edge("op:graph-check", "runs", "cmd:graph")
        g.edge("feature:HUB-1", "implemented_in", "page:/desk")
        g.edge("feature:HUB-1", "documented_in", "file:docs/DESK.md")
        return g

    def test_the_parsers_read_the_fixture(self):
        from fleetcore import modules
        with tempfile.TemporaryDirectory() as tmp:
            root = self.fixture(tmp)
            self.assertEqual([(i["label"], i["path"], i["section"]) for i in modules.nav(root)],
                             [("Map", "/map", "Fleet"), ("Desk", "/desk", "Fleet"), ("Home", "/", "Profile")])
            pages = modules.page_files(root)
            self.assertEqual(sorted(pages), ["/desk", "/map"])
            self.assertEqual(modules.visuals(root, pages["/map"])[0], 2)       # React Flow, one import down
            self.assertEqual(modules.visuals(root, pages["/desk"])[0], 1)      # the chart components
            self.assertEqual(modules.visuals(root, None)[0], 0)
            main = root / "tools/console/web/src/main.tsx"                     # the same table as Prettier breaks it
            main.write_text(main.read_text().replace(
                '<Route path="map" element={<Map />} />',
                '<Route\n  path="map"\n  element={\n    <Suspense fallback={null}>\n      <Map />\n    </Suspense>\n  }\n/>'))
            self.assertIn("<Route\n", main.read_text())
            self.assertEqual(modules.page_files(root), pages)
            self.assertEqual(modules.sections(root), {"docs/MAP.md": {"key": "map", "console_fields": 1}})
            self.assertEqual(modules.slash_ops(root), {"graph-check": "/harness:map"})
            self.assertEqual(modules.tui_pages(root), {"/map"})
            self.assertEqual(modules.brief_for("/map/deeper", modules.briefs(root))["id"], "map")
            self.assertEqual(modules.brief_for("/mapping", modules.briefs(root)), {})   # whole segments only

    def test_a_full_module_scores_ten_and_the_lowest_comes_first(self):
        from fleetcore import modules
        with tempfile.TemporaryDirectory() as tmp:
            doc = modules.scorecard(self.fixture(tmp), self.graph())
        self.assertEqual((doc["schema"], doc["count"], doc["max"]), ("module-scorecard/v1", 2, 10))
        desk, full = doc["modules"]                                           # Profile is the site's, not a module
        self.assertEqual(full["scores"], dict.fromkeys(modules.DIMENSIONS, 2))
        self.assertEqual(sorted(k for k, v in full["doors"].items() if v),
                         ["cli", "editor", "mcp", "operation", "slash", "terminal"])
        self.assertEqual((desk["path"], desk["total"], desk["docs"]), ("/desk", 1, ["docs/DESK.md"]))
        self.assertIn("docs/DESK.md", desk["why"]["config"])                  # the doc the feature edge named
        self.assertIn("Fleet / Desk", modules.table(doc).splitlines()[2])    # the table's first row is the lowest

    def test_the_hub_card_covers_every_module_and_graph_is_whole(self):
        from fleetcore import modules
        doc = fg.view(HUB, "modules", graph=fg.build(HUB))
        expect = [i["path"] for i in modules.nav(HUB) if i["section"] not in modules.SKIP_SECTIONS]
        self.assertEqual(sorted(r["path"] for r in doc["modules"]), sorted(expect))
        self.assertEqual([r["path"] for r in doc["modules"] if not r["path"] or not r["in_graph"] or not r["file"]], [])
        self.assertTrue(all(v in (0, 1, 2) for r in doc["modules"] for v in r["scores"].values()))
        totals = [r["total"] for r in doc["modules"]]
        self.assertEqual(totals, sorted(totals))
        graph = next(r for r in doc["modules"] if r["path"] == "/graph")
        self.assertEqual(graph["total"], doc["max"], graph["why"])
        code, out, _ = CliTests.run_cli(self, "modules")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(f"module scorecard · {doc['count']} modules"))


if __name__ == "__main__":
    unittest.main()
