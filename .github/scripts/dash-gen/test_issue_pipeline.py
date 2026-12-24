#!/usr/bin/env python3
"""
Fixture tests for issue_pipeline.py — the three-tier issue pipeline's queue builder.

Guards the invariants that decide whether the pipeline is useful or a nuisance:

  * an issue with an OPEN pipeline PR is at tier 3, never tier 1 — otherwise the
    intake tier re-triages work that is already in review, every single run;
  * `agent:hold` and `human-review` must be honoured everywhere, because they are
    the only brakes a human has and they must not need tooling to pull;
  * a green, non-draft pipeline PR must leave the tier-3 queue, or the loop never
    converges and re-reviews the same PR forever;
  * the caps must hold, and the cross-repo sub-cap must not starve hub work;
  * gap detection must distinguish gaps an AGENT can close (evidence, labels,
    scope) from gaps only a HUMAN can (ambiguous intent) — that distinction is
    the whole difference between `agent:ready` and `agent:blocked`;
  * the per-repo sweep must survive a repo with NO open pull requests — slicing
    an empty PyGithub PaginatedList raises IndexError, which silently dropped
    such repos (and every open issue they held) from the pipeline entirely;
  * a config override in _data/fleet.yml must MERGE with the defaults, not
    replace them: a fleet.yml that sets one cap must not silently delete the
    label taxonomy the agents apply;
  * the tier-1 → tier-2 HANDOFF contract (pipeline_contracts, #534) passes a
    complete issue and keeps one with no checkbox criteria, or a handoff bound
    to another repo, out of the tier-2 work order with the reason;
  * the tier-3 VERDICT contract (#537) passes only when every criterion is met
    with evidence: a missing criterion, a `met` without evidence and an issue
    with no checkboxes all fail, and the backstop reverts what tier 3 asserted.

Deliberately dependency-light — no network, no gh, no pytest. Needs only PyYAML:

    python3 .github/scripts/dash-gen/test_issue_pipeline.py
"""

from __future__ import annotations

import contextlib
import datetime as dt
import inspect
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import issue_pipeline as ip  # noqa: E402
import pipeline_contracts as pc  # noqa: E402
import yaml  # noqa: E402

HUB = "bamr87/bamr87"
CFG = ip.DEFAULT_CONFIG
STATE = CFG["labels"]["state"]


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def issue(number, *, title="Something is broken", body="", labels=(), stage=None,
          itype="bug", priority="P2", size="size:s", autonomy="auto",
          readiness=80, age=5, assignees=()):
    return {
        "number": number, "key": f"x#{number}", "title": title, "url": "u",
        "author": "a", "labels": list(labels), "assignees": list(assignees),
        "comments": 0, "age_days": age, "idle_days": age, "body_chars": len(body),
        "has_images": False, "stage": stage or "intake", "type": itype,
        "priority": priority, "priority_score": 50, "size": size,
        "autonomy": autonomy, "autonomy_reason": "test", "owner": "bamr87",
        "pr": None, "evidence": None, "gaps": [], "readiness": readiness,
        "_body": body,
    }


def pr(number, *, pipeline=True, draft=True, ci="fail", linked=(), labels=(),
       idle=1):
    return {
        "number": number, "title": f"fix: thing {number}", "url": "u",
        "draft": draft, "branch": f"agent/issue-{number}", "labels": list(labels),
        "linked_issues": list(linked), "pipeline": pipeline,
        "human_review": STATE["human_review"] in labels,
        "age_days": 3, "idle_days": idle, "ci": ci, "mergeable_state": "clean",
        "head_sha": "deadbee",
    }


def repo(nwo, *, issues=(), prs=(), category="dev-tools", status="active"):
    counts = {"intake": 0, "ready": 0, "in-pr": 0, "blocked": 0, "done": 0, "hold": 0}
    for i in issues:
        counts[i["stage"]] = counts.get(i["stage"], 0) + 1
    return {
        "nwo": nwo, "name": nwo.split("/")[-1],
        "repo_url": f"https://github.com/{nwo}", "category": category,
        "status": status, "default_branch": "main", "private": False,
        "stack": ["python"], "issues": list(issues), "prs": list(prs),
        "counts": counts,
    }


FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ok   {name}")
    else:
        FAILURES.append(f"{name}{': ' + detail if detail else ''}")
        print(f"  FAIL {name}{': ' + detail if detail else ''}")
        # Under `python3 -m pytest` the test_* functions are collected one by
        # one and main() never runs, so a failed check must raise to count.
        if "pytest" in sys.modules:
            raise AssertionError(f"{name}{': ' + detail if detail else ''}")


# --------------------------------------------------------------------------- #
# stage classification — the label state machine
# --------------------------------------------------------------------------- #
def test_stages():
    print("\nstage classification")
    check("bare issue starts at intake",
          ip.classify_stage([], CFG, has_open_pr=False) == "intake")
    check("agent:ready moves to tier 2",
          ip.classify_stage([STATE["ready"]], CFG, has_open_pr=False) == "ready")
    check("agent:blocked leaves the agent queues",
          ip.classify_stage([STATE["blocked"]], CFG, has_open_pr=False) == "blocked")
    check("agent:hold wins over every other label",
          ip.classify_stage([STATE["hold"], STATE["ready"]], CFG,
                            has_open_pr=False) == "hold")
    check("agent:done is terminal",
          ip.classify_stage([STATE["done"]], CFG, has_open_pr=False) == "done")

    # The one that matters most: an open PR outranks a stale `agent:ready`
    # label. Without this the intake tier re-triages issues already in review.
    check("an open PR moves the issue to tier 3 even if still labelled ready",
          ip.classify_stage([STATE["ready"]], CFG, has_open_pr=True) == "in-pr")
    check("case-insensitive label match",
          ip.classify_stage(["Agent:Ready"], CFG, has_open_pr=False) == "ready")


# --------------------------------------------------------------------------- #
# type / priority / size
# --------------------------------------------------------------------------- #
def test_classification():
    print("\ntype / priority / size")
    types = CFG["labels"]["types"]
    check("an existing type label wins over keywords",
          ip.detect_type("add a feature", "", ["docs"], types) == "docs")
    check("'enhancement' maps to feature",
          ip.detect_type("x", "", ["enhancement"], types) == "feature")
    check("security outranks bug when both match",
          ip.detect_type("crash leaks the API token", "", [], types) == "security")
    check("bug outranks feature when both match",
          ip.detect_type("add retry: the upload fails with a 500", "", [], types)
          == "bug")
    check("a workflow failure is typed ci, not bug",
          ip.detect_type("fix(repo/ci): the release workflow fails on tags", "",
                         [], types) == "ci")

    # Regression: a 6 KB body quoting workflow YAML must not retype the issue.
    # Matching over title+body concatenated made every fleet-doctor ticket that
    # mentioned `secrets.FLEET_TOKEN` a P0 security issue needing human review.
    noisy_body = (
        "The Translate job discards good output.\n\n```yaml\n"
        "  env:\n    KEY: ${{ secrets.FLEET_TOKEN }}\n"
        "    OTHER: ${{ secrets.ANTHROPIC_API_KEY }}\n```\n"
        "Credentials are fine; the validation step is the problem.\n" * 20)
    check("a body quoting secrets does not make it a security issue",
          ip.detect_type("Translate discards 49 good translations when 1 page "
                         "fails validation", noisy_body, [], types) != "security",
          ip.detect_type("Translate discards 49 good translations when 1 page "
                         "fails validation", noisy_body, [], types))
    check("a genuine leak report is still security",
          ip.detect_type("CI log leaked the deploy token", "", [], types)
          == "security")
    check("the body still decides when the title is uninformative",
          ip.detect_type("follow-up", "the docs are out of date", [], types)
          == "docs")
    check("questions are detected",
          ip.detect_type("How do I run the dash locally?", "", [], types) == "question")

    prios = CFG["labels"]["priorities"]
    urgent = ip.score_priority(itype="security", title="production data loss",
                               body="", age=1, comments=4, reactions=3,
                               repo_status="active", repo_red=True)
    trivial = ip.score_priority(itype="chore", title="bump a dev dep", body="",
                                age=1, comments=0, reactions=0,
                                repo_status="experiment", repo_red=False)
    check("a security outage scores P0", ip.priority_label(urgent, prios) == "P0",
          f"score={urgent}")
    check("a chore on an experiment scores P3",
          ip.priority_label(trivial, prios) == "P3", f"score={trivial}")
    check("priority is bounded to 0..100", 0 <= urgent <= 100)
    check("a red repo raises a bug's priority",
          ip.score_priority(itype="bug", title="t", body="", age=1, comments=0,
                            reactions=0, repo_status="active", repo_red=True)
          > ip.score_priority(itype="bug", title="t", body="", age=1, comments=0,
                              reactions=0, repo_status="active", repo_red=False))

    sizes = CFG["labels"]["sizes"]
    check("a typo is xs",
          ip.estimate_size(title="fix typo in README", body="", itype="docs",
                           sizes=sizes) == "size:xs")
    check("a fleet-wide rewrite is xl",
          ip.estimate_size(
              title="rewrite the fleet-wide auth layer",
              body="migrate every repo: tools/a.py tools/b.py tools/c.py "
                   "tools/d.py tools/e.py tools/f.py",
              itype="refactor", sizes=sizes) == "size:xl")
    check("size never falls off the taxonomy",
          ip.estimate_size(title="rewrite everything", body="x" * 5000,
                           itype="feature", sizes=sizes) in sizes)


# --------------------------------------------------------------------------- #
# gaps — what T1 must close, and who can close it
# --------------------------------------------------------------------------- #
GOOD_BUG = """
## Steps to reproduce
1. Run `tools/dash triage`
2. Observe the traceback

```
Traceback (most recent call last):
  File "tools/dash", line 12
ERROR: boom
```

Expected: the snapshot is written.
Actual: it raises instead.

Environment: python 3.12.1 on ubuntu 24.04, commit abc1234.

## Acceptance criteria
- [ ] `tools/dash triage` exits 0
- [ ] a regression test covers it

See https://example.com/docs and `.github/scripts/dash-gen/fleet_triage.py`.
"""


def test_gaps():
    print("\ngap detection")
    gaps = ip.detect_gaps(title="dash triage crashes", body=GOOD_BUG,
                          labels=["bug", "P1", "size:s"], itype="bug",
                          has_assignee=True, has_evidence=True, cfg=CFG)
    ids = {g["id"] for g in gaps}
    check("a complete bug report has no content gaps",
          not (ids - {"no-evidence"}), f"unexpected: {sorted(ids)}")
    check("a complete report is ready", ip.readiness(gaps) >= CFG["readiness"]["min_score"],
          f"readiness={ip.readiness(gaps)}")

    empty = ip.detect_gaps(title="broken", body="", labels=[], itype="bug",
                           has_assignee=False, has_evidence=False, cfg=CFG)
    eids = {g["id"] for g in empty}
    for expected in ("no-body", "no-repro", "no-acceptance", "no-scope",
                     "no-type-label", "no-priority-label", "no-evidence"):
        check(f"an empty report reports {expected}", expected in eids)
    check("an empty report is not ready",
          ip.readiness(empty) < CFG["readiness"]["min_score"],
          f"readiness={ip.readiness(empty)}")
    check("a one-word title with no body needs a human",
          any(g["by"] == "human" for g in empty))

    # A thin body with a descriptive title is the agent's problem, not a human's:
    # it can read the code and the evidence run and write the spec itself.
    thin = ip.detect_gaps(
        title="tools/dash triage exits 1 when _data/fleet_triage.yml is absent",
        body="", labels=[], itype="bug", has_assignee=False,
        has_evidence=False, cfg=CFG)
    check("a descriptive title makes the missing body agent-closable",
          all(g["by"] == "agent" for g in thin),
          f"human gaps: {[g['id'] for g in thin if g['by'] == 'human']}")

    check("every gap says who closes it and how",
          all(g["by"] in ("agent", "human") and g["what"] and g["how"]
              for g in empty))
    check("readiness is clamped at 0", ip.readiness(empty) >= 0)


# --------------------------------------------------------------------------- #
# autonomy
# --------------------------------------------------------------------------- #
def test_autonomy():
    print("\nautonomy gates")
    a, _ = ip.decide_autonomy(itype="bug", size="size:s", prio="P2",
                              labels=[], cfg=CFG)
    check("an ordinary bug is autonomous", a == "auto")
    a, why = ip.decide_autonomy(itype="bug", size="size:s", prio="P2",
                                labels=[STATE["human_review"]], cfg=CFG)
    check("the human-review tag downgrades to assisted", a == "assisted", why)
    a, _ = ip.decide_autonomy(itype="bug", size="size:s", prio="P2",
                              labels=[STATE["hold"]], cfg=CFG)
    check("agent:hold blocks entirely", a == "blocked")
    a, _ = ip.decide_autonomy(itype="security", size="size:s", prio="P1",
                              labels=[], cfg=CFG)
    check("security never lands unattended", a == "assisted")
    a, _ = ip.decide_autonomy(itype="feature", size="size:xl", prio="P2",
                              labels=[], cfg=CFG)
    check("an xl issue never lands unattended", a == "assisted")


# --------------------------------------------------------------------------- #
# queue construction and caps
# --------------------------------------------------------------------------- #
def test_queues():
    print("\nqueue selection and caps")
    cfg = ip.deep_merge(CFG, {"tiers": {
        "intake": {"max_issues": 4, "max_per_repo": 2},
        "implement": {"max_issues": 3, "max_cross_repo": 1},
        "complete": {"max_prs": 2}}})

    noisy = repo("bamr87/noisy", issues=[issue(n) for n in range(1, 9)])
    quiet = repo("bamr87/quiet", issues=[issue(20), issue(21)])
    q = ip.build_queues([noisy, quiet], cfg)
    check("intake respects the global cap", len(q["intake"]) == 4,
          str(len(q["intake"])))
    per_repo = sum(1 for c in q["intake"] if c["nwo"] == "bamr87/noisy")
    check("intake respects the per-repo cap", per_repo == 2, str(per_repo))
    check("the per-repo cap leaves room for other repos",
          {c["nwo"] for c in q["intake"]} == {"bamr87/noisy", "bamr87/quiet"})

    # Cross-repo sub-cap: a burst of submodule work must not starve hub work.
    hub = repo(HUB, issues=[issue(n, stage="ready") for n in (1, 2)])
    subs = [repo(f"bamr87/s{i}", issues=[issue(9, stage="ready")]) for i in range(4)]
    q = ip.build_queues([*subs, hub], cfg)
    impl = q["implement"]
    check("implement respects the global cap", len(impl) <= 3, str(len(impl)))
    check("implement respects the cross-repo sub-cap",
          sum(1 for c in impl if c["nwo"] != HUB) == 1)
    check("hub work is not starved by a submodule burst",
          sum(1 for c in impl if c["nwo"] == HUB) == 2)

    # Priority ordering, then readiness. Staged in the HUB repo so the
    # cross-repo sub-cap (which counts PRs opened outside the hub, not repos)
    # doesn't truncate the queue being ordered.
    mixed = repo(HUB, issues=[
        issue(1, stage="ready", priority="P3", readiness=99),
        issue(2, stage="ready", priority="P0", readiness=40),
        issue(3, stage="ready", priority="P1", readiness=90),
    ])
    order = [c["number"] for c in ip.build_queues([mixed], cfg)["implement"]]
    check("queues are ordered by priority first", order == [2, 3, 1], str(order))
    hi_lo = repo(HUB, issues=[
        issue(1, stage="ready", priority="P1", readiness=30),
        issue(2, stage="ready", priority="P1", readiness=95),
    ])
    order = [c["number"] for c in ip.build_queues([hi_lo], cfg)["implement"]]
    check("readiness breaks priority ties", order == [2, 1], str(order))

    # Blocked / hold / done never reach an agent queue.
    parked = repo("bamr87/p", issues=[
        issue(1, stage="blocked"), issue(2, stage="hold"), issue(3, stage="done"),
        issue(4, stage="intake", autonomy="blocked"),
    ])
    q = ip.build_queues([parked], cfg)
    check("parked issues never reach a queue",
          not q["intake"] and not q["implement"],
          f"{q['intake']} {q['implement']}")


def dep_issue(nwo, number, **kw):
    """An issue fixture keyed like collect_repo keys it (owner/repo#n)."""
    i = issue(number, **kw)
    i["key"] = ip.issue_key(nwo, number)
    i["blocked_by"] = ip.parse_dependency_refs(i["_body"], nwo)
    return i


def test_dependencies():
    print("\ndependencies — prerequisites before dependents")
    # (f) parsing
    body = ("Blocked by #12\nDEPENDS ON bamr87/other#3, #4 and bamr87/x#5\n"
            "depends on: #12\n\n```\nBlocked by #99\n```\n~~~\ndepends on #98\n~~~\n"
            "Mentions #77 without a phrase.")
    refs = ip.parse_dependency_refs(body, "bamr87/x")
    check("(f) Blocked by / Depends on accept #n and owner/repo#n, any case; dupes dropped",
          refs == ["bamr87/x#12", "bamr87/other#3", "bamr87/x#4", "bamr87/x#5"], str(refs))
    check("(f) refs inside code fences are ignored",
          "bamr87/x#99" not in refs and "bamr87/x#98" not in refs, str(refs))
    check("(f) a bare mention is not a dependency", "bamr87/x#77" not in refs)

    cfg = ip.deep_merge(CFG, {"tiers": {"implement": {"max_issues": 5, "max_cross_repo": 5}}})

    # (a) open blocker keeps a ready issue off T2, with the reason
    blocker = dep_issue(HUB, 12, stage="intake", priority="P2")
    dependent = dep_issue(HUB, 13, stage="ready", priority="P1", readiness=99,
                          body="Blocked by #12")
    r = repo(HUB, issues=[blocker, dependent])
    summary = ip.resolve_dependencies([r], cfg)
    impl = [c["number"] for c in ip.build_queues([r], cfg)["implement"]]
    check("(a) an issue with an open blocker is not on the T2 ready queue", 13 not in impl, str(impl))
    check("(a) …and carries the reason",
          dependent["deps_reason"] == f"blocked by {HUB}#12", str(dependent["deps_reason"]))
    check("(a) the blocker counts its open dependent",
          blocker["open_dependents"] == 1 and blocker["dep_boost"] == 1)
    check("(a) the run summary counts the held issue", summary["blocked"] == 1, str(summary))

    # (b) prerequisite sorts ahead of a same-priority, same-readiness peer
    prereq = dep_issue(HUB, 20, stage="ready", priority="P2", readiness=80, age=1)
    peer = dep_issue(HUB, 21, stage="ready", priority="P2", readiness=80, age=50)
    waiting = dep_issue(HUB, 22, stage="intake", body="Depends on #20")
    r = repo(HUB, issues=[peer, prereq, waiting])
    ip.resolve_dependencies([r], cfg)
    impl = [c["number"] for c in ip.build_queues([r], cfg)["implement"]]
    check("(b) a prerequisite sorts ahead of a same-priority peer (despite being younger)",
          impl[:2] == [20, 21], str(impl))
    hi = dep_issue(HUB, 23, stage="ready", priority="P1", readiness=80)
    r = repo(HUB, issues=[peer, prereq, waiting, hi])
    ip.resolve_dependencies([r], cfg)
    impl = [c["number"] for c in ip.build_queues([r], cfg)["implement"]]
    check("(b) the boost never crosses a priority band", impl[0] == 23, str(impl))
    many = [dep_issue(HUB, 100 + n, stage="intake", body="blocked by #20") for n in range(9)]
    r = repo(HUB, issues=[prereq, *many])
    ip.resolve_dependencies([r], ip.deep_merge(cfg, {"dependencies": {"boost_cap": 2}}))
    check("(b) the boost is bounded by dependencies.boost_cap",
          prereq["open_dependents"] == 9 and prereq["dep_boost"] == 2,
          f"{prereq['open_dependents']} / {prereq['dep_boost']}")

    # (c) a pinned rank still sorts first
    pinned = dep_issue(HUB, 30, stage="ready", priority="P3", readiness=10)
    pinned["rank"] = 0
    r = repo(HUB, issues=[peer, prereq, waiting, pinned])
    ip.resolve_dependencies([r], cfg)
    impl = [c["number"] for c in ip.build_queues([r], cfg)["implement"]]
    check("(c) a pinned rank still sorts first", impl[0] == 30, str(impl))

    # (d) a 2-cycle is detected, reported, terminates, and both stay off T2
    a = dep_issue(HUB, 40, stage="ready", body="Blocked by #41")
    b = dep_issue(HUB, 41, stage="ready", body="Blocked by #40")
    r = repo(HUB, issues=[a, b])
    summary = ip.resolve_dependencies([r], cfg)
    impl = [c["number"] for c in ip.build_queues([r], cfg)["implement"]]
    check("(d) a 2-cycle is reported", len(summary["cycles"]) == 1
          and set(summary["cycles"][0]) == {f"{HUB}#40", f"{HUB}#41"}, str(summary["cycles"]))
    check("(d) both cycle members say so",
          all((x["deps_reason"] or "").startswith("dependency cycle:") for x in (a, b)),
          f"{a['deps_reason']} / {b['deps_reason']}")
    check("(d) both cycle members stay off the T2 ready queue", 40 not in impl and 41 not in impl, str(impl))
    self_ref = dep_issue(HUB, 42, stage="ready", body="Blocked by #42")
    ip.resolve_dependencies([repo(HUB, issues=[self_ref])], cfg)
    check("(d) a self-reference is ignored, not a cycle", not self_ref["open_blockers"])

    # (e) a closed blocker does not block
    closed_dep = dep_issue(HUB, 50, stage="ready", body="Blocked by #49")   # #49 not open in a scanned repo
    ext_dep = dep_issue(HUB, 51, stage="ready", body="Blocked by bamr87/elsewhere#7")
    asked: list[str] = []

    def lookup(key):
        asked.append(key)
        return "closed"
    r = repo(HUB, issues=[closed_dep, ext_dep])
    summary = ip.resolve_dependencies([r], cfg, lookup=lookup)
    impl = [c["number"] for c in ip.build_queues([r], cfg)["implement"]]
    check("(e) a closed blocker in a scanned repo does not block (and costs no request)",
          50 in impl and f"{HUB}#49" not in asked, f"{impl} {asked}")
    check("(e) a ref outside the sweep is looked up, and closed does not block",
          asked == ["bamr87/elsewhere#7"] and 51 in impl, f"{asked} {impl}")
    unk = dep_issue(HUB, 52, stage="ready", body="Blocked by bamr87/elsewhere#8")
    summary = ip.resolve_dependencies([repo(HUB, issues=[unk])],
                                      ip.deep_merge(cfg, {"dependencies": {"max_lookups": 0}}),
                                      lookup=lookup)
    check("lookups stop at dependencies.max_lookups; an unresolved ref never blocks",
          not unk["open_blockers"] and summary["unresolved"] == ["bamr87/elsewhere#8"]
          and summary["lookups"] == 0, str(summary))

    # native GitHub links: only fetched when the payload counts some; errors degrade to body refs
    nat = dep_issue(HUB, 60, stage="ready")
    nat["_native_blocked"] = 1
    plain = dep_issue(HUB, 61, stage="ready", body="Blocked by #62")
    plain["_native_blocked"] = 1
    other = dep_issue(HUB, 62, stage="intake")
    fetched: list[str] = []

    def native(key):
        fetched.append(key)
        if key.endswith("#61"):
            raise RuntimeError("404")
        return [("bamr87/elsewhere#9", "open")]
    r = repo(HUB, issues=[nat, plain, other])
    ip.resolve_dependencies([r], cfg, native=native)
    check("a native blocked-by link holds the issue back",
          nat["open_blockers"] == ["bamr87/elsewhere#9"], str(nat["open_blockers"]))
    check("a failed native fetch keeps the body refs",
          plain["open_blockers"] == [f"{HUB}#62"], str(plain["open_blockers"]))
    check("native links are only fetched for issues whose payload counts some",
          sorted(fetched) == [f"{HUB}#60", f"{HUB}#61"], str(fetched))
    off = dep_issue(HUB, 70, stage="ready", body="Blocked by #71")
    ip.resolve_dependencies([repo(HUB, issues=[off, dep_issue(HUB, 71)])],
                            ip.deep_merge(cfg, {"dependencies": {"enabled": False}}))
    check("dependencies.enabled: false turns the hold off", not off["open_blockers"])

    row = ip.backlog_list([repo(HUB, issues=[dependent, blocker])])[0]
    full = [ip.expand_backlog_row(r) for r in row]
    check("the backlog snapshot carries the dependency fields",
          all(k in full[0] for k in ("blocked_by", "open_blockers", "open_dependents", "deps_reason")))
    held = next(r for r in row if r["number"] == dependent["number"])
    check("a row keeps a dependency field that is not at its default",
          held.get("open_blockers") == dependent["open_blockers"], str(held))


def test_tier3_queue():
    print("\ntier 3 queue")
    cfg = ip.deep_merge(CFG, {"tiers": {"complete": {"max_prs": 3}}})
    r = repo("bamr87/x", prs=[
        pr(1, ci="fail", draft=True, linked=[10]),
        pr(2, ci="pass", draft=False, linked=[11]),        # finished
        pr(3, ci="pass", draft=True, linked=[12]),         # green but still draft
        pr(4, pipeline=False, ci="fail", draft=False),     # not ours
        pr(5, ci="pending", draft=True, idle=9),
    ])
    q = ip.build_queues([r], cfg)["complete"]
    nums = [p["number"] for p in q]
    check("a green non-draft PR leaves the queue (the loop converges)",
          2 not in nums, str(nums))
    check("a PR the pipeline did not open is never touched", 4 not in nums, str(nums))
    check("a green draft still needs finishing", 3 in nums, str(nums))
    check("red CI sorts first", nums and nums[0] == 1, str(nums))
    check("tier 3 respects its cap", len(q) <= 3, str(len(q)))


# --------------------------------------------------------------------------- #
# an expedite sprint's tier gate (tools/jev/sprints.py, #689)
# --------------------------------------------------------------------------- #
SPRINT_REPO = "bash-365/bash-365.com"
SITES = {"issue-pipeline.yml:tier1": 40, "issue-pipeline.yml:tier2": 60, "issue-pipeline.yml:tier3": 60}


def sprint_fleet(usd: float, *, declared: str = "2026-11-20T15:00:00Z", hours: float = 72) -> dict:
    return {"budget": {"call_sites": dict(SITES), "sprints": {"pilot": {
                "item": f"issue:{SPRINT_REPO}#1", "usd": usd, "hours": hours, "declared": declared}}},
            "harnesses": {"budget": {"monthly_ai_usd": 200}}}


def sprint_gate(usd: float, spent: float, *, env: dict | None = None, scheduled: bool = False,
                now: str = "2026-11-20T18:00:00+00:00", run_tiers: str = "123", grant: str | None = None,
                record_run: str = "", carried: list | None = None, **kw):
    sp = ip.jev_module("sprints")
    doc = sprint_fleet(usd, **kw)
    hold = ip.SprintHold(sp, sp.load_sprints(doc), caps=dict(SITES), now=ip.dt.datetime.fromisoformat(now),
                         switch=sp.once(lambda: sp.read_switch(scheduled=scheduled, env=env or {})),
                         spend_of=lambda s: sp.Spend(spent_usd=spent), run_tiers=run_tiers, grant=grant,
                         record_run=record_run)
    hold.carried = list(carried or [])
    return hold


def sprint_repos():
    """The sprint's repo with one issue at each tier, and a repo outside it."""
    def sissue(n, stage):
        i = issue(n, stage=stage)
        i["key"] = f"{SPRINT_REPO}#{n}"
        return i
    inside = repo(SPRINT_REPO, issues=[sissue(1, "ready"), sissue(2, "intake")], prs=[pr(3)])
    outside = repo("bamr87/quiet", issues=[issue(20, stage="ready"), issue(21)], prs=[pr(22)])
    return [inside, outside]


def test_sprint_gate():
    print("\nexpedite sprint tier gate")
    cfg = ip.deep_merge(CFG, {"hub": HUB})

    def keys(q):
        return {k: sorted(f"{c['nwo']}#{c['number']}" for c in v) for k, v in q.items()}

    roomy = sprint_gate(usd=180, spent=0)
    q = ip.build_queues(sprint_repos(), cfg, roomy)
    check("inside its ceiling every sprint item is queued",
          f"{SPRINT_REPO}#1" in keys(q)["implement"] and f"{SPRINT_REPO}#2" in keys(q)["intake"]
          and f"{SPRINT_REPO}#3" in keys(q)["complete"], str(keys(q)))
    check("each tier with a sprint item reserves its full cap once", roomy.reserved == 160.0, str(roomy.reserved))

    capped = sprint_gate(usd=30, spent=22.5)
    q = ip.build_queues(sprint_repos(), cfg, capped)
    flat = sum(keys(q).values(), [])
    check("a sprint at its cap queues none of its items (budget-skip)",
          not [k for k in flat if k.startswith(SPRINT_REPO)], str(flat))
    check("…and the rest of the fleet is untouched",
          {"bamr87/quiet#20", "bamr87/quiet#21", "bamr87/quiet#22"} <= set(flat), str(flat))
    check("every held item says budget-skip",
          capped.held and {h["decision"] for h in capped.held} == {"budget-skip"}, str(capped.held))
    check("the circuit breaker is recorded once, as a stop event",
          [e["event"] for e in capped.events] == ["sprint-stop"] and capped.events[0]["cap_usd"] == 30.0,
          str(capped.events))
    rep = capped.report()
    check("the snapshot carries the sprint, its spend and what it held",
          rep["active"]["slug"] == "pilot" and rep["spent_usd"] == 22.5 and len(rep["held"]) == 3
          and "API-equivalent" in rep["label"], str(rep))

    tight = sprint_gate(usd=90, spent=0)
    q = ip.build_queues(sprint_repos(), cfg, tight)
    check("tiers reserve in order: T1's $40 fits $90, then T2's $60 does not",
          f"{SPRINT_REPO}#2" in keys(q)["intake"] and f"{SPRINT_REPO}#1" not in keys(q)["implement"]
          and f"{SPRINT_REPO}#3" not in keys(q)["complete"] and tight.reserved == 40.0,
          f"{keys(q)} reserved={tight.reserved}")

    off = sprint_gate(usd=180, spent=0, scheduled=True, env={"EXPEDITE_SPRINT_ENABLED": "false"})
    q = ip.build_queues(sprint_repos(), cfg, off)
    flat = sum(keys(q).values(), [])
    check("the sprint switch holds every sprint item on a schedule (sprint-off)",
          not [k for k in flat if k.startswith(SPRINT_REPO)] and {h["decision"] for h in off.held} == {"sprint-off"},
          f"{flat} {off.held}")
    check("…and a held item takes no slot", off.reserved == 0 and "bamr87/quiet#20" in flat, str(flat))
    manual = sprint_gate(usd=180, spent=0, scheduled=False, env={"EXPEDITE_SPRINT_ENABLED": "false"})
    q = ip.build_queues(sprint_repos(), cfg, manual)
    check("a dispatch or a hand run bypasses the switch", f"{SPRINT_REPO}#1" in keys(q)["implement"], str(keys(q)))

    closed = sprint_gate(usd=180, spent=0, now="2026-11-24T00:00:00+00:00")
    q = ip.build_queues(sprint_repos(), cfg, closed)
    flat = sum(keys(q).values(), [])
    check("after the time box the declared item stays held, the repo's other work runs",
          f"{SPRINT_REPO}#1" not in flat and f"{SPRINT_REPO}#2" in flat and closed.reserved == 0
          and [h["key"] for h in closed.held] == [f"issue:{SPRINT_REPO}#1"], f"{flat} {closed.held}")

    check("no declared sprint, no gate (nothing under tools/jev is imported)",
          ip.sprint_hold({"budget": {"sprints": {}}}, cfg, now=ip.now_utc(), scheduled=True) is None)
    try:
        ip.sprint_hold(sprint_fleet(float("inf")), cfg, now=ip.now_utc(), scheduled=True)
        refused = False
    except RuntimeError as exc:
        refused = "budget.sprints.pilot.usd" in str(exc)
    check("a declaration that bounds nothing stops the scan", refused)


def one_sprint_issue(stage: str) -> list[dict]:
    """The sprint's repo with its declared issue, #1, at `stage`."""
    i = issue(1, stage=stage)
    i["key"] = f"{SPRINT_REPO}#1"
    return [repo(SPRINT_REPO, issues=[i], prs=[])]


def queued(q: dict) -> list[str]:
    return sorted(f"{c['nwo']}#{c['number']}" for v in q.values() for c in v)


def test_sprint_run():
    """One workflow run (the scan, then tier 2's re-scan in a new process), and
    the run after it: the reservations add up across both (review of #895)."""
    print("\nexpedite sprint: a whole run, then the next")
    cfg = ip.deep_merge(CFG, {"hub": HUB})
    sp = ip.jev_module("sprints")
    item = f"{SPRINT_REPO}#1"

    # The scan sees the issue at intake; tier 1 marks it agent:ready; tier 2's re-scan sees it ready.
    for usd, runs_in_tier2 in ((60, False), (99, False), (100, True), (160, True)):
        scan = sprint_gate(usd=usd, spent=0, record_run="77.1")
        ip.build_queues(one_sprint_issue("intake"), cfg, scan)
        out = scan.outputs()
        refresh = sprint_gate(usd=usd, spent=0, grant=out["sprint_t2_usd"])
        q = ip.build_queues(one_sprint_issue("ready"), cfg, refresh)
        ran = scan.by_tier.get("intake", 0.0) + scan.by_tier.get("complete", 0.0) + refresh.reserved
        check(f"${usd} ceiling: the scan at intake then the re-scan at ready reserve ${ran:g} in all, inside it",
              ran <= usd and scan.reserved <= usd and refresh.reserved <= float(out["sprint_t2_usd"]),
              f"scan={scan.by_tier} refresh={refresh.reserved}")
        check(f"${usd} ceiling: tier 2 {'runs' if runs_in_tier2 else 'holds'} the item tier 1 just made ready",
              (item in queued(q)) == runs_in_tier2
              and ([h["decision"] for h in refresh.held] == ([] if runs_in_tier2 else ["budget-skip"])),
              f"{queued(q)} {refresh.held}")
    check("the scan reserves tier 2's room for a sprint issue tier 1 is about to triage, and says so",
          out == {"sprint_reserved_usd": "100", "sprint_t1_usd": "40", "sprint_t2_usd": "60", "sprint_t3_usd": "0"},
          str(out))
    check("…which is the whole run's reservation", scan.reserved == 100.0, str(scan.reserved))
    refresh = sprint_gate(usd=180, spent=0, grant="60")
    q = ip.build_queues(sprint_repos(), cfg, refresh)
    check("the re-scan settles only tier 2: intake and tier 3 do not run again from it",
          refresh.by_tier == {"implement": 60.0} and f"{SPRINT_REPO}#2" in queued(q) and f"{SPRINT_REPO}#3" in queued(q),
          f"{refresh.by_tier} {queued(q)}")
    for bad in ("", "abc", "-1", "nan", "inf"):
        r = sprint_gate(usd=180, spent=0, grant=bad)
        q = ip.build_queues(one_sprint_issue("ready"), cfg, r)
        check(f"a re-scan handed {bad!r} runs no sprint item", item not in queued(q)
              and [h["decision"] for h in r.held] == ["budget-skip"], f"{queued(q)} {r.held}")

    dry = sprint_gate(usd=180, spent=0, run_tiers="", record_run="78.1")
    q = ip.build_queues(sprint_repos(), cfg, dry)
    check("a dry run starts no tier job, so it reserves and records nothing",
          dry.reserved == 0 and dry.records() == [] and set(dry.outputs().values()) == {"0"}
          and not dry.held, f"{dry.by_tier} {dry.records()}")
    only2 = sprint_gate(usd=180, spent=0, run_tiers="2")
    ip.build_queues(sprint_repos(), cfg, only2)
    check("a run of tier 2 alone reserves only tier 2", only2.by_tier == {"implement": 60.0}, str(only2.by_tier))

    # The record: the next run, and every other loop, counts what this run reserved.
    first = sprint_gate(usd=200, spent=0, record_run="77.1")
    ip.build_queues(one_sprint_issue("intake"), cfg, first)
    rows = first.records()
    check("a run that reserved records one row, an estimate under this declaration",
          len(rows) == 1 and rows[0]["run"] == "77.1" and rows[0]["usd"] == 100.0 and rows[0]["sprint"] == "pilot"
          and rows[0]["tiers"] == {"intake": 40.0, "implement": 60.0} and rows[0]["declared"] == "2026-11-20T15:00:00Z"
          and "API-equivalent" in rows[0]["label"], str(rows))
    text = ip.GENERATED_HEADER + ip.yaml.safe_dump({"sprint": first.report()}, sort_keys=False)
    back = sp.pipeline_rows(text=text, where="test")
    check("the published snapshot reads back as the same rows", back == rows, str(back))
    second = sprint_gate(usd=200, spent=0, record_run="78.1", carried=back, now="2026-11-21T18:00:00+00:00")
    q = ip.build_queues(one_sprint_issue("intake"), cfg, second)
    rep = second.report()
    check("the next run counts it as estimated spend, then reserves on top of it",
          rep["spent_usd"] == 100.0 and rep["estimated_usd"] == 100.0 and second.reserved == 100.0
          and item in queued(q), str(rep))
    third = sprint_gate(usd=200, spent=0, record_run="79.1", carried=second.records(),
                        now="2026-11-22T18:00:00+00:00")
    q = ip.build_queues(one_sprint_issue("intake"), cfg, third)
    check("two runs' reservations fill a $200 ceiling: the third run holds the item (budget-skip)",
          item not in queued(q) and [h["decision"] for h in third.held] == ["budget-skip"]
          and "$200.00 (200.00 estimated) of $200.00" in third.held[0]["reason"] and third.records() == second.records(),
          f"{third.held} {third.records()}")
    check("…and the stop is the run's circuit-breaker event", [e["event"] for e in third.events] == ["sprint-stop"],
          str(third.events))

    stale = dict(rows[0], sprint="retired")
    redeclared = dict(rows[0], run="70.1", declared="2026-11-01T00:00:00Z")
    tidy = sprint_gate(usd=200, spent=0, carried=[rows[0], dict(rows[0]), stale, redeclared])
    s = sp.active(tidy.sprints, tidy.now)
    check("one row per run of a declaration still in force is counted and carried on",
          [r["run"] for r in tidy.records()] == ["77.1"] and tidy.spent(s).spent_usd == 100.0,
          f"{tidy.records()} {tidy.spent(s).as_dict()}")
    late = sprint_gate(usd=200, spent=0, carried=rows, now="2026-11-24T00:00:00+00:00")
    check("a closed sprint's rows stay on record while it is declared", late.records() == rows, str(late.records()))
    bad = sprint_gate(usd=200, spent=0, carried=[dict(rows[0], usd=float("inf"))])
    q = ip.build_queues(one_sprint_issue("intake"), cfg, bad)
    check("a row that cannot be read holds the sprint's items rather than count it as $0",
          item not in queued(q) and "cannot be judged" in bad.held[0]["reason"], f"{bad.held}")

    with tempfile.TemporaryDirectory() as d:
        out_path = Path(d) / "issue_pipeline.yml"
        out_path.write_text(text)
        other = dict(rows[0], run="76.1")
        calls: list = []

        def fetch(hub, path, ref):
            calls.append((hub, path, ref))
            return {None: ip.yaml.safe_dump({"sprint": {"reservations": [rows[0], other]}}),
                    ip.PUBLISH_BRANCH: None}[ref]
        got = ip.sprint_records(out_path, hub=HUB, fetch=fetch)
        check("a scan reads the record from its checkout, the hub's default branch and the publish fallback branch",
              calls == [(HUB, "_data/issue_pipeline.yml", None), (HUB, "_data/issue_pipeline.yml", ip.PUBLISH_BRANCH)]
              and sorted(r["run"] for r in got) == ["76.1", "77.1", "77.1"], f"{calls} {got}")
        check("…and without a client, from its checkout alone",
              [r["run"] for r in ip.sprint_records(out_path)] == ["77.1"])

        def broken(hub, path, ref):
            raise OSError("HTTP Error 502")
        try:
            ip.sprint_records(out_path, hub=HUB, fetch=broken)
            raised = False
        except OSError:
            raised = True
        check("a branch that cannot be read raises (the scan stops), never reads as no rows", raised)
    check("the step outputs are all \"0\" when nothing is declared", set(ip.sprint_outputs().values()) == {"0"}
          and set(ip.sprint_outputs()) == {"sprint_reserved_usd", "sprint_t1_usd", "sprint_t2_usd", "sprint_t3_usd"})
    check("--sprint-grant never rewrites the snapshot (it reads no record to carry on)",
          ip.main(["--sprint-grant", "60"]) == 2)
    check("--run-tiers takes tier numbers", ip.main(["--no-snapshot", "--run-tiers", "all"]) == 2)


def test_sprint_workflow():
    """issue-pipeline.yml hands the scan's reservation to every tier that spends it."""
    print("\nexpedite sprint: the workflow's wiring")
    jobs = ip.yaml.safe_load((ip.REPO_ROOT / ".github/workflows/issue-pipeline.yml").read_text())["jobs"]
    steps = {s.get("id"): s for s in jobs["scan"]["steps"] if s.get("id")}
    check("the fallback branch a scan reads is the one it publishes to",
          steps["publish"]["with"]["branch"] == ip.PUBLISH_BRANCH, steps["publish"]["with"].get("branch"))
    check("the scan records its run attempt and the tiers it starts (none on a dry run)",
          "--record-run" in steps["queues"]["run"] and "GITHUB_RUN_ATTEMPT" in steps["queues"]["run"]
          and "--run-tiers" in steps["queues"]["run"] and "inputs.dry_run != true" in steps["queues"]["env"]["RUN_TIERS"])
    check("every sprint output the script emits leaves the scan job",
          set(ip.sprint_outputs()) | {"sprint_record"} <= set(jobs["scan"]["outputs"]), str(jobs["scan"]["outputs"]))
    gate = steps["sprint"]
    check("the record gate reads the publish route and runs even after a failed step",
          "steps.publish.outputs.mode" in gate["env"]["MODE"] and "cancelled()" in gate["if"]
          and "record=lost" in gate["run"] and "GITHUB_RUN_ATTEMPT" in gate["run"])
    refresh = next(s for s in jobs["tier2"]["steps"] if s.get("id") == "queue")
    check("tier 2's re-scan is handed the room the scan recorded for it, in this attempt only",
          '--sprint-grant "$SPRINT_GRANT"' in refresh["run"] and "--no-snapshot" in refresh["run"]
          and "needs.scan.outputs.sprint_t2_usd" in refresh["env"]["SPRINT_GRANT"]
          and "needs.scan.outputs.sprint_record == github.run_attempt" in refresh["env"]["SPRINT_GRANT"])
    for job, out in (("tier1", "sprint_t1_usd"), ("tier3", "sprint_t3_usd")):
        check(f"{job} runs a sprint item only in the attempt whose reservation is on record",
              f"needs.scan.outputs.{out} == '0'" in jobs[job]["if"]
              and "needs.scan.outputs.sprint_record == github.run_attempt" in jobs[job]["if"], jobs[job]["if"])


# --------------------------------------------------------------------------- #
# markers, links, config
# --------------------------------------------------------------------------- #
def test_markers_and_config():
    print("\nmarkers, links, config")
    m = ip.marker(2, "bamr87/x#7")
    found = ip.MARKER_RE.findall(f"{m}\n\nsome body text")
    check("a marker round-trips", found == [("2", "bamr87/x#7")], str(found))
    check("a marker is invisible in rendered markdown",
          m.startswith("<!--") and m.endswith("-->"))

    body = "Closes #12\nAlso fixes #13 and resolves #14. Mentions #99 only."
    check("Closes/fixes/resolves are linked, bare mentions are not",
          ip.linked_issue_numbers(body) == {12, 13, 14},
          str(ip.linked_issue_numbers(body)))

    merged = ip.deep_merge(CFG, {"tiers": {"intake": {"max_issues": 1}}})
    check("a partial override keeps sibling caps",
          merged["tiers"]["intake"]["max_per_repo"]
          == CFG["tiers"]["intake"]["max_per_repo"])
    check("a partial override keeps the label taxonomy",
          merged["labels"]["types"] == CFG["labels"]["types"])
    check("a partial override keeps other tiers",
          merged["tiers"]["complete"] == CFG["tiers"]["complete"])

    check("every taxonomy label has a colour and description",
          all(n in ip.LABEL_COLORS for n in [
              *CFG["labels"]["state"].values(), *CFG["labels"]["types"],
              *CFG["labels"]["priorities"], *CFG["labels"]["sizes"]]))


def test_real_fleet_config():
    """The shipped _data/fleet.yml must actually parse into a usable config."""
    print("\nshipped fleet.yml")
    cfg = ip.load_config(ip.FLEET)
    check("_data/fleet.yml declares the pipeline", cfg["enabled"] in (True, False))
    for tier, key in (("intake", "max_issues"), ("implement", "max_issues"),
                      ("complete", "max_prs")):
        check(f"tier {tier} has a numeric cap",
              isinstance(cfg["tiers"][tier][key], int) and cfg["tiers"][tier][key] > 0)
    check("state labels are complete",
          set(cfg["labels"]["state"]) == set(ip.DEFAULT_STATE_LABELS))
    check("every configured label has a colour",
          all(n in ip.LABEL_COLORS for n in [
              *cfg["labels"]["state"].values(), *cfg["labels"]["types"],
              *cfg["labels"]["priorities"], *cfg["labels"]["sizes"]]))
    check("the hub is the control-plane repo", cfg["hub"] == HUB, cfg["hub"])
    raw = (ip.load_yaml(ip.FLEET).get("issue_pipeline") or {}).get("dependencies") or {}
    check("_data/fleet.yml declares the dependency caps (not literals)",
          all(isinstance(raw.get(k), int) and raw[k] >= 0 for k in ("boost_cap", "max_lookups")),
          str(raw))


# --------------------------------------------------------------------------- #
# rendering — the work orders must never lie about an empty queue
# --------------------------------------------------------------------------- #
def test_directions():
    print("\nwho should take each issue (jevv, advice)")
    fix = dict(issue(7, title="dash triage crashes", body=GOOD_BUG), size="size:s", stage="ready")
    owner = dict(issue(8, title="protect main", body="Branch protection is off; the maintainer enables it."), size="size:s", stage="ready")
    repos = [{"nwo": "bamr87/x", "name": "x", "issues": [fix, owner]}]
    ip.set_directions(repos)
    check("a bug with nothing for a person goes to an agent", fix["direction"] == "agent/standard/issue.agent", fix["direction"])
    check("a repository setting goes to a person, read from the body", owner["direction"] == "person//issue.owner", owner["direction"])
    rows, _ = ip.backlog_list(repos)
    kept = {r["number"]: r.get("direction") for r in rows}
    check("the usual answer is left out of the snapshot and put back on reading", kept == {7: None, 8: "person//issue.owner"}
          and ip.expand_backlog_row(rows[0] if rows[0]["number"] == 7 else rows[1])["direction"] == "agent/standard/issue.agent", str(kept))
    held, ip.jev_module = ip.jev_module, lambda name: (_ for _ in ()).throw(ImportError(name))
    try:
        with contextlib.redirect_stderr(io.StringIO()) as said:
            ip.set_directions([{"nwo": "bamr87/x", "name": "x", "issues": [dict(issue(9, title="x"))]}])
    finally:
        ip.jev_module = held
    check("the snapshot is still written when the rules cannot be asked", "no direction for the open issues" in said.getvalue(), said.getvalue())


def test_render():
    print("\nwork-order rendering")
    counts = {"repos": 3, "open_issues": 9}
    for name, fn in (("T1", ip.render_t1), ("T2", ip.render_t2), ("T3", ip.render_t3)):
        empty = fn([], CFG, counts)
        check(f"{name} says plainly when there is nothing to do",
              "Nothing to" in empty and "Do not" in empty)

    c = issue(7, title="dash triage crashes", body=GOOD_BUG)
    c.update({"nwo": "bamr87/x", "repo": "x", "repo_url": "u", "category": "dash",
              "status": "active", "stack": ["python"], "private": False,
              "default_branch": "main", "needs_evidence": True,
              "gaps": ip.detect_gaps(title=c["title"], body=GOOD_BUG, labels=[],
                                     itype="bug", has_assignee=False,
                                     has_evidence=False, cfg=CFG)})
    out = ip.render_t1([c], CFG, counts)
    check("T1 embeds the verbatim marker", ip.marker(1, c["key"]) in out)
    check("T1 emits a runnable evidence command",
          "tools/issue-evidence.sh --repo bamr87/x --issue 7" in out)
    check("T1 states the ready/blocked exit condition",
          STATE["ready"] in out and STATE["blocked"] in out)

    c2 = dict(c, autonomy="assisted", autonomy_reason="human-review label")
    out2 = ip.render_t2([c2], CFG, counts)
    check("T2 requires the closing keyword", "Closes #7" in out2)
    check("T2 warns when a PR must not auto-advance", "Assisted" in out2)

    p = pr(4, linked=[7], labels=[STATE["human_review"]])
    p.update({"nwo": "bamr87/x", "repo": "x", "repo_url": "u",
              "default_branch": "main"})
    out3 = ip.render_t3([p], CFG, counts)
    check("T3 honours human-review in the prompt it hands the agent",
          "Do NOT mark it ready" in out3)
    check("T3 never instructs a merge", "gh pr merge" not in out3)
    p2 = dict(p, labels=[], human_review=False)
    out4 = ip.render_t3([p2], CFG, counts)
    check("T3 names the verdict check, and only marks ready after it passes",
          "issues verdict check --repo bamr87/x --pr 4" in out4
          and "only after the verdict check passes" in out4
          and out4.index("verdict check") < out4.index("gh pr ready"))


# --------------------------------------------------------------------------- #
# the tier-1 → tier-2 handoff contract (#534)
# --------------------------------------------------------------------------- #
OWNER = "bamr87"
SIZES = CFG["labels"]["sizes"]

# A body in the house template tier 1 writes: criteria under their heading,
# a fenced block and a non-criteria checklist that must not count, and the
# reporter's original (with checkboxes of its own) preserved below the marker.
T1_BODY = """Tightened summary.

## Reproduction

```
- [ ] not a criterion: inside a fence
```

## Acceptance criteria
- [ ] `tools/dash triage` exits 0 when the snapshot is absent.
- [x] A regression test fails before the fix and passes after
      it, in `test_fleet_triage.py`.
- [ ] Docs updated.

## Tasks
- [ ] not a criterion: a task list outside the section

---
<!-- original report preserved verbatim below -->
<details><summary>Original report by @someone</summary>

- [ ] not a criterion: the reporter's own checklist

</details>
"""
NO_CRITERIA_BODY = """The dash crashes. Acceptance: it should not.

## Acceptance criteria
- it works (a bullet, not a checkbox)
"""
EVIDENCE = {"key": "bamr87/x#7", "at": "2026-11-12T07:43:51Z",
            "url": "https://github.com/bamr87/x/issues/7#issuecomment-1"}


def handoff_candidate(number=7, *, nwo="bamr87/x", body=T1_BODY, labels=None,
                      evidence=EVIDENCE, recorded=None, private=False):
    c = issue(number, title="dash triage crashes", body=body,
              labels=labels if labels is not None else ["bug", "P1", "size:s", STATE["ready"]],
              stage="ready")
    c.update({"key": f"{nwo}#{number}", "nwo": nwo, "repo": nwo.split("/")[-1],
              "repo_url": "u", "category": "dash", "status": "active",
              "stack": ["python"], "private": private, "default_branch": "main",
              "evidence": evidence, "_handoff_recorded": recorded})
    return c


def comment(body, *, cid=1, assoc="OWNER", user_type="User"):
    return {"id": cid, "body": body, "html_url": f"https://github.com/bamr87/x/issues/7#issuecomment-{cid}",
            "author_association": assoc, "user_type": user_type}


def test_acceptance_parsing():
    print("\nacceptance criteria — what both contracts are judged against")
    crit = pc.parse_acceptance_criteria(T1_BODY)
    check("only the Acceptance criteria section counts, in order",
          crit == ["`tools/dash triage` exits 0 when the snapshot is absent.",
                   "A regression test fails before the fix and passes after it, in "
                   "`test_fleet_triage.py`.",
                   "Docs updated."], str(crit))
    check("fences, other checklists and the preserved original never count",
          not any("not a criterion" in c for c in crit), str(crit))
    bold = "**Acceptance criteria**\n- [ ] Schema committed.\n- [ ] Tests pass.\n\nGuardrails: none."
    check("a bold `Acceptance criteria` label opens the section too",
          pc.parse_acceptance_criteria(bold) == ["Schema committed.", "Tests pass."],
          str(pc.parse_acceptance_criteria(bold)))
    loose = "Do these:\n- [ ] one\n* [X] two\n1. [ ] three\n- [ ] one"
    check("without a section every checkbox counts, ticked or not, de-duplicated",
          pc.parse_acceptance_criteria(loose) == ["one", "two", "three"],
          str(pc.parse_acceptance_criteria(loose)))
    check("plain bullets are not checkbox criteria",
          pc.parse_acceptance_criteria(NO_CRITERIA_BODY) == [])
    numbered = ("## 3. Scope\n- [ ] not a criterion\n\n## 4. ✅ Acceptance criteria\n"
                "- [ ] Covered by\n  acceptance tests in CI.\n- [ ] Documented.\n")
    check("a numbered or decorated heading opens the section, and a continuation line "
          "that starts with 'acceptance' stays part of its item",
          pc.parse_acceptance_criteria(numbered)
          == ["Covered by acceptance tests in CI.", "Documented."],
          str(pc.parse_acceptance_criteria(numbered)))
    check("criteria match regardless of case, code marks and a trailing period",
          pc.criterion_key("`Tools/Dash triage` exits 0.") == pc.criterion_key("tools/dash triage exits 0"))


def test_handoff_contract():
    print("\nhandoff contract — tier 1 → tier 2")
    cfg = ip.deep_merge(CFG, {"tiers": {"implement": {"max_issues": 5}}})

    # 1. VALID: a complete issue passes and reaches the tier-2 work order with
    #    its criteria and evidence.
    good = handoff_candidate()
    doc = pc.build_handoff(nwo="bamr87/x", number=7, body=T1_BODY,
                           labels=good["labels"], sizes=SIZES, evidence=EVIDENCE,
                           built_at="2026-11-15T00:00:00Z")
    probs = pc.validate_handoff(doc, nwo="bamr87/x", number=7, sizes=SIZES, owner=OWNER)
    check("a complete handoff is valid", probs == [], str(probs))
    check("the handoff carries issue, owner repo, criteria, evidence and size",
          doc["issue"] == "bamr87/x#7" and doc["owner_repo"] == "bamr87/x"
          and len(doc["acceptance_criteria"]) == 3 and doc["size"] == "size:s"
          and (doc["evidence"] or {}).get("url") == EVIDENCE["url"], json.dumps(doc))
    kept, rejected = ip.gate_handoffs([good], cfg)
    check("the tier-2 gate keeps a valid issue", kept == [good] and rejected == [])
    t2 = ip.render_t2(kept, cfg, {"repos": 1, "open_issues": 1})
    check("the tier-2 work order lists the handoff's criteria and evidence",
          "1. `tools/dash triage` exits 0" in t2 and EVIDENCE["url"] in t2, t2)
    secret = handoff_candidate(9, nwo="bamr87/private-thing", private=True,
                               evidence=dict(EVIDENCE, key="bamr87/private-thing#9"))
    kept_private, _ = ip.gate_handoffs([secret], cfg)
    t2 = ip.render_t2(kept_private, cfg, {"repos": 1, "open_issues": 1})
    check("a private repo's criteria stay out of the (public) work order artifact",
          kept_private == [secret] and "tools/dash triage" not in t2 and "private" in t2, t2)

    # 2. INVALID — missing acceptance criteria.
    bare = handoff_candidate(8, body=NO_CRITERIA_BODY, evidence=None)
    kept, rejected = ip.gate_handoffs([bare, handoff_candidate()], cfg)
    reasons = (bare.get("_handoff") or {}).get("problems") or []
    check("an issue with no checkbox criteria is rejected",
          rejected == [bare] and len(kept) == 1, str(reasons))
    check("…with the reason", any("no acceptance criteria" in p for p in reasons), str(reasons))
    t2 = ip.render_t2(kept, cfg, {"repos": 1, "open_issues": 2}, rejected)
    head, _, tail = t2.partition("Left out by the handoff contract")
    check("…it is not in the work order, only in the left-out list",
          "bamr87/x#8 —" not in head and "bamr87/x#8: no acceptance criteria" in tail, t2)
    actions = pc.plan_block({"nwo": "bamr87/x", "number": 8, "problems": reasons},
                            ready=STATE["ready"], blocked=STATE["blocked"])
    check("…and tier 2 moves it to agent:blocked, off agent:ready, with the reason",
          [a["op"] for a in actions] == ["add_labels", "remove_label", "comment"]
          and actions[0]["labels"] == [STATE["blocked"]] and actions[1]["label"] == STATE["ready"]
          and "no acceptance criteria" in actions[2]["body"], str(actions))

    # 3. INVALID — wrong owner repo: the handoff tier 1 recorded is bound to
    #    another repo (copied, or the issue was transferred).
    foreign = dict(doc, issue="bamr87/other#7", owner_repo="bamr87/other")
    rec = {"doc": foreign, "error": None, "url": "u"}
    moved = handoff_candidate(recorded=rec)
    kept, rejected = ip.gate_handoffs([moved], cfg)
    reasons = moved["_handoff"]["problems"]
    check("a recorded handoff for another owner repo is rejected",
          rejected == [moved] and any("owner_repo is bamr87/other" in p for p in reasons),
          str(reasons))
    outside = dict(doc, owner_repo="someone-else/x")
    reasons = pc.validate_handoff(outside, nwo="bamr87/x", number=7, sizes=SIZES, owner=OWNER)
    check("an owner repo outside the hub's owner is rejected",
          any("outside bamr87/" in p for p in reasons), str(reasons))

    # The rest of the contract.
    check("a size outside the taxonomy, or none, is rejected",
          pc.validate_handoff(dict(doc, size=None), nwo="bamr87/x", number=7, sizes=SIZES,
                              owner=OWNER) != []
          and pc.validate_handoff(dict(doc, size="size:huge"), nwo="bamr87/x", number=7,
                                  sizes=SIZES, owner=OWNER) != [])
    check("evidence for another issue is rejected",
          any("bundle is for" in p for p in pc.validate_handoff(
              dict(doc, evidence={"key": "bamr87/x#9"}), nwo="bamr87/x", number=7,
              sizes=SIZES, owner=OWNER)))
    check("an issue with no evidence bundle may still pass (evidence is null)",
          pc.validate_handoff(dict(doc, evidence=None), nwo="bamr87/x", number=7,
                              sizes=SIZES, owner=OWNER) == [])
    check("a recorded handoff is checked for its binding only, not its stale content",
          pc.validate_handoff(dict(doc, acceptance_criteria=[]), nwo="bamr87/x", number=7,
                              sizes=SIZES, owner=OWNER, content=False) == [])
    unreadable = handoff_candidate(recorded={"doc": None, "error": "not valid JSON", "url": "u"})
    check("an unreadable recorded handoff is rejected",
          ip.gate_handoffs([unreadable], cfg)[1] == [unreadable])

    # Recording it on the issue, and reading it back.
    block = pc.render_handoff_block(doc)
    back, err = pc.parse_handoff(f"tier 1's comment\n\n{block}\n")
    check("a recorded handoff round-trips", back == doc and err is None, str(err))
    check("the block is fenced so a backtick run in a criterion cannot close it",
          "````json" in pc.render_handoff_block(dict(doc, acceptance_criteria=["a ``` b"])))
    t1_comment = comment(f'{ip.marker(1, "bamr87/x#7")}\n\nEvidence and analysis.', cid=11)
    plan = pc.plan_record(nwo="bamr87/x", number=7, body=T1_BODY, labels=good["labels"],
                          comments=[t1_comment], sizes=SIZES, owner=OWNER, built_at="t")
    check("tier 1's handoff is appended to its own marker comment",
          plan["action"]["op"] == "patch" and plan["action"]["comment_id"] == 11
          and plan["action"]["body"].startswith(t1_comment["body"])
          and pc.parse_handoff(plan["action"]["body"])[0]["issue"] == "bamr87/x#7")
    again = pc.plan_record(nwo="bamr87/x", number=7, body=T1_BODY, labels=good["labels"],
                           comments=[comment(plan["action"]["body"], cid=11)], sizes=SIZES,
                           owner=OWNER, built_at="t2")
    check("re-recording replaces the block in place (one handoff per issue)",
          again["action"]["body"].count("issue-pipeline-handoff key=") == 1
          and pc.parse_handoff(again["action"]["body"])[0]["built_at"] == "t2")
    huge = comment(ip.marker(1, "bamr87/x#7") + "x" * pc.MAX_COMMENT_CHARS, cid=12)
    plan = pc.plan_record(nwo="bamr87/x", number=7, body=T1_BODY, labels=good["labels"],
                          comments=[huge], sizes=SIZES, owner=OWNER)
    check("a tier-1 comment too long to grow gets the handoff in a comment of its own",
          plan["action"]["op"] == "create")
    stranger = comment(block.replace("bamr87/x#7", "bamr87/other#7"), assoc="NONE")
    check("a handoff block from a stranger is ignored",
          pc.recorded_handoff([stranger]) is None
          and pc.recorded_handoff([comment(block)])["doc"] == doc)

    # A stranger's evidence marker: anyone can comment on a public issue, and
    # one naming another issue would get this ready issue blocked.
    ours = comment('<!-- issue-evidence key="bamr87/x#7" at="2026-11-12T07:43:51Z" -->\nbundle',
                   cid=21, user_type="Bot", assoc="NONE")
    theirs = comment('<!-- issue-evidence key="bamr87/other#9" at="2026-11-15T00:00:00Z" -->',
                     cid=22, assoc="NONE")
    check("a stranger's evidence marker is ignored when the handoff is built",
          pc.evidence_from_comments([ours, theirs])["key"] == "bamr87/x#7"
          and pc.evidence_from_comments([theirs]) is None)
    plan = pc.plan_record(nwo="bamr87/x", number=7, body=T1_BODY, labels=good["labels"],
                          comments=[ours, theirs], sizes=SIZES, owner=OWNER, built_at="t")
    check("…so tier 1 records a valid handoff with its own bundle",
          plan["problems"] == [] and plan["handoff"]["evidence"]["key"] == "bamr87/x#7",
          str(plan["problems"]))
    then = dt.datetime(2026, 11, 12, 7, 43, 51, tzinfo=dt.timezone.utc)
    seen, ev, held = ip.comment_signals([dict(ours, created_at=then),
                                         dict(theirs, created_at=then),
                                         dict(comment(block, cid=23), created_at=then)], ttl=7)
    check("…and the tier-2 gate's comment scan ignores it too",
          ev is not None and ev["key"] == "bamr87/x#7" and ev["url"].endswith("-21")
          and [c["id"] for c in held] == [23], str(ev))
    _, ev, _ = ip.comment_signals([dict(theirs, created_at=then)], ttl=7)
    check("…so it can neither block the issue nor pass as its evidence", ev is None, str(ev))
    poisoned = handoff_candidate(evidence=ev)
    check("…and the issue stays in the tier-2 work order",
          ip.gate_handoffs([poisoned], cfg)[1] == [], str(poisoned.get("_handoff")))

    class FakeComment:
        def __init__(self, body, assoc, user_type):
            self.body, self.html_url, self.created_at = body, "https://c", then
            self._rawData = {"author_association": assoc, "user": {"type": user_type}}

    slim = ip.slim_comment(FakeComment("b", "NONE", "User"))
    check("enrich_candidates reads each comment's author from the listing (_rawData)",
          slim["author_association"] == "NONE" and slim["user_type"] == "User"
          and "comment_signals(comments" in _source_of(ip.enrich_candidates)
          and "slim_comment(com)" in _source_of(ip.enrich_candidates))

    report = ip.build_report([repo("bamr87/x")], {"intake": [], "implement": [], "complete": []},
                             CFG, {}, handoff=ip.handoff_summary(
                                 [dict(bare), dict(bare, private=True, key="bamr87/p#1")], 3))
    check("the snapshot reports the check, listing only public rejects",
          report["handoff"]["checked"] == 3 and len(report["handoff"]["rejected"]) == 1
          and report["handoff"]["rejected_private_omitted"] == 1, str(report["handoff"]))


def test_handoff_schema_file():
    """The JSON Schema and the stdlib validator must describe one contract."""
    print("\nhandoff + verdict schema files")
    here = Path(ip.__file__).resolve().parent
    hs = json.loads((here / "pipeline-handoff.schema.json").read_text())
    check("handoff schema: required fields are the validator's",
          hs["required"] == list(pc.HANDOFF_FIELDS), str(hs["required"]))
    check("handoff schema: properties are the validator's, no more",
          set(hs["properties"]) == set(pc.HANDOFF_FIELDS) | set(pc.HANDOFF_OPTIONAL)
          and hs["additionalProperties"] is False)
    check("handoff schema: the schema tag and size taxonomy agree",
          hs["properties"]["schema"]["const"] == pc.HANDOFF_SCHEMA == hs["title"]
          and hs["properties"]["size"]["enum"] == ip.DEFAULT_SIZES
          and hs["properties"]["size"]["enum"] == ip.load_config(ip.FLEET)["labels"]["sizes"])
    vs = json.loads((here / "pipeline-verdict.schema.json").read_text())
    item = vs["items"]
    check("verdict schema: required fields and statuses are the checker's",
          item["required"] == list(pc.VERDICT_FIELDS)
          and item["properties"]["status"]["enum"] == list(pc.VERDICT_STATUSES)
          and set(item["properties"]) == set(pc.VERDICT_FIELDS) | set(pc.VERDICT_OPTIONAL)
          and vs["title"] == pc.VERDICT_SCHEMA)


# --------------------------------------------------------------------------- #
# the tier-3 verdict contract (#537)
# --------------------------------------------------------------------------- #
ISSUE_REF = "bamr87/x#7"
CRITERIA = pc.parse_acceptance_criteria(T1_BODY)
GOOD_EVIDENCE = ["tools/test_fleet_triage.py::test_absent_snapshot",
                 "https://github.com/bamr87/x/actions/runs/123",
                 "docs/DAILY-ANALYSIS.md#L10-L20"]


def verdicts(statuses=("met", "met", "met"), evidence=GOOD_EVIDENCE, skip=()):
    return [{"issue": ISSUE_REF, "criterion_text": c, "status": s, "evidence": e}
            for i, (c, s, e) in enumerate(zip(CRITERIA, statuses, evidence)) if i not in skip]


def test_verdict_contract():
    print("\nverdict contract — tier 3 → agent:done")
    issues = {ISSUE_REF: T1_BODY}

    # The four cases the issue names.
    r = pc.check_verdicts(verdicts(), issues, default_nwo="bamr87/x")
    check("all criteria met with evidence passes", r["pass"] is True, json.dumps(r))
    r = pc.check_verdicts(verdicts(skip=(1,)), issues, default_nwo="bamr87/x")
    check("a criterion with no verdict fails",
          r["pass"] is False and any("no verdict for: A regression test" in p
                                     for p in r["issues"][0]["problems"]), json.dumps(r))
    r = pc.check_verdicts(verdicts(evidence=(GOOD_EVIDENCE[0], "", GOOD_EVIDENCE[2])),
                          issues, default_nwo="bamr87/x")
    check("met without evidence fails",
          r["pass"] is False
          and r["issues"][0]["criteria"][1]["verdict"] == "met-without-evidence", json.dumps(r))
    r = pc.check_verdicts([], {ISSUE_REF: NO_CRITERIA_BODY}, default_nwo="bamr87/x")
    check("an issue with no checkboxes reports unverifiable and does not pass",
          r["pass"] is False and r["issues"][0]["status"] == "unverifiable", json.dumps(r))

    # The rest of the contract.
    r = pc.check_verdicts(verdicts(statuses=("met", "unmet", "met")), issues,
                          default_nwo="bamr87/x")
    check("an unmet criterion fails", r["pass"] is False
          and any(p.startswith("unmet:") for p in r["issues"][0]["problems"]))
    r = pc.check_verdicts(verdicts(statuses=("met", "unverifiable", "met")), issues,
                          default_nwo="bamr87/x")
    check("an unverifiable criterion fails", r["pass"] is False)
    r = pc.check_verdicts(verdicts() + verdicts()[:1], issues, default_nwo="bamr87/x")
    check("two verdicts for one criterion fail", r["pass"] is False
          and r["issues"][0]["criteria"][0]["verdict"] == "duplicate")
    extra = verdicts() + [{"issue": "#7", "criterion_text": "something else", "status": "met",
                           "evidence": GOOD_EVIDENCE[1]}]
    r = pc.check_verdicts(extra, issues, default_nwo="bamr87/x")
    check("a verdict for a criterion the issue does not list fails", r["pass"] is False)
    stray = verdicts() + [{"issue": "bamr87/x#99", "criterion_text": "x", "status": "met",
                           "evidence": GOOD_EVIDENCE[1]}]
    check("a verdict for an issue the PR does not close fails",
          pc.check_verdicts(stray, issues, default_nwo="bamr87/x")["pass"] is False)
    check("no verdict block at all fails",
          pc.check_verdicts(None, issues, default_nwo="bamr87/x")["pass"] is False)
    check("a PR that closes no issue fails",
          pc.check_verdicts(verdicts(), {}, default_nwo="bamr87/x")["pass"] is False)
    loose = [dict(v, criterion_text=v["criterion_text"].upper().rstrip(".").replace("`", ""),
                  issue="#7") for v in verdicts()]
    check("criterion text and #N refs are matched leniently (case, code marks, period)",
          pc.check_verdicts(loose, issues, default_nwo="bamr87/x")["pass"] is True)
    bad_shape = verdicts()[:2] + [{"issue": ISSUE_REF, "criterion_text": CRITERIA[2],
                                   "status": "done", "evidence": GOOD_EVIDENCE[2]}]
    check("a status outside met/unmet/unverifiable fails",
          pc.check_verdicts(bad_shape, issues, default_nwo="bamr87/x")["pass"] is False)

    for ev in GOOD_EVIDENCE + ["tests/unit/test_x.py::TestA::test_b[case-1]",
                               "spec/models/user_spec.rb:42", "src/app.py#L7",
                               "templates/ai-runner/tests/contract.sh",
                               "src/__tests__/App.test.tsx", "pkg/store/cache_test.go",
                               "src/test/java/FooTest.java", "spec/x_spec.rb[1:2]",
                               "crate::tests::it_works", "test_module::test_name"]:
        check(f"evidence {ev!r} is accepted", pc.evidence_ok(ev))
    # A word with `test` or `spec` in it does not name a test (#537: `met`
    # without evidence fails), nor does a file that is not a test.
    for ev in ("", "  ", "I checked it by hand", "see the PR", "scripts/latest.py", None, 3,
               "test", "tests", "tested", "Tested", "manual-test", "not-tested",
               "unit-tests", "verified-by-tests", "specs", "manual.test", "contest.py",
               "docs/Testament.md", "Tested::Manually", "foo::bar"):
        check(f"evidence {ev!r} is refused", not pc.evidence_ok(ev))
    words = verdicts(evidence=("tested", "manual-test", GOOD_EVIDENCE[2]))
    r = pc.check_verdicts(words, issues, default_nwo="bamr87/x")
    check("`met` citing a word (`tested`, `manual-test`) instead of a test fails",
          r["pass"] is False and [c["verdict"] for c in r["issues"][0]["criteria"]]
          == ["met-without-evidence", "met-without-evidence", "met"], json.dumps(r))

    # Reading the block from the PR, and the template tier 3 fills in.
    first = "```pipeline-verdict\n[]\n```"
    second = "intro\n```pipeline-verdict\n" + json.dumps(verdicts()) + "\n```\n"
    got, err = pc.parse_verdicts(["PR body", first, second])
    check("the last pipeline-verdict block wins", got == verdicts() and err is None)
    got, err = pc.parse_verdicts(["```pipeline-verdict\n{not json\n```"])
    check("an unreadable block is reported, not ignored", got is None and "not valid JSON" in err)
    check("no block at all is (None, None)", pc.parse_verdicts(["nothing here"]) == (None, None))
    tpl = pc.render_verdict_template(issues)
    entries, _ = pc.parse_verdicts([tpl])
    check("the template lists every criterion verbatim and does not pass as is",
          [e["criterion_text"] for e in entries] == CRITERIA
          and pc.check_verdicts(entries, issues, default_nwo="bamr87/x")["pass"] is False)
    filled = [dict(e, status="met", evidence=ev) for e, ev in zip(entries, GOOD_EVIDENCE)]
    check("…and passes once every entry is met with evidence",
          pc.check_verdicts(filled, issues, default_nwo="bamr87/x")["pass"] is True)
    check("a PR body's Closes/Fixes/Resolves links are the issues judged",
          pc.linked_refs("Closes #7\nFixes bamr87/y#2. Resolves #7. Mentions #9", "bamr87/x")
          == ["bamr87/x#7", "bamr87/y#2"])


def test_verdict_backstop():
    print("\nverdict backstop — after tier 3")
    fail = pc.check_verdicts(verdicts(skip=(0,)), {ISSUE_REF: T1_BODY}, default_nwo="bamr87/x")
    ok = pc.check_verdicts(verdicts(), {ISSUE_REF: T1_BODY}, default_nwo="bamr87/x")
    target = {"nwo": "bamr87/x", "number": 4, "draft": True, "linked_issues": [7]}
    done = {ISSUE_REF: [STATE["in_pr"], STATE["done"]]}
    acts = pc.plan_backstop(target, pr_draft=False, issue_labels=done, result=fail,
                            done=STATE["done"], pr_ref="bamr87/x#4")
    check("a PR tier 3 marked ready on a failing verdict goes back to draft, "
          "agent:done comes off, and the PR says why",
          [a["op"] for a in acts] == ["pr_undo_ready", "remove_label", "comment"]
          and acts[1]["label"] == STATE["done"] and acts[1]["number"] == 7
          and pc.BACKSTOP_MARKER in acts[2]["body"] and "no verdict for" in acts[2]["body"],
          str(acts))
    check("a passing verdict is left alone",
          pc.plan_backstop(target, pr_draft=False, issue_labels=done, result=ok,
                           done=STATE["done"], pr_ref="r") == [])
    before = dict(target, draft=False)
    acts = pc.plan_backstop(before, pr_draft=False, issue_labels=done, result=fail,
                            done=STATE["done"], pr_ref="r")
    check("a PR that was already ready before the run keeps its state; only agent:done comes off",
          [a["op"] for a in acts] == ["remove_label", "comment"], str(acts))
    check("a PR tier 3 neither readied nor marked done is not touched",
          pc.plan_backstop(target, pr_draft=True, issue_labels={ISSUE_REF: [STATE["in_pr"]]},
                           result=fail, done=STATE["done"], pr_ref="r") == [])
    earlier = dict(before, done_at_scan=[ISSUE_REF])
    check("an agent:done an earlier run applied is not this run's claim, so it stays",
          pc.plan_backstop(earlier, pr_draft=False, issue_labels=done, result=fail,
                           done=STATE["done"], pr_ref="r") == [])

    # The scan records which linked issues were already done.
    r = repo("bamr87/x", issues=[issue(7, stage="done"), issue(8, stage="in-pr")],
             prs=[pr(4, linked=[7, 8])])
    got = ip.complete_targets([{**r["prs"][0], "nwo": "bamr87/x"}], [r])
    check("complete_targets carries the draft state and the issues done at the scan",
          got == [{"nwo": "bamr87/x", "number": 4, "draft": True, "linked_issues": [7, 8],
                   "done_at_scan": ["bamr87/x#7"]}], str(got))


def test_contract_github_io():
    """The `gh` half, with `gh` stubbed: what each write sends, and whose
    verdict block is read."""
    print("\ncontract writes and reads through gh (stubbed)")
    calls: list[tuple[list[str], str | None]] = []
    replies: dict[str, str] = {}

    def fake_gh(args, *, stdin=None):
        calls.append((list(args), stdin))
        for key, out in replies.items():
            if key in " ".join(args):
                return out
        if "labels/agent%3Aready" in " ".join(args):
            raise pc.GhError("gh api: Label does not exist (HTTP 404)")
        return ""

    real = pc.gh
    pc.gh = fake_gh
    try:
        for a in pc.plan_block({"nwo": "bamr87/x", "number": 8, "problems": ["p"]},
                               ready=STATE["ready"], blocked=STATE["blocked"]):
            pc.apply_action(a)
        sent = [(" ".join(a[:4]), json.loads(s) if s else None) for a, s in calls]
        check("block: POST the label, DELETE the old one (a 404 is fine), POST the comment",
              sent[0] == ("api -X POST repos/bamr87/x/issues/8/labels", {"labels": ["agent:blocked"]})
              and sent[1][0] == "api -X DELETE repos/bamr87/x/issues/8/labels/agent%3Aready"
              and sent[2][0] == "api -X POST repos/bamr87/x/issues/8/comments"
              and "Blocked by the tier-1" in sent[2][1]["body"], str(sent))
        calls.clear()
        pc.apply_action({"op": "pr_undo_ready", "nwo": "bamr87/x", "number": 4})
        check("backstop: the PR goes back to draft with `gh pr ready --undo`",
              calls[0][0] == ["pr", "ready", "4", "-R", "bamr87/x", "--undo"], str(calls))

        calls.clear()

        def failing_patch(args, *, stdin=None):
            calls.append((list(args), stdin))
            if "PATCH" in args:
                raise pc.GhError("gh api: Validation Failed (HTTP 422)")
            return ""
        pc.gh = failing_patch
        pc.apply_action({"op": "patch", "nwo": "bamr87/x", "comment_id": 11, "body": "b",
                         "fallback": {"op": "create", "nwo": "bamr87/x", "number": 7,
                                      "body": "block"}})
        check("a refused PATCH falls back to a comment of its own",
              [c[0][2] for c in calls] == ["PATCH", "POST"]
              and json.loads(calls[1][1]) == {"body": "block"}, str(calls))

        # Reads: only a trusted author's block counts.
        pc.gh = fake_gh
        calls.clear()
        honest = verdicts(statuses=("met", "unmet", "met"))
        forged = verdicts()  # all met, posted later by someone outside the repo
        replies.clear()
        replies.update({
            "repos/bamr87/x/pulls/4": json.dumps({
                "body": "Closes #7", "draft": True, "html_url": "u", "state": "open",
                "author_association": "OWNER", "user": {"type": "User"}}),
            "repos/bamr87/x/issues/4/comments": "\n".join(json.dumps(c) for c in (
                {"id": 1, "body": "```pipeline-verdict\n" + json.dumps(honest) + "\n```",
                 "author_association": "OWNER", "user_type": "User"},
                {"id": 2, "body": "```pipeline-verdict\n" + json.dumps(forged) + "\n```",
                 "author_association": "NONE", "user_type": "User"})),
            "repos/bamr87/x/issues/7": json.dumps({"body": T1_BODY,
                                                   "labels": [{"name": "agent:in-pr"}]}),
        })
        result, inp = pc.check_pr("bamr87/x", 4)
        check("the verdict check reads the trusted author's block, not a stranger's later one",
              result["pass"] is False and inp["verdicts"] == honest
              and list(inp["issues"]) == ["bamr87/x#7"], json.dumps(result)[:300])
    finally:
        pc.gh = real


def test_workflow_wiring():
    """The contract steps are only useful if the workflow runs them, in order."""
    print("\nissue-pipeline.yml wiring")
    path = ip.REPO_ROOT / ".github" / "workflows" / "issue-pipeline.yml"
    wf = yaml.safe_load(path.read_text())
    jobs = wf["jobs"]

    def steps(job):
        return jobs[job]["steps"]

    def index(job, needle):
        for i, s in enumerate(steps(job)):
            if needle in str(s.get("run", "")) or needle in str((s.get("with") or {}).get("prompt", "")):
                return i
        return -1

    def step_id(job, sid):
        return next((i for i, s in enumerate(steps(job)) if s.get("id") == sid), -1)

    outs = jobs["scan"]["outputs"]
    check("scan publishes the targets the contract steps read",
          all(k in outs for k in ("intake_targets", "complete_targets", "handoff_checked",
                                  "handoff_rejected")), str(sorted(outs)))
    rec = index("tier1", "issues handoff record")
    check("tier 1 records handoffs after the agent, for real (--apply)",
          rec > step_id("tier1", "enrich") and "--apply" in steps("tier1")[rec]["run"]
          and "intake_targets" in str(steps("tier1")[rec].get("env")))
    blk = index("tier2", "issues handoff block")
    check("tier 2 blocks the handoff rejects after the refresh and before implementing",
          step_id("tier2", "queue") < blk < step_id("tier2", "implement")
          and "--apply" in steps("tier2")[blk]["run"]
          and "handoff_rejects" in str(steps("tier2")[blk].get("env")))
    bs = index("tier3", "issues verdict backstop")
    check("tier 3's backstop runs after the agent, for real, on the scan's targets",
          bs > step_id("tier3", "complete") and "--apply" in steps("tier3")[bs]["run"]
          and "complete_targets" in str(steps("tier3")[bs].get("env"))
          and "!cancelled()" in str(steps("tier3")[bs].get("if")))
    prompt = str(steps("tier3")[step_id("tier3", "complete")]["with"]["prompt"])
    check("the tier-3 prompt emits the verdict block and runs the check before ready",
          "pipeline-verdict" in prompt and "issues verdict check" in prompt
          and prompt.index("issues verdict check") < prompt.index("gh pr ready"))
    for job in ("tier1", "tier3"):
        check(f"{job} sets up dash-gen before it calls tools/dash-gen",
              any("setup/dash-gen" in str(s.get("uses", "")) for s in steps(job)))
    header = path.read_text().split("\non:", 1)[0]
    check("the workflow header documents both contracts",
          pc.HANDOFF_SCHEMA in header and pc.VERDICT_SCHEMA in header)


class FakePaginatedList:
    """The part of PyGithub's PaginatedList that matters here.

    Reproduces the trap: slicing returns a lazy `_Slice` that indexes element 0
    before the first page is fetched, so an EMPTY result set raises IndexError
    rather than yielding nothing. Iterating it plainly is safe.
    """

    def __init__(self, items):
        self._items = list(items)

    def __iter__(self):
        return iter(self._items)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return FakePaginatedList(self._items)._slice_iter()
        return self._items[index]  # IndexError when empty — the real bug

    def _slice_iter(self):
        # _Slice.__iter__ optimistically indexes 0 on a not-yet-fetched list.
        yield self[0]


def test_pagination_bound():
    """first_n must survive an empty PaginatedList and still honour its bound."""
    check("slicing an empty PaginatedList is the trap we are avoiding",
          _raises_index_error(lambda: list(FakePaginatedList([])[:60])))
    check("first_n yields nothing for a repo with no open PRs",
          list(ip.first_n(FakePaginatedList([]), 60)) == [])
    check("first_n passes short result sets through untouched",
          list(ip.first_n(FakePaginatedList([1, 2, 3]), 60)) == [1, 2, 3])
    check("first_n stops at the bound",
          list(ip.first_n(FakePaginatedList(range(200)), 60)) == list(range(60)))
    check("collect_repo bounds its PR sweep with first_n, never a slice",
          "first_n(repo.get_pulls(" in _source_of(ip.collect_repo)
          and "get_pulls(state=\"open\", sort=\"updated\", direction=\"desc\")[:"
              not in _source_of(ip.collect_repo))


def _raises_index_error(fn) -> bool:
    try:
        fn()
    except IndexError:
        return True
    return False


def _source_of(fn) -> str:
    return inspect.getsource(fn)


def main() -> int:
    print("issue_pipeline fixture tests")
    test_pagination_bound()
    test_stages()
    test_classification()
    test_gaps()
    test_autonomy()
    test_queues()
    test_dependencies()
    test_tier3_queue()
    test_sprint_gate()
    test_sprint_run()
    test_sprint_workflow()
    test_markers_and_config()
    test_real_fleet_config()
    test_render()
    test_acceptance_parsing()
    test_handoff_contract()
    test_handoff_schema_file()
    test_verdict_contract()
    test_verdict_backstop()
    test_contract_github_io()
    test_workflow_wiring()
    print()
    if FAILURES:
        print(f"FAILED — {len(FAILURES)} check(s):")
        for f in FAILURES:
            print(f"  · {f}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
