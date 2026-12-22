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
SID = "656b9c79-aaaa-bbbb-cccc-ddddeeeeffff"
SID2 = "aaaaaaaa-1111-2222-3333-444444444444"
NOW_MS = int(time.time() * 1000)


def _session(sid, **kw):
    row = {
        "id": sid, "projectId": 1, "projectName": "grok-bot", "projectSlug": "grok-bot",
        "status": "active", "startedAt": NOW_MS - 3600_000, "stoppedAt": None,
        "transcriptPath": "/home/deck/.claude/projects/x/s.jsonl",
        "startCwd": "/home/deck/bamr87", "metadata": {"gitBranch": "main", "permissionMode": "default"},
        "agentCount": 1, "eventCount": 4, "lastActivity": NOW_MS - 10_000,
        "agentClasses": ["claude"],
    }
    row.update(kw)
    return row


SESSIONS = {
    SID: _session(SID),
    SID2: _session(SID2, lastActivity=NOW_MS - 20_000, startCwd="/Users/amr/bamr87",
                   transcriptPath="/Users/amr/.claude/projects/x/s.jsonl", eventCount=2),
}

EVENTS = {
    SID: [
        {"id": 1, "agentId": SID, "hookName": "UserPromptSubmit", "timestamp": NOW_MS - 50_000,
         "payload": {"prompt": f"use token {GHP} and mail {EMAIL}"}},
        {"id": 2, "agentId": SID, "hookName": "PreToolUse", "timestamp": NOW_MS - 40_000,
         "payload": {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": f"echo {GHP}"}}},
        {"id": 3, "agentId": SID, "hookName": "PostToolUse", "timestamp": NOW_MS - 39_000,
         "payload": {"tool_name": "Bash", "tool_use_id": "t1", "tool_response": {"stdout": "ok"}}},
        {"id": 4, "agentId": SID, "hookName": "Notification", "timestamp": NOW_MS - 10_000,
         "payload": {"message": f"need approval for {EMAIL}"}},
    ],
    SID2: [
        {"id": 10, "agentId": SID2, "hookName": "UserPromptSubmit", "timestamp": NOW_MS - 80_000,
         "payload": {"prompt": "hello from the mac"}},
        {"id": 11, "agentId": SID2, "hookName": "Stop", "timestamp": NOW_MS - 20_000,
         "payload": {"last_assistant_message": "done"}},
    ],
}

CALLS: list[tuple[str, str]] = []
DOWN = False
MISSING_TRANSCRIPT = True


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
            return self._send(200, {"sessions": 2, "events": 6, "projects": 1})
        if path == "/api/sessions/recent":
            return self._send(200, list(SESSIONS.values()))
        if path == "/api/notifications":
            return self._send(200, [
                {"sessionId": SID, "projectId": 1, "latestNotificationTs": NOW_MS - 10_000},
                {"sessionId": SID2, "projectId": 1, "latestNotificationTs": NOW_MS - 9_000_000},
            ])
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "sessions":
            sid = parts[2]
            if sid not in SESSIONS:
                return self._send(404, {"error": "Session not found"})
            if len(parts) == 3:
                return self._send(200, SESSIONS[sid])
            if parts[3] == "events":
                rows = list(EVENTS[sid])
                if "hookName" in q:
                    rows = [e for e in rows if e["hookName"] == q["hookName"][0]]
                return self._send(200, rows)
            if parts[3] == "agents":
                return self._send(200, [{"id": sid, "name": "main", "agentClass": "claude"}])
            if parts[3] == "transcript-stats":
                if MISSING_TRANSCRIPT and sid == SID2:
                    return self._send(404, {"error": "file_not_found", "message": "Transcript file not found."})
                return self._send(200, {"inputTokens": 10, "outputTokens": 4, "totalTokens": 14, "costUsd": 0.01})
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
        global DOWN, MISSING_TRANSCRIPT
        DOWN = False
        MISSING_TRANSCRIPT = True
        CALLS.clear()
        self.env = mock.patch.dict(os.environ, {
            "AGENTS_OBSERVE_URL": f"http://127.0.0.1:{self.port}/api",
            "AGENTS_OBSERVE_TEXT": "1",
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
            bad = client.get("/api/agents/observe/sessions", params={"window": "31d"},
                             headers={"Authorization": "Bearer t"})
            self.assertEqual(bad.status_code, 422)
            posted = client.post("/api/agents/observe/status", headers={"Authorization": "Bearer t"})
            self.assertEqual(posted.status_code, 405)


if __name__ == "__main__":
    unittest.main()
