#!/usr/bin/env python3
"""Tests for tools/jev/typed/ — typed questions over the System One request: what is refused before asking,
what is refused as an answer, one confidence for every provider, the setting that picks the provider, the pin
check, the record (digests, never text), and the wire itself against a stand-in server on loopback that
answers with the examples Ollama and llama.cpp publish. No model runs.

    python3 tools/test_jev_typed.py
"""
from __future__ import annotations

import ast
import contextlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))

from tools.jev import common, typed  # noqa: E402
from tools.jev.typed import questions as Q  # noqa: E402
from tools.jev.typed import service as S  # noqa: E402

DIGEST, WEIGHTS = "sha256:" + "a" * 64, "sha256:" + "b" * 64
ASK = {"route": {"type": "choice", "instructions": "Which team?", "criteria": {"billing": None, "shipping": None, "technical": None}},
       "angry": {"type": "noul", "instructions": "Is the customer angry?"},
       "urgency": {"type": "score", "instructions": "How urgent?", "criteria": ["can wait", "this week", "today", "right now"]}}
#: the response in llama.cpp's server documentation (tools/server/README.md, read 2026-12-24)
LLAMA = {"model": "openjev", "usage": {"input_tokens": 239, "output_tokens": 0}, "answers": {
    "route": {"type": "choice", "choice": "billing", "confidence": 0.9997,
              "probabilities": {"billing": 0.9998, "shipping": 0.0001, "technical": 0.0001}},
    "angry": {"type": "noul", "noul": 0.6328},
    "urgency": {"type": "score", "score": 2.0858, "confidence": 0.673,
                "legend": {"0": "can wait", "1": "this week", "2": "today", "3": "right now"},
                "probabilities": {"0": 0.0023, "1": 0.116, "2": 0.6753, "3": 0.2064}}}}
#: the response in Ollama's decision guide (docs.ollama.com/capabilities/decision, read 2026-12-24)
OLLAMA_ASK = {"label": {"type": "choice", "instructions": "Which label?", "criteria": {
    "billing": "Payments and refunds", "bug": "Software errors", "account": "Login and account access"}}}
OLLAMA = {"model": "nimble", "usage": {"input_tokens": 174, "output_tokens": 1}, "answers": {"label": {
    "type": "choice", "choice": "bug", "confidence": 0.8906,
    "probabilities": {"billing": 0.0125, "bug": 0.9781, "account": 0.0093}}}}


def fleet(endpoint="http://127.0.0.1:11434", *, api="systemone", **over):
    pin = {"tag": "decider:latest", "digest": DIGEST, "weights": WEIGHTS, "endpoint": endpoint, "context": 8192, "output": 1}
    return {"ai_models": {"allowed": {"local": ["decider"]}, "local": {"decider": pin | ({"api": api} if api else {})}},
            "jev": {"typed": {"mode": "shadow", "model": "decider", "timeout_s": 5, **over}}}


def changed(doc, *path, to):
    out = json.loads(json.dumps(doc))
    at = out
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = to
    return out


class Questions(unittest.TestCase):
    def test_a_request_round_trips_to_the_wire_unchanged(self):
        full = ASK | {"ok": {"type": "noul", "instructions": "ok?", "criteria": {"true": "it is", "false": "it is not"}}}
        self.assertEqual(Q.request_body("m", {"any": ["json"]}, Q.parse_questions(full)),
                         {"model": "m", "state": {"any": ["json"]}, "questions": full})

    def test_a_malformed_question_is_refused_before_anything_is_asked(self):
        noul = {"type": "noul", "instructions": "x"}
        bad = [None, [], {}, {"a": "x"}, {"a": {"type": "noul"}}, {"a": {"type": "noul", "instructions": " "}},
               {"a": {"type": "bool", "instructions": "x"}}, {"a": noul | {"why": 1}}, {"a": noul | {"criteria": {"maybe": "x"}}},
               {"a": noul | {"criteria": ["x"]}},
               {"a": {"type": "choice", "instructions": "x", "criteria": {"only": None}}},
               {"a": {"type": "choice", "instructions": "x", "criteria": ["a", "b"]}},
               {"a": {"type": "choice", "instructions": "x", "criteria": {"a": 1, "b": None}}},
               {"a": {"type": "score", "instructions": "x", "criteria": ["one"]}},
               {"a": {"type": "score", "instructions": "x", "criteria": [str(i) for i in range(11)]}},
               {str(i): noul for i in range(65)}]
        for raw in bad:
            with self.assertRaises(typed.InvalidQuestion, msg=str(raw)[:80]):
                Q.parse_questions(raw)

    def test_a_state_that_is_empty_too_long_or_not_json_is_refused_never_cut(self):
        asked = Q.parse_questions(ASK)
        for state in (None, "", "x" * Q.MAX_BYTES, {1, 2}, float("nan")):
            with self.assertRaises(typed.InvalidQuestion, msg=str(state)[:20]):
                Q.request_body("m", state, asked)
        with self.assertRaises(typed.InvalidQuestion):      # built in code, held to the same limits
            Q.request_body("m", "s", {"a": typed.Choice("x", {"only": None})})


class Answers(unittest.TestCase):
    def test_the_published_examples_parse_and_read_by_type(self):
        r = Q.parse_reply(Q.parse_questions(ASK), LLAMA)
        self.assertEqual((r.choice("route").value, r.noul("angry").value, r.score("urgency").value), ("billing", True, 2))
        self.assertEqual((r.model, r.tokens_in, r.tokens_out), ("openjev", 239, 0))
        with self.assertRaises(typed.InvalidAnswer):
            r.noul("route")
        self.assertEqual(Q.parse_reply(Q.parse_questions(OLLAMA_ASK), OLLAMA).choice("label").value, "bug")

    def test_confidence_is_one_formula_whoever_answers(self):
        r = Q.parse_reply(Q.parse_questions(ASK), LLAMA)
        self.assertAlmostEqual(r.choice("route").confidence, 0.9997, places=4)       # llama.cpp reports the same
        self.assertAlmostEqual(r.score("urgency").confidence, 0.673, places=3)
        self.assertAlmostEqual(r.noul("angry").confidence, 0.2656, places=4)
        o = Q.parse_reply(Q.parse_questions(OLLAMA_ASK), OLLAMA).choice("label")
        self.assertAlmostEqual(o.confidence, 0.96715, places=4)                      # Ollama reports 0.8906
        # the worked values of docs/prd/JEVV.md R2
        self.assertAlmostEqual(Q.confidence([0.9, 0.1]), 0.8)
        self.assertAlmostEqual(Q.confidence([0.85, 0.05, 0.05, 0.05]), 0.8)
        self.assertAlmostEqual(Q.level_confidence([0, 0.05, 0.15, 0.70, 0.10]), 0.708, places=3)
        self.assertEqual((Q.confidence([0.5, 0.5]), Q.confidence([1.0, 0.0]), Q.level_confidence([1.0, 0.0, 0.0])), (0, 1, 1))

    def test_an_answer_nobody_offered_is_no_answer(self):
        asked = Q.parse_questions(ASK)
        route, urgency = ("answers", "route"), ("answers", "urgency")
        bad = [None, [], {}, {"answers": {}}, {"answers": LLAMA["answers"] | {"extra": {}}},
               changed(LLAMA, *route, "choice", to="refunds"), changed(LLAMA, *route, "choice", to="shipping"),
               changed(LLAMA, *route, "choice", to=["billing"]), changed(LLAMA, *route, "type", to="noul"),
               changed(LLAMA, *route, "probabilities", to={"billing": 1.0}),
               changed(LLAMA, *route, "probabilities", "billing", to=0.5),
               changed(LLAMA, *route, "probabilities", "shipping", to=-0.1),
               changed(LLAMA, *urgency, "probabilities", "4", to=0.0), changed(LLAMA, *urgency, "probabilities", to=None)]
        bad += [changed(LLAMA, "answers", "angry", "noul", to=v) for v in (1.2, "0.5", True, None, float("nan"), float("inf"))]
        for raw in bad:
            with self.assertRaises(typed.InvalidAnswer, msg=str(raw)[:120]):
                Q.parse_reply(asked, raw)

    def test_the_response_is_the_same_shape_a_client_of_that_api_reads(self):
        asked = Q.parse_questions(ASK)
        doc = Q.reply_doc(asked, Q.parse_reply(asked, LLAMA))
        self.assertEqual(doc["answers"]["urgency"]["score"], 2.0858)
        self.assertEqual(doc["answers"]["urgency"]["legend"], LLAMA["answers"]["urgency"]["legend"])
        self.assertEqual(Q.parse_reply(asked, doc).answers, Q.parse_reply(asked, LLAMA).answers)


class Setting(unittest.TestCase):
    def test_the_hubs_own_setting_loads_and_makes_no_call(self):
        cfg = S.load_typed(common.load_fleet(), {})
        self.assertIn(cfg.mode, S.MODES)
        if cfg.mode == "off" or cfg.pin is None:
            with self.assertRaises(S.Unavailable):
                S.answer({"state": "s", "questions": ASK}, fleet=common.load_fleet(), env={}, post=self.fail)

    def test_only_a_pinned_model_that_takes_typed_questions_is_accepted(self):
        self.assertEqual(S.load_typed(fleet(), {}).pin.api, "systemone")
        for doc, why in ((fleet(model="other"), "not an ai_models.local pin"), (fleet(api=None), "needs a pin with api"),
                         (fleet(api="grpc"), "api must be one of"), (fleet(mode="decide"), "mode must be one of"),
                         (fleet(timeout_s=0), "timeout_s"), (fleet("https://api.example.com"), "loopback")):
            with self.assertRaises(common.JevError) as err:
                S.load_typed(doc, {})
            self.assertIn(why, str(err.exception))

    def test_a_container_reaches_the_node_by_name_and_nothing_else(self):
        self.assertEqual(S.load_typed(fleet(), {"OLLAMA_URL": "http://ollama:11434/"}).pin.endpoint, "http://ollama:11434")
        for url in ("http://192.168.1.4:11434", "https://ollama.com", "http://ollama.example.com:11434", "ollama:11434"):
            with self.assertRaises(common.JevError, msg=url):
                S.load_typed(fleet(), {"OLLAMA_URL": url})

    def test_status_says_why_not(self):
        def why(doc, **kw):
            got = S.status(doc, env={}, **kw)
            self.assertFalse(got["ready"])
            return got["reason"]
        self.assertIn("off", why(fleet(mode="off"), pin_problem=self.fail))
        self.assertIn("no decision model is pinned", why(fleet(model=""), pin_problem=self.fail))
        self.assertIn("not serving", why(fleet(), pin_problem=lambda pin: "not serving"))
        self.assertIn("not an ai_models.local pin", why(fleet(model="x")))
        self.assertEqual(S.status(fleet(), env={}, pin_problem=lambda pin: None),
                         {"ready": True, "mode": "shadow", "model": "decider", "reason": None})


class Server(http.server.BaseHTTPRequestHandler):
    """A node's model server, as far as this client sees it. `server.reply` is (status, body)."""

    def do_GET(self):
        self._send(200, {"models": [{"name": "decider:latest", "digest": self.server.digest}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, body, dict(self.headers)))
        if self.path == "/api/show":
            return self._send(200, {"modelfile": "FROM /models/blobs/sha256-" + "b" * 64})
        return self._send(*self.server.reply)

    def _send(self, status, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        """Quiet: the test reads `seen`."""


class Wire(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Server)
        self.server.seen, self.server.digest, self.server.reply = [], "a" * 64, (200, LLAMA)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def ask(self, state="secret-state ghp_abc /home/someone", **request):
        with contextlib.redirect_stderr(io.StringIO()):
            return S.answer({"state": state, "questions": ASK, **request}, fleet=fleet(self.url), root=self.root,
                            caller="test", env={})

    def records(self):
        path = self.root / S.LOG
        return [json.loads(ln) for ln in path.read_text().splitlines()] if path.exists() else []

    def test_one_question_goes_out_as_published_and_comes_back_typed(self):
        doc = self.ask()
        self.assertEqual(doc["answers"]["route"]["choice"], "billing")
        self.assertEqual((doc["jev"]["mode"], doc["jev"]["recorded"]), ("shadow", True))
        path, body, headers = self.server.seen[-1]
        self.assertEqual((path, body["model"], body["questions"]), ("/v1/systemone", "decider:latest", ASK))
        self.assertFalse({"authorization", "x-api-key", "cookie"} & {h.lower() for h in headers})

    def test_the_record_holds_digests_and_answers_and_only_its_owner_reads_it(self):
        doc = self.ask()
        [row] = self.records()
        self.assertEqual((row["decision_id"], row["outcome"], row["acted_on"], row["caller"], row["cost_usd"]),
                         (doc["jev"]["decision_id"], "answered", False, "test", 0))
        flat = json.dumps(row)
        for text in ("secret-state", "ghp_", "/home/", "Which team", "Is the customer", "route", "billing", "urgency"):
            self.assertNotIn(text, flat)
        kept = dict(zip(ASK, row["answers"]))
        self.assertEqual((row["questions"], kept["route"]["pick"]), (len(ASK), list(ASK["route"]["criteria"]).index("billing")))
        self.assertEqual(stat.S_IMODE(os.stat(self.root / S.LOG).st_mode), 0o600)

    def test_a_record_that_cannot_be_written_does_not_cost_the_answer(self):
        (self.root / ".fleet").write_text("a file where the folder goes")
        doc = self.ask()
        self.assertEqual((doc["answers"]["route"]["choice"], doc["jev"]["recorded"]), ("billing", False))

    def test_a_model_that_is_not_the_pinned_one_is_never_asked(self):
        self.server.digest = "c" * 64
        with self.assertRaises(S.Unavailable) as err:
            self.ask()
        self.assertIn("not the pinned", str(err.exception))
        self.assertNotIn("/v1/systemone", [path for path, _, _ in self.server.seen])

    def test_every_failure_is_one_of_two_exceptions_and_is_recorded(self):
        for reply, exc in (((501, {"error": "not a decision model"}), S.Unavailable), ((500, b""), S.Unavailable),
                           ((200, b"<html>"), typed.InvalidAnswer), ((200, b"\xff\xfe"), typed.InvalidAnswer),
                           ((200, {"answers": {}}), typed.InvalidAnswer)):
            self.server.reply = reply
            with self.assertRaises(exc, msg=str(reply)):
                self.ask()
        self.assertEqual([r["outcome"] for r in self.records()], ["Unavailable"] * 2 + ["InvalidAnswer"] * 3)
        with self.assertRaises(S.Unavailable):
            S.ask(S.load_typed(fleet("http://127.0.0.1:1"), {}).pin, "s", Q.parse_questions(ASK), timeout_s=1,
                  pin_problem=lambda pin: None)

    def test_a_server_that_is_not_a_model_server_is_no_answer_and_an_address_with_a_password_is_refused(self):
        pin = S.load_typed(fleet("http://127.0.0.1:1"), {}).pin
        for broken in (http.client.BadStatusLine("x"), http.client.IncompleteRead(b""), AttributeError("list")):
            with mock.patch("tools.jev.conflicts.local_pin_problem", side_effect=broken):
                self.assertIn("not a model server", S._pin_problem(pin))
        with self.assertRaises(S.JevError) as err:
            S.load_typed(fleet("http://127.0.0.1:1"), {"OLLAMA_URL": "http://svc:s3cret@localhost:11434"})
        self.assertNotIn("s3cret", str(err.exception))

    def test_a_caller_cannot_choose_the_model_or_send_what_is_not_read(self):
        self.assertEqual(self.ask(model="decider")["model"], "openjev")
        for extra in ({"model": "gpt"}, {"images": ["x"]}, {"stream": True}):
            with self.assertRaises(typed.InvalidQuestion, msg=str(extra)):
                self.ask(**extra)


class Package(unittest.TestCase):
    def test_the_types_import_the_standard_library_and_nothing_else(self):
        tree = ast.parse((HUB / "tools/jev/typed/questions.py").read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {("." * n.level) + (n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual({n for n in names if n.split(".")[0] not in sys.stdlib_module_names}, set())

    def test_mypy_strict_passes_and_a_misread_answer_does_not_type_check(self):
        if importlib.util.find_spec("mypy") is None:
            self.assertFalse(os.environ.get("CI"), "CI installs mypy (python-tests.yml)")
            self.skipTest("needs mypy")
        cmd = [sys.executable, "-m", "mypy", "--strict", "--follow-imports=silent", "--python-version", "3.12",
               "--explicit-package-bases", "--no-error-summary", "--cache-dir", os.devnull]
        with tempfile.TemporaryDirectory() as tmp:
            wrong = Path(tmp) / "wrong.py"
            wrong.write_text("from tools.jev.typed import Noul, Reply\n\n"
                             "def f(r: Reply) -> str:\n    return r.noul('a').value\n\nNoul(1)\n")
            env = os.environ | {"MYPYPATH": str(HUB)}
            good = subprocess.Popen([*cmd, "tools/jev/typed", "tools/jev/value", "tools/jev/decide"], cwd=HUB, env=env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            bad = subprocess.run([*cmd, str(wrong)], cwd=HUB, env=env, text=True, capture_output=True, check=False)
            out, _ = good.communicate()
        self.assertEqual((good.returncode, out), (0, ""))
        self.assertEqual(bad.stdout.count("error:"), 2, bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main()
