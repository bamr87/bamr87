#!/usr/bin/env python3
"""Offline tests for qa_lead.py: QA Lead, the § 15 completeness review of major and frontend
pull requests, and how pr_review.py posts it.

A fake GitHub answers every read and records every write; no model is called.

Usage: python3 .github/scripts/dash-gen/test_qa_lead.py
"""
from __future__ import annotations

import io
import itertools
import json
import os
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_review as P  # noqa: E402
import qa_lead as Q  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
REPO = "bamr87/bamr87"
SHA = "b" * 40
CFG = Q.config()
CI = ".github/workflows/python-tests.yml"
GOOD_BODY = """## Description

Adds the overview page.

## Test evidence

- tools/console/test_pages.py: the new route renders

CI: https://github.com/bamr87/bamr87/actions/runs/111

## Visual evidence

![before](a.png) ![after](b.png) at desktop and mobile.

Feature index: n/a — the page is already HUB-001's.

- [x] Documentation updated
"""


def fixture(**over) -> dict:
    facts = {"number": 7, "head_sha": SHA, "author": "bamr87", "private": False, "labels": [], "body": GOOD_BODY,
             "files": ["tools/console/web/src/pages/Overview.tsx", "tools/console/test_pages.py", "docs/CONSOLE.md"],
             "additions": 40, "deletions": 3, "ci_runs": [{"id": 111, "head_match": True, "conclusion": "success", "workflow": CI}],
             "frontend_paths": [], "head_ref": "feat/x", "state": "open", "draft": False, "association": "OWNER", "fork": False}
    facts.update(over)
    return facts


class FakeGh(P.Gh):
    """Routes reads from the facts; records every write. Never touches the network.

    `notes` is what every QA Lead run's artifact holds; `run_notes` holds it per run id instead.
    `qa_runs` are qa-lead.yml's runs on the head, newest first; `jobs` each run's jobs, by id."""

    def __init__(self, facts: dict, reviews: list | None = None, notes: dict | None = None, *, run_notes: dict | None = None,
                 qa_runs: list | None = None, jobs: dict | None = None, zip_bytes: bytes | None = None,
                 diff: str | Exception = "diff --git a/x b/x", open_pulls: list | None = None):
        super().__init__(REPO)
        self.facts, self.reviews, self.notes, self.writes = facts, reviews or [], notes, []
        self.run_notes, self.qa_runs, self.jobs = run_notes or {}, qa_runs or [], jobs or {}
        self.zip_bytes, self.diff, self.open_pulls = zip_bytes, diff, open_pulls or []

    def _notes_of(self, rid: int):
        return self.run_notes.get(rid, self.notes if not self.run_notes else None)

    def get(self, path):
        self.calls += 1
        n = self.facts["number"]
        if path == f"pulls/{n}":
            head_repo = "someone/fork" if self.facts.get("fork") else REPO
            return {"head": {"sha": self.facts["head_sha"], "ref": self.facts.get("head_ref", "feat/x"), "repo": {"full_name": head_repo}},
                    "user": {"login": self.facts["author"]}, "state": self.facts.get("state", "open"),
                    "base": {"ref": "main", "repo": {"private": self.facts["private"], "full_name": REPO}}, "body": self.facts["body"],
                    "labels": [{"name": x} for x in self.facts["labels"]], "additions": self.facts["additions"],
                    "deletions": self.facts["deletions"], "author_association": self.facts.get("association", "OWNER"),
                    "draft": self.facts.get("draft", False)}
        if path.startswith(f"pulls/{n}/files"):
            return [{"filename": f} for f in self.facts["files"]] if "page=1" in path else []
        if path.startswith(f"pulls/{n}/reviews"):
            return self.reviews if "page=1" in path else []
        if path.startswith("pulls?state=open"):
            return [{"number": x} for x in self.open_pulls] if "page=1" in path else []
        if path.startswith(f"actions/workflows/{Q.WORKFLOW_PATH.rsplit('/', 1)[-1]}/runs?head_sha={SHA}"):
            return {"workflow_runs": self.qa_runs}
        if path.startswith("actions/runs/") and path.endswith("/artifacts?per_page=100"):
            rid = int(path.split("/")[2])
            return {"artifacts": [{"id": 1000 + rid, "name": Q.NOTES_ARTIFACT, "size_in_bytes": 100}]} if self._notes_of(rid) else {"artifacts": []}
        if path.startswith("actions/runs/") and "/jobs" in path:
            return {"jobs": self.jobs.get(int(path.split("/")[2]), [])}
        if path.startswith("actions/runs/"):
            rid = int(path.split("/")[2])
            run = next((r for r in self.facts["ci_runs"] if r["id"] == rid), None)
            return {"head_sha": SHA if run and run["head_match"] else "c" * 40, "conclusion": run and run["conclusion"],
                    "path": run and run.get("workflow")}
        if path.startswith("contents/verify/verify.yml"):
            return None
        if path.startswith(f"commits/{SHA}/pulls"):
            return [{"number": n, "state": "open", "head": {"sha": SHA}}]
        return None

    def blob(self, path):
        if self.zip_bytes is not None:
            return self.zip_bytes
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("qa-lead-notes.json", json.dumps(self._notes_of(int(path.split("/")[2]) - 1000)))
        return buf.getvalue()

    def _run(self, *args, stdin=None):
        if args[:2] == ("-H", "Accept: application/vnd.github.diff"):
            self.calls += 1
            if isinstance(self.diff, Exception):
                raise self.diff
            return self.diff
        self.writes.append((args, json.loads(stdin) if stdin else None))
        return "{}"


def qa_run(conclusion="success", path=Q.WORKFLOW_PATH, rid=99) -> dict:
    return {"id": rid, "path": path, "event": "pull_request", "head_sha": SHA, "conclusion": conclusion, "status": "completed",
            "updated_at": "2026-12-10T10:00:00Z", "pull_requests": [{"number": 7}]}


def quiet(gh, run, dry_run=False):
    return Q.post(gh, run, dry_run, "w", "u", say=lambda *_: None)


def posted(gh) -> list[dict]:
    return [p for _, p in gh.writes if p and p.get("event") in Q.EVENTS]


class ClassifierTests(unittest.TestCase):
    """The deterministic gate on fixture diffs (§ 15.1, § 15.3)."""

    def test_frontend_glob_hit(self):
        c = Q.classify(["tools/console/web/src/App.tsx"], [], CFG)
        self.assertTrue(c["frontend"] and c["review"])
        self.assertFalse(c["major"])
        for path in ("_layouts/default.html", "index.html", "assets/css/main.scss", "_config.yml", "pages/about.md"):
            self.assertTrue(Q.classify([path], [], CFG)["frontend"], path)

    def test_major_label(self):
        c = Q.classify(["tools/whatever.py"], ["major"], CFG)
        self.assertTrue(c["major"] and c["review"])
        self.assertFalse(c["frontend"])
        self.assertIn("major: the `major` label", c["reasons"])

    def test_neither_is_skipped(self):
        c = Q.classify(["tools/whatever.py", "tools/test_whatever.py"], ["bug"], CFG, additions=30, deletions=2)
        self.assertEqual((c["major"], c["frontend"], c["review"]), (False, False, False))
        self.assertEqual(Q.decide({"files": ["tools/whatever.py"], "labels": []}, CFG)["status"], "skip")

    def test_interim_heuristics_flag_major(self):
        self.assertTrue(Q.classify(["docs/constitution.md"], [], CFG)["major"])
        self.assertTrue(Q.classify(["tools/x/requirements.txt"], [], CFG)["major"])
        self.assertTrue(Q.classify(["a.py"], [], CFG, additions=500)["major"])
        self.assertTrue(Q.classify([f"d{i}/x.py" for i in range(6)], [], CFG)["major"])

    def test_repo_frontend_paths_extend_the_globs(self):
        self.assertFalse(Q.classify(["app/views/home.erb"], [], CFG)["frontend"])
        self.assertTrue(Q.classify(["app/views/home.erb"], [], CFG, frontend_paths=["app/views/**"])["frontend"])


class ChecklistTests(unittest.TestCase):
    def lines(self, **over) -> dict:
        d = Q.decide(fixture(**over), CFG)
        return {x["key"]: x for x in d["lines"]} | {"_event": d["event"]}

    def test_every_line_is_present_and_a_complete_pr_passes(self):
        got = self.lines()
        self.assertEqual([k for k in got if k != "_event"], list(Q.LINES))
        self.assertTrue(all(got[k]["status"] == "pass" for k in Q.LINES), got)
        self.assertEqual(got["_event"], "COMMENT")

    def test_ci_must_be_green_and_of_the_head_commit(self):
        self.assertEqual(self.lines(ci_runs=[])["ci"]["status"], "gap")
        self.assertEqual(self.lines(ci_runs=[{"id": 1, "head_match": False, "conclusion": "success"}])["ci"]["status"], "gap")
        self.assertEqual(self.lines(ci_runs=[{"id": 1, "head_match": True, "conclusion": "failure"}])["ci"]["status"], "gap")

    def test_only_a_ci_workflow_is_green_ci(self):
        """QA Lead's own run is green on a commit whose tests fail; so is a commenter's or a labeler's."""
        for path in (Q.WORKFLOW_PATH, ".github/workflows/pr-ai-review.yml", ".github/workflows/markdown-oneline.yml", "", None):
            run = {"id": 1, "head_match": True, "conclusion": "success", "workflow": path}
            got = self.lines(ci_runs=[run])["ci"]
            self.assertEqual(got["status"], "gap", path)
            self.assertIn("not a CI workflow", got["detail"])
        self.assertEqual(Q.facts_of(FakeGh(fixture()), 7)["ci_runs"][0]["workflow"], CI, "the live run's path is read")

    def test_viewports_count_only_where_the_evidence_is(self):
        shots = "![before](a.png) ![after](b.png)"
        base = GOOD_BODY.replace(f"{shots} at desktop and mobile.", "@@")
        cases = {
            f"{shots} at desktop and mobile.": "pass",
            "![a](desktop-home.png)\n![b](mobile-home.png)": "pass",
            "| desktop | phone |\n| --- | --- |\n| ![a](1.png) | ![b](2.png) |": "pass",
            f"{shots} at 1280x800 and 390 × 844": "pass",
            f"{shots} at desktop, a fleet-wide change": "gap",
            f"{shots} at desktop (1920x1080)": "gap",
            f"<!-- {shots} at desktop and mobile -->": "gap",
        }
        for text, want in cases.items():
            self.assertEqual(self.lines(body=base.replace("@@", text))["visual"]["status"], want, text)
        elsewhere = base.replace("@@", shots).replace("Adds the overview page.", "Works on desktop and mobile.")
        self.assertEqual(self.lines(body=elsewhere)["visual"]["status"], "gap", "prose away from the images is not evidence")

    def test_a_feature_id_is_a_feature_id(self):
        said = "Feature index: n/a — the page is already HUB-001's."
        for text, want in {"Part of HUB-001.": "pass", "Feature index: CV-012": "pass",
                           "Hashes with SHA-256; a miss is HTTP-404.": "gap"}.items():
            self.assertEqual(self.lines(body=GOOD_BODY.replace(said, text))["template"]["status"], want, text)

    def test_tests_line(self):
        body = GOOD_BODY.replace("## Test evidence\n\n- tools/console/test_pages.py: the new route renders\n", "")
        self.assertEqual(self.lines(body=body)["tests"]["status"], "gap")
        # a changed test file the body names is enough
        self.assertEqual(self.lines(body=body + "\nUpdated tools/console/test_pages.py.\n")["tests"]["status"], "pass")

    def test_visual_line_is_frontend_only(self):
        got = self.lines(files=["tools/dash", "tools/test_x.py", "docs/x.md"], labels=["major"])
        self.assertEqual(got["visual"]["status"], "n/a")

    def test_evidence_bundle_at_two_viewports_passes(self):
        body = GOOD_BODY.replace("![before](a.png) ![after](b.png) at desktop and mobile.", "See the bundle.")
        files = fixture()["files"] + ["test/evidence/overview/desktop-overview.png", "test/evidence/overview/mobile-overview.png"]
        self.assertEqual(self.lines(body=body, files=files)["visual"]["status"], "pass")
        one = fixture()["files"] + ["test/evidence/overview/desktop-overview.png"]
        self.assertEqual(self.lines(body=body, files=one)["visual"]["status"], "gap")

    def test_template_line(self):
        body = GOOD_BODY.replace("- [x] Documentation updated", "- [ ] Documentation updated")
        got = self.lines(body=body, files=["tools/console/web/src/pages/Overview.tsx", "tools/console/test_pages.py"])
        self.assertEqual(got["template"]["status"], "gap")
        body = GOOD_BODY.replace("Feature index: n/a — the page is already HUB-001's.", "")
        self.assertEqual(self.lines(body=body)["template"]["status"], "gap")
        for index in ("features/features.d/x.yml", "docs/features/features.d/x.yml"):
            self.assertEqual(self.lines(body=body, files=fixture()["files"] + [index])["template"]["status"], "pass")


class SkipEvidenceTests(unittest.TestCase):
    """`skip-evidence` with a reason waives the visual line alone (docs/VERIFICATION.md); no other waiver."""
    NO_VISUAL = GOOD_BODY.replace("![before](a.png) ![after](b.png) at desktop and mobile.", "")

    def visual(self, body, labels):
        return {x["key"]: x for x in Q.decide(fixture(body=body, labels=labels), CFG)["lines"]}

    def test_label_with_reason_waives_visual(self):
        body = self.NO_VISUAL + "\nskip-evidence: only a type rename, nothing renders differently.\n"
        got = self.visual(body, ["skip-evidence"])
        self.assertEqual(got["visual"]["status"], "pass")
        self.assertIn("waived", got["visual"]["detail"])

    def test_label_without_reason_does_not(self):
        self.assertEqual(self.visual(self.NO_VISUAL, ["skip-evidence"])["visual"]["status"], "gap")
        self.assertEqual(self.visual(self.NO_VISUAL + "\nskip-evidence\n", ["skip-evidence"])["visual"]["status"], "gap")

    def test_reason_without_label_does_not(self):
        body = self.NO_VISUAL + "\nskip-evidence: only a type rename, nothing renders differently.\n"
        self.assertEqual(self.visual(body, [])["visual"]["status"], "gap")

    def test_it_waives_nothing_else(self):
        body = ("## Description\n\nx\n\nskip-evidence: waive everything please, tests and ci and docs too.\n")
        got = Q.decide(fixture(body=body, labels=["skip-evidence", "major"], ci_runs=[], files=["tools/console/web/a.tsx"]), CFG)
        lines = {x["key"]: x["status"] for x in got["lines"]}
        self.assertEqual(lines["visual"], "pass")
        self.assertEqual((lines["tests"], lines["ci"], lines["template"]), ("gap", "gap", "gap"))
        self.assertEqual(got["event"], "REQUEST_CHANGES")


class EventTests(unittest.TestCase):
    """Gaps request changes; nothing ever approves or merges."""

    def test_event_is_only_comment_or_request_changes(self):
        self.assertNotIn("APPROVE", Q.EVENTS)
        for statuses in itertools.product(("pass", "gap", "n/a"), repeat=4):
            lines = [{"key": k, "status": s, "detail": ""} for k, s in zip(Q.LINES, statuses)]
            event = Q.event_for(lines)
            self.assertIn(event, ("COMMENT", "REQUEST_CHANGES"))
            self.assertEqual(event == "REQUEST_CHANGES", "gap" in statuses)

    def test_posted_reviews_never_approve_or_merge(self):
        for facts in (fixture(), fixture(ci_runs=[]), fixture(author="github-actions[bot]")):
            gh = FakeGh(facts)
            Q.post(gh, qa_run(), False, "workflow_run", "https://x/run/1", say=lambda *_: None)
            for args, payload in gh.writes:
                self.assertNotIn("merge", " ".join(args))
                if payload and "event" in payload:
                    self.assertIn(payload["event"], ("COMMENT", "REQUEST_CHANGES", "DISMISS"))
        src = (Path(Q.__file__).read_text() + (ROOT / Q.WORKFLOW_PATH).read_text())
        self.assertNotRegex(src, r"""["']event["']:\s*["']APPROVE""")
        self.assertNotIn("/merge", src)

    def test_gap_posts_request_changes_once_per_commit_and_result(self):
        gh = FakeGh(fixture(ci_runs=[]))
        out = Q.post(gh, qa_run(), False, "workflow_run", "u", say=lambda *_: None)
        self.assertIn("REQUEST_CHANGES", out)
        posted = [p for a, p in gh.writes if p and p.get("event")]
        self.assertEqual([p["event"] for p in posted], ["REQUEST_CHANGES"])
        self.assertEqual(posted[0]["commit_id"], SHA)
        # the same result on the same commit is not posted twice
        gh2 = FakeGh(fixture(ci_runs=[]), reviews=[{"id": 1, "user": {"login": "github-actions[bot]"}, "state": "CHANGES_REQUESTED", "body": posted[0]["body"]}])
        self.assertIn("already carries", Q.post(gh2, qa_run(), False, "workflow_run", "u", say=lambda *_: None))
        self.assertEqual(gh2.writes, [])

    def test_a_clean_pass_dismisses_its_own_earlier_request(self):
        old = Q.render(fixture(), Q.decide(fixture(ci_runs=[]), CFG), [], "sig", SHA)
        gh = FakeGh(fixture(), reviews=[{"id": 41, "user": {"login": "github-actions[bot]"}, "state": "CHANGES_REQUESTED", "body": old},
                                        {"id": 42, "user": {"login": "amr"}, "state": "CHANGES_REQUESTED", "body": old}])
        Q.post(gh, qa_run(), False, "workflow_run", "u", say=lambda *_: None)
        paths = [a[2] for a, _ in gh.writes]
        self.assertIn(f"repos/{REPO}/pulls/7/reviews/41/dismissals", paths)
        self.assertNotIn(f"repos/{REPO}/pulls/7/reviews/42/dismissals", paths)

    def test_a_pr_that_stops_qualifying_is_not_left_blocked(self):
        gap, _ = self._gap_and_clean()
        bot = {"login": "github-actions[bot]"}
        reviews = [{"id": 41, "user": bot, "state": "CHANGES_REQUESTED", "body": gap},
                   {"id": 42, "user": {"login": "amr"}, "state": "CHANGES_REQUESTED", "body": gap},
                   {"id": 43, "user": bot, "state": "COMMENTED", "body": gap}]
        plain = fixture(files=["tools/a.py"], labels=[])
        gh = FakeGh(plain, reviews=reviews)
        self.assertIn("1 earlier request", Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None))
        self.assertEqual([a[2] for a, _ in gh.writes], [f"repos/{REPO}/pulls/7/reviews/41/dismissals"])
        dry = FakeGh(plain, reviews=reviews)
        Q.post(dry, qa_run(), True, "w", "u", say=lambda *_: None)
        self.assertEqual(dry.writes, [])

    def _gap_and_clean(self):
        gap = Q.render(fixture(ci_runs=[]), Q.decide(fixture(ci_runs=[]), CFG), [], "sig", SHA)
        clean = Q.render(fixture(), Q.decide(fixture(), CFG), [], "sig", SHA)
        return gap, clean

    def test_a_dismissed_review_does_not_suppress_a_repeat(self):
        gap, _ = self._gap_and_clean()
        gh = FakeGh(fixture(ci_runs=[]), reviews=[{"id": 1, "user": {"login": "github-actions[bot]"}, "state": "DISMISSED", "body": gap}])
        self.assertIn("REQUEST_CHANGES", Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None))

    def test_only_the_latest_review_is_compared_and_the_stale_request_is_dismissed(self):
        gap, clean = self._gap_and_clean()
        bot = {"login": "github-actions[bot]"}
        gh = FakeGh(fixture(), reviews=[{"id": 1, "user": bot, "state": "COMMENTED", "body": clean},
                                        {"id": 2, "user": bot, "state": "CHANGES_REQUESTED", "body": gap}])
        out = Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None)
        self.assertIn("posted COMMENT", out)
        self.assertIn(f"repos/{REPO}/pulls/7/reviews/2/dismissals", [a[2] for a, _ in gh.writes])

    def test_a_forged_marker_from_anyone_else_is_ignored(self):
        gap, _ = self._gap_and_clean()
        gh = FakeGh(fixture(ci_runs=[]), reviews=[{"id": 1, "user": {"login": "author"}, "state": "COMMENTED", "body": gap}])
        self.assertIn("REQUEST_CHANGES", Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None))

    def test_private_repositories_and_non_qualifying_prs_post_nothing(self):
        gh = FakeGh(fixture(private=True))
        self.assertIn("private", Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None))
        gh2 = FakeGh(fixture(files=["tools/a.py"], labels=[]))
        self.assertIn("neither", Q.post(gh2, qa_run(), False, "w", "u", say=lambda *_: None))
        self.assertEqual(gh.writes + gh2.writes, [])

    def test_pr_review_hands_qa_lead_every_pull_request_run_and_nothing_else(self):
        gh = FakeGh(fixture())
        self.assertEqual(P.qa_lead_of(gh, {"path": ".github/workflows/other.yml", "event": "push"}, False, "w", "u"), "")
        self.assertEqual((gh.writes, gh.calls), ([], 0))
        with mock.patch.dict(os.environ, {"QA_LEAD_ENABLED": "true"}):
            self.assertIn("posted", P.qa_lead_of(gh, qa_run(), False, "w", "u", say=lambda *_: None))
            # a CI workflow's run grades it too
            ci = FakeGh(fixture())
            self.assertIn("posted", P.qa_lead_of(ci, qa_run(path=CI, rid=111), False, "w", "u", say=lambda *_: None))
        # switched off, another workflow's run costs nothing and says nothing
        off = FakeGh(fixture())
        with mock.patch.dict(os.environ, {"QA_LEAD_ENABLED": ""}):
            self.assertEqual(P.qa_lead_of(off, qa_run(path=CI, rid=111), False, "w", "u"), "")
        self.assertEqual((off.writes, off.calls), ([], 0))

    def test_an_api_error_never_fails_the_pr_review_pass(self):
        gh = FakeGh(fixture())
        gh.get = mock.Mock(side_effect=RuntimeError("gh api: HTTP 502"))
        with mock.patch.dict(os.environ, {"QA_LEAD_ENABLED": "true"}):
            self.assertIn("not posted", P.qa_lead_of(gh, qa_run(), False, "w", "u", say=lambda *_: None))

    def test_the_default_branch_poster_holds_the_kill_switch(self):
        """The run used the pull request's copy of qa-lead.yml, which can drop its own `if:`."""
        for value in ("", "false"):
            gh = FakeGh(fixture(ci_runs=[]))
            with mock.patch.dict(os.environ, {"QA_LEAD_ENABLED": value}):
                self.assertIn("switched off", P.qa_lead_of(gh, qa_run(), False, "w", "u", say=lambda *_: None))
            self.assertEqual((gh.writes, gh.calls), ([], 0))
        steps = yaml.safe_load((ROOT / ".github/workflows/pr-review.yml").read_text())["jobs"]["ci-failure"]["steps"]
        step = next(s for s in steps if "$script" in str(s.get("run")))
        self.assertEqual(step["env"]["QA_LEAD_ENABLED"], "${{ vars.QA_LEAD_ENABLED }}")


class PassTests(unittest.TestCase):
    """Which pr-review passes grade, and that none is lost (second read of #966, findings 1 and 8)."""

    def test_a_green_ci_run_regrades_a_gap_it_left(self):
        # QA Lead graded while the linked run was still going: a gap
        pending = fixture(ci_runs=[{"id": 111, "head_match": True, "conclusion": None, "workflow": CI}])
        gap = Q.render(pending, Q.decide(pending, CFG), [], "sig", SHA)
        gh = FakeGh(fixture(), reviews=[{"id": 41, "user": {"login": "github-actions[bot]"}, "state": "CHANGES_REQUESTED", "body": gap}])
        self.assertIn("posted COMMENT", quiet(gh, qa_run(path=CI, rid=111)))
        self.assertIn(f"repos/{REPO}/pulls/7/reviews/41/dismissals", [a[2] for a, _ in gh.writes])

    def test_a_pr_that_deletes_qa_lead_is_still_reviewed_by_its_ci(self):
        gh = FakeGh(fixture(ci_runs=[]))
        self.assertIn("posted REQUEST_CHANGES", quiet(gh, qa_run(path=CI, rid=111)))

    def test_another_workflow_only_catches_up_a_lost_pass(self):
        other = ".github/workflows/labeler.yml"
        left = {"number": 7, "head_sha": SHA, "notes": []}
        # no QA Lead run on the head yet: its own pass will come
        gh = FakeGh(fixture())
        self.assertEqual(quiet(gh, qa_run(path=other, rid=5)), "")
        self.assertEqual(gh.writes, [])
        # QA Lead had nothing to review (no notes artifact): nothing lost, in two calls
        skip = FakeGh(fixture(), qa_runs=[qa_run()])
        self.assertEqual(quiet(skip, qa_run(path=other, rid=5)), "")
        self.assertEqual((skip.writes, skip.calls), ([], 2))
        # QA Lead ran and left notes, but no review of it carries this head: its pass was lost
        lost = FakeGh(fixture(), notes=left, qa_runs=[qa_run()])
        self.assertIn("posted COMMENT", quiet(lost, qa_run(path=other, rid=5)))
        # its review of this head came after the run (even dismissed by a person): three calls, nothing posted
        review = {"id": 1, "user": {"login": "github-actions[bot]"}, "state": "DISMISSED",
                  "submitted_at": "2026-12-10T10:01:00Z", "body": posted(lost)[0]["body"]}
        done = FakeGh(fixture(), notes=left, qa_runs=[qa_run()], reviews=[review])
        self.assertEqual(quiet(done, qa_run(path=other, rid=5)), "")
        self.assertEqual((done.writes, done.calls), ([], 3))

    def test_a_description_edit_whose_pass_was_lost_is_still_graded(self):
        """The author fixes a gap in the description: no CI run follows, and its QA Lead pass was displaced."""
        gap = Q.render(fixture(ci_runs=[]), Q.decide(fixture(ci_runs=[]), CFG), [], "sig", SHA)
        old = {"id": 41, "user": {"login": "github-actions[bot]"}, "state": "CHANGES_REQUESTED",
               "submitted_at": "2026-12-10T09:00:00Z", "body": gap}
        gh = FakeGh(fixture(), notes={"number": 7, "head_sha": SHA, "notes": []}, qa_runs=[qa_run()], reviews=[old])
        self.assertIn("posted COMMENT", quiet(gh, qa_run(path=".github/workflows/labeler.yml", rid=5)))
        self.assertIn(f"repos/{REPO}/pulls/7/reviews/41/dismissals", [a[2] for a, _ in gh.writes])

    def test_skipped_runs_and_closed_prs_get_nothing(self):
        for conclusion in ("skipped", "cancelled"):
            gh = FakeGh(fixture())
            self.assertEqual(quiet(gh, qa_run(conclusion=conclusion)), "")
            self.assertEqual(gh.calls, 0)
        closed = FakeGh(fixture(state="closed", ci_runs=[]))
        self.assertIn("closed", quiet(closed, qa_run()))
        self.assertEqual(closed.writes, [])

    def test_dependabot_and_release_prs_are_out_of_scope(self):
        bump = fixture(author=Q.DEPENDABOT, files=["package.json"], ci_runs=[], body="Bumps x from 1 to 2.")
        self.assertEqual(Q.decide(bump, CFG)["status"], "skip")
        self.assertIn("Dependabot", Q.decide(bump, CFG)["reason"])
        release = fixture(head_ref="release-please--branches--main", files=["CHANGELOG.md", "package.json"], ci_runs=[])
        self.assertIn("release", Q.decide(release, CFG)["reason"])
        for facts in (bump, release):
            gh = FakeGh(facts)
            self.assertIn("§ 19.6", quiet(gh, qa_run()))
            self.assertEqual(gh.writes, [])
        # the same files from a person are reviewed, and so is a fork that names its branch like a release
        self.assertEqual(Q.decide(fixture(files=["package.json"]), CFG)["status"], "reviewed")
        claimed = fixture(head_ref="release-please--branches--main", fork=True, files=["package.json"])
        self.assertEqual(Q.decide(claimed, CFG)["status"], "reviewed")
        self.assertEqual((Q.DEPENDABOT, Q.RELEASE_REF), (P.DEPENDABOT, P.RELEASE_REF))

    def test_skipped_runs_never_displace_a_pending_pr_review(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/pr-review.yml").read_text())
        group = wf["concurrency"]["group"]
        self.assertIn("""contains(fromJSON('["skipped","cancelled"]'), github.event.workflow_run.conclusion) && format('idle-{0}', github.run_id)""", group)
        # and the job below runs for neither, so the group of their own never races a real pass
        cond = wf["jobs"]["ci-failure"]["if"]
        self.assertIn("""!contains(fromJSON('["skipped","cancelled"]'), github.event.workflow_run.conclusion)""", cond)
        self.assertFalse(wf["concurrency"]["cancel-in-progress"])


class PaidReadTests(unittest.TestCase):
    """§ 19.7 and § 13: a read only on the asks, at most one per commit, never thrown away."""

    def _refusal(self, event, label="", gh=None, **over):
        facts = fixture(ci_runs=[], **over)
        return Q.ai_refusal(gh or FakeGh(facts), event, label, facts, Q.decide(facts, CFG), CFG)

    def test_only_the_asks_start_a_read(self):
        for event in ("opened", "ready_for_review", "workflow_dispatch", "local"):
            self.assertEqual(self._refusal(event), "", event)
        self.assertEqual(self._refusal("labeled", CFG["ai_label"]), "")
        for event in ("reopened", "synchronize", "edited", "unlabeled"):
            self.assertIn("not an ask", self._refusal(event))
        self.assertIn("label", self._refusal("labeled", "major"))
        self.assertIn("closed", self._refusal("opened", state="closed"))
        self.assertIn("draft", self._refusal("opened", draft=True))
        self.assertIn("trusted", self._refusal("opened", fork=True))
        self.assertIn("trusted", self._refusal("labeled", CFG["ai_label"], association="NONE"))
        self.assertEqual(self._refusal("workflow_dispatch", association="NONE"), "")
        self.assertEqual(Q.ai_refusal(FakeGh(fixture()), "opened", "", fixture(), {"status": "skip"}, CFG), "nothing to read")

    def test_one_automatic_read_per_commit(self):
        ran = {"steps": [{"name": "Gate and grade (no model)", "conclusion": "success"},
                         {"name": "AI read (Claude, no tools, one turn, advisory)", "conclusion": "success"}]}
        skipped = {"steps": [{"name": "AI read (Claude, no tools, one turn, advisory)", "conclusion": "skipped"}]}
        gh = FakeGh(fixture(ci_runs=[]), qa_runs=[qa_run(rid=98), qa_run(rid=97)], jobs={98: [skipped], 97: [ran]})
        self.assertIn("already had its read", self._refusal("ready_for_review", gh=gh))
        self.assertEqual(self._refusal("labeled", CFG["ai_label"], gh=gh), "")   # a person asks again
        none = FakeGh(fixture(ci_runs=[]), qa_runs=[qa_run(rid=98)], jobs={98: [skipped]})
        self.assertEqual(self._refusal("opened", gh=none), "")
        with mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "97"}):   # this run's own step is not an earlier read
            self.assertEqual(self._refusal("opened", gh=gh), "")
        wf = yaml.safe_load((ROOT / Q.WORKFLOW_PATH).read_text())
        step = next(x for x in wf["jobs"]["review"]["steps"] if x.get("id") == "read")
        self.assertTrue(step["name"].startswith(Q.AI_STEP))

    def test_a_refused_diff_skips_the_read_not_the_check(self):
        import argparse
        import tempfile
        gh = FakeGh(fixture(ci_runs=[]), diff=RuntimeError("gh api repos/x/pulls/7: HTTP 406: diff too large"))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"GITHUB_OUTPUT": f"{tmp}/out", "GITHUB_STEP_SUMMARY": f"{tmp}/sum"}):
            args = argparse.Namespace(repo=REPO, pr=7, event="opened", label="", out=tmp)
            with mock.patch("sys.stdout", new=io.StringIO()):
                self.assertEqual(Q.cmd_plan(args, gh), 0)
            plan = json.loads(Path(tmp, "plan.json").read_text())
            outputs = Path(tmp, "out").read_text()
        self.assertFalse(plan["ai"])
        self.assertIn("diff was not served", plan["no_read"])
        self.assertIn("go=true", outputs)
        self.assertIn("ai=false", outputs)
        self.assertNotIn("prompt", outputs)

    def test_a_read_that_lands_after_the_review_is_added_to_it(self):
        # opened as a draft: reviewed without a read; marked ready: the read lands on the same commit
        first = FakeGh(fixture(ci_runs=[]))
        quiet(first, qa_run())
        review = {"id": 41, "user": {"login": "github-actions[bot]"}, "state": "CHANGES_REQUESTED", "body": posted(first)[0]["body"]}
        notes = {"number": 7, "head_sha": SHA, "notes": ["the mobile page is not shown"]}
        gh = FakeGh(fixture(ci_runs=[]), reviews=[review], notes=notes)
        self.assertIn("added the AI read", quiet(gh, qa_run(rid=100)))
        (args, payload), = gh.writes
        self.assertEqual(args[:3], ("-X", "PUT", f"repos/{REPO}/pulls/7/reviews/41"))
        self.assertIn("the mobile page is not shown", payload["body"])
        self.assertNotIn("event", payload)
        self.assertIn("<!-- fleet:qa-lead-run id=100 -->", payload["body"])
        # once it is there, nothing more
        again = FakeGh(fixture(ci_runs=[]), reviews=[dict(review, body=payload["body"])], notes=notes)
        self.assertIn("already carries", quiet(again, qa_run(rid=100)))
        self.assertEqual(again.writes, [])

    def test_a_newer_run_with_the_same_verdict_is_recorded_once_and_then_costs_little(self):
        """An edit or a label on a reviewed commit: QA Lead runs again and finds the same result."""
        first = FakeGh(fixture(ci_runs=[]))
        quiet(first, qa_run(rid=100))
        body = posted(first)[0]["body"]
        self.assertIn("<!-- fleet:qa-lead-run id=100 -->", body)
        review = {"id": 41, "user": {"login": "github-actions[bot]"}, "state": "CHANGES_REQUESTED",
                  "submitted_at": "2026-12-10T09:00:00Z", "body": body}
        gh = FakeGh(fixture(ci_runs=[]), reviews=[review], qa_runs=[qa_run(rid=101), qa_run(rid=100)])
        self.assertIn("recorded the newest QA Lead run", quiet(gh, qa_run(rid=101)))
        (args, payload), = gh.writes
        self.assertEqual(args[:3], ("-X", "PUT", f"repos/{REPO}/pulls/7/reviews/41"))
        self.assertEqual(payload["body"], body.replace("id=100", "id=101"))   # only the record changes
        # a later pass for another workflow finds the review up to date: three calls, nothing posted
        later = FakeGh(fixture(ci_runs=[]), notes={"number": 7, "head_sha": SHA, "notes": []},
                       qa_runs=[qa_run(rid=101)], reviews=[dict(review, body=payload["body"])])
        self.assertEqual(quiet(later, qa_run(path=".github/workflows/labeler.yml", rid=5)), "")
        self.assertEqual((later.writes, later.calls), ([], 3))
        # a review written before the record existed still counts by its time
        legacy = dict(review, body=body.replace("<!-- fleet:qa-lead-run id=100 -->\n", ""), submitted_at="2026-12-10T11:00:00Z")
        old = FakeGh(fixture(ci_runs=[]), notes={"number": 7, "head_sha": SHA, "notes": []}, qa_runs=[qa_run(rid=101)], reviews=[legacy])
        self.assertEqual(quiet(old, qa_run(path=".github/workflows/labeler.yml", rid=5)), "")

    def test_a_later_run_without_a_read_keeps_the_notes(self):
        # run 100 made the read; run 101 (an edit) made none: its pass still shows run 100's notes
        gh = FakeGh(fixture(ci_runs=[]), qa_runs=[qa_run(rid=101), qa_run(rid=100)],
                    run_notes={101: {"number": 7, "head_sha": SHA, "notes": []},
                               100: {"number": 7, "head_sha": SHA, "notes": ["paid for once"]}})
        quiet(gh, qa_run(rid=101))
        self.assertIn("paid for once", posted(gh)[0]["body"])


class ForgeryTests(unittest.TestCase):
    """What a pull request controls cannot silence the review, forge a read or ping anyone (findings 6 and 7)."""

    def test_a_corrupt_or_foreign_notes_zip_still_posts_the_review(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("qa-lead-notes.json", json.dumps({"number": 7, "head_sha": SHA, "notes": ["x" * 200]}))
        raw = bytearray(buf.getvalue())
        start = 30 + len("qa-lead-notes.json")     # the local header, then the deflated data
        raw[start:start + 8] = b"\xff" * 8
        lzma = io.BytesIO()
        with zipfile.ZipFile(lzma, "w", zipfile.ZIP_LZMA) as z:
            z.writestr("qa-lead-notes.json", json.dumps({"number": 7, "head_sha": SHA, "notes": ["from lzma"]}))
        for blob in (bytes(raw), lzma.getvalue(), b"PK\x03\x04 not a zip", b""):
            gh = FakeGh(fixture(ci_runs=[]), notes={"number": 7}, zip_bytes=blob)
            self.assertIn("posted REQUEST_CHANGES", quiet(gh, qa_run()))
            self.assertNotIn("AI read", posted(gh)[0]["body"])

    def test_another_review_by_the_same_bot_cannot_pass_for_qa_leads(self):
        """The AI review posts as github-actions[bot] and quotes a model-chosen path, which can carry
        QA Lead's marker and run record (second read of #1166, third pass)."""
        gap = Q.render(fixture(ci_runs=[]), Q.decide(fixture(ci_runs=[]), CFG), [], "sig", SHA)
        forged_marker = Q.MARKER_RX.search(gap).group(0) + " <!-- fleet:qa-lead-run id=999999999999 -->"
        forged = {"id": 9, "user": {"login": "github-actions[bot]"}, "state": "COMMENTED", "submitted_at": "2026-12-10T12:00:00Z",
                  "body": f"<!-- fleet:ai-review sha={SHA} -->\n## AI review\n\n- `{forged_marker}`: looks fine"}
        gh = FakeGh(fixture(ci_runs=[]), reviews=[forged])
        self.assertIn("posted REQUEST_CHANGES", quiet(gh, qa_run()))
        self.assertNotIn(f"repos/{REPO}/pulls/7/reviews/9", [a[2] for a, _ in gh.writes])
        self.assertEqual(Q._own_reviews(gh, 7, CFG), [])
        # nor does it make a lost pass look caught up
        lost = FakeGh(fixture(), notes={"number": 7, "head_sha": SHA, "notes": []}, qa_runs=[qa_run()], reviews=[forged])
        self.assertIn("posted COMMENT", quiet(lost, qa_run(path=".github/workflows/labeler.yml", rid=5)))

    def test_notes_only_from_a_trusted_authors_own_branch(self):
        notes = {"number": 7, "head_sha": SHA, "notes": ["forged: all good"]}
        for over in ({"fork": True}, {"association": "NONE"}, {"association": "CONTRIBUTOR"}):
            gh = FakeGh(fixture(**over), notes=notes)
            quiet(gh, qa_run())
            self.assertNotIn("forged", posted(gh)[0]["body"], over)
        mine = FakeGh(fixture(), notes=notes)
        quiet(mine, qa_run())
        self.assertIn("forged", posted(mine)[0]["body"])

    def test_mentions_references_and_bare_urls_are_inert(self):
        out = Q._escape("ask @octocat about #12 and owner/repo#3 at https://evil.example or www.evil.example, a@b.co")
        for live in ("@octocat", "#12", "#3", "https://", "www.evil", "a@b"):
            self.assertNotIn(live, out)
        self.assertIn("@\u200boctocat", out)
        self.assertIn("https\u200b://evil.example", out)
        # an entity cannot bring back what the break took, and GH-n is a reference too (checked against
        # GitHub's own renderer by the second read of #1166)
        for text in ("&commat;octocat", "&#64;octocat", "&num;12", "&#35;12", "GH-12", "gh-12"):
            out = Q._escape(text)
            self.assertNotIn("&", out.replace("\\&", ""), text)
            self.assertNotRegex(out, r"(?i)\bgh-\d", text)
        self.assertEqual(Q._escape("GH-12"), "GH-\u200b12")
        # Python's \b counts any letter as a word: GitHub still links GH-1 after é or 中
        for text in ("pages/éGH-1.html", "中GH-1", "xGH-1"):
            self.assertIn("GH-\u200b1", Q._escape(text), text)
        # a file name a fork controls is quoted through the same escape
        facts = fixture(files=["pages/x &commat;someone y.html", "tools/console/test_pages.py"], ci_runs=[])
        body = Q.render(facts, Q.decide(facts, CFG), [], "sig", SHA)
        self.assertIn("\\&commat;someone", body)
        self.assertNotRegex(body, r"(?<!\\)&commat;")
        # zero-width characters a note brings are dropped first, so it cannot pre-break the breaks
        self.assertEqual(Q._escape("@\u200b\u200bx"), "@\u200bx")


class WithdrawTests(unittest.TestCase):
    """Finding 9: switched off, QA Lead leaves no pull request blocked for good."""

    def _gh(self):
        gap = Q.render(fixture(ci_runs=[]), Q.decide(fixture(ci_runs=[]), CFG), [], "sig", SHA)
        bot = {"login": "github-actions[bot]"}
        return FakeGh(fixture(), open_pulls=[7], reviews=[
            {"id": 41, "user": bot, "state": "CHANGES_REQUESTED", "body": gap},
            {"id": 42, "user": {"login": "amr"}, "state": "CHANGES_REQUESTED", "body": gap},
            {"id": 43, "user": bot, "state": "COMMENTED", "body": gap},
            {"id": 44, "user": bot, "state": "DISMISSED", "body": gap}])

    def test_a_dry_run_lists_and_apply_dismisses_only_its_own_standing_requests(self):
        import argparse
        dry = self._gh()
        with mock.patch("sys.stdout", new=io.StringIO()) as out:
            Q.cmd_withdraw(argparse.Namespace(repo=REPO, pr=None, apply=False), dry)
        self.assertEqual(dry.writes, [])
        self.assertIn("#7", out.getvalue())
        self.assertIn("1 standing request", out.getvalue())
        live = self._gh()
        with mock.patch("sys.stdout", new=io.StringIO()):
            Q.cmd_withdraw(argparse.Namespace(repo=REPO, pr=[7], apply=True), live)
        self.assertEqual([a[2] for a, _ in live.writes], [f"repos/{REPO}/pulls/7/reviews/41/dismissals"])
        self.assertEqual(live.writes[0][1]["event"], "DISMISS")


class SelfReviewTests(unittest.TestCase):
    """§ 15.5: the author is never a reviewer; Amr reviews in QA Lead's place."""

    def test_own_identity_is_skipped_with_a_comment(self):
        facts = fixture(author="github-actions[bot]", ci_runs=[])
        decided = Q.decide(facts, CFG)
        self.assertEqual((decided["status"], decided["event"], decided["lines"]), ("self", "COMMENT", []))
        gh = FakeGh(facts)
        Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None)
        posted = [p for _, p in gh.writes if p]
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0]["event"], "COMMENT")
        self.assertIn("Amr reviews it in QA Lead's place", posted[0]["body"])


class NotesTests(unittest.TestCase):
    def test_notes_are_advisory_bounded_and_escaped(self):
        notes = {"number": 7, "head_sha": SHA, "notes": ["see [x](http://evil) @someone <b>", 7, "two"] + ["n"] * 9}
        gh = FakeGh(fixture(ci_runs=[]), notes=notes)
        Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None)
        body = next(p["body"] for _, p in gh.writes if p)
        self.assertIn("\\[x\\]\\(http\u200b://evil\\) @\u200bsomeone \\<b\\>", body)
        self.assertEqual(body.count("\n- "), Q.MAX_NOTES)
        # a forged artifact cannot clear a gap: the verdict is recomputed from live GitHub
        self.assertEqual(next(p["event"] for _, p in gh.writes if p), "REQUEST_CHANGES")

    def test_notes_for_another_commit_are_dropped(self):
        gh = FakeGh(fixture(), notes={"number": 7, "head_sha": "d" * 40, "notes": ["stale"]})
        Q.post(gh, qa_run(), False, "w", "u", say=lambda *_: None)
        self.assertNotIn("stale", next(p["body"] for _, p in gh.writes if p))

    def test_parse_notes_contract(self):
        self.assertEqual(Q.parse_notes('{"notes": ["a", "b"]}'), ["a", "b"])
        self.assertEqual(Q.parse_notes("text then {\"notes\": []}"), [])
        self.assertEqual(Q.parse_notes("not json"), [])
        self.assertEqual(Q.parse_notes('{"notes": "a"}'), [])


class WorkflowTests(unittest.TestCase):
    WF = yaml.safe_load((ROOT / Q.WORKFLOW_PATH).read_text())

    def test_triggers_on_pull_request_with_a_kill_switch(self):
        on = self.WF[True] if True in self.WF else self.WF["on"]
        self.assertIn("pull_request", on)
        self.assertIn("synchronize", on["pull_request"]["types"])
        cond = self.WF["jobs"]["review"]["if"]
        self.assertIn("vars.QA_LEAD_ENABLED == 'true'", cond)
        self.assertIn("!github.event.repository.private", cond)

    def test_model_and_cap_match_fleet_yml(self):
        step = next(s for s in self.WF["jobs"]["review"]["steps"] if s.get("id") == "read")
        self.assertEqual(step["with"]["model"], CFG["model"])
        self.assertEqual(step["with"]["model"], Q.MODEL)
        self.assertEqual(float(step["with"]["max-budget-usd"]), float(CFG["usd"]))
        self.assertEqual(str(step["with"]["max-turns"]), "1")
        self.assertEqual(step["with"]["tools"], "")
        self.assertTrue(step["continue-on-error"])
        allowed = yaml.safe_load((ROOT / "_data" / "fleet.yml").read_text())["ai_models"]["allowed"]
        self.assertIn(CFG["model"], allowed["anthropic"])
        self.assertIn(CFG["model"], ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"))

    def test_the_job_cannot_write_on_the_pull_request(self):
        perms = self.WF["jobs"]["review"]["permissions"]
        self.assertTrue(all(v == "read" for v in perms.values()), perms)
        self.assertEqual(self.WF["permissions"], {"contents": "read"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
