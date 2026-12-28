#!/usr/bin/env python3
"""agents_observe.py: allowlist, redaction, waiting vs stale pending, missing transcript,
agents-observe down, window cap. A fake agents-observe answers on loopback; no XE.

    python3 tools/console/test_agents_observe.py
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agents_observe as ao  # noqa: E402

GHP = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0" * 2
EMAIL = "someone@example.com"
SID = "656b9c79-aaaa-bbbb-cccc-ddddeeeeffff"        # an open ask
SID2 = "aaaaaaaa-1111-2222-3333-444444444444"       # a Mac session: its transcript is not on this host
BUSY = "bbbbbbbb-1111-2222-3333-444444444444"       # tools, a failure, a denial, a subagent, two models
BOT = "cccccccc-1111-2222-3333-444444444444"        # a bridge that only sends connection notices
IDLE = "dddddddd-1111-2222-3333-444444444444"       # its turn is over and Claude Code said so
OLD = "eeeeeeee-1111-2222-3333-444444444444"        # an ask and a running tool from yesterday
ANSWERED = "ffffffff-1111-2222-3333-444444444444"   # a question the person answered
NOW_MS = int(time.time() * 1000)
HOUR = 3600_000


def _session(sid, **kw):
    """A row of v0.9.12's GET /sessions/recent."""
    row = {
        "id": sid, "projectId": 1, "projectName": "bamr87", "projectSlug": "bamr87",
        "slug": f"main:{sid[:8]}:claude", "status": "active", "startedAt": NOW_MS - HOUR, "stoppedAt": None,
        "transcriptPath": "/home/deck/.claude/projects/x/s.jsonl",
        "startCwd": "/home/deck/bamr87", "metadata": {"git": {"branch": "main"}, "permission_mode": "default"},
        "agentCount": 1, "eventCount": len(EVENTS[sid]), "lastActivity": EVENTS[sid][-1]["timestamp"],
        "agentClasses": ["claude-code"],
    }
    row.update(kw)
    return row


def _events(sid, *rows):
    """(ms ago, hook, payload[, agent]) as v0.9.12's GET /sessions/:id/events returns them, oldest first."""
    base = int(sid[0], 16) * 1000
    return [{"id": base + n, "agentId": r[3] if len(r) > 3 else sid, "hookName": r[1],
             "timestamp": NOW_MS - r[0], "payload": {"hook_event_name": r[1], "session_id": sid, **r[2]}}
            for n, r in enumerate(rows, 1)]


def _pre(name, tid, **given):
    return {"tool_name": name, "tool_use_id": tid, "tool_input": given, "model": "claude-opus-5-6"}


def _post(name, tid, ms, **given):
    return {**_pre(name, tid, **given), "tool_response": {"stdout": "ok"}, "duration_ms": ms}


ASK = {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": "Merge it?"}]}}
EVENTS = {
    SID: _events(
        SID,
        (50_000, "UserPromptSubmit", {"prompt": f"use token {GHP} and mail {EMAIL}"}),
        (40_000, "PreToolUse", _pre("Bash", "t1", command=f"echo {GHP}")),
        (39_000, "PostToolUse", _post("Bash", "t1", 900, command=f"echo {GHP}")),
        (10_000, "Notification", {"message": f"need approval for {EMAIL}"})),
    SID2: _events(
        SID2,
        (80_000, "UserPromptSubmit", {"prompt": "hello from the mac"}),
        (20_000, "Stop", {"last_assistant_message": "done"})),
    BUSY: _events(
        BUSY,
        (900_000, "UserPromptSubmit", {"prompt": "<task-notification>done</task-notification>"}),
        (600_000, "UserPromptSubmit", {"prompt": "fix the adapter"}),
        (500_000, "PreToolUse", _pre("Bash", "b1", command="ls")),
        (490_000, "PostToolUse", _post("Bash", "b1", 100, command="ls")),
        (480_000, "PreToolUse", _pre("Bash", "b2", command="false")),
        (470_000, "PostToolUseFailure", {**_pre("Bash", "b2", command="false"), "error": "exit 1", "duration_ms": 9000}),
        (460_000, "PreToolUse", _pre("Read", "b3", file_path="/x")),
        (459_000, "PostToolUse", _post("Read", "b3", 5, file_path="/x")),
        (450_000, "PreCompact", {"trigger": "auto", "custom_instructions": None}),
        (440_000, "PostCompact", {"trigger": "auto", "compact_summary": f"the user gave {GHP}"}),
        (300_000, "PreToolUse", _pre("Bash", "b4", command="pwd"), "sub1"),
        (299_000, "PostToolUse", _post("Bash", "b4", 200, command="pwd"), "sub1"),
        (200_000, "PermissionDenied", {"tool_name": "Write", "tool_use_id": "b5", "tool_input": {}, "reason": "no"}),
        (100_000, "PreCompact", {"source": "manual"}),
        (5_000, "PreToolUse", _pre("Bash", "b6", command="sleep 9"))),
    BOT: _events(
        BOT, *[(ms, "Notification", {"message": f"local-exec {word}", "source": "bridge"}, "bot-main")
               for ms, word in ((30_000, "connected"), (20_000, "disconnected"), (5_000, "connected"))]),
    IDLE: _events(
        IDLE,
        (400_000, "UserPromptSubmit", {"prompt": "review it"}),
        (200_000, "Stop", {"last_assistant_message": "done"}),
        (140_000, "Notification", {"message": "Claude is waiting for your input", "notification_type": "idle_prompt"})),
    OLD: _events(
        OLD,
        (30 * HOUR, "UserPromptSubmit", {"prompt": "long ago"}),
        (29 * HOUR, "PreToolUse", _pre("Bash", "o1", command="lost")),
        (25 * HOUR, "PermissionRequest", ASK),
        (25 * HOUR - 6000, "Notification", {"message": "Claude needs your permission",
                                            "notification_type": "permission_prompt"})),
    ANSWERED: _events(
        ANSWERED,
        (700_000, "UserPromptSubmit", {"prompt": "ask me"}),
        (660_000, "PreToolUse", {**ASK, "tool_use_id": "a1"}),
        (660_000, "PermissionRequest", ASK),
        (654_000, "Notification", {"message": "Claude needs your permission", "notification_type": "permission_prompt"}),
        (60_000, "PostToolUse", {**ASK, "tool_use_id": "a1", "tool_response": {"answers": {}}, "duration_ms": 7})),
}

SESSIONS = {
    SID: _session(SID),
    SID2: _session(SID2, startCwd="/Users/amr/bamr87", metadata={},
                   transcriptPath="/Users/amr/.claude/projects/x/s.jsonl"),
    BUSY: _session(BUSY, startCwd="/home/deck/bamr87/projects/ragio-ai", metadata={"git": {"branch": "feat/x"}},
                   agentCount=2),
    BOT: _session(BOT, slug="grok-bot", startCwd=None, transcriptPath=None, metadata={}, agentClasses=["grok-bot"],
                  projectName="grok-bot", projectSlug="grok-bot"),
    IDLE: _session(IDLE),
    OLD: _session(OLD),
    ANSWERED: _session(ANSWERED),
}


def _spent(cents, tokens_in, out, *, ms, tools, requests=1, write=0):
    """The usage keys a prompts[] and a subagents[] row share."""
    return {"requests": requests, "inputTokens": tokens_in, "outputTokens": out, "cacheReadTokens": max(0, tokens_in - write - 1),
            "cacheCreate5mTokens": 0, "cacheCreate1hTokens": write, "durationMs": ms, "toolCount": tools, "costCents": cents}


def _prompt(pid, text, models, *spent, **kw):
    return {"promptId": pid, "text": text, "command": None, "timestamp": NOW_MS - 600_000, "models": models,
            **_spent(*spent, **kw)}


def _sub(aid, kind, description, model, *spent, **kw):
    return {"agentId": aid, "agentType": kind, "description": description, "toolUseId": "toolu_1",
            "originPromptId": "a-raw-id", "model": model, **_spent(*spent, **kw)}


def _stats(cents, *models, prompts=(), subagents=()):
    """v0.9.12's GET /sessions/:id/transcript-stats: totals under summary, and a row per model, prompt and subagent."""
    return {
        "source": "jsonl",
        "summary": {"totalCalls": 3, "inputTotal": sum(m[1] for m in models), "outputTotal": sum(m[2] for m in models),
                    "cacheHitRate": 0.96, "costTotalCents": cents, "startedAt": NOW_MS - HOUR, "durationMs": 895_000,
                    "toolCalls": 5, "filesEdited": 1, "gitCommits": 0, "toolStats": [], "userPrompts": 4},
        "byModel": [{"model": m[0], "calls": 1, "inputTokens": m[1], "outputTokens": m[2], "cacheReadTokens": m[1] - 1,
                     "cacheCreate5mTokens": 0, "cacheCreate1hTokens": 0, "costCents": m[3]} for m in models],
        "prompts": list(prompts), "subagents": list(subagents),
        "models": {m[0]: {"pricing": {"inputPerM": 4, "outputPerM": 20}} for m in models}, "errors": [],
    }


STATS = {
    BUSY: _stats(
        2263, ("claude-haiku-5-5", 1000, 10, 63), ("claude-opus-5-6", 40_000, 300, 2200),
        prompts=[_prompt("p1", f"use {GHP} and mail {EMAIL}: " + "fix it " * 60, ["claude-opus-5-6", "claude-haiku-5-5"],
                         2200, 40_500, 305, ms=500_000, tools=4, write=700),
                 _prompt("p2", "and the docs", ["claude-opus-5-6"], 63, 500, 5, ms=None, tools=0),
                 _prompt("p3", "never mind", [], 0, 0, 0, ms=None, tools=0, requests=0)],
        subagents=[_sub("sub1", "Explore", f"Find {EMAIL}", "claude-haiku-5-5", 63, 1000, 10, ms=200_000, tools=1),
                   _sub("sub9", "general-purpose", "Before the hooks", "claude-opus-5-6", 500, 9000, 90, ms=9000, tools=7)]),
    **{sid: _stats(100, ("claude-opus-5-6", 500, 5, 100)) for sid in (SID, IDLE, OLD, ANSWERED)},
}

AGENTS = {      # v0.9.12's GET /sessions/:id/agents; any other session has only its own agent
    BUSY: [{"id": "sub1", "name": None, "description": None, "agentType": None, "agentClass": "claude-code"},
           {"id": BUSY, "name": None, "description": None, "agentType": None, "agentClass": "claude-code"},
           {"id": "sub2", "name": "watcher", "description": f"Watch {EMAIL}", "agentType": "monitor", "agentClass": "claude-code"}],
}

CALLS: list[tuple[str, str]] = []
DOWN = False
DB_STATS = {"sessionCount": 115, "eventCount": 35821}


class FakeObserve(BaseHTTPRequestHandler):
    def log_message(self, *_a):
        return

    def _send(self, code, doc):
        raw = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        CALLS.append(("GET", self.path))
        if DOWN:
            self._send(503, {"error": "down"})
            return
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        if path == "/api/health":
            return self._send(200, {"ok": True, "version": "0.9.12", "transcriptStatsEnabled": True,
                                    "dbPath": "/home/deck/.local/share/agents-observe/data/observe.db"})
        if path == "/api/projects":
            return self._send(200, [{"id": 1, "slug": "grok-bot", "name": "grok-bot", "sessionCount": 2}])
        if path == "/api/db/stats":
            return self._send(200, {"dbPath": "/data/observe.db", "sizeBytes": 1, **DB_STATS})
        if path == "/api/sessions/recent":
            return self._send(200, list(SESSIONS.values()))
        if path == "/api/notifications":
            return self._send(200, [
                {"sessionId": SID, "projectId": 1, "latestNotificationTs": NOW_MS - 10_000},
                {"sessionId": SID2, "projectId": 1, "latestNotificationTs": NOW_MS - 9_000_000},
                {"sessionId": IDLE, "projectId": 1, "latestNotificationTs": NOW_MS - 140_000},
            ])
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "sessions":
            sid = parts[2]
            if sid not in SESSIONS:
                return self._send(404, {"error": "Session not found"})
            if len(parts) == 3:
                return self._send(200, SESSIONS[sid])
            if parts[3] == "events":
                since = int(q.get("since", ["0"])[0])       # with since, v0.9.12 ignores every other parameter
                return self._send(200, [e for e in EVENTS[sid] if e["timestamp"] > since])
            if parts[3] == "agents":
                return self._send(200, AGENTS.get(sid) or [{"id": sid, "name": None, "description": None,
                                                            "agentType": None, "agentClass": "claude-code"}])
            if parts[3] == "transcript-stats":
                if sid == BOT:
                    return self._send(404, {"error": "no_transcript", "message": "No transcript path found for session."})
                if sid not in STATS:
                    return self._send(404, {"error": "file_not_found", "message": "Transcript file not found."})
                return self._send(200, STATS[sid])
        if path.startswith("/api/events") or path == "/api/data":
            return self._send(200, {"should": "never be reached through the console"})
        return self._send(404, {"error": "no"})

    def do_POST(self):  # noqa: N802
        CALLS.append(("POST", self.path))
        self._send(200, {"wrote": True})

    def do_DELETE(self):  # noqa: N802
        CALLS.append(("DELETE", self.path))
        self._send(200, {"deleted": True})

    def do_PATCH(self):  # noqa: N802
        CALLS.append(("PATCH", self.path))
        self._send(200, {"patched": True})


class ObserveCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeObserve)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        global DOWN
        DOWN = False
        CALLS.clear()
        self.env = mock.patch.dict(os.environ, {
            "AGENTS_OBSERVE_URL": f"http://127.0.0.1:{self.port}/api",
            "AGENTS_OBSERVE_TEXT": "1",
            "AGENTS_OBSERVE_DASHBOARD": "",
            "HOME": "/home/deck",
        })
        self.env.start()
        self.addCleanup(self.env.stop)


class Allowlist(ObserveCase):
    def test_get_allowlist_accepts_health_and_events(self):
        self.assertTrue(ao.allowed_path("/health"))
        self.assertTrue(ao.allowed_path("/sessions/abc/events"))
        self.assertTrue(ao.allowed_path("/sessions/abc/transcript-stats"))

    def test_write_delete_patch_and_unknown_get_are_refused_before_http(self):
        with self.assertRaises(ao.ObserveError):
            ao.fetch("/events", method="POST")
        with self.assertRaises(ao.ObserveError):
            ao.fetch("/sessions/" + SID, method="DELETE")
        with self.assertRaises(ao.ObserveError):
            ao.fetch("/sessions/" + SID, method="PATCH")
        with self.assertRaises(ao.ObserveError):
            ao.fetch("/data")
        with self.assertRaises(ao.ObserveError):
            ao.fetch("/sessions/bulk-delete")
        self.assertFalse(ao.allowed_path("/sessions/bulk-delete"))
        self.assertEqual(CALLS, [])

    def test_dotdot_is_refused(self):
        self.assertFalse(ao.allowed_path("/sessions/../data"))


class Reads(ObserveCase):
    def test_status_reports_version_and_drops_nothing_secret(self):
        doc = ao.status()
        self.assertTrue(doc["available"])
        self.assertEqual(doc["version"], "0.9.12")
        self.assertIn("as_of", doc)
        self.assertNotIn("dbPath", doc)
        dumped = json.dumps(doc)
        self.assertNotIn(GHP, dumped)

    def test_sessions_need_you_first_and_redact_prompt_in_doing(self):
        doc = ao.sessions(window="24h", limit=10)
        self.assertTrue(doc["available"])
        self.assertGreaterEqual(doc["count"], 1)
        self.assertEqual(doc["sessions"][0]["state"], "needs_you")
        doing = doc["sessions"][0]["doing"]
        self.assertNotIn(EMAIL, doing)
        self.assertNotIn(GHP, json.dumps(doc))

    def test_session_prompts_are_scrubbed_and_clipped(self):
        doc = ao.session_detail(SID[:8], include="summary,prompts,usage")
        self.assertTrue(doc["available"])
        text = json.dumps(doc)
        self.assertNotIn(GHP, text)
        self.assertNotIn(EMAIL, text)
        self.assertTrue(doc["usage"]["usage_available"])

    def test_missing_transcript_sets_usage_available_false(self):
        doc = ao.session_detail(SID2, include="usage")
        self.assertFalse(doc["usage"]["usage_available"])
        self.assertIn("transcript", doc["usage"]["reason"])

    def test_waiting_splits_stale_pending(self):
        doc = ao.waiting("24h")
        ids = {r["id"] for r in doc["waiting"]}
        stale = {r["id"] for r in doc["stale_pending"]}
        self.assertIn(SID, ids)
        self.assertIn(SID2, stale)
        self.assertNotIn(SID2, ids)
        self.assertNotIn(EMAIL, json.dumps(doc))

    def test_events_fold_tool_outcome(self):
        doc = ao.events(SID, limit=20)
        tools = [e for e in doc["events"] if e["hook"] == "PreToolUse"]
        self.assertEqual(tools[0]["status"], "ok")
        self.assertNotIn(GHP, json.dumps(doc))

    def test_summary_counts_and_coverage(self):
        doc = ao.summary("24h", "project")
        self.assertTrue(doc["available"])
        self.assertGreaterEqual(doc["prompts"], 1)
        self.assertGreaterEqual(doc["transcripts_missing"], 1)
        self.assertIn("transcript", doc["coverage"])
        self.assertEqual(doc["cost_label"], "API-equivalent (estimate)")

    def test_window_over_30_days_is_refused(self):
        with self.assertRaises(ao.ObserveError):
            ao.sessions(window="31d")

    def test_down_answers_available_false_without_secrets(self):
        global DOWN
        DOWN = True
        doc = ao.status()
        self.assertFalse(doc["available"])
        self.assertIn("url", doc)
        self.assertNotIn("token", json.dumps(doc).lower())

    def test_metadata_only_hides_text(self):
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_TEXT": "0"}):
            doc = ao.session_detail(SID, include="prompts")
        self.assertEqual(doc["prompts"][0]["what"], "")

    def test_metadata_only_hides_the_prompt_in_a_title_the_store_holds(self):
        """tools/observe_enrich.py names a session after its first prompt; the hook's own name has none."""
        for slug, shown in (("mail the client · bamr87@fix/x", ""), ("mail the client", ""),
                            (f"fix/x:{SID[:8]}:claude", f"fix/x:{SID[:8]}:claude"), (None, "")):
            row = _session(SID, slug=slug, startCwd=None, projectSlug=None, metadata={})
            with mock.patch.dict(SESSIONS, {SID: row}):
                self.assertEqual(ao.session_detail(SID)["session"]["slug"], slug or "")
                with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_TEXT": "0"}):
                    doc = ao.session_detail(SID)["session"]
            self.assertEqual((doc["slug"], doc["title"]), (shown, shown or SID[:8]))


def rows_by_id(**kw):
    return {r["id"]: r for r in ao.sessions(window="24h", limit=100, **kw)["sessions"]}


class LiveShapes(ObserveCase):
    """What #1412 found wrong against the live v0.9.12 store."""

    def test_status_reads_the_store_counts(self):
        doc = ao.status()
        self.assertEqual((doc["sessions"], doc["events"]), (115, 35821))

    def test_status_keeps_the_old_keys_as_fallbacks(self):
        with mock.patch.dict(DB_STATS, {"sessions": 2, "events": 6}, clear=True):
            doc = ao.status()
        self.assertEqual((doc["sessions"], doc["events"]), (2, 6))

    def test_branch_comes_from_git_metadata_then_the_flat_keys(self):
        self.assertEqual(rows_by_id()[BUSY]["branch"], "feat/x")
        for meta, want in (({"gitBranch": "a"}, "a"), ({"branch": "b"}, "b"), ({"git": None}, ""), (None, ""),
                           ({"git": {"branch": "c"}, "gitBranch": "a"}, "c")):
            self.assertEqual(ao.branch_of({"metadata": meta}), want)

    def test_a_row_says_what_the_session_is_and_cost(self):
        row = rows_by_id()[BUSY]
        self.assertEqual(row["slug"], "main:bbbbbbbb:claude")
        self.assertEqual(row["title"], "fix the adapter")           # not the harness's own <task-notification>
        self.assertEqual(row["model"], "claude-opus-5-6")           # the one that cost the most
        self.assertEqual((row["repo"], row["subagent_count"]), ("ragio-ai", 1))
        self.assertEqual(row["duration_s"], 3595)
        self.assertEqual((row["tokens"], row["cost_usd"], row["usage_available"]), (41_310, 22.63, True))
        self.assertEqual((row["prompts"], row["transcript_prompts"]), (2, 4))
        self.assertEqual((row["tool_calls"], row["failures"]), (5, 1))

    def test_an_unreadable_transcript_is_null_with_a_reason_never_zero(self):
        rows = rows_by_id()
        for sid, why in ((SID2, "transcript file not found"), (BOT, "no transcript path for session")):
            self.assertEqual((rows[sid]["usage_available"], rows[sid]["tokens"], rows[sid]["cost_usd"]), (False, None, None))
            self.assertEqual(rows[sid]["usage_reason"], why)

    def test_usage_maps_the_summary_and_each_model(self):
        doc = ao.session_detail(BUSY, include="usage,prompts")
        usage = doc["usage"]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"], usage["cost_usd"], usage["duration_s"]),
                         (41_000, 310, 22.63, 895))
        self.assertEqual({m["model"]: m["cost_usd"] for m in usage["models"]},
                         {"claude-haiku-5-5": 0.63, "claude-opus-5-6": 22.0})
        self.assertEqual(len(doc["prompts"]), doc["session"]["prompts"])
        self.assertNotIn(GHP, json.dumps(doc))

    def test_title_hides_prompt_text(self):
        self.assertNotIn(GHP, rows_by_id()[SID]["title"])
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_TEXT": "0"}):
            self.assertEqual(rows_by_id()[BUSY]["title"], "ragio-ai@feat/x")

    def test_links_open_the_console_and_the_dashboard_is_opt_in(self):
        for doc in (ao.sessions(), ao.waiting(), ao.flow()):
            self.assertNotIn("14981", json.dumps(doc))
        row = rows_by_id()[SID]
        self.assertEqual(row["url"], f"/activity/live/{SID}")
        self.assertNotIn("observe_url", row)
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_DASHBOARD": "http://localhost:4981/"}):
            row = rows_by_id()[SID]
        self.assertEqual((row["url"], row["observe_url"]), (f"/activity/live/{SID}", f"http://localhost:4981/#/bamr87/{SID}"))

    def test_a_row_carries_what_the_session_card_shows(self):
        row = rows_by_id()[BUSY]
        self.assertEqual((row["runtime"], row["denials"]), ("Claude Code", 1))
        self.assertEqual((row["input_tokens"], row["output_tokens"]), (41_000, 310))
        self.assertEqual(sorted(row["models"]), ["claude-haiku-5-5", "claude-opus-5-6"])
        unread = rows_by_id()[SID2]
        for key in ("input_tokens", "cache_hit_rate", "models"):    # left out, never a zero
            self.assertNotIn(key, unread)

    def test_runtime_and_worktree(self):
        for session, cls, runtime, worktree in (
            ({"agentClasses": ["claude-code"], "startCwd": "/home/deck/bamr87"}, "claude-code", "Claude Code", ""),
            # Grok's agent host loads the Claude Code hooks: the store says claude-code, the transcript says Grok.
            ({"agentClasses": ["claude-code"], "transcriptPath": "/home/deck/.grok/agent-host/s.jsonl",
              "startCwd": "/home/deck/bamr87/.fleet/wt/a-fix/tools"}, "grok-agent-host", "Grok agent-host", "a-fix"),
            ({"agentClasses": ["grok-bot"], "startCwd": "/x/.claude/worktrees/w1"}, "grok-bot", "Grok Bot", "w1"),
            ({"agentClasses": ["codex"]}, "codex", "codex", ""), ({}, "", "", ""),
        ):
            got = (ao.agent_class_of(session), ao.runtime_of(session), ao.worktree_of(session))
            self.assertEqual(got, (cls, runtime, worktree))

    def test_a_grok_agent_host_row_agrees_with_itself(self):
        grok = _session(SID, transcriptPath="/home/deck/.grok/agent-host/s.jsonl")
        row = ao._enrich(grok, ao._scrubber(), NOW_MS / 1000)
        self.assertEqual((row["agent_class"], row["runtime"], row["agent_classes"]),
                         ("grok-agent-host", "Grok agent-host", ["claude-code"]))

    def test_the_now_line_is_a_short_action_not_the_payload(self):
        todos = [{"content": "Write tests", "activeForm": "Writing tests", "status": "in_progress"},
                 {"content": "Ship", "status": "completed"}, {"content": "Wait", "status": "pending"}]
        cases = (
            (_pre("TodoWrite", "t1", todos=todos), "TodoWrite: 1 of 3 done · Writing tests"),
            (_pre("todo_write", "t2", todos=todos[1:]), "todo_write: 1 of 2 done"),
            (_pre("Bash", "t3", command="ls -la " + "x" * 400), None),
            (_pre("run_terminal_cmd", "t4", cmd=f"mail {EMAIL}"), "run_terminal_cmd: mail <email>"),
            (_pre("Mystery", "t5", blob={"a": 1}), "Mystery"),
        )
        for payload, want in cases:
            folded = ao.fold_events(_events(SID, (1000, "PreToolUse", payload)), _session(SID), ao._scrubber(), NOW_MS / 1000)
            got = folded["doing"]
            self.assertNotIn("{", got)
            self.assertLessEqual(len(got), len(payload["tool_name"]) + 2 + ao.ACTION_CLIP)
            if want:
                self.assertEqual(got, want)

    def test_a_subagent_card_reads_its_own_events(self):
        folded = ao.fold_events(_events(
            SID, (9000, "PreToolUse", _pre("Grep", "g1", pattern="x"), "subA"),
            (8000, "PostToolUseFailure", {"tool_name": "Grep", "tool_use_id": "g1", "error": "boom"}, "subA"),
            (4000, "SubagentStop", {"agent_type": "", "model": "claude-haiku-5-5",
                                    "last_assistant_message": f"Found it, wrote to {EMAIL}\n\nDone."}, "subA"),
        ), _session(SID), ao._scrubber(), NOW_MS / 1000)
        (row,) = ao._subagents(SID, [{"id": "subA", "name": None, "description": None}], {}, ao._scrubber(),
                               folded["by_agent"])
        self.assertEqual((row["started_at"], row["ended_at"]), (ao._when(NOW_MS - 9000), ao._when(NOW_MS - 4000)))
        self.assertEqual((row["tool_calls"], row["failures"], row["duration_s"], row["model"]), (1, 1, 5.0, "claude-haiku-5-5"))
        self.assertEqual(row["last_message"], "Found it, wrote to <email> Done.")
        self.assertIsNone(row["name"])          # never made up from the id or the message
        (bare,) = ao._subagents(SID, [{"id": "subB"}], {}, ao._scrubber(), folded["by_agent"])
        self.assertEqual((bare["started_at"], bare["failures"], bare["last_message"]), (None, None, None))

    def test_files_and_commits_come_only_from_what_the_payload_says(self):
        def post(tool, given, out="", hook="PostToolUse"):
            return (1000, hook, {"tool_name": tool, "tool_input": given, "tool_response": {"stdout": out}})
        folded = ao.fold_events(_events(
            SID, post("Edit", {"file_path": "/a"}), post("Write", {"file_path": "/a"}), post("Write", {"file_path": "/b"}),
            post("Edit", {"file_path": "/failed"}, hook="PostToolUseFailure"),
            post("Bash", {"command": "git commit -m x"}, "[feat/x 1a2b3c4] x\n 1 file changed"),
            post("Bash", {"command": "git commit -m y"}, "[main (root-commit) 5d6e7f8] y"),
            post("Bash", {"command": "git commit -q -m z"}), post("Bash", {"command": "cat log"}, "[main 9999999] not mine"),
        ), {"id": SID}, ao._scrubber())
        self.assertEqual((folded["files"], folded["commits"]), ({"/a", "/b"}, ["1a2b3c4", "5d6e7f8"]))
        self.assertEqual([rows_by_id()[BOT][k] for k in ("files_edited", "commits")], [None, None])

    def test_state_since_is_the_start_of_the_unbroken_run(self):
        marks = [(1, "working"), (2, "idle"), (3, "working"), (4, "working")]
        self.assertEqual(ao.state_since("working", {}, {"marks": marks, "active": 9}), 3)
        self.assertEqual(ao.state_since("idle", {}, {"marks": marks, "active": 9}), 9)     # it went quiet mid-turn
        self.assertEqual(ao.state_since("waiting", {}, {"marks": marks[:2], "active": 9}), 2)
        self.assertEqual(ao.state_since("needs_you", {}, {"marks": marks, "asked_at": 5}), 5)
        self.assertEqual(ao.state_since("ended", {"stoppedAt": 7}, {"marks": marks, "active": 6}), 7)
        self.assertIsNone(ao.state_since("idle", {}, {"marks": []}))

    def test_the_first_prompt_is_the_persons_words(self):
        for prompt, want in (("<ide_opened_file>/x is open</ide_opened_file>\nfix  the adapter", "fix the adapter"),
                             ("<ide_selection>a</ide_selection>\n<ide_opened_file>b</ide_opened_file> go on", "go on"),
                             ("<ide_opened_file>/x is open</ide_opened_file>", ""), ("a < b", "a < b"), (None, ""),
                             ("<task-notification>done</task-notification>", "")):
            self.assertEqual(ao.own_words(prompt), want, prompt)

    def test_repo_is_read_from_the_directory(self):
        for cwd, want in (
            ("/home/deck/bamr87", "bamr87"), ("/home/deck/bamr87/tools/console", "bamr87"),
            ("/home/deck/bamr87/.fleet/wt/agents-observe-phase1", "bamr87"),
            ("/Users/amr/bamr87/.claude/worktrees/friendly-rhodes", "bamr87"),
            ("/home/deck/bamr87/projects/ragio-ai", "ragio-ai"), ("/home/deck/github/bookstore", "bookstore"),
            ("/Users/amr/work/bamr87-hub", "bamr87"),       # the hub, cloned under another name
            ("/home/deck", ""), ("/home/deck/.var/app/com.visualstudio.code/cache/tmp/notes-1/work", ""),
        ):
            self.assertEqual(ao.repo_of({"startCwd": cwd, "projectSlug": "other"}), want, cwd)

    def test_only_whole_tails_are_read_upstream(self):
        """A filtered or partial events read makes v0.9.12 reopen an ended session."""
        ao.sessions(), ao.waiting(), ao.flow(), ao.summary("24h", "tool")
        ao.events(BUSY, hook="PreToolUse", search="ls", since="1h", limit=1)
        ao.session_detail(BUSY, include="prompts,failures")
        reads = [parse_qs(urlparse(p).query) for m, p in CALLS if "/events" in p]
        self.assertTrue(reads)
        self.assertEqual({tuple(q) for q in reads}, {("since",)})
        self.assertEqual({m for m, _p in CALLS}, {"GET"})


def without(doc, *keys):
    return {k: v for k, v in doc.items() if k not in keys}


class PromptAndSubagentCost(ObserveCase):
    """transcript-stats prompts[] and subagents[], and the compaction hooks."""

    def test_usage_says_what_each_prompt_cost(self):
        usage = ao.session_detail(BUSY, include="usage")["usage"]
        first, second, third = usage["prompts"]
        self.assertEqual(without(first, "time", "text"), {
            "prompt_id": "p1", "input_tokens": 40_500, "output_tokens": 305, "cache_read_tokens": 39_799,
            "cache_write_tokens": 700, "cost_usd": 22.0, "duration_s": 500, "tool_calls": 4,
            "models": ["claude-opus-5-6", "claude-haiku-5-5"]})
        self.assertTrue(first["time"].startswith("20"))
        self.assertEqual((second["cost_usd"], second["duration_s"]), (0.63, None))
        self.assertEqual((third["cost_usd"], third["models"]), (0.0, []))        # it started no model call
        self.assertAlmostEqual(sum(p["cost_usd"] for p in usage["prompts"]), usage["cost_usd"])
        self.assertEqual(usage["prompts_omitted"], 0)

    def test_prompt_text_is_scrubbed_and_cut(self):
        doc = ao.session_detail(BUSY, include="usage,subagents,compactions")
        text = doc["usage"]["prompts"][0]["text"]
        self.assertTrue(text.startswith("use ") and "<email>" in text, text)
        self.assertLessEqual(len(text), ao.TITLE_CLIP)
        for secret in (GHP, EMAIL):
            self.assertNotIn(secret, json.dumps(doc))
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_TEXT": "0"}):
            doc = ao.session_detail(BUSY, include="usage,subagents")
        self.assertEqual({p["text"] for p in doc["usage"]["prompts"]}, {""})
        self.assertEqual({a["description"] for a in doc["subagents"]}, {None})
        self.assertEqual(doc["usage"]["prompts"][0]["cost_usd"], 22.0)

    def test_a_long_session_keeps_the_newest_prompts_and_fits_one_answer(self):
        many = [_prompt(f"{n:036d}", "word " * 100, ["claude-opus-5-6"], 1, 27_000_000, 9000, ms=9000, tools=9) for n in range(130)]
        with mock.patch.dict(STATS, {BUSY: _stats(130, ("claude-opus-5-6", 1, 1, 130), prompts=many)}):
            doc = ao.session_detail(BUSY, include="usage")
        self.assertEqual((len(doc["usage"]["prompts"]), doc["usage"]["prompts_omitted"]), (100, 30))
        self.assertEqual(doc["usage"]["prompts"][-1]["prompt_id"], many[-1]["promptId"])
        self.assertLess(len(json.dumps(doc)), 60_000)       # HARNESS_MCP_MAX_CHARS

    def test_no_transcript_is_null_totals_and_null_prompts(self):
        doc = ao.session_detail(SID2, include="usage,subagents")
        usage = doc["usage"]
        self.assertFalse(usage["usage_available"])
        for key in ("input_tokens", "output_tokens", "total_tokens", "cost_usd", "prompts"):
            self.assertIsNone(usage[key], key)
        self.assertEqual(doc["delegation"], {"subagents": None, "cost_usd": None, "share_of_cost": None})
        self.assertEqual([(a["usage_available"], a["cost_usd"]) for a in doc["subagents"]], [(False, None)])

    def test_a_cost_upstream_cannot_work_out_is_null_not_free(self):
        stats = _stats(None, ("new-model", 10, 1, None), prompts=[_prompt("p", "x", ["new-model"], None, 10, 1, ms=1, tools=0)],
                       subagents=[_sub("sub1", None, None, "", None, 0, 0, ms=0, tools=0, requests=0)])
        with mock.patch.dict(STATS, {BUSY: stats}):
            doc = ao.session_detail(BUSY, include="usage,subagents")
            total = ao.summary("24h", "model")
        self.assertEqual((doc["session"]["usage_available"], doc["session"]["tokens"], doc["session"]["cost_usd"]), (True, 11, None))
        self.assertEqual((doc["usage"]["prompts"][0]["cost_usd"], doc["usage"]["models"][0]["cost_usd"]), (None, None))
        sub = next(a for a in doc["subagents"] if a["id"] == "sub1")
        # Unread spend stays null; the one call its own hook events show still counts.
        self.assertEqual((sub["usage_available"], sub["input_tokens"], sub["tool_calls"], sub["cost_usd"]), (False, None, 1, None))
        self.assertEqual(doc["delegation"], {"subagents": 1, "cost_usd": None, "share_of_cost": None})
        self.assertEqual(total["cost_usd"], 4.0)
        self.assertIn("cost omits 1 session(s)", total["coverage"])
        self.assertNotIn("cost omits", ao.summary("24h")["coverage"])

    def test_subagents_carry_their_transcript_row(self):
        doc = ao.session_detail(BUSY, include="subagents")
        rows = {a["id"]: a for a in doc["subagents"]}
        self.assertEqual(list(rows), [BUSY, "sub1", "sub2", "sub9"])         # the main agent, then what it started
        self.assertEqual(rows["sub1"], {
            "id": "sub1", "main": False, "stored": True, "name": None, "description": "Find <email>", "agent_type": "Explore",
            "agent_class": "claude-code", "model": "claude-haiku-5-5", "usage_available": True, "input_tokens": 1000,
            "output_tokens": 10, "cache_read_tokens": 999, "cache_write_tokens": 0, "cost_usd": 0.63, "duration_s": 200,
            "tool_calls": 1, "started_at": ao._when(NOW_MS - 300_000), "ended_at": None, "failures": 0,
            "last_message": None,
            "parent": None, "depth": 1, "with_children": {"subagents": 0, "tool_calls": 1, "cost_usd": 0.63}})
        self.assertEqual((rows["sub2"]["name"], rows["sub2"]["description"], rows["sub2"]["agent_type"], rows["sub2"]["cost_usd"]),
                         ("watcher", "Watch <email>", "monitor", None))
        self.assertEqual((rows[BUSY]["main"], rows[BUSY]["name"], rows[BUSY]["cost_usd"]), (True, None, 17.0))
        self.assertEqual((rows["sub9"]["stored"], rows["sub9"]["cost_usd"]), (False, 5.0))
        self.assertEqual(doc["delegation"], {"subagents": 2, "cost_usd": 5.63, "share_of_cost": 0.249})
        self.assertEqual({m for m, _p in CALLS}, {"GET"})

    def test_only_a_subagent_that_did_something_is_counted(self):
        def agent(aid):
            return {**_post("Agent", "g1", 5), "tool_response": {"agentId": aid}}
        events = _events("f0", (9, "UserPromptSubmit", {"prompt": "go"}), (8, "PostToolUse", agent("quiet")),
                         (7, "PreToolUse", _pre("Read", "r1"), "busy"), (6, "SubagentStop", {}, "busy"),
                         (5, "SubagentStop", {}, "quiet"), (4, "SubagentStop", {}, "ghost"))
        folded = ao.fold_events(events, {"id": "f0"}, ao._scrubber())
        self.assertEqual((folded["subagents"], sorted(folded["by_agent"])), (2, ["busy", "ghost", "quiet"]))

    def test_a_prompt_is_the_persons_words_not_the_editors(self):
        def said(text):
            return ao._prompt_costs({"prompts": [{"text": text}]}, ao._scrubber())["prompts"][0]["text"]
        opened = "<ide_opened_file>The user opened a.py\nin the IDE.</ide_opened_file>"
        self.assertEqual(said(f"{opened}\n<ide_selection>x</ide_selection> fix it"), "fix it")
        self.assertTrue(said(opened).startswith("<ide_opened_file>"))           # nothing else was said
        self.assertEqual(said("why <ide_x>a</ide_x>?"), "why <ide_x>a</ide_x>?")

    def test_compactions_come_from_the_hooks(self):
        doc = ao.session_detail(BUSY, include="compactions")
        done, still_open = doc["compactions"]
        self.assertEqual((done["trigger"], still_open["trigger"], still_open["finished_at"]), ("auto", "manual", None))
        self.assertLess(done["started_at"], done["finished_at"])
        self.assertEqual(doc["session"]["compactions"], 1)
        self.assertNotIn("compact_summary", json.dumps(doc))
        self.assertEqual(ao.session_detail(IDLE, include="compactions")["compactions"], [])


class Waiting(ObserveCase):
    def test_only_an_open_ask_needs_you(self):
        states = {sid: r["state"] for sid, r in rows_by_id().items()}
        self.assertEqual([s for s, st in states.items() if st == "needs_you"], [SID])
        self.assertEqual({s: states[s] for s in (BOT, OLD, IDLE, BUSY, ANSWERED)},
                         {BOT: "idle", OLD: "idle", IDLE: "waiting", BUSY: "working", ANSWERED: "working"})
        doc = ao.waiting("24h")
        self.assertEqual([r["id"] for r in doc["waiting"]], [SID])

    def test_long_idle_asks_and_idle_notices_are_stale_pending(self):
        stale = {r["id"]: r for r in ao.waiting("24h")["stale_pending"]}
        self.assertEqual(set(stale), {SID2, IDLE, OLD})
        self.assertIn("12 h", stale[OLD]["reason"])
        self.assertAlmostEqual(stale[OLD]["waiting_s"], 25 * 3600, delta=60)
        self.assertIn("asks for nothing", stale[IDLE]["reason"])

    def test_what_each_notice_means(self):
        for message, kind, want in (
            ("Waiting for your next prompt", None, "idle"), ("Claude is waiting for your input", None, "idle"),
            ("anything", "idle_prompt", "idle"), ("local-exec connected", None, "info"),
            ("local-exec disconnected", None, "info"), ("Background task completed: 9", "task_complete", "info"),
            ("Claude needs your permission to use Bash", "permission_prompt", "ask"),
            ("deploy the connected node?", None, "ask"), ("something new", "a_new_type", "ask"),
        ):
            self.assertEqual(ao.notice_kind("Notification", {"message": message, "notification_type": kind}), want, message)
        self.assertEqual(ao.notice_kind("PermissionRequest", {"message": "local-exec connected"}), "ask")

    def _fold(self, *rows):
        session = _session(SID)
        folded = ao.fold_events(_events(SID, *rows), session, ao._scrubber())
        return folded, ao.state_of(session, folded, time.time())

    def test_a_subagent_going_on_does_not_answer_the_main_agent(self):
        folded, state = self._fold((9000, "PermissionRequest", ASK), (5000, "PreToolUse", _pre("Bash", "s", command="x"), "sub"),
                                   (4000, "PostToolUse", _post("Bash", "s", 1, command="x"), "sub"))
        self.assertEqual(state, "needs_you")
        self.assertIn("AskUserQuestion", folded["asking"])

    def test_a_parallel_tool_does_not_answer_a_permission(self):
        ask = {"tool_name": "Bash", "tool_input": {"command": "rm x"}}
        rows = [(9000, "PreToolUse", _pre("Bash", "p1", command="ls")), (8900, "PreToolUse", _pre("Bash", "p2", command="rm x")),
                (8800, "PermissionRequest", ask), (8000, "PostToolUse", _post("Bash", "p1", 1, command="ls"))]
        self.assertEqual(self._fold(*rows)[1], "needs_you")
        self.assertEqual(self._fold(*rows, (7000, "PostToolUse", _post("Bash", "p2", 1, command="rm x")))[1], "working")
        self.assertEqual(self._fold(*rows, (7000, "PermissionDenied", {**ask, "tool_use_id": "p2"}))[1], "working")

    def test_a_tool_whose_turn_ended_is_not_running(self):
        folded, state = self._fold((900_000, "PreToolUse", _pre("Bash", "lost", command="x")), (800_000, "Stop", {}))
        self.assertEqual((folded["running"], folded["orphaned"], state), (0, 1, "idle"))
        old = {e["what"]: e for e in ao.events(OLD)["events"] if e["hook"] == "PreToolUse"}["lost"]
        self.assertEqual((old["status"], old["seconds"]), ("orphaned", None))

    def test_a_late_outcome_still_finds_its_call(self):
        folded, _state = self._fold((9000, "PreToolUse", _pre("Bash", "l", command="x")), (8000, "UserPromptSubmit", {"prompt": "also"}),
                                    (7000, "PostToolUse", _post("Bash", "l", 1, command="x")))
        self.assertEqual((folded["orphaned"], folded["rows"][0]["status"]), (0, "ok"))


class Rollups(ObserveCase):
    def test_group_by_tool_counts_each_tool_alone(self):
        doc = ao.summary("24h", "tool")
        self.assertEqual({t: g["tool_calls"] for t, g in doc["groups"].items() if g["tool_calls"]}, doc["tool_calls_by_tool"])
        self.assertEqual(doc["groups"]["Bash"], {"sessions": 2, "tool_calls": 5, "failures": 1, "denials": 0})
        self.assertEqual(doc["groups"]["Read"]["failures"], 0)
        self.assertEqual(doc["groups"]["Write"], {"sessions": 1, "tool_calls": 0, "failures": 0, "denials": 1})
        for column in ("tool_calls", "failures", "denials"):
            self.assertEqual(sum(g[column] for g in doc["groups"].values()), doc[column], column)

    def test_every_other_grouping_adds_up_to_the_total(self):
        for group_by in ao.GROUP_BY:
            if group_by == "tool":
                continue
            doc = ao.summary("24h", group_by)
            for column in ("sessions", "prompts", "tool_calls", "failures", "denials", "tokens", "cost_usd",
                           "transcripts_read", "transcripts_missing"):
                self.assertAlmostEqual(sum(g[column] for g in doc["groups"].values()), doc[column], 2, (group_by, column))
            self.assertEqual((doc["cost_usd"], doc["tokens"]), (26.63, 43_330))
            self.assertEqual((doc["transcripts_read"], doc["transcripts_missing"]), (5, 2))

    def test_the_new_groupings(self):
        self.assertEqual(set(ao.summary("24h", "repo")["groups"]), {"bamr87", "ragio-ai", "grok-bot"})
        self.assertEqual(ao.summary("24h", "branch")["groups"]["feat/x"]["cost_usd"], 22.63)
        self.assertEqual(ao.summary("24h", "state")["groups"]["needs_you"]["sessions"], 1)
        models = ao.summary("24h", "model")["groups"]
        self.assertEqual((models["claude-haiku-5-5"]["cost_usd"], models["claude-haiku-5-5"]["sessions"]), (0.63, 0))
        self.assertEqual((models["claude-opus-5-6"]["cost_usd"], models["claude-opus-5-6"]["sessions"]), (26.0, 5))

    def test_flow_splits_time_and_names_slow_tools(self):
        doc = ao.flow("24h")
        rows = {r["id"]: r for r in doc["by_session"]}
        self.assertAlmostEqual(rows[ANSWERED]["waiting_s"], 600, delta=2)      # one wait, not two
        self.assertAlmostEqual(rows[ANSWERED]["working_s"], 100, delta=5)
        self.assertAlmostEqual(rows[IDLE]["working_s"], 200, delta=2)
        self.assertAlmostEqual(rows[IDLE]["idle_s"], 200, delta=5)
        self.assertEqual({k: rows[BOT][k] for k in ("working_s", "waiting_s", "idle_s")},
                         {"working_s": 0, "waiting_s": 0, "idle_s": 0})
        self.assertEqual(rows[OLD]["waiting_s"], 0)                            # abandoned, not waiting for a day
        self.assertEqual((doc["waits"]["count"], doc["needs_amr_count"]), (2, 1))
        self.assertEqual(doc["needs_amr"][0]["id"], SID)
        self.assertAlmostEqual(doc["needs_amr"][0]["waiting_s"], 10, delta=5)
        bash = next(t for t in doc["slow_tools"] if t["tool"] == "Bash")
        self.assertEqual(bash, {"tool": "Bash", "calls": 4, "p50_ms": 200.0, "p95_ms": 9000.0, "max_ms": 9000.0,
                                "total_s": 10.2})
        self.assertEqual(doc["slow_tools"][0]["tool"], "Bash")
        self.assertAlmostEqual(sum(t["share"] for t in doc["time"].values()), 1, 2)

    def test_flow_counts_a_lost_outcome_apart_from_working_time(self):
        week = {r["id"]: r for r in ao.flow("7d")["by_session"]}[OLD]
        self.assertAlmostEqual(week["idle_s"], 4 * 3600, delta=5)              # the call that never came back
        self.assertAlmostEqual(week["working_s"], 3600, delta=5)
        self.assertEqual(ao.flow("7d")["orphaned_tool_calls"], 1)


class FleetView(ObserveCase):
    """What the Agent fleet page and the timeline read: lanes, causes, and rollups that add up."""

    def test_lanes_are_opt_in_and_count_each_prompt_and_call_once(self):
        self.assertNotIn("timeline", ao.sessions())
        self.assertNotIn("lane", ao.sessions()["sessions"][0])
        doc = ao.sessions(timeline=True)
        self.assertEqual(doc["timeline"]["bucket_s"], 1800)
        rows = {r["id"]: r for r in doc["sessions"]}
        for row in rows.values():
            self.assertEqual(len(row["lane"]["steps"]), doc["timeline"]["buckets"])
        self.assertEqual(sum(rows[BUSY]["lane"]["steps"]), rows[BUSY]["prompts"] + rows[BUSY]["tool_calls"])
        self.assertEqual(sum(rows[OLD]["lane"]["steps"]), 0)        # yesterday's steps are outside the window

    def test_a_lane_marks_the_cells_an_ask_was_open(self):
        rows = {r["id"]: r for r in ao.sessions(timeline=True)["sessions"]}
        last = len(rows[SID]["lane"]["steps"]) - 1
        self.assertIn(last, rows[SID]["lane"]["asked"])             # still open now
        self.assertEqual(rows[BUSY]["lane"]["asked"], [])           # an idle or missing ask marks nothing
        self.assertTrue(all(0 <= i <= last for r in rows.values() for i in r["lane"]["asked"]))

    def test_a_fractional_timestamp_still_lands_in_a_cell(self):
        cells = {"start_ms": 0, "bucket_s": 60, "buckets": 3}
        folded = {"steps": [30_000.5, 119_999.9], "marks": [(60_000.5, "waiting"), (120_000.5, "working")]}
        self.assertEqual(ao._lane(folded, cells, 180), {"steps": [1, 1, 0], "asked": [1, 2]})

    def test_cells_start_on_the_clock_and_cover_the_window(self):
        now = ao.datetime(2026, 12, 25, 13, 37, tzinfo=ao.MT).timestamp()
        for window, start in (("1h", "12:36"), ("24h", "13:30"), ("7d", "12:00"), ("30d", "00:00")):
            name, seconds = ao.parse_window(window)
            cells = ao._buckets(name, seconds, now)
            self.assertIn(f"T{start}:00", cells["start"], window)
            self.assertLessEqual(cells["start_ms"] / 1000, now - seconds)
            self.assertGreaterEqual(cells["start_ms"] / 1000 + cells["bucket_s"] * cells["buckets"], now)

    def test_group_lanes_and_working_add_up(self):
        doc = ao.summary(group_by="repo", timeline=True)
        self.assertEqual(sum(sum(g["steps"]) for g in doc["groups"].values()), doc["prompts"] + doc["tool_calls"])
        self.assertEqual(sum(g["working"] for g in doc["groups"].values()), doc["working"])
        self.assertTrue(all(g["median_duration_s"] >= 0 for g in doc["groups"].values() if "median_duration_s" in g))
        self.assertNotIn("steps", next(iter(ao.summary(group_by="repo")["groups"].values())))

    def test_failures_and_denials_have_a_tool_and_a_cause(self):
        doc = ao.summary()
        self.assertEqual(sum(doc["failures_by_tool"].values()), doc["failures"])
        self.assertEqual(sum(doc["denials_by_tool"].values()), doc["denials"])
        causes = {(c["tool"], c["kind"]): c for c in doc["causes"]}
        self.assertEqual(causes["Bash", "failure"]["cause"], "exit 1")
        self.assertEqual(causes["Write", "denial"]["cause"], "no")
        self.assertEqual(causes["Bash", "failure"]["url"], f"/activity/live/{BUSY}")

    def test_a_cause_is_countable_and_never_a_commands_output(self):
        scrub = ao._scrubber()
        unknown = "command failed, cause not recognised"
        noise = "\n".join(f"line {i}: connection timed out" for i in range(9))
        for error, cause in (
            ("Exit code 127\n/bin/bash: line 1: gh: command not found", "command not found: gh"),
            ("Exit code 127\nzsh:1: command not found: docker", "command not found: docker"),
            ("Exit code 1\nTraceback\nModuleNotFoundError: No module named 'yaml'", "Python module missing: yaml"),
            (f"Exit code 1\nfirst\nsecond\n{noise}\na\nb\nc", unknown),
            (f"Exit code 2\nmy password is {GHP}", unknown),
            ("Command timed out after 2m 0s", "timed out"),
            (f"refused for {EMAIL}\nmore", "refused for <email>"),
            ("", "no reason recorded"), (None, "no reason recorded"),
        ):
            self.assertEqual(ao.cause_of(error, scrub), cause)

    def test_a_failed_row_says_what_it_tried_and_why_it_stopped(self):
        rows = ao.session_detail(BUSY, include="failures")["failures"]
        self.assertEqual([(r["tool"], r["action"], r["cause"]) for r in rows],
                         [("Bash", "false", "exit 1"), ("Write", "", "no")])
        odd = {"hook": "PostToolUseFailure", "_p": {"error": "Exit code 1\n3 tests failed"}}
        self.assertEqual(ao._cause_in(odd, ao._scrubber()), "")     # `result` says more than "not recognised"

    def test_metadata_only_counts_causes_without_their_text(self):
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_TEXT": "0"}):
            self.assertEqual({c["cause"] for c in ao.summary()["causes"]}, {""})

    def test_a_shell_call_reads_as_its_own_description_but_an_ask_shows_the_command(self):
        given = {"command": "cd /x && rm -r build", "description": "Clear the build"}
        scrub = ao._scrubber()
        row = {"tool": "Bash", "_p": {"tool_name": "Bash", "tool_input": given}, "event": ""}
        self.assertEqual(ao._doing({**row, "hook": "PreToolUse"}, scrub), "Bash: Clear the build")
        self.assertEqual(ao._doing({**row, "hook": "PermissionRequest"}, scrub), "Bash: cd /x && rm -r build")

    def test_flow_names_its_sessions_and_totals_each_tool(self):
        doc = ao.flow()
        titles = {r["id"]: r["title"] for r in doc["by_session"]}
        self.assertEqual(titles[BUSY], "fix the adapter")
        bash = next(t for t in doc["slow_tools"] if t["tool"] == "Bash")
        self.assertEqual(bash["total_s"], 10.2)
        whole = [p for _, p in CALLS if p.startswith(f"/api/sessions/{BUSY}/events")]
        self.assertEqual(len(whole), 1)                             # the waiting list reuses what flow read


class ConsoleRoutes(unittest.TestCase):
    def test_routes_are_get_and_refuse_a_bad_window(self):
        try:
            from fastapi import FastAPI, Header, HTTPException
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("needs fastapi")
        import agents_observe_api

        def require_token(authorization: str | None = Header(default=None)) -> None:
            if authorization != "Bearer t":
                raise HTTPException(status_code=401, detail="token")

        app = FastAPI()
        agents_observe_api.add_routes(app, require_token)
        client = TestClient(app)
        self.assertEqual(client.get("/api/agents/observe/status").status_code, 401)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeObserve)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.shutdown)
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_URL": f"http://127.0.0.1:{port}/api"}):
            r = client.get("/api/agents/observe/status", headers={"Authorization": "Bearer t"})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["available"])
            flow = client.get("/api/agents/observe/flow", headers={"Authorization": "Bearer t"})
            self.assertEqual((flow.status_code, flow.json()["available"]), (200, True))
            self.assertEqual(client.get("/api/agents/observe/flow").status_code, 401)
            for write in (client.post, client.put, client.patch, client.delete):
                self.assertEqual(write("/api/agents/observe/flow", headers={"Authorization": "Bearer t"}).status_code, 405)
            bad = client.get("/api/agents/observe/sessions", params={"window": "31d"},
                             headers={"Authorization": "Bearer t"})
            self.assertEqual(bad.status_code, 422)
            posted = client.post("/api/agents/observe/status", headers={"Authorization": "Bearer t"})
            self.assertEqual(posted.status_code, 405)


if __name__ == "__main__":
    unittest.main()
