"""Every setting of `_data/fleet.yml` the framework knows, declared once (ADR 0021 decision 2).

One pydantic model per top-level section. A field carries its type, its default,
what it means and where it may be edited; the JSON Schema, the console's form,
`dash config validate` and `explain`, and the editor's completion are derived
from it (schema.py). This is the one module here that needs pydantic.

Adding a setting: add the field, then `tools/dash config schema --write`.

  flag / whole / number / text / choice / names   a setting the console may edit
                                                  (`x-edit: console`, an allowlist)
  by_file                                         a setting changed only in the file, by PR
  block                                           a nested group

A default is what the reader falls back to today when the key is absent, which
is not always the value the file sets. test_fleetcore_settings.py holds each to
its reader's own copy until that reader moves onto `settings.load()`.

Values are strict: a quoted "8" is not a number and 1 is not true, because that
is how the readers see them. An unknown key is a warning, never an error. A
section with no model here passes through unchecked.
"""
from __future__ import annotations

from typing import Annotated, Any, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .load import Problem
from .schema import PATTERNS


# --------------------------------------------------------------------------- #
# field and section helpers
# --------------------------------------------------------------------------- #
def _console(kind: str, default: Any, help: str, **rules: Any) -> Any:
    return Field(default, description=help, json_schema_extra={"x-edit": "console", "x-kind": kind}, **rules)


def flag(default: bool, help: str) -> Any:
    return _console("bool", default, help)


def whole(default: int, help: str) -> Any:
    return _console("int", default, help, ge=0)


def number(default: float, help: str) -> Any:
    return _console("float", default, help, ge=0, allow_inf_nan=False)


def text(kind: str, help: str, default: str = "") -> Any:
    """One line of a declared shape (schema.PATTERNS). The default "" means nothing is declared."""
    return _console(kind, default, help, pattern=PATTERNS[kind])


def choice(default: str, help: str) -> Any:
    return _console("choice", default, help)


def names(help: str) -> Any:
    return Field(default_factory=list, description=help, json_schema_extra={"x-edit": "console", "x-kind": "list", "default": []})


def by_file(default: Any, help: str = "") -> Any:
    extra: dict[str, Any] = {"x-edit": "file"}
    if isinstance(default, (dict, list)):
        if default:  # a factory's value reaches the schema only when declared; an empty one reads as not set
            extra["default"] = default
        return Field(default_factory=lambda: type(default)(default), description=help or None, json_schema_extra=extra)
    return Field(default, description=help or None, json_schema_extra=extra)


def block(model: type[BaseModel]) -> Any:
    return Field(default_factory=model)


def section(title: str, docs: str, blurb: str) -> ConfigDict:
    return ConfigDict(json_schema_extra={"title": title, "description": blurb, "x-docs": docs})


class Block(BaseModel):
    model_config = ConfigDict(strict=True, extra="allow")

    @model_validator(mode="before")
    @classmethod
    def _empty_is_absent(cls, data: Any) -> Any:
        """`groups:` with nothing under it reads as null; every reader takes that as not set."""
        return {k: v for k, v in data.items() if v is not None} if isinstance(data, dict) else data


class OpenBlock(Block):
    """A block whose keys are names, not settings: any key is known, and its value has one type."""


# --------------------------------------------------------------------------- #
# the sections, in the order the console lists them
# --------------------------------------------------------------------------- #
class Toolchain(Block):
    model_config = section("Toolchain", "docs/DASH.md",
                           "Language versions reusable CI falls back to (caller input → repo vars.* → these).")
    node: str = text("version", "Node major used by the reusable workflows")
    python: str = text("version", "Python version")
    ruby: str = text("version", "Ruby version")


class Schedule(OpenBlock):
    model_config = section("Schedule (UTC)", "docs/DAILY-ANALYSIS.md",
                           "Cron cadence of each control-plane loop. Editing here changes the CONTRACT — "
                           "the workflow's own `on: schedule:` is what GitHub obeys, so change both.")
    __pydantic_extra__: dict[str, Annotated[str, Field(pattern=PATTERNS["cron"], json_schema_extra={"x-kind": "cron"})]]
    fleet_pulse: str = text("cron", "gather → publish → remediate")
    build_dash: str = text("cron", "republish the Pages site after the data lands")
    issue_pipeline: str = text("cron", "intake → implement → complete")
    reconcile_registry: str = text("cron", "registry ↔ GitHub reconciliation")
    update_submodules: str = text("cron", "daily submodule pointer bump (published directly)")
    rotate_tokens: str = text("cron", "weekly credential rotation")
    repo_evolution: str = text("cron", "weekly proactive per-repo improvement pass")
    repo_scout: str = text("cron", "daily proactive issue proposals — a sample of repos a day")
    weekly_closeout: str = text("cron", "Friday 13:17 Denver — close out open PRs, branches and clones")
    weekly_gather: str = text("cron", "Saturday 10:17 Denver — draft next week's plan")
    weekly_finalize: str = text("cron", "Sunday 16:17 Denver — week-ahead brief")


class Remediation(Block):
    model_config = section("Remediation — the doctor's guardrails", "docs/DAILY-ANALYSIS.md",
                           "Blast radius and eligibility of the daily auto-fix loop. Raising max_candidates "
                           "without raising the doctor's --max-turns loses the whole day's queue.")
    enabled: bool = by_file(True, "the local planner's switch; CI's is vars.FLEET_PULSE_ENABLED")
    model: str = by_file("", "the doctor's model, an exact id from ai_models.allowed")
    max_turns: int = by_file(0, "the doctor's turn cap, repeated in fleet-pulse.yml")
    max_candidates: int = whole(6, "candidates acted on per run")
    max_cross_repo: int = whole(3, "of those, how many may become submodule PRs")
    min_runs: int = whole(3, "ignore workflows with fewer runs in the window")
    min_priority: float = number(10.0, "unflagged workflows at/above this are eligible")
    slow_avg_min: int = whole(10, "avg minutes/run that counts as long-running")
    slow_p95_min: int = whole(20, "p95 minutes/run that counts as long-running")
    window_days: int = whole(14, "analytics window")
    supersede_on_success: bool = flag(True, "latest green run drops a failing/flaky flag")
    interactive_dispatch_pct: int = whole(60, "≥ this % hand-dispatched ⇒ cost signals don't apply")
    productive_schedule_pct: int = by_file(90, "≥ this % scheduled, all green, no waste ⇒ cost signals don't apply")
    stale_after_days: int = whole(7, "latest run older than this sorts below live candidates (0 = off)")
    min_cost_waste_min: float = number(15, "wasted job-min below this ⇒ high-cost-low-value / cancel-heavy don't queue (0 = off)")
    fallback_max_waste_pct: float = by_file(5, "a workflow wasting less than this share is not queued on priority alone (0 = off)")
    billing_block_issue: int = by_file(268, "the hub issue that records a billing block")
    severity: dict[str, int] = by_file({}, "rank of each flag, over the reader's own table")


class Intake(Block):
    max_issues: int = whole(8, "issues enriched per run, fleet-wide")
    max_per_repo: int = whole(3, "…so one noisy backlog can't consume the run")


class Implement(Block):
    max_issues: int = whole(3, "draft PRs opened per run")
    max_cross_repo: int = whole(2, "of those, how many land outside the hub")


class Complete(Block):
    max_prs: int = whole(4, "pipeline PRs driven toward mergeable per run")


class Tiers(Block):
    intake: Intake = block(Intake)
    implement: Implement = block(Implement)
    complete: Complete = block(Complete)


class Evidence(Block):
    enabled: bool = flag(True, "build evidence bundles in the virtual environment")
    max_runs: int = whole(6, "evidence bundles built per run")
    ttl_days: int = whole(7, "a bundle newer than this is reused")
    timeout_minutes: int = whole(8, "per phase (clone/install/lint/test/build)")
    screenshots: bool = flag(True, "capture a page screenshot for web stacks")


class Readiness(Block):
    min_score: int = whole(70, "below this T1 must not pass an issue on")


class Dependencies(Block):
    enabled: bool = by_file(True, "an open blocker keeps an issue off the implement queue")
    boost_cap: int = by_file(3, "the most an issue's open dependents may lift it")
    max_lookups: int = by_file(20, "blockers looked up per run")


class Autonomy(Block):
    default: Literal["auto", "assisted"] = choice("auto", "what may proceed unattended")
    never_merge: Literal[True] = by_file(True, "no tier may ever merge; not negotiable")
    assisted_types: list[str] = by_file(["security"], "issue types a person must look at")
    assisted_sizes: list[str] = by_file(["size:xl"], "sizes a person must look at")
    assisted_priorities: list[str] = by_file([], "priorities a person must look at")


class IssuePipeline(Block):
    model_config = section("Issue pipeline — the three tiers", "docs/ISSUE-PIPELINE.md",
                           "Per-tier caps, the evidence budget, and the autonomy default. `never_merge` is "
                           "deliberately absent: no tier may ever merge.")
    enabled: bool = flag(True, "run the pipeline at all")
    hub: str = by_file("", "owner/repo of the hub")
    branch_prefix: str = by_file("agent/issue", "branches the pipeline opens")
    tiers: Tiers = block(Tiers)
    evidence: Evidence = block(Evidence)
    readiness: Readiness = block(Readiness)
    dependencies: Dependencies = block(Dependencies)
    autonomy: Autonomy = block(Autonomy)
    owners: dict[str, Any] = by_file({}, "who a human gap is assigned to")
    labels: dict[str, Any] = by_file({}, "the pipeline's label taxonomy")


class EvolutionSignals(Block):
    max_issues: int = whole(8, "issues quoted into each brief")
    max_prs: int = whole(5, "PRs quoted into each brief")


class Evolution(Block):
    model_config = section("Repo evolution — the weekly proactive loop", "docs/EVOLUTION.md",
                           "One Opus agent and one draft PR per target. The model and the turn cap are not edited "
                           "here: the step spec (tools/jev/steps/repo-evolution/evolve.yml) references evolution.model and "
                           "evolution.max_turns, and the workflow carries both as literals that `python3 -m tools.jev steps "
                           "check` holds equal, so a change is a pull request that moves fleet.yml and the workflow together.")
    enabled: bool = flag(True, "run the weekly pass")
    model: str = by_file("", "the evolve step's model, an exact id from ai_models.allowed")
    skip_when_open_pr: bool = flag(True, "one open evolution PR per repo is the backpressure")
    branch_prefix: str = by_file("ai-evolution", "PR branches; also how an open pass is recognised")
    marker: str = by_file("repo-evolution", "hidden dedupe marker in every PR body")
    label: str = by_file("ai-evolution", "created on demand in the target repo")
    max_targets: int = whole(6, "repos evolved per run")
    max_parallel: int = whole(2, "concurrent agents (one OAuth account's rate limit)")
    max_turns: int = by_file(120, "turns per repo")
    signals: EvolutionSignals = block(EvolutionSignals)


class Scorecard(Block):
    completion_rate_min_pct: float = number(80, "fleet workflow success rate floor")
    effectiveness_min_pct: float = number(70, "minutes ending in success, as a share of all minutes")


class TripWires(Block):
    stale_data_days: int = whole(3, "a signal older than this is an alarm")
    conformance_stale_days: int = whole(14, "conformance.yml older than this is an alarm")
    pass_rate_floor_pct: float = number(75, "fleet-wide quality regression")
    waste_ceiling_pct: float = number(30, "non-success minutes / total minutes")
    cost_spike_multiplier: float = number(3.0, "× the fleet MEDIAN run time = runaway")
    cost_spike_min_runs: int = whole(3, "ignore workflows with fewer runs")
    cost_spike_min_avg_min: float = number(5.0, "…and anything cheaper than this on average")
    standing_failures_max: int = whole(30, "red-workflow backlog the doctor can't drain")
    credential_grace_days: int = whole(15, "past max_age + this, a credential is an alarm")


class Agentic(Block):
    shadow_days: int = whole(14, "days a new agentic wire reports before it can count as tripped")
    parity_tolerance_pct: float = number(5.0, "a derived total further than this from its source is a gap")
    unknown_cost_max_pct: float = number(25.0, "agent runs whose cost can't be read, as a share of runs that spent")


class Harness(Block):
    model_config = section("Harness health — scorecard + trip wires", "docs/HARNESS.md",
                           "The hub watching itself: pass/fail lines, the aggregate-drift alarms and the "
                           "agentic layer's wires that `dash harness` computes offline from the committed "
                           "signals. The agentic thresholds are a gated change (constitution § 29.8).")
    scorecard: Scorecard = block(Scorecard)
    trip_wires: TripWires = block(TripWires)
    agentic: Agentic = block(Agentic)
    efficacy: dict[str, Any] = by_file({}, "the efficacy contract (constitution § 29), checked by tools/dash agents")
    sources: dict[str, Any] = by_file({}, "the inputs agents read, and who writes each")
    agents: dict[str, Any] = by_file({}, "per-agent KPIs and exemptions")


class Baseline(Block):
    require_mention_handler: bool = flag(True, "a claude-code-action workflow answering @claude")
    require_agent_context: bool = flag(True, "CLAUDE.md / AGENTS.md / copilot-instructions / .cursorrules")
    require_oauth_secret: bool = flag(True, "CLAUDE_CODE_OAUTH_TOKEN present per the rotation ledger")


class Throughput(Block):
    max_scheduled_ai_per_day_fleet: int = whole(30, "estimated cron-driven AI runs/day, fleet-wide")
    max_scheduled_ai_per_day_repo: int = whole(8, "the same per repo")
    max_ai_crons_per_utc_hour: int = whole(3, "AI crons sharing one UTC hour")


class HarnessBudget(Block):
    monthly_ai_usd: float = number(75, "projected monthly Claude CI spend ceiling")
    monthly_actions_minutes: int = whole(120000, "projected monthly Actions minutes ceiling")
    trend_warn_pct: float = number(50, "week-over-week growth beyond this is flagged")


class Inventory(Block):
    max_workflow_files: int = whole(40, "workflow files parsed per repo")
    schedule_limit: int = whole(120, "rows in the fleet schedule calendar")


class Harnesses(Block):
    model_config = section("Harnesses — the fleet deployment contract", "docs/HARNESS-OPS.md",
                           "What every owned repo must carry, how much scheduled agent work the fleet may "
                           "commit to, and what the projected spend may grow to before somebody is told.")
    kit: str = by_file("agent-context", "the kit that seeds a missing harness")
    baseline: Baseline = block(Baseline)
    exempt: list[str] = names("repo names excused from the baseline")
    throughput: Throughput = block(Throughput)
    budget: HarnessBudget = block(HarnessBudget)
    inventory: Inventory = block(Inventory)
    attention_max: int = whole(20, "findings surfaced per run")
    standard: dict[str, Any] = by_file({}, "the harness standard, checked by tools/dash harnesses")


class RetentionDays(Block):
    actions: int = whole(90, "days of GitHub Actions log lines")
    container: int = whole(14, "days of raw container stdout")
    app: int = whole(30, "days of UPS-OPS-10 structured lines")
    claude: int = by_file(90, "days of Claude Code events")
    journal: int = by_file(14, "days of a node's raw journal lines")
    triage: int = by_file(90, "days of journal triage verdicts and alerts")


class Rollover(Block):
    max_primary_shard_size: str = text("version", "roll an index over at this size", "10gb")
    max_age: str = text("version", "…or this age, whichever comes first", "1d")


class Ship(Block):
    source: str = by_file("lake", "where shipped documents are read from")
    batch: int = whole(500, "documents per bulk POST to Logstash")
    logs: Literal["all", "ai", "none"] = choice("all", "which runs to ship")
    heap: dict[str, str] = by_file({}, "JVM heap per service")


class Logs(Block):
    engine: str = by_file("elastic")
    stack_version: str = by_file("", "Elasticsearch, Logstash and Kibana version")
    profile: str = by_file("elk", "compose profile")
    elasticsearch: str = by_file("http://127.0.0.1:9200")
    kibana: str = by_file("http://127.0.0.1:5601")
    logstash_http: str = by_file("http://127.0.0.1:8088")
    logstash_journal: str = by_file("http://127.0.0.1:8090")
    namespace: str = by_file("default")
    datasets: dict[str, str] = by_file({}, "data stream per kind of line")
    retention_days: RetentionDays = block(RetentionDays)
    rollover: Rollover = block(Rollover)
    disk_budget_gb: int = whole(40, "`observe status` warns past this (ES stops writing at 95% disk)")
    redact: list[str] = by_file([], "credential prefixes masked before anything is shipped")
    ship: Ship = block(Ship)


class Portal(Block):
    embed: bool = flag(False, "embed Kibana + Grafana in the Observe tab, or link out only")
    frame_src: list[str] = by_file([], "origins the console may frame")
    dashboards: dict[str, Any] = by_file({}, "the pinned dashboards")


class Observability(Block):
    model_config = section("Observability — the local planes and the code index", "docs/OBSERVABILITY.md",
                           "Retention, disk budget and the portal's pinned dashboards. Changing retention or "
                           "rollover here changes only the CONTRACT — re-render and re-install with "
                           "`dash observe verify --write` then `dash observe up`, or the cluster keeps expiring "
                           "on the old schedule.")
    logs: Logs = block(Logs)
    metrics: dict[str, Any] = by_file({}, "Grafana and Prometheus")
    claude_code: dict[str, Any] = by_file({}, "Claude Code's own telemetry")
    traces: dict[str, Any] = by_file({}, "Phoenix and its evaluators")
    activity: dict[str, Any] = by_file({}, "the fleet activity store")
    indexing: dict[str, Any] = by_file({}, "the code index")
    portal: Portal = block(Portal)


class AiAuth(Block):
    model_config = section("AI auth order — which Claude credential each repo tries first", "docs/AI-INTEGRATION.md",
                           "The fleet-wide DEFAULT order. Groups and per-repo overrides are structure, so they "
                           "are edited in the file by PR; `ai-auth` below shows what every repo resolves to. "
                           "Saving here changes only the contract — project it with `ai-auth-sync`.")
    variable: str = by_file("CLAUDE_AUTH_ORDER", "the repo variable that carries the order")
    methods: dict[str, str] = by_file({"oauth": "CLAUDE_CODE_OAUTH_TOKEN", "api_key": "ANTHROPIC_API_KEY"},
                                      "the secret each method uses (a name, never a value)")
    default: Literal["oauth,api_key", "api_key,oauth", "oauth", "api_key"] = choice(
        "oauth,api_key", "tried in turn; the first present (and, for a key, accepted) wins")
    groups: dict[str, Any] = by_file({}, "orders for a set of repos or categories")
    repos: dict[str, Any] = by_file({}, "orders for single repos")


class RotationVariables(Block):
    enabled: bool = flag(True, "propagate canonical repo variables in the same pass")
    source: str = by_file("hub", "whose live value wins")
    warn_on_fallback: bool = flag(True, "say so when the hub lacks a declared variable")


class Rotation(Block):
    model_config = section("Token rotation", "docs/TOKEN-ROTATION.md",
                           "The weekly credential loop. `hub_first` is not offered here — the file calls it "
                           "non-negotiable, and it is the rule that keeps a bad credential an incident "
                           "rather than an outage.")
    enabled: bool = flag(True, "run the weekly pass")
    hub_first: Literal[True] = by_file(True, "the hub is written and verified first; not negotiable")
    only_stale: bool = flag(True, "rewrite only what is missing or past max_age_days")
    max_repos: int = whole(0, "0 = no cap (fleet-wide consistency is the point)")
    max_failures: int = whole(5, "abort the remaining writes past this many failures")
    fail_on_unreachable: bool = flag(False, "treat a repo the token cannot see as fatal")
    issue: dict[str, Any] = by_file({}, "the one issue opened when a credential needs a person")
    variables: RotationVariables = block(RotationVariables)
    ledger: str = by_file("_data/token_rotation.yml", "the values-free record of each run")


class Variables(OpenBlock):
    model_config = section("Canonical repository variables", "docs/TOKEN-ROTATION.md",
                           "The FALLBACK values (bamr87/bamr87's live settings are authoritative). "
                           "Project them with `dash config sync --apply` or the weekly rotation.")
    __pydantic_extra__: dict[str, str]
    NODE_VERSION: str = text("value", "vars.NODE_VERSION")
    PYTHON_VERSION: str = text("value", "vars.PYTHON_VERSION")
    RUBY_VERSION: str = text("value", "vars.RUBY_VERSION")
    FLEET_HUB: str = text("value", "owner/repo of the hub")


class Graph(Block):
    model_config = section("Fleet graph", "docs/FLEET-GRAPH.md",
                           "How the fleet graph is built and served (ADR 0010; `tools/dash graph`). The console edits "
                           "the four knobs; a rule's severity, the parity exemptions and the builders change only in "
                           "the file, by pull request, because an error fails `dash graph check` and the hub's graph "
                           "test. No switch lives here (§ 17.2): the graph runs no loop.")
    cache_s: int = whole(30, "seconds the console keeps a built graph before reading the checkout again (0 rebuilds every time)")
    depth: int = whole(3, "how far impact, lineage and report walk when the caller gives no depth (clamped to 1–6)")
    limit: int = whole(40, "rows a view returns when the caller gives no limit (clamped to 1–500)")
    diff_base: str = text("value", "the branch, tag or commit `diff` compares this checkout with when none is given",
                          "origin/main")
    parts: list[str] = by_file(["registry", "workflows", "switches", "fleet", "agents", "governance", "surfaces"],
                               "the builders that run, in order; one left out leaves its nodes and its checks out")
    severity: dict[str, Literal["error", "warn", "info"]] = by_file(
        {"dangling-edge": "error", "source-without-writer": "warn", "loop-without-workflow": "warn",
         "scheduled-without-loop": "warn", "uses-missing": "warn", "feature-file-missing": "warn",
         "route-without-tool": "info", "command-without-operation": "info"},
        "each check rule's severity, merged over this default: error fails `dash graph check`, warn fails it "
        "with --strict, info is a note")
    route_exempt: dict[str, str] = by_file({}, "console API routes a browser needs and an agent does not, each with "
                                               "why; a key ending in * is a prefix (the route-without-tool rule)")
    command_exempt: dict[str, str] = by_file({}, "dash commands that are a surface themselves or act on this machine, "
                                                 "each with why (the command-without-operation rule)")


class SpaceFile(Block):
    max_kb: int = by_file(1000, "the largest file a repository commits, in KB of 1,024 bytes: the lint kit's own limit")
    level: Literal["off", "warn", "error"] = by_file("error")


class SpaceImage(Block):
    max_kb: int = by_file(500, "the largest image a repository commits, in KB of 1,024 bytes")
    level: Literal["off", "warn", "error"] = by_file("warn")


class SpaceUnused(Block):
    keep: list[str] = by_file([], "paths kept although nothing names them, as shell patterns (docs/shots/*)")
    level: Literal["off", "warn", "error"] = by_file("warn")


class SpaceDefaults(Block):
    committed_file: SpaceFile = block(SpaceFile)
    image: SpaceImage = block(SpaceImage)
    unused_files: SpaceUnused = block(SpaceUnused)


class SpaceReview(Block):
    copy_min_kb: int = whole(10, "a file smaller than this is not reported when it is committed twice, KB")
    unnamed_min_kb: int = whole(20, "an image, sound, video or font smaller than this is not reported when nothing names it, KB")
    folder_files: int = whole(60, "code files directly in one folder before the folder is reported as crowded")
    folder_depth: int = whole(8, "folders a file may sit under before its path is reported as deep")
    file_lines: int = whole(1500, "lines of one source file before it is reported as long (the hub's own limit, _data/architecture.yml)")
    history_ratio: int = whole(5, "how many times larger than its files a repository's git history is before it is reported")
    history_min_mb: int = whole(100, "a git history smaller than this is never reported, MB")


class Space(Block):
    model_config = section("Space", "docs/SPACE-MAP.md",
                           "How large what the fleet commits may be (constitution § 41) and what the console's Space map "
                           "reports for review. The limits, their levels and the values for one repository change only in the "
                           "file, by pull request; the console edits `review`, which is what the map points out and no rule.")
    defaults: SpaceDefaults = block(SpaceDefaults)
    review: SpaceReview = block(SpaceReview)
    overrides: dict[str, dict[str, Any]] = by_file({}, "limits for one repository, by its name in _data/projects.yml: the "
                                                       "options of `defaults` it changes, a `reason`, and `until` (a date) when "
                                                       "it loosens one")


class Hub(Block):
    model_config = section("Hub — who this instance is", "docs/adr/0011-one-framework-many-instances.md",
                           "The instance's identity, read through fleetcore.identity. Changed only in the file, by PR.")
    repo: str = by_file("", "owner/repo of the control plane")
    shared: str = by_file("", "reusable workflows and community health files")
    default_branch: str = by_file("main")
    bot_name: str = by_file("", "who automated commits are by")
    bot_email: str = by_file("")
    site: str = by_file("", "the published site")
    owners: list[str] = by_file([], "GitHub owners whose repos are the fleet")


class FleetSettings(Block):
    """`_data/fleet.yml`: the control plane's settings. A section not listed here is not validated yet."""

    toolchain: Toolchain = block(Toolchain)
    schedule: Schedule = block(Schedule)
    remediation: Remediation = block(Remediation)
    issue_pipeline: IssuePipeline = block(IssuePipeline)
    evolution: Evolution = block(Evolution)
    harness: Harness = block(Harness)
    graph: Graph = block(Graph)
    space: Space = block(Space)
    harnesses: Harnesses = block(Harnesses)
    observability: Observability = block(Observability)
    ai_auth: AiAuth = block(AiAuth)
    rotation: Rotation = block(Rotation)
    variables: Variables = block(Variables)
    hub: Hub = block(Hub)


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #
# One version, declared twice: what CI falls back to, and the repo variable that
# carries it to the fleet. They move together (docs/SETTINGS.md).
SAME_VERSION = {"variables.NODE_VERSION": "toolchain.node", "variables.PYTHON_VERSION": "toolchain.python",
                "variables.RUBY_VERSION": "toolchain.ruby"}


def _unknown(node: BaseModel, prefix: str = "") -> Iterator[str]:
    if not isinstance(node, (FleetSettings, OpenBlock)):
        yield from (f"{prefix}{key}" for key in node.model_extra or {})
    for name in type(node).model_fields:
        child = getattr(node, name)
        if isinstance(child, BaseModel):
            yield from _unknown(child, f"{prefix}{name}.")


def check(values: dict) -> tuple[FleetSettings | None, list[Problem]]:
    """The values as models (None when one is invalid), and every problem by its field path."""
    try:
        model = FleetSettings.model_validate(values)
    except ValidationError as e:
        return None, [Problem("error", ".".join(map(str, err["loc"])), f"{err['msg']} (got {err['input']!r:.80})")
                      for err in e.errors()]
    problems = [Problem("warn", key, "no model declares this key; add it to tools/fleetcore/settings/models.py, or fix the typo")
                for key in _unknown(model)]
    for variable, tool in SAME_VERSION.items():
        a, b = (getattr(getattr(model, k.split(".")[0]), k.split(".")[1]) for k in (variable, tool))
        if a and b and a != b:
            problems.append(Problem("error", variable, f"is {a!r} but {tool} is {b!r}; change both together"))
    return model, problems
