#!/usr/bin/env python3
"""Tests for jevv's direction (tools/jev/decide/): who should act on a CI failure, an issue, a command and a
prompt; the skill router over the hub's real skills; the record a hook writes (classes, sizes and digests,
never text); the real hook process, its silence on error and its time; the replay; and the queue.

    python3 tools/test_jev_decide.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.jev.decide import cli, engine, journal, replay, skills  # noqa: E402

HOOK = ROOT / ".claude" / "hooks" / "jevv_direction.py"
SECRET = "sk-" + "ant-" + "Zq9" * 12       # planted: must never reach a record
ROUTER = skills.Router(skills.load(ROOT))


def bash(command: str, *, out: str = "", error: str | None = None, session: str = "s1") -> dict:
    base = {"session_id": session, "tool_name": "Bash", "tool_input": {"command": command}}
    if error is not None:
        return {**base, "hook_event_name": "PostToolUseFailure", "error": error}
    return {**base, "hook_event_name": "PostToolUse", "tool_response": {"stdout": out, "stderr": ""}}


def prompt(text: str) -> dict:
    return {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": text}


class CiFailures(unittest.TestCase):
    def to(self, **event) -> str:
        return engine.ci(**event).to

    def test_each_kind_of_cause_goes_to_whoever_can_act_on_it(self):
        self.assertEqual(self.to(cause="usage-limit"), "wait")
        self.assertEqual(self.to(cause="auth"), "person")
        self.assertEqual(self.to(cause="lockfile-sync"), "script")
        self.assertEqual(self.to(cause="test", evidence="AssertionError: 3 != 4"), "agent")
        self.assertEqual(self.to(cause="a-cause-added-later"), "agent")

    def test_waiting_is_advised_only_for_what_waiting_clears(self):
        self.assertIn("clears by itself", engine.ci(cause="usage-limit").why)
        quota = engine.ci(cause="quota")
        self.assertEqual(quota.to, "wait")
        self.assertIn("until what holds it is freed", quota.why)
        for cause in ("budget-cap", "turn-limit"):
            capped = engine.ci(cause=cause)
            self.assertEqual((capped.to, capped.rule), ("agent", "ci.capped"))
            self.assertIn("waiting does not change that", capped.why)

    def test_a_flake_is_run_again_once_and_then_read_by_an_agent(self):
        self.assertEqual(self.to(cause="infra"), "rerun")
        self.assertEqual(self.to(cause="infra", attempt=2), "agent")
        self.assertEqual(self.to(cause="infra", failures=2), "agent")
        self.assertEqual(self.to(cause="exit-code", evidence="Failed to install browsers"), "rerun")

    def test_a_failing_test_that_names_a_stale_file_and_its_command_is_a_script(self):
        self.assertEqual(self.to(cause="test", evidence="openapi.json is stale: run `python3 tools/gen.py --write`"), "script")
        self.assertEqual(self.to(cause="test", evidence="the cache is stale"), "agent")

    def test_a_break_on_the_default_branch_is_not_this_branch_s_and_a_long_streak_needs_a_stronger_agent(self):
        self.assertEqual(engine.ci(cause="test", on_main=True).rule, "ci.base-red")
        self.assertEqual(engine.ci(cause="auth", on_main=True).to, "person")
        self.assertEqual(engine.ci(cause="test", failures=5).tier, "deep")

    def test_a_workflow_s_skill_is_named_only_for_who_can_use_it(self):
        self.assertEqual(engine.ci(cause="test", workflow=".github/workflows/drift-check.yml").skills, ("drift-report",))
        self.assertEqual(engine.ci(cause="auth", workflow=".github/workflows/drift-check.yml").skills, ())


class Issues(unittest.TestCase):
    def test_the_pipeline_s_own_state_decides_before_any_word_in_the_text(self):
        self.assertEqual(engine.issue(title="needs Amr", stage="in-pr").to, "wait")
        self.assertEqual(engine.issue(title="x", open_blockers=2).rule, "issue.blocked-by")
        self.assertEqual(engine.issue(title="x", stage="hold").to, "person")
        self.assertEqual(engine.issue(title="x", human_gaps=["choose a licence"]).rule, "issue.human-gap")

    def test_what_only_the_owner_can_do_goes_to_the_owner(self):
        for title in ("security: secret scanning is disabled", "AUTO_PR_GITHUB_TOKEN rejected at checkout",
                      "protect main (needs Amr)"):
            self.assertEqual(engine.issue(title=title).to, "person", title)
        for title in ("Decide the default zoom from the graph's size", "fix: deploy step prints the wrong URL",
                      "docs: name the token variable"):
            self.assertEqual(engine.issue(title=title).to, "agent", title)

    def test_the_size_picks_the_agent_and_too_large_is_a_person_s_split(self):
        self.assertEqual(engine.issue(title="typo", type="docs", size="size:s").tier, "fast")
        self.assertEqual(engine.issue(title="add export", type="feature", size="size:l").tier, "deep")
        self.assertEqual(engine.issue(title="rewrite", size="size:xl").rule, "issue.split")
        self.assertEqual(engine.issue(title="XSS in search", type="security", size="size:s").rule, "issue.security")


class Events(unittest.TestCase):
    def test_a_wrong_event_names_the_field(self):
        for event, word in (({}, "kind"), ({"kind": []}, "kind"), ({"kind": {}}, "kind"), ({"kind": "ci", "cause": 3}, "cause"), ({"kind": "ci", "attempt": True}, "attempt"),
                            ({"kind": "ci", "colour": "red"}, "colour"), ({"kind": "issue"}, "title"),
                            ({"kind": "issue", "title": "x", "human_gaps": [1]}, "human_gaps")):
            with self.assertRaisesRegex(engine.InvalidEvent, word):
                engine.decide(event)

    def test_every_decision_is_one_of_the_offered_takers_and_free_ones_cost_nothing(self):
        doc = engine.decide({"kind": "ci", "cause": "infra"}).doc()
        self.assertEqual((doc["schema"], doc["to"], doc["cost_usd"]), (engine.SCHEMA, "rerun", 0))
        self.assertIsNone(engine.decide({"kind": "ci", "cause": "auth"}).doc()["cost_usd"])

    def test_the_hook_s_modules_need_only_the_standard_library(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from tools.jev.decide import engine, journal, skills; "
                "print(sorted({m.split('.')[0] for m in sys.modules} - set(sys.stdlib_module_names)))")
        out = subprocess.run([sys.executable, "-S", "-c", code, str(ROOT)], capture_output=True, text=True, check=True).stdout
        self.assertEqual([m for m in eval(out) if m not in ("tools", "__main__")], [])  # noqa: S307  our own list


class Skills(unittest.TestCase):
    def best(self, text: str) -> list[str]:
        return [m.name for m in ROUTER.match(text)]

    def test_every_name_the_rules_use_is_a_registered_skill(self):
        names = {s.name for s in ROUTER.skills}
        self.assertGreater(len(names), 30)
        for used in (skills.CUES, engine.CI_SKILLS.values()):
            self.assertLessEqual(set(used), names)

    def test_a_named_skill_wins_then_a_quoted_phrase_then_a_cue(self):
        self.assertEqual(self.best("run /drift-report please"), ["drift-report"])
        self.assertEqual(self.best("use ux-evolve, then add it to the backlog item list"), ["ux-evolve"])
        self.assertEqual(self.best("What's in the issue queue?"), ["issue-pipeline"])
        self.assertEqual(self.best("file this as a backlog item."), ["future-features"])
        self.assertEqual(self.best("validate that every page works in the browser"), ["verify-feature"])

    def test_ordinary_messages_and_paths_match_nothing(self):
        for text in ("yes, both", "fix all five, in order", "why is the sky blue?", "weekly numbers look fine",
                     "open .claude/skills/ux-evolve/SKILL.md", "", "commit, push and open the PR"):
            self.assertEqual(self.best(text), [], text)

    def test_only_the_start_of_a_long_paste_is_read(self):
        self.assertEqual(self.best("x " * skills.HEAD_CHARS + "file this as a backlog item"), [])


class Records(unittest.TestCase):
    def see(self, event: dict) -> journal.Seen:
        seen = journal.observe(event, lambda: ROUTER)
        assert seen is not None
        return seen

    def test_a_record_holds_classes_sizes_and_digests_and_never_the_text(self):
        names = frozenset(s.name for s in ROUTER.skills)
        for event in (bash(f"curl -H 'x: {SECRET}' https://example.test/private-name", out=f"token={SECRET}"),
                      bash(f"git push https://u:{SECRET}@example.test/r", error=f"Exit code 1\nfatal: {SECRET}"),
                      prompt(f"validate the console with {SECRET}"),
                      {"session_id": SECRET, "hook_event_name": "PostToolUse", "tool_name": f"mcp__{SECRET}__x",
                       "tool_input": {"q": SECRET}, "tool_response": [{"text": SECRET}]}):
            seen = self.see(event)
            whole = json.dumps(seen.record) + seen.text
            for word in (SECRET, "example.test", "private-name"):
                self.assertNotIn(word, whole)
            self.assertEqual(replay.strays(seen.record, names), [])

    def test_ordinary_work_is_recorded_and_says_nothing(self):
        for event in (bash("git status", out="clean"), bash("npm test", error="Exit code 1\nboom"), prompt("yes, go on")):
            seen = self.see(event)
            self.assertEqual((seen.text, seen.record["spoke"]), ("", False))
        self.assertEqual(self.see(bash("cat big.txt", out="x" * 30_000)).record["rule"], "command.large-output")

    def test_it_speaks_only_for_a_skill_and_says_it_is_advice(self):
        skill = self.see(prompt("file this as a backlog item")).text
        self.assertIn("`future-features`", skill)
        self.assertTrue(skill.startswith(journal.PREFIX))
        for line in ("tools/check-drift.sh", "grep -rn 'check-drift' docs/missing"):
            self.assertEqual(self.see(bash(line, error="Exit code 1\n✗ stale")).text, "", line)
        self.assertEqual(self.see(prompt("run /drift-report")).text, "", "the person already named it")

    def test_a_refusal_goes_to_the_person_and_an_event_it_does_not_cover_has_no_record(self):
        refused = self.see(bash("rm -rf x", error="Permission for this action was denied by the auto mode classifier"))
        self.assertEqual((refused.decision.to, refused.text), ("person", ""))
        self.assertIsNone(journal.observe({"hook_event_name": "Stop"}, lambda: ROUTER))
        ran = self.see(bash("npm run deploy", error="Exit code 1\nthe push was denied by the host"))
        self.assertEqual(ran.decision.to, "self", "it ran: its output is not a refusal")

    def test_the_month_s_file_is_owner_only_lives_in_the_main_checkout_and_survives_a_torn_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            main, tree = Path(tmp) / "hub", Path(tmp) / "wt"
            (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
            tree.mkdir()
            (tree / ".git").write_text(f"gitdir: {main}/.git/worktrees/wt\n")
            path = journal.file_for(tree, dt.datetime(2026, 12, 24, tzinfo=dt.timezone.utc))
            self.assertEqual(path, main / ".fleet" / "direction" / "2026-12.jsonl")
            self.assertTrue(journal.append(path, self.see(bash("git status")).record))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with path.open("a") as fh:
                fh.write('{"torn": \n[1]\n')
            self.assertEqual(journal.summary(journal.read(path))["transactions"], 1)
        self.assertEqual(journal.summary(journal.read(path))["transactions"], 0, "a missing file has no records")


class Hook(unittest.TestCase):
    """The process Claude Code starts, in a throwaway checkout, so no real record is written."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for rel in (".claude/hooks/jevv_direction.py", ".claude/skills/drift-report/SKILL.md",
                    ".claude/commands/future-features.md", "tools/jev/__init__.py", "tools/jev/decide/__init__.py",
                    "tools/jev/decide/engine.py", "tools/jev/decide/journal.py", "tools/jev/decide/skills.py"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_bytes((ROOT / rel).read_bytes())

    def run_hook(self, stdin: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(self.root / ".claude/hooks/jevv_direction.py")], input=stdin,
                              capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "", **env})

    def rows(self) -> list[dict]:
        return [r for p in self.root.glob(".fleet/direction/*.jsonl") for r in journal.read(p)]

    def test_it_records_every_event_and_speaks_in_the_shape_claude_code_reads(self):
        self.assertEqual(self.run_hook(json.dumps(bash("git status", out="ok"))).stdout, "")
        said = json.loads(self.run_hook(json.dumps(prompt("file this as a backlog item"))).stdout)["hookSpecificOutput"]
        self.assertEqual(said["hookEventName"], "UserPromptSubmit")
        self.assertIn("future-features", said["additionalContext"])
        self.assertEqual([r["rule"] for r in self.rows()], ["command.ok", "prompt.skill"])

    def test_it_never_fails_a_session_and_can_be_switched_off(self):
        for stdin in ("", "not json", "[]", '{"hook_event_name": "PostToolUse"}'):
            got = self.run_hook(stdin)
            self.assertEqual((got.returncode, got.stdout, got.stderr), (0, "", ""), stdin)
        before = len(self.rows())
        self.run_hook(json.dumps(bash("git status")), JEVV_DIRECTION="0")
        self.assertEqual(len(self.rows()), before)
        (self.root / ".fleet" / "direction").chmod(0o500)
        self.assertEqual(self.run_hook(json.dumps(bash("git status"))).returncode, 0)
        (self.root / ".fleet" / "direction").chmod(0o700)

    def test_its_own_work_fits_the_hub_s_hook_budget(self):
        """50 ms (_data/fleet.yml hook_budget_ms), over what starting this Python costs anyway; the best of five."""
        def best(argv: list[str], stdin: str) -> float:
            took = []
            for _ in range(5):
                start = time.perf_counter()
                subprocess.run(argv, input=stdin, capture_output=True, text=True, check=True)
                took.append((time.perf_counter() - start) * 1000)
            return min(took)
        hook = best([sys.executable, str(self.root / ".claude/hooks/jevv_direction.py")], json.dumps(prompt("explore the console")))
        self.assertLess(hook - best([sys.executable, "-c", "pass"], ""), 50)

    def test_the_settings_run_it_for_every_prompt_and_tool_call_and_no_command_waits_for_it(self):
        hooks = json.loads((ROOT / ".claude" / "settings.json").read_text())["hooks"]
        for event, background in (("UserPromptSubmit", False), ("PostToolUse", True), ("PostToolUseFailure", True)):
            entry = next(h for m in hooks[event] for h in m["hooks"] if HOOK.name in h["command"])
            self.assertEqual(bool(entry.get("async")), background, event)
            self.assertNotIn("matcher", hooks[event][0], "every tool")


class ReplayAndQueue(unittest.TestCase):
    def test_a_replay_counts_a_resumed_session_s_history_once_and_writes_nothing(self):
        rows = [{"type": "user", "uuid": "u1", "sessionId": "s", "message": {"content": "file this as a backlog item"}},
                {"type": "user", "uuid": "u2", "sessionId": "s", "isMeta": True, "message": {"content": "injected"}},
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                                                              "input": {"command": "git status"}}]}},
                {"type": "user", "uuid": "u3", "sessionId": "s", "toolUseResult": {"stdout": "ok", "stderr": ""},
                 "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "Read",
                                                              "input": {"file_path": "/x"}}]}},
                {"type": "user", "uuid": "u4", "sessionId": "s", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "t2", "is_error": True, "content": "File does not exist."}]}}]
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a", "b"):
                (Path(tmp) / f"{name}.jsonl").write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows) + "torn {")
            doc = replay.replay(ROOT, Path(tmp), workers=2)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["a.jsonl", "b.jsonl"])
        self.assertEqual((doc["transactions"], doc["kinds"], doc["spoke"]), (3, {"prompt": 1, "command": 2}, 1))
        self.assertEqual((doc["undecided"], doc["fields_with_foreign_text"]), (0, {}))
        self.assertEqual({r["label"]: r["failed"] for r in doc["commands"]}, {"git": 0, "read": 1})

    def test_the_queue_uses_the_pipeline_s_direction_and_decides_an_older_row_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(cli.queue(root, costs={})["available"])
            (root / "_data").mkdir()
            (root / "_data" / "issue_pipeline.yml").write_text(json.dumps({"generated_at": "2026-12-19", "backlog": [
                {"nwo": "o/r", "number": 1, "title": "x", "priority": "P2", "direction": "person//issue.owner"},
                {"nwo": "o/r", "number": 2, "title": "typo", "priority": "P1", "type": "docs", "size": "size:xs"},
                {"nwo": "o/r", "number": 3, "title": "y", "priority": "P1", "labels": ["needs-amr"]}]}))
            doc = cli.queue(root, costs={"issue": 7.62})
        self.assertEqual([(r["ref"], r["to"], r["tier"], r["cost_usd"]) for r in doc["rows"]],
                         [("o/r#2", "agent", "fast", 7.62), ("o/r#3", "person", "", None), ("o/r#1", "person", "", None)])
        self.assertEqual(doc["totals"], {"agent": 1, "person": 2})

    def test_asking_about_a_prompt_reads_the_real_skills(self):
        self.assertEqual(cli.ask({"kind": "prompt", "text": "file this as a backlog item"})["skills"], ["future-features"])
        with self.assertRaises(engine.InvalidEvent):
            cli.ask({"kind": "prompt", "text": 3})


if __name__ == "__main__":
    unittest.main(verbosity=2)
