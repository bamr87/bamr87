#!/usr/bin/env python3
"""Tests for observe_links.py: what a session touched, which agent started which, its harness run, its traces, and
what its prompts cost per day. Pure functions on hand-made events, then the same through agents_observe.py against
the fake agents-observe of test_agents_observe.py. Never the real store, ledger or Phoenix.

    python3 tools/console/test_observe_links.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents_observe as ao  # noqa: E402
import observe_links as links  # noqa: E402
import telemetry_query as tq  # noqa: E402
import test_agents_observe as fake  # noqa: E402

HUB = "https://github.com/acme/hub"


def _did(command, stdout="", hook="PostToolUse"):
    return {"hookName": hook, "payload": {"tool_name": "Bash", "tool_input": {"command": command},
                                          "tool_response": {"stdout": stdout}}}


def _mcp(tool, response, **given):
    return {"hookName": "PostToolUse", "payload": {"tool_name": f"mcp__github__{tool}", "tool_input": given,
                                                   "tool_response": response}}


def _refs(*events):
    return [(r["how"], r["url"].removeprefix("https://github.com/")) for r in links.refs_of(list(events))["refs"]]


class Refs(unittest.TestCase):
    def test_a_created_pull_request_is_the_address_gh_printed_on_its_own_line(self):
        out = f"remote:   {HUB}/pull/new/feat/x\nCloses {HUB}/issues/3 at last\n{HUB}/pull/41\n"
        self.assertEqual(_refs(_did("git push && gh pr create --fill", out)), [("opened", "acme/hub/pull/41")])
        script = "cat > pr.sh <<'E'\ngh pr create --fill\nE\nbash pr.sh"
        self.assertEqual(_refs(_did(script, f"{HUB}/pull/42")), [("opened", "acme/hub/pull/42")])
        self.assertEqual(_refs(_did("gh issue create -t x", f"{HUB}/issues/9")), [("opened", "acme/hub/issues/9")])
        self.assertEqual(_refs(_did("cat notes.txt", f"{HUB}/pull/43")), [])        # only printed, not opened

    def test_a_number_needs_its_repo(self):
        self.assertEqual(_refs(_did("gh pr merge 7 --merge")), [])
        self.assertEqual(_refs(_did("gh pr merge 7 --merge -R acme/hub")), [("merged", "acme/hub/pull/7")])
        self.assertEqual(_refs(_did(f"gh pr view {HUB}/pull/8 --json state")), [("read", "acme/hub/pull/8")])
        self.assertEqual(_refs(_did("for n in 1 2; do gh pr view $n -R acme/hub; done")), [])

    def test_a_command_that_only_mentions_gh_did_nothing(self):
        for said in ("git commit -m 'then gh pr merge 7 -R acme/hub'", "echo gh pr merge 7 -R acme/hub",
                     "cat > notes.md <<'EOF'\ngh pr merge 7 -R acme/hub\nEOF"):
            self.assertEqual(_refs(_did(said)), [], said)
        self.assertEqual(_refs(_did("gh pr merge 7 --auto --merge -R acme/hub")), [])       # asked for, not done
        self.assertEqual(_refs(_did("gh pr merge 7 -R acme/hub", hook="PostToolUseFailure")), [])
        self.assertEqual(_refs(_did("cd x && GH_TOKEN=y gh pr merge 7 -R acme/hub")), [("merged", "acme/hub/pull/7")])

    def test_the_github_server_names_repo_and_number(self):
        at = {"owner": "acme", "repo": "hub"}
        text = [{"type": "text", "text": json.dumps({"merged": True, "sha": "abc"})}]
        self.assertEqual(_refs(_mcp("merge_pull_request", text, pullNumber=7, **at)), [("merged", "acme/hub/pull/7")])
        refused = [{"type": "text", "text": json.dumps({"merged": False})}]
        self.assertEqual(_refs(_mcp("merge_pull_request", refused, pullNumber=7, **at)), [])
        made = [{"type": "text", "text": json.dumps({"html_url": f"{HUB}/pull/12"})}]
        self.assertEqual(_refs(_mcp("create_pull_request", made, title="x", **at)), [("opened", "acme/hub/pull/12")])
        self.assertEqual(_refs(_mcp("issue_write", made, issue_number=5, **at)), [("changed", "acme/hub/issues/5")])

    def test_the_strongest_link_wins_and_the_newest_comes_first(self):
        doc = [_did("gh pr view 1 -R acme/hub"), _did("gh pr create", f"{HUB}/pull/2"), _did("gh pr checks 2 -R acme/hub"),
               _did("gh pr create", f"{HUB}/pull/3"), _did("gh issue view 2 -R acme/hub")]
        self.assertEqual(_refs(*doc), [("opened", "acme/hub/pull/2"), ("opened", "acme/hub/pull/3"), ("read", "acme/hub/pull/1")])
        landed = links.refs_of([_did("gh pr merge 4 -R acme/hub"), _did("gh pr create", f"{HUB}/pull/4")])["refs"][0]
        self.assertEqual((landed["how"], landed["did"]), ("opened", ["opened", "merged"]))
        many = links.refs_of([_did(f"gh pr view {n} -R acme/hub") for n in range(1, links.MAX_REFS + 6)])
        self.assertEqual((len(many["refs"]), many["refs_omitted"]), (links.MAX_REFS, 5))

    def test_an_odd_payload_is_skipped(self):
        odd = [{"hookName": "PostToolUse", "payload": p} for p in (None, "x", {}, {"tool_name": None, "tool_input": "x"})]
        self.assertEqual(links.refs_of(odd), {"refs": [], "refs_omitted": 0})


def _agent(aid, main=False, cost=None, tools=None, at=None):
    return {"id": aid, "main": main, "cost_usd": cost, "tool_calls": tools, "started_at": at,
            "usage_available": cost is not None}


class Lineage(unittest.TestCase):
    WHOLE = {"tool_calls": 40, "cost_usd": 10.0, "delegated_usd": 4.0}

    def test_a_launch_names_the_parent(self):
        def call(hook, by, **payload):
            return {"hookName": hook, "agentId": by, "payload": {"tool_name": "Agent", **payload}}
        events = [call("PreToolUse", "main", tool_use_id="t1"), call("PostToolUse", "a", tool_response={"agentId": "b"}),
                  call("PreToolUse", "a", tool_use_id="t2"), {"hookName": "Stop", "payload": None}]
        stats = {"subagents": [{"agentId": "a", "toolUseId": "t1"}, {"agentId": "b", "toolUseId": "gone"},
                               {"agentId": "c", "toolUseId": None}]}
        self.assertEqual(links.parents_of(events, stats), {"a": "main", "b": "a"})

    def test_the_tree_rolls_up_and_the_main_agent_keeps_the_rest(self):
        rows = [_agent("b", cost=1.0, tools=3, at="2"), _agent("main", main=True), _agent("late", cost=2.0, tools=1, at="9"),
                _agent("a", cost=1.0, tools=6, at="1"), _agent("ghost", tools=0)]
        tree = links.lineage(rows, {"a": "main", "b": "a", "late": "main"}, self.WHOLE, own_tools=30)
        self.assertEqual([(r["id"], r["parent"], r["depth"]) for r in tree],
                         [("main", None, 0), ("a", "main", 1), ("b", "a", 2), ("late", "main", 1), ("ghost", None, 1)])
        by = {r["id"]: r for r in tree}
        self.assertEqual(by["a"]["with_children"], {"subagents": 1, "tool_calls": 9, "cost_usd": 2.0})
        self.assertEqual(by["main"]["with_children"], {"subagents": 3, "tool_calls": 40, "cost_usd": 10.0})
        self.assertEqual((by["main"]["cost_usd"], by["main"]["tool_calls"]), (6.0, 30))

    def test_an_unknown_part_makes_the_sum_unknown(self):
        rows = [_agent("main", main=True), _agent("a", cost=1.0, tools=2), _agent("b", tools=1)]
        tree = links.lineage(rows, {"a": "main", "b": "a"}, {**self.WHOLE, "delegated_usd": None}, own_tools=1)
        self.assertEqual(tree[1]["with_children"], {"subagents": 1, "tool_calls": 3, "cost_usd": None})
        self.assertIsNone(tree[0]["cost_usd"])

    def test_a_loop_or_a_missing_main_agent_still_lists_everyone_once(self):
        rows = [_agent("a"), _agent("b"), _agent("c")]
        tree = links.lineage(rows, {"a": "b", "b": "a", "c": "c"}, self.WHOLE, own_tools=0)
        self.assertEqual(sorted(r["id"] for r in tree), ["a", "b", "c"])


class RunsAndTraces(unittest.TestCase):
    def ledger(self, doc):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = Path(d.name) / "ledger.json"
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
        return mock.patch.dict(os.environ, {"DASH_AI_LEDGER": str(path)})

    def test_a_run_is_found_by_the_session_id_alone(self):
        runs = {"s1": {"source": "loop-runner", "loop": "docs-refresh", "outcome": "ok", "prompt": "private"},
                "k": {"session_id": "s2", "source": "hub"}}
        with self.ledger({"runs": runs}):
            run = links.run_of("s1", str)
            self.assertEqual((run["loop"], run["step"]), ("docs-refresh", None))
            self.assertNotIn("private", json.dumps(run))
            self.assertEqual(links.run_of("s2", str)["source"], "hub")
            self.assertIsNone(links.run_of("s3", str))

    def test_no_ledger_or_a_broken_one_is_no_run(self):
        for doc in ("{", {}, {"runs": None}, {"runs": {"s1": "x"}}, []):
            with self.ledger(doc):
                self.assertIsNone(links.run_of("s1", str), doc)
        with mock.patch.dict(os.environ, {"DASH_AI_LEDGER": "/nowhere/ledger.json"}):
            self.assertIsNone(links.run_of("s1", str))

    def test_traces_link_only_when_phoenix_has_some(self):
        with mock.patch.object(tq, "_http_json", return_value={"data": {"traces": [{}, {}]}}) as get, \
                mock.patch.object(links.core, "PHOENIX_UI", "http://phoenix.test/"):
            self.assertEqual(links.traces_of("s1"), {"available": True, "count": 2, "reason": None,
                                                     "url": "http://phoenix.test/redirects/sessions/s1"})
        self.assertTrue(get.call_args[0][1].endswith("/v1/sessions/s1"))
        missing = tq.UpstreamError("phoenix answered 404: no")
        missing.code = 404
        with mock.patch.object(tq, "_http_json", side_effect=missing):
            self.assertEqual(links.traces_of("s1"), {"available": True, "count": 0, "reason": None, "url": None})
        with mock.patch.object(tq, "_http_json", side_effect=tq.UpstreamError("phoenix unreachable: refused")):
            down = links.traces_of("s1")
        self.assertEqual((down["available"], down["count"], down["reason"]), (False, None, "phoenix unreachable: refused"))


class Days(unittest.TestCase):
    def test_a_prompt_counts_on_its_own_day_in_mountain_time(self):
        def at(*when):
            return ao.datetime(*when, tzinfo=ao.MT).timestamp() * 1000
        prompts = [{"timestamp": at(2026, 12, 24, 23, 59), "costCents": 100, "models": ["opus"]},
                   {"timestamp": at(2026, 12, 25, 0, 1), "costCents": 50, "models": ["opus", "haiku"]},
                   {"timestamp": at(2026, 12, 25, 9), "costCents": None, "models": []},
                   {"timestamp": at(2026, 12, 20), "costCents": 900, "models": ["opus"]},
                   {"timestamp": None, "costCents": 900}]
        days: dict = {}
        links.add_days(days, {"prompts": prompts}, int(at(2026, 12, 23)), ao.MT, links.prompt_model)
        self.assertEqual(links.day_rows(days), [
            {"day": "2026-12-24", "prompts": 1, "unpriced_prompts": 0, "cost_usd": 1.0, "groups": {"opus": 1.0}},
            {"day": "2026-12-25", "prompts": 2, "unpriced_prompts": 1, "cost_usd": 0.5, "groups": {links.SEVERAL: 0.5}}])

    def test_fanout_leaves_an_unpriced_session_out_of_the_sum_and_says_so(self):
        rows = [{"id": str(i), "subagents": 2, "cost_usd": c} for i, c in enumerate((1.0, None, 3.0))]
        fan = links.fanout(rows, 16.0)
        self.assertEqual((fan["sessions"], fan["subagents"], fan["cost_usd"], fan["unpriced_sessions"], fan["share_of_cost"]),
                         (3, 6, 4.0, 1, .25))
        self.assertEqual([r["id"] for r in fan["top"]], ["2", "0", "1"])
        self.assertIsNone(links.fanout([], 0)["share_of_cost"])


class ThroughTheAdapter(fake.ObserveCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"DASH_AI_LEDGER": "/nowhere/ledger.json"})
        env.start()
        self.addCleanup(env.stop)
        self.phoenix = mock.patch.object(tq, "phoenix_session", return_value={})
        self.phoenix.start()
        self.addCleanup(self.phoenix.stop)

    def test_links_are_opt_in_and_ask_the_store_for_events_once(self):
        self.assertNotIn("links", ao.session_detail(fake.BUSY))
        fake.CALLS.clear()
        doc = ao.session_detail(fake.BUSY, include="links")
        self.assertEqual(doc["links"], {"refs": [], "refs_omitted": 0, "run": None,
                                        "traces": {"available": True, "count": 0, "url": None, "reason": None}})
        self.assertEqual([p for _, p in fake.CALLS if "/events" in p], [f"/api/sessions/{fake.BUSY}/events?since=0"])

    def test_a_run_is_redacted(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            json.dump({"runs": {fake.BUSY: {"source": f"by {fake.EMAIL}", "item": fake.GHP}}}, f)
            f.flush()
            with mock.patch.dict(os.environ, {"DASH_AI_LEDGER": f.name}):
                said = json.dumps(ao.session_detail(fake.BUSY, include="links")["links"]["run"])
        self.assertNotIn(fake.EMAIL, said)
        self.assertNotIn(fake.GHP, said)

    def test_a_session_adds_up_to_its_agents(self):
        doc = ao.session_detail(fake.BUSY, include="subagents")
        main = doc["subagents"][0]
        self.assertTrue(main["main"])
        self.assertEqual(main["with_children"], {"subagents": 2, "tool_calls": doc["session"]["tool_calls"],
                                                 "cost_usd": doc["session"]["cost_usd"]})
        self.assertEqual(round(main["cost_usd"] + doc["delegation"]["cost_usd"], 4), doc["session"]["cost_usd"])

    def test_days_split_by_group_and_add_up(self):
        for group, split in (("repo", "repo"), ("model", "model"), ("tool", "model")):
            doc = ao.summary("7d", group_by=group)
            self.assertEqual(doc["days_split_by"], split)
            for day in doc["days"]:
                self.assertAlmostEqual(sum(day["groups"].values()), day["cost_usd"], places=2)
        self.assertAlmostEqual(sum(d["cost_usd"] for d in ao.summary("7d", "repo")["days"]), 22.63, places=2)

    def test_the_window_says_what_was_handed_to_subagents(self):
        fan = ao.summary("7d")["delegation"]
        self.assertEqual((fan["sessions"], fan["subagents"], fan["cost_usd"]), (1, 2, 5.63))
        self.assertEqual({k: fan["top"][0][k] for k in ("title", "repo", "session_cost_usd", "url")},
                         {"title": "fix the adapter", "repo": "ragio-ai", "session_cost_usd": 22.63,
                          "url": f"/activity/live/{fake.BUSY}"})

    def test_a_missing_transcript_has_no_days_and_no_fanout(self):
        with mock.patch.dict(fake.STATS, clear=True):
            doc = ao.summary("7d")
        self.assertEqual((doc["days"], doc["delegation"]["sessions"], doc["delegation"]["share_of_cost"]), ([], 0, None))


if __name__ == "__main__":
    unittest.main()
