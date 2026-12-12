#!/usr/bin/env python3
"""Staged promotion: move work from the integration branch to the release branch one stage at a
time, as batches a reviewer can read whole (docs/BRANCHING.md "Stages", ADR 0029, § 12.9).

    python3 tools/promote.py status                         where each stage stands, and what waits
    python3 tools/promote.py plan [--to BRANCH]             the next batch: the cut, its pull requests grouped,
                                                            the records it carries, the findings, the PR body
    python3 tools/promote.py version                        the version the next release carries; each stage's tag
    python3 tools/promote.py sync [--apply --via push|pr]   the merge down: what each stage lacks of the one after it
    python3 tools/promote.py guard --to BRANCH --head REF   may this cut merge now: 0 go, 3 not yet, 4 refuse
    python3 tools/promote.py open --to BRANCH [--apply]     cut the batch and open its promotion pull request
    python3 tools/promote.py check-body --to B --head REF   does a promotion's description name what it carries
    python3 tools/promote.py tag --stage BRANCH [--apply]   tag a stage's tip (dev, rc or release)
    python3 tools/promote.py ready                          what stands between this repo and turning stages on

The chain is `_data/fleet.yml` `branches.stages`, read through tools/branch_policy.py. Everything here
reads the remote-tracking refs (`origin/<branch>`), so fetch first (`--fetch` does). Without `--apply` nothing is
written, and with `stages.enabled: false` `--apply` is refused: the model is declared, not in force.

It never merges a pull request, never force-pushes, never moves an existing tag and never touches a
ruleset. `open --apply` pushes one new `promote/<to>/…` branch and opens one pull request; `tag
--apply` pushes one new tag; `sync --apply` merges a later stage down into an earlier one, by a push
where the caller may make one and otherwise by a pull request from `promote/sync/<branch>`.
Exit codes: 0 done or go, 1 an error finding or a refused write, 2 usage or a read failure,
3 not yet, 4 refuse (guard).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

import branch_policy as bp
from fleetcore import settings

ROOT = Path(__file__).resolve().parent.parent
EXIT_NOT_YET, EXIT_REFUSE = 3, 4
DIRECT_PUSHES_NAMED = 5      # a finding each for the first few direct pushes, then one line for the rest
PR_MERGE = re.compile(r"^Merge pull request #(\d+) from ([^\s/]+)/(\S+)")
CONVENTIONAL = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?: (?P<subject>.+)$")
SEMVER_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", re.IGNORECASE)
GOVERNED = re.compile(r"^\s*Governed by:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
MARKER = re.compile(r"<!-- fleet:promotion (.*?) -->")
# The digest's sections, in order; a type not listed here falls under "Other".
GROUPS = (("feat", "Features"), ("fix", "Fixes"), ("perf", "Performance"), ("refactor", "Refactors"),
          ("docs", "Documentation"), ("test", "Tests"), ("ci", "CI and build"), ("build", "CI and build"),
          ("style", "Style"), ("chore", "Chores"))
RECORDS = (("amendments", re.compile(r"^docs/amendments/(?:proposed/)?(?!README|SCHEMA|0000-)[^/]+\.md$")),
           ("decisions", re.compile(r"^docs/adr/\d{4}-[^/]+\.md$")),
           ("features", re.compile(r"^docs/features/features\.d/(?!README|SCHEMA)[^/]+\.ya?ml$")),
           ("changelog", re.compile(r"^docs/changelog\.d/(?!README|SCHEMA)[^/]+\.md$")),
           ("roadmap", re.compile(r"^_data/roadmap\.d/(?!README|SCHEMA)[^/]+\.ya?ml$")))


class PromoteError(RuntimeError):
    """A read that failed or a state the tool will not act on."""


Runner = Callable[..., subprocess.CompletedProcess]


def run(argv: list[str], cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=180, check=False)


# --------------------------------------------------------------------------- #
# git, read through the remote-tracking refs
# --------------------------------------------------------------------------- #
class Repo:
    def __init__(self, root: Path = ROOT, remote: str = "origin", runner: Runner = run):
        self.root, self.remote, self.runner = root, remote, runner

    def git(self, *args: str, check: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess:
        # submodule.recurse is on in the hub's config; nothing here should walk into a submodule.
        r = self.runner(["git", "-c", "submodule.recurse=false", *args], cwd or self.root)
        if check and r.returncode != 0:
            raise PromoteError(f"git {' '.join(args[:3])}…: {(r.stderr or r.stdout).strip()[:300]}")
        return r

    def ref(self, branch: str) -> str:
        return f"refs/remotes/{self.remote}/{branch}"

    def sha(self, rev: str) -> str | None:
        r = self.git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False)
        return r.stdout.strip() or None

    def tip(self, branch: str) -> str | None:
        return self.sha(self.ref(branch))

    def is_ancestor(self, a: str, b: str) -> bool:
        return self.git("merge-base", "--is-ancestor", a, b, check=False).returncode == 0

    def count(self, spec: str, first_parent: bool = False) -> int:
        args = ["rev-list", "--count"] + (["--first-parent"] if first_parent else []) + [spec]
        return int(self.git(*args).stdout.strip() or 0)

    def mainline(self, base: str, tip: str) -> list[str]:
        """The commits on `tip`'s first-parent line that `base` does not hold, oldest first."""
        return self.git("rev-list", "--first-parent", "--reverse", f"{base}..{tip}").stdout.split()

    def merges(self, base: str, tip: str) -> list[str]:
        return self.git("rev-list", "--merges", "--reverse", f"{base}..{tip}").stdout.split()

    def show(self, sha: str) -> dict:
        out = self.git("show", "-s", "--format=%H%x00%P%x00%ct%x00%an%x00%B", sha).stdout
        full, parents, when, author, message = (out.split("\x00", 4) + [""] * 5)[:5]
        lines = message.strip().splitlines()
        return {"sha": full, "parents": parents.split(), "time": int(when or 0), "author": author,
                "subject": lines[0] if lines else "", "body": "\n".join(lines[1:]).strip()}

    def changed(self, a: str, b: str, three_dot: bool = False) -> list[str]:
        spec = [f"{a}...{b}"] if three_dot else [a, b]
        return [p for p in self.git("diff", "--name-only", "--no-renames", *spec).stdout.splitlines() if p]

    def diff_bytes(self, a: str, b: str, three_dot: bool = False) -> int:
        spec = [f"{a}...{b}"] if three_dot else [a, b]
        return len(self.git("diff", "--no-ext-diff", "--no-color", *spec).stdout.encode("utf-8", "replace"))

    def release_tags(self, branch_tip: str) -> list[tuple[tuple[int, int, int], str]]:
        out = self.git("tag", "--merged", branch_tip, "--list", "v[0-9]*").stdout.split()
        return sorted((tuple(int(x) for x in m.groups()), t) for t in out if (m := SEMVER_TAG.match(t)))

    def conflicts(self, ours: str, theirs: str) -> bool | None:
        """Would merging `theirs` into `ours` conflict? None when this git cannot say (before 2.38)."""
        r = self.git("merge-tree", "--write-tree", "--no-messages", ours, theirs, check=False)
        return {0: False, 1: True}.get(r.returncode)


# --------------------------------------------------------------------------- #
# The batch
# --------------------------------------------------------------------------- #
@dataclass
class Entry:
    """One pull request a promotion carries."""
    number: int
    sha: str                 # its merge commit
    head: str                # the branch it was merged from
    title: str
    time: int
    via: str = "mainline"    # mainline: merged into the stage above; nested: arrived inside another merge
    type: str = ""
    scope: str = ""
    breaking: bool = False
    paths: list[str] = field(default_factory=list)
    bytes: int = 0
    labels: list[str] = field(default_factory=list)
    author: str = ""
    closes: list[int] = field(default_factory=list)
    governed: str = ""
    enriched: bool = False


def entry_from(repo: Repo, sha: str, via: str) -> Entry | None:
    c = repo.show(sha)
    m = PR_MERGE.match(c["subject"])
    if not m or len(c["parents"]) < 2:
        return None
    title = next((ln.strip() for ln in c["body"].splitlines() if ln.strip()), c["subject"])
    e = Entry(number=int(m.group(1)), sha=c["sha"], head=m.group(3), title=title, time=c["time"], via=via)
    cc = CONVENTIONAL.match(title)
    if cc:
        e.type, e.scope = cc.group("type"), cc.group("scope") or ""
        e.breaking = bool(cc.group("bang")) or "BREAKING CHANGE" in c["body"]
    return e


def is_sync(commit: dict) -> bool:
    return len(commit["parents"]) >= 2 and "Promote-Sync:" in commit["body"]


@dataclass
class Batch:
    to: str                       # the stage branch promoted into
    above: str                    # the stage it is cut from
    base: str | None              # `to`'s tip
    cut: str | None = None        # the commit on `above` the batch ends at
    entries: list[Entry] = field(default_factory=list)
    promotions: list[Entry] = field(default_factory=list)   # promotion PRs a release carries
    waiting: int = 0              # pull requests on `above` past the cut
    soaking: int = 0              # ... of which not old enough yet
    next_eligible: int = 0        # when the first soaking one becomes eligible (epoch)
    diff_bytes: int = 0
    records: dict = field(default_factory=dict)
    second_read: dict = field(default_factory=dict)
    findings: list[dict] = field(default_factory=list)
    version: dict = field(default_factory=dict)
    note: str = ""

    def error(self) -> bool:
        return any(f["severity"] == "error" for f in self.findings)

    def add(self, severity: str, text: str, fix: str = "") -> None:
        self.findings.append({"severity": severity, "text": text, "fix": fix})


def _is_promotion(e: Entry, st: bp.Stages) -> bool:
    return e.head.startswith(st.prefix)


def plan_batch(repo: Repo, policy: bp.Policy, to: str, *, cut: str | None = None, now: int | None = None,
               unlimited: bool = False) -> Batch:
    """The next promotion into `to`: the furthest cut of the stage above that has soaked and that a
    reviewer can read whole (max_prs, max_diff_bytes), and everything a reader needs to judge it."""
    st = policy.stages
    stage, above = st.stage(to), st.above(to)
    if stage is None or above is None:
        raise PromoteError(f"{to!r} is not a stage that takes a promotion (chain: {' → '.join(st.branches)})")
    now = int(time.time()) if now is None else now
    b = Batch(to=to, above=above.branch, base=repo.tip(to))
    src = repo.tip(above.branch)
    if b.base is None or src is None:
        missing = [n for n, s in ((to, b.base), (above.branch, src)) if s is None]
        b.note = f"{', '.join(missing)} does not exist on {repo.remote}: the maintainer creates the stage branches (docs/BRANCHING.md)"
        return b
    line = [repo.show(s) for s in repo.mainline(b.base, src)]
    soak = stage.soak_hours * 3600
    chosen: list[dict] = []
    prs = spent = 0
    stopped = ""
    for c in line:
        e = entry_from(repo, c["sha"], "mainline")
        if cut is None and c["time"] > now - soak:
            stopped = "soak"
            break
        if e is not None and not _is_promotion(e, st) and cut is None and not unlimited:
            cost = repo.diff_bytes(c["parents"][0], c["sha"])
            if prs and (prs + 1 > st.max_prs or spent + cost > st.max_diff_bytes):
                stopped = "caps"
                break
            prs, spent = prs + 1, spent + cost
        chosen.append(c)
        if cut is not None and c["sha"] == repo.sha(cut):
            break
    else:
        if cut is not None and not any(c["sha"] == repo.sha(cut) for c in chosen):
            raise PromoteError(f"--cut {cut} is not on {above.branch}'s first-parent line past {to}")
    rest = line[len(chosen):]
    rest_prs = [c for c in rest if PR_MERGE.match(c["subject"])]
    b.waiting = len(rest_prs)
    if stopped == "soak":
        b.soaking = len(rest_prs)
        b.next_eligible = rest[0]["time"] + soak if rest else 0
    if not chosen:
        b.note = (f"nothing on {above.branch} has been there {stage.soak_hours}h yet" if stopped == "soak"
                  else f"{to} holds everything {above.branch} does")
        return b
    b.cut = chosen[-1]["sha"]
    # Every pull request the cut carries that `to` lacks, mainline or not.
    on_line = {c["sha"] for c in chosen}
    for sha in repo.merges(b.base, b.cut):
        e = entry_from(repo, sha, "mainline" if sha in on_line else "nested")
        if e is None or e.head.startswith(st.sync_branch("")):
            continue                      # not a pull request, or the merge down taken by pull request
        (b.promotions if _is_promotion(e, st) else b.entries).append(e)
    for e in b.entries:
        parent = repo.show(e.sha)["parents"][0]
        e.paths = repo.changed(parent, e.sha)
        e.bytes = repo.diff_bytes(parent, e.sha)
    b.diff_bytes = repo.diff_bytes(b.base, b.cut, three_dot=True)
    touched = repo.changed(b.base, b.cut, three_dot=True)
    b.records = {name: sorted(p for p in touched if rx.match(p)) for name, rx in RECORDS}
    for root in st.second_read_paths:
        owners = sorted(e.number for e in b.entries if any(bp._under(p, (root,)) for p in e.paths))
        if owners:
            b.second_read[root] = owners
    # Findings a reader should not have to discover.
    pushed = [c for c in chosen if len(c["parents"]) < 2]
    for c in pushed[:DIRECT_PUSHES_NAMED]:
        b.add("error", f"{c['sha'][:9]} was pushed straight to {above.branch}, not merged by pull request: {c['subject'][:80]}",
              "§ 12.9: revert it there and land it as a pull request, or have the maintainer accept it by name")
    if len(pushed) > DIRECT_PUSHES_NAMED:
        b.add("error", f"and {len(pushed) - DIRECT_PUSHES_NAMED} more commit(s) pushed straight to {above.branch}",
              f"git log --first-parent --no-merges {b.base[:9]}..{b.cut[:9]}")
    for c in chosen:
        if len(c["parents"]) < 2:
            continue
        if not PR_MERGE.match(c["subject"]) and not is_sync(c):
            b.add("warn", f"{c['sha'][:9]} is a merge on {above.branch} that is neither a pull request nor the merge down: {c['subject'][:80]}")
    ahead = repo.count(f"{b.cut}..{b.base}")
    if ahead:
        # Records and direction land on the release branch all day, so a stage is rarely an ancestor of
        # the cut. What matters is that the two merge cleanly: the gate tests that merge, and it is what lands.
        clash = repo.conflicts(b.base, b.cut)
        if clash:
            b.add("error", f"the cut conflicts with {ahead} commit(s) {to} holds and it lacks",
                  "tools/dash promote sync   # the merge down, then plan again")
        else:
            b.add("info", f"{to} holds {ahead} commit(s) this cut lacks (records, direction or a merge down not yet taken); "
                  "the gate tests the merge of the two" + ("" if clash is False else ", and this git cannot say whether it is clean"))
    for e in b.entries:
        if not e.type:
            b.add("warn", f"#{e.number} has no Conventional Commit title, so it falls under Other and cannot set the version: {e.title[:80]}")
    if b.diff_bytes > st.max_diff_bytes and not unlimited:
        if b.promotions:
            b.add("info", f"{b.diff_bytes:,} bytes of diff, past the {st.max_diff_bytes:,} one review reads whole: it carries "
                  f"{len(b.promotions)} promotion(s), each read as a batch on its way into {above.branch}")
        else:
            b.add("warn", f"the batch is {b.diff_bytes:,} bytes of diff, past the {st.max_diff_bytes:,} one review reads whole; "
                  "the first pull request alone is that large", "review it by hand, or split the next change")
    b.version = version_of(repo, policy, cut=b.cut)
    return b


def enrich(batch: Batch, repo_slug: str, runner: Runner = run) -> list[str]:
    """Labels, author, closing issues and the `Governed by:` line of each pull request, from GitHub.
    A read that fails leaves that entry as git knew it and is reported, never guessed."""
    notes = []
    for e in batch.entries:
        r = runner(["gh", "api", f"repos/{repo_slug}/pulls/{e.number}"])
        if r.returncode != 0:
            notes.append(f"#{e.number} could not be read from GitHub ({(r.stderr or '').strip()[:80] or 'error'})")
            continue
        pr = json.loads(r.stdout or "{}")
        body = pr.get("body") or ""
        e.title = pr.get("title") or e.title
        e.labels = [x.get("name", "") for x in pr.get("labels") or []]
        e.author = (pr.get("user") or {}).get("login") or ""
        e.closes = sorted({int(n) for n in CLOSES.findall(body)})
        m = GOVERNED.search(body)
        e.governed = m.group(1)[:200] if m else ""
        e.enriched = True
    for e in batch.entries:
        if e.enriched and not e.governed and "trace-exempt" not in e.labels:
            batch.add("warn", f"#{e.number} names no `Governed by:` requirement or amendment (§ 28.4)")
    return notes


# --------------------------------------------------------------------------- #
# The version
# --------------------------------------------------------------------------- #
def work_since(repo: Repo, st: bp.Stages, base: str | None, head: str) -> list[Entry]:
    """Every work pull request merged between `base` and `head`; a breaking one carries its paths."""
    out = []
    for sha in repo.merges(base, head) if base else []:
        e = entry_from(repo, sha, "mainline")
        if e is not None and not e.head.startswith(st.prefix):
            if e.breaking:
                e.paths = repo.changed(repo.show(sha)["parents"][0], sha)
            out.append(e)
    return out


def bump_of(last: tuple[int, int, int], entries: list[Entry], st: bp.Stages) -> tuple[str, str, str]:
    """(bump, why, next version). A breaking change is a major only when it touches the versioned
    public interface (docs/WORKFLOW-VERSIONING.md); anywhere else it is a minor, like a feature."""
    feats = [e.number for e in entries if e.type == "feat"]
    breaking = [e for e in entries if e.breaking]
    majors = [e.number for e in breaking if any(bp._under(p, st.interface_paths) for p in e.paths)]
    bump, why = "patch", "fixes and upkeep only"
    if majors:
        bump, why = "major", f"a breaking change touches the public interface: {', '.join(f'#{n}' for n in majors)}"
    elif feats or breaking:
        nums = sorted(set(feats) | {e.number for e in breaking})
        bump, why = "minor", f"features: {', '.join(f'#{n}' for n in nums[:8])}" + ("…" if len(nums) > 8 else "")
    major, minor, patch = last
    nxt = {"major": (major + 1, 0, 0), "minor": (major, minor + 1, 0), "patch": (major, minor, patch + 1)}[bump]
    return bump, why, "v%d.%d.%d" % nxt


def version_of(repo: Repo, policy: bp.Policy, *, cut: str | None = None) -> dict:
    """The last release, the bump everything merged since it implies (up to `cut`, else the first
    stage's tip), and each stage's tag for its own tip."""
    st = policy.stages
    rel_tip = repo.tip(st.chain[-1].branch)
    tags = repo.release_tags(rel_tip) if rel_tip else []
    last = tags[-1] if tags else ((0, 0, 0), "")
    since = last[1] or None
    head = cut or repo.tip(st.chain[0].branch) or rel_tip
    entries = work_since(repo, st, since or rel_tip, head) if head else []
    bump, why, name = bump_of(last[0], entries, st)
    out = {"last": last[1] or "none", "bump": bump, "why": why, "next": name, "tags": {}}
    for s in st.chain:
        tip = repo.tip(s.branch)
        if tip is None:
            continue
        n = repo.count(f"{since}..{tip}" if since else tip, first_parent=True)
        out["tags"][s.branch] = name if s.tag == "release" else (f"{name}-{s.tag}.{n}" if n else None)
    return out


# --------------------------------------------------------------------------- #
# The promotion pull request: title, body, marker
# --------------------------------------------------------------------------- #
def cut_branch(batch: Batch, policy: bp.Policy) -> str:
    tag = batch.version.get("tags", {}).get(batch.to) or batch.version.get("next", "cut")
    if policy.stages.stage(batch.to).tag != "release":
        # The stage's own number belongs to its tip after the merge; name the cut by the version it carries.
        tag = f"{batch.version.get('next', 'cut')}-{policy.stages.stage(batch.to).tag}"
    return f"{policy.stages.cut_prefix(batch.to)}{tag}-{(batch.cut or '')[:9]}"


def title_of(batch: Batch, policy: bp.Policy) -> str:
    n = len(batch.entries)
    if policy.stages.stage(batch.to).tag == "release":
        return f"chore(release): {batch.version['next']} ({n} pull request{'s' if n != 1 else ''})"
    return f"chore(promote): {batch.above} into {batch.to}, {batch.version['next']} ({n} pull request{'s' if n != 1 else ''})"


def digest_of(batch: Batch) -> str:
    # Not the target's tip: records land on it all day, and they change nothing the batch carries.
    core = {"to": batch.to, "cut": batch.cut, "prs": sorted(e.number for e in batch.entries)}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


def _line(e: Entry) -> str:
    bits = [f"- #{e.number} {e.title}"]
    if e.author:
        bits.append(f"(@{e.author})")
    tail = []
    if e.closes:
        tail.append("closes " + ", ".join(f"#{n}" for n in e.closes))
    if e.governed:
        tail.append(f"governed by {e.governed}")
    if e.via == "nested":
        tail.append("arrived inside another merge")
    return " ".join(bits) + (" · " + "; ".join(tail) if tail else "")


def body_of(batch: Batch, policy: bp.Policy, notes: list[str] | None = None) -> str:
    st, stage = policy.stages, policy.stages.stage(batch.to)
    release = stage.tag == "release"
    v = batch.version
    out = [f"## {'Release' if release else 'Promotion'}: `{batch.above}` into `{batch.to}`", ""]
    out.append(f"{len(batch.entries)} pull request(s), cut at `{(batch.cut or '')[:9]}` of `{batch.above}`, "
               f"{batch.diff_bytes:,} bytes of diff against `{batch.to}`. The next release is **{v['next']}** "
               f"({v['bump']} from {v['last']}: {v['why']}).")
    out += ["", "Governed by: constitution § 12.9 (amendment `staged-promotion`), ADR 0029", ""]
    if release:
        out += ["This is a release, so it is gated: the maintainer's merge is the release (constitution § 4, § 12.9). "
                f"It is cut from a commit `{batch.above}` has held for at least {stage.soak_hours}h.", ""]
    else:
        out += [f"Every pull-request check runs on this head, on the batch as one tree, and the stage gate holds it to a cut of "
                f"`{batch.above}`. The review of this pull request is the second read (§ 12.8) for everything it carries: "
                "read the whole diff at this commit.", ""]
    by_type: dict[str, list[Entry]] = {}
    for e in batch.entries:
        by_type.setdefault(e.type, []).append(e)
    breaking = [e for e in batch.entries if e.breaking]
    if breaking:
        out += ["### Breaking changes", ""] + [_line(e) for e in breaking] + [""]
    seen: set[str] = set()
    for typ, heading in GROUPS:
        group = [e for t, _h in GROUPS if _h == heading and t not in seen for e in by_type.get(t, [])]
        seen.update(t for t, _h in GROUPS if _h == heading)
        if group:
            out += [f"### {heading}", ""] + [_line(e) for e in sorted(group, key=lambda e: (e.scope, e.number))] + [""]
    known = {t for t, _h in GROUPS}
    other = [e for e in batch.entries if e.type not in known]
    if other:
        out += ["### Other", ""] + [_line(e) for e in other] + [""]
    if batch.promotions:
        out += ["### Promotions it carries", "",
                ", ".join(f"#{e.number}" for e in batch.promotions), ""]
    if any(batch.records.values()):
        out += ["### Records it carries", ""]
        labels = {"amendments": "Amendments", "decisions": "Decision records", "features": "Feature entries",
                  "changelog": "Changelog entries", "roadmap": "Roadmap entries"}
        for name, paths in batch.records.items():
            if paths:
                out.append(f"- {labels[name]}: " + ", ".join(f"`{p}`" for p in paths))
        out.append("")
    if batch.second_read:
        out += ["### Where the second read is owed (§ 12.8)", ""]
        out += [f"- `{root}`: " + ", ".join(f"#{n}" for n in nums) for root, nums in batch.second_read.items()]
        out.append("")
    if batch.findings or notes:
        out += ["### Findings", ""]
        out += [f"- **{f['severity']}**: {f['text']}" + (f" Fix: `{f['fix']}`" if f["fix"] else "") for f in batch.findings]
        out += [f"- note: {n}" for n in notes or []]
        out.append("")
    out += ["### Before it merges", "",
            f"- [ ] every check on this head is green (`tools/dash promote guard --to {batch.to} --head <sha> --pr <n> --online`)",
            "- [ ] the review of the whole batch is recorded here, with no open finding",
            f"- [ ] no pull request it carries is held ({', '.join(st.hold_labels)})"]
    if release:
        out.append("- [ ] the maintainer merges it; the release tag and the merge down follow")
    marker = (f"<!-- fleet:promotion to={batch.to} above={batch.above} base={batch.base} cut={batch.cut} "
              f"prs={','.join(str(e.number) for e in sorted(batch.entries, key=lambda e: e.number))} "
              f"digest={digest_of(batch)} -->")
    return "\n".join(out + ["", marker]) + "\n"


def marker_of(body: str) -> dict:
    m = MARKER.search(body or "")
    return dict(kv.split("=", 1) for kv in m.group(1).split() if "=" in kv) if m else {}


# --------------------------------------------------------------------------- #
# The merge down
# --------------------------------------------------------------------------- #
def sync_plan(repo: Repo, policy: bp.Policy) -> list[dict]:
    """For each stage but the last: what it lacks of the stage after it. Listed release-side first,
    because the merge down cascades: main into staging, then staging into devl."""
    st, out = policy.stages, []
    for i in range(len(st.chain) - 1, 0, -1):
        lower, upper = st.chain[i].branch, st.chain[i - 1].branch   # lower is closer to release
        lo, up = repo.tip(lower), repo.tip(upper)
        row = {"from": lower, "into": upper, "missing": 0, "conflicts": None, "note": ""}
        if lo is None or up is None:
            row["note"] = f"{lower if lo is None else upper} does not exist on {repo.remote}"
        else:
            row["missing"] = repo.count(f"{up}..{lo}")
            if row["missing"]:
                row["conflicts"] = repo.conflicts(up, lo)
        out.append(row)
    return out


def sync_message(lower: str, upper: str) -> str:
    return f"Merge {lower} into {upper}\n\nThe merge down (constitution § 12.9): {upper} lacks nothing {lower} holds.\n\nPromote-Sync: {lower} -> {upper}\n"


def sync_apply(repo: Repo, policy: bp.Policy, slug: str, via: str, runner: Runner = run) -> list[str]:
    """Merge each later stage down into the one before it. `push` pushes the merge commit (never
    forced) and falls back to the pull request when it conflicts or the push is refused; `pr` opens
    or updates the pull request from `promote/sync/<branch>`, whose head is the later stage's tip."""
    st, done = policy.stages, []
    for i in range(len(st.chain) - 1, 0, -1):
        lower, upper = st.chain[i].branch, st.chain[i - 1].branch
        repo.git("fetch", "--quiet", repo.remote, f"+refs/heads/{lower}:{repo.ref(lower)}", f"+refs/heads/{upper}:{repo.ref(upper)}")
        lo, up = repo.tip(lower), repo.tip(upper)
        if not lo or not up or not repo.count(f"{up}..{lo}"):
            done.append(f"{upper}: holds everything {lower} does")
            continue
        pushed = False
        if via == "push" and repo.conflicts(up, lo) is not True:
            with tempfile.TemporaryDirectory(prefix="promote-sync-") as tmp:
                wt = Path(tmp) / "wt"
                repo.git("worktree", "add", "--quiet", "--detach", str(wt), up)
                try:
                    m = repo.git("merge", "--no-ff", "--no-edit", "-m", sync_message(lower, upper), lo, check=False, cwd=wt)
                    if m.returncode == 0:
                        p = repo.git("push", repo.remote, f"HEAD:refs/heads/{upper}", check=False, cwd=wt)
                        pushed = p.returncode == 0
                        if not pushed:
                            done.append(f"{upper}: the push was refused ({(p.stderr or '').strip().splitlines()[-1][:120] if p.stderr.strip() else 'no reason given'}); using a pull request")
                    else:
                        repo.git("merge", "--abort", check=False, cwd=wt)
                finally:
                    repo.git("worktree", "remove", "--force", str(wt), check=False)
        if pushed:
            done.append(f"{upper}: merged {lower} down ({repo.count(f'{up}..{lo}')} commit(s)) by push")
            continue
        branch = st.sync_branch(upper)
        have = repo.git("ls-remote", "--heads", repo.remote, branch).stdout.split()
        if have and not repo.is_ancestor(have[0], lo) and repo.sha(have[0]):
            done.append(f"{upper}: {branch} carries commits of its own (a conflict being resolved); left as it is")
        else:
            p = repo.git("push", repo.remote, f"{lo}:refs/heads/{branch}", check=False)
            if p.returncode != 0:
                done.append(f"{upper}: could not push {branch} ({(p.stderr or '').strip()[:120]})")
                continue
        found = runner(["gh", "pr", "list", "-R", slug, "--state", "open", "--base", upper, "--head", branch, "--json", "number"])
        if found.returncode == 0 and json.loads(found.stdout or "[]"):
            done.append(f"{upper}: #{json.loads(found.stdout)[0]['number']} carries the merge down; it moved to {lo[:9]}")
            continue
        body = (f"The merge down (constitution § 12.9): `{upper}` takes what `{lower}` holds, so the next promotion is the "
                "tree that was tested.\n\nGoverned by: constitution § 12.9 (amendment `staged-promotion`)\n")
        made = runner(["gh", "pr", "create", "-R", slug, "--base", upper, "--head", branch,
                       "--title", f"chore(promote): merge {lower} down into {upper}", "--body", body, "--label", st.label])
        done.append(f"{upper}: opened {made.stdout.strip() or 'a pull request'} from {branch}" if made.returncode == 0
                    else f"{upper}: could not open the pull request ({(made.stderr or '').strip()[:160]})")
    return done


# --------------------------------------------------------------------------- #
# The guard
# --------------------------------------------------------------------------- #
def guard(repo: Repo, policy: bp.Policy, to: str, head: str, *, slug: str | None = None, pr: int | None = None,
          now: int | None = None, runner: Runner = run) -> tuple[int, list[str]]:
    """May the cut `head` merge into `to` now? Local git answers provenance and soak; with `slug`,
    GitHub answers the checks on the head and the labels on the pull request."""
    st = policy.stages
    stage, above = st.stage(to), st.above(to)
    if stage is None or above is None:
        return EXIT_REFUSE, [f"{to!r} takes no promotion"]
    sha, base, src = repo.sha(head), repo.tip(to), repo.tip(above.branch)
    if not sha or not base or not src:
        return EXIT_REFUSE, [f"cannot resolve {head}, {to} or {above.branch}"]
    why: list[str] = []
    if not repo.is_ancestor(sha, src):
        return EXIT_REFUSE, [f"{sha[:9]} carries commits {above.branch} does not hold: a promotion is a cut of {above.branch} and nothing else"]
    if repo.is_ancestor(sha, base):
        return EXIT_REFUSE, [f"{to} already holds {sha[:9]}"]
    if repo.conflicts(base, sha):
        return EXIT_REFUSE, [f"{sha[:9]} conflicts with what {to} holds: merge down, then cut again (tools/dash promote sync)"]
    now = int(time.time()) if now is None else now
    age = now - repo.show(sha)["time"]
    if age < stage.soak_hours * 3600:
        why.append(f"it has been on {above.branch} {age // 3600}h of the {stage.soak_hours}h soak")
    if slug:
        r = runner(["gh", "api", f"repos/{slug}/commits/{sha}/check-runs?per_page=100"])
        if r.returncode != 0:
            why.append("the checks on the head could not be read")
        else:
            latest: dict[str, dict] = {}
            for c in (json.loads(r.stdout or "{}").get("check_runs") or []):
                if c.get("name") not in latest or (c.get("id") or 0) > (latest[c["name"]].get("id") or 0):
                    latest[c.get("name")] = c
            bad = sorted(n for n, c in latest.items() if c.get("status") == "completed"
                         and c.get("conclusion") not in ("success", "skipped", "neutral"))
            running = sorted(n for n, c in latest.items() if c.get("status") != "completed")
            if bad:
                return EXIT_REFUSE, [f"failed on {sha[:9]}: {', '.join(bad)}"]
            if not latest:
                why.append("no check has reported on the head yet")
            elif running:
                why.append(f"still running: {', '.join(running[:6])}")
        if pr:
            r = runner(["gh", "api", f"repos/{slug}/pulls/{pr}"])
            doc = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
            labels = {x.get("name") for x in doc.get("labels") or []}
            held = sorted(labels & (set(st.hold_labels) - ({"needs-amr"} if stage.merges == "maintainer" else set())))
            if r.returncode != 0:
                why.append(f"#{pr} could not be read")
            elif held:
                why.append(f"#{pr} is held: {', '.join(held)}")
            elif (doc.get("head") or {}).get("sha") not in (None, sha):
                return EXIT_REFUSE, [f"#{pr}'s head is {(doc['head']['sha'] or '')[:9]}, not {sha[:9]}"]
    if why:
        return EXIT_NOT_YET, why
    who = "the maintainer merges it: that merge is the release (§ 4)" if stage.merges == "maintainer" else \
        "an agent may merge it under § 12 once the batch review is recorded"
    return 0, [f"every condition this tool reads holds for {sha[:9]}; {who}"]


# --------------------------------------------------------------------------- #
# Readiness: what stands between this repo and turning stages on
# --------------------------------------------------------------------------- #
def readiness(repo: Repo, policy: bp.Policy, root: Path = ROOT) -> list[dict]:
    st, out = policy.stages, []

    def item(ok, text, fix=""):
        out.append({"ok": ok, "text": text, "fix": fix})

    remote_heads = repo.git("ls-remote", "--heads", repo.remote, check=False).stdout
    heads = {ln.split("refs/heads/", 1)[1] for ln in remote_heads.splitlines() if "refs/heads/" in ln}
    known = bool(heads)
    for s in st.chain[:-1]:
        if known:
            item(s.branch in heads, f"the stage branch {s.branch} exists on {repo.remote}",
                 f"git push {repo.remote} {repo.remote}/{st.chain[-1].branch}:refs/heads/{s.branch}   # the maintainer's")
            under = sorted(h for h in heads if h.startswith(s.branch + "/"))
            item(not under, f"no branch sits under {s.branch}/ (git could not create {s.branch} beside it)",
                 f"delete or rename: {', '.join(under[:5])}" if under else "")
        else:
            item(False, f"could not list {repo.remote}'s branches to look for {s.branch}", f"git ls-remote --heads {repo.remote}")
    hard = []
    for wf in sorted((root / ".github" / "workflows").glob("*.yml")):
        for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(rf"--base {re.escape(st.chain[-1].branch)}\b", line) and "jev-ratify" not in line and "BRANCH" not in line:
                hard.append(f"{wf.name}:{n}")
    item(not hard, f"no workflow opens a work pull request against {st.chain[-1].branch} by name"
         + (f" ({len(hard)} do: {', '.join(hard[:6])})" if hard else ""),
         f"point each at {st.chain[0].branch} (python3 tools/branch_policy.py stages --json), or name why it is a record")
    dep = root / ".github" / "dependabot.yml"
    if dep.is_file():
        doc = yaml.safe_load(dep.read_text(encoding="utf-8")) or {}
        targets = {u.get("target-branch") for u in doc.get("updates") or []}
        item(targets == {st.chain[0].branch}, f"Dependabot opens its pull requests against {st.chain[0].branch}",
             f"once {st.chain[0].branch} exists, set `target-branch: {st.chain[0].branch}` on every entry of "
             ".github/dependabot.yml (Dependabot cannot open a pull request against a branch that is not there)")
    ratify = (root / "tools" / "jev" / "ratify.py")
    if ratify.is_file():
        reads = re.search(r"branches[\"'\]\[. ]+stages|\.stages\b", ratify.read_text(encoding="utf-8")) is not None
        item(reads, f"jev ratify knows the stage chain (today a record merged into {st.chain[0].branch} is credited to the "
             "release that carries it to the default branch, never to its own pull request)",
             "tools/jev/ratify.py _resolve_pr: credit the record's own pull request when the maintainer merged it into a "
             "stage branch; a gated change with its own tests (§ 12.3)")
    item(st.enabled, "branches.stages.enabled is true in _data/fleet.yml", "the maintainer's switch, in a gated pull request")
    return out


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def repo_slug(policy_doc: dict) -> str:
    return str(((policy_doc or {}).get("hub") or {}).get("repo") or "bamr87/bamr87")


def _agent() -> list[str]:
    return [k for k in ("CLAUDECODE",) if os.environ.get(k, "").strip().lower() not in ("", "0", "false")]


def _refuse_write(st: bp.Stages, what: str) -> str | None:
    if not st.enabled:
        return (f"{what}: not applied. branches.stages.enabled is false, so the model is declared and not in force; "
                "the plan above is all this does (docs/BRANCHING.md, Turning it on).")
    return None


def _fmt_time(epoch: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(epoch)) if epoch else "?"


def cmd_status(args, repo: Repo, policy: bp.Policy) -> int:
    st = policy.stages
    rows = []
    for s in st.chain:
        tip = repo.tip(s.branch)
        row = {"branch": s.branch, "role": s.role, "tip": tip, "waiting": None, "batch": None, "note": ""}
        if tip is None:
            row["note"] = f"does not exist on {repo.remote}"
        elif st.above(s.branch) is not None:
            b = plan_batch(repo, policy, s.branch)
            row.update(waiting=len(b.entries) + b.waiting, batch=len(b.entries), note=b.note)
        rows.append(row)
    version = version_of(repo, policy) if all(r["tip"] for r in rows) else {}
    if args.json:
        print(json.dumps({"enabled": st.enabled, "stages": rows, "version": version, "sync": sync_plan(repo, policy)}, indent=2))
        return 0
    print(f"staged promotion: {'on' if st.enabled else 'off (declared; nothing here writes)'}")
    for r in rows:
        tail = r["note"] or ("" if r["waiting"] is None else f"{r['waiting']} pull request(s) wait above it, {r['batch']} in the next batch")
        print(f"  {r['branch']:<10} {r['role']:<10} {(r['tip'] or '-')[:9]:<10} {tail}")
    if version:
        print(f"  next release {version['next']} ({version['bump']} from {version['last']}): {version['why']}")
    for row in sync_plan(repo, policy):
        if row["missing"]:
            print(f"  merge down owed: {row['into']} lacks {row['missing']} commit(s) of {row['from']}"
                  + (" (conflicts)" if row["conflicts"] else ""))
    return 0


def _to(args, policy: bp.Policy) -> str:
    st = policy.stages
    to = args.to or st.chain[1].branch
    if st.above(to) is None:
        raise PromoteError(f"--to {to!r}: choose one of {', '.join(st.branches[1:])}")
    return to


def cmd_plan(args, repo: Repo, policy: bp.Policy, slug: str, runner: Runner) -> int:
    to = _to(args, policy)
    b = plan_batch(repo, policy, to, cut=args.cut, unlimited=args.all)
    notes = enrich(b, slug, runner) if (args.online and b.cut) else []
    if args.json:
        doc = asdict(b)
        doc.update(title=title_of(b, policy) if b.cut else "", branch=cut_branch(b, policy) if b.cut else "",
                   digest=digest_of(b) if b.cut else "", notes=notes)
        print(json.dumps(doc, indent=2))
    elif args.body:
        print(body_of(b, policy, notes) if b.cut else b.note)
    else:
        print(f"▸ {b.above} → {to}: " + (b.note or f"{len(b.entries)} pull request(s), cut {b.cut[:9]}, {b.diff_bytes:,} bytes"))
        if b.cut:
            print(f"  {title_of(b, policy)}")
            print(f"  head branch: {cut_branch(b, policy)}")
            for e in b.entries:
                print(f"    #{e.number:<5} {e.type or 'other':<9} {e.title[:90]}")
            for root, nums in b.second_read.items():
                print(f"  second read owed on {root}: {', '.join(f'#{n}' for n in nums)}")
        if b.waiting:
            more = f", {b.soaking} still soaking until {_fmt_time(b.next_eligible)}" if b.soaking else " (the next batch)"
            print(f"  {b.waiting} more pull request(s) wait on {b.above}{more}")
        for f in b.findings:
            glyph = {"error": "✗", "warn": "!"}.get(f["severity"], "·")
            print(f"  {glyph} {f['text']}" + (f"\n      fix: {f['fix']}" if f["fix"] else ""))
        for n in notes:
            print(f"  · {n}")
    return 1 if b.error() else 0


def cmd_version(args, repo: Repo, policy: bp.Policy) -> int:
    v = version_of(repo, policy)
    if args.json:
        print(json.dumps(v, indent=2))
    else:
        print(f"last release {v['last']}; next {v['next']} ({v['bump']}: {v['why']})")
        for branch, tag in v["tags"].items():
            print(f"  {branch:<10} {tag or 'holds nothing past the last release'}")
    return 0


def cmd_sync(args, repo: Repo, policy: bp.Policy, slug: str, runner: Runner) -> int:
    rows = sync_plan(repo, policy)
    if args.json and not args.apply:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        state = row["note"] or ("nothing owed" if not row["missing"] else
                                f"lacks {row['missing']} commit(s)" + {True: ", and they conflict", False: ", a clean merge",
                                                                       None: ""}[row["conflicts"]])
        print(f"  {row['from']} → {row['into']}: {state}")
    if not args.apply:
        return 0
    why = _refuse_write(policy.stages, "sync")
    if why is None and args.via == "push" and _agent():
        why = ("sync --via push: not applied. An agent session never pushes to a stage branch (constitution § 4); "
               "use --via pr, or let promote.yml make the push.")
    if why:
        print(f"✗ {why}", file=sys.stderr)
        return EXIT_NOT_YET
    for line in sync_apply(repo, policy, slug, args.via, runner):
        print(f"✓ {line}")
    return 0


def cmd_guard(args, repo: Repo, policy: bp.Policy, slug: str, runner: Runner) -> int:
    code, why = guard(repo, policy, args.to, args.head, slug=slug if args.online else None, pr=args.pr, runner=runner)
    word = {0: "go", EXIT_NOT_YET: "not yet", EXIT_REFUSE: "refuse"}[code]
    if args.json:
        print(json.dumps({"verdict": word, "why": why, "merges": policy.stages.stage(args.to).merges}, indent=2))
    else:
        print(f"{word}: " + "; ".join(why))
    return code


def cmd_open(args, repo: Repo, policy: bp.Policy, slug: str, runner: Runner) -> int:
    if args.to != "all":
        return _open_one(args, repo, policy, slug, runner, _to(args, policy))
    if args.cut:
        raise PromoteError("--cut names one commit of one stage: give --to a branch with it")
    # Release-side first: what has soaked on the verify stage is cut before a new batch lands on it.
    codes = [_open_one(args, repo, policy, slug, runner, to) for to in reversed(policy.stages.branches[1:])]
    return max(codes, default=0)


def _open_one(args, repo: Repo, policy: bp.Policy, slug: str, runner: Runner, to: str) -> int:
    st = policy.stages
    b = plan_batch(repo, policy, to, cut=args.cut)
    if not b.cut:
        print(f"▸ {b.above} → {to}: {b.note}")
        return 0
    notes = enrich(b, slug, runner) if args.online else []
    branch, title, body = cut_branch(b, policy), title_of(b, policy), body_of(b, policy, notes)
    print(f"▸ {title}\n  head {branch} at {b.cut[:9]}, base {to}; {len(b.entries)} pull request(s)")
    if b.error():
        for f in b.findings:
            if f["severity"] == "error":
                print(f"  ✗ {f['text']}")
        print("✗ not opened: fix the errors above first", file=sys.stderr)
        return 1
    if not args.apply:
        print("  dry run: nothing was pushed or opened (add --apply). The body: tools/dash promote plan --to "
              f"{to} --body")
        return 0
    why = _refuse_write(st, "open")
    if why:
        print(f"✗ {why}", file=sys.stderr)
        return EXIT_NOT_YET
    found = runner(["gh", "pr", "list", "-R", slug, "--state", "open", "--base", to, "--json", "number,headRefName"])
    if found.returncode != 0:
        print(f"✗ could not list the open pull requests into {to}: {(found.stderr or '').strip()[:200]}", file=sys.stderr)
        return 2
    live = [p for p in json.loads(found.stdout or "[]") if str(p.get("headRefName", "")).startswith(st.cut_prefix(to))]
    if live:
        print(f"  #{live[0]['number']} ({live[0]['headRefName']}) is the open promotion into {to}: one batch is reviewed at a "
              "time, so nothing was opened")
        return 0
    push = repo.git("push", repo.remote, f"{b.cut}:refs/heads/{branch}", check=False)
    if push.returncode != 0:
        print(f"✗ could not push {branch}: {(push.stderr or '').strip()[:200]}", file=sys.stderr)
        return 1
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(body)
    argv = ["gh", "pr", "create", "-R", slug, "--base", to, "--head", branch, "--title", title, "--body-file", fh.name,
            "--label", st.label]
    if st.stage(to).merges == "maintainer":
        argv += ["--label", "needs-amr"]
    made = runner(argv)
    Path(fh.name).unlink(missing_ok=True)
    if made.returncode != 0:
        print(f"✗ pushed {branch} but could not open the pull request: {(made.stderr or '').strip()[:300]}", file=sys.stderr)
        return 1
    print(f"✓ opened {made.stdout.strip()}")
    return 0


def cmd_check_body(args, repo: Repo, policy: bp.Policy) -> int:
    """A promotion is documented when its description carries the marker of exactly the batch its head
    is: the same cut and the same pull requests. The stage gate runs this on every promotion."""
    text = sys.stdin.read() if args.body_file == "-" else Path(args.body_file).read_text(encoding="utf-8")
    head = repo.sha(args.head)
    if head is None:
        print(f"✗ cannot resolve {args.head}", file=sys.stderr)
        return 2
    b = plan_batch(repo, policy, args.to, cut=head)
    have, want = marker_of(text), digest_of(b)
    again = f"python3 tools/promote.py plan --to {args.to} --cut {head[:9]} --online --body"
    if not have:
        print(f"✗ the description carries no promotion marker, so nothing says what this pull request promotes. Regenerate it: {again}")
        return 1
    if have.get("digest") != want or have.get("cut") != head:
        listed = have.get("prs", "")
        actual = ",".join(str(e.number) for e in sorted(b.entries, key=lambda e: e.number))
        print(f"✗ the description is for another batch (it lists {listed or 'nothing'} at {have.get('cut', '?')[:9]}; "
              f"this head carries {actual or 'nothing'} at {head[:9]}). Regenerate it: {again}")
        return 1
    print(f"✓ the description names the batch: {len(b.entries)} pull request(s) at {head[:9]}")
    return 0


def cmd_tag(args, repo: Repo, policy: bp.Policy) -> int:
    st = policy.stages
    stage = st.stage(args.stage)
    tip = repo.tip(args.stage) if stage else None
    if stage is None or tip is None:
        print(f"✗ {args.stage!r} is not a stage branch on {repo.remote}", file=sys.stderr)
        return 2
    if stage.tag == "release":
        # Records land on the release branch all day, so the release is rarely its tip: find the
        # newest release merge on the first-parent line since the last release tag.
        tags = repo.release_tags(tip)
        last = tags[-1] if tags else ((0, 0, 0), "")
        line = repo.mainline(last[1], tip) if last[1] else repo.git("rev-list", "--first-parent", "--reverse", tip).stdout.split()
        merges = [sha for sha in line
                  if (e := entry_from(repo, sha, "mainline")) is not None and e.head.startswith(st.cut_prefix(args.stage))]
        if not merges:
            print(f"▸ {args.stage} holds no release past {last[1] or 'its first commit'} (records only): no tag")
            return 0
        tip = merges[-1]
        name = bump_of(last[0], work_since(repo, st, last[1] or repo.show(tip)["parents"][0], tip), st)[2]
    else:
        name = version_of(repo, policy)["tags"][args.stage]
        if not name:
            print(f"▸ {args.stage}@{tip[:9]} holds nothing past the last release: no tag")
            return 0
        if is_sync(repo.show(tip)):
            print(f"▸ {args.stage}@{tip[:9]} is a merge down (records, not work): no tag")
            return 0
    if repo.sha(f"refs/tags/{name}"):
        print(f"▸ {name} already exists; a tag is never moved")
        return 0
    print(f"▸ {args.stage}@{tip[:9]} → {name}")
    if stage.tag == "release":
        floating = name.split(".")[0]
        print(f"  the floating major is the maintainer's to move (docs/WORKFLOW-VERSIONING.md, Cutting a release):\n"
              f"    git tag -fa {floating} -m \"{floating} → {name}\" {name}^{{}} && git push --force {repo.remote} refs/tags/{floating}")
    if not args.apply:
        print("  dry run: no tag was created (add --apply)")
        return 0
    why = _refuse_write(st, "tag")
    if why:
        print(f"✗ {why}", file=sys.stderr)
        return EXIT_NOT_YET
    repo.git("tag", "-a", name, tip, "-m", f"{name} ({args.stage})")
    push = repo.git("push", repo.remote, f"refs/tags/{name}", check=False)
    if push.returncode != 0:
        print(f"✗ could not push {name}: {(push.stderr or '').strip()[:200]}", file=sys.stderr)
        return 1
    print(f"✓ tagged {name}")
    return 0


def cmd_ready(args, repo: Repo, policy: bp.Policy) -> int:
    items = readiness(repo, policy)
    if args.json:
        print(json.dumps(items, indent=2))
    else:
        for it in items:
            print(f"  {'✓' if it['ok'] else '·'} {it['text']}" + (f"\n      next: {it['fix']}" if not it["ok"] and it["fix"] else ""))
        left = sum(not it["ok"] for it in items)
        print(f"{len(items) - left}/{len(items)} in place" + ("" if left else ": the stages can be turned on"))
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="promote.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--fetch", action="store_true", help="fetch the remote's branches and tags first (everything here reads them)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="where each stage stands and what waits")
    s.add_argument("--json", action="store_true")
    p = sub.add_parser("plan", help="the next promotion batch into a stage")
    o = sub.add_parser("open", help="cut the batch and open its promotion pull request (dry run without --apply)")
    for x in (p, o):
        x.add_argument("--to", metavar="BRANCH", help="the stage to promote into (default: the stage after the first"
                       + ("; `all`: every stage that takes one)" if x is o else ")"))
        x.add_argument("--cut", metavar="REV", help="end the batch at this commit of the stage above, whatever the caps say")
        x.add_argument("--online", action="store_true", help="also read each pull request from GitHub (labels, issues, Governed by)")
    p.add_argument("--all", action="store_true", help="ignore the batch caps: everything that has soaked")
    p.add_argument("--json", action="store_true")
    p.add_argument("--body", action="store_true", help="print the promotion pull request's body")
    o.add_argument("--apply", action="store_true", help="push the cut branch and open the pull request")
    v = sub.add_parser("version", help="the version the next release carries, and each stage's tag")
    v.add_argument("--json", action="store_true")
    y = sub.add_parser("sync", help="the merge down each stage owes (dry run without --apply)")
    y.add_argument("--apply", action="store_true")
    y.add_argument("--via", choices=("pr", "push"), default="pr", help="pr (default): a pull request from promote/sync/<branch>; "
                   "push: the merge commit itself, falling back to the pull request")
    y.add_argument("--json", action="store_true")
    g = sub.add_parser("guard", help="may this cut merge now: 0 go, 3 not yet, 4 refuse")
    g.add_argument("--to", required=True, metavar="BRANCH")
    g.add_argument("--head", required=True, metavar="REV", help="the promotion's head commit")
    g.add_argument("--pr", type=int, help="its pull request, for the hold labels")
    g.add_argument("--online", action="store_true", help="also read the checks and labels from GitHub")
    g.add_argument("--json", action="store_true")
    c = sub.add_parser("check-body", help="does a promotion's description name exactly the batch its head is")
    c.add_argument("--to", required=True, metavar="BRANCH")
    c.add_argument("--head", required=True, metavar="REV")
    c.add_argument("--body-file", required=True, metavar="FILE", help="the pull request's description (- for stdin)")
    t = sub.add_parser("tag", help="tag a stage's tip (dry run without --apply)")
    t.add_argument("--stage", required=True, metavar="BRANCH")
    t.add_argument("--apply", action="store_true")
    r = sub.add_parser("ready", help="what stands between this repo and turning stages on")
    r.add_argument("--json", action="store_true")
    return ap


def main(argv: list[str] | None = None, *, root: Path = ROOT, runner: Runner = run) -> int:
    args = parser().parse_args(argv)
    try:
        doc = settings.load(root).values      # the one loader of the central config (ADR 0021)
        policy = bp.policy_from(doc)
    except (OSError, bp.PolicyError) as e:
        print(f"✗ branch policy: {e}", file=sys.stderr)
        return 2
    if policy.stages is None:
        print("no stage branches are declared in _data/fleet.yml branches.stages: one trunk, nothing to promote")
        return 0
    repo, slug = Repo(root, args.remote, runner), repo_slug(doc)
    if args.fetch:
        f = repo.git("fetch", "--quiet", "--tags", args.remote, check=False)
        if f.returncode != 0:
            print(f"! could not fetch {args.remote}; reading the refs this clone already has", file=sys.stderr)
    try:
        if args.cmd == "status":
            return cmd_status(args, repo, policy)
        if args.cmd == "plan":
            return cmd_plan(args, repo, policy, slug, runner)
        if args.cmd == "version":
            return cmd_version(args, repo, policy)
        if args.cmd == "sync":
            return cmd_sync(args, repo, policy, slug, runner)
        if args.cmd == "guard":
            return cmd_guard(args, repo, policy, slug, runner)
        if args.cmd == "open":
            return cmd_open(args, repo, policy, slug, runner)
        if args.cmd == "tag":
            return cmd_tag(args, repo, policy)
        if args.cmd == "check-body":
            return cmd_check_body(args, repo, policy)
        return cmd_ready(args, repo, policy)
    except PromoteError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
