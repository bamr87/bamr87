#!/usr/bin/env python3
"""Tests for tools/jev/triage.py — the one typed question issue triage asks, in shadow: only the issues the rules
give to an agent are asked about, only a title and the start of a body go out, an unchanged issue is not asked
twice, the record names the issue and holds none of its words, and nothing is asked when typed questions are off.
The eval role that holds the question to real issues is checked here too. No model runs.

    python3 tools/test_jev_triage.py
"""
from __future__ import annotations

import argparse
import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HUB), str(HUB / "tools")]

import evals  # noqa: E402
from eval_runs import RoleResult, load_set  # noqa: E402
from tools.jev import common, triage  # noqa: E402
from tools.jev.typed import parse_reply, service  # noqa: E402

DIGEST, WEIGHTS = "sha256:" + "a" * 64, "sha256:" + "b" * 64
QUEUE = {"rows": [{"ref": f"o/r#{n}", "title": f"issue {n}", "rule": "issue.agent", "to": to}
                  for n, to in ((1, "agent"), (2, "agent"), (3, "person"), (4, "agent"))]}
SECRET = "the words of the issue"
CASES = HUB / "test" / "evals" / "jev-owner-question" / "cases.yml"


def fleet(mode="shadow", digest=DIGEST):
    return {"ai_models": {"allowed": {"local": ["decider"]}, "local": {"decider": {
        "tag": "decider:latest", "digest": digest, "weights": WEIGHTS, "endpoint": "http://127.0.0.1:11434",
        "context": 8192, "output": 1, "api": "systemone"}}}, "jev": {"typed": {"mode": mode, "model": "decider"}}}


class Shadow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.lake, self.sent = Path(tmp.name), Path(tmp.name) / "fleet.sqlite", []
        with contextlib.closing(sqlite3.connect(self.lake)) as conn, conn:
            conn.execute("CREATE TABLE issues (nwo TEXT, number INTEGER, title TEXT, body TEXT, is_pr INTEGER)")
            conn.executemany("INSERT INTO issues VALUES ('o/r', ?, ?, ?, ?)",
                             [(1, "rotate the key", SECRET, 0), (2, "fix a typo", "x" * 9000, 0), (3, "buy it", "", 0),
                              (4, "a pull request, not an issue", "", 1)])

    def post(self, url, body, timeout):
        self.sent.append(body)
        chance = 0.9 if "rotate" in body["state"]["title"] else 0.29
        return {"model": "decider", "usage": {"input_tokens": 5, "output_tokens": 0},
                "answers": {"owner": {"type": "noul", "noul": chance}}}

    def run_it(self, doc=None, **over):
        return triage.run(doc or fleet(), root=self.root, lake=self.lake, queue=QUEUE, post=self.post, env={},
                          pin_problem=lambda *a, **k: "", **over)

    def test_only_what_the_rules_give_an_agent_is_asked_and_a_person_is_named_first(self):
        doc = self.run_it()
        self.assertEqual([(r["ref"], r["says"]) for r in doc["rows"]], [("o/r#1", "person"), ("o/r#2", "agent")])
        self.assertEqual((doc["from_rules"], doc["not_in_lake"], doc["asked_now"], doc["would_send_to_person"]), (3, 1, 2, 1))
        self.assertTrue(doc["advisory"])

    def test_the_model_reads_a_title_and_the_start_of_a_body_and_nothing_else(self):
        self.run_it()
        self.assertEqual([set(b["state"]) for b in self.sent], [{"title", "body"}] * 2)
        self.assertEqual(max(len(b["state"]["body"]) for b in self.sent), triage.BODY_CHARS)

    def test_the_record_names_the_issue_and_holds_none_of_its_words(self):
        self.run_it()
        rows = service.records(self.root)
        self.assertEqual([(r["about"], r["caller"], r["acted_on"]) for r in rows],
                         [("o/r#1", "triage", False), ("o/r#2", "triage", False)])
        text = (self.root / service.LOG).read_text(encoding="utf-8")
        for words in (SECRET, "rotate the key", "fix a typo", "repository owner"):
            self.assertNotIn(words, text)

    def test_an_unchanged_issue_is_asked_once_and_again_when_it_or_the_model_changes(self):
        first = self.run_it()
        again = self.run_it()
        self.assertEqual((again["asked_now"], again["rows"]), (0, first["rows"]))
        with contextlib.closing(sqlite3.connect(self.lake)) as conn, conn:
            conn.execute("UPDATE issues SET body = 'edited' WHERE number = 1")
        self.assertEqual(self.run_it()["asked_now"], 1)
        self.assertEqual(self.run_it(fleet(digest="sha256:" + "c" * 64))["asked_now"], 2)

    def test_a_limit_bounds_what_is_asked_not_what_is_already_known(self):
        self.assertEqual([len(self.run_it(limit=1)["rows"]) for _ in range(3)], [1, 2, 2])

    def test_off_or_no_lake_asks_nothing_and_says_why(self):
        with self.assertRaises(service.Unavailable):
            self.run_it(fleet(mode="off"))
        self.lake.unlink()
        with self.assertRaises(common.JevError) as err:
            self.run_it()
        self.assertIn("lake sync", str(err.exception))
        self.assertEqual(self.sent, [])

    def test_a_failure_part_way_is_one_line_and_the_next_run_goes_on_from_there(self):
        def fails_second(url, body, timeout):
            if self.sent:
                raise TimeoutError("no answer in time")
            return self.post(url, body, timeout)
        real, err = triage.run, io.StringIO()
        broken = lambda doc, **k: real(doc, root=self.root, lake=self.lake, queue=QUEUE, post=fails_second, env={},
                                       pin_problem=lambda *a, **k: "")
        with mock.patch.object(triage, "run", broken), contextlib.redirect_stderr(err):
            self.assertEqual(triage.main(argparse.Namespace(limit=0, json=False), fleet()), 1)
        self.assertEqual(err.getvalue().count("\n"), 1, err.getvalue())
        self.assertEqual(self.run_it()["asked_now"], 1)

    def test_a_queue_that_cannot_be_read_is_an_error_not_an_empty_list(self):
        with self.assertRaises(common.JevError) as err:
            triage.run(fleet(), root=self.root, lake=self.lake)
        self.assertIn("issue_pipeline.yml", str(err.exception))

    def test_the_report_says_it_is_shadow_and_lists_only_what_differs(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            triage.print_report(self.run_it())
        self.assertIn("nothing acts on this", out.getvalue())
        self.assertIn("o/r#1", out.getvalue())
        self.assertNotIn("o/r#2", out.getvalue())


class EvalRole(unittest.TestCase):
    def setUp(self):
        self.data, self.cfg = load_set(CASES), common.load_fleet()

    def run_role(self, chance, **over):
        res = RoleResult("jev-owner-question", "model")

        def ask(pin, state, questions, **_):
            self.assertEqual(set(state), {"title", "body"})
            body = {"answers": {"owner": {"type": "noul", "noul": chance}}, "usage": {"input_tokens": 1, "output_tokens": 0}}
            return parse_reply(questions, body)
        with mock.patch.object(service, "ask", ask), mock.patch("eval_runs.server_version", return_value="0"), \
                mock.patch("eval_runs.served_digest", return_value=DIGEST):
            evals.ADAPTERS["jev-owner-question"](self.data | over, res, cfg=self.cfg, dry_run=False)
        return res

    def test_the_committed_set_is_well_formed_and_reads_what_triage_reads(self):
        res = RoleResult("jev-owner-question", "model")
        evals.ADAPTERS["jev-owner-question"](self.data, res, cfg=self.cfg, dry_run=True)
        self.assertEqual((res.errors, len(res.cases)), ([], self.data["min_cases"]))
        self.assertLessEqual(max(len(c["input"]["body"]) for c in self.data["cases"]), triage.BODY_CHARS)

    def test_a_model_that_always_gives_one_answer_fails_the_set(self):
        self.assertFalse(self.run_role(0.0).ok)
        self.assertFalse(self.run_role(1.0).ok)

    def test_a_floor_the_rules_alone_would_reach_is_refused(self):
        self.assertIn("min_pass must beat the rules", self.run_role(0.0, min_pass=28).errors[0])

    def test_the_run_on_record_is_this_set_on_the_pinned_model(self):
        import yaml
        from fleetcore import aimodels
        rows = [r for r in yaml.safe_load((HUB / "_data" / "eval_runs.yml").read_text(encoding="utf-8"))["runs"]
                if r["role"] == "jev-owner-question"]
        pin = self.cfg["ai_models"]["local"][self.data["model"]]
        self.assertEqual((rows[-1]["digest"], rows[-1]["set"]), (pin["digest"], aimodels.set_hash(CASES)))
        self.assertGreaterEqual(rows[-1]["passed"], self.data["min_pass"])


if __name__ == "__main__":
    unittest.main()
