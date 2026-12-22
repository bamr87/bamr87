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
There is no query flag to skip it. Reads that need events accept that
correction; derived state uses twindash's last-event rule, not the stored
pending-notification count.

Env:
  AGENTS_OBSERVE_URL     default http://127.0.0.1:4981/api
  AGENTS_OBSERVE_TEXT    0 = metadata only (no prompt/command/result text)
  AGENTS_OBSERVE_DASHBOARD  link base as the Mac browser reaches it
                            (default http://localhost:14981)
"""
from __future__ import annotations

import json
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
MAX_SUMMARY_SESSIONS = 40
CLIP = 300
STALE_AFTER_S = 15 * 60
MT = ZoneInfo("America/Denver")
DEFAULT_URL = "http://127.0.0.1:4981/api"
DEFAULT_DASHBOARD = "http://localhost:14981"
WINDOWS = ("1h", "24h", "7d", "30d")
HOSTS = ("xe", "mac")
STATES = ("needs_you", "working", "waiting", "idle", "ended")
GROUP_BY = ("project", "host", "agent_class", "tool")
INCLUDE = ("summary", "prompts", "tools", "failures", "subagents", "usage")
SESSION_RX = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
WINDOW_RX = re.compile(r"^(\d+)([smhd])$")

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
    return (os.environ.get("AGENTS_OBSERVE_DASHBOARD") or DEFAULT_DASHBOARD).rstrip("/")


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


def session_link(session: dict) -> str:
    slug = urllib.parse.quote(str(session.get("projectSlug") or "_"), safe="")
    sid = urllib.parse.quote(str(session.get("id") or ""), safe="")
    return f"{dashboard_url()}/#/{slug}/{sid}"


def _meta(session: dict) -> dict:
    meta = session.get("metadata") or {}
    return meta if isinstance(meta, dict) else {}


def fold_events(events: list[dict], session: dict, scrubber: Scrubber) -> dict:
    """Fold hook events the way twindash does: last waiting hook, running tools, doing-now."""
    info = {
        "tools": 0, "prompts": 0, "running": 0, "failures": 0, "denials": 0,
        "last_event": "", "doing": "", "newest": 0,
    }
    calls: dict[str, dict] = {}
    rows: list[dict] = []
    host = host_of(session)
    for e in sorted(events, key=lambda ev: (ev.get("timestamp") or 0, ev.get("id") or 0)):
        hook, p = e.get("hookName") or "", e.get("payload") or {}
        if not isinstance(p, dict):
            p = {}
        ts_ms = e.get("timestamp") or 0
        ts = ts_ms / 1000
        info["newest"] = max(info["newest"], ts_ms)
        tool = p.get("tool_name") or ""
        if hook in ("PostToolUse", "PostToolUseFailure"):
            row = calls.pop(p.get("tool_use_id") or "", None)
            failed = hook == "PostToolUseFailure"
            if failed:
                info["failures"] += 1
            if row:
                row.update(
                    status="failed" if failed else "ok",
                    result=redact_text(p.get("error") if failed else outcome(p.get("tool_response")), scrubber),
                    seconds=round(ts - row["ts"], 1),
                )
                info["running"] = max(0, info["running"] - 1)
            continue
        if hook in WAITING or hook in ("Stop", "SessionStart", "UserPromptSubmit", "PreToolUse", "SessionEnd"):
            info["last_event"] = hook
        if hook == "PermissionDenied":
            info["denials"] += 1
        if hook not in SHOWN:
            continue
        word, _lv = SHOWN[hook]
        what = ""
        if hook == "UserPromptSubmit":
            what = redact_text(p.get("prompt"), scrubber)
            info["prompts"] += 1
        elif hook in ("PreToolUse", "PermissionRequest", "PermissionDenied"):
            what = redact_text(given(p.get("tool_input")), scrubber)
        elif hook in ("Notification", "Elicitation"):
            what = redact_text(p.get("message"), scrubber)
        elif hook in ("SubagentStart", "SubagentStop"):
            what = redact_text(p.get("agent_type") or p.get("description") or "", scrubber)
        elif hook in ("Stop", "StopFailure"):
            what = redact_text(p.get("last_assistant_message") or p.get("error") or "", scrubber)
        elif hook == "SessionStart":
            what = " · ".join(x for x in (p.get("source"), p.get("model")) if isinstance(x, str))
        elif hook == "SessionEnd":
            what = redact_text(p.get("reason"), scrubber)
        row = {
            "id": e.get("id"), "ts": ts, "hook": hook, "event": word, "tool": tool,
            "what": what, "status": "", "result": "", "seconds": None, "host": host,
            "agent": e.get("agentId") or "",
        }
        if hook == "PreToolUse":
            row["status"] = "running"
            info["tools"] += 1
            info["running"] += 1
            if p.get("tool_use_id"):
                calls[p["tool_use_id"]] = row
        info["doing"] = f"{tool}: {what}" if tool else (f"{word}: {what}" if what else word)
        rows.append(row)
    info["rows"] = rows
    info["tool_counts"] = Counter(r["tool"] or "?" for r in rows if r["hook"] == "PreToolUse")
    return info


def state_of(session: dict, folded: dict, now: float) -> str:
    """twindash Agents.state, with needs_you for the MCP enum."""
    if session.get("status") == "ended":
        return "ended"
    if folded.get("last_event") in WAITING:
        return "needs_you"
    quiet = now - (session.get("lastActivity") or 0) / 1000
    if folded.get("running") or (quiet < 120 and folded.get("last_event") not in ("Stop", "SessionEnd")):
        return "working"
    return "waiting" if quiet < IDLE_AFTER else "idle"


def _session_events(sid: str, limit: int = 60) -> list[dict]:
    session = fetch(f"/sessions/{urllib.parse.quote(sid, safe='')}")
    n = int((session or {}).get("eventCount") or 0) if isinstance(session, dict) else 0
    offset = max(0, n - limit)
    evs = fetch(f"/sessions/{urllib.parse.quote(sid, safe='')}/events",
                {"limit": limit, "offset": offset})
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
            "sessions": (stats or {}).get("sessions") if isinstance(stats, dict) else len(recent),
            "events": (stats or {}).get("events") if isinstance(stats, dict) else None,
            "sources": sources,
            "stale": stale,
            "url": observe_url(),
        }
        return _stamp(doc, newest)
    return _guard(run)


def _enrich(session: dict, scrubber: Scrubber, now: float) -> dict:
    sid = session["id"]
    events = _session_events(sid, limit=60)
    folded = fold_events(events, session, scrubber)
    st = state_of(session, folded, now)
    meta = _meta(session)
    last = session.get("lastActivity") or 0
    classes = session.get("agentClasses") or []
    return {
        "id": sid,
        "id_short": sid[:8],
        "project": session.get("projectSlug") or session.get("projectName") or "",
        "host": host_of(session),
        "agent_class": classes[0] if classes else "",
        "agent_classes": classes,
        "cwd": _scrubber().text(str(session.get("startCwd") or ""), oneline=True),
        "branch": meta.get("gitBranch") or meta.get("branch") or "",
        "permission_mode": meta.get("permissionMode") or meta.get("permission_mode") or "",
        "state": st,
        "status": session.get("status"),
        "started_at": session.get("startedAt"),
        "last_activity": last,
        "last_activity_age_s": int(now - last / 1000) if last else None,
        "prompts": folded["prompts"],
        "tool_calls": folded["tools"],
        "failures": folded["failures"],
        "pending_notifications": 1 if folded["last_event"] in WAITING else 0,
        "doing": folded["doing"] if text_on() else folded["last_event"],
        "url": session_link(session),
        "_folded": folded,
    }


def sessions(window: str = "24h", project: str = "", host: str = "", agent_class: str = "",
             state: str = "", limit: int = 25) -> dict:
    def run():
        _, window_s = parse_window(window)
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
        for s in raw:
            if project and project not in (s.get("projectSlug"), s.get("projectName"), str(s.get("projectId") or "")):
                continue
            if host and host_of(s) != host:
                continue
            classes = s.get("agentClasses") or []
            if agent_class and agent_class not in classes:
                continue
            row = _enrich(s, scrubber, now)
            if want_state and row["state"] != want_state:
                continue
            row.pop("_folded", None)
            rows.append(row)
        order = {name: i for i, name in enumerate(STATES)}
        rows.sort(key=lambda r: (order.get(r["state"], 9), -(r.get("last_activity") or 0)))
        truncated = len(rows) > limit_n
        rows = rows[:limit_n]
        return _stamp({
            "available": True, "window": window or "24h", "count": len(rows),
            "truncated": truncated, "sessions": rows,
        }, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")


def _usage(sid: str) -> dict:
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
            return {"usage_available": False, "reason": reason}
        return {"usage_available": False, "reason": msg}
    if not isinstance(stats, dict):
        return {"usage_available": False, "reason": "transcript-stats did not return an object"}
    keep = {k: stats[k] for k in stats if k in (
        "inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens",
        "totalTokens", "costUsd", "cost_usd", "models", "turns",
    ) or k.endswith("Tokens") or k.endswith("Cost")}
    keep["usage_available"] = True
    keep["cost_label"] = "API-equivalent (estimate)"
    return keep


def session_detail(session: str, include: str = "summary") -> dict:
    def run():
        wanted = {p.strip() for p in (include or "summary").split(",") if p.strip()} or {"summary"}
        unknown = wanted - set(INCLUDE)
        if unknown:
            raise ObserveError(f"include has unknown parts: {', '.join(sorted(unknown))}")
        row = _resolve_session(session)
        scrubber = _scrubber()
        now = time.time()
        events = fetch(f"/sessions/{urllib.parse.quote(row['id'], safe='')}/events",
                       {"limit": MAX_EVENTS, "offset": max(0, int(row.get("eventCount") or 0) - MAX_EVENTS)})
        events = events if isinstance(events, list) else []
        folded = fold_events(events, row, scrubber)
        header = _enrich(row, scrubber, now)
        header.pop("_folded", None)
        header["state"] = state_of(row, folded, now)
        header["doing"] = folded["doing"] if text_on() else folded["last_event"]
        doc: dict[str, Any] = {"available": True, "session": header}
        if "prompts" in wanted:
            doc["prompts"] = [
                {"id": r["id"], "what": r["what"]} for r in folded["rows"] if r["hook"] == "UserPromptSubmit"
            ]
        if "tools" in wanted:
            doc["tools"] = dict(folded["tool_counts"])
        if "failures" in wanted:
            fails = [r for r in folded["rows"] if r["status"] == "failed" or r["hook"] in (
                "StopFailure", "PermissionDenied")]
            # PostToolUseFailure rows were merged into the PreToolUse row
            fails += [r for r in folded["rows"] if r.get("status") == "failed"]
            seen = set()
            uniq = []
            for r in fails:
                key = r.get("id")
                if key in seen:
                    continue
                seen.add(key)
                uniq.append({k: r[k] for k in ("id", "hook", "tool", "what", "result", "status")})
            doc["failures"] = uniq
        if "subagents" in wanted:
            agents = fetch(f"/sessions/{urllib.parse.quote(row['id'], safe='')}/agents")
            doc["subagents"] = agents if isinstance(agents, list) else []
        if "usage" in wanted:
            doc["usage"] = _usage(row["id"])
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
        event_id = parsed.pop("_event_id", None)
        query: dict[str, Any] = {"limit": limit_n, "offset": offset_n}
        query.update({k: v for k, v in parsed.items() if k == "since"})
        if hook:
            query["hookName"] = hook
        if search:
            query["search"] = search[:200]
        raw = fetch(f"/sessions/{urllib.parse.quote(row['id'], safe='')}/events", query)
        raw = raw if isinstance(raw, list) else []
        if event_id is not None:
            raw = [e for e in raw if int(e.get("id") or 0) > event_id]
        scrubber = _scrubber()
        folded = fold_events(raw, row, scrubber)
        timeline = []
        now = time.time()
        for r in folded["rows"]:
            item = {k: r[k] for k in ("id", "hook", "event", "tool", "what", "status", "result", "seconds", "agent")}
            item["time"] = datetime.fromtimestamp(r["ts"], MT).isoformat(timespec="seconds")
            if item["status"] == "running":
                item["seconds"] = round(max(0.0, now - r["ts"]), 1)
            timeline.append(item)
        newest = folded["newest"] or row.get("lastActivity")
        more = len(raw) >= limit_n
        doc = {
            "available": True, "session": row["id"], "count": len(timeline),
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


def waiting(window: str = "24h") -> dict:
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
        seen = set()
        for s in raw:
            row = _enrich(s, scrubber, now)
            folded = row.pop("_folded")
            last = folded.get("last_event")
            item = {
                "id": row["id"], "id_short": row["id_short"], "project": row["project"],
                "host": row["host"], "state": row["state"],
                "message": folded.get("doing") if text_on() else last,
                "waiting_s": row["last_activity_age_s"],
                "last_event": last, "url": row["url"],
            }
            ended = row["status"] == "ended" or row["state"] == "ended"
            if last in WAITING and not ended:
                waiting_now.append(item)
                seen.add(row["id"])
            elif row["id"] in pending_ids:
                stale.append({**item, "reason": "pending notification flag is set, but the latest event is not waiting"})
                seen.add(row["id"])
        for sid in pending_ids - seen:
            try:
                s = fetch(f"/sessions/{urllib.parse.quote(str(sid), safe='')}")
            except ObserveUpstream:
                continue
            if not isinstance(s, dict):
                continue
            row = _enrich(s, scrubber, now)
            folded = row.pop("_folded")
            stale.append({
                "id": row["id"], "id_short": row["id_short"], "project": row["project"],
                "host": row["host"], "state": row["state"],
                "message": folded.get("doing") if text_on() else folded.get("last_event"),
                "waiting_s": row["last_activity_age_s"],
                "last_event": folded.get("last_event"), "url": row["url"],
                "reason": "pending notification older than the window, or the session is not waiting now",
            })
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


def summary(window: str = "24h", group_by: str = "project") -> dict:
    def run():
        _, window_s = parse_window(window)
        if group_by not in GROUP_BY:
            raise ObserveError(f"group_by must be one of {', '.join(GROUP_BY)}")
        raw = _recent(window_s)[:MAX_SUMMARY_SESSIONS]
        scrubber = _scrubber()
        now = time.time()
        since_ms = int((now - window_s) * 1000)
        hooks: Counter = Counter()
        tools: Counter = Counter()
        groups: dict[str, dict] = {}
        prompts = failures = denials = 0
        missing = 0
        tokens = 0
        newest = _newest_from_sessions(raw)
        sessions_n = 0
        for s in raw:
            sessions_n += 1
            events = fetch(
                f"/sessions/{urllib.parse.quote(s['id'], safe='')}/events",
                {"limit": MAX_EVENTS, "offset": max(0, int(s.get("eventCount") or 0) - MAX_EVENTS)},
            )
            events = [e for e in (events if isinstance(events, list) else [])
                      if (e.get("timestamp") or 0) >= since_ms]
            folded = fold_events(events, s, scrubber)
            newest = max(newest or 0, folded["newest"] or 0) or newest
            prompts += folded["prompts"]
            failures += folded["failures"]
            denials += folded["denials"]
            for e in events:
                hooks[e.get("hookName") or "?"] += 1
            tools.update(folded["tool_counts"])
            usage = _usage(s["id"])
            if not usage.get("usage_available"):
                missing += 1
            else:
                tokens += int(usage.get("totalTokens") or 0) or (
                    int(usage.get("inputTokens") or 0) + int(usage.get("outputTokens") or 0)
                )
            if group_by == "tool":
                keys = list(folded["tool_counts"]) or ["(none)"]
            elif group_by == "host":
                keys = [host_of(s)]
            elif group_by == "agent_class":
                keys = list(s.get("agentClasses") or ["(none)"])
            else:
                keys = [s.get("projectSlug") or s.get("projectName") or "(none)"]
            for key in keys:
                g = groups.setdefault(key, {"sessions": 0, "prompts": 0, "tool_calls": 0,
                                            "failures": 0, "denials": 0, "events": 0})
                g["sessions"] += 1
                g["prompts"] += folded["prompts"]
                g["tool_calls"] += folded["tools"]
                g["failures"] += folded["failures"]
                g["denials"] += folded["denials"]
                g["events"] += len(events)
        coverage = (
            f"token totals omit {missing} session(s) whose transcript was missing or unreadable"
            if missing else "token totals include every session whose transcript-stats answered"
        )
        return _stamp({
            "available": True, "window": window or "24h", "group_by": group_by,
            "sessions": sessions_n, "prompts": prompts, "failures": failures, "denials": denials,
            "events_by_hook": dict(hooks), "tool_calls_by_tool": dict(tools),
            "groups": groups, "tokens": tokens, "transcripts_missing": missing,
            "coverage": coverage, "cost_label": "API-equivalent (estimate)",
        }, newest)
    try:
        return run()
    except ObserveError:
        raise
    except (ConnectionError, ObserveUpstream) as e:
        return unavailable(f"agents-observe unreachable: {e}")
