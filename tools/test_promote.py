#!/usr/bin/env python3
"""
Tests for tools/promote.py and the `branches.stages` block of _data/fleet.yml (docs/BRANCHING.md
"Stages", ADR 0035, constitution § 12.9): the chain is one git and the constitution allow, a
pull request is told which base it belongs on, a promotion is a cut of the stage above and
nothing else, the batch is one a reviewer can read whole, and nothing is written while the model
is off.

Real git in a scratch repository (a bare `origin` and a clone), a fake `gh`. No network, no
pytest. Needs only PyYAML:

    python3 tools/test_promote.py
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import yaml

import branch_policy as bp
import promote

HUB = Path(__file__).resolve().parent.parent
FLEET = yaml.safe_load((HUB / "_data" / "fleet.yml").read_text(encoding="utf-8"))
POLICY = bp.policy_from(FLEET)
T0 = 1_780_000_000          # a fixed past instant: every scratch commit is dated from it
HOUR = 3600


def on(policy: bp.Policy = POLICY, **changes) -> bp.Policy:
    """The hub's policy with the stages in force (and any other change to the stages block)."""
    return replace(policy, stages=replace(policy.stages, enabled=True, **changes))


# --------------------------------------------------------------------------- #
# A scratch repository shaped like the hub's history
# --------------------------------------------------------------------------- #
class Scratch:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="promote-test-"))
        self.origin, self.root = self.tmp / "origin.git", self.tmp / "work"
        self.clock = T0
        self._run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], cwd=self.tmp)
        self._run(["git", "init", "-q", "-b", "main", str(self.root)], cwd=self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                     ("tag.gpgsign", "false"), ("core.hooksPath", "/dev/null")):
            self.git("config", k, v)
        self.git("remote", "add", "origin", str(self.origin))
        self.write({"README.md": "hub\n"})
        self.git("commit", "-q", "-m", "chore: seed")
        self.git("push", "-q", "-u", "origin", "main")
        for b in ("staging", "devl"):
            self.git("push", "-q", "origin", f"main:refs/heads/{b}")
        self.git("fetch", "-q", "origin")

    def _run(self, argv, cwd=None, when=None):
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        if when is not None:
            env.update(GIT_AUTHOR_DATE=f"{when} +0000", GIT_COMMITTER_DATE=f"{when} +0000")
        r = subprocess.run(argv, cwd=cwd or self.root, env=env, capture_output=True, text=True, check=False)
        assert r.returncode == 0, (argv, r.stderr)
        return r.stdout.strip()

    def git(self, *args, when=None):
        return self._run(["git", *args], when=when)

    def write(self, files: dict):
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.git("add", "-A")

    def tick(self, hours: float = 1) -> int:
        self.clock += int(hours * HOUR)
        return self.clock

    def pr(self, number: int, head: str, title: str, files: dict, base: str = "devl", body: str = "", when=None) -> str:
        """A pull request merged into `base` the way GitHub merges one: a merge commit."""
        when = self.tick() if when is None else when
        self.git("checkout", "-q", "-B", base, f"origin/{base}")
        self.git("checkout", "-q", "-b", head)
        self.write(files)
        self.git("commit", "-q", "-m", title, when=when)
        self.git("checkout", "-q", base)
        msg = f"Merge pull request #{number} from bamr87/{head}\n\n{title}" + (f"\n\n{body}" if body else "")
        self.git("merge", "-q", "--no-ff", "-m", msg, head, when=when)
        self.git("push", "-q", "origin", base)
        self.git("branch", "-q", "-D", head)
        return self.git("rev-parse", "HEAD")

    def push_direct(self, base: str, files: dict, subject: str) -> str:
        self.git("checkout", "-q", "-B", base, f"origin/{base}")
        self.write(files)
        self.git("commit", "-q", "-m", subject, when=self.tick())
        self.git("push", "-q", "origin", base)
        return self.git("rev-parse", "HEAD")

    def promote(self, number: int, to: str, above: str, cut: str | None = None, when=None) -> str:
        """A promotion pull request merged into `to`: head `promote/<to>/…`, a cut of `above`."""
        when = self.tick() if when is None else when
        cut = cut or self.git("rev-parse", f"origin/{above}")
        self.git("checkout", "-q", "-B", to, f"origin/{to}")
        self.git("merge", "-q", "--no-ff", "-m",
                 f"Merge pull request #{number} from bamr87/promote/{to}/cut-{cut[:9]}\n\nchore(promote): {above} into {to}",
                 cut, when=when)
        self.git("push", "-q", "origin", to)
        return self.git("rev-parse", "HEAD")

    def repo(self, runner=None) -> promote.Repo:
        return promote.Repo(self.root, "origin", runner or promote.run)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class FakeGh:
    """Real git, a scripted `gh`: `table` maps a substring of the gh command line to (rc, stdout)."""

    def __init__(self, table: dict | None = None):
        self.table, self.calls = table or {}, []

    def __call__(self, argv, cwd=None, stdin=None):
        if argv[0] != "gh":
            return promote.run(argv, cwd, stdin)
        line = " ".join(argv)
        self.calls.append(argv)
        for needle, (rc, out) in self.table.items():
            if needle in line:
                return subprocess.CompletedProcess(argv, rc, out if rc == 0 else "", "" if rc == 0 else out)
        return subprocess.CompletedProcess(argv, 1, "", "gh: not scripted")

    def made(self, *words) -> list[list[str]]:
        return [c for c in self.calls if all(w in c for w in words)]


def scratch(fn):
    """Run a test with a fresh scratch repository, removed afterwards."""
    def wrapper():
        s = Scratch()
        try:
            fn(s)
        finally:
            s.close()
    wrapper.__name__ = fn.__name__
    return wrapper


# --------------------------------------------------------------------------- #
# The policy
# --------------------------------------------------------------------------- #
def test_hub_declares_a_chain_that_is_off():
    st = POLICY.stages
    assert st is not None and st.enabled is False and st.enforce is False, "the model ships declared, not in force"
    assert st.branches == ("devl", "staging", "main") and [s.role for s in st.chain] == ["integrate", "verify", "release"]
    assert st.chain[-1].branch == POLICY.default and st.chain[-1].merges == "maintainer", "§ 4: a release is the maintainer's"
    assert [s.tag for s in st.chain] == ["dev", "rc", "release"]
    assert bp.classify("devl", POLICY)[0] == "stage" and bp.classify("staging", POLICY)[0] == "stage"
    assert bp.classify("promote/staging/v2.2.0-rc-abc", POLICY) == ("automation", "promote/")


def test_batch_cap_is_what_the_ai_review_reads():
    assert POLICY.stages.max_diff_bytes == FLEET["pr_ai_review"]["max_diff_bytes"], \
        "a batch larger than the review's diff cap cannot be read whole (§ 12.8)"


def test_declared_paths_exist():
    st = POLICY.stages
    assert set(st.direction_requires) <= set(st.direction_paths)
    for group in (st.interface_paths, st.second_read_paths, st.direction_paths):
        for p in group:
            assert (HUB / p).exists(), f"branches.stages names {p}, which is not in the repo"


def _refused(doc: dict, why: str):
    try:
        bp.policy_from(doc)
    except bp.PolicyError as e:
        assert why in str(e), (why, str(e))
    else:
        raise AssertionError(f"accepted a chain that should be refused: {why}")


def test_policy_refuses_a_chain_git_or_the_constitution_cannot_hold():
    def chain(doc):
        return doc["branches"]["stages"]["chain"]

    doc = copy.deepcopy(FLEET)
    chain(doc)[1]["branch"] = "test"                      # `test` and `test/x` share one path in git
    _refused(doc, "cannot exist beside branches under 'test/'")
    doc = copy.deepcopy(FLEET)
    chain(doc)[2]["merges"] = "agent"
    _refused(doc, "§ 4 gives releases to the maintainer")
    doc = copy.deepcopy(FLEET)
    chain(doc)[2]["branch"] = "prod"
    _refused(doc, "must be the default branch")
    doc = copy.deepcopy(FLEET)
    chain(doc).reverse()
    _refused(doc, "integrate, then verify")
    doc = copy.deepcopy(FLEET)
    chain(doc)[0]["branch"] = "dev/l"
    _refused(doc, "not a plain branch name")
    doc = copy.deepcopy(FLEET)
    doc["branches"]["stages"]["promotion"]["prefix"] = "cut/"
    _refused(doc, "must be declared under branches.automation")
    doc = copy.deepcopy(FLEET)
    chain(doc)[0]["ruleset"] = doc["branches"]["protection"]["ruleset"]
    _refused(doc, "names its own ruleset")
    doc = copy.deepcopy(FLEET)
    doc["branches"]["stages"]["second_read_paths"] = ["../x"]
    _refused(doc, "not a repo-relative path")
    two = copy.deepcopy(FLEET)
    del chain(two)[1]
    assert bp.policy_from(two).stages.branches == ("devl", "main"), "a two-stage chain is allowed"
    none = copy.deepcopy(FLEET)
    del none["branches"]["stages"]
    assert bp.policy_from(none).stages is None, "a repo that declares no stages keeps one trunk"


# --------------------------------------------------------------------------- #
# Lanes
# --------------------------------------------------------------------------- #
def test_lanes_are_inert_while_the_model_is_off():
    v = bp.lane(POLICY, "feat/x", "main")
    assert v["ok"] and v["lane"] == "trunk"


def test_lanes():
    p = on()
    loops = frozenset({"chore/fleet-pulse"})
    cases = [
        ("feat/x", "devl", None, (), "work", True),
        ("claude/eager-hawking", "devl", None, (), "work", True),
        ("agent/issue-14", "devl", None, (), "work", True),
        ("staging", "devl", None, (), "work", False),            # a stage flows down only by the merge down
        ("promote/sync/devl", "devl", None, (), "sync", True),
        ("promote/staging/v2.2.0-rc-abc1234", "staging", None, (), "promotion", True),
        ("feat/x", "staging", None, (), "work", False),
        ("devl", "staging", None, (), "work", False),            # a moving head is not a cut
        ("promote/sync/staging", "staging", None, (), "sync", True),
        ("promote/main/v2.2.0-abc1234", "main", None, (), "release", True),
        ("promote/staging/v2.2.0-rc-abc1234", "main", None, (), "promotion", False),   # a cut for another stage
        ("promote/main/v2.2.0-abc1234", "staging", None, (), "promotion", False),
        ("promote/sync/staging", "main", None, (), "promotion", False),
        ("promote/staging/x", "devl", None, (), "promotion", False),
        ("promote/main/", "main", None, (), "promotion", False),                         # a prefix is not a cut
        ("chore/jev-ratify", "main", None, (), "records", True),
        ("chore/fleet-pulse", "main", None, (), "records", True),     # a workflow's own `branch:`
        ("dependabot/pip/x", "main", None, (), "records", True),
        ("feat/x", "main", ["tools/x.py"], (), "work", False),
        ("feat/x", "main", None, (), "work", False),                  # files unknown: not provably direction
        ("docs/amend", "main", ["docs/constitution.md", "docs/amendments/proposed/x.md"], (), "direction", True),
        ("docs/amend", "main", ["docs/constitution.md", "tools/x.py"], (), "work", False),
        ("docs/amend", "main", ["docs/amendments/proposed/x.md", "AGENTS.md", "docs/changelog.d/x.md"], (), "direction", True),
        ("docs/notes", "main", ["docs/changelog.d/x.md", "_data/roadmap.d/x.yml"], (), "work", False),   # fragments alone
        ("docs/agents", "main", ["AGENTS.md"], (), "work", False),
        ("fix/outage", "main", ["tools/x.py"], ("hotfix",), "hotfix", True),
        ("feat/x", "release-2", None, (), "other", True),
    ]
    for head, base, files, labels, lane, ok in cases:
        v = bp.lane(p, head, base, files=files, labels=labels, loops=loops)
        assert (v["lane"], v["ok"]) == (lane, ok), (head, base, v)
        assert v["ok"] or v["fix"], v                       # a wrong base always names its fix
    # A fork can call its branch anything, so the name of a fork's head proves nothing.
    for head, base in (("promote/main/v9.9.9-abc", "main"), ("promote/staging/x", "staging"), ("chore/jev-ratify", "main"),
                       ("chore/fleet-pulse", "main"), ("promote/sync/staging", "staging")):
        v = bp.lane(p, head, base, loops=loops, fork=True)
        assert not v["ok"], (head, base, v)
    assert bp.lane(p, "feat/x", "devl", fork=True)["ok"], "a fork's work still lands on devl"
    assert bp.lane(p, "patch-1", "main", files=["docs/amendments/proposed/x.md"], fork=True)["lane"] == "direction"


def test_lane_command_warns_then_gates():
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = bp.cmd_lane(bp.parser().parse_args(["lane", "--head", "feat/x", "--base", "main", "--github"]), on())
    assert rc == 0 and "::warning" in buf.getvalue() and "--base devl" in buf.getvalue(), buf.getvalue()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = bp.cmd_lane(bp.parser().parse_args(["lane", "--head", "feat/x", "--base", "main", "--github"]), on(enforce=True))
    assert rc == 1 and "::error" in buf.getvalue(), buf.getvalue()


def test_stage_ruleset_targets_the_stage_branch():
    rs = bp.desired_ruleset(POLICY, checks=["drift"], approvals=0, strict=False, admin_bypass=True,
                            name="fleet-stage-devl", branch="devl")
    assert rs["name"] == "fleet-stage-devl" and rs["conditions"]["ref_name"]["include"] == ["refs/heads/devl"]
    pr = next(r for r in rs["rules"] if r["type"] == "pull_request")
    assert pr["parameters"]["allowed_merge_methods"] == ["merge"], "§ 12.2 holds on every stage"
    assert not any(r["type"] == "required_linear_history" for r in rs["rules"])
    default = bp.desired_ruleset(POLICY, checks=[], approvals=0, strict=False, admin_bypass=True)
    assert default["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"] and default["name"] == POLICY.ruleset


def test_protect_a_stage_branch_that_does_not_exist_is_refused():
    calls = []

    def gh(argv, stdin=None):
        path = argv[argv.index("-X") + 2].split("?")[0]
        calls.append((argv[argv.index("-X") + 1], path))
        table = {"repos/bamr87/app": {"default_branch": "main", "allow_merge_commit": True, "permissions": {"admin": True}},
                 "repos/bamr87/app/rulesets": []}
        if path in table:
            return subprocess.CompletedProcess(argv, 0, json.dumps(table[path]), "")
        return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")

    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = bp.main(["protect", "bamr87/app", "--stage", "devl"], runner=gh)
    assert rc == 1 and "devl does not exist" in buf.getvalue(), buf.getvalue()
    assert all(m == "GET" for m, _ in calls), "a plan only reads"
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
        assert bp.main(["protect", "bamr87/app", "--stage", "nope"], runner=gh) == 2
    assert "not a declared stage" in err.getvalue()


# --------------------------------------------------------------------------- #
# The batch
# --------------------------------------------------------------------------- #
@scratch
def test_plan_groups_what_the_stage_lacks(s: Scratch):
    s.pr(11, "feat/console-x", "feat(console): a page", {"tools/console/x.py": "x\n"})
    s.pr(12, "fix/drift", "fix: the drift gate", {"tools/check.sh": "y\n"})
    s.pr(13, "docs/adr-thing", "docs(adr): a decision", {"docs/adr/0099-thing.md": "# ADR\n", ".github/workflows/x.yml": "on: push\n"})
    s.pr(14, "claude/odd", "tidy things up", {"notes.txt": "z\n"})
    b = promote.plan_batch(s.repo(), on(), "staging", now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [11, 12, 13, 14] and b.cut == s.git("rev-parse", "origin/devl")
    assert [(e.type, e.scope) for e in b.entries[:3]] == [("feat", "console"), ("fix", ""), ("docs", "adr")]
    assert b.records["decisions"] == ["docs/adr/0099-thing.md"]
    assert b.second_read == {".github/workflows/": [13], "docs/adr/": [13]}, b.second_read
    assert [f["severity"] for f in b.findings] == ["warn"] and "#14" in b.findings[0]["text"], b.findings
    assert b.version["bump"] == "minor" and b.version["next"] == "v0.1.0" and not b.error()
    body = promote.body_of(b, on())
    for heading in ("### Features", "### Fixes", "### Documentation", "### Other", "### Records it carries",
                    "### Where the second read is owed"):
        assert heading in body, heading
    assert all(f"#{n} " in body for n in (11, 12, 13, 14))
    assert "Governed by: constitution § 12.9" in body
    m = promote.marker_of(body)
    assert m["to"] == "staging" and m["cut"] == b.cut and m["prs"] == "11,12,13,14" and m["digest"] == promote.digest_of(b)
    assert promote.CONVENTIONAL.match(promote.title_of(b, on())), "the promotion's own title is a Conventional Commit"
    assert promote.cut_branch(b, on()) == f"promote/staging/v0.1.0-rc-{b.cut[:9]}"


@scratch
def test_a_promotion_is_documented_when_its_description_is_its_batch(s: Scratch):
    import contextlib
    import io
    p = on()
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    first = s.git("rev-parse", "origin/devl")
    s.pr(2, "fix/b", "fix: b", {"b.txt": "b\n"})
    second = s.git("rev-parse", "origin/devl")
    body = promote.body_of(promote.plan_batch(s.repo(), p, "staging", cut=first), p)

    def check(head, text):
        path = s.tmp / "body.md"
        path.write_text(text, encoding="utf-8")
        args = promote.parser().parse_args(["check-body", "--to", "staging", "--head", head, "--body-file", str(path)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = promote.cmd_check_body(args, s.repo(), p)
        return rc, out.getvalue()

    assert check(first, body)[0] == 0
    assert check(first, "## Promotion\n\nsome words a person wrote\n" + body)[0] == 0, "words around the digest are welcome"
    rc, out = check(second, body)
    assert rc == 1 and "for another batch" in out and "it lists 1" in out and "carries 1,2" in out, out
    rc, out = check(first, "promote things")
    assert rc == 1 and "no promotion marker" in out and "--cut" in out, out
    # Records landing on the target afterwards do not make a description stale.
    s.push_direct("staging", {"_data/x.yml": "a: 1\n"}, "chore(data): refresh")
    assert check(first, body)[0] == 0


@scratch
def test_plan_cuts_a_batch_a_reviewer_can_read(s: Scratch):
    for n in range(1, 6):
        s.pr(n, f"fix/n{n}", f"fix: number {n}", {f"f{n}.txt": "x" * 200})
    small = on(max_prs=2)
    b = promote.plan_batch(s.repo(), small, "staging", now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [1, 2] and b.waiting == 3, (b.entries, b.waiting)
    one_pr_bytes = promote.plan_batch(s.repo(), on(max_prs=1), "staging", now=s.clock + HOUR).diff_bytes
    tight = on(max_diff_bytes=one_pr_bytes * 3 + 10)
    b = promote.plan_batch(s.repo(), tight, "staging", now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [1, 2, 3], "the diff cap ends the batch too"
    huge = on(max_diff_bytes=10)
    b = promote.plan_batch(s.repo(), huge, "staging", now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [1], "one pull request always fits, and says it is too large"
    assert any("past the" in f["text"] for f in b.findings)
    b = promote.plan_batch(s.repo(), small, "staging", now=s.clock + HOUR, unlimited=True)
    assert len(b.entries) == 5
    third = s.git("rev-parse", "origin/devl~2")
    b = promote.plan_batch(s.repo(), small, "staging", cut=third, now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [1, 2, 3], "--cut ends the batch where it is told"
    try:
        promote.plan_batch(s.repo(), small, "staging", cut=s.git("rev-parse", "origin/main"))
    except promote.PromoteError as e:
        assert "not on devl's first-parent line" in str(e)
    else:
        raise AssertionError("accepted a cut that is not on the stage above")


@scratch
def test_plan_flags_a_direct_push_and_a_stage_that_diverged(s: Scratch):
    s.pr(1, "fix/a", "fix: a", {"a.txt": "a\n"})
    s.push_direct("devl", {"b.txt": "b\n"}, "fix: pushed without a pull request")
    b = promote.plan_batch(s.repo(), on(), "staging", now=s.clock + HOUR)
    assert b.error() and any("pushed straight to devl" in f["text"] for f in b.findings), b.findings
    # Many direct pushes are named up to a few, then counted: a description stays readable.
    for n in range(7):
        s.push_direct("devl", {f"p{n}.txt": "p\n"}, f"fix: pushed {n}")
    b = promote.plan_batch(s.repo(), on(), "staging", now=s.clock + HOUR)
    named = [f for f in b.findings if "was pushed straight" in f["text"]]
    assert len(named) == promote.DIRECT_PUSHES_NAMED and any("and 3 more commit(s) pushed straight" in f["text"] for f in b.findings), b.findings
    s.git("push", "-q", "--force", "origin", f"{b.entries[0].sha}:refs/heads/devl")   # the scratch repo only: drop them again
    s.git("fetch", "-q", "origin")
    s.push_direct("devl", {"b.txt": "b\n"}, "fix: pushed without a pull request")
    # Records land on a stage all day: what it holds and the cut lacks is named, and only a conflict is an error.
    s.push_direct("staging", {"c.txt": "c\n"}, "chore: only on staging")
    b = promote.plan_batch(s.repo(), on(), "staging", now=s.clock + HOUR)
    info = [f for f in b.findings if f["severity"] == "info"]
    assert len(info) == 1 and "staging holds 1 commit(s) this cut lacks" in info[0]["text"], b.findings
    s.push_direct("staging", {"a.txt": "a different a\n"}, "chore: the same file as #1")
    b = promote.plan_batch(s.repo(), on(), "staging", now=s.clock + HOUR)
    assert any(f["severity"] == "error" and "conflicts with 2 commit(s)" in f["text"] and "sync" in f["fix"]
               for f in b.findings), b.findings


@scratch
def test_release_waits_for_the_soak_and_lists_the_work(s: Scratch):
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    s.pr(2, "fix/b", "fix: b", {"b.txt": "b\n"})
    landed = s.tick()
    s.promote(50, "staging", "devl", when=landed)
    p = on()
    b = promote.plan_batch(s.repo(), p, "main", now=landed + 2 * HOUR)
    assert b.cut is None and b.soaking == 1 and "24h" in b.note, (b.note, b.soaking)
    assert b.next_eligible == landed + 24 * HOUR
    b = promote.plan_batch(s.repo(), p, "main", now=landed + 25 * HOUR)
    assert [e.number for e in b.entries] == [1, 2] and [e.number for e in b.promotions] == [50]
    assert {e.via for e in b.entries} == {"nested"}, "the work arrived inside the promotion"
    assert promote.title_of(b, p) == "chore(release): v0.1.0 (2 pull requests)"
    assert promote.cut_branch(b, p) == f"promote/main/v0.1.0-{b.cut[:9]}"
    body = promote.body_of(b, p)
    assert "the maintainer's merge is the release" in body and "### Promotions it carries" in body and "#50" in body


@scratch
def test_a_merge_down_taken_by_pull_request_is_not_work(s: Scratch):
    p = on()
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    s.pr(9, "promote/sync/devl", "chore(promote): merge staging down into devl", {"_data/x.yml": "a: 1\n"})
    b = promote.plan_batch(s.repo(), p, "staging", now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [1] and not b.promotions and not b.error(), (b.entries, b.promotions, b.findings)
    assert promote.version_of(s.repo(), p)["why"].count("#9") == 0
    # A release that outgrew one review says who read it, and is not asked to be split.
    landed = s.tick()
    s.promote(50, "staging", "devl", when=landed)
    b = promote.plan_batch(s.repo(), on(max_diff_bytes=10), "main", now=landed + 30 * HOUR)
    assert [f["severity"] for f in b.findings] == ["info"] and "1 promotion(s), each read as a batch" in b.findings[0]["text"], b.findings


@scratch
def test_nothing_to_promote(s: Scratch):
    b = promote.plan_batch(s.repo(), on(), "staging")
    assert b.cut is None and b.note == "staging holds everything devl does" and not b.entries
    try:
        promote.plan_batch(s.repo(), on(), "devl")
    except promote.PromoteError as e:
        assert "not a stage that takes a promotion" in str(e)
    else:
        raise AssertionError("planned a promotion into the first stage")


@scratch
def test_enrich_reads_each_pull_request_and_never_guesses(s: Scratch):
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    s.pr(2, "fix/b", "fix: b", {"b.txt": "b\n"})
    s.pr(3, "fix/c", "fix: c", {"c.txt": "c\n"})
    b = promote.plan_batch(s.repo(), on(), "staging", now=s.clock + HOUR)
    gh = FakeGh({
        "pulls/1": (0, json.dumps({"title": "feat: a (renamed)", "user": {"login": "bamr87"}, "labels": [{"name": "feature"}],
                                   "body": "Closes #40 and fixes #41.\n\nGoverned by: FR12, amendment 0043\n"})),
        "pulls/2": (0, json.dumps({"title": "fix: b", "user": {"login": "bamr87"}, "labels": [], "body": "no trace"})),
        "pulls/3": (1, "HTTP 502"),
    })
    notes = promote.enrich(b, "bamr87/bamr87", gh)
    one, two, three = b.entries
    assert one.title == "feat: a (renamed)" and one.closes == [40, 41] and one.governed == "FR12, amendment 0043"
    assert two.enriched and not two.governed and any("#2 names no `Governed by:`" in f["text"] for f in b.findings)
    assert not three.enriched and notes == ["#3 could not be read from GitHub (HTTP 502)"], notes
    assert not any("#3" in f["text"] for f in b.findings), "an unread pull request is reported, not judged"
    line = promote.body_of(b, on(), notes)
    assert "closes #40, #41" in line and "governed by FR12" in line and "could not be read" in line


# --------------------------------------------------------------------------- #
# The version
# --------------------------------------------------------------------------- #
@scratch
def test_version_follows_the_work_since_the_last_release(s: Scratch):
    s.git("tag", "v2.1.0", "origin/main")
    p = on()
    s.pr(1, "fix/a", "fix: a", {"a.txt": "a\n"})
    v = promote.version_of(s.repo(), p)
    assert (v["last"], v["bump"], v["next"]) == ("v2.1.0", "patch", "v2.1.1"), v
    assert v["tags"] == {"devl": "v2.1.1-dev.1", "staging": None, "main": "v2.1.1"}, v["tags"]
    s.pr(2, "feat/b", "feat(console): b", {"b.txt": "b\n"})
    v = promote.version_of(s.repo(), p)
    assert (v["bump"], v["next"], v["tags"]["devl"]) == ("minor", "v2.2.0", "v2.2.0-dev.2"), v
    s.pr(3, "refactor/c", "refactor(console)!: drop the old page", {"tools/console/c.py": "c\n"})
    assert promote.version_of(s.repo(), p)["next"] == "v2.2.0", "a breaking change outside the interface is a minor"
    s.pr(4, "feat/d", "feat(ci)!: standard-ci drops an input", {".github/workflows/standard-ci.yml": "on: workflow_call\n"})
    v = promote.version_of(s.repo(), p)
    assert (v["bump"], v["next"]) == ("major", "v3.0.0") and "#4" in v["why"], v
    # A batch's version counts everything since the release, not only the batch.
    s.promote(60, "staging", "devl")
    s.pr(5, "fix/e", "fix: e", {"e.txt": "e\n"})
    b = promote.plan_batch(s.repo(), p, "staging", now=s.clock + HOUR)
    assert [e.number for e in b.entries] == [5] and b.version["next"] == "v3.0.0", b.version


@scratch
def test_tag_names_the_stage_tip_and_never_moves_a_tag(s: Scratch):
    import contextlib
    import io
    s.git("tag", "v2.1.0", "origin/main")
    s.git("push", "-q", "origin", "v2.1.0")
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    live, off = on(), POLICY

    def tag(policy, *argv):
        buf, err = io.StringIO(), io.StringIO()
        args = promote.parser().parse_args(["tag", *argv])
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = promote.cmd_tag(args, s.repo(), policy)
        return rc, buf.getvalue() + err.getvalue()

    rc, out = tag(off, "--stage", "devl", "--apply")
    assert rc == promote.EXIT_NOT_YET and "not in force" in out, out
    assert "v2.2.0-dev.1" not in s.git("ls-remote", "--tags", "origin"), "nothing is written while the model is off"
    rc, out = tag(live, "--stage", "devl")
    assert rc == 0 and "v2.2.0-dev.1" in out and "dry run" in out
    rc, out = tag(live, "--stage", "devl", "--apply")
    assert rc == 0 and "refs/tags/v2.2.0-dev.1" in s.git("ls-remote", "--tags", "origin"), out
    rc, out = tag(live, "--stage", "devl", "--apply")
    assert rc == 0 and "already exists" in out
    # A merge down moves a stage without bringing work: no tag for it.
    s.push_direct("main", {"_data/w.yml": "w: 0\n"}, "chore(data): a record")
    promote.sync_apply(s.repo(), live, "o/r", "push")
    s.git("fetch", "-q", "origin")
    rc, out = tag(live, "--stage", "devl", "--apply")
    assert rc == 0 and "is a merge down" in out, out
    # main moved by a record (a data push), not by a release: no tag.
    s.push_direct("main", {"_data/x.yml": "a: 1\n"}, "chore(data): refresh")
    rc, out = tag(live, "--stage", "main", "--apply")
    assert rc == 0 and "records only" in out, out
    # A release merge is tagged with the version of what it brought in, even after records landed on top of it.
    s.promote(70, "staging", "devl")
    release = s.promote(71, "main", "staging")
    s.push_direct("main", {"_data/y.yml": "b: 2\n"}, "chore(data): refresh again")
    rc, out = tag(live, "--stage", "main", "--apply")
    assert rc == 0 and "the floating major is the maintainer's to move" in out and "git tag -fa v2 " in out, out
    s.git("fetch", "-q", "--tags", "origin")
    assert s.git("rev-parse", "v2.2.0^{commit}") == release, "the tag is on the release merge, not on the record after it"
    rc, out = tag(live, "--stage", "main", "--apply")
    assert rc == 0 and "holds no release past v2.2.0" in out, out


# --------------------------------------------------------------------------- #
# The guard
# --------------------------------------------------------------------------- #
@scratch
def test_guard_holds_a_promotion_to_a_cut_of_the_stage_above(s: Scratch):
    p = on()
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    cut = s.git("rev-parse", "origin/devl")
    code, why = promote.guard(s.repo(), p, "staging", cut, now=s.clock + HOUR)
    assert code == 0 and "an agent may merge it under § 12" in why[0], why
    # A commit devl does not hold is not a cut of devl.
    s.git("checkout", "-q", "-B", "rogue", cut)
    s.write({"extra.txt": "x\n"})
    s.git("commit", "-q", "-m", "fix: slipped in", when=s.tick())
    code, why = promote.guard(s.repo(), p, "staging", "rogue", now=s.clock + HOUR)
    assert code == promote.EXIT_REFUSE and "a promotion is a cut of devl and nothing else" in why[0], why
    # A stage that took a record of its own still merges; one that conflicts is merged down first.
    s.push_direct("staging", {"only.txt": "s\n"}, "chore: only on staging")
    assert promote.guard(s.repo(), p, "staging", cut, now=s.clock + HOUR)[0] == 0
    s.push_direct("staging", {"a.txt": "another a\n"}, "chore: the same file")
    code, why = promote.guard(s.repo(), p, "staging", cut, now=s.clock + HOUR)
    assert code == promote.EXIT_REFUSE and "merge down" in why[0], why
    assert promote.guard(s.repo(), p, "devl", cut)[0] == promote.EXIT_REFUSE, "the first stage takes no promotion"
    assert promote.guard(s.repo(), p, "staging", "origin/staging")[0] == promote.EXIT_REFUSE, "nothing to promote"


@scratch
def test_guard_reads_the_soak_the_checks_and_the_holds(s: Scratch):
    p = on()
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    landed = s.tick()
    cut = s.promote(50, "staging", "devl", when=landed)
    code, why = promote.guard(s.repo(), p, "main", cut, now=landed + 3 * HOUR)
    assert code == promote.EXIT_NOT_YET and "3h of the 24h soak" in why[0], why
    later = landed + 30 * HOUR

    def runs(*rows):
        return json.dumps({"check_runs": [{"id": i, "name": n, "status": st, "conclusion": c} for i, (n, st, c) in enumerate(rows)]})

    green = runs(("drift", "completed", "success"), ("tests", "completed", "skipped"))
    pr_doc = lambda labels, sha=cut: json.dumps({"labels": [{"name": x} for x in labels], "head": {"sha": sha}})  # noqa: E731
    gh = FakeGh({"check-runs": (0, green), "pulls/9": (0, pr_doc(["promotion", "needs-amr"]))})
    code, why = promote.guard(s.repo(gh), p, "main", cut, slug="o/r", pr=9, now=later, runner=gh)
    assert code == 0 and "the maintainer merges it" in why[0], why   # needs-amr is the release's own gate, not a hold
    gh = FakeGh({"check-runs": (0, green), "pulls/9": (0, pr_doc(["agent:hold"]))})
    code, why = promote.guard(s.repo(gh), p, "main", cut, slug="o/r", pr=9, now=later, runner=gh)
    assert code == promote.EXIT_NOT_YET and "agent:hold" in why[0]
    gh = FakeGh({"check-runs": (0, runs(("drift", "completed", "failure"))), "pulls/9": (0, pr_doc([]))})
    code, why = promote.guard(s.repo(gh), p, "main", cut, slug="o/r", pr=9, now=later, runner=gh)
    assert code == promote.EXIT_REFUSE and "failed on" in why[0]
    gh = FakeGh({"check-runs": (0, runs(("drift", "in_progress", None)))})
    assert promote.guard(s.repo(gh), p, "main", cut, slug="o/r", now=later, runner=gh)[0] == promote.EXIT_NOT_YET
    gh = FakeGh({"check-runs": (0, runs())})
    code, why = promote.guard(s.repo(gh), p, "main", cut, slug="o/r", now=later, runner=gh)
    assert code == promote.EXIT_NOT_YET and "no check has reported" in why[0]
    gh = FakeGh({"check-runs": (1, "HTTP 500")})
    assert promote.guard(s.repo(gh), p, "main", cut, slug="o/r", now=later, runner=gh)[0] == promote.EXIT_NOT_YET
    gh = FakeGh({"check-runs": (0, green), "pulls/9": (0, pr_doc([], sha="f" * 40))})
    code, why = promote.guard(s.repo(gh), p, "main", cut, slug="o/r", pr=9, now=later, runner=gh)
    assert code == promote.EXIT_REFUSE and "head is" in why[0]
    # A rerun's newer result replaces the older one of the same name.
    rerun = json.dumps({"check_runs": [{"id": 1, "name": "drift", "status": "completed", "conclusion": "failure"},
                                       {"id": 2, "name": "drift", "status": "completed", "conclusion": "success"}]})
    gh = FakeGh({"check-runs": (0, rerun)})
    assert promote.guard(s.repo(gh), p, "main", cut, slug="o/r", now=later, runner=gh)[0] == 0


# --------------------------------------------------------------------------- #
# The merge down
# --------------------------------------------------------------------------- #
@scratch
def test_sync_plans_then_merges_each_stage_down(s: Scratch):
    p = on()
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    s.push_direct("main", {"_data/x.yml": "a: 1\n"}, "chore(data): refresh")
    rows = promote.sync_plan(s.repo(), p)
    assert [(r["from"], r["into"], r["missing"], r["conflicts"]) for r in rows] == \
        [("main", "staging", 1, False), ("staging", "devl", 0, None)], rows
    before = s.git("rev-parse", "origin/devl")
    done = promote.sync_apply(s.repo(), p, "o/r", "push")
    assert len(done) == 2 and all("by push" in d for d in done), done
    s.git("fetch", "-q", "origin")
    for b in ("staging", "devl"):
        assert s.git("show", f"origin/{b}:_data/x.yml") == "a: 1"
    assert all(r["missing"] == 0 for r in promote.sync_plan(s.repo(), p)), "main ⊆ staging ⊆ devl afterwards"
    tip = promote.Repo(s.root).show(s.git("rev-parse", "origin/devl"))
    assert promote.is_sync(tip) and tip["parents"][0] == before, "a merge commit on top of devl, never a rewrite"
    # The merge down is not work: the next batch is still just #1, with no finding about it.
    b = promote.plan_batch(s.repo(), p, "staging")
    assert [e.number for e in b.entries] == [1] and not b.findings, b.findings
    assert b.cut == s.git("rev-parse", "origin/devl"), "the cut takes the merge down with it"


@scratch
def test_sync_by_pull_request_and_on_conflict(s: Scratch):
    p = on()
    s.push_direct("main", {"shared.txt": "from main\n"}, "chore(data): refresh")
    gh = FakeGh({"pr list": (0, "[]"), "pr create": (0, "https://github.com/o/r/pull/7")})
    done = promote.sync_apply(s.repo(gh), p, "o/r", "pr", gh)
    assert "refs/heads/promote/sync/staging" in s.git("ls-remote", "--heads", "origin"), done
    assert s.git("rev-parse", "origin/staging") != s.git("rev-parse", "origin/main"), "the pr route pushes no stage branch"
    create = gh.made("pr", "create")
    assert len(create) == 1 and create[0][create[0].index("--base") + 1] == "staging"
    assert create[0][create[0].index("--head") + 1] == "promote/sync/staging" and "promotion" in create[0]
    assert bp.lane(p, "promote/sync/staging", "staging")["lane"] == "sync"
    # A conflict: the push route falls back to the pull request instead of forcing anything.
    s.push_direct("devl", {"shared.txt": "from devl\n"}, "fix: same file")   # devl diverges on the same path
    s.git("push", "-q", "origin", "origin/main:refs/heads/staging")           # staging now holds main
    s.git("fetch", "-q", "origin")
    rows = promote.sync_plan(s.repo(), p)
    assert rows[1]["into"] == "devl" and rows[1]["conflicts"] is True, rows
    devl = s.git("rev-parse", "origin/devl")
    gh = FakeGh({"pr list": (0, "[]"), "pr create": (0, "https://github.com/o/r/pull/8")})
    promote.sync_apply(s.repo(gh), p, "o/r", "push", gh)
    s.git("fetch", "-q", "origin")
    assert s.git("rev-parse", "origin/devl") == devl, "a conflicting merge down is never pushed"
    assert any(c[c.index("--base") + 1] == "devl" for c in gh.made("pr", "create"))
    # An open pull request for the merge down is reused, not duplicated.
    gh = FakeGh({"pr list": (0, json.dumps([{"number": 8}])), "pr create": (0, "x")})
    done = promote.sync_apply(s.repo(gh), p, "o/r", "pr", gh)
    assert not gh.made("pr", "create") and any("#8 carries the merge down" in d for d in done), done


@scratch
def test_writes_are_refused_while_off_and_a_push_from_an_agent(s: Scratch):
    import contextlib
    import io
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    s.push_direct("main", {"_data/x.yml": "a: 1\n"}, "chore(data): refresh")
    heads = s.git("ls-remote", "origin")
    gh = FakeGh()

    def call(policy, argv, env=None):
        args = promote.parser().parse_args(argv)
        old = {k: os.environ.get(k) for k in (env or {})}
        os.environ.update(env or {})
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                fn = {"sync": promote.cmd_sync, "open": promote.cmd_open}[args.cmd]
                rc = fn(args, s.repo(gh), policy, "o/r", gh)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        return rc, out.getvalue()

    for argv in (["sync", "--apply"], ["sync", "--apply", "--via", "push"], ["open", "--to", "staging", "--apply"]):
        rc, out = call(POLICY, argv)
        assert rc == promote.EXIT_NOT_YET and "not in force" in out, (argv, out)
    rc, out = call(on(), ["sync", "--apply", "--via", "push"], env={"CLAUDECODE": "1"})
    assert rc == promote.EXIT_NOT_YET and "never pushes to a stage branch" in out, out
    rc, out = call(on(), ["open", "--to", "staging"])
    assert rc == 0 and "dry run" in out
    assert s.git("ls-remote", "origin") == heads and not gh.calls, "no refusal and no dry run wrote anything"


# --------------------------------------------------------------------------- #
# Opening the promotion
# --------------------------------------------------------------------------- #
@scratch
def test_open_cuts_one_branch_and_one_pull_request(s: Scratch):
    import contextlib
    import io
    p = on()
    s.pr(1, "feat/a", "feat: a", {"a.txt": "a\n"})
    cut = s.git("rev-parse", "origin/devl")

    def open_(gh, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = promote.cmd_open(promote.parser().parse_args(["open", *argv]), s.repo(gh), p, "o/r", gh)
        return rc, out.getvalue()

    gh = FakeGh({"pr list": (0, "[]"), "pr create": (0, "https://github.com/o/r/pull/20")})
    rc, out = open_(gh, "--to", "staging", "--apply")
    assert rc == 0 and "opened https://github.com/o/r/pull/20" in out, out
    branch = f"promote/staging/v0.1.0-rc-{cut[:9]}"
    assert f"{cut}\trefs/heads/{branch}" in s.git("ls-remote", "--heads", "origin"), "the head is the cut itself"
    create = gh.made("pr", "create")[0]
    assert create[create.index("--base") + 1] == "staging" and create[create.index("--head") + 1] == branch
    assert "promotion" in create and "needs-amr" not in create, "a promotion into staging is not the maintainer's"
    assert bp.lane(p, branch, "staging")["lane"] == "promotion"
    s.git("fetch", "-q", "origin")
    assert promote.guard(s.repo(), p, "staging", f"origin/{branch}", now=s.clock + HOUR)[0] == 0
    # One batch is reviewed at a time.
    s.pr(2, "fix/b", "fix: b", {"b.txt": "b\n"})
    gh = FakeGh({"pr list": (0, json.dumps([{"number": 20, "headRefName": branch}]))})
    rc, out = open_(gh, "--to", "staging", "--apply")
    assert rc == 0 and "#20" in out and not gh.made("pr", "create")
    # A release carries the maintainer's gate.
    s.promote(20, "staging", "devl", cut=cut, when=s.clock - 30 * HOUR)
    gh = FakeGh({"pr list": (0, "[]"), "pr create": (0, "https://github.com/o/r/pull/21")})
    rc, out = open_(gh, "--to", "main", "--apply")
    create = gh.made("pr", "create")[0]
    assert rc == 0 and "needs-amr" in create and create[create.index("--base") + 1] == "main", out
    assert create[create.index("--title") + 1].startswith("chore(release): v0.1.0")
    # `--to all` walks every stage that takes a promotion, release side first, and nothing is cut twice.
    gh = FakeGh({"pr list": (0, json.dumps([{"number": 21, "headRefName": "promote/main/v0.1.0-x"},
                                             {"number": 20, "headRefName": "promote/staging/v0.1.0-rc-x"}]))})
    rc, out = open_(gh, "--to", "all", "--apply")
    assert rc == 0 and out.index("chore(release)") < out.index("chore(promote)") and not gh.made("pr", "create"), out
    # A batch with an error finding is not opened.
    s.push_direct("devl", {"z.txt": "z\n"}, "fix: pushed")
    gh = FakeGh({"pr list": (0, "[]")})
    rc, out = open_(gh, "--to", "staging", "--cut", s.git("rev-parse", "origin/devl"), "--apply")
    assert rc == 1 and "pushed straight to devl" in out and not gh.made("pr", "create")


# --------------------------------------------------------------------------- #
# Readiness, and the files that must agree with the policy
# --------------------------------------------------------------------------- #
@scratch
def test_readiness_names_what_is_missing(s: Scratch):
    s.git("push", "-q", "origin", "main:refs/heads/staging-old")       # harmless: not under staging/
    s.git("push", "-q", "origin", "--delete", "staging")
    s.git("push", "-q", "origin", "main:refs/heads/staging/leftover")  # git could not create `staging` beside this
    items = promote.readiness(s.repo(), POLICY, root=HUB)
    text = {i["text"]: i for i in items}
    assert text["the stage branch devl exists on origin"]["ok"] is True
    assert text["the stage branch staging exists on origin"]["ok"] is False
    blocked = next(i for i in items if i["text"].startswith("no branch sits under staging/"))
    assert blocked["ok"] is False and "staging/leftover" in blocked["fix"]
    assert next(i for i in items if "enabled is true" in i["text"])["ok"] is False


def test_workflows_name_the_declared_stage_branches():
    """A workflow's `on:` filter is a literal GitHub reads, so it cannot follow the policy by itself."""
    st = POLICY.stages
    promote_wf = yaml.safe_load((HUB / ".github" / "workflows" / "promote.yml").read_text(encoding="utf-8"))
    gate_wf = yaml.safe_load((HUB / ".github" / "workflows" / "stage-gate.yml").read_text(encoding="utf-8"))
    assert sorted(promote_wf[True]["push"]["branches"]) == sorted(st.branches), "promote.yml tags and merges down on every stage"
    assert sorted(gate_wf[True]["pull_request"]["branches"]) == sorted(st.branches), "stage-gate.yml guards every stage"
    cron = promote_wf[True]["schedule"][0]["cron"]
    assert cron == FLEET["schedule"]["promote"], "the cron is declared in _data/fleet.yml schedule.promote"
    text = (HUB / ".github" / "workflows" / "promote.yml").read_text(encoding="utf-8")
    assert "vars.PROMOTE_ENABLED == 'true'" in text, "a new loop starts off (§ 17)"
    assert not re.search(r"gh pr merge|--admin|push --force|push -f\b", text), "promote.yml never merges or forces"
    gate = (HUB / ".github" / "workflows" / "stage-gate.yml").read_text(encoding="utf-8")
    assert set(gate_wf[True]) == {"pull_request"} and "secrets." not in gate, \
        "the gate judges a pull request it does not trust: one trigger, a read-only token, no secret"
    for job in gate_wf["jobs"].values():
        checkout = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))
        assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}", \
            "the gate runs the released tool, never the pull request's copy of it"
        assert "vars.PROMOTE_ENABLED == 'true'" in job["if"]
    # The prefix a job filters on is the policy's.
    prefix = st.prefix
    assert f"startsWith(github.head_ref, '{prefix}')" in gate_wf["jobs"]["batch"]["if"]
    assert f"!startsWith(github.head_ref, '{st.sync_branch('')}')" in gate_wf["jobs"]["batch"]["if"]
    assert f"contains(github.event.head_commit.message, '/{prefix}')" in promote_wf["jobs"]["tag"]["if"]


def test_the_work_base_follows_the_switch_in_both_readers():
    """tools/branch_policy.py and tools/jev/common.py (which imports no hub tool) answer alike."""
    sys.path.insert(0, str(HUB))
    from tools.jev import common, ratify
    for enabled in (False, True):
        doc = copy.deepcopy(FLEET)
        doc["branches"]["stages"]["enabled"] = enabled
        root = Path(tempfile.mkdtemp(prefix="work-base-"))
        (root / "_data").mkdir()
        (root / "_data" / "fleet.yml").write_text(yaml.safe_dump(doc), encoding="utf-8")
        want = POLICY.stages.branches[0] if enabled else POLICY.default
        assert bp.work_base_of(root) == common.work_base(root) == want
    empty = Path(tempfile.mkdtemp(prefix="work-base-"))
    assert bp.work_base_of(empty) == common.work_base(empty) == "main"
    assert ratify.PROMOTION_PREFIX == POLICY.stages.prefix


def test_no_stage_branch_is_hard_coded_in_the_tools():
    """The names live in the policy; the tools read them."""
    for rel in ("tools/promote.py", "tools/branch_policy.py"):
        code = (HUB / rel).read_text(encoding="utf-8")
        body = code.split('"""', 2)[2]          # the module docstring may name them as examples
        for name in POLICY.stages.branches[:-1]:
            assert not re.search(rf'["\']{name}["\']', body), f"{rel} hard-codes the stage branch {name!r}"


def _capture(fn) -> str:
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn()
    return buf.getvalue()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    started = time.time()
    for t in tests:
        try:
            _capture(t)
            print(f"ok   {t.__name__}")
        except AssertionError as e:  # noqa: PERF203
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERR  {t.__name__}: {type(e).__name__}: {e}")
    print(f"{len(tests) - failed}/{len(tests)} passed in {time.time() - started:.1f}s")
    raise SystemExit(1 if failed else 0)
