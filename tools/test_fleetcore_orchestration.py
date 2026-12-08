#!/usr/bin/env python3
"""Tests for tools/fleetcore/orchestration.py — the loop index as one read model
(`orchestration/v1`, docs/ORCHESTRATION.md): the hub's own index is complete
(every hub switch, schedule key, hub agent, learning loop and call site belongs
to exactly one loop), a malformed index is refused, each finding rule fires on
the disagreement it names, and every setting carries the path it lives at.
Offline, no pytest:  python3 tools/test_fleetcore_orchestration.py"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import orchestration as orch  # noqa: E402

HUB = Path(__file__).resolve().parent.parent


def fleet(**over) -> dict:
    """A small fleet.yml: two CI loops and one local job."""
    doc = {
        "hub": {"repo": "o/hub"},
        "schedule": {"repo_scout": "37 4 * * *", "nightly_build": "7 3 * * *"},
        "variables": {"SCOUT_ON": "true"},
        "scout": {"enabled": True, "max_turns": 40, "model": "m-1", "kinds": ["fix", "feature"],
                  "deep": {"a": {"b": {"c": {"d": 1}}}}},
        "budget": {"call_sites": {"repo-scout.yml:scout": 8}},
        "learning": {"mode": "shadow", "loops": {"repo-scout": {"kind": "issue", "labels": ["ai-scout"]}}},
        "harness": {"agents": {"ci:o/hub:repo-scout": {"reads": ["registry"]}}},
        "switches": {"loops": {
            "hub/repo-scout": {"workflow": ".github/workflows/repo-scout.yml", "default": "off", "state": "unverified",
                               "gate": {"kind": "repo_variable", "name": "SCOUT_ON", "semantics": "opt_in"},
                               "cron": "37 4 * * *"},
            "hub/nightly-build": {"workflow": ".github/workflows/nightly-build.yml", "default": "on",
                                  "gate": {"kind": "none"}, "cron": "7 3 * * *"},
            "fleet/other": {"workflow": ".github/workflows/x.yml"},
        }},
        "orchestration": {"schema": orch.SCHEMA, "loops": {
            "repo-scout": {"title": "Scout", "kind": "scheduled", "blocks": ["scout"], "learning": ["repo-scout"],
                           "doc": "docs/SCOUT.md", "console": {"id": "repo_scout", "outputs": [], "ops": ["scout"]}},
            "nightly-build": {"title": "Nightly build", "kind": "scheduled"},
            "sync": {"title": "Sync", "kind": "local", "entry": "tools/sync.sh", "agents": ["local:sync"]},
        }},
    }
    doc.update(over)
    return doc


TIER = {"id": "jev:tier1", "kind": "jev-tier", "model": ["m-1", "m-2"]}
AGENTS = [
    {"id": "ci:o/hub:repo-scout", "repo": "o/hub", "kind": "ci-scheduled", "where": ".github/workflows/repo-scout.yml",
     "model": "m-1", "budget": {"per_run_usd": 8.0}, "switch": {"loop": "hub/repo-scout"}, "gaps": ["R2:missing:x"]},
    {"id": "loop:repo-scout/scout", "kind": "loop-step", "where": "tools/jev/steps/repo-scout/scout.yml",
     "model": "m-1", "switch": {"config": "scout.enabled"}},
    {"id": "local:sync", "kind": "local-job", "where": "tools/sync.sh"},
    {"id": "ci:o/leaf:claude", "repo": "o/leaf", "kind": "ci-mention", "model": "m-3", "gaps": ["R6"]},
]

WORKFLOWS = {
    "repo-scout.yml": "name: scout\non:\n  schedule:\n    - cron: '37 4 * * *'\n  workflow_dispatch: {}\njobs: {}\n",
    "nightly-build.yml": "name: build\non:\n  schedule:\n    - cron: '7 3 * * *'\njobs: {}\n",
}


class Root:
    """A throwaway checkout with fleet.yml, agents.yml, workflows, docs and entries."""

    def __init__(self, fleet_doc: dict, agents: list[dict] | None = None, workflows: dict | None = None):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "_data").mkdir()
        (self.root / ".github" / "workflows").mkdir(parents=True)
        (self.root / "docs").mkdir()
        (self.root / "tools").mkdir()
        (self.root / "docs" / "SCOUT.md").write_text("# scout\n")
        (self.root / "tools" / "sync.sh").write_text("#!/bin/sh\n")
        self.write(fleet_doc, AGENTS if agents is None else agents)
        for name, text in (WORKFLOWS if workflows is None else workflows).items():
            (self.root / ".github" / "workflows" / name).write_text(text)

    def write(self, fleet_doc: dict, agents: list[dict] | None = None) -> None:
        (self.root / "_data" / "fleet.yml").write_text(yaml.safe_dump(fleet_doc, sort_keys=False))
        if agents is not None:
            (self.root / "_data" / "agents.yml").write_text(yaml.safe_dump({"schema": "agents/v1", "agents": agents}))

    def __enter__(self) -> Path:
        return self.root

    def __exit__(self, *exc) -> None:
        self.dir.cleanup()


def rules(doc: dict, severity: str | None = None) -> list[str]:
    return sorted(f["rule"] for f in doc["findings"] if severity is None or f["severity"] == severity)


def loop(doc: dict, lid: str) -> dict:
    return next(lp for lp in doc["loops"] if lp["id"] == lid)


class HubIndex(unittest.TestCase):
    """The committed index: complete, every path real, and the Loops page's rows unchanged."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = orch.build(HUB)

    def test_no_error_findings(self) -> None:
        errors = orch.check(self.doc)
        self.assertEqual(errors, [], "\n".join(f"{f['rule']}: {f['message']}" for f in errors))

    def test_every_hub_agent_has_one_loop(self) -> None:
        claimed = [a["id"] for lp in self.doc["loops"] for a in lp["agents"]]
        self.assertEqual(len(claimed), len(set(claimed)))
        self.assertEqual(self.doc["totals"]["agents"], len(claimed))
        self.assertGreater(self.doc["totals"]["ai"], 0)

    def test_console_rows_keep_the_loops_page_shape(self) -> None:
        rows = orch.console_loops(HUB)
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(set(row), {"id", "title", "workflow", "schedule_key", "doc", "outputs", "local_ops"})
        ids = [r["id"] for r in rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("repo_scout", ids)

    def test_fleet_agents_are_the_other_repos(self) -> None:
        fa = self.doc["fleet_agents"]
        self.assertNotIn(self.doc["hub"], [r["repo"] for r in fa["by_repo"]])
        self.assertEqual(fa["agents"], sum(r["agents"] for r in fa["by_repo"]))


class IndexShape(unittest.TestCase):
    def refuses(self, doc: dict, text: str) -> None:
        with self.assertRaises(orch.ConfigError) as ctx:
            orch.index(doc)
        self.assertIn(text, str(ctx.exception))

    def test_missing_block(self) -> None:
        self.refuses({}, "no `orchestration.loops`")

    def test_schema_marker(self) -> None:
        self.refuses({"orchestration": {"schema": "orchestration/v0", "loops": {"a": {}}}}, "orchestration/v1")

    def test_unknown_key_is_refused_not_ignored(self) -> None:
        doc = fleet()
        doc["orchestration"]["loops"]["sync"]["agnets"] = ["local:sync"]
        self.refuses(doc, "unknown key(s) agnets")

    def test_kind(self) -> None:
        doc = fleet()
        doc["orchestration"]["loops"]["sync"]["kind"] = "cron"
        self.refuses(doc, "kind must be one of")

    def test_list_fields(self) -> None:
        doc = fleet()
        doc["orchestration"]["loops"]["sync"]["agents"] = "local:sync"
        self.refuses(doc, "must be a list of names")

    def test_console_needs_an_id(self) -> None:
        doc = fleet()
        doc["orchestration"]["loops"]["sync"]["console"] = {"outputs": []}
        self.refuses(doc, "console needs an `id`")


class Join(unittest.TestCase):
    def test_clean_fixture(self) -> None:
        with Root(fleet()) as root:
            doc = orch._build(root)
        self.assertEqual(rules(doc, "error"), [])
        scout = loop(doc, "repo-scout")
        self.assertEqual(scout["schedule"], {"key": "repo_scout", "contract": "37 4 * * *", "workflow": ["37 4 * * *"]})
        self.assertEqual([s["key"] for s in scout["switches"]], ["hub/repo-scout"])
        self.assertEqual([a["id"] for a in scout["agents"]], ["ci:o/hub:repo-scout", "loop:repo-scout/scout"])
        self.assertEqual(scout["budget"], {"call_sites": {"repo-scout.yml:scout": 8}, "per_run_usd": 8.0})
        self.assertEqual(scout["graph_node"], "workflow:o/hub:repo-scout")
        self.assertTrue(scout["ai"])
        self.assertFalse(loop(doc, "nightly-build")["ai"])
        sync = loop(doc, "sync")
        self.assertIsNone(sync["workflow"])
        self.assertEqual([a["id"] for a in sync["agents"]], ["local:sync"])
        self.assertEqual(doc["fleet_agents"]["by_repo"], [{"repo": "o/leaf", "agents": 1, "with_gaps": 1,
                                                          "models": ["m-3"]}])

    def test_a_tier_list_of_models(self) -> None:
        doc = fleet()
        doc["orchestration"]["loops"]["sync"]["agents"] = ["local:sync", "jev:tier1"]
        with Root(doc, agents=[*AGENTS, TIER]) as root:
            out = orch._build(root)
        self.assertEqual(loop(out, "sync")["models"], ["m-1", "m-2"])

    def test_unclaimed_and_twice_claimed(self) -> None:
        doc = fleet()
        doc["schedule"]["orphan_job"] = "1 1 * * *"
        doc["orchestration"]["loops"]["sync"]["switches"] = ["hub/repo-scout"]
        with Root(doc, agents=[*AGENTS, TIER]) as root:
            out = orch._build(root)
        self.assertIn("schedule-unclaimed", rules(out, "error"))
        self.assertIn("switch-claimed-twice", rules(out, "error"))
        self.assertIn("agent-unclaimed", rules(out, "error"))  # jev:tier1 belongs to no loop here

    def test_references_that_do_not_resolve(self) -> None:
        doc = fleet()
        entry = doc["orchestration"]["loops"]["repo-scout"]
        entry.update(blocks=["scout", "nope"], learning=["repo-scout", "ghost"], doc="docs/MISSING.md",
                     agents=["local:ghost"], schedule="no_such_key")
        with Root(doc) as root:
            out = orch._build(root)
        for rule in ("block-unknown", "learning-unknown", "doc-missing", "agent-unknown", "schedule-unknown"):
            self.assertIn(rule, rules(out, "error"))

    def test_missing_workflow_file(self) -> None:
        with Root(fleet(), workflows={"repo-scout.yml": WORKFLOWS["repo-scout.yml"]}) as root:
            out = orch._build(root)
        self.assertIn("workflow-missing", rules(out, "error"))


class Unreadable(unittest.TestCase):
    """A file that is there and does not parse is named with its reason, never read as absent."""

    def test_a_fleet_yml_that_does_not_parse(self) -> None:
        with Root(fleet()) as root:
            (root / "_data" / "fleet.yml").write_text("hub: {repo: o/hub}\nschedule: [\n")
            for read in (orch._build, orch.console_loops):
                with self.assertRaises(orch.ConfigError) as ctx:
                    read(root)
                self.assertIn("_data/fleet.yml does not parse at line", str(ctx.exception))
            (root / "_data" / "fleet.yml").unlink()
            with self.assertRaisesRegex(orch.ConfigError, "does not exist"):
                orch._build(root)

    def test_an_agents_yml_that_does_not_parse(self) -> None:
        with Root(fleet()) as root:
            (root / "_data" / "agents.yml").write_text("agents: [\n")
            with self.assertRaisesRegex(orch.ConfigError, "_data/agents.yml does not parse"):
                orch._build(root)

    def test_a_workflow_that_does_not_parse_is_not_missing(self) -> None:
        for text in ("on: [\n", "just text\n"):
            with Root(fleet(), workflows=dict(WORKFLOWS, **{"nightly-build.yml": text})) as root:
                out = orch._build(root)
            found = [(f["rule"], f["loop"]) for f in out["findings"] if f["severity"] == "error"]
            self.assertEqual(found, [("workflow-unreadable", "nightly-build")], text)

    def test_a_broken_index_is_not_an_empty_loops_page(self) -> None:
        doc = fleet()
        doc["orchestration"]["loops"]["sync"]["agnets"] = ["local:sync"]   # an entry with no console block
        with Root(doc) as root, self.assertRaisesRegex(orch.ConfigError, "unknown key"):
            orch.console_loops(root)


class Disagreements(unittest.TestCase):
    def test_a_scheduled_loop_whose_workflow_lost_its_cron(self) -> None:
        wfs = dict(WORKFLOWS, **{"nightly-build.yml": "name: build\non:\n  workflow_dispatch: {}\njobs: {}\n"})
        with Root(fleet(), workflows=wfs) as root:
            out = orch._build(root)
        missing = [f for f in out["findings"] if f["rule"] == "cron-missing"]
        self.assertEqual([(f["severity"], f["loop"]) for f in missing], [("warn", "nightly-build")])
        self.assertIn("schedule.nightly_build is '7 3 * * *'", missing[0]["message"])

    def test_the_hubs_own_override_is_the_projected_value(self) -> None:
        for repo in ("hub", "o/hub"):
            doc = fleet(variable_overrides={repo: {"SCOUT_ON": "false"}, "leaf": {"SCOUT_ON": "true"}})
            doc["switches"]["loops"]["hub/repo-scout"]["state"] = "off"
            with Root(doc) as root:  # recorded off and overridden off: one answer, whatever variables: says
                out = orch._build(root)
            sw = loop(out, "repo-scout")["switches"][0]
            self.assertEqual(sw["variable_value"], "false")
            self.assertTrue(sw["variable_path"].startswith("variable_overrides."), sw["variable_path"])
            self.assertEqual(rules(out, "warn"), [])
            doc["switches"]["loops"]["hub/repo-scout"]["state"] = "on"
            with Root(doc) as root:  # recorded on, overridden off
                two = [f for f in orch._build(root)["findings"] if f["rule"] == "switch-two-states"]
            self.assertEqual([f["path"] for f in two], [sw["variable_path"]])
        doc = fleet(variable_overrides={"leaf": {"SCOUT_ON": "false"}, "hub": {"NOT_CANONICAL": "x"}})
        with Root(doc) as root:  # another repo's override, and one the contract does not declare: not the hub's
            sw = loop(orch._build(root), "repo-scout")["switches"][0]
        self.assertEqual((sw["variable_value"], sw["variable_path"]), ("true", "variables.SCOUT_ON"))

    def test_cron_drift(self) -> None:
        wfs = dict(WORKFLOWS, **{"repo-scout.yml": WORKFLOWS["repo-scout.yml"].replace("37 4", "37 5")})
        with Root(fleet(), workflows=wfs) as root:
            out = orch._build(root)
        self.assertIn("cron-drift", rules(out, "warn"))

    def test_switch_restates_another_cron(self) -> None:
        doc = fleet()
        doc["switches"]["loops"]["hub/nightly-build"]["cron"] = "8 3 * * *"
        with Root(doc) as root:
            out = orch._build(root)
        drift = [f for f in out["findings"] if f["rule"] == "switch-cron-drift"]
        self.assertEqual([f["loop"] for f in drift], ["nightly-build"])

    def test_a_canonical_variable_is_its_own_record(self) -> None:
        with Root(fleet()) as root:  # opt_in, default off, unverified, and variables projects "true"
            out = orch._build(root)
        proj = [f for f in out["findings"] if f["rule"] == "switch-projected"]
        self.assertEqual([(f["severity"], f["loop"], f["path"]) for f in proj], [("info", "repo-scout", "variables.SCOUT_ON")])
        self.assertEqual(rules(out, "warn"), [])
        with Root(fleet(variables={"SCOUT_ON": "false"})) as root:  # projects the default: nothing to say
            self.assertNotIn("switch-projected", rules(orch._build(root)))

    def test_two_recorded_states(self) -> None:
        doc = fleet()
        doc["switches"]["loops"]["hub/repo-scout"]["state"] = "off"
        with Root(doc) as root:  # recorded off, projected on
            out = orch._build(root)
        self.assertIn("switch-two-states", rules(out, "warn"))
        self.assertNotIn("switch-projected", rules(out))
        doc["switches"]["loops"]["hub/repo-scout"]["state"] = "on"
        with Root(doc) as root:  # recorded on, projected on: one record
            out = orch._build(root)
        self.assertNotIn("switch-two-states", rules(out))

    def test_scheduled_without_a_schedule_key(self) -> None:
        doc = fleet()
        del doc["schedule"]["nightly_build"]
        with Root(doc) as root:
            out = orch._build(root)
        self.assertIn("schedule-undeclared", rules(out, "warn"))

    def test_block_holds_the_loop_off(self) -> None:
        doc = fleet()
        doc["scout"]["enabled"] = False
        doc["switches"]["loops"]["hub/repo-scout"]["default"] = "on"
        doc["switches"]["loops"]["hub/repo-scout"]["gate"]["semantics"] = "opt_out"
        with Root(doc) as root:
            self.assertIn("block-off", rules(orch._build(root), "info"))

    def test_agent_gaps_are_info(self) -> None:
        with Root(fleet()) as root:
            out = orch._build(root)
        gap = next(f for f in out["findings"] if f["rule"] == "agent-gaps")
        self.assertEqual((gap["severity"], gap["loop"]), ("info", "repo-scout"))
        self.assertIn("R2", gap["message"])


class Settings(unittest.TestCase):
    def test_every_setting_with_its_path(self) -> None:
        with Root(fleet()) as root:
            got = orch.view(root, "repo-scout")["loop"]["settings"]
        paths = {r["path"]: r for r in got}
        self.assertEqual(paths["schedule.repo_scout"]["value"], "37 4 * * *")
        self.assertEqual(paths["scout.max_turns"]["value"], 40)
        self.assertEqual(paths["scout.kinds"]["value"], ["fix", "feature"])
        self.assertEqual(paths['budget.call_sites."repo-scout.yml:scout"']["value"], 8)
        self.assertEqual(paths["learning.loops.repo-scout.kind"]["source"], "learning")
        self.assertEqual(paths['harness.agents."ci:o/hub:repo-scout".reads']["value"], ["registry"])
        self.assertEqual(paths["switches.loops.hub/repo-scout.default"]["value"], "off")
        self.assertEqual(paths["scout.deep.a.b.c"]["value"], "{1 keys}")  # deeper than MAX_DEPTH: one value

    def test_long_list_is_counted(self) -> None:
        doc = fleet()
        doc["scout"]["kinds"] = [f"k{i}" for i in range(orch.MAX_LIST + 1)]
        with Root(doc) as root:
            rows = {r["path"]: r["value"] for r in orch.view(root, "repo-scout")["loop"]["settings"]}
        self.assertEqual(rows["scout.kinds"], f"[{orch.MAX_LIST + 1} items]")

    def test_console_id_resolves_and_unknown_raises(self) -> None:
        with Root(fleet()) as root:
            self.assertEqual(orch.view(root, "repo_scout")["loop"]["id"], "repo-scout")
            with self.assertRaises(KeyError):
                orch.view(root, "nope")


class Reading(unittest.TestCase):
    def test_on_read_as_true(self) -> None:
        with Root(fleet()) as root:
            self.assertEqual(orch.workflow_crons(root, ".github/workflows/repo-scout.yml"), ["37 4 * * *"])
            self.assertIsNone(orch.workflow_crons(root, ".github/workflows/absent.yml"))

    def test_rebuilt_when_a_file_changes(self) -> None:
        def settle(root: Path, age_s: float) -> None:
            """yamlio caches only a file old enough that a later write must move its stamp."""
            when = time.time() - age_s
            for f in root.rglob("*"):
                if f.is_file():
                    os.utime(f, (when, when))

        with Root(fleet()) as root:
            settle(root, 60)
            first = orch.build(root)
            self.assertIs(orch.build(root), first)
            doc = fleet()
            doc["orchestration"]["loops"]["sync"]["title"] = "Sync, renamed"
            (root / "_data" / "fleet.yml").write_text(yaml.safe_dump(doc, sort_keys=False))
            settle(root, 30)
            self.assertEqual(loop(orch.build(root), "sync")["title"], "Sync, renamed")


class CommandLine(unittest.TestCase):
    def test_check_exit_codes(self) -> None:
        import contextlib
        import io
        with Root(fleet()) as root, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(orch.main(["--root", str(root), "--check"]), 0)
        doc = fleet()
        doc["schedule"]["orphan_job"] = "1 1 * * *"
        with Root(doc) as root, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(orch.main(["--root", str(root), "--check"]), 1)
            self.assertEqual(orch.main(["--root", str(root), "nope"]), 2)


if __name__ == "__main__":
    unittest.main()
