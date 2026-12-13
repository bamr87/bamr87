#!/usr/bin/env python3
"""Tests for tools/fleetcore/prdeps.py and what the queue builds with it: dependencies read from a
description, ties between open pull requests (stacked, declared, overlapping, outside the queue), hot
paths, priority, the merge order of a batch, and the script the maintainer runs.
Offline, no pytest:  python3 tools/test_fleetcore_prdeps.py"""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import prdecide as pd  # noqa: E402
from fleetcore import prdeps  # noqa: E402
from fleetcore import prqueue as pq  # noqa: E402
from test_fleetcore_prqueue import FLEET, detail, rec  # noqa: E402

NOW = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)
CFG = pq.config(FLEET)


def node(key, head="feat/x", base="main", paths=("a.py",), refs=(), partial=False):
    repo, _, num = key.rpartition("#")
    return {"key": key, "repo": repo, "number": int(num), "head": head, "base": base,
            "paths": list(paths) if paths is not None else None, "partial": partial, "refs": list(refs)}


class DeclaredTests(unittest.TestCase):
    def test_only_a_reference_after_a_dependency_phrase_counts(self):
        body = ("Depends on #12 and o/lib#4.\nCloses #9\nStacked on top of https://github.com/o/app/pull/15\n"
                "Merge after #20; unrelated #21")
        self.assertEqual(prdeps.declared_refs(body, "o/app"), ["o/app#12", "o/lib#4", "o/app#15", "o/app#20"])

    def test_code_blocks_and_comments_are_skipped(self):
        body = "<!-- depends on #1 -->\n```\nafter #2\n```\nNothing else."
        self.assertEqual(prdeps.declared_refs(body, "o/app"), [])
        self.assertEqual(prdeps.declared_refs(None, "o/app"), [])

    def test_one_sentence_after_the_phrase(self):
        self.assertEqual(prdeps.declared_refs("Waits on #3. See #4 for history.", "o/app"), ["o/app#3"])


class TieTests(unittest.TestCase):
    def test_stacked_declared_and_overlap(self):
        a = node("o/app#1", head="feat/base", paths=["src/x.py", "docs/a.md"])
        b = node("o/app#2", head="feat/top", base="feat/base", paths=["src/y.py"])
        c = node("o/app#3", head="fix/c", paths=["docs/a.md"], refs=["o/app#1"])
        d = node("o/app#4", head="fix/d", paths=["other.md"])
        out = prdeps.analyse([a, b, c, d])
        by = out["by_key"]
        self.assertEqual(by["o/app#2"]["after"], [{"key": "o/app#1", "why": "stacked"}])
        self.assertEqual(by["o/app#3"]["after"], [{"key": "o/app#1", "why": "declared"}])
        self.assertEqual(sorted(e["key"] for e in by["o/app#1"]["blocks"]), ["o/app#2", "o/app#3"])
        self.assertEqual(by["o/app#1"]["overlaps"], [{"key": "o/app#3", "paths": ["docs/a.md"], "shared": 1}])
        self.assertEqual(by["o/app#2"]["overlaps"], [])  # another base: never an overlap
        self.assertEqual(len(out["clusters"]), 1)
        self.assertEqual(out["clusters"][0]["keys"][0], "o/app#1")
        self.assertNotIn("cluster", by["o/app#4"])
        self.assertEqual(out["shared"], [{"repo": "o/app", "base": "main", "keys": ["o/app#1", "o/app#3"],
                                          "paths": ["docs/a.md"], "files": 1}])

    def test_an_overlap_alone_makes_no_cluster(self):
        out = prdeps.analyse([node("o/app#1", head="x", paths=["a.md"]), node("o/app#2", head="y", paths=["a.md"])])
        self.assertEqual(out["clusters"], [])
        self.assertEqual(out["by_key"]["o/app#1"]["overlaps"][0]["key"], "o/app#2")
        self.assertEqual(out["shared"][0]["keys"], ["o/app#1", "o/app#2"])

    def test_different_repos_never_overlap(self):
        out = prdeps.analyse([node("o/app#1", paths=["README.md"]), node("o/lib#1", paths=["README.md"])])
        self.assertEqual((out["clusters"], out["shared"]), ([], []))

    def test_a_hot_path_ties_nothing_and_is_named(self):
        prs = [node(f"o/app#{n}", head=f"b{n}", paths=["CHANGELOG.md", f"f{n}.py"]) for n in range(1, prdeps.HOT + 1)]
        out = prdeps.analyse(prs)
        self.assertEqual((out["clusters"], out["shared"]), ([], []))
        self.assertEqual(out["hot"]["o/app"][0]["path"], "CHANGELOG.md")
        self.assertEqual(out["hot"]["o/app"][0]["count"], prdeps.HOT)

    def test_ties_outside_the_queue(self):
        hub = node("o/hub#9", head="chore/bump", refs=["o/fw#2", "o/gone#3"])
        out = prdeps.analyse([hub], [{"key": "o/fw#2", "repo": "o/fw", "head": "import"}])
        ext = out["by_key"]["o/hub#9"]["external"]
        self.assertEqual(ext, [{"key": "o/fw#2", "why": "declared", "open": True}])  # a merged or closed one orders nothing

    def test_unread_files_are_partial_not_empty(self):
        n = prdeps.node_of("o/app#1", "o/app", 1, "h", "main", [{"path": "a"}], 3, [])
        self.assertTrue(n["partial"])
        self.assertTrue(prdeps.node_of("o/app#1", "o/app", 1, "h", "main", None, None, [])["partial"])


class PriorityTests(unittest.TestCase):
    def row(self, **kw):
        r = {"kinds": [], "readiness": {"verdict": "not-ready"}, "age_days": 0, "idle_days": 0, "next": {"who": "amr"}}
        r.update(kw)
        return r

    def test_tiers_and_reasons(self):
        p = prdeps.priority(self.row(kinds=["security"], readiness={"verdict": "ready"}))
        self.assertEqual((p["tier"], p["score"]), ("P0", 60))
        self.assertIn("+40 a security fix", p["why"])
        self.assertEqual(prdeps.priority(self.row(draft=True))["tier"], "P3")

    def test_what_builds_on_it_raises_it_and_what_it_waits_on_lowers_it(self):
        blocks = prdeps.priority(self.row(), {"blocks": [{"key": "o/a#2"}, {"key": "o/a#3"}]})
        waits = prdeps.priority(self.row(), {"after": [{"key": "o/a#1", "why": "stacked"}]})
        self.assertEqual(blocks["score"], 24)
        self.assertEqual(waits["score"], -20)
        self.assertIn("waits on o/a#1", waits["why"][0])


class OrderTests(unittest.TestCase):
    def test_what_it_builds_on_merges_first_then_the_one_that_unblocks_most(self):
        a = node("o/app#5", head="base")
        b = node("o/app#3", head="top", base="base", paths=["b.py"])
        c = node("o/app#1", head="c", paths=["z.py"])
        steps = prdeps.merge_order(["o/app#3", "o/app#1", "o/app#5"], prdeps.analyse([a, b, c]))
        self.assertEqual([s["key"] for s in steps], ["o/app#5", "o/app#1", "o/app#3"])
        self.assertEqual(steps[2]["after"], ["o/app#5"])

    def test_recheck_names_the_later_ones_that_share_files(self):
        x = node("o/app#1", head="x", paths=["shared.md"])
        y = node("o/app#2", head="y", paths=["shared.md"])
        steps = prdeps.merge_order(["o/app#1", "o/app#2"], prdeps.analyse([x, y]))
        self.assertEqual(steps[0]["recheck"], [{"key": "o/app#2", "paths": ["shared.md"], "shared": 1}])
        self.assertNotIn("recheck", steps[1])

    def test_held_when_it_waits_outside_the_batch(self):
        a = node("o/app#1", head="base")
        b = node("o/app#2", head="top", base="base")
        held = prdeps.held_in(["o/app#2"], prdeps.analyse([a, b]))
        self.assertIn("waits on o/app#1", held["o/app#2"])

    def test_a_cycle_is_broken_and_says_so(self):
        a = node("o/app#1", head="a", refs=["o/app#2"])
        b = node("o/app#2", head="b", refs=["o/app#1"])
        steps = prdeps.merge_order(["o/app#1", "o/app#2"], prdeps.analyse([a, b]))
        self.assertEqual(len(steps), 2)
        self.assertTrue(steps[0].get("cycle"))


class ScriptTests(unittest.TestCase):
    def test_the_script_runs_in_order_pinned_and_comments_what_it_skips(self):
        steps = [{"key": "o/app#5", "repo": "o/app", "number": 5, "title": "base", "step": 1,
                  "argv": ["gh", "pr", "merge", "5", "--repo", "o/app", "--merge", "--match-head-commit", "a" * 40],
                  "recheck": [{"key": "o/app#3", "paths": ["x.md"], "shared": 1}],
                  "notes": ["gated (§ 12.3): labelled needs-amr",
                            prdeps.RECHECK + "o/app#3 shares 1 file(s) with it (x.md): read that one again before its merge"]},
                 {"key": "o/app#3", "repo": "o/app", "number": 3, "step": 2, "after": ["o/app#5"],
                  "argv": ["gh", "pr", "merge", "3", "--repo", "o/app", "--squash", "--match-head-commit", "b" * 40]},
                 {"key": "o/app#9", "repo": "o/app", "number": 9, "skip": "a draft: mark it ready first", "argv": None}]
        text = prdeps.script("abc123", "2026-12-12T00:00:00Z", steps)
        self.assertTrue(text.startswith("#!/usr/bin/env bash"))
        self.assertIn("set -euo pipefail", text)
        self.assertLess(text.index("merge 5 --repo o/app"), text.index("merge 3 --repo o/app"))
        self.assertIn("--match-head-commit " + "a" * 40, text)
        self.assertIn("ready 5 o/app", text)
        self.assertIn("#   o/app#9: a draft: mark it ready first", text)
        self.assertNotIn("merge 9", text)
        self.assertIn("2 pull request(s)", text)
        self.assertIn("amendment 0040", text)
        self.assertIn("#   ! gated (§ 12.3): labelled needs-amr", text)
        self.assertEqual(text.count("o/app#3 shares 1 file(s)"), 1)  # said once, after the merge it follows
        self.assertGreater(text.index("o/app#3 shares 1 file(s)"), text.index("merge 5 --repo o/app"))


class QueueTests(unittest.TestCase):
    def test_build_puts_ties_priority_and_clusters_on_the_document(self):
        base = rec(id="PR_1", number=1, head="feat/base")
        top = rec(id="PR_2", number=2, head="feat/top", base="feat/base")
        hub = rec(id="PR_3", number=3, repo="o/hub", head="chore/x")
        details = {"PR_1": detail(), "PR_2": detail(files=[{"path": "src/top.py", "change": "ADDED"}]),
                   "PR_3": detail(deps=["o/outside#4"])}
        doc = pq.build([base, top, hub], details, CFG, NOW,
                       others=[{"repo": "o/outside", "number": 4, "head": "imp"}])
        rows = {r["key"]: r for r in doc["rows"]}
        self.assertEqual(rows["o/app#2"]["deps"]["after"], [{"key": "o/app#1", "why": "stacked"}])
        self.assertEqual(rows["o/app#1"]["deps"]["blocks"], [{"key": "o/app#2", "why": "stacked"}])
        self.assertEqual(rows["o/hub#3"]["deps"]["external"], [{"key": "o/outside#4", "why": "declared", "open": True}])
        self.assertEqual(doc["counts"]["deps"]["clusters"], 1)
        self.assertEqual((doc["counts"]["deps"]["stacked"], doc["counts"]["deps"]["outside"]), (1, 1))
        self.assertEqual(sum(doc["counts"]["priority"].values()), 3)
        self.assertGreater(rows["o/app#1"]["priority"]["score"], rows["o/app#2"]["priority"]["score"])
        c = pd.compact(rows["o/app#2"])
        self.assertEqual(c["deps"]["after"], ["o/app#1"])
        self.assertIn(c["prio"], pq.PRIORITY_TIERS)
        self.assertNotIn("deps", pd.compact(rows["o/app#1"] | {"deps": None}))


if __name__ == "__main__":
    unittest.main()
