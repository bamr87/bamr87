"""aci — the agent-computer interface of the fleet MCP server: what a model is told about each tool.

A tool whose use is not obvious from its description and its parameters is not obvious to a model
either (Anthropic, "Building effective agents", appendix 2). This module holds that half of the
server, so `server.py` stays inside its size (docs/ARCHITECTURE.md):

  PARAMS   one description per parameter of every tool: its format, an example, its bounds.
  ENUMS    the parameters that take a closed set, declared as `Literal`, so a wrong value is refused
           with the valid ones listed instead of matching nothing. The sets are literals here and
           `../test_mcp_aci.py` holds each one equal to the constant the code keeps.
  OPEN     string parameters that name a set and stay open on purpose, each with its reason.
  NOTES    which of two similar tools to use, appended to each one's description.
  NARROW   how to ask a tool with no filter of its own for less, when its answer is cut.
  Server   an `MCPServer` whose `tool()` applies the three tables as each tool is registered, and which
           writes an answer and a schema without the characters a model pays for and learns nothing from.
  lint     the check over the published tools: `../test_mcp_aci.py` runs it in python-tests, and so does
           `python3 -m mcp_layer.aci` from tools/console.

`short`, `same_repo` and `registry_name` are the one repo-name rule: every tool that takes a repository
accepts its registry name (`zer0-mistakes`) and `owner/name` (`bamr87/zer0-mistakes`) alike, and an
owner, when one is given, is never ignored. A tool that filters rows compares it (`same_repo`); a tool
whose read is keyed by the name alone holds it to the owner the registry records (`registry_name`).
"""
from __future__ import annotations

import functools
import inspect
import re
import sys
import typing
import urllib.parse
from typing import Annotated, Any, Callable, Literal

import pydantic_core
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import Icon, ToolAnnotations
from pydantic import Field

# ------------------------------------------------------------------ closed sets
# Literals on purpose: the server must start without the modules that own them. The test
# file compares each with its owner (named on the right), so a new value there fails the gate.
SORTS = ("featured", "name", "health", "triage", "alerts", "recent", "stars")       # fleetcore.fleet.SORTS
LEVELS = ("red", "amber", "green")                                                  # fleetcore.fleet.LEVELS
LANES = ("triage", "ready", "doing", "review", "blocked", "hold")                   # dash-gen work_board.LANES
WORK_KINDS = ("issue", "pr", "roadmap", "spec", "backlog")                          # server.WORK_KEY_RX
PRIORITIES = ("P0", "P1", "P2", "P3")                                               # server.WORK_PRIORITIES
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled", "interrupted")  # core_jobs.py
GRAPH_ACTIONS = ("summary", "find", "show", "impact", "lineage", "path", "check", "report", "diff",
                 "export", "modules")                                                # fleetcore.graph.ACTIONS
GRAPH_KINDS = ("repo", "workflow", "action", "ext", "loop", "group", "var", "secret", "file", "source", "agent",
               "feature", "req", "roadmap", "adr", "amendment", "issue", "cmd", "op", "route", "tool",
               "page")                                                               # fleetcore.graph.KINDS
SPACE_RULES = ("large-file", "heavy-image", "copy", "built", "unnamed-file", "history", "crowded-folder", "long-file",
               "deep-path")                                                          # fleetcore.space.RULES
STAR_KINDS = ("summary", "starred", "trending", "incorporate", "fleet", "feed", "gaining", "repo")  # fleetcore.stars.KINDS
PR_KINDS = ("security", "dependabot", "release", "batch", "harness", "ratification", "draft")       # fleetcore.prqueue.KINDS
AGENT_TASKS = ("fix-ci", "address-review")                                          # pr_queue.AGENT_TASKS
PAGE_KEYS = ("Enter", "Escape", "Tab", "Space", "Backspace", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
             "Home", "End", "PageUp", "PageDown")                                    # page_bridge.KEYS
OBSERVE_WINDOWS = ("1h", "24h", "7d", "30d")                                         # agents_observe.WINDOWS
OBSERVE_HOSTS = ("xe", "mac")                                                        # agents_observe.HOSTS
OBSERVE_STATES = ("needs_you", "working", "waiting", "idle", "ended")                 # agents_observe.STATES
OBSERVE_GROUP = ("project", "host", "agent_class", "runtime", "tool", "model", "repo", "branch", "state")  # agents_observe.GROUP_BY


def _or_all(values: tuple[str, ...]) -> tuple[str, ...]:
    """A filter's set: its values, and "" for no filter (the default)."""
    return ("",) + values


ENUMS: dict[tuple[str, str], tuple[str, ...]] = {
    ("fleet_status", "sort"): SORTS,
    ("fleet_apps", "sort"): SORTS,
    ("fleet_apps", "health"): _or_all(LEVELS),
    ("fleet_work", "lane"): _or_all(LANES),
    ("fleet_work", "kind"): _or_all(WORK_KINDS),
    ("work_board", "lane"): _or_all(LANES),
    ("work_board", "kind"): _or_all(WORK_KINDS),
    ("work_board", "priority"): _or_all(PRIORITIES),
    ("jobs_list", "status"): _or_all(JOB_STATUSES),
    ("fleet_graph", "action"): GRAPH_ACTIONS,
    ("fleet_graph", "kind"): _or_all(GRAPH_KINDS),
    ("fleet_space", "rule"): _or_all(SPACE_RULES),
    ("fleet_stars", "kind"): STAR_KINDS,
    ("pr_queue", "kind"): _or_all(PR_KINDS),
    ("pr_queue_plan", "task"): _or_all(AGENT_TASKS),
    ("page_press", "key"): PAGE_KEYS,
    ("agent_observe_sessions", "window"): OBSERVE_WINDOWS,
    ("agent_observe_sessions", "host"): _or_all(OBSERVE_HOSTS),
    ("agent_observe_sessions", "state"): _or_all(OBSERVE_STATES),
    ("agent_observe_waiting", "window"): OBSERVE_WINDOWS,
    ("agent_observe_summary", "window"): OBSERVE_WINDOWS,
    ("agent_observe_summary", "group_by"): OBSERVE_GROUP,
    ("agent_observe_flow", "window"): OBSERVE_WINDOWS,
}

# A string parameter that names a set and is not an enum, and why.
OPEN: dict[tuple[str, str], str] = {
    ("job_dispatch", "op"): "checked in the tool, so a refused op is written to the audit log",
    ("run_op", "op"): "the console's own allowlist decides (ops_list), and it changes with the console",
    ("console_run", "op"): "the console's own allowlist decides (ops_list), and it changes with the console",
    ("refine_status", "section"): "the sections are the keys of the document the console returns; the tool lists them on a miss",
    ("work_board", "stage"): "a stage's values depend on the item's kind (an issue's pipeline stage, a PR's draft/open, a roadmap status)",
    ("pr_queue", "group"): "the groups are the ids the answer's own `groups` lists",
    ("agent_observe_session", "include"): "a comma list of summary, prompts, tools, failures, subagents, usage, compactions and links; the console refuses an unknown part",
    ("agent_observe_sessions", "project"): "a project slug or name from agent_observe_status / the sessions themselves",
    ("agent_observe_sessions", "agent_class"): "an agent class the store recorded, e.g. claude-code; empty keeps every class",
    ("agent_observe_events", "hook"): "a hook name the store recorded, e.g. PreToolUse; empty keeps every hook",
}

# ------------------------------------------------------------ parameter docs
_JOB = "The job's id as jobs_list shows it in `id`: 12 lowercase hex characters, e.g. `3fa9c01b77de`."
_REPO = "its registry name (e.g. `zer0-mistakes`) or owner/name (e.g. `bamr87/zer0-mistakes`)"
_OWNER = "With owner/name, the owner must be the one the registry records for that name: another owner is refused."
_CONFIRM = "Must be true, and set only after the user approved this exact call."
_REF = "A ref from the last page_snapshot, e.g. `e12`. Refs expire when the page changes: take a new snapshot."
_MAX_CHARS = "Cut the answer at this many characters. Default 24000."
_REFRESH3 = ("auto = read GitHub only when the local index is past its TTL; never = the index as it is, with no "
             "GitHub call; force = read GitHub now.")
_SUMMARY_ROWS = "true (the default) returns compact rows; false returns the full records and lowers the page size."
_OFFSET = "Index of the first row of the page. 0 starts at the top; pass the previous answer's next_offset to continue."
_ACTOR = ("Who is acting, as a short label (letters, digits and `:._@/-`, at most 64 characters). "
          "Default: this MCP client's own name. A label for the record, never an identity.")
_PLAN_OBJECT = ('An object with any of: priority {board key: "P0"|"P1"|"P2"|"P3", or "" to clear an override}; '
                "pins {lane id: [board keys in the order the loops should take them]}; unpin [board keys]; "
                'notes {board key: text, or "" to clear}. Example: {"priority": {"issue:bamr87/bamr87#12": "P1"}}.')

PARAMS: dict[str, dict[str, str]] = {
    "fleet_status": {
        "q": "Text filter: a substring of a project's name, description or stack, e.g. `jekyll`. Empty keeps every project.",
        "sort": "The order of the rows.",
        "limit": "Rows returned, 1–200 (a value outside is clamped). `total` counts every match."},
    "model_plane": {
        "repo": "A registry name with a model profile, e.g. `law-ai`, for that repo's roles, candidates and scores. "
                "Empty returns the whole plane."},
    "fleet_space": {
        "repo": f"One repository in detail: {_REPO}. {_OWNER} Empty returns every repository, one line each.",
        "path": "With `repo`: one folder of it from its root, e.g. `assets/images`. Empty is the whole repository.",
        "rule": "With `repo`: keep one finding. Empty keeps every finding.",
        "limit": "With `repo`: rows in each list (folders, largest files, a finding's files), 1–200 (clamped). Default 15."},
    "project_detail": {
        "name": f"The project's registry name as fleet_status lists it in `name`, e.g. `zer0-mistakes`. {_OWNER}"},
    "harness_scorecard": {
        "repo": f"One repository's entry: {_REPO}. Empty returns the fleet totals, trends and attention list."},
    "claude_telemetry": {
        "window": "The time window the metrics and events cover.",
        "session": "A Claude Code session id or its first characters, e.g. `3f2a9c1e`, to keep that session's events. "
                   "Omit for every session.",
        "limit": "Latest api_request and tool_result rows returned, 1–100 (clamped). Default 20."},
    "agent_observe_sessions": {
        "window": "How far back to list sessions. Default 24h. At most 30 days.",
        "project": "Keep sessions of this project slug or name. Empty keeps every project.",
        "host": "Keep sessions whose transcript or cwd is on this host.",
        "agent_class": "Keep sessions that recorded this agent class, e.g. `claude-code`. Empty keeps every class.",
        "state": "Keep sessions in this derived state. Empty keeps every state.",
        "limit": "Rows returned, 1–100 (clamped). Default 25. needs_you rows come first.",
        "timeline": "true adds each row's lane and the cells they share. Default false."},
    "agent_observe_session": {
        "session": "A session id or its first characters, e.g. `656b9c79`. A prefix that matches more than one session is refused.",
        "include": "Comma list of parts to return. Default `summary`. Parts: summary, prompts, tools, failures, subagents, usage, compactions, links. Example: `subagents,links`."},
    "agent_observe_events": {
        "session": "A session id or its first characters, e.g. `656b9c79`.",
        "since": "Start after this event id, unix time, ISO time, or a duration like `1h`. Empty starts at the page offset.",
        "hook": "Keep events of this hook name, e.g. `Notification`. Empty keeps every hook.",
        "search": "Keep events whose payload text matches this substring. Empty keeps every event.",
        "limit": "Events returned, 1–200 (clamped). Default 50.",
        "offset": "Index of the first event of the page. 0 starts at the oldest matching event; pass next_offset to continue."},
    "agent_observe_waiting": {
        "window": "How far back to look for waiting sessions. Default 24h. At most 30 days."},
    "agent_observe_summary": {
        "window": "How far back to count. Default 24h. At most 30 days.",
        "group_by": "How to split the totals. repo is read from the session's directory.",
        "timeline": "true adds each group's steps per time cell; group_by tool has none. Default false."},
    "agent_observe_flow": {
        "window": "How far back to measure. Default 24h. At most 30 days."},
    "prom_query": {
        "query": "A PromQL expression over claude_code_* metrics only, e.g. "
                 "`sum by (model) (increase(claude_code_token_usage_tokens_total[24h]))`.",
        "start": "Start of a range query: `now-6h`, `6h` (that long ago), unix seconds or ISO 8601. "
                 "Omit for one instant query at `end`.",
        "end": "End of the range, or the instant to query; same formats as start. Default now.",
        "step": "Resolution of a range query, e.g. `5m`. It is raised to keep at most 500 points; unused by an instant query."},
    "logs_search": {
        "repo": f"Keep one repository's lines: {_REPO}.",
        "run": "A GitHub Actions run id (digits only), e.g. `19234567890`.",
        "trace": "A trace id in hex, to keep the lines of one trace.",
        "session": "A Claude Code session id or its first characters.",
        "event": "The event.action to keep, e.g. `api_request`, `tool_result` or `api_error`.",
        "level": "The log level to keep, e.g. `error`, `warn` or `info`.",
        "since": "Start of the window: a duration ago (`24h`, `7d`) or a time; at most 30 days back. Default `24h`.",
        "until": "End of the window, same formats as since. Empty means now.",
        "text": "Words to find in the message (simple_query_string syntax), at most 200 characters.",
        "limit": "Lines returned, newest first, 1–100 (clamped). Default 20."},
    "traces_query": {
        "session": "A Claude Code session id: return that session's spans, newest first.",
        "trace_id": "A trace id, 32 hex characters: return that trace's spans. Give trace_id or session, or neither "
                    "for the traces in the window.",
        "slowest": "With neither trace_id nor session: order the window's traces slowest first.",
        "since": "Start of the window as a duration ago (`24h`, `7d`), at most 30 days. Default `24h`.",
        "limit": "Rows returned, 1–50 (clamped). Default 10."},
    "agent_activity": {
        "days": "The window in days, 1–3650. The console refuses a value outside it. Default 7.",
        "repo": f"Keep one repository's local sessions and CI runs: {_REPO}. Empty keeps every repository.",
        "limit": "Rows of each ranked list (top sessions, findings), 1–100. The console refuses a value outside it."},
    "lake_recall": {
        "query": "Words that must all appear in a session's first prompt or in one assistant turn, e.g. "
                 "`postgres upgrade volume`. Only the first 300 characters are used.",
        "days": "The window in days, 1–3650 (clamped). Default 30.",
        "repo": f"Keep one repository's sessions, by its folder name, e.g. `zer0-mistakes`. {_OWNER}",
        "limit": "Sessions returned, best match first, 1–50 (clamped). Default 10."},
    "jobs_list": {
        "status": "Keep jobs with this raw status.",
        "state": "Keep jobs in this derived state. stalled is a running job whose log has stopped growing.",
        "limit": "Jobs returned, newest first, 1–200 (clamped). Default 25."},
    "job_status": {"job_id": _JOB},
    "job_log": {
        "job_id": _JOB,
        "offset": "Where in the log to start reading, in characters. 0 reads from the start; pass the offset a "
                  "previous call returned to follow a running job.",
        "tail_chars": "Keep only the last this-many characters of what was read; `log_truncated: true` says it was cut. "
                      "Default 20000."},
    "lake_runs": {"limit": "Runs returned, newest first, 1–500. The console refuses a value outside it. Default 50."},
    "workflow_lines": {
        "filter": "Which workflows: all; failing = the last run failed; noswitch = no kill switch; ai = it reaches a model.",
        "repo": f"Keep one repository's workflows: {_REPO}.",
        "limit": "Rows returned, 1–500 (clamped). `total` counts every match. Default 100."},
    "code_search": {
        "q": "What to look for, in plain words or as code, e.g. `retry with backoff on 429`.",
        "mode": "search = the code closest to q; harmonize = near-duplicate code across repos that could be one."},
    "work_board": {
        "lane": "Keep one lane.",
        "repo": f"Keep one repository's items: {_REPO}.",
        "kind": "Keep one kind of item.",
        "stage": "Keep one stage, spelled as items show it in `stage`: an issue's pipeline stage (intake, ready, in-pr, "
                 "blocked, done, hold), a pull request's draft or open, a roadmap entry's status. Empty keeps all.",
        "priority": "Keep one priority.",
        "q": "A substring to find in an item's key, title, repo or labels, e.g. `zer0-mistakes#42`.",
        "limit": "Items per page: 1–200 with summary=true, 1–25 with summary=false (clamped). Default 40.",
        "offset": _OFFSET,
        "summary": "true (the default) returns compact rows without each item's `detail`; false returns full items, "
                   "at most 25 a page."},
    "work_item": {
        "key": "A board key from work_board's `key`: `issue:owner/repo#N`, `pr:owner/repo#N`, `roadmap:FF-NNNN`, "
               "`spec:…` or `backlog:…`."},
    "work_preview": {"plan": "The change to preview. " + _PLAN_OBJECT},
    "refine_status": {
        "section": "One part of the document instead of the summary: surface, fleet_surface, plans, library, evidence, "
                   "reviews or config. Empty returns the summary."},
    "refine_library": {
        "loop": "Keep one loop's lessons, by its id, e.g. `repo-scout`.",
        "domain": "Keep one domain's lessons: a registry category, e.g. `dev-tools`.",
        "limit": "Entries returned, newest first, 1–200 (clamped). Default 20."},
    "assist_activity": {
        "days": "The window in days, 0–365 (clamped). 0 means all time. Default 7.",
        "limit": "Recent rows of each record, 0–200 (clamped). Default 30."},
    "decision_queue": {
        "kind": "Keep one kind of decision. Empty keeps all four.",
        "repo": f"Keep one repository's items: {_REPO}.",
        "limit": "Items returned, 0–200 (clamped); 0 returns the counts alone. Default 30.",
        "refresh": _REFRESH3,
        "budget_s": "Seconds the answer may take, 0–15 (clamped). 0 uses the server's default."},
    "gh_projects": {
        "owner": "Keep one owner's projects: a login such as `bamr87` or `year-of-ai`. Empty keeps every fleet owner.",
        "include_closed": "Also list closed projects.",
        "summary": "true (the default) returns each project's field names and Status options; false returns every "
                   "field with its id and options.",
        "refresh": "Read GitHub again instead of the 10-minute cache."},
    "gh_project_items": {
        "project_id": "The project's node id as gh_projects returns it in `id`: `PVT_` then letters, digits, `_` or `-`.",
        "status": "Keep items with this Status value, spelled as the project names it (e.g. `In progress`), or `No Status`.",
        "kind": "Keep one kind of item. Empty keeps all.",
        "q": "A substring to find in an item's title, repo or number.",
        "limit": "Items per page: 0–200 with summary=true, 0–50 with summary=false (clamped). Default 30.",
        "offset": "Index of the first item, 0–500; pass the previous answer's next_offset to continue.",
        "summary": _SUMMARY_ROWS,
        "refresh": "Read GitHub again instead of the cache."},
    "pr_queue": {
        "who": "Keep the pull requests this actor moves next. Empty keeps all.",
        "kind": "Keep one kind of pull request.",
        "repo": f"Keep one repository's pull requests: {_REPO}.",
        "gate": "gated = held by the review gate (constitution § 12.3); ungated = not held. Empty keeps both.",
        "batch": "Keep one fan-out batch: the head branch name its pull requests share, as a row shows it in `batch`.",
        "limit": "Rows returned, 0–200 (clamped). 0 returns the groups and counts alone: start there. Default 50.",
        "refresh": _REFRESH3,
        "flag": "Keep rows with this hygiene flag. Empty keeps all.",
        "verdict": "Keep rows with this readiness verdict. Empty keeps all.",
        "group": "Keep one decision group, by an id from the answer's `groups`, e.g. `decide`, `mark-ready` or `fix-checks`.",
        "offset": "Index of the first row; pass `more.offset` from the previous answer to continue.",
        "priority": "Keep the pull requests of one priority (P0 highest). Empty keeps all."},
    "pr_detail": {"pr": "The pull request as owner/repo#number, e.g. `bamr87/bamr87#1047`."},
    "pr_plans": {"state": "pending = waiting for a confirm; applied = already run; all = both."},
    "release_notes": {
        "repo": f"Keep one repository's releases: {_REPO}.",
        "pr": "One release in full: its release pull request as owner/repo#number, e.g. `bamr87/gitorio#207`. "
              "Empty lists every pending release, compact.",
        "refresh": _REFRESH3},
    "pr_queue_plan": {
        "action": "The action to plan for every listed pull request. merge and close stay off (constitution § 11.2).",
        "prs": "The pull requests, each as owner/repo#number, e.g. [\"bamr87/bamr87#1047\"]. At most 50; more are dropped.",
        "note": "For action=comment: the comment's text.",
        "reason": "For action=close: why. Required by that action.",
        "task": "For action=agent: what the fix session does.",
        "question": "For action=ask: the question, on one line.",
        "options": "For action=ask: 2 to 6 answer choices, e.g. [\"Yes\", \"No\"].",
        "suggested": "For action=ask: the letter of the option you would pick (A is the first).",
        "suggested_why": "For action=ask: one line on why you suggest it.",
        "context": "For action=ask: what the maintainer needs to know to answer.",
        "decision_id": "For action=ask: an id for this question. A question asked again under the same id replaces "
                       "the earlier one instead of adding a second.",
        "why": "Why you propose this plan, at most 500 characters; shown with the plan on the console.",
        "actor": _ACTOR},
    "pr_queue_apply": {
        "plan_id": "The plan id pr_queue_plan returned: 16 lowercase hex characters.",
        "actor": _ACTOR,
        "wait_s": "Seconds to wait for the job to finish, 0–120 (clamped). Default 60."},
    "ux_audit": {
        "routes": "Comma-separated in-app paths to audit instead of every nav page, e.g. `/costs,/config`. Empty walks the whole nav (2–3 minutes).",
        "base": "The page to audit: a `tools/dash ux serve` dev server (default http://127.0.0.1:5173, or FLEET_UX_BASE) or a console's URL on loopback.",
        "viewport": "desktop = 1335×954; assistant = the same with the docked assistant's 400px taken from the page; mobile = 390×844, where sideways scrolling and crowded headers show; all = each page in the three.",
        "severity": "Keep findings at this severity or worse: crit, warn or info. Empty keeps every finding.",
        "limit": "At most this many findings, worst first (1–100, default 40); `more` counts the rest.",
    },
    "ux_history": {
        "base": "Keep the runs against this page, e.g. `http://127.0.0.1:5173`. Empty keeps every run.",
        "limit": "The newest this many runs (1–50, default 10).",
    },
    "ux_dev": {
        "port": "The dev server's port, as `tools/dash ux serve` printed it (default 5173).",
        "events": "The newest this many hot-swap, reload and warning events (1–50, default 12).",
    },
    "ux_hmr": {
        "filter": "Keep the modules whose path under web/src contains this, e.g. `pages/` or `Overview`. Empty lists every one.",
    },
    "switches_list": {
        "repo": f"Keep one repository's loops: {_REPO}.",
        "drift_only": "Keep only the loops whose map and repository variable disagree.",
        "refresh": "Read GitHub again instead of the console's 30-second cache."},
    "switch_preview": {
        "scope": "What to flip: one loop, every loop of a repo, a group, or all loops.",
        "target": "The state to turn them.",
        "reason": "Why, in 3–300 characters. Recorded in the map and the activity log.",
        "key": "Which one, by scope. loop: its `switches.loops` key from switches_list. repo: owner/name. "
               "group: the group's name. all: leave empty."},
    "fleet_apps": {
        "query": "A substring of a project's name, description or stack, e.g. `django`.",
        "sort": "The order of the rows.",
        "health": "Keep projects at one health level. Empty keeps all.",
        "limit": "Rows returned, 1–100 (clamped). Default 50."},
    "fleet_inbox": {
        "repo": "Every open item of one repository instead of the flagged inbox: its registry name, e.g. "
                f"`zer0-mistakes`. {_OWNER}",
        "limit": "Items returned, highest priority first, 1–150 (clamped). Default 30."},
    "fleet_capacity": {"scenario": "One fleet-capacity/v1 object with 1–128 resources and quantity or 1–500 ordered demands."},
    "fleet_work": {
        "lane": "Keep one lane.",
        "repo": f"Keep one repository's items: its registry name, e.g. `zer0-mistakes`. {_OWNER}",
        "kind": "Keep one kind of item.",
        "next_only": "Keep only what a loop's next run takes.",
        "limit": "Items returned, in the order the loops take them, 1–200 (clamped). Default 25."},
    "fleet_workflows": {
        "workflow": "A workflow's file stem (e.g. `fleet-pulse`) or a composite action's id (e.g. `claude-cost`), to read it in full.",
        "health": "Add run health and failure causes from the local lake.",
        "days": "The window for health, 1–365 days (clamped). Default 30.",
        "fleet": "Read the fleet model (every registry repository) instead of the hub's own atlas.",
        "repo": f"With fleet=true, one repository: {_REPO}."},
    "workflow_lint": {
        "text": "The draft workflow file's whole YAML text.",
        "id": "The file stem it will have, e.g. `fleet-pulse`: its key in _data/fleet.yml. Default `draft`."},
    "fleet_graph": {
        "action": "What to do with the graph.",
        "node": "A node id `<kind>:<key>`, e.g. `workflow:bamr87/bamr87:fleet-pulse` or `file:_data/agents.yml`, or any "
                "unique tail of one. Needed by show, impact, lineage, path and report; report also takes a hub file "
                "path, e.g. `.github/workflows/fleet-pulse.yml`.",
        "to": "The other node, for action=path.",
        "text": "A substring of an id or label, for action=find.",
        "kind": "A node kind, for action=find (empty searches every kind) and action=export (empty exports the whole "
                "graph, which is large).",
        "depth": "How many edges to follow from the node, 0–6 (clamped). 0 uses `graph.depth` in _data/fleet.yml "
                 "(3 unless changed).",
        "limit": "Nodes returned, 0–500 (clamped). 0 uses `graph.limit` in _data/fleet.yml (40 unless changed). For "
                 "diff, rows per list.",
        "base": "For action=diff: the branch, tag or commit to compare this checkout with, read from git objects and "
                "never checked out. Empty means `graph.diff_base` in _data/fleet.yml (origin/main unless changed)."},
    "fleet_learning": {
        "loop": "One loop of `_data/fleet.yml` `learning.loops`, e.g. `repo-scout`. Empty keeps every loop.",
        "slots": "How many of the loop's next outputs to share out between repos, 1–50 (clamped). Default 5.",
        "limit": "Repos returned per loop, 1–200 (clamped). Default 12."},
    "fleet_stars": {
        "kind": "Which view of the radar.",
        "q": "Words to find in a repo's name, description or topics. For kind=repo: the repo as owner/name.",
        "category": "A category id, e.g. `agents`, `llm`, `devops`, `web` or `sites`.",
        "project": "A fleet project: its registry name, or `bamr87` for the hub. It narrows kind=fleet.",
        "language": "A primary language as GitHub names it, e.g. `Python`.",
        "limit": "Repos returned, 1–200 (clamped). Default 20."},
    "console_jobs": {"limit": "Jobs returned, newest first, 1–200 (clamped). Default 20."},
    "console_job_log": {
        "job_id": _JOB,
        "offset": "Where in the log to start reading, in characters; 0 reads from the start."},
    "page_attach": {
        "code": "The pairing code the page's assistant panel shows: 8 letters and digits, single use, valid ten minutes. "
                "Never guess one: wrong codes lock pairing."},
    "page_snapshot": {"max_chars": _MAX_CHARS},
    "page_read": {"ref": _REF, "max_chars": _MAX_CHARS},
    "page_data": {
        "key": "A key from the list this tool returns when called with no key. Empty lists the keys.",
        "max_chars": _MAX_CHARS},
    "page_highlight": {"ref": _REF, "note": "A short note to show beside the ring."},
    "page_navigate": {"path": "An in-app path that starts with `/`, e.g. `/loops` or `/jobs`. Never a full URL."},
    "page_click": {"ref": _REF},
    "page_fill": {
        "ref": _REF,
        "text": "The text the field will hold after the call; it replaces what is there.",
        "submit": "Press Enter after filling."},
    "page_press": {"key": "The key to press.", "ref": "Press it on this element instead of the focused one. " + _REF},
    "run_op": {
        "op": "An operation id from ops_list, e.g. `drift`.",
        "params": "The operation's parameters as an object, as its ops_list entry names them. Omit when it takes none.",
        "confirm": _CONFIRM},
    "cancel_job": {"job_id": _JOB, "confirm": _CONFIRM},
    "workflow_kill_switch": {
        "owner": "The repository's owner login, e.g. `bamr87`.",
        "repo": "The repository's name without its owner, e.g. `zer0-mistakes`.",
        "workflow_id": "The workflow's numeric GitHub id, not its file name.",
        "enabled": "true enables the workflow; false disables it.",
        "confirm": _CONFIRM},
    "switch_apply": {"plan_id": "The plan id switch_preview returned for the flip the user approved.", "confirm": _CONFIRM},
    "console_run": {
        "op": "An operation id from ops_list (or console_ops), e.g. `drift`.",
        "params": "The operation's parameters as an object, as its ops_list entry names them. Omit when it takes none.",
        "confirm": "Set true only after the user approved it; the console refuses a writing operation without it."},
    "console_cancel": {"job_id": _JOB},
    "job_dispatch": {
        "op": "One op id from this tool's allowlist, which its description lists, e.g. `drift`.",
        "params": "The parameters the op declares, as an object of short plain values, e.g. {\"key\": \"budget\"} for "
                  "config-show. Omit when it takes none.",
        "confirm": _CONFIRM,
        "wait_s": "Seconds to wait for the job and return the end of its log, 0–120 (clamped). 0 returns at once."},
    "job_cancel": {"job_id": _JOB, "confirm": _CONFIRM},
    "work_apply": {
        "plan": "The exact plan object work_preview was given. " + _PLAN_OBJECT,
        "plan_id": "The plan_id work_preview returned for this plan: 16 lowercase hex characters.",
        "confirm": _CONFIRM},
}

# ----------------------------------------------------------------- twin notes
# Two tools that answer nearly the same question: each one's description says which to use.
NOTES: dict[str, str] = {
    "console_overview": "Versus fleet_overview: this asks the running console (live, and it says which write tools "
                        "are on); fleet_overview reads the committed signals and works with no console.",
    "fleet_overview": "Versus console_overview: this reads the committed signals in the checkout and needs no "
                      "console; console_overview asks the running console.",
    "fleet_status": "Versus fleet_apps: this asks the running console, so it carries live docker status; fleet_apps "
                    "reads the committed signals, filters by health and works with no console.",
    "fleet_apps": "Versus fleet_status: this reads the committed signals and works with no console; fleet_status "
                  "asks the running console and adds live docker status.",
    "work_board": "Versus fleet_work: this is the console's board, paged, with every filter; fleet_work reads the "
                  "checkout with no console and marks what each loop's next run takes. work_item reads one item.",
    "fleet_work": "Versus work_board: this reads the checkout with no console and marks the next run's picks; "
                  "work_board is the console's board, paged, with stage, priority and text filters.",
    "decision_queue": "Versus pr_queue and fleet_inbox: this is only what waits on the maintainer, issues and pull "
                      "requests alike; pr_queue is every open pull request with who moves it next; fleet_inbox is the "
                      "flagged items and failing workflows from the committed signals.",
    "fleet_inbox": "Versus decision_queue: this is the flagged work from the committed signals, failing workflows "
                   "included, with no console; decision_queue is what waits on the maintainer, read live.",
    "sessions": "Versus agent_activity: this is what is running now; agent_activity analyses a window of past "
                "local sessions and CI runs.",
    "agent_activity": "Versus sessions, lake_recall, claude_telemetry and agent_observe_summary: sessions is what "
                      "runs now; lake_recall finds past sessions by keyword; claude_telemetry is the raw "
                      "OpenTelemetry; agent_observe_summary reads the live hook store. This one analyses a window "
                      "of both lake planes.",
    "agent_observe_status": "Versus agent_activity and sessions: this is agents-observe health and freshness; "
                            "agent_activity analyses the lake; sessions is host processes.",
    "agent_observe_sessions": "Versus agent_observe_session and sessions: this lists hook-store sessions; "
                              "agent_observe_session drills into one; sessions is host processes.",
    "agent_observe_session": "Versus agent_observe_sessions and agent_observe_events: this is one session in full; "
                             "the list is agent_observe_sessions; the event page is agent_observe_events.",
    "agent_observe_events": "Versus agent_observe_session: this is the folded event page; agent_observe_session "
                            "is the header and optional prompt, tool and usage blocks.",
    "agent_observe_waiting": "Versus agent_observe_sessions: this splits waiting-now from stale pending flags; "
                             "agent_observe_sessions with state needs_you is the same waiting rule on the list.",
    "agent_observe_summary": "Versus agent_activity and agent_observe_flow: this counts the live hook store; "
                             "agent_activity analyses the lake; agent_observe_flow is time and waiting.",
    "agent_observe_flow": "Versus agent_observe_summary and agent_observe_waiting: this is where session time went; "
                          "agent_observe_summary counts events and cost; agent_observe_waiting lists stale flags too.",
    "lake_recall": "Versus agent_activity: this finds past sessions by keyword; agent_activity summarises a window.",
    "lake_runs": "Versus traces_query and workflow_lines: this lists recent agent and workflow runs from the lake; "
                 "traces_query reads Claude Code's live spans; workflow_lines is one row per workflow.",
    "workflow_lines": "Versus fleet_workflows: this is one row per workflow from the lake (provenance, switch, last "
                      "verdict); fleet_workflows is the atlas, each workflow's definition and findings from the checkout.",
    "fleet_workflows": "Versus workflow_lines: this is the atlas read from the checkout (definitions, findings); "
                       "workflow_lines is one row per workflow from the lake with its last verdict.",
    "harness_health": "Versus harness_scorecard: this is the hub's own six-layer health and trip wires; "
                      "harness_scorecard is the per-repo inventory of AI harnesses.",
    "harness_scorecard": "Versus harness_health: this is the per-repo inventory of AI harnesses; harness_health is "
                         "the hub's own health and trip wires.",
    "loops": "Versus switches_list: this is each loop's state on the console; switches_list is every kill switch "
             "read live against the map, with drift.",
    "switches_list": "Versus loops: this reads each kill switch live and reports drift; loops is the console's "
                     "summary of each loop.",
    "gh_projects": "Versus work_board: these are GitHub's own Projects boards; work_board is the order the loops "
                   "take open work in.",
    "ops_list": "console_ops is the same list under the legacy `fleet` name.",
    "console_ops": "Prefer ops_list: the same list.",
    "jobs_list": "console_jobs is the same list under the legacy `fleet` name, without the filters.",
    "console_jobs": "Prefer jobs_list: it filters by status and state.",
    "job_log": "job_status says what a job is doing without its log; console_job_log is this tool under the legacy name.",
    "console_job_log": "Prefer job_log: it also cuts a long log to its tail.",
    "page_snapshot": "Versus page_read and page_data: take this first; page_read returns one region in full; "
                     "page_data returns the documents behind the page.",
    "page_read": "Versus page_snapshot: this returns one region the snapshot cut short.",
    "page_data": "Versus page_snapshot: this returns the page's own data, exact where the screen is rounded.",
    "run_op": "Versus job_dispatch and console_run: job_dispatch starts only the short list of local report ops; "
              "this starts any allowlisted op and always sends the confirm; console_run is the legacy name.",
    "console_run": "Prefer run_op, or job_dispatch for a local report op.",
    "job_dispatch": "Versus run_op: this starts only the report ops on its own allowlist and never a writing one.",
    "cancel_job": "Versus job_cancel: this stops any job; job_cancel stops only a job job_dispatch could have started.",
    "job_cancel": "Versus cancel_job: this stops only a job job_dispatch could have started.",
    "console_cancel": "Prefer cancel_job: the same call with a confirm.",
    "release_notes": "Versus pr_queue: this is what each pending release ships and the reviewer's verdict; "
                     "pr_queue is every open pull request with who moves it next.",
}

# What each note must name: the lint checks the name is in the description when that tool is registered.
TWINS: dict[str, tuple[str, ...]] = {
    "console_overview": ("fleet_overview",), "fleet_overview": ("console_overview",),
    "fleet_status": ("fleet_apps",), "fleet_apps": ("fleet_status",),
    "work_board": ("fleet_work", "work_item"), "fleet_work": ("work_board",),
    "decision_queue": ("pr_queue", "fleet_inbox"), "fleet_inbox": ("decision_queue",),
    "sessions": ("agent_activity",), "agent_activity": ("sessions", "lake_recall", "agent_observe_summary"),
    "lake_recall": ("agent_activity",),
    "agent_observe_status": ("agent_activity", "sessions"),
    "agent_observe_sessions": ("agent_observe_session", "sessions"),
    "agent_observe_session": ("agent_observe_sessions", "agent_observe_events"),
    "agent_observe_events": ("agent_observe_session",),
    "agent_observe_waiting": ("agent_observe_sessions",),
    "agent_observe_summary": ("agent_activity", "agent_observe_flow"),
    "agent_observe_flow": ("agent_observe_summary", "agent_observe_waiting"),
    "lake_runs": ("traces_query", "workflow_lines"),
    "workflow_lines": ("fleet_workflows",), "fleet_workflows": ("workflow_lines",),
    "harness_health": ("harness_scorecard",), "harness_scorecard": ("harness_health",),
    "loops": ("switches_list",), "switches_list": ("loops",),
    "ops_list": ("console_ops",), "console_ops": ("ops_list",),
    "jobs_list": ("console_jobs",), "console_jobs": ("jobs_list",),
    "job_log": ("job_status", "console_job_log"), "console_job_log": ("job_log",),
    "page_snapshot": ("page_read", "page_data"), "page_read": ("page_snapshot",), "page_data": ("page_snapshot",),
    "run_op": ("job_dispatch", "console_run"), "console_run": ("run_op",), "job_dispatch": ("run_op",),
    "cancel_job": ("job_cancel",), "job_cancel": ("cancel_job",), "console_cancel": ("cancel_job",),
    "release_notes": ("pr_queue",),
}

# ------------------------------------------------------------- cut answers
# A parameter that makes a tool's answer smaller, when the tool has one.
NARROWING = ("limit", "offset", "summary", "max_chars", "tail_chars", "section", "q", "query", "text", "repo", "kind",
             "lane", "stage", "priority", "status", "state", "filter", "group", "who", "days", "since", "window",
             "workflow", "node", "loop", "owner", "project", "category", "key", "name")
# A tool with no such parameter: what to read instead.
NARROW: dict[str, str] = {
    "fleet_capacity": "use fewer orders for inspection, preserving all competing demand for a decision. Use dash capacity for the full scenario",
    "ux_dev": "its answer is small: ask for fewer `events`",
    "live_snapshot": "read one part instead: sessions, jobs_list, spend_vs_budget, harness_health or observability",
    "console_overview": "read one part instead: harness_health, spend_vs_budget or fleet_status with a small limit",
    "fleet_overview": "read fleet_apps with a query and a small limit, or fleet_inbox with a repo",
    "loops": "read switches_list with a repo",
    "ops_list": "an operation's entry is small: look for the op you need by its id in the part that arrived",
    "console_ops": "an operation's entry is small: look for the op you need by its id in the part that arrived",
    "deep_dive": "read project_detail for the one repo you need",
    "refine_reviews": "read refine_status with section=reviews, which lists them in brief",
    "sessions": "read agent_activity with a repo and a small limit",
    "spend_vs_budget": "read claude_telemetry for one window, or prom_query for one metric",
    "harness_health": "read harness_scorecard with a repo",
    "fleet_docker": "read fleet_status with a query for the one project's containers",
    "fleet_nodes": "read fleet_docker for the containers alone",
    "agent_observe_status": "read agent_observe_summary with a short window, or agent_observe_sessions with a small limit",
    "agent_observe_session": "drop include parts, or read agent_observe_events with a small limit",
}
# Tools that answer from the checkout or from GitHub when no console is running.
OFFLINE = ("fleet_overview", "fleet_apps", "fleet_capacity", "fleet_inbox", "fleet_work", "fleet_workflows", "workflow_lint",
           "fleet_graph", "fleet_learning", "fleet_stars", "fleet_nodes", "model_plane", "fleet_space", "decision_queue",
           "gh_projects", "gh_project_items")
OFFLINE_HINT = (" No console answered, so every tool that asks it fails the same way. These still work: "
                + ", ".join(OFFLINE) + ". To start the console: `tools/dash up`.")

DESCRIPTION_FLOOR = 80     # characters: under this a description cannot say what comes back
PARAM_FLOOR = 12


def short(repo: str | None) -> str:
    """A repository's registry name: `bamr87/zer0-mistakes` and `zer0-mistakes` both give `zer0-mistakes`."""
    return str(repo or "").strip().strip("/").rsplit("/", 1)[-1]


def seg(value: Any) -> str:
    """One path segment of a console address: an id a caller gave can never name another route."""
    return urllib.parse.quote(str(value or ""), safe="")


def same_repo(want: str | None, *have: Any) -> bool:
    """True when `want` names one of `have`, whichever of the two forms either side is written in."""
    w = str(want or "").strip().strip("/").lower()
    if not w:
        return True
    for h in have:
        h = str(h or "").strip().strip("/").lower()
        if h and (h == w or short(h) == short(w) and ("/" not in h or "/" not in w)):
            return True
    return False


def registry_name(repo: str | None, rows: Callable[[], Any]) -> str:
    """`repo` as the name the registry keys it by, for a read that is keyed by that name alone.

    An owner, when one is given, must be the one the registry records for the name. `rows` gives the
    registry's entries (`name`, `repo_url`) and is called only then. Several owners share the registry, so
    without the check another owner's repository of the same name is answered with the fleet's. A name
    the registry does not carry (the hub itself) is passed on for the read to answer."""
    given = str(repo or "").strip().strip("/")
    name = short(given)
    if "/" in given:
        for row in rows() or ():
            found = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", str(row.get("repo_url") or ""))
            if found and str(row.get("name") or "").lower() == name.lower() and found[1].lower() != given.lower():
                raise ValueError(f"no fleet repository {given!r}: the registry's {name} is {found[1]}. "
                                 f"Pass {found[1]!r}, or {name!r} alone.")
    return name


def unknown(what: str, got: Any, valid: Any) -> str:
    """The message for a value that names nothing: what was asked and what exists."""
    names = sorted(str(v) for v in valid if v not in (None, ""))
    listed = ", ".join(names[:60]) + (f", … ({len(names)} in all)" if len(names) > 60 else "")
    return f"no {what} {got!r}; one of: {listed}" if names else f"no {what} {got!r}: there are none to choose from"


def narrow_hint(tool: str, params: tuple[str, ...]) -> str:
    own = [p for p in NARROWING if p in params]
    if own:
        return f"narrow it with {tool}'s own parameters: " + ", ".join(own)
    return NARROW.get(tool) or "this tool takes no parameter that narrows it: read a more specific tool"


def _is_context(hint: Any) -> bool:
    return hint is Context or Context in typing.get_args(hint)


def describe(tool: str, param: str) -> str:
    """The parameter's description, with its valid values written out from ENUMS when it is a closed set."""
    text = (PARAMS.get(tool) or {}).get(param, "")
    values = ENUMS.get((tool, param))
    if not values:
        return text
    named = ", ".join(v for v in values if v)
    return f"{text} One of: {named}." + (' Empty ("") keeps all.' if "" in values and "Empty" not in text else "")


def annotate(fn: Callable[..., Any], tool: str) -> Callable[..., Any]:
    """Give `fn`'s parameters their descriptions and enums, as the annotations the SDK builds the schema from."""
    hints = typing.get_type_hints(fn, include_extras=True)
    out: dict[str, Any] = {}
    for name in inspect.signature(fn).parameters:
        hint = hints.get(name, Any)
        if _is_context(hint):
            out[name] = hint
            continue
        values = ENUMS.get((tool, name))
        if values:
            hint = Literal.__getitem__(values)   # a tuple spreads into the Literal's members
        text = describe(tool, name)
        out[name] = Annotated[hint, Field(description=text)] if text else hint
    out["return"] = hints.get("return", Any)
    fn.__annotations__ = out
    return fn


def compact(out: Any) -> Any:
    """A JSON answer on one line. The SDK indents a dict it is handed, and over 173 recorded answers of this
    server that whitespace was 23% of the text; a string it passes on as it is."""
    return pydantic_core.to_json(out, fallback=str).decode() if isinstance(out, dict) else out


def untitled(schema: Any) -> Any:
    """A JSON schema without the `title` pydantic derives from each name (`run_id` -> "Run Id"). A parameter
    that is itself called `title` is a schema, not a string, and stays."""
    if isinstance(schema, dict):
        return {k: untitled(v) for k, v in schema.items() if k != "title" or not isinstance(v, str)}
    return [untitled(v) for v in schema] if isinstance(schema, list) else schema


class Server(MCPServer):
    """An MCPServer whose tools carry this module's parameter docs, enums, twin notes and cut-answer hints."""

    async def list_tools(self) -> list[Any]:
        return [t.model_copy(update={"input_schema": untitled(t.input_schema)}) for t in await super().list_tools()]

    def tool(self, name: str | None = None, title: str | None = None, description: str | None = None,
             annotations: ToolAnnotations | None = None, icons: list[Icon] | None = None,
             meta: dict[str, Any] | None = None,
             structured_output: bool | None = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
            tool = name or fn.__name__
            annotate(fn, tool)
            params = tuple(p for p, hint in fn.__annotations__.items() if p != "return" and not _is_context(hint))
            text = inspect.cleandoc(description or fn.__doc__ or "")
            if NOTES.get(tool):
                text = f"{text}\n\n{NOTES[tool]}"

            def hinted(out: Any) -> Any:
                if isinstance(out, dict) and out.get("truncated") is True and "json_prefix" in out:
                    out = {**out, "how_to_narrow": narrow_hint(tool, params)}
                return compact(out)

            async def awaited(*a: Any, **kw: Any) -> Any:
                return hinted(await fn(*a, **kw))

            def called(*a: Any, **kw: Any) -> Any:
                return hinted(fn(*a, **kw))

            # The wrapper is the same kind of function as the tool: the SDK awaits a coroutine function
            # and calls any other, so a plain wrapper round an `async def` would hand back a coroutine.
            run = functools.wraps(fn)(awaited if inspect.iscoroutinefunction(fn) else called)

            # What the SDK reads to build the schema, said outright: `wraps` copies these differently
            # from one Python version to the next.
            run.__annotations__ = fn.__annotations__
            run.__signature__ = inspect.signature(fn)
            super(Server, self).tool(name=name, title=title, description=text, annotations=annotations, icons=icons,
                                     meta=meta, structured_output=structured_output)(run)
            return fn
        return decorate


# ------------------------------------------------------------------- lint
PIPE_GROUP = re.compile(r"(?<![\w/-])([A-Za-z0-9_.-]+(?:\|[A-Za-z0-9_.-]+)+)")


def lint(tools: list[Any]) -> list[str]:
    """Findings over the published tools (each with .name, .description and .input_schema): empty when clean."""
    out: list[str] = []
    by_name = {t.name: t for t in tools}
    for t in tools:
        desc = t.description or ""
        schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}
        props = schema.get("properties") or {}
        if len(desc) < DESCRIPTION_FLOOR:
            out.append(f"{t.name}: its description is {len(desc)} characters (under {DESCRIPTION_FLOOR}): say what it returns")
        for p, spec in props.items():
            if len(str(spec.get("description") or "")) < PARAM_FLOOR:
                out.append(f"{t.name}.{p}: no description in the schema: add it to aci.PARAMS")
            want = ENUMS.get((t.name, p))
            if want and list(spec.get("enum") or []) != list(want):
                out.append(f"{t.name}.{p}: the schema's enum is {spec.get('enum')}, not aci.ENUMS' {list(want)}")
            if not want and (t.name, p) not in OPEN and spec.get("type") == "string" and "enum" not in spec \
                    and PIPE_GROUP.search(str(spec.get("description") or "")):
                out.append(f"{t.name}.{p}: its description lists values with `|`: declare them in aci.ENUMS, "
                           "or name the parameter in aci.OPEN with the reason")
        for p in (PARAMS.get(t.name) or {}):
            if p not in props:
                out.append(f"{t.name}.{p}: documented in aci.PARAMS but not a parameter of the tool")
        for (tool, p), values in ENUMS.items():
            if tool != t.name:
                continue
            for group in PIPE_GROUP.findall(desc):
                members = [m for m in group.split("|") if m]
                if len(set(members) & set(values)) >= 2 and not set(members) <= set(values):
                    out.append(f"{t.name}: its description lists `{group}` for {p}, which is not the set "
                               f"{[v for v in values if v]}")
        for twin in TWINS.get(t.name, ()):
            if twin in by_name and twin not in desc:
                out.append(f"{t.name}: its description does not name {twin}: say which of the two to use (aci.NOTES)")
    for tool in PARAMS:
        if tool not in by_name and tool not in OPTIONAL_TOOLS:
            out.append(f"{tool}: documented in aci.PARAMS but not a tool of this server")
    for name in OFFLINE:
        if name not in by_name:
            out.append(f"{name}: named in aci.OFFLINE but not a tool of this server")
    return out


# Tools a server build may leave out (write tools, scoped tools, page tools): PARAMS documents them all.
OPTIONAL_TOOLS = frozenset({
    "run_op", "cancel_job", "workflow_kill_switch", "switch_apply", "console_run", "console_cancel", "job_dispatch",
    "job_cancel", "work_apply", "pr_queue_apply", "page_attach", "page_snapshot", "page_read", "page_data",
    "page_highlight", "page_navigate", "page_click", "page_fill", "page_press"})


def main() -> int:
    """`cd tools/console && python3 -m mcp_layer.aci`: lint the fullest server this checkout builds, with no
    console running."""
    import anyio
    from mcp_layer import server as srv
    full = srv.build_server(allow_writes=True, fleet_compat=True, scopes=",".join(srv.SCOPES), page=True)
    findings = lint(anyio.run(full.list_tools))
    for line in findings:
        print(line)
    print(f"mcp aci: {len(findings)} finding(s)" if findings else "mcp aci: every tool and parameter is described")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
