#!/usr/bin/env python3
"""Tests for tools/fleetcore/settings/ — every setting of _data/fleet.yml declared once
(ADR 0021 S1): the loader, the models, the generated schema and what is read from it.
Offline, no pytest:  python3 tools/test_fleetcore_settings.py   (needs pydantic)"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

HUB = Path(__file__).resolve().parent.parent
DASH_GEN = HUB / ".github" / "scripts" / "dash-gen"
sys.path[:0] = [str(HUB / "tools"), str(DASH_GEN)]
from fleetcore import instance, settings  # noqa: E402
from fleetcore.settings import __main__ as cli  # noqa: E402
from fleetcore.settings import models, schema  # noqa: E402

# What the console could edit before the list was derived from the models
# (2026-12-06). A field added or removed on purpose changes this table too.
CONSOLE_FIELDS = """
toolchain       node:version python:version ruby:version
schedule        fleet_pulse:cron build_dash:cron issue_pipeline:cron reconcile_registry:cron update_submodules:cron
schedule        rotate_tokens:cron repo_evolution:cron repo_scout:cron weekly_closeout:cron weekly_gather:cron weekly_finalize:cron
remediation     max_candidates:int max_cross_repo:int min_runs:int min_priority:float slow_avg_min:int slow_p95_min:int
remediation     window_days:int supersede_on_success:bool interactive_dispatch_pct:int stale_after_days:int min_cost_waste_min:float
issue_pipeline  enabled:bool tiers.intake.max_issues:int tiers.intake.max_per_repo:int tiers.implement.max_issues:int
issue_pipeline  tiers.implement.max_cross_repo:int tiers.complete.max_prs:int evidence.enabled:bool evidence.max_runs:int
issue_pipeline  evidence.ttl_days:int evidence.timeout_minutes:int evidence.screenshots:bool readiness.min_score:int autonomy.default:choice
evolution       enabled:bool skip_when_open_pr:bool max_targets:int max_parallel:int signals.max_issues:int signals.max_prs:int
harness         scorecard.completion_rate_min_pct:float scorecard.effectiveness_min_pct:float trip_wires.stale_data_days:int
harness         trip_wires.conformance_stale_days:int trip_wires.pass_rate_floor_pct:float trip_wires.waste_ceiling_pct:float
harness         trip_wires.cost_spike_multiplier:float trip_wires.cost_spike_min_runs:int trip_wires.cost_spike_min_avg_min:float
harness         trip_wires.standing_failures_max:int trip_wires.credential_grace_days:int agentic.shadow_days:int
harness         agentic.parity_tolerance_pct:float agentic.unknown_cost_max_pct:float
graph           cache_s:int depth:int limit:int diff_base:value
space review.copy_min_kb:int review.unnamed_min_kb:int review.folder_files:int review.folder_depth:int review.file_lines:int review.history_ratio:int review.history_min_mb:int
harnesses       baseline.require_mention_handler:bool baseline.require_agent_context:bool baseline.require_oauth_secret:bool exempt:list
harnesses       throughput.max_scheduled_ai_per_day_fleet:int throughput.max_scheduled_ai_per_day_repo:int
harnesses       throughput.max_ai_crons_per_utc_hour:int budget.monthly_ai_usd:float budget.monthly_actions_minutes:int
harnesses       budget.trend_warn_pct:float inventory.max_workflow_files:int inventory.schedule_limit:int attention_max:int
observability   logs.retention_days.actions:int logs.retention_days.container:int logs.retention_days.app:int
observability   logs.rollover.max_primary_shard_size:version logs.rollover.max_age:version logs.disk_budget_gb:int
observability   logs.ship.batch:int logs.ship.logs:choice portal.embed:bool
ai_auth         default:choice
rotation        enabled:bool only_stale:bool max_repos:int max_failures:int fail_on_unreachable:bool variables.enabled:bool
rotation        variables.warn_on_fallback:bool
variables       NODE_VERSION:value PYTHON_VERSION:value RUBY_VERSION:value FLEET_HUB:value
"""


def subset(part: dict, whole: dict, prefix: str = "") -> list[str]:
    """Every key of `part` whose value `whole` holds differently."""
    out = []
    for key, value in part.items():
        held = whole.get(key, "absent")
        out += subset(value, held, f"{prefix}{key}.") if isinstance(value, dict) and isinstance(held, dict) and held \
            else [] if value == held else [f"{prefix}{key}: {value!r} != {held!r}"]
    return out


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def file(self, text: str) -> Path:
        path = self.root / "_data" / "fleet.yml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def problems(self, text: str) -> list[tuple[str, str]]:
        return [(p.level, p.path) for p in settings.load(path=self.file(text)).problems()]


class LiveFile(unittest.TestCase):
    """This checkout's fleet.yml, its schema and the workflows that repeat a version."""

    def test_fleet_yml_is_valid(self):
        self.assertEqual([str(p) for p in settings.load(HUB).problems() if p.level == "error"], [])

    def test_the_committed_schema_is_the_models(self):
        self.assertEqual(schema.SCHEMA_PATH.read_text(encoding="utf-8"), schema.render(schema.generate()),
                         "run tools/dash config schema --write")

    def test_workflow_fallbacks_equal_the_toolchain(self):
        tools = settings.load(HUB).typed().toolchain
        rx = re.compile(r"vars\.(NODE|PYTHON|RUBY)_VERSION \|\| '([^']+)'")
        found = [(wf.name, name.lower(), literal) for wf in sorted((HUB / ".github" / "workflows").glob("*.yml"))
                 for name, literal in rx.findall(wf.read_text(encoding="utf-8"))]
        self.assertGreaterEqual(len(found), 8)
        self.assertEqual([f for f in found if f[2] != getattr(tools, f[1])], [])


class Loader(Fixture):
    def test_an_instance_reads_the_same_values_as_instance_py(self):
        self.file("hub: {repo: acme/.github, owners: [acme]}\nremediation: {max_candidates: 2, min_runs: }\n")
        s = settings.load(self.root)
        self.assertEqual(s.values, instance.settings(self.root))
        self.assertEqual(settings.load(HUB).values, instance.settings(HUB))

    def test_where_each_value_came_from(self):
        self.file("hub: {repo: acme/.github}\nremediation: {max_candidates: 2, min_runs: }\n")
        s = settings.load(self.root)
        self.assertEqual((s.get("remediation.max_candidates"), s.source("remediation.max_candidates")), (2, "instance overlay"))
        self.assertEqual(s.source("remediation.min_runs"), "framework file")      # an empty key unsets nothing
        self.assertIsNotNone(s.get("remediation.min_runs"))
        self.assertEqual(s.source("remediation"), "framework file + instance overlay")
        self.assertEqual((s.get("remediation.billing_block_issue"), s.source("remediation.billing_block_issue")), (268, "model default"))
        self.assertEqual((s.get("hub.bot_name"), s.source("hub.bot_name")), ("", "model default"))  # never this checkout's
        self.assertEqual((s.get("no.such.key"), s.source("no.such.key")), (None, None))
        self.assertEqual(s.get("no.such.key", 7), 7)

    def test_an_unreadable_file_is_a_problem_and_not_a_crash(self):
        missing = settings.load(path=self.root / "fleet.yml")
        self.assertEqual(missing.values, {})
        self.assertIn("cannot be read", str(missing.problems()[0]))
        for text, why in (("a: [", "is not valid YAML"), ("- a\n", "is not a map")):
            self.assertIn(why, str(settings.load(path=self.file(text)).problems()[0]))

    def test_reading_needs_no_pydantic(self):
        code = ("import sys; sys.modules['pydantic'] = None; sys.path[:0] = ['tools/console', 'tools']\n"
                "import core; from fleetcore import settings\n"
                "print(len(core.CONFIG_FIELDS), settings.load().get('remediation.max_candidates') is not None)")
        out = subprocess.run([sys.executable, "-c", code], cwd=HUB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split()[-2:], ["103", "True"], out.stderr)


class Validation(Fixture):
    def test_a_bad_value_is_named_by_its_path(self):
        for text, path in (("remediation: {max_candidates: four}", "remediation.max_candidates"),
                           ("issue_pipeline: {tiers: {intake: {max_issues: -1}}}", "issue_pipeline.tiers.intake.max_issues"),
                           ("issue_pipeline: {tiers: {intake: {max_issues: '8'}}}", "issue_pipeline.tiers.intake.max_issues"),
                           ("schedule: {fleet_pm: daily}", "schedule.fleet_pm"),
                           ("toolchain: {node: 20}", "toolchain.node"),
                           ("ai_auth: {default: token}", "ai_auth.default"),
                           ("harnesses: {budget: {monthly_ai_usd: .inf}}", "harnesses.budget.monthly_ai_usd"),
                           ("rotation: {hub_first: false}", "rotation.hub_first"),
                           ("issue_pipeline: {autonomy: {never_merge: false}}", "issue_pipeline.autonomy.never_merge"),
                           ("hub: bamr87/bamr87", "hub")):
            with self.subTest(text):
                self.assertEqual(self.problems(text), [("error", path)])

    def test_an_unknown_key_warns_only_where_a_model_is_declared(self):
        self.assertEqual(self.problems("remediation: {max_candidate: 4}"), [("warn", "remediation.max_candidate")])
        self.assertEqual(self.problems("schedule: {a_new_loop: '7 1 * * *'}\nvariables: {A_SWITCH: 'true'}\nbudget: {any: thing}"), [])

    def test_an_empty_key_is_not_set(self):
        self.assertEqual(self.problems("harnesses: {exempt: }\nai_auth:\n  groups:\nevolution:\n"), [])

    def test_one_version_declared_twice_moves_together(self):
        self.assertEqual(self.problems("toolchain: {node: '22'}\nvariables: {NODE_VERSION: '20'}"), [("error", "variables.NODE_VERSION")])
        self.assertEqual(self.problems("toolchain: {node: '22'}\nvariables: {NODE_VERSION: '22'}"), [])


class Derived(unittest.TestCase):
    def test_the_console_edits_the_fields_it_always_has(self):
        want: dict[str, list[str]] = {}
        for line in CONSOLE_FIELDS.split("\n"):
            if line:
                want.setdefault(line.split()[0], []).extend(line.split()[1:])
        got = {s["key"]: [f"{path}:{f['kind']}" for path, f in s["fields"].items()] for s in settings.sections()}
        self.assertEqual(got, want)
        self.assertEqual(list(got), list(want))
        for s in settings.sections():
            self.assertTrue(s["title"] and s["blurb"] and (HUB / s["doc"]).is_file(), s["key"])
            self.assertTrue(all(f["help"] for f in s["fields"].values()), s["key"])

    def test_defaults_equal_the_fallbacks_of_the_readers_that_have_not_moved(self):
        import evolution
        import fleet_observe
        import harness
        import harness_registry as hr
        import issue_pipeline

        spec = importlib.util.spec_from_file_location("fleet_config", HUB / "tools" / "fleet-config.py")
        fleet_config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fleet_config)
        d = models.FleetSettings().model_dump()
        # Tables the reader fills in itself; the model leaves them empty.
        pipeline = {k: v for k, v in issue_pipeline.DEFAULT_CONFIG.items() if k not in ("hub", "owners", "labels")}
        logs = {k: v for k, v in fleet_observe.DEFAULT_LOGS.items() if k not in ("datasets", "redact")}
        for name, held, reader in (
                ("evolution", d["evolution"], evolution.DEFAULTS),
                ("issue_pipeline", d["issue_pipeline"], pipeline),
                ("harness", d["harness"], {"scorecard": harness.DEFAULT_SCORECARD, "trip_wires": harness.DEFAULT_TRIP_WIRES,
                                           "agentic": harness.DEFAULT_AGENTIC}),
                ("harnesses", d["harnesses"], {"baseline": hr.DEFAULT_BASELINE, "throughput": hr.DEFAULT_THROUGHPUT, "budget": hr.DEFAULT_BUDGET,
                                               "inventory": hr.DEFAULT_INVENTORY, "attention_max": hr.DEFAULT_ATTENTION_MAX}),
                ("observability.logs", d["observability"]["logs"], logs),
                ("ai_auth", d["ai_auth"], {"methods": fleet_config.AUTH_METHODS_DEFAULT, "default": ",".join(fleet_config.AUTH_ORDER_DEFAULT)}),
                ("rotation", d["rotation"], fleet_config.ROTATION_DEFAULTS)):
            with self.subTest(name):
                self.assertEqual(subset(reader, held), [])

    def test_remediation_defaults_equal_its_reader(self):
        import remediation

        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "fleet.yml"
            empty.write_text("{}\n", encoding="utf-8")
            reader = {k: v for k, v in remediation.load_config(empty).items() if k != "severity"}
        held = models.Remediation().model_dump()
        self.assertEqual({k: v for k, v in reader.items() if k in held and held[k] != v}, {})


class Cli(Fixture):
    def test_validate(self):
        self.assertEqual(run("validate", "--file", str(self.file("evolution: {max_targets: 3, max_target: 3}"))),
                         (0, "  ! evolution.max_target: no model declares this key; add it to tools/fleetcore/settings/models.py, "
                             "or fix the typo\nsettings: ok, 1 unknown key(s)\n"))
        code, out = run("validate", "--json", "--file", str(self.file("evolution: {max_targets: x}")))
        self.assertEqual((code, json.loads(out)["problems"][0]["path"]), (1, "evolution.max_targets"))

    def test_explain(self):
        self.file("hub: {repo: acme/.github}\nremediation: {max_candidates: 2}\nbudget: {acme: 1}\n")
        code, out = run("explain", "remediation.max_candidates", "--instance", str(self.root), "--json")
        doc = json.loads(out)
        self.assertEqual((code, doc["value"], doc["source"], doc["default"], doc["accepts"]), (0, 2, "instance overlay", 6, "int, at least 0"))
        self.assertIn("not validated", run("explain", "budget.acme", "--instance", str(self.root))[1])
        self.assertEqual(run("explain", "no.such.key")[0], 1)

    def test_schema_check(self):
        self.assertEqual(run("schema", "--check")[0], 0)
        self.assertEqual(yaml.safe_load(run("schema")[1]), schema.committed())


if __name__ == "__main__":
    unittest.main()
