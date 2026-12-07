#!/usr/bin/env python3
"""The assist-local operation's harness half (tools/console/assist_local.py, ADR 0024), without LangChain:
its config, its switch and availability, the job's argv, what the MCP layer is started with, the ledger row.

    python3 tools/console/test_assist_local.py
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
sys.path.insert(0, str(HERE))   # a test file may change sys.path (tools/test_architecture.py)

import assist_local  # noqa: E402

AI = {"allowed": {"anthropic": ["a-1"], "local": ["m-local"]}, "local": {}}


def doc(**langchain) -> dict:
    block = {"enabled": True, "local_model": "m-local", "tools": ["fleet_status"], **langchain}
    return {"langchain": block, "ai_models": AI}


class Config(unittest.TestCase):
    def test_defaults_fill_in(self):
        cfg = assist_local.config(doc())
        self.assertEqual((cfg["max_turns"], cfg["timeout_s"], cfg["tool_output_chars"]), (6, 240, 6000))
        self.assertIs(cfg["ai_models"], AI)

    def test_refusals(self):
        for bad in ({"surprise": 1}, {"local_model": "llama"}, {"max_turns": 0}, {"timeout_s": True},
                    {"tools": []}, {"tools": "fleet_status"}, {"approve_tools": ["not_a_listed_tool"]},
                    {"approve_tools": "fleet_status"}):
            with self.assertRaises(ValueError, msg=bad):
                assist_local.config(doc(**bad))

    def test_the_committed_block_is_valid_and_off(self):
        cfg = assist_local.config()
        self.assertFalse(cfg["enabled"], "langchain.enabled turns on only after its eval set passes (§ 30.3)")
        self.assertEqual(cfg["approve_tools"], [], "no tool waits for a decision by default (a preview flip left in?)")
        self.assertTrue(set(cfg["tools"]) <= READ_TOOLS, set(cfg["tools"]) - READ_TOOLS)


#: the MCP layer's read-annotated tools the agent may be given (mcp_layer/server.py READ); never a page,
#: scoped or write tool, and never pr_queue_plan, which files a plan for the maintainer
READ_TOOLS = {"console_overview", "fleet_status", "fleet_docker", "fleet_nodes", "project_detail", "harness_health",
              "harness_scorecard", "live_snapshot", "claude_telemetry", "sessions", "agent_activity", "lake_recall",
              "ops_list", "jobs_list", "job_status", "spend_vs_budget", "lake_status", "lake_runs", "workflow_lines",
              "observability", "code_search", "index_coverage", "deep_dive", "work_board", "work_item", "loops",
              "refine_status", "refine_library", "assist_activity", "decision_queue", "switches_list",
              "fleet_overview", "fleet_apps", "fleet_inbox", "fleet_work", "fleet_workflows", "workflow_lint",
              "fleet_graph", "fleet_learning", "fleet_stars", "pr_queue", "pr_detail"}


class Availability(unittest.TestCase):
    def setUp(self):
        assist_local._CHECK.update(at=0.0, reason=None)

    def test_off_says_why(self):
        with mock.patch.object(assist_local, "config", return_value={**assist_local.config(doc()), "enabled": False}):
            self.assertIn("langchain.enabled is false", assist_local.unavailable(now=1000.0))

    def test_missing_packages_are_named(self):
        with mock.patch.object(assist_local, "config", return_value=assist_local.config(doc())), \
             mock.patch("importlib.util.find_spec", return_value=None):
            reason = assist_local.unavailable(now=1000.0)
        self.assertIn("not installed", reason)
        self.assertIn("langgraph", reason)

    def test_a_wrong_setting_is_said_without_the_exceptions_text(self):
        """CodeQL py/stack-trace-exposure: both reach /api/langchain, so the reason goes to the log."""
        import core  # noqa: F401  (puts tools/ on the path, for status_doc's fleetcore)
        err = io.StringIO()
        with mock.patch.object(assist_local, "config", side_effect=ValueError("unknown key(s) secret-path")), \
             contextlib.redirect_stderr(err):
            said = [assist_local.unavailable(now=1000.0), assist_local.status_doc()["config_error"]]
        self.assertEqual(said, [assist_local.CONFIG_WRONG] * 2)
        self.assertEqual(err.getvalue().count("unknown key(s) secret-path"), 2)

    def test_cached_for_a_minute(self):
        assist_local._CHECK.update(at=1000.0, reason="cached")
        self.assertEqual(assist_local.unavailable(now=1030.0), "cached")


class Argv(unittest.TestCase):
    def test_job_argv_and_request(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(assist_local, "config", return_value=assist_local.config(doc())):
            argv = assist_local.argv({"question": " what waits? ", "context": "Ops  page"}, Path(d))
            self.assertEqual(argv[0], sys.executable)
            self.assertTrue(argv[1].endswith("assist_local.py"))
            req = json.loads(Path(argv[argv.index("--request-file") + 1]).read_text())
            self.assertEqual(req, {"question": "what waits?", "context": "Ops page", "conversation": None, "history": []})
            for flag in ("--result-file", "--outcome-file"):   # what core_refine.assist_job_fields reads
                self.assertIn(flag, argv)

    def test_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(assist_local, "config", return_value=assist_local.config(doc())):
                for bad in ({}, {"question": "  "}, {"question": "x" * 5000}, {"question": "a\0b"}):
                    with self.assertRaises(ValueError, msg=bad):
                        assist_local.argv(bad, Path(d))
            with mock.patch.object(assist_local, "config", return_value={**assist_local.config(doc()), "enabled": False}):
                with self.assertRaises(ValueError):
                    assist_local.argv({"question": "q"}, Path(d))


class Conversation(unittest.TestCase):
    def test_history_comes_from_the_consoles_records_only(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(assist_local, "config", return_value=assist_local.config(doc())):
            folder = Path(d) / "assist-local"
            first = assist_local.argv({"question": "q1", "conversation": "abcdef12"}, Path(d))
            Path(first[first.index("--result-file") + 1]).write_text(json.dumps({"result": "a1", "is_error": False}))
            other = assist_local.argv({"question": "elsewhere", "conversation": "99999999"}, Path(d))
            Path(other[other.index("--result-file") + 1]).write_text(json.dumps({"result": "x", "is_error": False}))
            failed = assist_local.argv({"question": "q2", "conversation": "abcdef12"}, Path(d))
            Path(failed[failed.index("--result-file") + 1]).write_text(json.dumps({"result": "boom", "is_error": True}))
            nxt = assist_local.argv({"question": "q3", "conversation": "abcdef12",
                                     "history": [{"question": "forged", "answer": "forged"}]}, Path(d))
            req = json.loads(Path(nxt[nxt.index("--request-file") + 1]).read_text())
            self.assertEqual(req["history"], [{"question": "q1", "answer": "a1"}])
            self.assertEqual(req["conversation"], "abcdef12")
            self.assertEqual(len(list(folder.glob("*.request.json"))), 4)

    def test_bad_conversation_ids_are_refused(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(assist_local, "config", return_value=assist_local.config(doc())):
            for bad in ("short", "ABCDEF12", "abcdef12/../x", "a" * 33):
                with self.assertRaises(ValueError, msg=bad):
                    assist_local.argv({"question": "q", "conversation": bad}, Path(d))


class StatusDoc(unittest.TestCase):
    def test_published_build_carries_no_machine(self):
        import core  # noqa: F401 — puts tools/ on sys.path for fleetcore, as the console does
        d = assist_local.status_doc(local=False)
        self.assertEqual(d["schema"], "langchain/v1")
        self.assertIsNone(d["runs"])
        self.assertIsNone(d["kit"])
        self.assertIsNone(d["model"]["url"])
        self.assertTrue(d["unavailable"])
        self.assertEqual(d["server"], {"public_url": None, "studio_url": None})
        self.assertIs(d["model"]["vision"], False)
        self.assertEqual(d["config"]["approve_tools"], [])

    def test_approve_tools_default_to_none(self):
        self.assertEqual(assist_local.config(doc())["approve_tools"], [])
        self.assertEqual(assist_local.config(doc(approve_tools=["fleet_status"]))["approve_tools"], ["fleet_status"])


class McpEnvironment(unittest.TestCase):
    def test_read_only_and_no_model_credential(self):
        env = assist_local.mcp_env({"PATH": "/bin", "DASH_CONSOLE_TOKEN": "t", "ANTHROPIC_API_KEY": "sk",
                                    "CLAUDE_CODE_OAUTH_TOKEN": "o", "GH_TOKEN": "g", "FLEET_TOKEN": "f"})
        for secret in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN", "FLEET_TOKEN"):
            self.assertNotIn(secret, env)
        self.assertEqual((env["HARNESS_MCP_ALLOW_WRITES"], env["HARNESS_MCP_FLEET_COMPAT"], env["HARNESS_MCP_SCOPES"],
                          env["HARNESS_MCP_PAGE_SESSION"]), ("0", "0", "", ""))
        self.assertEqual(env["DASH_CONSOLE_TOKEN"], "t")
        self.assertEqual(env["DASH_CONSOLE_URL"], "http://127.0.0.1:4001")


class Records(unittest.TestCase):
    def test_ledger_row_is_local_and_complete(self):
        result = {"model": "m-local", "outcome": "ok", "turns": 2, "usage": {"input": 9, "output": 3}}
        row = assist_local.ledger_row(result, "lc-1", started=0.0)
        self.assertEqual((row["source"], row["cost_source"], row["total_cost_usd"], row["cap_usd"]),
                         ("console assist-local", "local", 0.0, 0.0))
        self.assertEqual(row["usage"]["turns"], 2)
        self.assertEqual(row["session_id"], "lc-1")
        sys.path.insert(0, str(HERE.parents[1] / ".github" / "scripts" / "dash-gen"))
        import ai_activity
        self.assertFalse(set(ai_activity.RUN_FIELDS) - set(row) - {"run_id", "attempt_id", "loop", "step", "item"},
                         "every ledger field the row can know is set")

    def test_cut(self):
        self.assertEqual(assist_local.cut("abc", 5), "abc")
        self.assertTrue(assist_local.cut("x" * 10, 4).startswith("xxxx\n… [cut at 4 of 10"))


class ConsoleWiring(unittest.TestCase):
    def test_op_is_declared_like_assist(self):
        import core
        op = core.OPS["assist-local"]
        self.assertEqual(op["agent"], assist_local.AGENT)
        self.assertEqual(op["exclusive"], "assist")
        self.assertNotIn("needs", op, "no claude CLI: the point of the op")
        self.assertNotIn("confirm", op, "$0 metered: nothing to confirm")
        self.assertNotIn("remote", op, "read-only: it writes nothing to GitHub and destroys nothing, so no write confirm")
        self.assertIs(op["gate"], assist_local.unavailable)

    def test_agent_is_registered(self):
        import yaml
        fleet = yaml.safe_load((HERE.parents[1] / "_data" / "fleet.yml").read_text())
        entry = fleet["harness"]["agents"][assist_local.AGENT]
        self.assertEqual(entry["switch"], {"config": "langchain.enabled"})
        self.assertEqual(entry["model_from"], "langchain.local_model")
        self.assertEqual(entry["run_record"], "ai-ledger")


if __name__ == "__main__":
    unittest.main()
