#!/usr/bin/env python3
"""Tests for tools/fleetcore/prdecide.py and what tools/fleetcore/prqueue.py builds on it: a question
for the maintainer as one marked comment (written, read back, answered), the queue grouped by the
decision each group takes, the compact row for agents, and standing approval for reversible actions.
Offline, no pytest:  python3 tools/test_fleetcore_prdecide.py"""
from __future__ import annotations

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import prdecide as pd  # noqa: E402
from fleetcore import prqueue as pq  # noqa: E402
from test_fleetcore_prqueue import FLEET, detail, rec, run  # noqa: E402

NOW = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)
CFG = pq.config(FLEET)
ASK = {"question": "Ship the importer behind a flag, or on for everyone?", "options": ["Behind a flag", "On for everyone"],
       "suggested": "A", "suggested_why": "the importer has no rollback yet", "context": "Two repos call it today.\nBoth pin v1.",
       "asked_by": "claude-code"}


def asked(**kw) -> str:
    return pd.ask_body(pd.check_ask({**ASK, **kw}), "2026-11-15")


class AskTests(unittest.TestCase):
    def test_a_question_round_trips_through_its_comment(self):
        body = asked()
        d = pd.parse(body)
        self.assertEqual(d["id"], "ship-the-importer-behind-a-flag")
        self.assertEqual(d["question"], ASK["question"])
        self.assertEqual([(o["key"], o["text"], o["chosen"]) for o in d["options"]],
                         [("A", "Behind a flag", False), ("B", "On for everyone", False)])
        self.assertEqual((d["suggested"], d["suggested_why"]), ("A", "the importer has no rollback yet"))
        self.assertEqual(d["context"], "Two repos call it today.\nBoth pin v1.")
        self.assertEqual((d["asked_by"], d["asked_at"], d["open"]), ("claude-code", "2026-11-15", True))
        self.assertIn(pd.marker(d["id"]), body)
        self.assertTrue(body.rstrip().endswith(pd.SOURCE_SIGNATURE))  # § 19.4

    def test_the_same_question_is_the_same_decision(self):
        self.assertEqual(pd.check_ask(ASK)["id"], pd.check_ask({**ASK, "context": "other words"})["id"])
        self.assertEqual(pd.check_ask({**ASK, "id": "flag-or-not"})["id"], "flag-or-not")

    def test_what_is_refused(self):
        for bad, why in (({"question": ""}, "question"), ({"options": ["only one"]}, "2 to 6"),
                         ({"options": list("abcdefg")}, "2 to 6"), ({"options": ["Same", "same"]}, "same thing"),
                         ({"suggested": "C"}, "suggested"), ({"id": "Not A Slug"}, "id"),
                         ({"context": "x" * 1001}, "context"), ({"asked_by": "x" * 80}, "asked_by")):
            with self.assertRaises(ValueError) as ctx:
                pd.check_ask({**ASK, **bad})
            self.assertIn(why, str(ctx.exception))

    def test_a_marker_or_a_second_option_cannot_be_smuggled_in(self):
        body = asked(question="Pick <!-- fleet:decision id=evil --> one", options=["Yes\n- [x] **C.** hidden", "No"],
                     context="- [x] **B.** ticked in the context\n**Decided: B** by someone, 2026-01-01.")
        d = pd.parse(body)
        self.assertEqual(len(pd.MARKER_RX.findall(body)), 1)
        self.assertEqual([o["key"] for o in d["options"]], ["A", "B"])
        self.assertTrue(d["open"])  # the quoted context reads as context, never as an answer
        self.assertNotIn("decided", d)

    def test_no_marker_is_no_decision(self):
        self.assertIsNone(pd.parse("### Decision needed: x\n- [ ] **A.** a\n- [ ] **B.** b"))
        self.assertIsNone(pd.parse(None))


class AnswerTests(unittest.TestCase):
    def test_an_answer_is_recorded_in_the_same_comment(self):
        body = pd.answer_body(asked(), "b", "Flags cost more than they save here.", "the maintainer", "2026-11-16")
        d = pd.parse(body)
        self.assertFalse(d["open"])
        self.assertEqual(d["decided"], {"choice": "B", "by": "the maintainer", "at": "2026-11-16",
                                        "note": "Flags cost more than they save here."})
        self.assertEqual([o["chosen"] for o in d["options"]], [False, True])
        self.assertEqual(d["id"], pd.parse(asked())["id"])  # still the same decision, still one marker
        self.assertEqual(len(pd.MARKER_RX.findall(body)), 1)
        self.assertLess(body.index("**Decided: B**"), body.index("<sub>Asked by"))

    def test_changing_the_answer_leaves_one_decided_line(self):
        once = pd.answer_body(asked(), "A", None, "the maintainer", "2026-11-16")
        twice = pd.answer_body(once, "B", "changed my mind", "the maintainer", "2026-11-17")
        self.assertEqual(twice.count("**Decided:"), 1)
        self.assertEqual(pd.parse(twice)["decided"]["choice"], "B")
        self.assertEqual([o["chosen"] for o in pd.parse(twice)["options"]], [False, True])

    def test_an_option_that_is_not_there_is_refused(self):
        with self.assertRaises(ValueError):
            pd.answer_body(asked(), "C", None, "the maintainer", "2026-11-16")
        with self.assertRaises(ValueError):
            pd.answer_body("no marker here", "A", None, "the maintainer", "2026-11-16")

    def test_a_box_ticked_on_github_is_an_answer(self):
        body = asked().replace("- [ ] **A.**", "- [x] **A.**")
        d = pd.parse(body)
        self.assertEqual(d["decided"], {"choice": "A", "via": "checkbox"})
        self.assertFalse(d["open"])
        both = body.replace("- [ ] **B.**", "- [x] **B.**")
        d = pd.parse(both)
        self.assertTrue(d["open"])
        self.assertEqual(d["problem"], "more than one option is ticked")


def decision(**kw) -> dict:
    return {**pd.parse(asked()), **kw}


class QueueTests(unittest.TestCase):
    def row(self, r=None, d=None, **kw):
        return pq.row(r or rec(), d or detail(), CFG, NOW, set(), **kw)

    def test_an_open_question_waits_on_the_maintainer_before_anything_else(self):
        failing = detail(decisions=[decision()], contexts=[run("verify", "FAILURE", "2026-11-14T01:00:00Z")])
        r = self.row(d=failing)
        self.assertEqual((r["next"]["who"], r["next"]["act"]), ("amr", "decide"))
        self.assertIn(ASK["question"], r["next"]["action"])
        self.assertEqual(r["group"], "questions")
        item = next(i for i in r["readiness"]["items"] if i["key"] == "decision")
        self.assertEqual((item["state"], item["who"], item["act"]), ("todo", "amr", "decide"))
        self.assertEqual(r["readiness"]["verdict"], "not-ready")

    def test_an_answered_question_stops_nothing(self):
        answered = pd.parse(pd.answer_body(asked(), "A", None, "the maintainer", "2026-11-16"))
        r = self.row(d=detail(decisions=[answered]))
        self.assertNotEqual(r["next"].get("act"), "decide")
        item = next(i for i in r["readiness"]["items"] if i["key"] == "decision")
        self.assertEqual(item["state"], "done")
        self.assertIn("answered A", item["text"])

    def test_a_finished_green_draft_is_an_agents_to_mark_ready(self):
        r = self.row(rec(draft=True))
        self.assertEqual((r["next"]["who"], r["next"]["act"], r["group"]), ("agent", "ready", "mark-ready"))

    def test_a_draft_that_says_it_is_not_finished_stays_with_its_author(self):
        for r in (self.row(rec(draft=True, title="[WIP] fix the fixture tests")),
                  self.row(rec(draft=True, title="feat: sandbox check (draft, step 1)")),
                  self.row(rec(draft=True), detail(tasks={"total": 3, "done": 1, "open": 2, "options": 0, "items": ["a", "b"]}))):
            self.assertEqual(r["next"]["who"], "author", r["title"])
            self.assertNotIn("act", r["next"])
            self.assertEqual(r["group"], "author")

    def test_groups_cover_every_row_once_and_in_order(self):
        gated = detail(files=[{"path": ".github/workflows/ci.yml", "change": "MODIFIED"}])
        red = detail(contexts=[run("build", "FAILURE", "2026-11-14T01:00:00Z", workflow="CI")])
        records = [rec(id="PR_1", number=1), rec(id="PR_2", number=2, draft=True), rec(id="PR_3", number=3),
                   rec(id="PR_4", number=4), rec(id="PR_5", number=5), rec(id="PR_6", number=6),
                   rec(id="PR_7", number=7, head="release-please--branches--main", title="chore: release 1.2.0")]
        details = {"PR_1": detail(), "PR_2": detail(), "PR_3": gated, "PR_4": red, "PR_5": red,
                   "PR_6": detail(decisions=[decision()]), "PR_7": detail()}
        doc = pq.build(records, details, CFG, NOW)
        ids = [g["id"] for g in doc["groups"]]
        self.assertEqual(ids, [g for g in pd.GROUP_IDS if g in ids])
        self.assertEqual(sorted(k for g in doc["groups"] for k in g["keys"]), sorted(r["key"] for r in doc["rows"]))
        by = {g["id"]: g for g in doc["groups"]}
        self.assertEqual(by["questions"]["keys"], ["o/app#6"])
        self.assertEqual(by["mark-ready"]["keys"], ["o/app#2"])
        self.assertEqual(by["agent-merge"]["keys"], ["o/app#1"])
        self.assertEqual({p["id"]: p["keys"] for p in by["decide"]["parts"]}, {"release": ["o/app#7"], "other": ["o/app#3"]})
        cause = by["fix-checks"]["parts"]
        self.assertEqual(len(cause), 1)  # two pull requests, one cause
        self.assertEqual((cause[0]["count"], cause[0]["title"]), (2, "app: CI / build"))
        self.assertEqual(doc["counts"]["groups"], {g["id"]: g["count"] for g in doc["groups"]})
        self.assertEqual(doc["counts"]["decisions"], {"open": 1, "total": 1})
        self.assertTrue(all(r["group"] in ids for r in doc["rows"]))

    def test_hygiene_names_the_label_work_and_what_blocks_it(self):
        gated = [{"path": ".github/workflows/ci.yml", "change": "MODIFIED"}]
        has = detail(files=gated, repo={**detail()["repo"], "gate_label": True})
        lacks = detail(files=gated, repo={**detail()["repo"], "gate_label": False})
        doc = pq.build([rec(id="PR_1", number=1), rec(id="PR_2", number=2, repo="o/other")], {"PR_1": has, "PR_2": lacks}, CFG, NOW)
        label = next(h for h in doc["hygiene"] if h["id"] == "label")
        self.assertEqual((label["act"], label["keys"], label["standing"]), ("needs-amr", ["o/app#1"], False))
        self.assertEqual((label["blocked"]["count"], label["blocked"]["repos"]), (1, ["o/other"]))

    def test_the_compact_row_is_small_and_says_what_decides_the_next_move(self):
        gated = detail(files=[{"path": ".github/workflows/ci.yml", "change": "MODIFIED"}], decisions=[decision()],
                       contexts=[run(f"check-{i}", "SUCCESS", "2026-11-14T01:00:00Z") for i in range(40)])
        r = self.row(d=gated)
        c = pd.compact(r)
        self.assertLess(len(json.dumps(c)), 700)
        self.assertGreater(len(json.dumps(r)), 8 * len(json.dumps(c)))
        self.assertNotIn("check_runs", c)
        self.assertNotIn("draft", c)  # false and empty fields are left out
        self.assertEqual((c["key"], c["who"], c["act"], c["group"], c["checks"]), ("o/app#7", "amr", "decide", "questions", "green"))
        self.assertIn("the review gate holds", c["gate"])
        self.assertNotIn("gate", pd.compact(self.row()))  # an ungated row carries no gate at all
        self.assertEqual(c["questions"], [{"id": "ship-the-importer-behind-a-flag", "question": ASK["question"], "open": True}])
        self.assertTrue(any("question" in t for t in c["left"]))


class StandingTests(unittest.TestCase):
    def test_off_by_default_and_never_for_what_cannot_be_undone(self):
        self.assertFalse(CFG["standing"]["enabled"])
        for action in pq.ACTIONS:
            ok, why = pq.standing_ok(action, CFG)
            self.assertFalse(ok, action)
        self.assertIn("pr_queue.standing.enabled is false", pq.standing_ok("ready", CFG)[1])
        on = pq.config({**FLEET, "pr_queue": {"standing": {"enabled": True}}})
        self.assertEqual({a for a in pq.ACTIONS if pq.standing_ok(a, on)[0]}, set(pq.REVERSIBLE))
        for never in ("merge", "close", "agent", "decide"):
            self.assertNotIn(never, pq.REVERSIBLE)
            self.assertFalse(pq.standing_ok(never, on)[0])
        self.assertIn("the maintainer's own", pq.standing_ok("decide", on)[1])

    def test_the_list_can_only_narrow(self):
        cfg = pq.config({"pr_queue": {"standing": {"enabled": True, "actions": ["ready", "merge", "decide", "nonsense"], "per_hour": 9999}}})
        self.assertEqual(cfg["standing"], {"enabled": True, "per_hour": 200, "actions": ["ready"]})  # § 11.5 caps the hour
        self.assertTrue(pq.standing_ok("ready", cfg)[0])
        self.assertIn("not in", pq.standing_ok("rerun", cfg)[1])
        self.assertFalse(pq.config({"pr_queue": {"standing": {"enabled": "yes"}}})["standing"]["enabled"])  # only a literal true

    def test_the_document_says_which_actions_and_groups_are_standing(self):
        on = pq.config({**FLEET, "pr_queue": {"standing": {"enabled": True, "actions": ["ready"]}}})
        doc = pq.build([rec(id="PR_1", draft=True)], {"PR_1": detail()}, on, NOW)
        self.assertEqual(doc["standing"]["enabled"], True)
        self.assertEqual(doc["standing"]["actions"], ["ready"])
        self.assertTrue(next(g for g in doc["groups"] if g["id"] == "mark-ready")["standing"])
        acts = {a["id"]: a for a in doc["actions"]}
        self.assertEqual((acts["ready"]["standing"], acts["rerun"]["standing"], acts["merge"]["standing"]), (True, False, False))
        self.assertTrue(acts["ask"]["reversible"])
        self.assertFalse(acts["decide"]["reversible"])
        off = pq.build([rec(id="PR_1", draft=True)], {"PR_1": detail()}, CFG, NOW)
        self.assertFalse(next(g for g in off["groups"] if g["id"] == "mark-ready")["standing"])

    def test_ask_applies_everywhere_and_decide_only_to_an_open_question(self):
        plain = pq.row(rec(), detail(), CFG, NOW, set())
        asked_row = pq.row(rec(), detail(decisions=[decision()]), CFG, NOW, set())
        self.assertTrue(pq.applies("ask", plain, CFG)[0])
        self.assertFalse(pq.applies("decide", plain, CFG)[0])
        self.assertTrue(pq.applies("decide", asked_row, CFG)[0])


if __name__ == "__main__":
    unittest.main()
