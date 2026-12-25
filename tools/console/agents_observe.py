"""Read-only agents-observe queries for the Harness Console (HUB-NEW:agents-observe-mcp).

Grok bots and other MCP clients reach agents-observe only through the console:
this module GETs an allowlist of agents-observe routes, folds sessions with
twindash's waiting and state rules, and redacts prompt, command, result and
notification text with the lake Scrubber. Writes, deletes and patches never
leave this process.

Reachability: agents-observe publishes 127.0.0.1:4981. A native console on the
same host can use that URL. The compose console cannot: rootless Podman's
host.docker.internal does not route to a host loopback port (the same limit
OLLAMA_URL already documents). Phase 2 attaches the agents-observe container
to the `fleet` network as `agents-observe` and sets
AGENTS_OBSERVE_URL=http://agents-observe:4981/api, without publishing the
service beyond loopback.

Side effect on v0.9.12: GET /sessions/:id/events lazily corrects stored
session status from the returned event slice (SessionEnd vs stopped_at).
There is no query flag to skip it. A slice without the newest event (a hook
filter, or the first page of a long session) makes it reopen an ended session
and lose its stop time, so this module only ever asks for "everything since a
time" and filters and pages here. Derived state uses the last event that says
something about the turn, not the stored pending-notification count.

Env:
  AGENTS_OBSERVE_URL     default http://127.0.0.1:4981/api
  AGENTS_OBSERVE_TEXT    0 = metadata only (no prompt/command/result text)
  AGENTS_OBSERVE_DASHBOARD  agents-observe's own dashboard as your browser reaches
                            it. Set, each session row also carries observe_url;
                            unset, rows link to the console only.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import core  # sibling: puts dash-gen and tools/twindash on the path once
import observe_links as links

core._dash_gen_on_path()
from fleet_context import Scrubber  # noqa: E402
from twindash.collectors.agents import (  # noqa: E402
    IDLE_AFTER, SHOWN, WAITING, given, line, outcome,
)

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

TIMEOUT_S = 10
MAX_WINDOW_S = 30 * 86400
MAX_SESSIONS = 100
MAX_EVENTS = 200
MAX_PROMPTS = 100            # per-prompt cost rows, so a long session still fits one MCP answer
CLIP = 300
TITLE_CLIP = 80
MAX_COMMITS = 10
FLOW_ROWS = 25
CAUSE_ROWS = 12              # what tool calls failed on, most frequent first
BUCKET_S = {"1h": 120, "24h": 1800, "7d": 4 * 3600, "30d": 86400}      # one cell of an activity lane
STALE_AFTER_S = 15 * 60
LONG_IDLE_S = 12 * 3600       # an ask older than this is stale_pending, not waiting now
ORPHAN_AFTER_S = 3600         # a tool still "running" in a session this quiet lost its outcome
MT = ZoneInfo("America/Denver")
DEFAULT_URL = "http://127.0.0.1:4981/api"
CONSOLE_ROUTE = "/activity/live"   # the console's Agent sessions page; a row opens /activity/live/<session>
HUB = "bamr87"
HUB_CLONES = frozenset({"bamr87-hub"})      # the hub, checked out under another name
COST_LABEL = "API-equivalent (estimate)"
WINDOWS = ("1h", "24h", "7d", "30d")
HOSTS = ("xe", "mac")
STATES = ("needs_you", "working", "waiting", "idle", "ended")
GROUP_BY = ("project", "host", "agent_class", "runtime", "tool", "model", "repo", "branch", "state")
INCLUDE = ("summary", "prompts", "tools", "failures", "subagents", "usage", "compactions", "links")
RUNTIMES = {"claude-code": "Claude Code", "grok-agent-host": "Grok agent-host", "grok-bot": "Grok Bot"}
ACTION_CLIP = 120             # the "now" line on a card: the call's key argument, never its whole input
ACTION_KEYS = ("cmd", "path", "target_file", "file", "name")    # snake_case tools that given() does not know
TODO_TOOLS = frozenset({"TodoWrite", "todo_write", "update_todo_list"})
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
WORKTREE_RX = re.compile(r"/(?:\.fleet/wt|\.claude/worktrees)/([^/]+)")
COMMIT_RX = re.compile(r"^\[[^\]\n]+ ([0-9a-f]{7,40})\] ", re.M)     # git's own "[branch abc1234] subject"
SESSION_RX = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
WINDOW_RX = re.compile(r"^(\d+)([smhd])$")
# Notices that ask for nothing. A type or message not listed here still counts as needs_you.
EDITOR_RX = re.compile(r"\A(?:\s*<(ide_\w+)>.*?</\1>)+\s*", re.S)        # which file is open, what is selected
IDLE_TYPES = frozenset({"idle_prompt"})
INFO_TYPES = frozenset({"task_complete", "auth_success"})
IDLE_RX = re.compile(r"\bwaiting for your (next prompt|input)\b", re.I)
INFO_RX = re.compile(r"\b(re|dis)?connected\.?$|^background task (completed|finished)\b", re.I)

# What a failed call failed on, for the errors a shell or a tool words the same way every time. The rest of a
# shell's error is its command's whole output, which is neither a cause nor safe to repeat.
CAUSES = (
    (re.compile(r"command not found: ([\w.+-]{1,40})"), "command not found: {}"),         # zsh
    (re.compile(r"(?:^|[\s:])([\w.+-]{1,40}): (?:command )?not found\b", re.M), "command not found: {}"),
    (re.compile(r"No module named ['\"]([\w.]{1,60})"), "Python module missing: {}"),
    (re.compile(r"\btimed? ?out\b", re.I), "timed out"),
    (re.compile(r"\bpermission denied\b", re.I), "permission denied"),
    (re.compile(r"No such file or directory|\bENOENT\b|does not exist"), "file or directory not found"),
    (re.compile(r"File has not been read yet"), "edited a file it had not read"),
    (re.compile(r"String to replace not found"), "edit text not found in the file"),
)
UNKNOWN_CAUSE = "command failed, cause not recognised"
EXIT_RX = re.compile(r"^\s*Exit code \d+")

# Path after the /api prefix. Query strings are not part of the match.
ALLOW_GET = (
    re.compile(r"^/health$"),
    re.compile(r"^/projects$"),
    re.compile(r"^/projects/[0-9]+/sessions$"),
    re.compile(r"^/sessions/recent$"),
    re.compile(r"^/sessions/unassigned$"),
    re.compile(r"^/sessions/(?!recent$|unassigned$|bulk-delete$)[^/]+$"),
    re.compile(r"^/sessions/(?!recent$|unassigned$|bulk-delete$)[^/]+/agents$"),
    re.compile(r"^/sessions/(?!recent$|unassigned$|bulk-delete$)[^/]+/events$"),
    re.compile(r"^/sessions/(?!recent$|unassigned$|bulk-delete$)[^/]+/transcript-stats$"),
    re.compile(r"^/agents/[^/]+$"),
    re.compile(r"^/notifications$"),
    re.compile(r"^/db/stats$"),
)
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class ObserveError(Exception):
    """A refused query (bad window, unknown session) — the caller's 422."""


class ObserveUpstream(Exception):
    """agents-observe answered, but not with a usable read (HTTP error)."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


def observe_url() -> str:
    return (os.environ.get("AGENTS_OBSERVE_URL") or DEFAULT_URL).rstrip("/")


def dashboard_url() -> str:
    return (os.environ.get("AGENTS_OBSERVE_DASHBOARD") or "").strip().rstrip("/")


def text_on() -> bool:
    return os.environ.get("AGENTS_OBSERVE_TEXT", "1").strip() not in ("0", "false", "off", "no")


def as_of() -> str:
    return datetime.now(MT).isoformat(timespec="seconds")


def parse_window(window: str | None, default: str = "24h") -> tuple[str, int]:
    raw = (window or default).strip() or default
    m = WINDOW_RX.match(raw)
    if not m:
        raise ObserveError(f"window must look like 1h, 24h, 7d or 30d, not {raw!r}")
    n, unit = int(m.group(1)), m.group(2)
    seconds = n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    if seconds <= 0 or seconds > MAX_WINDOW_S:
        raise ObserveError("window must be at most 30 days")
    return raw, seconds


def _scrubber() -> Scrubber:
    return Scrubber()


def redact_text(value: Any, scrubber: Scrubber | None = None) -> str:
    if not text_on():
        return ""
    s = line(value, CLIP)
    return (scrubber or _scrubber()).text(s, oneline=True)


def allowed_path(path: str) -> bool:
    clean = urllib.parse.unquote(path.split("?", 1)[0])
    if ".." in clean or clean.startswith("//"):
        return False
    return any(rx.match(clean) for rx in ALLOW_GET)


def fetch(path: str, query: dict | None = None, *, method: str = "GET",
          timeout: float = TIMEOUT_S) -> Any:
    """GET one allowlisted agents-observe path. Anything else is refused here."""
    method = method.upper()
    if method != "GET" or method in WRITE_METHODS:
        raise ObserveError(f"agents-observe {method} is refused: this console proxies GET only")
    if not path.startswith("/"):
        path = "/" + path
    if not allowed_path(path):
        raise ObserveError(f"agents-observe path {path} is outside the GET allowlist")
    q = {k: v for k, v in (query or {}).items() if v not in (None, "")}
    url = observe_url() + path + (("?" + urllib.parse.urlencode(q)) if q else "")
    req = urllib.request.Request(url, method="GET")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:400]
        raise ObserveUpstream(f"agents-observe GET {path} -> {e.code}: {body}", e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ConnectionError(str(e.reason) if getattr(e, "reason", None) else str(e)) from None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise ObserveUpstream(f"agents-observe GET {path} did not return JSON") from None


def unavailable(reason: str) -> dict:
    return {
        "available": False,
        "reason": reason,
        "url": observe_url(),
        "as_of": as_of(),
        "newest_event_at": None,
        "newest_event_age_s": None,
    }


def _stamp(doc: dict, newest_ms: int | None) -> dict:
    now = time.time()
    newest_s = (newest_ms / 1000) if newest_ms else None
    doc.setdefault("available", True)
    doc["as_of"] = as_of()
    doc["newest_event_at"] = (
        datetime.fromtimestamp(newest_s, MT).isoformat(timespec="seconds") if newest_s else None
    )
    doc["newest_event_age_s"] = int(now - newest_s) if newest_s else None
    return doc


def host_of(session: dict) -> str:
    path = session.get("transcriptPath") or session.get("startCwd") or ""
    if path.startswith("/Users/"):
        return "mac"
    return "xe"


def agent_class_of(session: dict) -> str:
    """The program that ran the session, as a class. Grok's agent host loads the Claude Code hooks, so the
    store files its sessions as claude-code; their transcript path under ~/.grok/ tells them apart."""
    classes = session.get("agentClasses") or []
    if "/.grok/" in str(session.get("transcriptPath") or ""):
        return "grok-agent-host"
    return str(classes[0]) if classes else ""


def runtime_of(session: dict) -> str:
    """The agent class as a person reads it: Claude Code, Grok agent-host, Grok Bot."""
    cls = agent_class_of(session)
    return RUNTIMES.get(cls, cls)


def worktree_of(session: dict) -> str:
    """The name of the git worktree a session started in, "" for a main checkout."""
    found = WORKTREE_RX.search(str(session.get("startCwd") or ""))
    return found.group(1) if found else ""


def session_link(session: dict) -> str:
    """The console page for a session, as a path on whichever console answered."""
    sid = urllib.parse.quote(str(session.get("id") or ""), safe=":")
    return f"{CONSOLE_ROUTE}/{sid}" if sid else CONSOLE_ROUTE


def dashboard_link(session: dict) -> str:
    """The session in agents-observe's own dashboard, or "" when no base is configured."""
    base = dashboard_url()
    if not base:
        return ""
    slug = urllib.parse.quote(str(session.get("projectSlug") or "_"), safe="")
    sid = urllib.parse.quote(str(session.get("id") or ""), safe="")
    return f"{base}/#/{slug}/{sid}"


def _meta(session: dict) -> dict:
    meta = session.get("metadata") or {}
    return meta if isinstance(meta, dict) else {}


def branch_of(session: dict) -> str:
    meta = _meta(session)
    git = meta.get("git")
    return str((git.get("branch") if isinstance(git, dict) else "")
               or meta.get("gitBranch") or meta.get("branch") or "")


def repo_of(session: dict) -> str:
    """The repo a session worked in, read from its cwd: a worktree counts as its parent, projects/<name>
    as that submodule, any other path inside the hub as the hub. "" for a home or temp directory."""
    cwd = str(session.get("startCwd") or "").rstrip("/")
    if not cwd:
        return str(session.get("projectSlug") or "")
    if "/tmp/" in cwd + "/":
        return ""
    cwd = re.split(r"/\.fleet/wt/|/\.claude/worktrees/", cwd)[0]
    parts = [p for p in cwd.split("/") if p]
    if parts[:1] in (["home"], ["Users"]):
        parts = parts[2:]
    if not parts:
        return ""
    if "projects" in parts[:-1]:
        return parts[parts.index("projects") + 1]
    return HUB if parts[0] == HUB or parts[-1] in HUB_CLONES else parts[-1]


def notice_kind(hook: str, payload: dict) -> str:
    """What a waiting hook means: "ask" (a person must answer), "idle" (its turn is over) or "info"."""
    if hook != "Notification":
        return "ask"
    kind = payload.get("notification_type") or payload.get("notificationType") or ""
    message = line(payload.get("message"), CLIP)
    if kind in IDLE_TYPES or IDLE_RX.search(message):
        return "idle"
    if kind in INFO_TYPES or INFO_RX.search(message):
        return "info"
    return "ask"


def _said(hook: str, p: dict, scrubber: Scrubber) -> str:
    """What one shown event says, redacted and clipped."""
    if hook == "UserPromptSubmit":
        return redact_text(p.get("prompt"), scrubber)
    if hook in ("PreToolUse", "PermissionRequest", "PermissionDenied"):
        return redact_text(given(p.get("tool_input")), scrubber)
    if hook in ("Notification", "Elicitation"):
        return redact_text(p.get("message"), scrubber)
    if hook in ("SubagentStart", "SubagentStop"):
        return redact_text(p.get("agent_type") or p.get("description") or "", scrubber)
    if hook in ("Stop", "StopFailure"):
        return redact_text(p.get("last_assistant_message") or p.get("error") or "", scrubber)
    if hook == "SessionStart":
        return " · ".join(x for x in (p.get("source"), p.get("model")) if isinstance(x, str))
    if hook == "SessionEnd":
        return redact_text(p.get("reason"), scrubber)
    return ""


def _changed(p: dict, files: set[str], commits: list[str]) -> None:
    """Note the file an edit touched, and the commits a `git commit` printed. A quiet commit prints none."""
    asked, said = p.get("tool_input"), p.get("tool_response")
    asked = asked if isinstance(asked, dict) else {}
    if p.get("tool_name") in EDIT_TOOLS:
        path = asked.get("file_path") or asked.get("notebook_path")
        if path:
            files.add(str(path))
    elif p.get("tool_name") == "Bash" and "commit" in str(asked.get("command") or ""):
        out = said.get("stdout") if isinstance(said, dict) else said
        commits.extend(c for c in COMMIT_RX.findall(out if isinstance(out, str) else "") if c not in commits)


def cause_of(error: Any, scrubber: Scrubber) -> str:
    """Why a call failed, short enough to count by: a known cause, or the first line of what the tool said. A
    shell command that failed for no known cause says only that: its code alone names no cause."""
    text = error if isinstance(error, str) else json.dumps(error, default=str) if error else ""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    code = EXIT_RX.match(text)
    # A shell's error holds all its output: only its ends say why it stopped.
    ends = "\n".join(lines[:3] + lines[3:][-3:]) if code else text
    for rx, label in CAUSES:
        if found := rx.search(ends):
            return redact_text(label.format(next((g for g in found.groups() if g), "")), scrubber)
    if code:
        return UNKNOWN_CAUSE
    return line(redact_text(lines[0], scrubber), TITLE_CLIP) if lines else "no reason recorded"


def _action(p: dict, own_words: bool = True) -> str:
    """A tool call as a short action: the argument that says the most, or nothing. Never the input's JSON.

    A shell call often says in its own words what it does, which reads better than the command; own_words=False
    keeps the command, for an ask, where the command is what a person approves.
    """
    ti = p.get("tool_input")
    if own_words and isinstance(ti, dict) and isinstance(ti.get("command"), str) and ti["command"]:
        said = ti.get("description")
        if isinstance(said, str) and said.strip():
            return line(said, ACTION_CLIP)
    if isinstance(ti, str):
        return line(ti, ACTION_CLIP)
    if not isinstance(ti, dict):
        return ""
    if p.get("tool_name") in TODO_TOOLS or isinstance(ti.get("todos"), list):
        todos = _dicts(ti.get("todos"))
        doing = next((t for t in todos if t.get("status") == "in_progress"), {})
        done = sum(1 for t in todos if t.get("status") == "completed")
        what = doing.get("activeForm") or doing.get("content")
        head = f"{done} of {len(todos)} done"
        return line(f"{head} · {what}" if isinstance(what, str) and what else head, ACTION_CLIP)
    picked = given(ti)
    if picked != line(ti):
        return line(picked, ACTION_CLIP)
    return next((line(ti[k], ACTION_CLIP) for k in ACTION_KEYS if isinstance(ti.get(k), str) and ti[k]), "")


def _ask_key(p: dict) -> tuple[str, str]:
    """A permission request carries no tool_use_id, so its answer is matched on the tool and its input."""
    return str(p.get("tool_name") or ""), json.dumps(p.get("tool_input"), sort_keys=True, default=str)


TURN_ENDS = ("Stop", "StopFailure", "SessionStart", "SessionEnd")
TURN_HOOKS = TURN_ENDS + ("UserPromptSubmit", "PreToolUse")


def own_words(prompt: Any) -> str:
    """What the person wrote, on one line: without what an editor put in front of it, and "" for a prompt the
    harness sent, which starts with a tag of its own."""
    words = line(EDITOR_RX.sub("", str(prompt or "")), CLIP)
    return "" if words.startswith("<") else words


def fold_events(events: list[dict], session: dict, scrubber: Scrubber, now: float | None = None) -> dict:
    """Fold hook events the way twindash does: last waiting hook, running tools, doing-now.

    Three differences, each for a false reading the live store showed. An idle or connection notice is
    not an ask, and does not count as activity. An ask ends when its own tool or its own agent goes on,
    not when another agent does. A PreToolUse whose turn ended, or whose session has been quiet for an
    hour, is orphaned: it lost its outcome and is not running. Rows carry their payloads; render() adds
    the redacted text to the ones a caller returns.
    """
    now = time.time() if now is None else now
    info = {
        "tools": 0, "prompts": 0, "failures": 0, "denials": 0, "last_event": "", "doing": "",
        "newest": 0, "active": 0, "asked_at": 0, "asking": "", "model": "", "first_prompt": "",
    }
    sid = session.get("id")
    calls: dict[str, dict] = {}
    rows: list[dict] = []
    agents: set[str] = set()                # the ones that did something; Claude Code's own leave only a stop
    by_agent: dict[str, dict] = {}          # each subagent's first event, stop, calls, failures and last words
    files: set[str] = set()
    commits: list[str] = []
    durations: list[tuple[str, float]] = []
    marks: list[tuple[int, str]] = []       # (ms, the state from here on), for the flow split
    by_tool: dict[str, Counter] = {}
    steps: list[int] = []                   # when each prompt and tool call came, for the activity lanes
    lost: list[tuple[str, str, Any, int]] = []      # (tool, failure or denial, what it said, ms)
    compactions: list[dict] = []            # one per PreCompact, done when its PostCompact came
    ask: dict | None = None                 # the open ask: its agent, its row, and its tool when it named one
    turn_over = main_seen = False           # the main agent's turn; subagents may still run
    host = host_of(session)

    def tally(tool: str, what: str) -> None:
        by_tool.setdefault(tool or "?", Counter())[what] += 1

    def orphan(agent: str | None = None) -> None:
        for r in calls.values():
            if r["status"] == "running" and agent in (None, r["agent"]):
                r["status"] = "orphaned"    # a late outcome still finds it

    for e in sorted(events, key=lambda ev: (ev.get("timestamp") or 0, ev.get("id") or 0)):
        hook, p = e.get("hookName") or "", e.get("payload")
        p = p if isinstance(p, dict) else {}
        ts_ms, agent, tool = e.get("timestamp") or 0, e.get("agentId") or "", p.get("tool_name") or ""
        info["newest"] = max(info["newest"], ts_ms)
        if tool in links.LAUNCHERS and isinstance(said := p.get("tool_response"), dict) and said.get("agentId"):
            agents.add(str(said["agentId"]))
        if agent and agent != sid:
            if hook != "SubagentStop":
                agents.add(agent)
            seen = by_agent.setdefault(agent, {"first": ts_ms, "stopped": None, "tool_calls": 0, "failures": 0,
                                               "said": "", "model": ""})
            if hook == "PreToolUse":
                seen["tool_calls"] += 1
            elif hook == "PostToolUseFailure":
                seen["failures"] += 1
            elif hook == "SubagentStop":
                seen["stopped"] = ts_ms
                seen["said"] = p.get("last_assistant_message") or seen["said"]
                seen["model"] = p["model"] if isinstance(p.get("model"), str) else seen["model"]
        else:
            main_seen = True
            info["model"] = p["model"] if isinstance(p.get("model"), str) else info["model"]
        kind = notice_kind(hook, p) if hook in WAITING else ""
        if kind not in ("idle", "info"):
            info["active"] = max(info["active"], ts_ms)
        if hook in ("PostToolUse", "PostToolUseFailure"):
            row, failed = calls.pop(p.get("tool_use_id") or "", None), hook == "PostToolUseFailure"
            if failed:
                info["failures"] += 1
                tally(tool, "failures")
                lost.append((tool or "?", "failure", p.get("error"), ts_ms))
            else:
                _changed(p, files, commits)
            if isinstance(p.get("duration_ms"), (int, float)):
                durations.append((tool or "?", float(p["duration_ms"])))
            if ask and (ask["key"] == _ask_key(p) if ask["key"] else ask["agent"] == agent):
                ask, info["last_event"] = None, hook        # the person answered
            if not ask:
                marks.append((ts_ms, "working"))
            if row:
                row.update(status="failed" if failed else "ok", seconds=round(ts_ms / 1000 - row["ts"], 1), _post=p)
            continue
        row = {
            "id": e.get("id"), "ts": ts_ms / 1000, "hook": hook, "event": SHOWN.get(hook, ("",))[0], "tool": tool,
            "what": "", "status": "", "result": "", "seconds": None, "host": host, "agent": agent, "_p": p,
        }
        if hook in TURN_HOOKS:
            if hook != "PreToolUse":
                orphan(None if hook == "SessionEnd" else agent)
            if agent in ("", sid):
                turn_over = hook in TURN_ENDS
            if not ask or ask["agent"] == agent or hook == "SessionEnd":
                ask, info["last_event"] = None, hook
                marks.append((ts_ms, "ended" if hook == "SessionEnd" else "idle" if hook in TURN_ENDS else "working"))
        elif kind == "ask":
            ask = ask or {"agent": agent, "ts": ts_ms, "row": row,
                          "key": _ask_key(p) if hook == "PermissionRequest" else None}
            info["last_event"] = hook
            marks.append((ts_ms, "waiting"))
        elif not ask and (kind == "idle" or (hook == "SubagentStop" and turn_over)):
            info["last_event"] = "Idle"
            marks.append((ts_ms, "idle"))
        if hook == "PermissionDenied":
            info["denials"] += 1
            tally(tool, "denials")
            lost.append((tool or "?", "denial", p.get("reason"), ts_ms))
            if ask and ask["key"] == _ask_key(p):       # answered too, with a no
                ask, info["last_event"] = None, hook
                marks.append((ts_ms, "working"))
        if hook in ("PreCompact", "PostCompact"):
            c = next((c for c in reversed(compactions) if c["agent"] == agent and not c["done"]), None)
            if hook == "PreCompact" or c is None:
                c = {"id": e.get("id"), "agent": agent, "started": None, "done": None,
                     "trigger": str(p.get("trigger") or p.get("source") or "")}
                compactions.append(c)
            c["started" if hook == "PreCompact" else "done"] = ts_ms
        if hook not in SHOWN:
            continue
        if hook in ("UserPromptSubmit", "PreToolUse"):
            steps.append(ts_ms)
        if hook == "UserPromptSubmit":
            info["prompts"] += 1
            info["first_prompt"] = info["first_prompt"] or own_words(p.get("prompt"))
        if hook == "PreToolUse":
            row["status"] = "running"
            info["tools"] += 1
            tally(tool, "tool_calls")
            if p.get("tool_use_id"):
                calls[p["tool_use_id"]] = row
        rows.append(row)
    if session.get("status") == "ended" or now - info["active"] / 1000 > ORPHAN_AFTER_S:
        orphan()
    if ask:
        info["asked_at"], info["asking"] = ask["ts"], _doing(ask["row"], scrubber)
    spoke = [r for r in rows if not (r["hook"] == "Notification" and notice_kind("Notification", r["_p"]) == "info")]
    info["doing"] = _doing(spoke[-1], scrubber) if spoke else ""
    info["running"] = sum(1 for r in calls.values() if r["status"] == "running")
    info["orphaned"] = sum(1 for r in calls.values() if r["status"] == "orphaned")
    info.update(rows=rows, by_tool=by_tool, durations=durations, marks=marks, compactions=compactions,
                files=files, commits=commits, by_agent=by_agent, steps=steps, lost=lost,
                # A bridge may never use the session id as an agent id: then one of these is the main agent.
                subagents=len(agents) if main_seen else max(0, len(agents) - 1))
    info["tool_counts"] = Counter({t: c["tool_calls"] for t, c in by_tool.items() if c["tool_calls"]})
    return info


def _doing(row: dict, scrubber: Scrubber) -> str:
    """The card's "now" line: the tool and its key argument, or the event and a clipped line of what it said."""
    if row["tool"]:
        what = redact_text(_action(row["_p"], own_words=row["hook"] != "PermissionRequest"), scrubber)
        return f"{row['tool']}: {what}" if what else row["tool"]
    what = line(_said(row["hook"], row["_p"], scrubber), ACTION_CLIP)
    return f"{row['event']}: {what}" if what else row["event"]


def render(row: dict, scrubber: Scrubber) -> dict:
    """A folded row with its redacted text, and without the payloads it was folded from."""
    post = row.get("_post") or {}
    answer = post.get("error") if row["status"] == "failed" else outcome(post.get("tool_response"))
    return {**{k: v for k, v in row.items() if not k.startswith("_")},
            "what": _said(row["hook"], row["_p"], scrubber), "result": redact_text(answer, scrubber) if post else ""}


def state_of(session: dict, folded: dict, now: float) -> str:
    """twindash Agents.state, with needs_you for the MCP enum and an age limit on an ask."""
    if session.get("status") == "ended" or folded.get("last_event") == "SessionEnd":
        return "ended"
    if folded.get("asked_at"):
        return "needs_you" if now - folded["asked_at"] / 1000 <= LONG_IDLE_S else "idle"
    # Connection notices keep moving lastActivity, so quiet is measured from the last real event.
    quiet = now - (folded.get("active") or (0 if folded.get("newest") else session.get("lastActivity")) or 0) / 1000
    if folded.get("running") or (quiet < 120 and folded.get("last_event") not in ("Stop", "StopFailure", "Idle")):
        return "working"
    return "waiting" if quiet < IDLE_AFTER else "idle"


def state_since(state: str, session: dict, folded: dict) -> int | None:
    """When the state a row shows began, in ms: the open ask, the end, or the first event of the last unbroken run."""
    if state == "ended":
        return session.get("stoppedAt") or folded.get("active") or session.get("lastActivity")
    if folded.get("asked_at"):
        return folded["asked_at"]
    want, since = "working" if state == "working" else "idle", None
    for ts, mark in reversed(folded.get("marks") or []):
        if mark != want:
            break
        since = ts
    return since or folded.get("active") or session.get("lastActivity")


def _buckets(window: str, window_s: int, now: float) -> dict:
    """The cells every activity lane of a window shares. They start on the clock (a 4 h cell at midnight, 4, 8…),
    so a refresh moves no step to another cell; the first and last cell are usually part of one."""
    size = BUCKET_S.get(window) or max(60, window_s // 48)
    zone = datetime.fromtimestamp(now, MT).utcoffset().total_seconds()
    start = int((now - window_s + zone) // size * size - zone)
    return {"start": _when(start * 1000), "start_ms": start * 1000, "bucket_s": size,
            "buckets": math.ceil((now - start) / size)}


def _lane(folded: dict, cells: dict, now: float) -> dict:
    """One session on those cells: prompts and tool calls per cell, and the cells in which an ask was open."""
    first, size, n = cells["start_ms"], cells["bucket_s"] * 1000, cells["buckets"]
    steps = [0] * n
    for ms in folded["steps"]:
        if 0 <= (i := int((ms - first) // size)) < n:
            steps[i] += 1
    asked: set[int] = set()
    marks = folded["marks"]
    for i, (ms, state) in enumerate(marks):
        if state == "waiting":
            end = marks[i + 1][0] if i + 1 < len(marks) else min(now, ms / 1000 + LONG_IDLE_S) * 1000
            asked.update(range(max(0, int((ms - first) // size)), min(n - 1, int(end - first) // size) + 1))
    return {"steps": steps, "asked": sorted(asked)}


def _session_events(sid: str, since_ms: int = 0) -> list[dict]:
    """Every event of a session after since_ms, newest included (the module docstring says why)."""
    evs = fetch(f"/sessions/{urllib.parse.quote(str(sid), safe='')}/events", {"since": max(0, int(since_ms))})
    return evs if isinstance(evs, list) else []


def _recent(window_s: int, limit: int = MAX_SESSIONS) -> list[dict]:
    since_ms = int((time.time() - window_s) * 1000)
    rows = fetch("/sessions/recent", {"limit": max(1, min(limit, MAX_SESSIONS)), "since": since_ms})
    return rows if isinstance(rows, list) else []


def _resolve_session(session: str, window_s: int = MAX_WINDOW_S) -> dict:
    sid = (session or "").strip()
    if not sid or not SESSION_RX.match(sid):
        raise ObserveError("session must be an id or prefix of letters, digits, dot, colon, underscore or hyphen")
    try:
        row = fetch(f"/sessions/{urllib.parse.quote(sid, safe='')}")
        if isinstance(row, dict) and row.get("id"):
            return row
    except ObserveUpstream as e:
        if e.code != 404:
            raise
    matches = [s for s in _recent(window_s) if str(s.get("id") or "").startswith(sid)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ObserveError(f"no agents-observe session matching {sid!r}")
    raise ObserveError(f"session prefix {sid!r} matches {len(matches)} sessions; pass more characters")


def _newest_from_sessions(sessions: list[dict]) -> int | None:
    times = [int(s.get("lastActivity") or 0) for s in sessions]
    return max(times) if times else None


def _guard(fn):
    try:
        return fn()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")
    except Exception as e:  # noqa: BLE001 — degrade to available:false, never a 500 with internals
        return unavailable(f"agents-observe read failed: {type(e).__name__}")


def _first(doc: Any, *keys: str) -> Any:
    """The first of these keys the document has a value for."""
    return next((doc[k] for k in keys if doc.get(k) is not None), None) if isinstance(doc, dict) else None


def status() -> dict:
    def run():
        health = fetch("/health")
        if not isinstance(health, dict):
            return unavailable("agents-observe /health did not return an object")
        projects = fetch("/projects")
        stats = None
        try:
            stats = fetch("/db/stats")
        except ObserveUpstream:
            stats = None
        recent = _recent(MAX_WINDOW_S, limit=MAX_SESSIONS)
        newest = _newest_from_sessions(recent)
        age = int(time.time() - newest / 1000) if newest else None
        stale = bool(age is not None and age > STALE_AFTER_S)
        sources = {"agents_observe": True, "lake": False, "otel": False}
        try:
            import claude_telemetry as ct  # sibling; optional complement
            sources["otel"] = bool(getattr(ct, "PROM", None))
        except Exception:  # noqa: BLE001
            sources["otel"] = False
        lake = os.environ.get("DASH_LAKE_DIR") or str(REPO / ".dash-lake")
        sources["lake"] = Path(lake).exists()
        doc = {
            "available": True,
            "ok": bool(health.get("ok")),
            "version": health.get("version"),
            "transcript_stats_enabled": health.get("transcriptStatsEnabled"),
            "projects": len(projects) if isinstance(projects, list) else None,
            "sessions": _first(stats, "sessionCount", "sessions"),
            "events": _first(stats, "eventCount", "events"),
            "sources": sources,
            "stale": stale,
            "url": observe_url(),
        }
        return _stamp(doc, newest)
    return _guard(run)


def _title(session: dict, folded: dict, scrubber: Scrubber) -> str:
    """The first prompt, or repo@branch when there is none or text is off."""
    prompt = line(redact_text(folded.get("first_prompt"), scrubber), TITLE_CLIP)
    where = "@".join(x for x in (repo_of(session), branch_of(session)) if x)
    return prompt or where or _slug(session) or str(session.get("id") or "")[:8]


def _slug(session: dict) -> str:
    """The store's name for a session. tools/observe_enrich.py and people put words of a prompt in it, so with
    text off only a name the hook made, `<branch>:<id>:claude`, is passed on."""
    slug = str(session.get("slug") or "")
    return slug if text_on() or re.search(r":[0-9a-f]{8}(:\w+)?$", slug) else ""


def _enrich(session: dict, scrubber: Scrubber, now: float, events: list[dict] | None = None) -> dict:
    sid = session["id"]
    folded = fold_events(_session_events(sid) if events is None else events, session, scrubber, now)
    meta = _meta(session)
    last = session.get("lastActivity") or 0
    started = session.get("startedAt") or 0
    classes = session.get("agentClasses") or []
    state = state_of(session, folded, now)
    since = state_since(state, session, folded)
    row = {
        "id": sid,
        "id_short": sid[:8],
        "slug": _slug(session),
        "title": _title(session, folded, scrubber),
        "project": session.get("projectSlug") or session.get("projectName") or "",
        "repo": repo_of(session),
        "host": host_of(session),
        "agent_class": agent_class_of(session),
        "agent_classes": classes,           # as the store files them: the hooks that sent the events
        "runtime": runtime_of(session),
        "cwd": scrubber.text(str(session.get("startCwd") or ""), oneline=True),
        "branch": branch_of(session),
        "worktree": scrubber.text(worktree_of(session), oneline=True),
        "model": folded["model"],
        "permission_mode": meta.get("permissionMode") or meta.get("permission_mode") or "",
        "state": state,
        "time_in_state_s": max(0, int(now - since / 1000)) if since else None,
        "status": session.get("status"),
        "started_at": session.get("startedAt"),
        "last_activity": last,
        "last_activity_age_s": int(now - last / 1000) if last else None,
        "duration_s": int((last - started) / 1000) if last and started and last >= started else None,
        "prompts": folded["prompts"],
        "tool_calls": folded["tools"],
        "failures": folded["failures"],
        "denials": folded["denials"],
        "files_edited": len(folded["files"]) or None,       # null, not 0: a shell can edit without an edit tool
        "commits": folded["commits"][-MAX_COMMITS:] or None,
        "subagent_count": folded["subagents"],
        "compactions": sum(1 for c in folded["compactions"] if c["done"]),
        "pending_notifications": 1 if folded["asked_at"] else 0,
        "doing": folded["doing"] if text_on() else folded["last_event"],
        "url": session_link(session),
        "_folded": folded,
    }
    if dashboard_link(session):
        row["observe_url"] = dashboard_link(session)
    return row


def _with_usage(row: dict, usage: dict) -> dict:
    """Put a session's transcript totals on its row: null, never 0, when the transcript is unreadable."""
    ok = bool(usage.get("usage_available"))
    row["usage_available"] = ok
    row["tokens"] = usage["total_tokens"] if ok else None
    row["cost_usd"] = usage["cost_usd"] if ok else None
    if ok:
        row.update({k: usage[k] for k in ("input_tokens", "output_tokens", "cache_hit_rate")})
        row["models"] = [m["model"] for m in usage["models"] if m["model"]]
        row["model"] = _main_model(usage) or row["model"]
        row["transcript_prompts"] = usage["user_prompts"]
    else:
        row["usage_reason"] = usage.get("reason")
    return row


def sessions(window: str = "24h", project: str = "", host: str = "", agent_class: str = "",
             state: str = "", limit: int = 25, timeline: bool = False) -> dict:
    def run():
        name, window_s = parse_window(window)
        if host and host not in HOSTS:
            raise ObserveError(f"host must be xe or mac, not {host!r}")
        want_state = (state or "").replace(" ", "_")
        if want_state == "needs_you" or state == "needs you":
            want_state = "needs_you"
        if want_state and want_state not in STATES:
            raise ObserveError(f"state must be one of {', '.join(STATES)}")
        limit_n = max(1, min(int(limit), MAX_SESSIONS))
        raw = _recent(window_s)
        scrubber = _scrubber()
        now = time.time()
        rows = []
        newest = _newest_from_sessions(raw)
        cells = _buckets(name, window_s, now)
        for s in raw:
            if project and project not in (s.get("projectSlug"), s.get("projectName"), str(s.get("projectId") or "")):
                continue
            if host and host_of(s) != host:
                continue
            if agent_class and agent_class not in (agent_class_of(s), *(s.get("agentClasses") or [])):
                continue
            row = _enrich(s, scrubber, now)
            if want_state and row["state"] != want_state:
                continue
            folded = row.pop("_folded")
            rows.append({**row, "lane": _lane(folded, cells, now)} if timeline else row)
        order = {name: i for i, name in enumerate(STATES)}
        rows.sort(key=lambda r: (order.get(r["state"], 9), -(r.get("last_activity") or 0)))
        truncated = len(rows) > limit_n
        rows = [_with_usage(r, _usage(r["id"])) for r in rows[:limit_n]]
        return _stamp({
            "available": True, "window": window or "24h", "count": len(rows),
            "truncated": truncated, "cost_label": COST_LABEL, "sessions": rows,
            **({"timeline": cells} if timeline else {}),
        }, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")


def _transcript(sid: str) -> tuple[dict, str]:
    """A session's transcript-stats, or {} and the reason it cannot be read."""
    try:
        stats = fetch(f"/sessions/{urllib.parse.quote(sid, safe='')}/transcript-stats")
    except ObserveUpstream as e:
        msg = str(e)
        if e.code == 404 or "file_not_found" in msg or "no_transcript" in msg:
            reason = "transcript file not found"
            if "disabled" in msg:
                reason = "transcript stats disabled"
            elif "no_transcript" in msg:
                reason = "no transcript path for session"
            return {}, reason
        return {}, msg
    if not isinstance(stats, dict):
        return {}, "transcript-stats did not return an object"
    if not isinstance(stats.get("summary"), dict):
        return {}, "transcript-stats had no summary"
    return stats, ""


def _usage(sid: str) -> dict:
    return _totals(*_transcript(sid))


def _totals(stats: dict, reason: str) -> dict:
    if reason:
        return {"usage_available": False, "reason": reason,
                **dict.fromkeys(("input_tokens", "output_tokens", "total_tokens", "cost_usd"))}
    total = stats["summary"]
    tokens_in, tokens_out = _int(total.get("inputTotal")), _int(total.get("outputTotal"))
    models = [m for m in stats.get("byModel") or [] if isinstance(m, dict)]
    return {
        "usage_available": True,
        "input_tokens": tokens_in,              # cache reads and writes included, as agents-observe counts it
        "output_tokens": tokens_out,
        "total_tokens": tokens_in + tokens_out,
        "cache_hit_rate": total.get("cacheHitRate"),
        "cost_usd": _usd(total.get("costTotalCents")),
        "duration_s": _secs(total.get("durationMs")),
        "tool_calls": total.get("toolCalls"),
        "user_prompts": total.get("userPrompts"),
        "models": [{
            "model": str(m.get("model") or ""), "calls": _int(m.get("calls")),
            "input_tokens": _int(m.get("inputTokens")), "output_tokens": _int(m.get("outputTokens")),
            "cache_read_tokens": _int(m.get("cacheReadTokens")), "cost_usd": _usd(m.get("costCents")),
        } for m in models],
        "cost_label": COST_LABEL,
    }


def _int(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) else 0


def _count(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) else None


def _secs(ms: Any) -> int | None:
    return round(ms / 1000) if isinstance(ms, (int, float)) else None


def _usd(cents: Any) -> float | None:
    """Dollars, or null: v0.9.12 sends null for a model without a price or a subagent it cannot read, not $0."""
    return round(cents / 100, 4) if isinstance(cents, (int, float)) else None


def _when(ms: Any) -> str | None:
    return datetime.fromtimestamp(ms / 1000, MT).isoformat(timespec="seconds") if ms else None


def _spend(row: dict) -> dict:
    """The tokens, cost, time and tool calls of one prompts[] or subagents[] row; null where it has none."""
    writes = [n for n in (_count(row.get(k)) for k in ("cacheCreate5mTokens", "cacheCreate1hTokens")) if n is not None]
    return {
        "input_tokens": _count(row.get("inputTokens")), "output_tokens": _count(row.get("outputTokens")),
        "cache_read_tokens": _count(row.get("cacheReadTokens")), "cache_write_tokens": sum(writes) if writes else None,
        "cost_usd": _usd(row.get("costCents")), "duration_s": _secs(row.get("durationMs")),
        "tool_calls": _count(row.get("toolCount")),
    }


def _dicts(value: Any) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _prompt_costs(stats: dict, scrubber: Scrubber) -> dict:
    """What each prompt spent, oldest first, the newest MAX_PROMPTS of them.

    v0.9.12 already counts the subagents a prompt started in its tokens and cost, but not in its tool calls.
    """
    prompts = _dicts(stats.get("prompts"))

    def asked(text: Any) -> str:
        """The person's own words, without what an editor put in front of them; the tag stays when there are none."""
        return EDITOR_RX.sub("", str(text or "")) or str(text or "")

    return {"prompts_omitted": max(0, len(prompts) - MAX_PROMPTS), "prompts": [{
        "prompt_id": str(p.get("promptId") or ""), "time": _when(p.get("timestamp")),
        "text": line(redact_text(asked(p.get("text")), scrubber), TITLE_CLIP),
        **_spend(p), "models": [str(m) for m in p.get("models") or []],
    } for p in prompts[-MAX_PROMPTS:]]}


def _subagents(sid: str, agents: Any, stats: dict, scrubber: Scrubber, by_agent: dict | None = None) -> list[dict]:
    """The agents the store lists, each with its transcript row when the ids match, and what its events say.

    A subagent only the transcript knows (it ran before the hooks were installed) follows with stored: false.
    Start, end, failures and the last message come from the subagent's own events; without them they are null.
    """
    by_agent = by_agent or {}
    stored = {str(a["id"]): a for a in _dicts(agents) if a.get("id")}
    spent = {str(s["agentId"]): s for s in _dicts(stats.get("subagents")) if s.get("agentId")}
    rows = []
    for aid in [*stored, *(i for i in spent if i not in stored)]:
        a, s, ev = stored.get(aid, {}), spent.get(aid, {}), by_agent.get(aid)
        read = bool(s.get("requests"))      # no model call read: its zeros are not a measurement
        spend = _spend(s if read else {})
        if ev:
            spend["tool_calls"] = spend["tool_calls"] if spend["tool_calls"] is not None else ev["tool_calls"]
            if spend["duration_s"] is None and ev["stopped"]:
                spend["duration_s"] = round((ev["stopped"] - ev["first"]) / 1000, 1)
        rows.append({
            "id": aid, "main": aid == sid, "stored": aid in stored,
            "name": redact_text(a.get("name"), scrubber) or None,
            "description": redact_text(a.get("description") or s.get("description"), scrubber) or None,
            "agent_type": scrubber.text(str(a.get("agentType") or s.get("agentType") or ""), oneline=True) or None,
            "agent_class": a.get("agentClass"), "model": s.get("model") or (ev or {}).get("model") or None,
            "usage_available": read, **spend,
            "started_at": _when(ev["first"]) if ev else None, "ended_at": _when(ev["stopped"]) if ev else None,
            "failures": ev["failures"] if ev else None,
            "last_message": redact_text((ev or {}).get("said"), scrubber) or None,
        })
    return rows


def _delegation(rows: list[dict], stats: dict, usage: dict) -> dict:
    """The part of a session's cost its subagents took; null when any part of it is unknown."""
    ids = {str(s.get("agentId")) for s in _dicts(stats.get("subagents"))}
    costs = [r["cost_usd"] for r in rows if r["id"] in ids]
    known = usage["usage_available"] and None not in costs
    cost, total = round(sum(costs), 4) if known else None, usage["cost_usd"]
    return {"subagents": len(costs) if usage["usage_available"] else None, "cost_usd": cost,
            "share_of_cost": round(cost / total, 3) if known and total else None}


def _main_model(usage: dict) -> str:
    """The model that cost the most in this session."""
    models = usage.get("models") or []
    return max(models, key=lambda m: (m["cost_usd"] or 0, m["output_tokens"]))["model"] if models else ""


def session_detail(session: str, include: str = "summary") -> dict:
    def run():
        wanted = {p.strip() for p in (include or "summary").split(",") if p.strip()} or {"summary"}
        unknown = wanted - set(INCLUDE)
        if unknown:
            raise ObserveError(f"include has unknown parts: {', '.join(sorted(unknown))}")
        row = _resolve_session(session)
        scrubber = _scrubber()
        events = _session_events(row["id"])
        header = _enrich(row, scrubber, time.time(), events)
        folded = header.pop("_folded")
        stats, reason = _transcript(row["id"])
        usage = _totals(stats, reason)
        doc: dict[str, Any] = {"available": True, "session": _with_usage(header, usage)}
        if "prompts" in wanted:
            doc["prompts"] = [
                {"id": r["id"], "what": render(r, scrubber)["what"]}
                for r in folded["rows"] if r["hook"] == "UserPromptSubmit"
            ][-MAX_EVENTS:]
        if "tools" in wanted:
            doc["tools"] = dict(folded["tool_counts"])
        if "failures" in wanted:
            fails = [r for r in folded["rows"]
                     if r["status"] == "failed" or r["hook"] in ("StopFailure", "PermissionDenied")][-MAX_EVENTS:]
            doc["failures"] = [{**{k: r[k] for k in ("id", "hook", "tool", "what", "result", "status")},
                                "action": redact_text(_action(f["_p"]), scrubber), "cause": _cause_in(f, scrubber)}
                               for f, r in ((f, render(f, scrubber)) for f in fails)]
        if "subagents" in wanted:
            agents = fetch(f"/sessions/{urllib.parse.quote(row['id'], safe='')}/agents")
            rows = _subagents(row["id"], agents, stats, scrubber, folded["by_agent"])
            doc["delegation"] = _delegation(rows, stats, usage)
            doc["subagents"] = links.lineage(
                rows, links.parents_of(events, stats), own_tools=folded["tools"] - sum(a["tool_calls"] for a in folded["by_agent"].values()),
                whole={"tool_calls": folded["tools"], "cost_usd": usage["cost_usd"], "delegated_usd": doc["delegation"]["cost_usd"]})
        if "usage" in wanted:
            doc["usage"] = {**usage, **(_prompt_costs(stats, scrubber) if stats else {"prompts": None})}
        if "compactions" in wanted:
            doc["compactions"] = [{"id": c["id"], "trigger": c["trigger"], "started_at": _when(c["started"]),
                                   "finished_at": _when(c["done"])} for c in folded["compactions"]][-MAX_EVENTS:]
        if "links" in wanted:
            doc["links"] = {**links.refs_of(events), "traces": links.traces_of(row["id"]),
                            "run": links.run_of(row["id"], lambda v: redact_text(v, scrubber))}
        newest = folded["newest"] or row.get("lastActivity")
        return _stamp(doc, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")


def _parse_since(since: str | None) -> dict:
    if not since:
        return {}
    raw = since.strip()
    if raw.isdigit():
        n = int(raw)
        # agents-observe `since` is a timestamp in ms; a small integer is an event id, filtered later
        if n > 10**11:
            return {"since": n, "_event_id": None}
        if n > 10**9:
            return {"since": n * 1000, "_event_id": None}
        return {"_event_id": n}
    m = WINDOW_RX.match(raw)
    if m:
        _, seconds = parse_window(raw)
        return {"since": int((time.time() - seconds) * 1000)}
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return {"since": int(dt.timestamp() * 1000)}
    except ValueError:
        raise ObserveError("since must be an event id, unix time, ISO time, or a duration like 1h") from None


def events(session: str, since: str = "", hook: str = "", search: str = "",
           limit: int = 50, offset: int = 0) -> dict:
    def run():
        row = _resolve_session(session)
        limit_n = max(1, min(int(limit), MAX_EVENTS))
        offset_n = max(0, int(offset))
        parsed = _parse_since(since)
        since_ms, event_id = parsed.get("since") or 0, parsed.get("_event_id") or 0
        term = search[:200].lower()
        now = time.time()
        # Folded over the whole session, so a tool on this page has its outcome even when that is on the next.
        whole = _session_events(row["id"])
        picked = [e for e in whole
                  if (e.get("timestamp") or 0) > since_ms and int(e.get("id") or 0) > event_id
                  and (not hook or e.get("hookName") == hook)
                  and (not term or term in json.dumps(e.get("payload"), ensure_ascii=False).lower())]
        page = {e.get("id") for e in picked[offset_n:offset_n + limit_n]}
        scrubber = _scrubber()
        folded = fold_events(whole, row, scrubber, now)
        timeline = []
        for r in (render(f, scrubber) for f in folded["rows"] if f["id"] in page):
            item = {k: r[k] for k in ("id", "hook", "event", "tool", "what", "status", "result", "seconds", "agent")}
            item["time"] = datetime.fromtimestamp(r["ts"], MT).isoformat(timespec="seconds")
            if item["status"] == "running":
                item["seconds"] = round(max(0.0, now - r["ts"]), 1)
            timeline.append(item)
        newest = folded["newest"] or row.get("lastActivity")
        more = len(picked) > offset_n + limit_n
        doc = {
            "available": True, "session": row["id"], "count": len(timeline), "matched": len(picked),
            "events": timeline, "limit": limit_n, "offset": offset_n,
            "how_to_narrow": "narrow with hook, search, since, a smaller limit, or offset for the next page",
        }
        if more:
            doc["next_offset"] = offset_n + limit_n
        return _stamp(doc, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")


def _ask_item(row: dict, folded: dict, now: float) -> dict:
    """A session as the waiting lists show it, aged from the ask itself when there is one."""
    asked = folded["asked_at"]
    return {
        **{k: row[k] for k in ("id", "id_short", "title", "project", "repo", "branch", "host", "state")},
        "message": (folded["asking"] or folded["doing"]) if text_on() else folded["last_event"],
        "waiting_s": int(now - asked / 1000) if asked else row["last_activity_age_s"],
        "last_event": folded["last_event"], "url": row["url"],
    }


def waiting(window: str = "24h", read: dict[str, list[dict]] | None = None) -> dict:
    """`read` is the whole event list of sessions a caller has already fetched, by id."""
    def run():
        _, window_s = parse_window(window)
        raw = _recent(window_s)
        notes = []
        try:
            notes = fetch("/notifications")
        except ObserveUpstream:
            notes = []
        pending_ids = {n.get("sessionId") for n in notes if isinstance(n, dict)} if isinstance(notes, list) else set()
        scrubber = _scrubber()
        now = time.time()
        waiting_now, stale = [], []
        newest = _newest_from_sessions(raw)
        in_window = {s["id"] for s in raw}
        older = []
        for sid in pending_ids - in_window:
            try:
                s = fetch(f"/sessions/{urllib.parse.quote(str(sid), safe='')}")
            except ObserveUpstream:
                continue
            if isinstance(s, dict) and s.get("id"):
                older.append(s)
        for s in raw + older:
            row = _enrich(s, scrubber, now, (read or {}).get(s["id"]))
            folded = row.pop("_folded")
            if row["state"] == "needs_you" and s["id"] in in_window:
                waiting_now.append(_ask_item(row, folded, now))
            elif s["id"] not in in_window:
                stale.append({**_ask_item(row, folded, now), "reason": "pending notification older than the window"})
            elif folded["asked_at"] and row["state"] != "ended":
                stale.append({**_ask_item(row, folded, now),
                              "reason": f"asked more than {LONG_IDLE_S // 3600} h ago, and nothing has happened since"})
            elif s["id"] in pending_ids:
                stale.append({**_ask_item(row, folded, now),
                              "reason": "pending notification flag is set, but the latest event asks for nothing"})
        waiting_now.sort(key=lambda r: -(r.get("waiting_s") or 0))
        return _stamp({
            "available": True, "window": window or "24h",
            "waiting": waiting_now, "stale_pending": stale,
            "count": len(waiting_now), "stale_count": len(stale),
        }, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")


def _group_key(group_by: str, session: dict, folded: dict, usage: dict, now: float) -> str:
    """The one group a session's counts go to, so that every column adds up to the total."""
    return {
        "host": lambda: host_of(session),
        "agent_class": lambda: agent_class_of(session),
        "runtime": lambda: runtime_of(session),
        "model": lambda: _main_model(usage) or folded["model"],
        "repo": lambda: repo_of(session),
        "branch": lambda: branch_of(session),
        "state": lambda: state_of(session, folded, now),
    }.get(group_by, lambda: session.get("projectSlug") or session.get("projectName"))() or "(none)"


def _cause_in(row: dict, scrubber: Scrubber) -> str:
    """The cause of one failed or refused row; nothing when text is off, or when the row's own `result` says more."""
    said = row["_p"].get("reason") or row["_p"].get("error") if row["hook"] != "PreToolUse" else (row.get("_post") or {}).get("error")
    cause = cause_of(said, scrubber) if text_on() else ""
    return "" if cause == UNKNOWN_CAUSE else cause


def _causes(lost: list[tuple[dict, tuple]], scrubber: Scrubber) -> list[dict]:
    """What calls failed on or were refused for, most frequent first, with the last session each happened in."""
    seen: dict[tuple, dict] = {}
    for session, (tool, kind, said, ms) in sorted(lost, key=lambda x: x[1][3]):
        cause = cause_of(said, scrubber) if text_on() else ""
        c = seen.setdefault((tool, kind, cause), {"tool": tool, "kind": kind, "cause": cause, "count": 0, "in": set()})
        c["count"] += 1
        c["in"].add(session["id"])
        c.update(last_at=_when(ms), last_session=session["id"][:8], url=session_link(session))
    rows = sorted(seen.values(), key=lambda c: (-c["count"], -len(c["in"]), c["tool"], c["cause"]))
    return [{**{k: v for k, v in c.items() if k != "in"}, "sessions": len(c["in"])} for c in rows[:CAUSE_ROWS]]


def summary(window: str = "24h", group_by: str = "project", timeline: bool = False) -> dict:
    def run():
        name, window_s = parse_window(window)
        if group_by not in GROUP_BY:
            raise ObserveError(f"group_by must be one of {', '.join(GROUP_BY)}")
        raw = _recent(window_s)
        scrubber = _scrubber()
        now = time.time()
        since_ms = int((now - window_s) * 1000)
        hooks: Counter = Counter()
        tools: Counter = Counter()
        groups: dict[str, Counter] = {}
        counts = ("sessions", "prompts", "tool_calls", "failures", "denials")
        spend = ("tokens", "cost_usd", "transcripts_read", "transcripts_missing")
        columns = (("sessions", "tool_calls", "failures", "denials") if group_by == "tool"
                   else (*counts, "working", "events", *spend))
        total: Counter = Counter()
        unpriced = 0
        cells = _buckets(name, window_s, now)
        lanes: dict[str, list[int]] = {}
        lengths: dict[str, list[float]] = {}
        lost: list[tuple[dict, tuple]] = []
        by_tool: dict[str, Counter] = {}
        days: dict[str, dict] = {}
        handed: list[dict] = []         # the sessions that started subagents
        by_model = group_by in ("model", "tool")        # a day's cost splits by prompt then, not by session
        newest = _newest_from_sessions(raw)

        def group(key: str) -> Counter:
            return groups.setdefault(key, Counter())

        for s in raw:
            events = _session_events(s["id"], since_ms)
            folded = fold_events(events, s, scrubber, now)
            newest = max(newest or 0, folded["newest"] or 0) or newest
            hooks.update(e.get("hookName") or "?" for e in events)
            tools.update(folded["tool_counts"])
            stats, reason = _transcript(s["id"])
            usage = _totals(stats, reason)
            ok = usage["usage_available"]
            row = {"sessions": 1, "prompts": folded["prompts"], "tool_calls": folded["tools"],
                   "failures": folded["failures"], "denials": folded["denials"], "events": len(events),
                   "transcripts_read": int(ok), "transcripts_missing": int(not ok)}
            unpriced += ok and usage["cost_usd"] is None
            lost += [(s, x) for x in folded["lost"]]
            for tool, n in folded["by_tool"].items():
                by_tool.setdefault(tool, Counter()).update(n)
            row["working"] = int(state_of(s, folded, now) == "working")
            ran = ((s.get("lastActivity") or 0) - (s.get("startedAt") or 0)) / 1000
            spent = {"tokens": usage["total_tokens"], "cost_usd": usage["cost_usd"] or 0} if ok else {}
            total.update({**row, **spent})
            key = "" if group_by == "tool" else _group_key(group_by, s, folded, usage, now)
            links.add_days(days, stats, since_ms, MT, lambda p, k=key: links.prompt_model(p) if by_model else k)
            part = _delegation(_subagents(s["id"], [], stats, scrubber), stats, usage)
            if part["subagents"]:
                handed.append({"id": s["id"], **part, "session_cost_usd": usage["cost_usd"]})
            if group_by == "tool":
                for tool, n in folded["by_tool"].items():
                    group(tool).update({"sessions": 1, **n})
                continue
            group(key).update(row)
            if s.get("startedAt") and ran >= 0:
                lengths.setdefault(key, []).append(ran)
            lanes[key] = [a + b for a, b in zip(lanes.get(key) or [0] * cells["buckets"],
                                                _lane(folded, cells, now)["steps"])]
            if group_by == "model" and ok and usage["models"]:
                for m in usage["models"]:       # each model gets what it spent, whichever model leads the session
                    group(m["model"] or "(none)").update(
                        {"tokens": m["input_tokens"] + m["output_tokens"], "cost_usd": m["cost_usd"] or 0})
            else:
                group(key).update(spent)
        missing = total["transcripts_missing"]
        coverage = (
            "tokens and cost cover the whole transcript of each session active in the window; "
            + (f"they omit {missing} session(s) whose transcript was missing or unreadable" if missing
               else "every session's transcript was read")
            + (f"; cost omits {unpriced} session(s) that agents-observe could not price in full" if unpriced else "")
        )
        rows: dict[str, dict] = {k: {c: round(g[c], 2) for c in columns} for k, g in groups.items()}
        for key, ran in lengths.items():
            rows[key]["median_duration_s"] = _pct(ran, .5)
        if timeline:
            for key, steps in lanes.items():
                rows[key]["steps"] = steps
        fan = links.fanout(handed, total["cost_usd"])
        for r in fan["top"]:
            s = next(x for x in raw if x["id"] == r["id"])
            whole = fold_events(_session_events(s["id"]), s, scrubber, now)
            r.update(id_short=s["id"][:8], title=_title(s, whole, scrubber), repo=repo_of(s), url=session_link(s))
        return _stamp({
            "available": True, "window": window or "24h", "group_by": group_by,
            **{k: total[k] for k in (*counts, "working")}, "sessions_truncated": len(raw) >= MAX_SESSIONS,
            "events_by_hook": dict(hooks), "tool_calls_by_tool": dict(tools),
            **{f"{what}_by_tool": {t: n[what] for t, n in by_tool.items() if n[what]} for what in ("failures", "denials")},
            "causes": _causes(lost, scrubber),
            "groups": rows, **({"timeline": cells} if timeline else {}),
            "days": links.day_rows(days), "days_split_by": "model" if by_model else group_by, "delegation": fan,
            **{k: round(total[k], 2) for k in spend},
            "coverage": coverage, "cost_label": COST_LABEL,
        }, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")


def _pct(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    ranked = sorted(values)
    return ranked[max(0, math.ceil(q * len(ranked)) - 1)] if ranked else None


def _split(session: dict, folded: dict, now: float) -> tuple[Counter, list[float]]:
    """Seconds a session spent working, waiting on a person and idle, and how long each wait was.

    A stretch runs to the next event, and the last one to now, unless the session ended or has been
    quiet past LONG_IDLE_S: then it stops at its last event. "Working" for over ORPHAN_AFTER_S with no
    event at all is a lost outcome, so that stretch is idle.
    """
    end = now
    if session.get("status") == "ended" or now - folded["active"] / 1000 > LONG_IDLE_S:
        end = folded["active"] / 1000
    spans: list[list] = []      # [state, start]; a repeated wait is one wait
    for ms, state in folded["marks"]:
        if not (spans and spans[-1][0] == state == "waiting"):
            spans.append([state, ms / 1000])
    spent: Counter = Counter()
    waits = []
    for i, (state, start) in enumerate(spans):
        seconds = max(0.0, (spans[i + 1][1] if i + 1 < len(spans) else end) - start)
        if state == "waiting":
            waits.append(seconds)
        elif state == "working" and seconds > ORPHAN_AFTER_S:
            state = "idle"
        if state != "ended":
            spent[state] += seconds
    return spent, waits


def flow(window: str = "24h") -> dict:
    """Where session time went, who waits on a person now, and which tools are slow."""
    def run():
        _, window_s = parse_window(window)
        raw = _recent(window_s)
        scrubber = _scrubber()
        now = time.time()
        since_ms = int((now - window_s) * 1000)
        newest = _newest_from_sessions(raw)
        total: Counter = Counter()
        waits: list[float] = []
        tools: dict[str, list[float]] = {}
        rows, orphaned = [], 0
        read = {s["id"]: _session_events(s["id"]) for s in raw}
        for s in raw:
            whole = read[s["id"]]
            folded = fold_events([e for e in whole if (e.get("timestamp") or 0) > since_ms], s, scrubber, now)
            newest = max(newest or 0, folded["newest"] or 0) or newest
            spent, waited = _split(s, folded, now)
            total.update(spent)
            waits += waited
            orphaned += folded["orphaned"]
            for tool, ms in folded["durations"]:
                tools.setdefault(tool, []).append(ms)
            rows.append({
                "id": s["id"], "id_short": s["id"][:8], "title": _title(s, fold_events(whole, s, scrubber, now), scrubber),
                "repo": repo_of(s), "branch": branch_of(s),
                "state": state_of(s, folded, now),
                **{f"{k}_s": int(spent[k]) for k in ("working", "waiting", "idle")}, "url": session_link(s),
            })
        rows.sort(key=lambda r: (-r["waiting_s"], -r["working_s"]))
        clock = sum(total.values())
        slow = [{"tool": t, "calls": len(v), "p50_ms": _pct(v, .5), "p95_ms": _pct(v, .95), "max_ms": max(v),
                 "total_s": round(sum(v) / 1000, 1)}
                for t, v in tools.items()]
        slow.sort(key=lambda r: (-r["p95_ms"], -r["calls"]))
        asks = waiting(window, read)
        return _stamp({
            "available": True, "window": window or "24h", "sessions": len(raw),
            "sessions_truncated": len(raw) >= MAX_SESSIONS,
            "time": {k: {"seconds": int(total[k]), "share": round(total[k] / clock, 3) if clock else None}
                     for k in ("working", "waiting", "idle")},
            "waits": {"count": len(waits), "p50_s": _pct(waits, .5), "p95_s": _pct(waits, .95),
                      "max_s": max(waits, default=None)},
            "needs_amr": asks.get("waiting", []), "needs_amr_count": asks.get("count", 0),
            "slow_tools": slow[:FLOW_ROWS], "orphaned_tool_calls": orphaned,
            "by_session": rows[:FLOW_ROWS], "by_session_truncated": len(rows) > FLOW_ROWS,
            "how_time_is_counted": "session time, so sessions that ran side by side add up; an ended session, or one "
                                   f"quiet for over {LONG_IDLE_S // 3600} h, stops at its last event",
        }, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")
