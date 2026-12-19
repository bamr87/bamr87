#!/usr/bin/env python3
"""Tests for tools/fleetcore/prqueue.py — the PR queue's model: collapsing superseded check runs,
the review gate as tools/weekly/closeout.py encodes it, who moves each pull request next, the
fan-out batches, the triage comment read as a hint, and plan identity.
Offline, no pytest:  python3 tools/test_fleetcore_prqueue.py"""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import prqueue as pq  # noqa: E402

NOW = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)
FLEET = {
    "jev": {"allowed_authors": ["bamr87", "github-actions[bot]", "app/github-actions", "claude[bot]"]},
    "weekly": {"closeout": {"never_merge": ["o/noagents"]}},
    "pr_queue": {"merge": {"enabled": False}, "repo_rules": {"o/gitorio": {"dependabot_merge_label": "dep:merge-approved"}}},
}
CFG = pq.config(FLEET)


def run(name, conclusion, at, workflow="Verify", status="COMPLETED", run_id=1):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion, "completedAt": at,
            "startedAt": at, "checkSuite": {"workflowRun": {"databaseId": run_id, "event": "pull_request",
                                                             "workflow": {"name": workflow}}}}


def rec(**kw):
    base = {"id": "PR_1", "repo": "o/app", "number": 7, "title": "docs: fix a typo", "author": "bamr87", "bot": False,
            "labels": [], "created_at": "2026-11-10T00:00:00Z", "updated_at": "2026-11-14T00:00:00Z", "draft": False,
            "head": "docs/typo", "base": "main", "enrich": {"checks": "SUCCESS", "mergeable": "MERGEABLE", "merge_state": "CLEAN"}}
    base.update(kw)
    return base


def detail(**kw):
    base = {"read": True, "head_sha": "a" * 40, "mergeable": "MERGEABLE", "merge_state": "CLEAN", "review": None,
            "repo": {"merge_commit": True, "squash": True, "rebase": False, "private": False, "default_branch": "main"},
            "files": [{"path": "docs/guide.md", "change": "MODIFIED"}], "files_total": 1,
            "contexts": [run("verify", "SUCCESS", "2026-11-14T01:00:00Z")]}
    base.update(kw)
    return base


class CheckTests(unittest.TestCase):
    def test_cancelled_then_success_is_green(self):
        rows = pq.collapse_checks([run("verify", "CANCELLED", "2026-11-14T01:00:00Z", run_id=1),
                                   run("verify", "CANCELLED", "2026-11-14T01:01:00Z", run_id=2),
                                   run("verify", "SUCCESS", "2026-11-14T01:05:00Z", run_id=3)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["state"], "green")
        self.assertEqual(rows[0]["superseded"], 2)
        self.assertEqual(rows[0]["run_id"], 3)
        s = pq.checks_summary(rows, "FAILURE")
        self.assertEqual(s["state"], "green")
        self.assertTrue(s["false_red"])

    def test_an_earlier_failure_still_counts(self):
        rows = pq.collapse_checks([run("verify", "FAILURE", "2026-11-14T01:00:00Z", run_id=1),
                                   run("verify", "SUCCESS", "2026-11-14T02:00:00Z", run_id=2)])
        s = pq.checks_summary(rows, "FAILURE")
        self.assertEqual(s["state"], "failing")
        self.assertFalse(s["false_red"])
        self.assertEqual(s["failing"], ["verify (an earlier run)"])
        ok, _ = pq.closeout.checks_green(pq.rollup_for_gate(rows))
        self.assertFalse(ok, "the gate never reads a failed-then-passed check as green")

    def test_success_then_cancelled_stays_cancelled(self):
        rows = pq.collapse_checks([run("verify", "SUCCESS", "2026-11-14T01:00:00Z"),
                                   run("verify", "CANCELLED", "2026-11-14T02:00:00Z")])
        self.assertEqual(pq.checks_summary(rows)["state"], "cancelled")

    def test_same_job_name_in_two_workflows_is_two_checks(self):
        rows = pq.collapse_checks([run("build", "FAILURE", "2026-11-14T01:00:00Z", workflow="CI"),
                                   run("build", "SUCCESS", "2026-11-14T02:00:00Z", workflow="Docs")])
        self.assertEqual(len(rows), 2)
        self.assertEqual(pq.checks_summary(rows)["state"], "failing")

    def test_status_contexts_and_gh_shape(self):
        rows = pq.collapse_checks([{"__typename": "StatusContext", "context": "ci/legacy", "state": "PENDING",
                                    "createdAt": "2026-11-14T01:00:00Z"},
                                   {"name": "lint", "workflowName": "CI", "status": "IN_PROGRESS", "conclusion": "",
                                    "startedAt": "2026-11-14T01:00:00Z", "completedAt": "0001-01-01T00:00:00Z",
                                    "detailsUrl": "https://github.com/o/app/actions/runs/42/job/9"}])
        self.assertEqual({r["state"] for r in rows}, {"pending"})
        lint = next(r for r in rows if r["name"] == "lint")
        self.assertEqual((lint["workflow"], lint["run_id"]), ("CI", 42))

    def test_no_checks_and_all_skipped(self):
        self.assertEqual(pq.checks_summary([])["state"], "none")
        self.assertEqual(pq.checks_summary(pq.collapse_checks([run("x", "SKIPPED", "2026-11-14T01:00:00Z")]))["state"], "skipped")


class GateTests(unittest.TestCase):
    def test_docs_change_by_trusted_author_is_ungated(self):
        g = pq.gate_of(rec(), detail(), CFG)
        self.assertFalse(g["gated"], g)

    def test_gated_path(self):
        g = pq.gate_of(rec(), detail(files=[{"path": "docs/constitution.md", "change": "MODIFIED"}]), CFG)
        self.assertTrue(g["gated"])
        self.assertIn("docs/constitution.md", g["reason"])

    def test_a_second_read_is_not_the_gate_and_no_bulk_action_merges_it(self):
        for r, d in ((rec(), detail(files=[{"path": "docs/adr/0001-x.md", "change": "MODIFIED"}])), (rec(labels=["second-read"]), detail())):
            row = pq.row(r, d, CFG, NOW, set())
            self.assertEqual((row["gate"]["gated"], row["gate"]["second_read"], row["label"]["state"]), (False, True, "not-needed"))
            self.assertEqual((row["agent_merge"]["ok"], row["next"]["who"], row["next"].get("act")), (False, "agent", None))
            self.assertIn("§ 12.8", row["next"]["why"])
            self.assertEqual((row["readiness"]["verdict"], row["readiness"]["merge"], row["group"]), ("ready", "second-read", "second-read"))
            self.assertFalse(pq.applies("merge", row, CFG)[0])

    def test_gate_label_never_merge_and_unread(self):
        self.assertTrue(pq.gate_of(rec(labels=["needs-amr"]), detail(), CFG)["gated"])
        self.assertTrue(pq.gate_of(rec(repo="o/noagents"), detail(), CFG)["gated"])
        self.assertTrue(pq.gate_of(rec(), {}, CFG)["gated"])

    def test_incomplete_file_list_is_gated(self):
        self.assertTrue(pq.gate_of(rec(), detail(files_total=140), CFG)["gated"])

    def test_gate_ignores_draft_and_red_checks(self):
        g = pq.gate_of(rec(draft=True), detail(contexts=[run("verify", "FAILURE", "2026-11-14T01:00:00Z")]), CFG)
        self.assertFalse(g["gated"], g)

    def test_untrusted_author_and_major_dependabot(self):
        self.assertTrue(pq.gate_of(rec(author="stranger"), detail(), CFG)["gated"])
        bump = rec(author="dependabot[bot]", bot=True, title="Bump rails from 7.1.0 to 8.0.1")
        self.assertIn("major", pq.gate_of(bump, detail(), CFG)["reason"])

    def test_agent_merge_needs_merge_commits(self):
        self.assertTrue(pq.agent_merge_of(rec(), detail(), CFG, pq.collapse_checks(detail()["contexts"]))["ok"])
        squash = detail(repo={"merge_commit": False, "squash": True, "private": False, "default_branch": "main"})
        self.assertFalse(pq.agent_merge_of(rec(), squash, CFG, pq.collapse_checks(squash["contexts"]))["ok"])
        self.assertEqual(pq.merge_method(squash["repo"]), "squash")
        self.assertEqual(pq.merge_method(detail()["repo"]), "merge")
        self.assertIsNone(pq.merge_method({}))


class NextTests(unittest.TestCase):
    def nxt(self, r, d):
        return pq.row(r, d, CFG, NOW, set())["next"]

    def test_rules_in_order(self):
        self.assertEqual(self.nxt(rec(), {})["who"], "loop")
        self.assertEqual(self.nxt(rec(draft=True), detail())["act"], "ready")
        self.assertEqual(self.nxt(rec(draft=True, updated_at="2026-10-01T00:00:00Z"), detail())["act"], "close")
        self.assertEqual(self.nxt(rec(), detail(mergeable="CONFLICTING"))["who"], "loop")
        self.assertEqual(self.nxt(rec(), detail(contexts=[run("v", "FAILURE", "2026-11-14T01:00:00Z")]))["act"], "agent")
        self.assertEqual(self.nxt(rec(), detail(contexts=[run("v", "CANCELLED", "2026-11-14T01:00:00Z")]))["act"], "rerun")
        self.assertEqual(self.nxt(rec(), detail(merge_state="BEHIND"))["act"], "update-branch")
        self.assertEqual(self.nxt(rec(), detail(review="CHANGES_REQUESTED"))["act"], "agent")
        gated = self.nxt(rec(labels=["needs-amr"]), detail())
        self.assertEqual((gated["who"], gated["act"]), ("amr", "merge"))
        self.assertEqual(self.nxt(rec(), detail())["who"], "agent")  # ungated, green, merge commits allowed

    def test_github_actions_pr_without_ci(self):
        n = self.nxt(rec(author="app/github-actions", bot=True), detail(contexts=[]))
        self.assertEqual(n["who"], "amr")
        self.assertIn("FLEET_TOKEN", n["action"])


class BuildTests(unittest.TestCase):
    def test_batches_kinds_and_counts(self):
        recs = [rec(id=f"PR_{i}", repo=f"o/r{i}", number=i + 1, head="chore/agent-context-kit") for i in range(3)]
        recs.append(rec(id="PR_d", repo="o/r9", number=9, author="dependabot[bot]", bot=True, head="dependabot/npm/x",
                        title="Bump x from 1.2.0 to 1.2.1", labels=["security"]))
        recs.append(rec(id="PR_e", repo="o/r8", number=9, head="dependabot/npm/x"))
        dets = {r["id"]: detail(files=[{"path": "CLAUDE.md", "change": "MODIFIED"}]) for r in recs[:3]}
        doc = pq.build(recs, dets, CFG, NOW)
        self.assertEqual([b["head"] for b in doc["batches"]], ["chore/agent-context-kit"])
        self.assertEqual(doc["batches"][0]["count"], 3)
        row0 = next(r for r in doc["rows"] if r["key"] == "o/r0#1")
        self.assertIn("batch", row0["kinds"])
        self.assertIn("harness", row0["kinds"])
        dep = next(r for r in doc["rows"] if r["key"] == "o/r9#9")
        self.assertEqual(set(dep["kinds"]) & {"dependabot", "security", "batch"}, {"dependabot", "security"})
        self.assertEqual(doc["counts"]["total"], 5)
        self.assertEqual(doc["counts"]["unread"], 2)
        self.assertEqual(sum(doc["counts"]["who"].values()), 5)

    def test_triage_comment_is_a_hint(self):
        body = ("**Next action:** Amr decides the guard policy, then merges.\nGated: it changes `.github/x`.\n"
                "Question: should it drop out? If yes: `gh pr merge 830 --repo bamr87/bamr87 --merge`.\n\n"
                "<sub>Triage by a Claude Code session.</sub>\n" + pq.TRIAGE_MARKER)
        t = pq.parse_triage(body)
        self.assertEqual(t["who_hint"], "amr")
        self.assertTrue(t["next_action"].startswith("Amr decides"))
        self.assertEqual(t["commands"], ["gh pr merge 830 --repo bamr87/bamr87 --merge"])
        self.assertIn("drop out", t["question"])
        self.assertIsNone(pq.parse_triage("no marker here"))
        r = pq.row(rec(), detail(triage={"body": body, "url": "u"}), CFG, NOW, set())
        self.assertEqual(r["triage"]["url"], "u")
        self.assertEqual(r["next"]["who"], "agent")  # the hint never changes the verdict


class ConsistencyTests(unittest.TestCase):
    """What the page says (label, comment, task list) against what the queue reads."""

    BODY = ("## Type Of Change\n\n- [ ] Bug fix\n- [x] New feature\n- [ ] Breaking change\n\n## Verification\n\n"
            "- [x] Docs updated\n- [ ] **CI is green**: tests, lint and build\n* [ ] `Backlog of record` is updated\n")
    TRIAGE = "**Next action:** Amr merges it.\n`gh pr ready 7 --repo o/app && gh pr merge 7 --repo o/app --merge`\n" + pq.TRIAGE_MARKER

    def test_tasks_count_as_github_does_and_set_the_templates_options_aside(self):
        t = pq.tasks_of(self.BODY)
        self.assertEqual((t["total"], t["done"]), (6, 2))       # what GitHub shows: 2 of 6 tasks
        self.assertEqual((t["open"], t["options"]), (2, 2))     # two unticked options are a choice, not work
        self.assertEqual(t["items"], ["CI is green: tests, lint and build", "Backlog of record is updated"])
        self.assertTrue(t["ci_open"])
        self.assertIsNone(pq.tasks_of("no checkbox here"))
        self.assertIsNone(pq.tasks_of(None))
        self.assertEqual(pq.tasks_of("- [x] done\n- [X] also done")["open"], 0)

    def test_a_gated_pull_request_without_the_label_is_flagged(self):
        gated = detail(files=[{"path": "docs/constitution.md", "change": "MODIFIED"}], repo={"merge_commit": True, "gate_label": False})
        r = pq.row(rec(), gated, CFG, NOW, set())
        self.assertTrue(r["gate"]["gated"])
        self.assertEqual(r["label"], {"state": "missing", "repo_has_label": False})
        self.assertIn("unlabelled", r["flags"])
        labelled = pq.row(rec(labels=["needs-amr"]), gated, CFG, NOW, set())
        self.assertEqual(labelled["label"]["state"], "labelled")
        self.assertNotIn("unlabelled", labelled["flags"])
        ungated = pq.row(rec(), detail(), CFG, NOW, set())
        self.assertEqual(ungated["label"], {"state": "not-needed"})   # no label read: repo_has_label stays unknown
        self.assertNotIn("unlabelled", ungated["flags"])

    def test_comment_is_none_current_or_stale_by_facts_alone(self):
        none = pq.row(rec(), detail(), CFG, NOW, set())
        self.assertEqual(none["comment"], {"state": "none"})
        self.assertIn("no-comment", none["flags"])
        written = {"body": self.TRIAGE, "updated_at": "2026-11-14T02:00:00Z"}
        current = pq.row(rec(draft=True), detail(triage=written, head_at="2026-11-13T00:00:00Z"), CFG, NOW, set())
        self.assertEqual(current["comment"], {"state": "current"})
        self.assertFalse({"no-comment", "stale-comment"} & set(current["flags"]))
        moved = pq.row(rec(), detail(triage=written, head_at="2026-11-15T00:00:00Z", mergeable="CONFLICTING"), CFG, NOW, set())
        self.assertEqual(moved["comment"]["state"], "stale")
        self.assertEqual(moved["comment"]["why"], ["commits were pushed after it was written", "it says mark it ready; it is ready",
                                                   "it says merge; the pull request conflicts with its base"])
        self.assertIn("stale-comment", moved["flags"])
        fixed = {"body": "**Next action:** An agent fixes the failing checks.\n" + pq.TRIAGE_MARKER, "updated_at": "2026-11-14T02:00:00Z"}
        self.assertEqual(pq.row(rec(), detail(triage=fixed), CFG, NOW, set())["comment"]["why"],
                         ["it says fix failing checks; they pass"])

    def test_task_flags_and_the_counts(self):
        with_tasks = detail(tasks=pq.tasks_of(self.BODY))
        r = pq.row(rec(), with_tasks, CFG, NOW, set())
        self.assertEqual(r["tasks"]["open"], 2)
        self.assertTrue({"open-tasks", "tasks-contradict"} <= set(r["flags"]))   # checks are green, the CI task is not ticked
        red = pq.row(rec(), detail(tasks=pq.tasks_of(self.BODY), contexts=[run("verify", "FAILURE", "2026-11-14T01:00:00Z")]), CFG, NOW, set())
        self.assertIn("open-tasks", red["flags"])
        self.assertNotIn("tasks-contradict", red["flags"])
        doc = pq.build([rec(id="PR_1"), rec(id="PR_2", number=8)], {"PR_1": with_tasks, "PR_2": detail()}, CFG, NOW)
        self.assertEqual(doc["counts"]["flags"]["open-tasks"], 1)
        self.assertEqual(doc["counts"]["flags"]["no-comment"], 2)
        self.assertEqual(doc["counts"]["tasks"], {"with": 1, "done": 2, "total": 6})
        self.assertEqual(set(doc["counts"]["flags"]), set(pq.FLAGS))

    def test_an_unread_pull_request_carries_no_flag(self):
        r = pq.row(rec(), {}, CFG, NOW, set())
        self.assertEqual(r["flags"], [])
        self.assertEqual(set(pq.FLAG_TITLES), set(pq.FLAGS))


class ReadinessTests(unittest.TestCase):
    """What is left before a pull request merges (ADR 0012)."""

    GATED = [{"path": "docs/constitution.md", "change": "MODIFIED"}]

    def ready(self, r=None, d=None):
        return pq.row(r or rec(), d or detail(trace={"ok": True, "exempt": False}), CFG, NOW, set())["readiness"]

    def states(self, rd):
        return {i["key"]: i["state"] for i in rd["items"]}

    def test_an_ungated_green_pull_request_is_ready_for_an_agent(self):
        rd = self.ready()
        self.assertEqual((rd["verdict"], rd["left"], rd["merge"]), ("ready", 0, "agent"))
        self.assertEqual(self.states(rd), {"ci": "done", "base": "done", "state": "done", "gate": "done", "trace": "done", "review": "note"})

    def test_the_gate_is_held_and_never_work(self):
        rd = self.ready(rec(labels=["needs-amr"]), detail(files=self.GATED, trace={"ok": True, "exempt": False}))
        self.assertEqual((rd["verdict"], rd["merge"]), ("ready", "maintainer"))
        self.assertEqual((self.states(rd)["gate"], self.states(rd)["label"]), ("held", "done"))
        missing = self.ready(rec(), detail(files=self.GATED, repo={"merge_commit": True, "gate_label": False}))
        self.assertEqual((missing["verdict"], missing["left"]), ("not-ready", 1))
        label = next(i for i in missing["items"] if i["key"] == "label")
        self.assertEqual((label["state"], label["who"], label["act"]), ("todo", "agent", "needs-amr"))
        self.assertIn("the repo has no such label yet", label["text"])

    def test_checks_decide_between_work_and_waiting(self):
        red = self.ready(d=detail(contexts=[run("verify", "FAILURE", "2026-11-14T01:00:00Z")]))
        ci = next(i for i in red["items"] if i["key"] == "ci")
        self.assertEqual((red["verdict"], ci["state"], ci["who"], ci["act"]), ("not-ready", "todo", "agent", "agent"))
        running = self.ready(d=detail(contexts=[run("verify", None, "2026-11-14T01:00:00Z", status="IN_PROGRESS")], trace={"ok": True}))
        self.assertEqual((running["verdict"], running["left"], self.states(running)["ci"]), ("waiting", 0, "wait"))
        none = self.ready(d=detail(contexts=[]))
        self.assertEqual(self.states(none)["ci"], "todo")

    def test_a_conflict_a_draft_and_an_unknown_merge_state(self):
        self.assertEqual(self.states(self.ready(d=detail(mergeable="CONFLICTING")))["base"], "todo")
        self.assertEqual(self.states(self.ready(d=detail(mergeable="UNKNOWN", trace={"ok": True})))["base"], "wait")
        draft = self.ready(rec(draft=True))
        state = next(i for i in draft["items"] if i["key"] == "state")
        self.assertEqual((draft["verdict"], state["state"], state["act"]), ("not-ready", "todo", "ready"))

    def test_a_repo_hold_label_and_a_squash_only_repo_stay_with_a_person(self):
        held = self.ready(rec(labels=["needs-human"]))
        self.assertEqual((held["verdict"], held["merge"], self.states(held)["hold"]), ("ready", "maintainer", "held"))
        squash = self.ready(d=detail(repo={"merge_commit": False, "squash": True, "rebase": False, "private": False, "default_branch": "main"},
                                     trace={"ok": True}))
        self.assertEqual((squash["merge"], self.states(squash)["method"]), ("maintainer", "held"))

    def row(self, r=None, d=None):
        return pq.row(r or rec(), d or detail(trace={"ok": True, "exempt": False}), CFG, NOW, set())

    def test_an_agent_is_offered_the_merge_only_when_nothing_is_left(self):
        """2026-12-01: rows with open review threads or unticked tasks sat in the agent-merge group while
        readiness said not ready; a merge plan would have taken them past an unanswered finding."""
        clean = self.row()
        self.assertEqual((clean["next"]["who"], clean["next"]["act"], clean["group"]), ("agent", "merge", "agent-merge"))
        threads = self.row(d=detail(trace={"ok": True}, unresolved_threads=2))
        self.assertEqual((threads["next"]["who"], threads["group"]), ("author", "author"))
        self.assertIn("review threads", threads["next"]["action"])
        self.assertIn("2 unresolved review thread(s)", threads["next"]["why"])
        tasks = self.row(d=detail(trace={"ok": True}, tasks={"total": 3, "done": 2, "open": 1, "items": ["Manual check"]}))
        self.assertEqual((tasks["next"]["who"], tasks["group"]), ("author", "author"))
        self.assertIn("unticked tasks", tasks["next"]["action"])

    def test_a_hold_label_a_squash_repo_and_a_reviewed_loop_go_to_the_maintainer(self):
        for r, d in ((rec(labels=["human-review"]), None),
                     (rec(head="ai-evolution/20261130-1", labels=["ai-evolution", "automation"]), None),
                     (rec(), detail(repo={"merge_commit": False, "squash": True, "rebase": False, "private": False,
                                          "default_branch": "main"}, trace={"ok": True}))):
            got = self.row(r, d)
            self.assertEqual((got["next"]["who"], got["next"]["act"], got["group"]), ("amr", "merge", "decide"), got["key"])
        loop = self.row(rec(head="ai-evolution/20261130-1"))
        self.assertEqual((loop["readiness"]["merge"], self.states(loop["readiness"])["loop"]), ("maintainer", "held"))
        self.assertIn("docs/EVOLUTION.md", loop["next"]["why"])
        self.assertIsNone(pq.reviewed_loop(rec(head="docs/evolution-notes")), "only the loop's own prefix or label")

    def test_a_second_read_row_is_held_by_everything_that_holds_a_merge(self):
        files = [{"path": "docs/adr/0001-x.md", "change": "MODIFIED"}]
        for r in (rec(labels=["human-review"]), rec(labels=["do-not-merge"]), rec(head="ai-evolution/20261130-1")):
            got = self.row(r, detail(files=files, trace={"ok": True}))
            self.assertEqual((got["next"]["who"], got["group"], got["readiness"]["merge"]), ("amr", "decide", "maintainer"), got["next"])
        threads = self.row(d=detail(files=files, trace={"ok": True}, unresolved_threads=3))
        self.assertEqual((threads["next"]["who"], threads["group"]), ("author", "author"))

    def test_settle_waits_on_a_wait_item_and_never_merges_unchecked(self):
        merge = {"who": "agent", "action": "merge it", "act": "merge", "why": "ok"}
        waiting = pq.settle_next({"key": "o/app#7", "next": merge, "readiness": {"verdict": "waiting", "merge": "agent", "items": [
            {"key": "base", "state": "wait", "text": "GitHub has not yet said whether it merges"}]}})
        self.assertEqual((waiting["who"], waiting["why"]), ("loop", "GitHub has not yet said whether it merges"))
        unchecked = pq.settle_next({"key": "o/app#7", "next": merge})
        self.assertEqual((unchecked["who"], unchecked["action"]), ("loop", "read its merge readiness"))
        self.assertIn("tools/dash prs ready --pr o/app#7", unchecked["command"])
        other = {"who": "amr", "action": "review and merge it", "act": "merge", "why": "gated"}
        self.assertIs(pq.settle_next({"next": other, "readiness": {}}), other, "only an agent's merge is settled")

    def test_trace_tasks_threads_and_review(self):
        untraced = self.ready(d=detail(trace={"ok": False, "exempt": False}))
        self.assertEqual((untraced["verdict"], self.states(untraced)["trace"]), ("ready", "note"))   # § 28.4 is warn-only
        bot = self.ready(rec(author="dependabot", bot=True), detail(trace={"ok": False, "exempt": False}))
        self.assertNotIn("trace", self.states(bot))                      # a bump or a release cites nothing
        unknown = self.ready(d=detail())                                    # a read that did not ask says nothing
        self.assertNotIn("trace", self.states(unknown))
        body = "- [x] Docs updated\n- [ ] **CI is green**\n- [ ] Manual check on a phone\n- [ ] Bug fix\n"
        tasks = self.ready(d=detail(tasks=pq.tasks_of(body), trace={"ok": True}))
        item = next(i for i in tasks["items"] if i["key"] == "tasks")
        self.assertEqual((item["state"], item["who"]), ("todo", "author"))
        self.assertIn("1 unticked task(s)", item["text"])                 # the CI claim is proven by the green checks
        self.assertIn("Manual check", item["text"])
        self.assertNotIn("CI is green", item["text"])
        red = self.ready(d=detail(tasks=pq.tasks_of(body), trace={"ok": True}, contexts=[run("verify", "FAILURE", "2026-11-14T01:00:00Z")]))
        self.assertIn("2 unticked task(s)", next(i for i in red["items"] if i["key"] == "tasks")["text"])  # red: still open
        ticked = self.ready(d=detail(tasks=pq.tasks_of("- [x] Docs updated\n- [ ] Bug fix\n"), trace={"ok": True}))
        self.assertEqual(self.states(ticked)["tasks"], "done")              # an unticked template option is not work
        only_ci = self.ready(d=detail(tasks=pq.tasks_of("- [x] Docs updated\n- [ ] **CI is green**: tests, lint\n"), trace={"ok": True}))
        self.assertEqual((only_ci["verdict"], self.states(only_ci)["tasks"]), ("ready", "done"))
        self.assertIn("1 unticked CI claim(s) the passing checks prove", next(i for i in only_ci["items"] if i["key"] == "tasks")["text"])
        cached = {"total": 2, "done": 1, "open": 1, "options": 0, "items": ["CI is green (checks running)."], "ci_open": True}
        self.assertEqual(self.states(self.ready(d=detail(tasks=cached, trace={"ok": True})))["tasks"], "done")  # read before ci_items
        # only a task that is nothing but the claim: a manual or local check stays the author's however green CI is
        for text in ("Manual tests pass on a phone", "Smoke checks pass on staging", "Tests pass locally on my mac",
                     "Run the app: checks pass in a browser"):
            t = pq.tasks_of(f"- [ ] {text}\n")
            self.assertEqual(t["ci_items"], 0, text)
            self.assertEqual(self.states(self.ready(d=detail(tasks=t, trace={"ok": True})))["tasks"], "todo", text)
        self.assertEqual(pq.tasks_of("- [ ] Tests pass: not run; no code changed\n- [ ] CI is green (checks running).\n")["ci_items"], 2)
        skipped = detail(tasks=pq.tasks_of("- [ ] **CI is green**\n"), trace={"ok": True},
                         contexts=[run("verify", "SKIPPED", "2026-11-14T01:00:00Z")])
        self.assertEqual(self.states(self.ready(d=skipped))["tasks"], "todo")       # skipped checks prove nothing
        many = {"total": 6, "done": 0, "open": 6, "options": 0, "ci_items": 5, "ci_open": True,
                "items": ["CI is green", "Tests pass", "Checks pass", "CI passes", "All checks pass"]}
        text = next(i for i in self.ready(d=detail(tasks=many, trace={"ok": True}))["items"] if i["key"] == "tasks")["text"]
        self.assertIn("1 unticked task(s) in the description: the open ones are past the first five", text)
        threads = self.ready(d=detail(unresolved_threads=2, trace={"ok": True}))
        self.assertEqual(self.states(threads)["threads"], "todo")
        self.assertEqual(self.states(self.ready(d=detail(review="CHANGES_REQUESTED")))["review"], "todo")
        self.assertEqual(self.states(self.ready(d=detail(review="REVIEW_REQUIRED", trace={"ok": True})))["review"], "wait")
        self.assertEqual(self.states(self.ready(d=detail(review="APPROVED")))["review"], "done")

    def test_unread_waits_and_the_counts_add_up(self):
        unread = pq.row(rec(), {}, CFG, NOW, set())["readiness"]
        self.assertEqual((unread["verdict"], [i["key"] for i in unread["items"]]), ("waiting", ["read"]))
        doc = pq.build([rec(id="PR_1"), rec(id="PR_2", number=8, draft=True), rec(id="PR_3", number=9)],
                       {"PR_1": detail(), "PR_2": detail()}, CFG, NOW)
        self.assertEqual(doc["counts"]["readiness"], {"ready": 1, "waiting": 1, "not-ready": 1})
        for i in [i for r in doc["rows"] for i in r["readiness"]["items"]]:
            self.assertIn(i["state"], pq.ITEM_STATES)

    def test_the_reports_own_status_is_never_one_of_the_checks(self):
        own = {"__typename": "StatusContext", "context": pq.READINESS_CONTEXT, "state": "PENDING", "createdAt": "2026-11-14T02:00:00Z"}
        rows = pq.collapse_checks([run("verify", "SUCCESS", "2026-11-14T01:00:00Z"), own])
        self.assertEqual([c["name"] for c in rows], ["verify"])
        self.assertEqual(pq.checks_summary(rows, "PENDING")["state"], "green")


class ActionTests(unittest.TestCase):
    def test_switches_default_off(self):
        self.assertFalse(pq.action_enabled("merge", pq.config({}))[0])
        self.assertFalse(pq.action_enabled("close", pq.config({}))[0])
        self.assertTrue(pq.action_enabled("ready", pq.config({}))[0])
        on = pq.config({"pr_queue": {"merge": {"enabled": "yes"}}})
        self.assertFalse(on["merge"]["enabled"], "only a literal true turns merge on")

    def test_applies(self):
        r = pq.row(rec(repo="o/noagents"), detail(), CFG, NOW, set())
        self.assertFalse(pq.applies("merge", r, CFG)[0])
        self.assertTrue(pq.applies("comment", r, CFG)[0])
        self.assertFalse(pq.applies("ready", r, CFG)[0])

    def test_update_branch_applies_to_behind_and_to_failing(self):
        """BEHIND exists only where protection asks for an up-to-date branch; a failing pull request may only
        lack its base's fix, so it is a candidate too (the plan reads how far behind it is)."""
        self.assertTrue(pq.applies("update-branch", pq.row(rec(), detail(merge_state="BEHIND"), CFG, NOW, set()), CFG)[0])
        red = pq.row(rec(), detail(merge_state="UNSTABLE", contexts=[run("ci", "FAILURE", "2026-11-14T01:00:00Z")]), CFG, NOW, set())
        self.assertEqual(red["checks"]["state"], "failing")
        self.assertTrue(pq.applies("update-branch", red, CFG)[0])
        self.assertFalse(pq.applies("update-branch", pq.row(rec(), detail(), CFG, NOW, set()), CFG)[0])

    def test_plan_id_is_stable_and_sensitive(self):
        items = [{"key": "o/a#1", "do": True, "op": {"argv": ["gh"]}, "head_sha": "a"}]
        self.assertEqual(pq.plan_id("ready", {}, items), pq.plan_id("ready", {}, [dict(items[0])]))
        self.assertNotEqual(pq.plan_id("ready", {}, items), pq.plan_id("ready", {}, [{**items[0], "head_sha": "b"}]))
        self.assertNotEqual(pq.plan_id("ready", {}, items), pq.plan_id("merge", {}, items))

    def test_comment_body(self):
        body = pq.comment_body(pq.row(rec(), detail(), CFG, NOW, set()), "see #12", "2026-11-15")
        self.assertTrue(body.startswith("**Next action:**"))
        self.assertIn(pq.TRIAGE_MARKER, body)
        self.assertTrue(body.rstrip().endswith(pq.SOURCE_SIGNATURE))
        self.assertIn("see #12", body)


class HubConfigTests(unittest.TestCase):
    def test_hub_block_validates(self):
        import yaml
        fleet = yaml.safe_load((Path(__file__).resolve().parent.parent / "_data" / "fleet.yml").read_text())
        cfg = pq.config(fleet)
        self.assertIn("pr_queue", fleet, "_data/fleet.yml has no pr_queue: block")
        self.assertTrue(cfg["merge"]["enabled"] and cfg["merge"]["on_green"], "merge on green is on (§ 36.2, flow-first)")
        self.assertTrue(cfg["standing"]["enabled"], "standing approval is on (§ 36.2, flow-first)")
        self.assertFalse(cfg["close"]["enabled"], "close stays off until the amendment is ratified")
        allowed = {m for ids in (fleet.get("ai_models") or {}).get("allowed", {}).values() for m in ids or []}
        self.assertIn(cfg["agent"]["model"], allowed, "pr_queue.agent.model must be an exact id (§ 13.3)")
        self.assertIn("bamr87/lifehacker.dev", [str(x).lower() for x in cfg["closeout"]["never_merge"]])


if __name__ == "__main__":
    unittest.main()
