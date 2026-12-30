#!/usr/bin/env python3
"""
dash-gen — registry-driven generator for the bamr87 development dash.

Subcommands:
  health   Gather live GitHub signals (stars, CI, issues, PRs, activity, security)
           for every project in the registry, compute an attention level
           (red/amber/green + reasons), and write dash/_data/project_health.yml.
           This data is EPHEMERAL — generated at deploy time, never committed.

  readme   Regenerate ONLY the <!-- AUTO:projects --> span of the profile README.md
           from the registry's static facts (deterministic; safe to commit).

  cv       Project the registry into bamr87/cv's data contract: write the
           committed _data/cv_portfolio.json proposal (CVData Project[]/Skill[]
           shapes) that the sync-cv loop merges into that repo's data/cv.json.
           Deterministic; implemented in cv_fragment.py.

  ai       Shadow-price local Claude Code usage per repo (scans ~/.claude/projects
           JSONL ledgers, persists a daily ledger, writes _data/ai_activity.yml).
           LOCAL-ONLY and ephemeral — not part of `all`, never runs in CI.
           Implemented in ai_activity.py.

  ai-check Audit that ledger against ccusage — a third-party reader of the same
           transcripts — per (day, model), on tokens as well as cost, so a
           pricing-table, alias, or DEDUPE regression stops being silent.
           Reached as `dash ai check`. Implemented in ai_reconcile.py.

  ai-run   Run `claude -p` under the dollar ceiling from _data/fleet.yml
           (`budget.local_usd`) and record what it actually cost into the same
           ledger's `runs` section, keyed by session id. `--max-turns` bounds
           iterations, not spend; this is the spend bound. Reached as
           `dash ai run -- <args>`. Implemented in ai_activity.py.

  observe  The LOCAL LOG PLANE (Elasticsearch/Logstash/Kibana + Grafana): ship the
           lake's Actions run logs in as ECS documents, report every plane's
           health and each dataset's size against its budget, and render the
           ILM policies and index templates out of _data/fleet.yml so retention
           is never written twice. LOCAL-ONLY — never runs in CI, nothing is
           published. Implemented in fleet_observe.py; doc docs/OBSERVABILITY.md.

  phoenix  Evaluators in Phoenix: `evaluate` runs the code evaluators over the
           live Claude Code spans (tool outcome, model call, context pressure,
           cache reuse, session health) and joins JEV's ledger outcomes onto
           their sessions, then writes it all back as Phoenix annotations
           (upserted, $0, local only). Reached as `dash observe evaluate`.
           Implemented in phoenix_evals.py; doc docs/OBSERVABILITY.md.

  agent-fill  The fan-out agent fill's planner (JEV loop runner, ADR 0002 P3):
           one item per bamr87-owned registry repo at the kit's PR branch, the
           branch and the `(Claude agent pass)` dedupe checked online. Read-only.
           Implemented in agent_fill.py.
  agent-fill-file The fan-out agent fill's local filer: a dry run of the commit
           CI's push step makes from a loop runner attempt's validated patch;
           --apply refused until #488's publish step. In agent_fill_file.py.
  doctor-file The fleet doctor's local filer (JEV loop runner, ADR 0002 P3):
           a dry run of an attempt's validated patch + filing; --apply is
           refused until #488's publish step. Implemented in fleet_doctor_file.py.
  evolve-file The evolution agent's local filer (JEV loop runner, ADR 0002 P3):
           a dry run of an attempt's validated patch + draft PR body; --apply
           is refused until #488's publish step. Implemented in fleet_evolve_file.py.
  games    The fleet's games and the weekly game rotation: _data/games.yml lists
           every repository that holds games; for those, repo-evolution improves
           ONE game per pass, a different one each ISO week. Prints the rotation
           (--json), validates the registry (--check) or re-lists the games from
           checked-out submodules (--refresh). Implemented in games.py; doc
           docs/GAME-EVOLUTION.md.
  remediate Merge the fleet's failing + expensive workflow signals into ONE
           ranked, deduped, capped fix queue and emit the work order that
           drives fleet-pulse.yml's `doctor` job. Implemented in remediation.py.

  issues   Classify every open fleet issue into the three-tier issue pipeline
           (intake → implement → complete) by its label state, score
           completeness/priority/size/autonomy, and emit one capped work order
           per tier plus the committed _data/issue_pipeline.yml snapshot.
           Drives issue-pipeline.yml. Implemented in issue_pipeline.py.
           `issues handoff …` / `issues verdict …` are the machine-checked
           contracts between the tiers (pipeline_contracts.py).

  lake     The LOCAL data lake of the local stack: `sync` extracts what GitHub
           holds (runs → jobs → steps, run logs, claude-code-action facts,
           issues, workflow files, .factory/** blueprints) into
           .dash-lake/fleet.sqlite; `status` reports it; `recall` searches the
           stored Claude Code sessions by keyword (read-only, redacted
           excerpts); `export` turns agent runs and local Claude Code sessions
           into OpenInference traces for Phoenix. Gitignored, never committed.
           Implemented in fleet_lake.py.

  context  The planes behind JEV's loop context pack: for ONE repo, the lake's
           closed issues/PRs, CI per workflow and agent history, the code
           index's hits and Claude Code's telemetry errors, as one read-only,
           capped, redacted, freshness-stamped fleet-context/v1 JSON document.
           LOCAL-ONLY; never writes the lake. Implemented in fleet_context.py.

  agents   The AGENT INVENTORY under the agentic efficacy contract (constitution
           § 29, ADR 0009): every CI agent step, local loop step, JEV tier and
           scheduled local job, with its owner, trigger, switch, cap, model,
           KPIs, sources and contract gaps -> the committed _data/agents.yml.
           Offline and deterministic; `--check` is drift check (p).
           Implemented in agent_inventory.py; doc docs/AGENT-EFFICACY.md.

  workflows The WORKFLOW ATLAS: the hub's own workflows and composite actions as
           one model — `list`, `show <id>`, `lint` (the README standards as
           checks), `health` (run health + failure causes from the lake), `new`
           (a workflow scaffolded inside the standards), `sync` (every fleet
           repo's workflow files and its checks' latest runs into the lake, with
           the operator's token; never in CI). Implemented in workflow_atlas.py
           and workflow_sync.py; doc docs/WORKFLOW-ATLAS.md.

  all      Run health then readme.

The single source of truth is dash/_data/projects.yml. This script never invents
project facts — it only enriches (health) or reformats (readme) what the registry
already declares.

GitHub calls go through the `gh` CLI (`gh api ...`) so auth is inherited from
`gh auth login` locally or GITHUB_TOKEN/GH_TOKEN in CI. Network failures degrade
gracefully: a project that can't be reached yields nulls, not a crash.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import ai_activity
import ai_reconcile
import ai_usage_collector
import actions_analytics
import run_store
import agent_inventory
import cv_fragment
import daily_report
import engagements
import evolution
import games
import repo_scout
import fleet_compose
import content_atlas
import fleet_context
import fleet_lake
import lake_store
import fleet_index
import fleet_observe
import fleet_triage
import phoenix_evals
import harness
import harness_registry
import issue_pipeline
import machine_api
import reconcile
import agent_fill
import agent_fill_file
import fleet_doctor_file
import fleet_evolve_file
import remediation
import schema_vendor
import workflow_atlas

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.stderr.write("dash-gen requires PyYAML: pip install pyyaml\n")
    sys.exit(2)

REPO_ROOT = Path(__file__).resolve().parents[3]
REGISTRY = REPO_ROOT / "_data" / "projects.yml"
THRESHOLDS = REPO_ROOT / "_data" / "health_thresholds.yml"
HEALTH_OUT = REPO_ROOT / "_data" / "project_health.yml"
HEALTH_META = REPO_ROOT / "_data" / "project_health_meta.yml"
README = REPO_ROOT / "README.md"
PORTFOLIO = REPO_ROOT / "_data" / "portfolio.yml"

AUTO_START = "<!-- AUTO:projects START - generated by .github/scripts/dash-gen; edit _data/projects.yml -->"
AUTO_END = "<!-- AUTO:projects END -->"

DEFAULT_THRESHOLDS = {
    "stale_commit_days": 60,
    "stale_issue_days": 30,
    "stale_pr_days": 14,
    "bug_issue_amber": 3,
    "ci_pass_rate_amber": 80,
    "ci_window": 20,
}

CATEGORY_LABELS = [
    ("docs", "### 📚 Documentation & Knowledge Platforms"),
    ("full-stack-ai", "### 🚀 Full-Stack & AI Applications"),
    ("dev-tools", "### 🛠️ Developer Tools & Experiments"),
    ("dash", "### 🛰️ Dash"),
]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def load_registry() -> list[dict]:
    with REGISTRY.open() as fh:
        return yaml.safe_load(fh) or []


def load_thresholds() -> dict:
    if THRESHOLDS.exists():
        with THRESHOLDS.open() as fh:
            data = yaml.safe_load(fh) or {}
        return {**DEFAULT_THRESHOLDS, **data}
    return dict(DEFAULT_THRESHOLDS)


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def days_since(value: str | None) -> int | None:
    ts = parse_ts(value)
    if ts is None:
        return None
    return (now_utc() - ts).days


def owner_repo(repo_url: str) -> str | None:
    """https://github.com/owner/repo[.git] -> owner/repo"""
    if "github.com/" not in repo_url:
        return None
    tail = repo_url.split("github.com/", 1)[1]
    tail = tail.removesuffix(".git").strip("/")
    parts = tail.split("/")
    if len(parts) < 2:
        return None
    return f"{parts[0]}/{parts[1]}"


def gh_api(path: str, *, paginate: bool = False) -> object | None:
    """Call `gh api <path>`; return parsed JSON or None on any failure."""
    cmd = ["gh", "api", path, "-H", "Accept: application/vnd.github+json"]
    if paginate:
        cmd.append("--paginate")
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    try:
        if paginate:
            # --paginate concatenates JSON arrays; merge them.
            merged: list = []
            decoder = json.JSONDecoder()
            text = out.stdout.strip()
            idx = 0
            while idx < len(text):
                obj, end = decoder.raw_decode(text, idx)
                if isinstance(obj, list):
                    merged.extend(obj)
                else:
                    merged.append(obj)
                idx = end
                while idx < len(text) and text[idx] in " \n\r\t":
                    idx += 1
            return merged
        return json.loads(out.stdout)
    except json.JSONDecodeError:
        return None


# --------------------------------------------------------------------------- #
# health gathering
# --------------------------------------------------------------------------- #
# The conclusions that say something about CI. Everything else (skipped by an `if:`
# or a kill switch, cancelled, neutral, awaiting approval) never ran to a verdict:
# counting `skipped` as a failure ranked 18 healthy repos red on 2026-12-23.
FAILING_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}  # as fleet_triage.py


def ci_stats(runs: list[dict]) -> dict:
    """Newest-first workflow runs → the last verdict, the pass rate and the failing workflows."""
    verdicts = [r for r in runs if r.get("status") == "completed"
                and (r.get("conclusion") == "success" or r.get("conclusion") in FAILING_CONCLUSIONS)]
    if not verdicts:
        return {"last": None, "pass_rate": 0, "failing": []}
    ok = sum(1 for r in verdicts if r["conclusion"] == "success")
    return {
        "last": verdicts[0]["conclusion"],
        "pass_rate": round(100 * ok / len(verdicts)),
        "failing": sorted({r.get("name") or "?" for r in verdicts if r["conclusion"] != "success"}),
    }


def gather_health(project: dict, th: dict) -> dict:
    name = project["name"]
    repo_url = project["repo_url"]
    branch = project.get("branch") or "main"
    nwo = owner_repo(repo_url)

    health = {
        "name": name,
        "repo_url": repo_url,
        "readable": True,
        "stars": 0,
        "ci": {"last": None, "pass_rate": 0, "failing": []},
        "issues": {"open": 0, "bugs": 0, "good_first": 0, "stale": 0, "items": []},
        "prs": {"open": 0, "draft": 0, "stale": 0},
        "activity": {"last_commit_days": None, "commits_7d": 0, "commits_30d": 0},
        "security": {"alerts": 0},
        "release": {"tag": None, "age_days": None},
        "attention": {"level": "green", "reasons": []},
        "attention_rank": 2,
    }
    if not nwo:
        return health

    repo = gh_api(f"repos/{nwo}")
    if isinstance(repo, dict):
        health["stars"] = repo.get("stargazers_count", 0)
        health["activity"]["last_commit_days"] = days_since(repo.get("pushed_at"))
    else:
        # Deleted, renamed, private to this token, or the read failed: every number
        # below would be a zero nobody measured, so none of them is asked for.
        health["readable"] = False
        compute_attention(project, health, th)
        return health

    # issues (exclude PRs, which the issues endpoint includes)
    issues = gh_api(f"repos/{nwo}/issues?state=open&per_page=100", paginate=True)
    if isinstance(issues, list):
        real = [i for i in issues if "pull_request" not in i]
        health["issues"]["open"] = len(real)
        for i in real:
            labels = [l.get("name", "").lower() for l in i.get("labels", [])]
            age = days_since(i.get("updated_at"))
            if any("bug" in l for l in labels):
                health["issues"]["bugs"] += 1
            if any("good first issue" in l for l in labels):
                health["issues"]["good_first"] += 1
            if age is not None and age > th["stale_issue_days"]:
                health["issues"]["stale"] += 1
            if len(health["issues"]["items"]) < 10:
                health["issues"]["items"].append(
                    {
                        "number": i.get("number"),
                        "title": i.get("title", "")[:120],
                        "url": i.get("html_url"),
                        "labels": [l.get("name") for l in i.get("labels", [])][:5],
                        "age_days": age,
                    }
                )

    # PRs
    prs = gh_api(f"repos/{nwo}/pulls?state=open&per_page=100", paginate=True)
    if isinstance(prs, list):
        health["prs"]["open"] = len(prs)
        for p in prs:
            if p.get("draft"):
                health["prs"]["draft"] += 1
            age = days_since(p.get("updated_at"))
            if age is not None and age > th["stale_pr_days"]:
                health["prs"]["stale"] += 1

    # CI build stats
    runs = gh_api(
        f"repos/{nwo}/actions/runs?branch={branch}&per_page={th['ci_window']}"
    )
    if isinstance(runs, dict):
        health["ci"] = ci_stats(runs.get("workflow_runs", []))

    # activity (commit counts)
    since30 = (now_utc() - dt.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    since7 = (now_utc() - dt.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    c30 = gh_api(f"repos/{nwo}/commits?sha={branch}&since={since30}&per_page=100", paginate=True)
    if isinstance(c30, list):
        health["activity"]["commits_30d"] = len(c30)
        health["activity"]["commits_7d"] = sum(
            1
            for c in c30
            if (parse_ts((c.get("commit", {}).get("author") or {}).get("date")) or now_utc())
            >= parse_ts(since7)
        )

    # latest release
    rel = gh_api(f"repos/{nwo}/releases/latest")
    if isinstance(rel, dict) and rel.get("tag_name"):
        health["release"]["tag"] = rel.get("tag_name")
        health["release"]["age_days"] = days_since(rel.get("published_at"))

    # security (dependabot alerts; may be 403 without access -> stays 0)
    alerts = gh_api(f"repos/{nwo}/dependabot/alerts?state=open&per_page=100", paginate=True)
    if isinstance(alerts, list):
        health["security"]["alerts"] = len(alerts)

    compute_attention(project, health, th)
    return health


def compute_attention(project: dict, health: dict, th: dict) -> None:
    reasons: list[str] = []
    level = "green"

    # An archived project is read-only on GitHub: its last CI verdict, open
    # bugs and stale issues are history, not work. Ranking it red put ai-seed
    # and csv-vscoode at the top of "need attention" with nothing to do.
    if project.get("status") == "archived" or project.get("github_archived"):
        health["attention"]["level"] = "green"
        health["attention"]["reasons"] = ["archived — read-only, not monitored"]
        health["attention_rank"] = 2
        return
    # An external mirror (microsoft/skills, tt-a1i/archify) is consumed, not
    # maintained here: its red CI is nobody's lever on this board. Same rule
    # fleet_triage.score_attention applies ("external mirror — informational").
    repo_url = str(project.get("repo_url") or "").lower().rstrip("/")
    if repo_url and "github.com/bamr87/" not in repo_url + "/":
        health["attention"]["level"] = "green"
        health["attention"]["reasons"] = ["external mirror — informational only"]
        health["attention_rank"] = 2
        return

    if not health.get("readable", True):
        health["attention"]["level"] = "amber"
        health["attention"]["reasons"] = ["not readable on GitHub (deleted, renamed, private, or the read failed)"]
        health["attention_rank"] = 1
        return

    if health["ci"]["last"] not in ("success", None):
        reasons.append(f"CI failing ({health['ci']['last']})")
        level = "red"

    lcd = health["activity"]["last_commit_days"]
    if project.get("status") == "active" and lcd is not None and lcd > th["stale_commit_days"]:
        reasons.append(f"no commits in {lcd}d")
        level = "red"

    if health["security"]["alerts"] > 0:
        reasons.append(f"{health['security']['alerts']} security alert(s)")
        level = "red" if level == "red" else "amber"

    if health["issues"]["bugs"] >= th["bug_issue_amber"]:
        reasons.append(f"{health['issues']['bugs']} open bugs")
        if level == "green":
            level = "amber"

    if health["issues"]["stale"] > 0:
        reasons.append(f"{health['issues']['stale']} stale issue(s)")
        if level == "green":
            level = "amber"

    if (
        health["ci"]["last"] == "success"
        and health["ci"]["pass_rate"] < th["ci_pass_rate_amber"]
    ):
        reasons.append(f"CI flaky ({health['ci']['pass_rate']}% pass)")
        if level == "green":
            level = "amber"

    if not reasons:
        reasons.append("healthy")

    health["attention"]["level"] = level
    health["attention"]["reasons"] = reasons
    health["attention_rank"] = {"red": 0, "amber": 1, "green": 2}[level]


def cmd_health(args: argparse.Namespace) -> int:
    registry = load_registry()
    th = load_thresholds()
    results = []
    for project in registry:
        sys.stderr.write(f"  · {project['name']}\n")
        results.append(gather_health(project, th))

    HEALTH_OUT.parent.mkdir(parents=True, exist_ok=True)
    with HEALTH_OUT.open("w") as fh:
        fh.write("# GENERATED by .github/scripts/dash-gen — do not edit or commit.\n")
        yaml.safe_dump(results, fh, sort_keys=False, allow_unicode=True)
    with HEALTH_META.open("w") as fh:
        yaml.safe_dump(
            {"generated_at": now_utc().strftime("%Y-%m-%d %H:%M UTC")},
            fh,
        )
    red = sum(1 for r in results if r["attention"]["level"] == "red")
    amber = sum(1 for r in results if r["attention"]["level"] == "amber")
    sys.stderr.write(f"Wrote {HEALTH_OUT} — 🔴 {red}  🟠 {amber}  🟢 {len(results) - red - amber}\n")
    return 0


# --------------------------------------------------------------------------- #
# readme regeneration
# --------------------------------------------------------------------------- #
STATUS_MARKS = {"experiment": "🧪 experimental", "maintenance": "🛠️ maintenance mode", "archived": "💤 unmaintained"}
FLAG_MARKS = {"github_archived": "🗄️ archived", "fork": "🍴 fork", "private": "🔒 private"}


def load_portfolio() -> dict | None:
    """_data/portfolio.yml: display-only grouping for the profile README (optional)."""
    if not PORTFOLIO.exists():
        return None
    return yaml.safe_load(PORTFOLIO.read_text()) or {}


def _portfolio_line(p: dict, flags: list[str]) -> str:
    marks = [STATUS_MARKS[p["status"]]] if p.get("status") in STATUS_MARKS else []
    marks += [FLAG_MARKS[f] for f in flags if f in FLAG_MARKS]
    if p.get("private"):
        # private repos: name and description only, no link
        line = f"- **{p['name']}**: {p['description']}"
    else:
        line = f"- **[{p['name']}]({p['repo_url']})**: {p['description']}"
        if p.get("live_url"):
            line += f" · [live site]({p['live_url']})"
    if marks:
        line += " · " + " · ".join(f"`{m}`" for m in marks)
    return line


def render_portfolio_block(registry: list[dict], portfolio: dict) -> str:
    members = portfolio.get("members") or {}
    marks = portfolio.get("marks") or {}
    extra = portfolio.get("extra") or []
    fallback = dict(CATEGORY_LABELS)
    rows: list[tuple[str, dict, list[str]]] = []
    for p in registry:
        rows.append((members.get(p["name"]) or p.get("category"), p, list(marks.get(p["name"]) or [])))
    for p in extra:
        flags = [f for f in FLAG_MARKS if p.get(f)] + list(marks.get(p["name"]) or [])
        rows.append((p.get("group"), p, flags))
    lines: list[str] = []
    seen: set[str] = set()
    groups = [(g["key"], "### " + g["heading"], g.get("blurb")) for g in portfolio.get("groups") or []]
    groups += [(k, h, None) for k, h in CATEGORY_LABELS]
    for key, heading, blurb in groups:
        if key in seen:
            continue
        seen.add(key)
        in_group = sorted((r for r in rows if r[0] == key), key=lambda r: r[1]["name"].lower())
        if not in_group:
            continue
        lines += ["", heading, ""]
        if blurb:
            lines += [blurb, ""]
        lines += [_portfolio_line(p, flags) for _, p, flags in in_group]
    lines.append("")
    return "\n".join(lines)


def render_projects_block(registry: list[dict]) -> str:
    portfolio = load_portfolio()
    if portfolio:
        return render_portfolio_block(registry, portfolio)
    lines: list[str] = []
    for category, heading in CATEGORY_LABELS:
        in_cat = [p for p in registry if p.get("category") == category]
        if not in_cat:
            continue
        lines.append("")
        lines.append(heading)
        lines.append("")
        for p in in_cat:
            live = f" Live at [{p['live_url']}]({p['live_url']})." if p.get("live_url") else ""
            lines.append(f"- **[{p['name']}]({p['repo_url']})**: {p['description']}{live}")
    lines.append("")
    return "\n".join(lines)


def cmd_readme(args: argparse.Namespace) -> int:
    registry = load_registry()
    text = README.read_text()
    if AUTO_START not in text or AUTO_END not in text:
        sys.stderr.write(
            "ERROR: README.md is missing the AUTO:projects markers.\n"
            f"  Add a block delimited by:\n    {AUTO_START}\n    {AUTO_END}\n"
        )
        return 1
    pre, rest = text.split(AUTO_START, 1)
    _old, post = rest.split(AUTO_END, 1)
    block = render_projects_block(registry)
    new = f"{pre}{AUTO_START}\n{block}\n{AUTO_END}{post}"
    if new == text:
        sys.stderr.write("README.md AUTO:projects already up to date.\n")
        return 0
    if args.check:
        sys.stderr.write("README.md AUTO:projects is STALE (run `tools/dash-gen readme`).\n")
        return 1
    README.write_text(new)
    sys.stderr.write("Updated README.md AUTO:projects section.\n")
    return 0


def cmd_cv(args: argparse.Namespace) -> int:
    return cv_fragment.write_fragment(load_registry(), REPO_ROOT, check=args.check)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dash-gen", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_health = sub.add_parser("health", help="gather GitHub signals -> project_health.yml")
    p_health.set_defaults(func=cmd_health)

    p_readme = sub.add_parser("readme", help="regenerate README AUTO:projects span")
    p_readme.add_argument("--check", action="store_true", help="fail if stale; do not write")
    p_readme.set_defaults(func=cmd_readme)

    p_cv = sub.add_parser(
        "cv", help="project the registry into bamr87/cv's contract -> cv_portfolio.json (committed)"
    )
    p_cv.add_argument("--check", action="store_true", help="fail if stale; do not write")
    p_cv.set_defaults(func=cmd_cv)

    p_ai = sub.add_parser(
        "ai", help="shadow-price local Claude Code usage -> ai_activity.yml (local-only)"
    )
    ai_activity.add_arguments(p_ai)

    p_ai_run = sub.add_parser(
        "ai-run",
        help="run `claude -p` under a dollar cap, recording the run (`dash ai run`)",
    )
    ai_activity.add_run_arguments(p_ai_run)

    p_ai_check = sub.add_parser(
        "ai-check",
        help="reconcile the ai-activity ledger against ccusage (local-only; `dash ai check`)",
    )
    ai_reconcile.add_arguments(p_ai_check)

    p_ai_usage = sub.add_parser(
        "ai-usage",
        help="fleet Claude Code usage ledger -> ai_usage.yml (committed, daily-refreshed)",
    )
    ai_usage_collector.add_arguments(p_ai_usage)

    p_actions = sub.add_parser(
        "actions", help="GitHub Actions usage analytics -> actions_usage.yml (daily-refreshed)"
    )
    actions_analytics.add_arguments(p_actions)

    p_runs = sub.add_parser(
        "runs",
        help="the Actions run store on the `data/actions-runs` branch: `fetch` its recent months "
             "into .dash-lake/run-store, `status` reports them, `publish` commits and pushes the "
             "sweep `actions` just wrote (fleet-pulse)",
    )
    run_store.add_arguments(p_runs)

    p_daily = sub.add_parser(
        "daily",
        help="prior-day fleet activity digest (the fix queue is `remediate`)",
    )
    daily_report.add_arguments(p_daily)

    p_triage = sub.add_parser(
        "triage",
        help="fleet-wide open issues/PRs/CI snapshot -> fleet_triage.yml (committed, daily-refreshed)",
    )
    fleet_triage.add_arguments(p_triage)

    p_harness = sub.add_parser(
        "harness",
        help="six-layer harness scorecard + trip wires -> harness_health.yml (committed, daily-refreshed)",
    )
    harness.add_arguments(p_harness)

    p_harnesses = sub.add_parser(
        "harnesses",
        help="fleet AI-harness + schedule inventory -> harness_registry.yml "
             "(committed, daily-refreshed; --gaps prints fan-out targets)",
    )
    harness_registry.add_arguments(p_harnesses)

    p_agents = sub.add_parser(
        "agents",
        help="the agent inventory under the efficacy contract -> agents.yml (committed; offline; "
             "--check is drift check (p))",
    )
    agent_inventory.add_arguments(p_agents)

    p_lake = sub.add_parser(
        "lake",
        help="the local data lake: `sync` extracts GitHub runs/jobs/steps/logs/issues/workflows/"
             ".factory into .dash-lake/fleet.sqlite, `status` reports it, `recall` searches the stored "
             "sessions by keyword, `export` ships OpenInference traces to Phoenix (local-only; never committed)",
    )
    fleet_lake.add_arguments(p_lake)

    p_content = sub.add_parser(
        "content",
        help="the CONTENT ATLAS: `sync` extracts every fleet.yml content site into the lake, `report` "
             "analyzes topics/activity/aging/hygiene + pillar coverage, `plan` approves/rejects "
             "editorial directives in _data/editorial.yml, `brief` renders a site's brief, `file` "
             "opens approved directives as issues (dry run unless --apply)",
    )
    content_atlas.add_arguments(p_content)

    p_compose = sub.add_parser(
        "compose",
        help="generate the core Postgres's per-project databases (tools/fleet/db-init/) from "
             "`database: true` in _data/projects.yml (--check verifies it matches); ports and "
             "overrides come from _data/ports.yml via tools/fleet-compose.py",
    )
    fleet_compose.add_arguments(p_compose)

    p_observe = sub.add_parser(
        "observe",
        help="the local LOG plane: `ship` replays the lake's Actions logs into Logstash as ECS "
             "documents, `status` reports the three planes, the Kilo code index and the dataset sizes, `verify` renders "
             "ILM + index templates from _data/fleet.yml and diffs the committed files "
             "(local-only; never committed, never in CI)",
    )
    fleet_observe.add_arguments(p_observe)

    p_phoenix = sub.add_parser(
        "phoenix",
        help="evaluators in Phoenix: `evaluate` annotates the live Claude Code spans and sessions (tool "
             "outcome, model call, context pressure, cache reuse, session health) and joins JEV's ledger "
             "outcomes onto their sessions (local-only, $0; `dash observe evaluate`)",
    )
    phoenix_evals.add_arguments(p_phoenix)

    p_context = sub.add_parser(
        "context",
        help="the loop context pack's planes for ONE repo: closed issues, CI, agent history (lake), "
             "code-index hits (Qdrant), Claude Code tool errors (Elasticsearch) -> one read-only, "
             "capped, redacted fleet-context/v1 JSON document (local-only; exit 0 unless usage)",
    )
    fleet_context.add_arguments(p_context)

    p_index = sub.add_parser(
        "index",
        help="analyse the Kilo code index: coverage, semantic search, and which submodules "
             "share a pattern (local Qdrant + native Ollama; never committed)",
    )
    fleet_index.add_arguments(p_index)

    p_remediate = sub.add_parser(
        "remediate",
        help="merge failing + expensive workflow signals into one ranked fix queue (feeds fleet-pulse.yml)",
    )
    remediation.add_arguments(p_remediate)
    p_doctor_file = sub.add_parser(
        "doctor-file",
        help="the fleet doctor's local filer: a dry run of a loop runner attempt's validated fix/filing "
             "(--apply refused until bamr87/bamr87#488's publish step lands)",
    )
    fleet_doctor_file.add_arguments(p_doctor_file)
    p_evolve_file = sub.add_parser(
        "evolve-file",
        help="the evolution agent's local filer: a dry run of a loop runner attempt's validated patch + draft PR "
             "body (--apply refused until bamr87/bamr87#488's publish step lands)",
    )
    fleet_evolve_file.add_arguments(p_evolve_file)
    p_agent_fill = sub.add_parser(
        "agent-fill",
        help="the fan-out agent fill's planner (JEV loop runner, ADR 0002 P3): one item per target repository "
             "at the kit's PR branch, the branch and the agent-pass dedupe checked online; read-only",
    )
    agent_fill.add_arguments(p_agent_fill)
    p_agent_fill_file = sub.add_parser(
        "agent-fill-file",
        help="the fan-out agent fill's local filer: a dry run of a loop runner attempt's validated patch as the "
             "commit CI's push step makes (--apply refused until bamr87/bamr87#488's publish step lands)",
    )
    agent_fill_file.add_arguments(p_agent_fill_file)

    p_issues = sub.add_parser(
        "issues",
        help="three-tier issue pipeline queues -> issue_pipeline.yml + per-tier work orders",
    )
    issue_pipeline.add_arguments(p_issues)

    p_reconcile = sub.add_parser(
        "reconcile",
        help="reconcile the registry + .gitmodules against GitHub reality (renames/deletions/urls)",
    )
    reconcile.add_arguments(p_reconcile)

    p_estimate = sub.add_parser(
        "estimate",
        help="draft client-engagement estimates from open issues -> engagements.yml (committed)",
    )
    engagements.add_estimate_arguments(p_estimate)

    p_ledger = sub.add_parser(
        "ledger",
        help="accrue engagement actuals from usage evidence + recompute variance -> engagements.yml",
    )
    engagements.add_ledger_arguments(p_ledger)

    p_vendor = sub.add_parser(
        "vendor",
        help="compare the vendored Pyramid Schema kit against upstream bamr87/SCHEMA; --apply re-vendors the strict-parity files",
    )
    schema_vendor.add_arguments(p_vendor)

    p_machine = sub.add_parser(
        "machine-api",
        help="emit agent JSON + llms.txt into the site root (default _site) for Pages",
    )
    machine_api.add_arguments(p_machine)

    p_workflows = sub.add_parser(
        "workflows",
        help="the workflow atlas: list | show <id> | lint | health (from the lake) | new (scaffold inside the standards) | sync (the fleet's files into the lake)",
    )
    workflow_atlas.add_arguments(p_workflows)

    p_all = sub.add_parser("all", help="health + readme")
    p_all.add_argument("--check", action="store_true")
    p_all.set_defaults(func=lambda a: (cmd_health(a) or cmd_readme(a)))

    p_targets = sub.add_parser(
        "targets",
        help="weekly repo-evolution plan: select opted-in submodules, skip open passes, write briefs -> JSON matrix (feeds repo-evolution.yml)",
    )
    evolution.add_arguments(p_targets)

    p_games = sub.add_parser(
        "games",
        help="the fleet's games (_data/games.yml) and the weekly rotation repo-evolution takes them in: "
             "this week's game per repository; --check validates, --refresh re-lists from checkouts",
    )
    games.add_arguments(p_games)

    p_scout = sub.add_parser(
        "scout",
        help="daily repo-scout plan: today's sample of owned repos, backpressure, briefs -> JSON matrix (feeds repo-scout.yml)",
    )
    repo_scout.add_plan_arguments(p_scout)
    p_scout_file = sub.add_parser(
        "scout-file",
        help="file a scout agent's proposals.json as issues: validate, dedupe against open issues, cap, label (dry run without --apply)",
    )
    repo_scout.add_file_arguments(p_scout_file)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except lake_store.LakeBusy as exc:       # not a fault: somebody else is writing
        sys.stderr.write(f"{exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
