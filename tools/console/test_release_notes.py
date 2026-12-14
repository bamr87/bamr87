#!/usr/bin/env python3
"""Tests for tools/console/release_notes.py — the release notes' read, cache and reviewer, against an
in-memory PR queue, an in-memory GraphQL API and a fake reviewer session: no network, no model, nothing
written outside a temp dir.

  * the read takes each release pull request's changelog, then the commit and the pull request behind
    each entry, and caches it until the pull request changes or the TTL passes;
  * a release that merged leaves the cache; a missing token says so and leaves each release unread;
  * the reviewer prints a plan and spends nothing without `yes`; with it, one session a release, and a
    review is kept until the release changes; an answer it cannot use is recorded, never stored;
  * the filters, the compact view, the CLI.

Offline, no pytest:  python3 tools/console/test_release_notes.py"""
from __future__ import annotations

import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
TMP = tempfile.mkdtemp(prefix="release-notes-test-")
os.environ["DASH_RELEASES_DIR"] = str(Path(TMP) / "releases")
import release_notes as R  # noqa: E402
from fleetcore import releasenotes as rn  # noqa: E402

SHA_A = "fbdebc77cc5cbcc96629b11bbff18a9e0e54c4e9"
SHA_B = "76f0a77859e1a42361b90dacec060c0a24a96c8d"
BODY = f"""## [0.5.0](https://github.com/o/app/compare/v0.4.1...v0.5.0) (2026-12-12)

### Features

* **ui:** a dark theme ([#12](https://github.com/o/app/issues/12)) ([{SHA_A[:7]}](https://github.com/o/app/commit/{SHA_A}))

### Bug Fixes

* **deps:** restore the lockfile entries ([{SHA_B[:7]}](https://github.com/o/app/commit/{SHA_B}))
* a typo in the footer, closes [#9](https://github.com/o/app/issues/9)
"""
DOCS_BODY = "## [1.0.1](https://github.com/o/docs/compare/v1.0.0...v1.0.1) (2026-12-12)\n\n### Documentation\n\n* a better README\n"


def row(repo="o/app", number=20, updated="2026-12-12T10:00:00Z", age=2):
    return {"key": f"{repo}#{number}", "repo": repo, "number": number, "url": f"https://github.com/{repo}/pull/{number}",
            "title": "chore(main): release", "head_sha": "e" * 40, "updated_at": updated, "age_days": age,
            "checks": {"state": "green"}, "gate": {"gated": True}, "next": {"action": "review and merge it"}}


def pr_node(n, title, body=""):
    return {"number": n, "title": title, "url": f"https://github.com/o/app/pull/{n}", "body": body, "mergedAt": "2026-12-11T00:00:00Z",
            "additions": 10, "deletions": 2, "changedFiles": 3, "author": {"login": "bamr87"}, "labels": {"nodes": [{"name": "feature"}]}}


class FakeGitHub:
    """GitHub's GraphQL over dicts: each release pull request's body, each commit, each pull request."""

    def __init__(self):
        self.bodies = {("o/app", 20): BODY, ("o/docs", 4): DOCS_BODY}
        self.commits = {SHA_A: {"oid": SHA_A, "messageHeadline": "feat(ui): a dark theme (#12)", "additions": 120, "deletions": 4,
                                "changedFilesIfAvailable": 6,
                                "associatedPullRequests": {"nodes": [pr_node(12, "feat(ui): a dark theme", "Adds a dark theme.")]}},
                        SHA_B: {"oid": SHA_B, "messageHeadline": "fix(deps): restore", "additions": 3, "deletions": 1,
                                "changedFilesIfAvailable": 1, "associatedPullRequests": {"nodes": []}}}
        self.prs = {9: pr_node(9, "fix: a typo")}
        self.queries: list[str] = []

    def __call__(self, query, variables, tok, timeout):
        self.queries.append(query)
        assert tok == "t", "the token is passed through"
        data: dict = {}
        for alias, owner, name, n in re.findall(r'(r\d+): repository\(owner: "([^"]+)", name: "([^"]+)"\) \{ pullRequest\(number: (\d+)\)', query):
            body = self.bodies.get((f"{owner}/{name}", int(n)))
            data[alias] = {"pullRequest": {"body": body, "headRefOid": "e" * 40, "updatedAt": "x"} if body is not None else None}
        if "object(expression" in query or re.search(r"\bp\d+: pullRequest", query):
            repo: dict = {}
            for alias, sha in re.findall(r'(c\d+): object\(expression: "([0-9a-f]+)"\)', query):
                repo[alias] = self.commits.get(sha)
            for alias, n in re.findall(r"(p\d+): pullRequest\(number: (\d+)\)", query):
                repo[alias] = self.prs.get(int(n))
            data["repository"] = repo
        return 200, {}, {"data": data}


def queue_of(rows, status="fresh"):
    """Stand in for the PR queue: its release pull requests, as `Q.queue(filters={"kind": "release"})` gives them."""
    def queue(root, **kw):
        assert kw["filters"] == {"kind": "release"}
        return {"status": status, "rows": [dict(r) for r in rows], "warnings": [], "errors": [], "index": {}}
    return queue


ANSWER = {"summary": "A dark theme for everyone, and two fixes.", "audience": "users", "risk": "low",
          "highlights": [{"title": "Dark theme", "text": "Settings has a toggle.", "refs": [SHA_A[:7]]},
                         {"title": "Made up", "text": "not in the release", "refs": ["deadbee"]}],
          "risks": [{"text": "The lockfile change touches every build.", "refs": [SHA_B]}],
          "version": {"ok": True, "note": "a minor fits a feature"}, "verdict": "ship", "why": "small and tested"}


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="root-", dir=TMP))
        (self.root / "_data").mkdir()
        (self.root / "_data" / "fleet.yml").write_text("hub:\n  repo: o/hub\nrelease_notes:\n  ttl_s: 600\n", encoding="utf-8")
        state = Path(TMP) / "releases" / self.id().rsplit(".", 1)[-1]
        self.env = mock.patch.dict(os.environ, {"DASH_RELEASES_DIR": str(state)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.gh = FakeGitHub()
        self.rows = [row(), row("o/docs", 4, age=5)]
        self.clock = [1_000_000.0]
        q = mock.patch.object(R.Q, "queue", side_effect=lambda root, **kw: queue_of(self.rows)(root, **kw))
        q.start()
        self.addCleanup(q.stop)

    def notes(self, **kw):
        kw.setdefault("http", self.gh)
        kw.setdefault("token", "t")
        kw.setdefault("now", lambda: self.clock[0])
        return R.notes(self.root, **kw)


class ReadTests(Base):
    def test_each_changelog_and_the_changes_behind_it_are_read(self):
        doc = self.notes()
        self.assertEqual(doc["schema"], rn.SCHEMA)
        self.assertEqual(doc["status"], "fresh")
        app = next(r for r in doc["releases"] if r["key"] == "o/app#20")
        self.assertEqual((app["previous"], app["version"], app["bump"]), ("0.4.1", "0.5.0", "minor"))
        by_id = {e["id"]: e for e in rn.entries_of(app)}
        self.assertEqual(by_id[SHA_A[:7]]["change"]["pr"]["title"], "feat(ui): a dark theme")
        self.assertEqual(by_id[SHA_A[:7]]["change"]["pr"]["body"], "Adds a dark theme.")
        self.assertEqual(by_id["#9"]["change"]["pr"]["title"], "fix: a typo")  # no commit: the pull request it closes
        self.assertNotIn("pr", by_id[SHA_B[:7]].get("change") or {})          # a direct commit has none
        self.assertEqual(doc["read"]["read"], 2)
        self.assertEqual(doc["counts"]["reviews"]["none"], 2)

    def test_the_read_is_cached_until_the_release_changes_or_the_ttl_passes(self):
        self.notes()
        asked = len(self.gh.queries)
        self.notes()
        self.assertEqual(len(self.gh.queries), asked, "a fresh read is not repeated")
        self.rows[0] = row(updated="2026-12-12T11:00:00Z")
        self.notes()
        self.assertGreater(len(self.gh.queries), asked, "a release pull request that changed is read again")
        asked = len(self.gh.queries)
        self.clock[0] += 601
        doc = self.notes(refresh="never")
        self.assertEqual(len(self.gh.queries), asked, "never reads nothing")
        self.assertEqual(doc["status"], "partial")
        self.assertTrue(any("not current" in w for w in doc["warnings"]))
        self.notes(refresh="force")
        self.assertGreater(len(self.gh.queries), asked)

    def test_a_release_that_merged_leaves_the_cache(self):
        self.notes()
        self.rows = self.rows[:1]
        self.notes(refresh="never")
        cached = json.loads((R.state_dir(self.root) / "read.json").read_text(encoding="utf-8"))
        self.assertEqual(list(cached["releases"]), ["o/app#20"])

    def test_the_state_is_owner_only(self):
        self.notes()
        mode = stat.S_IMODE((R.state_dir(self.root) / "read.json").stat().st_mode)
        self.assertEqual(mode & 0o077, 0, oct(mode))

    def test_no_token_says_so_and_leaves_each_release_unread(self):
        doc = self.notes(token=lambda: None)
        self.assertEqual(self.gh.queries, [])
        self.assertEqual([e["kind"] for e in doc["errors"]], ["no_token"])
        self.assertTrue(all(r.get("unread") for r in doc["releases"]))
        self.assertNotIn("not-changelog", [f for r in doc["releases"] for f in r["flags"]])
        self.assertEqual(doc["status"], "partial")

    def test_filters_and_the_compact_view(self):
        self.notes()
        self.assertEqual([r["key"] for r in self.notes(repo="docs")["releases"]], ["o/docs#4"])
        self.assertEqual([r["key"] for r in self.notes(repo="O/Docs")["releases"]], ["o/docs#4"])
        self.assertEqual(self.notes(repo="other/docs")["releases"], [], "another owner is another repo")
        one = self.notes(pr="o/app#20")
        self.assertEqual((one["matched"], one["releases"][0]["key"]), (1, "o/app#20"))
        compact = self.notes(view="compact")
        self.assertEqual(compact["releases"][0]["entries"], 3)  # a count, not the changes themselves
        self.assertNotIn("runs", compact)
        self.assertLess(len(json.dumps(compact["releases"])), 1500)
        for bad in ({"refresh": "sometimes"}, {"view": "wide"}, {"pr": "not a ref"}):
            with self.assertRaises(ValueError):
                self.notes(**bad)


class ReviewTests(Base):
    def session(self, answers):
        calls = []

        def run(prompt, cfg, hub_repo):
            calls.append((prompt, cfg, hub_repo))
            text = answers.pop(0) if answers else json.dumps(ANSWER)
            return text, {"cost_usd": 0.12, "turns": 1, "outcome": "success", "exit": 0}
        return run, calls

    def review(self, **kw):
        out: list[str] = []
        kw.setdefault("doc", self.notes())
        kw.setdefault("now", lambda: datetime(2026, 12, 12, 12, tzinfo=timezone.utc))
        rc = R.review(self.root, say=out.append, **kw)
        return rc, "\n".join(out)

    def test_without_yes_it_plans_and_spends_nothing(self):
        run, calls = self.session([])
        rc, said = self.review(session=run)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])
        self.assertIn("2 release(s) to review", said)
        self.assertIn("API-equivalent (estimate)", said)
        self.assertIn("plan only", said)
        self.assertFalse((R.state_dir(self.root) / "reviews.json").exists())

    def test_with_yes_one_session_a_release_and_the_review_is_kept_until_it_changes(self):
        run, calls = self.session([])
        rc, said = self.review(session=run, yes=True)
        self.assertEqual(rc, 0, said)
        self.assertEqual(len(calls), 2)
        prompt, cfg, hub = calls[0]
        self.assertEqual(hub, "o/hub")
        self.assertEqual(cfg["model"], rn.DEFAULTS["review"]["model"])
        self.assertIn("<release>", prompt)
        self.assertIn("1 citation(s) set aside", said)  # the made-up highlight
        doc = self.notes(refresh="never")
        app = next(r for r in doc["releases"] if r["key"] == "o/app#20")
        self.assertEqual(app["review_state"], "current")
        self.assertEqual([h["title"] for h in app["review"]["highlights"]], ["Dark theme"])
        self.assertEqual(app["review"]["cost_usd"], 0.12)
        self.assertEqual(doc["counts"]["reviews"]["current"], 2)
        self.assertEqual([r["verdict"] for r in doc["runs"]], ["ship", "ship"])
        rc, said = self.review(session=run, yes=True)
        self.assertEqual((rc, len(calls)), (0, 2), "a current review is not asked again")
        self.assertIn("nothing to do", said)
        self.gh.bodies[("o/app", 20)] = BODY + "* **ui:** one more ([#13](https://github.com/o/app/issues/13))\n"
        self.rows[0] = row(updated="2026-12-12T11:00:00Z")
        self.assertEqual(next(r for r in self.notes()["releases"] if r["key"] == "o/app#20")["review_state"], "stale")
        rc, said = self.review(session=run, yes=True)
        self.assertEqual(len(calls), 3, "a stale review is asked again, and only that one")

    def test_one_named_release_and_again(self):
        run, calls = self.session([])
        self.review(session=run, yes=True, keys=["o/docs#4"])
        self.assertEqual(len(calls), 1)
        self.review(session=run, yes=True, keys=["o/docs#4"])
        self.assertEqual(len(calls), 1)
        self.review(session=run, yes=True, keys=["o/docs#4"], again=True)
        self.assertEqual(len(calls), 2)
        rc, said = self.review(session=run, keys=["o/gone#1"])
        self.assertIn("not a pending release", said)
        with self.assertRaises(ValueError):
            self.review(session=run, keys=["nope"])

    def test_an_answer_it_cannot_use_is_recorded_and_never_stored(self):
        run, calls = self.session(["I think it is fine.", json.dumps({"verdict": "ship"})])
        rc, said = self.review(session=run, yes=True)
        self.assertEqual(rc, 1, said)
        self.assertIn("no usable review", said)
        stored = json.loads((R.state_dir(self.root) / "reviews.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["reviews"], {})
        self.assertEqual(len(stored["runs"]), 2)
        self.assertTrue(all(r.get("error") for r in stored["runs"]))

    def test_the_limit_and_the_switch(self):
        run, calls = self.session([])
        rc, said = self.review(session=run, yes=True, limit=1)
        self.assertEqual(len(calls), 1)
        self.assertIn("1 more wait", said)
        self.assertTrue(calls[0][0].count('"repo": "o/docs"'), "the oldest release pull request first")
        (self.root / "_data" / "fleet.yml").write_text("release_notes:\n  review:\n    enabled: false\n", encoding="utf-8")
        rc, said = self.review(session=run, yes=True)
        self.assertEqual((rc, len(calls)), (1, 1))
        self.assertIn("off", said)

    def test_no_claude_cli_runs_nothing(self):
        with mock.patch.object(R.shutil, "which", return_value=None):
            rc, said = self.review(yes=True)
        self.assertEqual(rc, 2)
        self.assertIn("no `claude` CLI", said)


class CliTests(Base):
    def test_list_show_and_markdown(self):
        with mock.patch.object(R, "ROOT", self.root), mock.patch.object(R.di, "resolve_token", return_value="t"), \
                mock.patch.object(R.di, "_http", self.gh):
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(R.main([]), 0)
            self.assertIn("2 pending release(s)", buf.getvalue())
            self.assertIn("review them: tools/dash releases review --yes", buf.getvalue())
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(R.main(["show", "--pr", "o/app#20", "--markdown"]), 0)
            self.assertIn("0.5.0", buf.getvalue())
            self.assertIn("a dark theme", buf.getvalue())
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(R.main(["--json", "--compact"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["schema"], rn.SCHEMA)
            with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(R.main(["show", "--pr", "o/none#1"]), 1)
                self.assertEqual(R.main(["show", "--pr", "bad"]), 2)

    def test_the_queries_hold_what_they_are_given(self):
        q = R.bodies_query([{"repo": 'o/a") { x }', "number": 1}, {"repo": "o/a", "number": "2"}])
        self.assertNotIn("{ x }", q)
        self.assertIn('repository(owner: "o", name: "a") { pullRequest(number: 2)', q)
        q = R.changes_query("o/a", ["abc1234", "not-a-sha"], [5])
        self.assertIn('object(expression: "abc1234")', q)
        self.assertNotIn("not-a-sha", q)
        with self.assertRaises(ValueError):
            R.changes_query("not a repo", [], [])


if __name__ == "__main__":
    unittest.main()
