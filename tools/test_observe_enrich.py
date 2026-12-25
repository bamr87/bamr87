#!/usr/bin/env python3
"""observe_enrich.py: a preview writes nothing, a person's names stay, a run can be undone, and no secret or
prompt goes where it should not. A fake agents-observe with v0.9.12's write rules answers on loopback; no XE.

    python3 tools/test_observe_enrich.py
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import observe_enrich as oe  # noqa: E402

GHP = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0" * 2
NOW = int(time.time() * 1000)
HOUR = 3600_000

HUB = "a1111111-1111-2222-3333-444444444444"        # a hub worktree, filed under the worktree's folder
HOME = "b1111111-1111-2222-3333-444444444444"       # started in the home folder; its prompt holds a token
NAMED = "c1111111-1111-2222-3333-444444444444"      # a person named it, and filed it by hand
LIVE = "d1111111-1111-2222-3333-444444444444"       # running, and the hook has not named it yet
LOOSE = "e1111111-1111-2222-3333-444444444444"      # quiet, with no name and no project
BOT = "f1111111-1111-2222-3333-444444444444"        # the Grok bridge names its own
UNSEEN = "a2222222-1111-2222-3333-444444444444"     # its prompt never reached the hooks; the transcript has it
EMPTY = "b2222222-1111-2222-3333-444444444444"      # opened and closed again
NOTICE = "c2222222-1111-2222-3333-444444444444"     # only the harness wrote in it


def session(sid: str, cwd: str | None, project: str | None, slug: str | None, ago: int = 2 * HOUR, **kw) -> dict:
    return {"id": sid, "projectSlug": project, "slug": slug, "startCwd": cwd, "status": "active", "stoppedAt": None,
            "startedAt": NOW - 5 * HOUR, "lastActivity": NOW - ago, "agentClasses": ["claude-code"],
            "transcriptPath": f"/home/someone/.claude/projects/-x/{sid}.jsonl", "metadata": None, **kw}


def event(sid: str, ago: int, hook: str, agent: str = "", **payload) -> dict:
    return {"id": NOW - ago, "agentId": agent or sid, "hookName": hook, "timestamp": NOW - ago, "payload": payload}


def agent(aid: str, **kw) -> dict:
    return {"id": aid, "name": None, "description": None, "agentType": None, "agentClass": "claude-code", **kw}


def launch(sid: str, ago: int, aid: str, description: str) -> dict:
    return event(sid, ago, "PostToolUse", tool_name="Agent", tool_use_id=f"t-{aid}", tool_response={"agentId": aid},
                 tool_input={"description": description, "subagent_type": "general-purpose", "prompt": "…"})


SESSIONS = {s["id"]: s for s in (
    session(HUB, "/home/someone/bamr87/.fleet/wt/fix-it", "fix-it", f"fix/it:{HUB[:8]}:claude",
            metadata={"git": {"branch": "fix/it"}, "permission_mode": "auto"}),
    session(HOME, "/home/someone", "someone", f"HEAD:{HOME[:8]}:claude", metadata={"git": {"branch": "HEAD"}}),
    session(NAMED, "/home/someone/site", "my-own-pile", "The one that broke login"),
    session(LIVE, "/home/someone/site", "site", None, ago=60_000),
    session(LOOSE, "/Users/someone/work/bamr87-hub", None, None),
    session(BOT, "/home/someone", "grok-bot", "grok-bot", agentClasses=["grok-bot"], transcriptPath=None),
    *(session(sid, "/home/someone/site", "site", f"main:{sid[:8]}:claude", metadata={"git": {"branch": "main"}})
      for sid in (UNSEEN, EMPTY, NOTICE)),
)}
EVENTS = {
    HUB: [
        event(HUB, 4 * HOUR, "UserPromptSubmit", prompt="<ide_opened_file>The user opened /x</ide_opened_file>\nfix the adapter so that a long prompt is cut where a person would stop reading"),
        event(HUB, 3 * HOUR, "PreToolUse", "review", tool_name="Read", tool_use_id="r1", tool_input={"file_path": "/x"}),
        launch(HUB, 3 * HOUR - 1, "review", "Second read of PR 7"),
        event(HUB, 3 * HOUR - 2, "SubagentStop", "review", agent_type="general-purpose", model="claude-opus-5-5",
              last_assistant_message="It is sound."),
        event(HUB, 3 * HOUR - 3, "SubagentStop", "side", agent_type="", model="claude-haiku-5-5",
              last_assistant_message="yes, open the PR"),
        event(HUB, 3 * HOUR - 4, "SubagentStop", "summary", agent_type="",
              last_assistant_message="<summary>\n1. Primary Request and Intent: all of it</summary>"),
        event(HUB, 2 * HOUR + 1, "PostToolUse", tool_name="Bash", tool_use_id="p1",
              tool_input={"command": "gh pr create --fill"}, tool_response={"stdout": "https://github.com/bamr87/bamr87/pull/7\n"}),
        event(HUB, 2 * HOUR, "PostToolUse", tool_name="Bash", tool_use_id="p2",
              tool_input={"command": "gh issue view 9 -R bamr87/bamr87"}, tool_response={"stdout": "title"}),
    ],
    HOME: [event(HOME, 2 * HOUR, "UserPromptSubmit", prompt=f"use {GHP} to push")],
    NAMED: [event(NAMED, 2 * HOUR, "UserPromptSubmit", prompt="why does login fail")],
    LIVE: [event(LIVE, 70_000, "UserPromptSubmit", prompt="hello"),
           event(LIVE, 60_000, "PreToolUse", "busy", tool_name="Read", tool_use_id="l1", tool_input={})],
    LOOSE: [event(LOOSE, 2 * HOUR, "UserPromptSubmit", prompt="tidy the docs")],
    BOT: [event(BOT, 2 * HOUR, "UserPromptSubmit", prompt="hi")],
    UNSEEN: [event(UNSEEN, 2 * HOUR, "SessionStart")],
    EMPTY: [event(EMPTY, 2 * HOUR, "SessionStart")],
    NOTICE: [event(NOTICE, 2 * HOUR, "UserPromptSubmit", prompt="<task-notification>done</task-notification>")],
}
STATS = {UNSEEN: {"summary": {}, "prompts": [{"text": "<command-name>/clear</command-name>"}, {"text": "launch the game"}]}}
AGENTS = {
    HUB: [agent(HUB), agent("review"), agent("side"), agent("summary"), agent("mine", name="Watcher")],
    LIVE: [agent(LIVE), agent("busy")],
}


class Store:
    """What v0.9.12 does with a write (app/server/src/routes, storage/sqlite-adapter.ts)."""

    def __init__(self) -> None:
        self.sessions, self.events = copy.deepcopy(SESSIONS), copy.deepcopy(EVENTS)
        self.agents = {sid: copy.deepcopy(AGENTS.get(sid) or [agent(sid)]) for sid in SESSIONS}
        slugs = sorted({s["projectSlug"] for s in SESSIONS.values() if s["projectSlug"]})
        self.projects = [{"id": n, "slug": s, "name": s, "sessionCount": 1} for n, s in enumerate(slugs, 1)]
        self.writes: list[tuple[str, str, dict]] = []
        self.refuse = ""                # a path that answers 500
        self.before_write = None        # called once, when the first session is read back

    def agent(self, aid: str) -> dict | None:
        return next((a for rows in self.agents.values() for a in rows if a["id"] == aid), None)

    def get(self, path: str) -> tuple[int, object]:
        parts = [unquote(p) for p in path.strip("/").split("/")][1:]
        if parts == ["projects"]:
            return 200, self.projects
        if parts == ["sessions", "recent"]:
            return 200, list(self.sessions.values())
        if parts[0] == "agents":
            found = self.agent(parts[1])
            return (200, found) if found else (404, {"error": "Agent not found"})
        if parts[0] == "sessions" and parts[1] in self.sessions:
            if len(parts) == 2:
                if self.before_write:
                    self.before_write, act = None, self.before_write
                    act()
                return 200, self.sessions[parts[1]]
            found = {"events": self.events, "agents": self.agents, "transcript-stats": STATS}.get(parts[2], {})
            return (200, found[parts[1]]) if parts[1] in found else (404, {"error": "file_not_found"})
        return 404, {"error": "no"}

    def write(self, method: str, path: str, body: dict) -> tuple[int, object]:
        self.writes.append((method, path, body))
        if self.refuse and self.refuse in path:
            return 500, {"error": "no"}
        parts = [unquote(p) for p in path.strip("/").split("/")][1:]
        if (method, parts) == ("POST", ["projects"]):
            if any(p["slug"] == body["slug"] for p in self.projects):
                return 409, {"code": "SLUG_TAKEN"}
            self.projects.append({"id": len(self.projects) + 1, "sessionCount": 0, **body})
            return 201, self.projects[-1]
        if parts[0] == "agents":
            self.agent(parts[1]).update({oe.AGENT_FIELDS[k]: v for k, v in body.items()})
        elif parts[-1] == "metadata":
            row = self.sessions[parts[1]]
            row["metadata"] = merged(row["metadata"] or {}, body)
        else:
            if "slug" in body:
                if not body["slug"].strip():
                    return 400, {"error": "slug must not be empty"}
                self.sessions[parts[1]]["slug"] = body["slug"]
            if body.get("projectId"):
                self.sessions[parts[1]]["projectSlug"] = next(p["slug"] for p in self.projects if p["id"] == body["projectId"])
        return 200, {"ok": True}


def merged(old: dict, patch: dict) -> dict:
    """SQLite's json_patch (RFC 7396)."""
    out = dict(old)
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merged(out[k] if isinstance(out.get(k), dict) else {}, v) if isinstance(v, dict) else v
    return out


class Handler(BaseHTTPRequestHandler):
    store: Store

    def log_message(self, *_a):
        return

    def _answer(self, code: int, doc: object) -> None:
        raw = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        self._answer(*self.store.get(urlparse(self.path).path))

    def _write(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._answer(*self.store.write(self.command, urlparse(self.path).path, body))

    do_POST = do_PATCH = _write


class EnrichCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self.store = Handler.store = Store()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        env = mock.patch.dict(os.environ, {
            "AGENTS_OBSERVE_URL": f"http://127.0.0.1:{self.httpd.server_address[1]}/api", "AGENTS_OBSERVE_TEXT": "1",
            "XDG_STATE_HOME": tmp.name, "DASH_AI_LEDGER": f"{tmp.name}/ledger.json"})
        env.start()
        self.addCleanup(env.stop)

    def run_tool(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = oe.main(list(args))
        return code, out.getvalue()

    def journal(self) -> list[dict]:
        return oe.State().rows()

    def by(self, sid: str) -> dict:
        return self.store.sessions[sid]


class Plan(EnrichCase):
    def test_a_preview_writes_nothing_and_leaves_no_state(self):
        for args in ((), ("--window", "all", "--full"), ("--json",)):
            code, out = self.run_tool(*args)
            self.assertEqual(code, 0, out)
        self.assertEqual(self.store.writes, [])
        self.assertEqual(list(self.state.iterdir()), [])

    def test_a_session_gets_its_repo_a_title_and_what_it_worked_on(self):
        (self.state / "ledger.json").write_text(json.dumps({"runs": {HUB: {"loop": "hub/repo-scout", "item": "x", "cost": 4}}}))
        code, out = self.run_tool("--apply")
        self.assertEqual(code, 0, out)
        row = self.by(HUB)
        self.assertEqual(row["projectSlug"], "bamr87")
        self.assertRegex(row["slug"], r"^fix the adapter so that a long prompt is cut .*… · bamr87@fix/it$")
        self.assertLessEqual(len(row["slug"].split(" · ")[0]), oe.TITLE_PROMPT)
        self.assertEqual(row["metadata"], {
            "git": {"branch": "fix/it"}, "permission_mode": "auto",         # what was there is still there
            "harness": {"repo": "bamr87", "worktree": "fix-it", "host": "xe", "runtime": "Claude Code",
                        "pull_requests": ["bamr87/bamr87#7"], "run": {"loop": "hub/repo-scout", "item": "x"}}})

    def test_a_session_without_a_stored_prompt_says_what_is_known(self):
        self.run_tool("--apply")
        self.assertEqual(self.by(UNSEEN)["slug"], "launch the game · site@main")
        self.assertEqual(self.by(EMPTY)["slug"], "(nothing asked) · site@main")
        self.assertEqual(self.by(NOTICE)["slug"], SESSIONS[NOTICE]["slug"])     # something ran; what is not known

    def test_a_home_folder_is_no_repository_and_a_detached_head_is_no_branch(self):
        self.run_tool("--apply")
        self.assertEqual(self.by(HOME)["projectSlug"], oe.NO_REPO)
        self.assertIn({"slug": "no-repo", "name": "No repository"}, [b for m, p, b in self.store.writes if m == "POST"])
        self.assertNotIn("HEAD", self.by(HOME)["slug"])

    def test_a_second_run_finds_nothing_to_do(self):
        self.run_tool("--apply")
        n = len(self.store.writes)
        code, out = self.run_tool("--apply")
        self.assertEqual((code, len(self.store.writes)), (0, n), out)
        self.assertIn("wrote nothing", out)

    def test_what_a_person_named_or_filed_stays(self):
        self.run_tool("--apply", "--parts", ",".join(oe.PARTS))
        self.assertEqual((self.by(NAMED)["slug"], self.by(NAMED)["projectSlug"]), ("The one that broke login", "my-own-pile"))
        self.assertEqual(self.store.agent("mine")["name"], "Watcher")
        self.assertEqual((self.by(BOT)["slug"], self.by(BOT)["projectSlug"]), ("grok-bot", "grok-bot"))

    def test_a_running_session_is_left_for_the_hook_to_name_first(self):
        """The hook records the branch only while the session has no name (v0.9.12 routes/events.ts, step 7)."""
        self.run_tool("--apply", "--changed")
        self.assertIsNone(self.by(LIVE)["slug"])
        self.assertIsNone(self.store.agent("busy")["name"])         # still working: its model is not known yet
        self.assertNotIn(LIVE, oe.State().seen())                   # so it is read again next time

    def test_a_session_with_no_project_is_filed_only_when_asked(self):
        self.run_tool("--apply")
        self.assertIsNone(self.by(LOOSE)["projectSlug"])
        self.assertEqual(self.by(LOOSE)["slug"], "tidy the docs · bamr87")
        self.run_tool("--apply", "--parts", "unassigned")
        self.assertEqual(self.by(LOOSE)["projectSlug"], "bamr87")   # bamr87-hub is the hub under another name

    def test_subagents_are_called_by_their_task_and_claude_codes_own_calls_say_so(self):
        self.run_tool("--apply")
        got = {a["id"]: a for a in self.store.agents[HUB]}
        self.assertEqual(got["review"]["name"], "Second read of PR 7 (general-purpose, Opus 5.5)")
        self.assertEqual((got["review"]["description"], got["review"]["agentType"]), ("Second read of PR 7", "general-purpose"))
        self.assertEqual(got["side"]["name"], "side call · yes, open the PR (Haiku 5.5)")
        self.assertIsNone(got["side"]["agentType"])
        self.assertEqual(got["summary"]["name"], "side call · compaction summary")
        self.assertIsNone(got[HUB]["name"])                         # the main agent is the session

    def test_a_token_in_a_prompt_does_not_reach_a_title_or_the_journal(self):
        self.run_tool("--apply")
        self.assertIn("to push", self.by(HOME)["slug"])
        self.assertNotIn(GHP, json.dumps(self.store.writes) + json.dumps(self.journal()))

    def test_with_text_off_no_word_of_a_prompt_or_an_answer_is_written(self):
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_TEXT": "0"}):
            code, out = self.run_tool("--apply")
        self.assertEqual(code, 0, out)
        sent = json.dumps(self.store.writes)
        for word in ("adapter", "Second read", "open the PR", "to push"):
            self.assertNotIn(word, sent)
        self.assertEqual(self.by(HUB)["slug"], SESSIONS[HUB]["slug"])
        self.assertEqual(self.store.agent("review")["name"], "general-purpose, Opus 5.5")


class Writing(EnrichCase):
    def test_undo_puts_a_run_back_and_says_what_it_cannot(self):
        self.run_tool("--apply", "--parts", ",".join(oe.PARTS))
        run = self.journal()[0]["run"]
        self.assertIn(run, self.run_tool("--runs")[1])
        n = len(self.store.writes)
        code, out = self.run_tool("--undo", run)
        self.assertEqual((code, len(self.store.writes)), (0, n))
        self.assertIn("nothing was written", out)
        self.by(HUB)["slug"] = "named by hand since"
        code, out = self.run_tool("--undo", run, "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.by(HUB), {**SESSIONS[HUB], "slug": "named by hand since"})
        self.assertEqual(self.by(HOME), SESSIONS[HOME])
        self.assertEqual(self.store.agents, {sid: AGENTS.get(sid) or [agent(sid)] for sid in SESSIONS})
        self.assertIn("changed since, left alone", out)
        self.assertIn("cannot take a project away", out)
        self.assertEqual((self.by(LOOSE)["projectSlug"], self.by(LOOSE)["slug"]), ("bamr87", LOOSE[:8]))

    def test_a_value_that_moves_between_the_read_and_the_write_is_left_alone(self):
        self.store.before_write = lambda: [s.update(slug="renamed just now") for s in self.store.sessions.values()]
        code, out = self.run_tool("--apply", "--parts", "titles")
        self.assertEqual((code, self.store.writes), (0, []), out)
        self.assertIn("the value changed after it was read", out)

    def test_a_refused_write_fails_the_run_and_is_tried_again(self):
        self.store.refuse = f"/sessions/{HUB}"
        code, out = self.run_tool("--apply", "--changed")
        self.assertEqual(code, 1, out)
        self.assertIn(f"failed: title {HUB[:12]}", out)
        self.assertIn(HUB, {r["session"] for r in self.journal()})  # noted before it was tried
        self.assertEqual(self.store.agent("side")["name"], "side call · yes, open the PR (Haiku 5.5)")
        self.assertNotIn(HUB, oe.State().seen())
        self.store.refuse = ""
        self.assertEqual(self.run_tool("--apply", "--changed")[0], 0)
        self.assertEqual(self.by(HUB)["projectSlug"], "bamr87")

    def test_changed_skips_a_session_that_did_nothing_since(self):
        self.run_tool("--apply", "--changed")
        self.by(HOME)["slug"] = f"main:{HOME[:8]}:claude"
        self.assertIn("wrote nothing", self.run_tool("--apply", "--changed")[1])
        self.by(HOME)["lastActivity"] += 1
        self.assertIn("wrote 1 title", self.run_tool("--apply", "--changed")[1])

    def test_only_its_own_writes_and_only_over_loopback(self):
        for method, path in (("DELETE", f"/sessions/{HUB}"), ("POST", "/sessions/bulk-delete"), ("POST", "/events"),
                             ("PATCH", "/projects/1"), ("PATCH", f"/sessions/{HUB}/events")):
            with self.assertRaises(oe.EnrichError, msg=path):
                oe.send(method, path, {})
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_URL": "http://192.0.2.7:4981/api"}), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("it called out")):
            with self.assertRaisesRegex(oe.EnrichError, "not a loopback address"):
                oe.send("PATCH", f"/sessions/{HUB}", {"slug": "x"})
        self.assertEqual(self.store.writes, [])

    def test_two_runs_do_not_write_at_once(self):
        with oe.State():
            code, out = self.run_tool("--apply")
        self.assertEqual((code, self.store.writes), (1, []))
        self.assertIn("another run is writing now", out)

    def test_two_runs_in_one_second_have_their_own_ids(self):
        with mock.patch("time.strftime", return_value="20260101T000000"):
            self.run_tool("--apply", "--parts", "titles")
            self.run_tool("--apply", "--parts", "metadata")
        self.assertEqual({r["run"]: r["kind"] for r in self.journal()},
                         {"20260101T000000": "title", "20260101T000000-2": "metadata"})

    def test_the_journal_is_the_owners_only(self):
        self.run_tool("--apply")
        self.assertEqual(oe.State().dir.stat().st_mode & 0o777, 0o700)

    def test_a_store_that_is_down_or_a_wrong_run_is_an_error_not_a_trace(self):
        with mock.patch.dict(os.environ, {"AGENTS_OBSERVE_URL": "http://127.0.0.1:9/api"}):
            code, out = self.run_tool("--apply")
        self.assertEqual(code, 1)
        self.assertIn("not reachable", out)
        code, out = self.run_tool("--undo", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no run nope", out)


class Rules(unittest.TestCase):
    def test_hook_made_names(self):
        for slug, made in ((None, True), ("", True), (f"feat/a:b:{HUB[:8]}:claude", True), (f"main:{HUB[:8]}", True),
                           (f"moonlit-parrot-of-{HUB}", True), (HUB[:8], True), ("grok-bot", False), ("deploy: friday", False),
                           ("main:deadbeef:claude", False), ("bamr87@main · fix it", False)):
            self.assertIs(oe.hook_made(slug or "", HUB), made, slug)

    def test_a_remote_is_an_address_without_its_login(self):
        want = "https://github.com/bamr87/bamr87"
        for remote in ("https://github.com/bamr87/bamr87.git", "git@github.com:bamr87/bamr87.git",
                       f"https://someone:{GHP}@github.com/bamr87/bamr87", "ssh://git@github.com:22/bamr87/bamr87.git/"):
            self.assertEqual(oe.web_address(remote), want, remote)
        for local in ("", "/srv/git/x.git", "../x", "file:///srv/x.git"):
            self.assertEqual(oe.web_address(local), "", local)

    def test_a_merge_patch_turns_one_document_into_the_other(self):
        old = {"a": 1, "b": {"c": 1, "d": [1]}, "e": 2}
        for new in ({}, {"a": 1}, {"a": 2, "b": {"c": 1, "d": [1, 2]}}, {"b": {"x": {"y": 1}}, "e": 2}, old):
            self.assertEqual(merged(old, oe.merge_patch(old, new)), new)
        self.assertEqual(oe.merge_patch(old, copy.deepcopy(old)), {})

    def test_model_names(self):
        for model, want in (("claude-opus-5-5", "Opus 5.5"), ("claude-fable-5", "Fable 5"), ("", ""),
                            ("claude-haiku-4-5-20251001", "Haiku 4.5"), ("qwen3-8b-cc", "qwen3-8b-cc")):
            self.assertEqual(oe.model_name(model), want)

    def test_git_finds_the_checkout_behind_a_worktree_a_folder_and_a_submodule(self):
        run = lambda *a: subprocess.run(  # noqa: E731
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "protocol.file.allow=always", *a],
            check=True, capture_output=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env, clear=True):
            top = Path(tmp).resolve()
            for name in ("lib", "app"):
                run("init", "-q", str(top / name))
                run("-C", str(top / name), "commit", "-q", "--allow-empty", "-m", "first")
            app = top / "app"
            run("-C", str(app), "submodule", "add", "-q", str(top / "lib"), "projects/lib")
            run("-C", str(app), "worktree", "add", "-q", str(top / "elsewhere"))
            run("-C", str(app / "projects/lib"), "worktree", "add", "-q", str(top / "lib-wt"))
            (app / "src").mkdir()
            for folder, want in ((app / "src", app), (top / "elsewhere", app), (app / "projects/lib", app / "projects/lib"),
                                 (top / "lib-wt", app / "projects/lib")):
                self.assertEqual(oe.Repos._root(str(folder)), str(want), folder)
            for folder in (top, top / "gone", "relative", ""):
                self.assertEqual(oe.Repos._root(str(folder)), "", folder)


if __name__ == "__main__":
    unittest.main(verbosity=2)
