#!/usr/bin/env python3
"""Offline tests for tools/feature_review/ (the weekly feature review, ADR 0030, docs/FEATURE-REVIEW.md).

Real git repositories in a temporary directory stand in for the hub and three fleet repos; the model is a function
the test supplies, so nothing reaches the network or spends. The console's routes are exercised when FastAPI is
installed (`tools/console/requirements.txt`), and skipped with a note otherwise.

    python3 tools/test_feature_review.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))

import yaml  # noqa: E402

from tools.feature_review import agents as ag  # noqa: E402
from tools.feature_review import apply as ap  # noqa: E402
from tools.feature_review import gather as gt  # noqa: E402
from tools.feature_review import ledger as lg  # noqa: E402
from tools.feature_review import match as mt  # noqa: E402
from tools.feature_review import run as rn  # noqa: E402
from tools.feature_review import validate as vd  # noqa: E402
from tools.feature_review.config import DEFAULTS, config  # noqa: E402

TODAY = dt.date(2026, 12, 12)          # a Saturday: ISO weekday 6
FLEET = {"hub": {"repo": "bamr87/bamr87", "owners": ["bamr87"]},
         "ai_models": {"classes": {"fast": "model-fast", "standard": "model-standard"}},
         "budget": {"loops": {"monthly_usd": 50, "scheduled_stop_pct": 80}}}


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def make_repo(path: Path, files: dict[str, str]) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    for rel, text in files.items():
        p = path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "seed")
    return path


ALPHA_FEATURES = """
schema: features/v1
repo: bamr87/alpha
features:
  - id: ALPHA-001
    title: "Markdown page renderer with front matter"
    description: "Renders Markdown pages with YAML front matter into HTML with a table of contents"
    implemented: true
    status: shipped
    prd: [FR1]
    surface: cli
    link: alpha/render.py
    docs: README.md
    tests:
      - tests/test_render.py
  - id: ALPHA-002
    title: "Page feedback widget"
    description: "An improve-this-page feedback button that opens an issue"
    implemented: false
    status: shipped
    prd: [FR9]
    surface: ui
    link: alpha/missing.js
  - id: ALPHA-003
    title: "Offline sync queue"
    description: "Queue edits offline and sync them later"
    implemented: false
    status: planned
    date: 2025-01-01
    prd: [FR2]
    surface: ui
"""
ALPHA_PRD = """
# PRD — alpha

## 1. Overview

Alpha turns Markdown into pages.

## 5. Requirements

- FR1: Render Markdown with front matter
- FR2: Edits can be queued offline
- FR3: Export a sitemap
- NFR1: Python 3.12

<!-- features:start v1 -->
| [ALPHA-001](features/features.yml) | x |
| [ALPHA-099](features/features.yml) | y |
<!-- features:end -->
"""
BETA_FEATURES = """
schema: features/v1
features:
  - id: BETA-001
    title: "Markdown renderer with table of contents"
    description: "Renders Markdown pages and front matter into HTML pages with a table of contents"
    implemented: true
    status: shipped
    prd: [FR1]
    surface: cli
    link: beta/md.py
    tests:
      na: "a thin wrapper"
  - id: BETA-002
    title: "Feedback widget on every page"
    description: "Improve-this-page feedback button that opens a GitHub issue"
    implemented: true
    status: shipped
    prd: [FR1]
    surface: ui
    link: beta/md.py
    scenarios:
      - verify/scenarios/feedback.yml
"""


class Fixture:
    """A hub and three fleet repos (alpha, beta, gamma without an index or PRD), all on disk."""

    def __init__(self, root: Path):
        self.root = root
        self.projects = root / "hub" / "projects"
        self.alpha = make_repo(self.projects / "alpha", {
            "features/features.yml": ALPHA_FEATURES, "PRD.md": ALPHA_PRD, "README.md": "# alpha\n\nAlpha renders pages.\n",
            "alpha/render.py": "print(1)\n", "tests/test_render.py": "pass\n",
            "requirements.txt": "requests>=2\nmarkdown\n"})
        self.beta = make_repo(self.projects / "beta", {
            "features/features.yml": BETA_FEATURES, "README.md": "# beta\n\nBeta also renders pages.\n",
            "beta/md.py": "print(2)\n", "verify/scenarios/feedback.yml": "id: x\n",
            "requirements.txt": "httpx\nmistune\n", "package.json": json.dumps({"dependencies": {"axios": "*"}})})
        self.gamma = make_repo(self.projects / "gamma", {"README.md": "# gamma\n"})
        registry = [
            {"name": n, "repo_url": f"https://github.com/bamr87/{n}", "submodule_path": f"projects/{n}",
             "branch": "main", "status": "active", "category": "tool", "description": f"the {n} tool"}
            for n in ("alpha", "beta", "gamma")]
        registry.append({"name": "upstream", "repo_url": "https://github.com/someone/upstream", "status": "active"})
        stars = {"schema": "stars/v1", "fleet": [
            {"project": "alpha", "terms": ["python"], "starred": ["md/markdown-kit"], "discovered": []}],
            "repos": {"md/markdown-kit": {"description": "Markdown renderer with front matter and table of contents",
                                          "topics": ["markdown", "renderer"], "stars": 900, "health": "active"}}}
        self.hub = make_repo(root / "hub", {
            "_data/projects.yml": yaml.safe_dump(registry), "_data/fleet.yml": yaml.safe_dump(FLEET),
            "_data/stars.json": json.dumps(stars), "_data/roadmap.yml": "[]\n", "_data/roadmap.d/README.md": "x\n",
            "docs/features/features.yml": "schema: features/v1\nfeatures: []\n", "PRD.md": "# PRD\n",
            ".gitignore": "projects/\n.fleet/\n"})

    def ctx(self, only=None, today=TODAY, fleet=None) -> rn.Context:
        f = fleet or FLEET
        return rn.Context(hub=self.hub, fleet=f, cfg=config(f), projects=self.projects, today=today, only=only)


def critic_answer(feature="ALPHA-001") -> str:
    return json.dumps({
        "critiques": [{"feature": feature, "issue": "The description promises a table of contents the code lacks",
                       "proposal": "Say what it renders today", "severity": "high",
                       "edit": {"field": "status", "to": "partial"}},
                      {"feature": "NOPE-1", "issue": "invented", "proposal": "x", "severity": "low"}],
        "suggestions": [{"title": "Export a sitemap", "problem": "FR3 has no feature", "proposal": "Add a sitemap export",
                         "acceptance": ["sitemap.xml lists every page"], "priority": "P1", "effort": "S",
                         "grounded_in": ["FR3", "invented-id"]},
                        {"title": "Leak ghp_abcdefghijklmnopqrstuvwxyz0123", "problem": "x", "proposal": "y",
                         "acceptance": ["z"]}],
        "spec": [{"change": "retire-requirement", "requirement": "FR2", "text": "Drop offline edits",
                  "features": ["ALPHA-003"], "why": "planned for two years"},
                 {"change": "reword-requirement", "requirement": "FR42", "text": "x", "why": "unknown id"}]})


def stub_runner(answers: dict[str, str], calls: list):
    def run(s, cfg, hub_repo):
        calls.append((s.role, s.item))
        return answers.get(s.role, "{}"), {"cost_usd": 0.01, "outcome": "ok", "turns": 1}
    return run


class FeatureReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    # ----------------------------------------------------------------- gather
    def test_targets_skip_foreign_and_read_at_branch_tip(self):
        ctx = rn.scan(self.fx.ctx())
        names = [t.name for t in ctx.targets]
        self.assertEqual(names[0], "bamr87")
        self.assertEqual(sorted(names[1:]), ["alpha", "beta", "gamma"])
        self.assertTrue(any(s["repo"] == "upstream" for s in ctx.skipped))
        # An uncommitted edit is not read: the pass reads the commit, never the working tree.
        (self.fx.alpha / "features" / "features.yml").write_text("schema: features/v1\nfeatures: []\n")
        alpha = next(r for r in rn.scan(self.fx.ctx()).repos if r.name == "alpha")
        self.assertEqual(len(alpha.features), 3)
        self.assertIn("py:requests", alpha.deps)
        self.assertEqual(set(alpha.requirements), {"FR1", "FR2", "FR3", "NFR1"})
        self.assertEqual(alpha.catalog_ids, ["ALPHA-001", "ALPHA-099"])

    # ----------------------------------------------------------------- validator
    def test_validator_rules_one_finding_per_repo_and_rule(self):
        ctx = rn.scan(self.fx.ctx())
        by = {(f["repo"], f["rule"]): f for f in ctx.deterministic if f["role"] == "validator"}
        self.assertIn(("alpha", "dangling-path"), by)
        self.assertIn("alpha/missing.js", by[("alpha", "dangling-path")]["detail"])
        self.assertIn(("alpha", "status-contradiction"), by)
        self.assertIn(("alpha", "unknown-requirement"), by)          # FR9
        self.assertIn(("alpha", "orphan-requirement"), by)            # FR3; NFR1 is never an orphan
        self.assertEqual([i["id"] for i in by[("alpha", "orphan-requirement")]["items"]], ["FR3"])
        self.assertIn(("alpha", "stale-plan"), by)
        self.assertIn(("alpha", "catalog-drift"), by)
        self.assertIn(("alpha", "no-proof"), by)                     # ALPHA-002: shipped, no test or scenario
        self.assertIn(("beta", "no-prd"), by)
        self.assertNotIn(("beta", "no-proof"), by)                   # a waiver and a scenario both count
        self.assertIn(("gamma", "no-index"), by)
        self.assertEqual(len([k for k in by if k[0] == "alpha" and k[1] == "dangling-path"]), 1)

    # ----------------------------------------------------------------- matcher
    def test_matcher_clusters_divergence_and_library_pairs(self):
        ctx = rn.scan(self.fx.ctx())
        pairs = {(c["repos"][0], c["repos"][1]) for c in ctx.clusters}
        self.assertIn(("alpha", "beta"), pairs)
        div = [f for f in ctx.deterministic if f["rule"].startswith("capability:")]
        rules = {f["rule"] for f in div}
        self.assertIn("capability:http-client:py", rules)            # requests vs httpx
        self.assertIn("capability:markdown:py", rules)               # markdown vs mistune
        self.assertNotIn("capability:http-client:js", rules)         # axios alone in js
        lib = [c for c in ctx.candidates if c["library"] == "md/markdown-kit"]
        self.assertTrue(lib and lib[0]["feature"] == "ALPHA-001")

    def test_one_repo_run_computes_no_fleet_facts(self):
        ctx = rn.scan(self.fx.ctx(only=["alpha"]))
        self.assertEqual([t.name for t in ctx.targets], ["alpha"])
        self.assertFalse([f for f in ctx.deterministic if f["rule"].startswith("capability:")])

    # ----------------------------------------------------------------- agents
    def test_critic_parse_drops_invented_ids_and_secrets(self):
        ctx = rn.scan(self.fx.ctx())
        alpha = next(r for r in ctx.repos if r.name == "alpha")
        sessions, _ = rn.plan_agents(ctx, lg.empty())
        s = next(x for x in sessions if x.role == "critic" and x.item == "alpha")
        self.assertIn("<data>", s.prompt)
        self.assertIn("ALPHA-001", s.prompt)
        got = ag.parse_critic(critic_answer(), s.payload["payload"], ctx.cfg, alpha)
        kinds = [g["kind"] for g in got]
        self.assertEqual(kinds.count("critique"), 1)                 # NOPE-1 dropped
        self.assertEqual(kinds.count("suggest"), 1)                  # the token-bearing suggestion withheld
        self.assertEqual(kinds.count("spec"), 1)                     # FR42 dropped
        crit = next(g for g in got if g["kind"] == "critique")
        self.assertEqual(crit["edit"], {"file": "features/features.yml", "feature": "ALPHA-001", "field": "status",
                                        "from": "shipped", "to": "partial"})
        sug = next(g for g in got if g["kind"] == "suggest")
        self.assertEqual(sug["subject"]["requirements"], ["FR3"])
        with self.assertRaises(ValueError):
            ag.parse_critic("no json here", s.payload["payload"], ctx.cfg, alpha)

    def test_librarian_and_harmonizer_parse(self):
        ctx = rn.scan(self.fx.ctx())
        pairs = ctx.candidates
        found, memo = ag.parse_librarian(json.dumps({"verdicts": [
            {"pair": 1, "covers": "full", "recommendation": "adopt", "why": "it renders front matter", "effort": "S"},
            {"pair": 99, "covers": "full", "recommendation": "adopt"}]}), pairs)
        self.assertEqual(len(found), 1)
        self.assertEqual(len(memo), 1)
        self.assertEqual(found[0]["priority"], "P2")
        cl = [c for c in ctx.clusters if not c["kit"]]
        h = ag.parse_harmonizer(json.dumps({"proposals": [
            {"cluster": cl[0]["id"], "action": "consolidate", "owner": "alpha", "title": "One Markdown renderer",
             "rationale": "two renderers do one job", "steps": ["beta imports alpha's renderer"]},
            {"cluster": cl[0]["id"], "action": "leave", "title": "x", "rationale": "y"},
            {"cluster": "c-nothere", "action": "harmonize", "title": "x", "rationale": "y"}]}), cl)
        self.assertEqual(len(h), 1)
        self.assertEqual(h[0]["repo"], "alpha")
        self.assertEqual(h[0]["subject"]["action"], "consolidate")

    def test_trim_keeps_highest_priority_inside_caps(self):
        ss = [ag.Session("critic", f"r{i}", 0.3, 10 + i) for i in range(10)] + [ag.Session("harmonizer", "fleet", 0.75, 5)]
        kept, dropped = ag.trim(ss, 2.0)
        self.assertEqual(kept[0].role, "harmonizer")
        self.assertLessEqual(sum(s.cap_usd for s in kept), 2.0)
        self.assertTrue(dropped)
        kept, _ = ag.trim(ss, 6.0, headroom_usd=0.5)
        self.assertEqual(len(kept), 1)

    def test_plan_sees_only_what_changed(self):
        ctx = rn.scan(self.fx.ctx())
        doc = lg.empty()
        sessions, _ = rn.plan_agents(ctx, doc)
        self.assertEqual({s.item for s in sessions if s.role == "critic"}, {"bamr87", "alpha", "beta"} - {"bamr87"})
        for r in ctx.repos:
            doc["repos"][r.name] = {"critic_fingerprint": r.fingerprint, "critic_at": TODAY.isoformat()}
        doc["clusters_basis"] = rn._basis([c for c in ctx.clusters if not c["kit"]], ctx.table)
        doc["library_memo"] = {mt.pair_key(c): {"covers": "none"} for c in ctx.candidates}
        sessions, notes = rn.plan_agents(ctx, doc)
        self.assertEqual(sessions, [])
        self.assertTrue(any("did not change" in n["reason"] for n in notes))
        sessions, _ = rn.plan_agents(ctx, doc, force=True)
        self.assertTrue(sessions)

    # ----------------------------------------------------------------- the pass
    def test_execute_plans_without_spending_and_writes_the_ledger(self):
        calls: list = []
        res = rn.execute(self.fx.ctx(), spend=False, runner=stub_runner({}, calls), log=lambda *_: None)
        self.assertEqual(calls, [])
        self.assertTrue(res["sessions"])
        doc = lg.load(self.fx.hub / lg.LEDGER)
        self.assertEqual(doc["week"], "2026-W50")
        self.assertTrue(doc["findings"])
        self.assertTrue((self.fx.hub / ".fleet/feature-review/2026-W50/report.md").is_file())
        self.assertEqual(doc["summary"]["pending"], len(doc["findings"]))

    def test_execute_runs_agents_and_records_cost(self):
        calls: list = []
        answers = {"critic": critic_answer(), "librarian": json.dumps({"verdicts": [
            {"pair": 1, "covers": "partial", "recommendation": "borrow", "why": "shares the renderer"}]}),
            "harmonizer": json.dumps({"proposals": []})}
        res = rn.execute(self.fx.ctx(), spend=True, runner=stub_runner(answers, calls), log=lambda *_: None)
        roles = {c[0] for c in calls}
        self.assertEqual(roles, {"critic", "librarian", "harmonizer"})
        doc = res["doc"]
        self.assertTrue(any(f["role"] == "critic" for f in doc["findings"]))
        self.assertTrue(any(f["role"] == "librarian" for f in doc["findings"]))
        self.assertGreater(doc["runs"][-1]["cost_usd"], 0)
        self.assertEqual(doc["repos"]["alpha"]["critic_at"], TODAY.isoformat())
        # Next week nothing changed: no critic, no librarian, no harmonizer.
        calls.clear()
        rn.execute(self.fx.ctx(today=TODAY + dt.timedelta(days=7)), spend=True, runner=stub_runner(answers, calls),
                   log=lambda *_: None)
        self.assertEqual(calls, [])

    def test_scheduled_run_does_not_spend_on_an_unreadable_budget(self):
        calls: list = []
        orig = rn.month_headroom
        rn.month_headroom = lambda ctx: (None, "the AI ledger cannot be read (test)")
        try:
            res = rn.execute(self.fx.ctx(), spend=True, scheduled=True, runner=stub_runner({}, calls), log=lambda *_: None)
        finally:
            rn.month_headroom = orig
        self.assertEqual(calls, [])
        self.assertTrue(any("does not spend" in n["reason"] for n in res["notes"]))

    def test_is_due_once_a_week_on_or_after_the_weekday(self):
        cfg = config(FLEET)
        self.assertFalse(rn.is_due(lg.empty(), cfg, dt.date(2026, 12, 10))[0])       # Thursday
        self.assertTrue(rn.is_due(lg.empty(), cfg, TODAY)[0])                         # Saturday
        doc = {"runs": [{"scheduled": True, "week": "2026-W50", "at": "x"}]}
        self.assertFalse(rn.is_due(doc, cfg, dt.date(2026, 12, 13))[0])               # Sunday, already ran
        self.assertTrue(rn.is_due(doc, cfg, dt.date(2026, 12, 19))[0])               # the next Saturday

    # ----------------------------------------------------------------- ledger
    def test_ledger_dedupes_suppresses_resolves_and_expires(self):
        cfg = config(FLEET)
        doc, dec = lg.empty(), {"decisions": {}}
        a = {"kind": "suggest", "role": "critic", "repo": "alpha", "title": "Export a sitemap of every page",
             "proposal": "Add a sitemap export command"}
        v = {"kind": "validate", "role": "validator", "repo": "alpha", "rule": "dangling-path", "title": "x"}
        lg.merge(doc, [a, v], dec, week="2026-W50", today="", cfg=cfg, scanned={"alpha"}, ran_roles={"validator"})
        self.assertEqual(len(doc["findings"]), 2)
        # The same suggestion in other words keeps its key.
        a2 = dict(a, title="Export a sitemap of every page now")
        c = lg.merge(doc, [a2, v], dec, week="2026-W51", today="", cfg=cfg, scanned={"alpha"}, ran_roles={"validator"})
        self.assertEqual(c["new"], 0)
        self.assertEqual(len(doc["findings"]), 2)
        key_a = next(f["key"] for f in doc["findings"] if f["kind"] == "suggest")
        # Dismissed: it never comes back, not even reworded.
        lg.decide(dec, doc, [key_a], "dismiss", by="t", today=TODAY, note="not for alpha")
        a3 = dict(a, key=None, title="Export a sitemap of every single page")
        c = lg.merge(doc, [a3], dec, week="2026-W52", today="", cfg=cfg, scanned={"alpha"}, ran_roles={"validator"})
        self.assertEqual(c["suppressed"], 1)
        # The validator stopped firing: resolved.
        self.assertEqual(next(f for f in doc["findings"] if f["role"] == "validator")["state"], "resolved")
        # An undecided agent finding expires.
        b = {"kind": "critique", "role": "critic", "repo": "beta", "title": "BETA-001: vague", "proposal": "say more"}
        lg.merge(doc, [b], dec, week="2026-W40", today="", cfg=cfg, scanned=set(), ran_roles=set())
        c = lg.merge(doc, [], dec, week="2026-W50", today="", cfg=cfg, scanned=set(), ran_roles=set())
        self.assertEqual(c["expired"], 1)

    def test_decide_bulk_modify_rules(self):
        cfg = config(FLEET)
        doc, dec = lg.empty(), {"decisions": {}}
        ideas = [("Export a sitemap", "write sitemap.xml"), ("Dark theme toggle", "add a theme switch"),
                 ("Search across pages", "index every page for search")]
        fs = [{"kind": "suggest", "role": "critic", "repo": "alpha", "title": t, "proposal": p} for t, p in ideas]
        lg.merge(doc, fs, dec, week="2026-W50", today="", cfg=cfg, scanned=set(), ran_roles=set())
        keys = [f["key"] for f in doc["findings"]]
        res = lg.decide(dec, doc, keys + ["fr-0000000000"], "hold", by="amr", today=TODAY)
        self.assertEqual(len(res["decided"]), 3)
        self.assertEqual(res["unknown"], ["fr-0000000000"])
        with self.assertRaises(ValueError):
            lg.decide(dec, doc, keys, "modify", by="amr", today=TODAY, edits={"title": "one title for all"})
        with self.assertRaises(ValueError):
            lg.decide(dec, doc, keys, "modify", by="amr", today=TODAY, edits={"priority": "P9"})
        with self.assertRaises(ValueError):
            lg.decide(dec, doc, ["not-a-key"], "approve", by="amr", today=TODAY)
        with self.assertRaises(ValueError):
            lg.decide(dec, doc, keys, "merge", by="amr", today=TODAY)
        lg.decide(dec, doc, keys, "modify", by="amr", today=TODAY, edits={"priority": "P1", "repo": "beta"})
        rows = {r["key"]: r for r in lg.view(doc, dec)}
        self.assertTrue(all(rows[k]["status"] == "approved" and rows[k]["priority"] == "P1" for k in keys))
        self.assertEqual(dec["decisions"][keys[0]]["history"][0]["action"], "hold")
        s = lg.summary(doc, dec)
        self.assertEqual(s["by_status"]["approved"], 3)
        self.assertEqual(s["roles"]["critic"]["acceptance_pct"], 100)

    # ----------------------------------------------------------------- apply
    def test_apply_writes_numberable_fragments_once(self):
        rn.execute(self.fx.ctx(), spend=True, runner=stub_runner({"critic": critic_answer()}, []), log=lambda *_: None)
        doc = lg.load(self.fx.hub / lg.LEDGER)
        dec = lg.load_decisions(self.fx.hub / lg.DECISIONS)
        sug = next(f for f in doc["findings"] if f["kind"] == "suggest")
        val = next(f for f in doc["findings"] if f["role"] == "validator")
        lg.decide(dec, doc, [sug["key"]], "modify", by="amr", today=TODAY, edits={"repo": "bamr87", "priority": "P1"})
        lg.decide(dec, doc, [val["key"]], "approve", by="amr", today=TODAY)
        steps = ap.plan(self.fx.hub, doc, dec, gt.load_registry(self.fx.hub), TODAY)
        paths = sorted(s["path"] for s in steps)
        self.assertEqual(len([p for p in paths if p.startswith("_data/roadmap.d/")]), 2)
        self.assertEqual(len([p for p in paths if p.startswith("docs/features/features.d/")]), 1)
        written = ap.write(self.fx.hub, steps, dec, TODAY)
        self.assertEqual(len(written), 3)
        for p in written:
            entry = yaml.safe_load((self.fx.hub / p).read_text())
            self.assertIn(entry["id"], ("FF-NEW", "HUB-NEW"))
            if entry["id"] == "FF-NEW":
                self.assertTrue(entry["source"].startswith("feature-review:fr-"))
                self.assertEqual(entry["status"], "approved")
                for k in ("title", "project", "repo_url", "priority", "effort", "category", "problem", "proposal",
                          "acceptance", "created"):
                    self.assertTrue(entry.get(k), k)
        self.assertTrue(dec["decisions"][sug["key"]]["applied"]["files"])
        self.assertEqual(ap.plan(self.fx.hub, doc, dec, gt.load_registry(self.fx.hub), TODAY), [])
        # The hub's own numbering compiler accepts the fragments.
        sys.path.insert(0, str(HUB))
        from tools.jev import number
        p = number.plan(self.fx.hub)
        self.assertEqual(p.errors, [])
        self.assertEqual(len(p.roadmap), 2)

    # ----------------------------------------------------------------- the command line and the installer
    def test_cli_decide_and_apply_round_trip(self):
        from tools.feature_review import cli
        rn.execute(self.fx.ctx(), spend=False, log=lambda *_: None)
        base = ["--hub", str(self.fx.hub), "--today", TODAY.isoformat()]
        self.assertEqual(cli.main(base + ["decide", "--hold", "--where", "repo=gamma"]), 0)
        dec = lg.load_decisions(self.fx.hub / lg.DECISIONS)
        self.assertTrue(dec["decisions"])
        self.assertTrue(all(d["action"] == "hold" and d["repo"] == "gamma" for d in dec["decisions"].values()))
        self.assertEqual(cli.main(base + ["decide", "--approve", "--where", "repo=gamma"]), 0)
        self.assertEqual(cli.main(base + ["apply"]), 0)
        self.assertFalse(list((self.fx.hub / "_data/roadmap.d").glob("*.yml")))
        self.assertEqual(cli.main(base + ["apply", "--write"]), 0)
        self.assertTrue(list((self.fx.hub / "_data/roadmap.d").glob("*.yml")))
        self.assertEqual(cli.main(base + ["decide", "--approve", "--hold", "x"]), 2)

    def test_installer_job_runs_the_scheduled_pass(self):
        out = subprocess.run(["bash", str(HUB / "tools/install-feature-review.sh"), "--root", str(HUB), "--print-job"],
                             capture_output=True, text=True, check=True).stdout
        self.assertIn("step tools/dash features review run --scheduled", out)
        plist = subprocess.run(["bash", str(HUB / "tools/install-feature-review.sh"), "--root", str(HUB),
                                "--print-plist"], capture_output=True, text=True, check=True).stdout
        self.assertIn("<string>com.bamr87.feature-review</string>", plist)
        self.assertNotIn("<integer>0</integer>\n    </dict>", plist)

    def test_defaults_name_classes_not_models(self):
        for role in ("critic", "librarian", "harmonizer"):
            self.assertIn("class", DEFAULTS[role])
            self.assertNotIn("model", DEFAULTS[role])
        hub_fleet = yaml.safe_load((HUB / "_data/fleet.yml").read_text())
        cfg = config(hub_fleet)
        allowed = {m for ms in (hub_fleet["ai_models"]["allowed"] or {}).values() for m in ms}
        for role in ("critic", "librarian", "harmonizer"):
            self.assertIn(cfg[role]["model"], allowed, role)
        self.assertLessEqual(cfg["monthly_usd"], hub_fleet["budget"]["loops"]["monthly_usd"])


class ConsoleRouteTests(unittest.TestCase):
    """The console's routes over the same fixture (skipped without FastAPI)."""

    def setUp(self):
        try:
            import fastapi  # noqa: F401
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("fastapi not installed (tools/console/requirements.txt)")
        sys.path.insert(0, str(HUB / "tools" / "console"))
        sys.path.insert(0, str(HUB / "tools"))          # what core does for the console's own modules
        import feature_review_api
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(Path(self.tmp.name))
        rn.execute(self.fx.ctx(), spend=False, log=lambda *_: None)
        from fastapi import FastAPI
        app = FastAPI()
        feature_review_api.add_routes(app, lambda: None, lambda: self.fx.hub)
        self.client = TestClient(app)
        self.api = feature_review_api

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_decide_apply(self):
        doc = self.client.get("/api/features/review").json()
        self.assertTrue(doc["present"] and doc["writable"])
        keys = [r["key"] for r in doc["rows"] if r["repo"] == "gamma"]
        r = self.client.post("/api/features/review/decide", json={"keys": keys, "action": "approve", "note": "ok"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(sorted(r.json()["decided"]), sorted(keys))
        r = self.client.post("/api/features/review/decide", json={"keys": keys, "action": "merge"})
        self.assertEqual(r.status_code, 422)
        r = self.client.post("/api/features/review/decide", json={"keys": ["bad"], "action": "hold"})
        self.assertEqual(r.status_code, 400)
        preview = self.client.post("/api/features/review/apply", json={"write": False}).json()
        self.assertTrue(preview["steps"])
        self.assertFalse(preview["written"])
        self.assertFalse(list((self.fx.hub / "_data/roadmap.d").glob("*.yml")))
        done = self.client.post("/api/features/review/apply", json={"write": True}).json()
        self.assertEqual(len(done["written"]), len(preview["steps"]))
        from feature_review import page
        snap = page.review_doc(self.fx.hub, local=False)
        self.assertFalse(snap["writable"])
        self.assertTrue(all(r["status"] == "applied" for r in snap["rows"] if r["key"] in keys))


if __name__ == "__main__":
    unittest.main(verbosity=1)
