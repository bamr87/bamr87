#!/usr/bin/env python3
"""The console's door to the LangGraph server (tools/console/langgraph_proxy.py, ADR 0024): what it forwards and
refuses, where it forwards to, and — when FastAPI and httpx are installed — that a streamed answer is relayed
as it arrives and asked for uncompressed (a compressed body relayed raw broke every streamed answer once).

    python3 tools/console/test_langgraph_proxy.py
"""
from __future__ import annotations

import http.server
import importlib.util
import sys
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))   # a test file may change sys.path (tools/test_architecture.py)

HAVE_WEB = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx"))
if HAVE_WEB:
    import langgraph_proxy


class Allowlist(unittest.TestCase):
    def setUp(self):
        if not HAVE_WEB:
            self.skipTest("fastapi/httpx not installed")

    def test_the_chat_surface_is_forwarded(self):
        for path in ("ok", "info", "assistants/search", "assistants/fleet", "threads", "threads/abc-1/runs/stream",
                     "threads/abc-1/history", "threads/abc-1/state", "runs/wait"):
            self.assertRegex(path, langgraph_proxy.ALLOWED, path)

    def test_everything_else_is_not(self):
        for path in ("store/items", "crons", "threads/../store", "threads/./x", "runs/..", "", "admin",
                     "assistants/../../etc/passwd", "docs", "threads//x"):
            self.assertNotRegex(path, langgraph_proxy.ALLOWED, path)

    def test_where_it_forwards(self):
        self.assertEqual(langgraph_proxy.server_url({}), "http://127.0.0.1:8120")
        self.assertEqual(langgraph_proxy.server_url({"BAMR87_LANGGRAPH_PORT": "9000"}), "http://127.0.0.1:9000")
        self.assertEqual(langgraph_proxy.server_url({"LANGGRAPH_URL": "http://langgraph:2024/"}), "http://langgraph:2024")


class _Upstream(http.server.BaseHTTPRequestHandler):
    seen: list[dict] = []

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        _Upstream.seen.append({"path": self.path, "accept_encoding": self.headers.get("accept-encoding"),
                               "last_event_id": self.headers.get("last-event-id"),
                               "body": self.rfile.read(length).decode()})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for i in range(3):
            self.wfile.write(f"event: values\ndata: {{\"n\": {i}}}\n\n".encode())
            self.wfile.flush()

    def log_message(self, *args):
        return None


class Relay(unittest.TestCase):
    def setUp(self):
        if not HAVE_WEB:
            self.skipTest("fastapi/httpx not installed")
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.env = {"LANGGRAPH_URL": f"http://127.0.0.1:{self.server.server_address[1]}"}
        app = FastAPI()
        app.include_router(langgraph_proxy.router)
        self.client = TestClient(app)
        _Upstream.seen.clear()

    def tearDown(self):
        self.server.shutdown()

    def test_a_stream_is_relayed_uncompressed(self):
        from unittest import mock
        with mock.patch.dict("os.environ", self.env):
            r = self.client.post("/api/langgraph/threads/t1/runs/stream", json={"assistant_id": "fleet"},
                                 headers={"accept": "text/event-stream"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(r.text.count("event: values"), 3)
        self.assertEqual(_Upstream.seen[0]["path"], "/threads/t1/runs/stream")
        self.assertEqual(_Upstream.seen[0]["accept_encoding"], "identity")
        self.assertIn('"assistant_id"', _Upstream.seen[0]["body"])

    def test_last_event_id_is_forwarded(self):
        from unittest import mock
        with mock.patch.dict("os.environ", self.env):
            self.client.post("/api/langgraph/threads/t1/runs/stream", json={}, headers={"last-event-id": "42"})
        self.assertEqual(_Upstream.seen[0]["last_event_id"], "42")

    def test_a_refused_path_never_reaches_the_server(self):
        r = self.client.post("/api/langgraph/store/items", json={})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(_Upstream.seen, [])

    def test_a_server_that_is_down_is_a_502_that_says_so(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"LANGGRAPH_URL": "http://127.0.0.1:9"}):
            r = self.client.get("/api/langgraph/ok")
        self.assertEqual(r.status_code, 502)
        self.assertIn("--profile langchain", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
