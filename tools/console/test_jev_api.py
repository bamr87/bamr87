#!/usr/bin/env python3
"""Tests for the console's door to JEV and jevv (tools/console/jev_api.py): the loop evaluation is the shared
document and refuses an unknown loop, a typed question comes back in the System One shape and is recorded with
its caller, each way of having no answer has its own status (400, 502, 503), and every route sits behind the
console's token. The model server is a stand-in, so nothing reaches the node.

    python3 tools/console/test_jev_api.py      (needs the console's venv: fastapi)
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import jev_api  # noqa: E402

evaluate, service, typed, common, decide = jev_api._jev()

try:
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - the console's venv has fastapi
    HAS_FASTAPI = False

FLEET = {"ai_models": {"allowed": {"local": ["decider"]}, "local": {"decider": {
    "tag": "decider:latest", "digest": "sha256:" + "a" * 64, "weights": "sha256:" + "b" * 64,
    "endpoint": "http://127.0.0.1:11434", "context": 8192, "output": 1, "api": "systemone"}}},
    "jev": {"typed": {"mode": "shadow", "model": "decider"}}}
ASK = {"state": "the lockfile conflicts", "questions": {"safe": {"type": "noul", "instructions": "Is it safe?"}}}
ASK_URL = "/api/jev/v1/systemone"


@unittest.skipUnless(HAS_FASTAPI, "needs fastapi (the console's venv)")
class JevRoutes(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.reply: object = {"model": "decider", "answers": {"safe": {"type": "noul", "noul": 0.9}}}
        self.fleet = FLEET
        for target, name, value in ((common, "load_fleet", lambda: self.fleet), (service, "_post", self.post),
                                    (service, "_pin_problem", lambda pin: None), (jev_api, "REPO_ROOT", self.root)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict("os.environ", {"OLLAMA_URL": "http://ollama:11434"})
        env.start()
        self.addCleanup(env.stop)

        def require_token(authorization: str | None = Header(default=None)) -> None:
            if authorization != "Bearer t":
                raise HTTPException(status_code=401, detail="token")

        app = FastAPI()
        jev_api.add_routes(app, require_token)
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer t"}

    def post(self, url, body, timeout):
        self.asked = (url, body)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def ask(self, body=ASK, **headers):
        with contextlib.redirect_stderr(io.StringIO()):
            return self.client.post(ASK_URL, json=body, headers=self.auth | headers)

    def test_a_question_is_answered_in_the_shape_it_was_asked_and_recorded_with_its_caller(self) -> None:
        r = self.ask(**{"X-Jev-Caller": "scout"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["answers"], {"safe": {"type": "noul", "noul": 0.9, "confidence": 0.8}})
        self.assertEqual(self.asked[0], "http://ollama:11434/v1/systemone")      # the container's name for the node's server
        row = json.loads((self.root / service.LOG).read_text())
        self.assertEqual((row["caller"], row["decision_id"]), ("scout", r.json()["jev"]["decision_id"]))
        self.assertNotIn("lockfile", json.dumps(row))

    def test_each_way_of_having_no_answer_has_its_own_status(self) -> None:
        self.assertEqual(self.ask({"state": "x", "questions": {}}).status_code, 400)
        self.assertEqual(self.ask(ASK | {"model": "another"}).status_code, 400)
        self.reply = {"answers": {"safe": {"type": "noul", "noul": 7}}}
        self.assertEqual(self.ask().status_code, 502)
        self.reply = ConnectionRefusedError("refused")
        self.assertEqual(self.ask().status_code, 503)
        self.fleet = FLEET | {"jev": {"typed": {"mode": "off", "model": "decider"}}}
        r = self.ask()
        self.assertEqual(r.status_code, 503)
        self.assertIn("off", r.json()["detail"])

    def test_the_status_says_whether_a_question_would_be_answered(self) -> None:
        self.assertEqual(self.client.get("/api/jev", headers=self.auth).json(),
                         {"ready": True, "mode": "shadow", "model": "decider", "reason": None})

    def test_the_loops_document_is_the_shared_one_and_an_unknown_loop_is_refused(self) -> None:
        seen = []
        with mock.patch.object(evaluate, "report", lambda root, **kw: seen.append((root, kw)) or {"available": False}):
            self.assertEqual(self.client.get("/api/jevv/loops?periods=3&loop=repo-scout", headers=self.auth).json(),
                             {"available": False})
        self.assertEqual(seen, [(self.root, {"periods": 3, "loop": "repo-scout"})])
        with mock.patch.object(evaluate, "report", side_effect=evaluate.learn.ConfigError("no loop called 'x'")):
            self.assertEqual(self.client.get("/api/jevv/loops?loop=x", headers=self.auth).status_code, 400)
        self.assertEqual(self.client.get("/api/jevv/loops?periods=99", headers=self.auth).status_code, 422)

    def test_a_decision_comes_back_for_each_kind_of_event_and_a_wrong_one_names_its_field(self) -> None:
        def ask(event):
            return self.client.post("/api/jevv/decide", json=event, headers=self.auth)
        with mock.patch.object(decide, "_unit_costs", lambda root: {"ci": 3.7, "issue": None}):
            got = ask({"kind": "ci", "cause": "test"}).json()
            self.assertEqual((got["to"], got["tier"], got["cost_usd"]), ("agent", "standard", 3.7))
            self.assertEqual(ask({"kind": "issue", "title": "protect main (needs Amr)"}).json()["to"], "person")
        self.assertEqual(ask({"kind": "command", "tool": "Bash", "text": "git status"}).json()["label"], "git")
        self.assertEqual(ask({"kind": "prompt", "text": "hello"}).json()["skills"], [])
        wrong = ask({"kind": "ci", "cause": 3})
        self.assertEqual((wrong.status_code, "cause" in wrong.json()["detail"]), (400, True))
        self.assertFalse((self.root / ".fleet").exists(), "asking records nothing")

    def test_the_queue_keeps_one_taker_s_rows_and_the_month_is_empty_without_records(self) -> None:
        doc = {"available": True, "rows": [{"to": "agent"}, {"to": "person"}, {"to": "person"}]}
        with mock.patch.object(decide, "queue", lambda root: doc):
            got = self.client.get("/api/jevv/queue?to=person&limit=1", headers=self.auth).json()
        self.assertEqual((got["matched"], got["rows"]), (2, [{"to": "person"}]))
        self.assertEqual(self.client.get("/api/jevv/queue?to=everyone", headers=self.auth).status_code, 422)
        self.assertEqual(self.client.get("/api/jevv/direction", headers=self.auth).json()["transactions"], 0)
        self.assertEqual(self.client.get("/api/jevv/direction?month=../x", headers=self.auth).status_code, 422)

    def test_every_route_sits_behind_the_token(self) -> None:
        for r in (self.client.post("/api/jevv/decide", json={"kind": "ci"}), self.client.get("/api/jevv/queue"),
                  self.client.get("/api/jevv/direction"), self.client.get("/api/jevv/loops"), self.client.get("/api/jev"), self.client.post(ASK_URL, json=ASK)):
            self.assertEqual(r.status_code, 401)


class Wiring(unittest.TestCase):
    def test_the_console_adds_the_routes(self) -> None:
        self.assertIn("jev_api.add_routes(app, require_token)", (HERE / "app.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
