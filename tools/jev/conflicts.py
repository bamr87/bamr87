#!/usr/bin/env python3
"""
File: tools/jev/conflicts.py
Description: JEV's first capability — an automated, TIERED pull-request conflict
             triage and resolution engine for the whole fleet. It lists open
             pull requests GitHub reports as CONFLICTING, reproduces each
             conflict with a trial merge in a throwaway clone, classifies it
             deterministically (tools/jev/classify.py), and then spends the
             cheapest thing that can finish the job: nothing at all for
             generated / fragment / union / id-collision conflicts, a cheap
             model for small ones, a strong model for large ones, and a human
             for everything else.
             Every tier resolves by MERGING THE BASE INTO THE HEAD with a merge
             commit — never a rebase, never a force-push — validates the result
             by running the repository's own checks, and discards the attempt if
             anything is left dirty. It never merges a pull request, never uses
             `--admin` and never touches settings. Full doc: docs/JEV.md.
Author: bamr87
Created: 2026-10-29
Version: 0.1.0
Usage:
  python3 -m tools.jev conflicts scan    [--repo owner/name] [--json]
  python3 -m tools.jev conflicts triage  --pr owner/repo#123 [--json]
  python3 -m tools.jev conflicts resolve --pr owner/repo#123 [--dry-run]
  python3 -m tools.jev conflicts budget  [--scheduled]
Dependencies: PyYAML, `git`, the `gh` CLI, and the `claude` CLI for tiers 1–2.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import classify as cls
from . import headless
from . import sprints as sp
from .common import JevConfig, JevError, LocalPin, finite_usd, git, git_bytes, gh, gh_json, hub_repo, \
    load_config, load_fleet, registry_repos, run
from .ledger import Ledger, Resolution, budget_state

#: What a model's resolution is labelled (§ 12.8), and the review-gate label (§ 12.4) it gets instead in
#: a repo whose own constitution still keeps it with the maintainer (`weekly.closeout.own_gate_repos`).
REVIEW_LABEL = "second-read"
GATE_LABEL = "needs-amr"
PR_REF = re.compile(r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)#(?P<number>\d+)$")

#: What a tier-1/2 model may do in the throwaway clone: read the tree, edit the
#: conflicted files, read the merge's three stages (`git show :1:path`), its
#: history and its state, and stage the result. Nothing that commits, pushes,
#: fetches or runs a program: the engine commits and pushes after validation.
#: Granted with `--permission-mode dontAsk`, so anything else is denied without
#: a prompt nobody would answer; without this list a headless `claude -p`
#: inherits the operator's own allow rules, Edit is denied, and the attempt
#: ends "success" with every marker still in place (2026-11-07, five PRs).
MODEL_ALLOWED_TOOLS: tuple[str, ...] = (
    "Read", "Edit", "Write", "Glob", "Grep",
    "Bash(git add:*)", "Bash(git diff:*)", "Bash(git status:*)", "Bash(git show:*)", "Bash(git log:*)",
)
#: The `--settings` document of every model attempt: no hook runs, from the PR's clone or anywhere else
#: (claude_argv). Compact JSON, one argv value.
NO_HOOKS_SETTINGS = json.dumps({"disableAllHooks": True}, separators=(",", ":"))
#: A conflict-marker line as git writes one at the default conflict-marker-size.
MARKER_RX = re.compile(r"^(<{7}|={7}|>{7})( |$)")

#: Validation commands, tried in this order and skipped when the repository
#: does not carry the file each one needs. Discovered rather than configured:
#: a repo that gains a gate gets it enforced here on the next run, and a repo
#: that has none still gets the two universal checks below.
VALIDATORS: tuple[tuple[str, list[str]], ...] = (
    ("tools/check-drift.sh", ["bash", "tools/check-drift.sh"]),
    ("tools/schema_lint.py", ["python3", "tools/schema_lint.py", "check", "."]),
    ("tools/governance_lint.py", ["python3", "tools/governance_lint.py", "check", "."]),
    ("tools/docs_index.py", ["python3", "tools/docs_index.py", "--check"]),
    ("tools/run-all-tests.sh", ["bash", "tools/run-all-tests.sh"]),
)
#: Generators re-run when a tier-0 resolution takes "ours" on a generated file.
#: Each entry is (the file that must exist, the command). A repo without the
#: generator simply does not get that regeneration.
REGENERATORS: tuple[tuple[str, list[str]], ...] = (
    ("tools/gen-specs-data.py", ["python3", "tools/gen-specs-data.py"]),
    ("tools/gen-projects-schema.py", ["python3", "tools/gen-projects-schema.py"]),
    ("tools/gen-catalog.py", ["python3", "tools/gen-catalog.py"]),
    ("tools/governance_lint.py", ["python3", "tools/governance_lint.py", "prd-sync", ".", "--write"]),
    ("tools/docs_index.py", ["python3", "tools/docs_index.py", "--write"]),
)


@dataclass
class PullRequest:
    """The slice of a pull request JEV reasons about."""

    repo: str
    number: int
    title: str = ""
    author: str = ""
    base: str = "main"
    head: str = ""
    head_repo: str = ""
    mergeable: str = "UNKNOWN"
    labels: list[str] = field(default_factory=list)
    url: str = ""
    #: the head commit (`headRefOid`): half of the CI deferral memo's key (bamr87/bamr87#1131)
    head_sha: str = ""

    @property
    def ref(self) -> str:
        return f"{self.repo}#{self.number}"

    @property
    def same_repo(self) -> bool:
        """A fork's branch is not JEV's to push to, whoever opened the PR."""
        return not self.head_repo or self.head_repo == self.repo


def parse_ref(text: str) -> tuple[str, int]:
    m = PR_REF.match(text.strip())
    if not m:
        raise JevError(f"a pull request is named owner/repo#number, not {text!r}")
    return f"{m.group('owner')}/{m.group('repo')}", int(m.group("number"))


# --------------------------------------------------------------------------- #
# detect
# --------------------------------------------------------------------------- #
def fleet_repos(cfg: JevConfig, fleet: dict | None = None) -> list[str]:
    """Every repo JEV watches: the hub, the registry, and the configured orgs.

    The orgs are listed because the registry is a list of SUBMODULES and the
    fleet is wider than that — a repo in `year-of-ai` or `EissaLab` has the
    same conflicts and the same bots opening them.
    """
    data = fleet if fleet is not None else load_fleet()
    repos = [hub_repo(data), *registry_repos()]
    for org in cfg.orgs:
        try:
            listed = gh_json(["repo", "list", org, "--no-archived", "--limit", "200",
                              "--json", "nameWithOwner"])
        except JevError:
            continue                      # an org we cannot read is not an error here
        repos += [str(r.get("nameWithOwner")) for r in listed if r.get("nameWithOwner")]
    return sorted(dict.fromkeys(r for r in repos if r.count("/") == 1))


def open_prs(repo: str, limit: int = 50) -> list[PullRequest]:
    fields = ("number,title,author,baseRefName,headRefName,headRepositoryOwner,"
              "headRepository,headRefOid,mergeable,labels,url")
    try:
        rows = gh_json(["pr", "list", "--repo", repo, "--state", "open",
                        "--limit", str(limit), "--json", fields])
    except JevError:
        return []                          # private / unreadable repo: not a failure
    out = []
    for row in rows:
        owner = (row.get("headRepositoryOwner") or {}).get("login") or ""
        name = (row.get("headRepository") or {}).get("name") or ""
        out.append(PullRequest(
            repo=repo, number=int(row["number"]), title=str(row.get("title") or ""),
            author=str((row.get("author") or {}).get("login") or ""),
            base=str(row.get("baseRefName") or "main"),
            head=str(row.get("headRefName") or ""),
            head_repo=f"{owner}/{name}" if owner and name else "",
            mergeable=str(row.get("mergeable") or "UNKNOWN"),
            labels=[str(l.get("name")) for l in (row.get("labels") or [])],
            url=str(row.get("url") or ""),
            head_sha=str(row.get("headRefOid") or "")))
    return out


def scan(cfg: JevConfig, repos: list[str] | None = None) -> list[PullRequest]:
    """Every open pull request GitHub currently reports as CONFLICTING.

    `UNKNOWN` is deliberately NOT included: GitHub computes mergeability lazily,
    so an unknown is a question GitHub has not answered yet, and treating it as
    a conflict would have JEV clone a repository to discover nothing.
    """
    targets = repos if repos is not None else fleet_repos(cfg)
    found: list[PullRequest] = []
    for repo in targets:
        found += [pr for pr in open_prs(repo, cfg.scan_limit) if pr.mergeable == "CONFLICTING"]
    return found


def eligible(cfg: JevConfig, pr: PullRequest) -> tuple[bool, str]:
    """Whether JEV may act on this pull request at all. Refusals are the point.

    JEV pushes a commit to somebody else's branch, so the gate is narrow: the
    branch must live in the same repository (never a fork), the author must be
    the operator or a fleet bot, and a human who has said `jev:needs-human` or
    `agent:hold` keeps it.
    """
    if not pr.same_repo:
        return False, f"the head branch lives in {pr.head_repo}, not {pr.repo} (fork)"
    if cfg.allowed_authors and pr.author not in cfg.allowed_authors:
        return False, f"author {pr.author!r} is not in jev.allowed_authors"
    held = {cfg.needs_human_label, "agent:hold", "human-review"} & set(pr.labels)
    if held:
        return False, f"held by label(s): {', '.join(sorted(held))}"
    return True, "eligible"


# --------------------------------------------------------------------------- #
# the trial merge
# --------------------------------------------------------------------------- #
@dataclass
class Workspace:
    """A throwaway clone with the base merged into the head, conflicts and all."""

    path: Path
    pr: PullRequest
    conflicted: list[cls.ConflictFile] = field(default_factory=list)
    merge_failed: bool = False
    #: the Claude session id of the last model run here (its Phoenix `session.id`), "" before one
    session: str = ""
    #: what the last model run here used, from the CLI's own JSON: {"turns", "input", "output"}; {} before
    #: one or when the payload could not be read. The eval runner records it beside the run (ADR 0027 L3).
    usage: dict = field(default_factory=dict)

    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def _attribute_kinds(repo_path: Path, paths: list[str]) -> dict[str, str]:
    """Ask git what `.gitattributes` says about each conflicted path.

    The repository's own attributes are authoritative: a file marked
    `merge=jev-regen` is generated BY THAT REPO'S declaration, so JEV does not
    have to carry a list of every generated file in the fleet.
    """
    if not paths:
        return {}
    res = git(["check-attr", "merge", "linguist-generated", "--", *paths], cwd=repo_path)
    out: dict[str, str] = {}
    for line in res.out.splitlines():
        parts = line.rsplit(": ", 2)
        if len(parts) != 3:
            continue
        path, attr, value = parts[0], parts[1], parts[2]
        if attr == "merge" and value == "jev-regen":
            out[path] = cls.GENERATED
        elif attr == "merge" and value == "union":
            out.setdefault(path, cls.UNION)
        elif attr == "linguist-generated" and value in ("true", "set"):
            out.setdefault(path, cls.GENERATED)
    return out


def trial_merge(cfg: JevConfig, pr: PullRequest, workdir: Path | None = None) -> Workspace:
    """Clone, check out the head, merge the base into it, and read the wreckage.

    `--no-commit` is not used: git has to actually write the conflict markers
    for the classifier to count hunks and conflicted lines, and for a model (at
    tier 1 or 2) to have something to resolve in the working tree.
    """
    root = workdir or Path(tempfile.mkdtemp(prefix="jev-"))
    path = root / pr.repo.split("/")[-1]
    clone = gh(["repo", "clone", pr.repo, str(path), "--", "--no-tags", "--quiet"])
    if not clone.ok:
        raise JevError(f"could not clone {pr.repo}: {clone.err.strip()}")
    git(["config", "user.name", "bamr87-bot"], cwd=path)
    git(["config", "user.email", "10567847+bamr87@users.noreply.github.com"], cwd=path)
    for ref in (pr.head, pr.base):
        fetched = git(["fetch", "--quiet", "origin", ref], cwd=path)
        if not fetched.ok:
            raise JevError(f"could not fetch {ref} of {pr.repo}: {fetched.err.strip()}")
    checkout = git(["checkout", "-B", pr.head, f"origin/{pr.head}"], cwd=path)
    if not checkout.ok:
        raise JevError(f"could not check out {pr.head}: {checkout.err.strip()}")

    merged = git(["merge", "--no-ff", f"origin/{pr.base}",
                  "-m", f"Merge branch '{pr.base}' into {pr.head}"], cwd=path)
    ws = Workspace(path=path, pr=pr)
    if merged.ok:
        return ws                           # GitHub was stale; there is nothing to resolve

    status = git(["diff", "--name-only", "--diff-filter=U"], cwd=path)
    paths = [p for p in status.out.splitlines() if p.strip()]
    declared = _attribute_kinds(path, paths)
    for rel in paths:
        f = path / rel
        try:
            text = f.read_text(encoding="utf-8")
            binary = False
        except (UnicodeDecodeError, OSError):
            text, binary = "", True
        hunks, lines = cls.count_conflict_hunks(text)
        kind = declared.get(rel) or cls.kind_of(
            rel, generated=cfg.generated_paths, fragments=cfg.fragment_paths,
            union=cfg.union_paths, append=cfg.append_paths, binary=binary)
        if kind == cls.APPEND:
            kind = append_kind(path, rel)
        ws.conflicted.append(cls.ConflictFile(path=rel, hunks=hunks, lines=lines, kind=kind))
    ws.merge_failed = True
    return ws


def id_collision(files: list[cls.ConflictFile]) -> bool:
    """Whether the conflict is two branches claiming the same sequential id.

    This is the class the numbering amendment removes at the source; until
    every repo has adopted fragments it is also the single most common
    deterministic conflict, so tier 0 still has to recognise it.
    """
    return any(f.kind == cls.FRAGMENT for f in files) or any(
        f.path.endswith(("features/features.yml", "CHANGELOG.md")) for f in files)


# --------------------------------------------------------------------------- #
# resolution
# --------------------------------------------------------------------------- #
def union_resolve(repo_path: Path, rel: str) -> bool:
    """Take BOTH sides of an append-only file, in order, the way `merge=union` does.

    `git checkout --theirs` would be the one-liner and it is wrong: it keeps the
    incoming side and silently drops ours, which on an append-only list means
    losing every row this branch added. The three merge stages are written out
    and handed to `git merge-file --union`, which is the same algorithm git's
    own union driver uses — so a repo that declared the attribute and one that
    only matches `jev.union_paths` get identical results.
    """
    stages = {}
    for stage, name in ((1, "base"), (2, "ours"), (3, "theirs")):
        blob = git(["show", f":{stage}:{rel}"], cwd=repo_path)
        stages[name] = blob.out if blob.ok else ""
    tmp = repo_path / ".git" / "jev-union"
    tmp.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, text in stages.items():
        paths[name] = tmp / name
        paths[name].write_text(text, encoding="utf-8")
    merged = git(["merge-file", "--union", "-p", str(paths["ours"]), str(paths["base"]),
                  str(paths["theirs"])], cwd=repo_path)
    if not merged.ok and not merged.out:
        return False
    (repo_path / rel).write_text(merged.out, encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    return True


class _UniqueKeyLoader(yaml.SafeLoader):
    """safe_load that refuses a mapping with a duplicate key: PyYAML would keep
    the last one silently, which is exactly how a bad merge of two edits to one
    entry would hide."""


def _unique_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    seen: set = set()
    for key_node, _value in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        seen.add(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)

_DIFF3_BLOCK = re.compile(r"^<<<<<<< [^\n]*\n(?P<ours>.*?)^\|\|\|\|\|\|\| [^\n]*\n(?P<base>.*?)"
                          r"^=======\n(?P<theirs>.*?)^>>>>>>> [^\n]*\n", re.S | re.M)


def append_resolution(repo_path: Path, rel: str) -> tuple[str | None, str]:
    """The resolved text of an append-only list, or None and why not.

    Read from the three merge stages, so the working file (and its markers,
    which tier 1 and 2 would need) is left as it is. Every conflict must be a
    pure insertion on both sides: its base part empty. Then the base branch's
    entries go first and this branch's after them, which is the order the
    merges would have made one after the other. A YAML file must still parse,
    with no duplicate key, and its list entries must not repeat an `id`
    (two branches claiming one id is a numbering question for a person).
    """
    stages = {}
    for stage, name in ((1, "base"), (2, "ours"), (3, "theirs")):
        blob = git(["show", f":{stage}:{rel}"], cwd=repo_path)
        if not blob.ok:
            return None, f"stage {name} is missing (an add/add or delete conflict)"
        stages[name] = blob.out
    tmp = Path(tempfile.mkdtemp(prefix="jev-append-"))
    try:
        files = {}
        for name, text in stages.items():
            files[name] = tmp / name
            files[name].write_text(text, encoding="utf-8")
        merged = git(["merge-file", "--diff3", "-p", str(files["ours"]), str(files["base"]),
                      str(files["theirs"])], cwd=repo_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    text = merged.out
    blocks = list(_DIFF3_BLOCK.finditer(text))
    if not blocks:
        return None, "no conflict block to resolve"
    if any(b.group("base") for b in blocks):
        return None, "a conflict changes or deletes lines, not only adds them"
    out, at = [], 0
    for b in blocks:
        out += [text[at:b.start()], b.group("theirs"), b.group("ours")]
        at = b.end()
    out.append(text[at:])
    resolved = "".join(out)
    if re.search(r"^(<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)( |$)", resolved, re.M):
        return None, "conflict markers remain"
    if rel.endswith((".yml", ".yaml")):
        try:
            data = yaml.load(resolved, Loader=_UniqueKeyLoader)
        except yaml.YAMLError as exc:
            return None, f"the result is not valid YAML: {str(exc).splitlines()[0]}"
        entries = data if isinstance(data, list) else []
        ids = [e.get("id") for e in entries if isinstance(e, dict) and e.get("id") is not None]
        dup = sorted({i for i in ids if ids.count(i) > 1}, key=str)
        if dup:
            return None, f"both sides claim id {dup[0]}"
    return resolved, "pure appends on both sides"


def append_kind(repo_path: Path, rel: str) -> str:
    """APPEND when tier 0 can finish the file, SOURCE when it must escalate."""
    text, _why = append_resolution(repo_path, rel)
    return cls.APPEND if text is not None else cls.SOURCE


#: Compiled at merge from fragments, never edited by a pull request
#: (constitution § 5): main's copy is the answer, as for a main-only file. Only
#: where the repo compiles them — a release-please CHANGELOG.md is not this.
COMPILED_FROM_FRAGMENTS: dict[str, str] = {
    "docs/features/features.yml": "docs/features/features.d",
    "features/features.yml": "features/features.d",
    "CHANGELOG.md": "docs/changelog.d",
}


#: Generator -> the file it writes, for the main-only rule: a file marked
#: `jev-main-only` in .gitattributes is written on main by the post-merge job
#: and never on a pull request branch, so JEV neither regenerates nor
#: --checks it there (tools/jev/generated.py, docs/JEV.md).
GENERATOR_OUTPUTS: dict[str, str] = {
    "tools/gen-catalog.py": "CATALOG.md",
    "tools/docs_index.py": "docs/README.md",
}


def _main_only_generators(repo_path: Path) -> set[str]:
    """Generators whose output this repo declares main-only."""
    from . import generated
    outs = [o for o in GENERATOR_OUTPUTS.values() if (repo_path / o).is_file()]
    main_only = set(generated.main_only_files(repo_path, outs)) if outs else set()
    return {g for g, o in GENERATOR_OUTPUTS.items() if o in main_only}


def resolve_tier0(ws: Workspace, repo_path: Path | None = None) -> tuple[bool, str]:
    """Deterministic resolution: ours + regenerate, main's copy, union or append.

    "Ours" is the head branch, because the merge direction is base-INTO-head:
    for a generated file whatever the generator produces next is the real
    answer either way, so taking a side is only about reaching a tree the
    generator can run in. An append-only file is different — both sides are
    the answer — so it goes through `union_resolve` instead.
    """
    from . import generated
    path = repo_path or ws.path
    notes: list[str] = []
    main_only = set(generated.main_only_files(path, [f.path for f in ws.conflicted]))
    main_only |= {f.path for f in ws.conflicted
                  if f.path in COMPILED_FROM_FRAGMENTS and (path / COMPILED_FROM_FRAGMENTS[f.path]).is_dir()}
    for f in ws.conflicted:
        if f.path in main_only:
            # Main owns it: take the base's copy ("theirs" when base is merged
            # INTO head), so the pull request stops carrying a diff to it.
            res = git(["checkout", "--theirs", "--", f.path], cwd=path)
            if not res.ok:
                return False, f"theirs checkout failed for {f.path}"
            notes.append(f"{f.path}: main's copy (main-only)")
        elif f.kind == cls.APPEND:
            text, why = append_resolution(path, f.path)
            if text is None:
                return False, f"append merge refused for {f.path}: {why}"
            (path / f.path).write_text(text, encoding="utf-8")
            notes.append(f"{f.path}: append (main's entries, then this branch's)")
        elif f.kind == cls.UNION:
            if not union_resolve(path, f.path):
                return False, f"union merge failed for {f.path}"
            notes.append(f"{f.path}: union (both sides)")
        else:
            res = git(["checkout", "--ours", "--", f.path], cwd=path)
            if not res.ok:
                return False, f"ours checkout failed for {f.path}"
            notes.append(f"{f.path}: ours + regenerate")
        git(["add", "--", f.path], cwd=path)

    skip = _main_only_generators(path)
    for marker, argv in REGENERATORS:
        if (path / marker).is_file() and marker not in skip:
            run(argv, cwd=path, timeout=600)
    # No `number apply` here: ids are assigned on main by the post-merge job,
    # never on a pull request branch (amendment 0002). Compiling on the branch
    # would consume its fragments and pick numbers another branch may also pick.
    git(["add", "-A"], cwd=path)
    return True, "; ".join(notes)


def claude_argv(model: str, prompt: str, max_usd: float, max_turns: int) -> list[str]:
    """The headless Claude invocation, capped exactly as the fleet requires.

    Every headless call carries `--max-budget-usd` (AGENTS.md; the caps come
    from `_data/fleet.yml` `budget.jev`), and `--output-format json` is what
    makes `total_cost_usd` readable afterwards — a run whose cost cannot be
    read is a run charged to nobody. This argv never passes through
    headless.run_prefix, so it refuses a cap that bounds nothing itself
    (`inf`, `nan`, 0 or below): load_config refuses one first, and this is
    the last line before claude.

    The tools are granted explicitly (`MODEL_ALLOWED_TOOLS`, `--tools` limited
    to their families, headless.DENY_TOOLS on top) under `--permission-mode
    dontAsk` and `--permission-prompts none`, the loop runner's conventions
    (tools/jev/headless.py), and the operator's MCP servers are not loaded
    (`--strict-mcp-config` with an empty config). Every variadic option
    (`--tools`, `--allowedTools`, `--disallowedTools`, `--mcp-config`) carries
    ONE comma-joined value and comes before `--model`, so the positional
    prompt always follows a single-value option and is never read as one more
    tool name.

    The attempt runs in a clone of the pull request's own branch, so nothing
    in that clone may run: `--setting-sources user` leaves its
    `.claude/settings.json` and `settings.local.json` unread (their hooks,
    permissions and env), and `--settings` with `disableAllHooks` turns off
    every hook that is left, the operator's included — as the loop runner's
    settings document does (headless.py). `-p` skips the workspace trust
    dialog, so before this a SessionStart or Stop hook on the PR's branch ran
    on the operator's machine (seen 2026-11-30: a clone's SessionEnd hook
    tried to run `ruby`).
    """
    cap = finite_usd(max_usd, "the --max-budget-usd cap of a JEV conflicts attempt")
    return ["claude", "-p", "--output-format", "json",
            "--tools", ",".join(headless.tool_families(MODEL_ALLOWED_TOOLS)),
            "--allowedTools", ",".join(MODEL_ALLOWED_TOOLS),
            "--disallowedTools", ",".join(headless.DENY_TOOLS),
            "--permission-mode", "dontAsk",
            "--permission-prompts", "none",
            "--strict-mcp-config", "--mcp-config", headless.EMPTY_MCP,
            "--setting-sources", "user",
            "--settings", NO_HOOKS_SETTINGS,
            "--disable-slash-commands",
            "--no-session-persistence",
            "--model", model,
            "--max-turns", str(max_turns), "--max-budget-usd", f"{cap:g}", prompt]


def cli_usage(payload: dict) -> dict:
    """Turns and tokens of one headless run, from the CLI's JSON envelope (`num_turns`, `usage`). Input
    counts what the model was sent, cached or not: a local server reports no cache, a hosted one bills
    cached input separately, and the eval runner compares the two on what was read."""
    raw = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}

    def n(key: str) -> int:
        value = raw.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    turns = payload.get("num_turns")
    return {"turns": turns if isinstance(turns, int) and not isinstance(turns, bool) else 0,
            "input": n("input_tokens") + n("cache_read_input_tokens") + n("cache_creation_input_tokens"),
            "output": n("output_tokens")}


def _denials(payload: dict) -> str:
    """The permission denials a run reports, as one short clause ('' for none).

    A denied Edit does not fail a headless run — it ends `success` with the
    work undone — so the count goes into the attempt's detail, and from there
    into the ledger's reason, rather than being read as a clean attempt.
    """
    raw = payload.get("permission_denials")
    if isinstance(raw, list):
        count = len(raw)
        names = sorted({str(d.get("tool_name")) for d in raw if isinstance(d, dict) and d.get("tool_name")})
    else:
        try:
            count, names = int(raw or 0), []
        except (TypeError, ValueError):
            count, names = 0, []
    if count <= 0:
        return ""
    return f"{count} permission denial(s)" + (f" ({', '.join(names[:4])})" if names else "")


def _prompt(ws: Workspace, triage: cls.Triage) -> str:
    files = "\n".join(f"- {f.path} ({f.kind}, {f.hunks} hunk(s), {f.lines} conflicted line(s))"
                      for f in ws.conflicted)
    return (
        f"You are resolving a git merge conflict in {ws.pr.repo} pull request "
        f"#{ws.pr.number} ({ws.pr.title!r}).\n"
        f"The working tree at {ws.path} is mid-merge: branch '{ws.pr.base}' has been merged "
        f"into '{ws.pr.head}' and git has left conflict markers.\n\n"
        f"Conflicted files:\n{files}\n\n"
        "Resolve every conflict so that BOTH sides' intent is preserved. Rules:\n"
        "1. Never delete another branch's work to make the conflict go away.\n"
        "2. Never edit a generated file by hand — regenerate it with its generator.\n"
        "3. Do not change anything outside the conflicted files.\n"
        "4. Leave no conflict marker and no stray whitespace error behind.\n"
        "5. Do not commit, do not push, do not merge the pull request. Stage your work "
        "with `git add` and stop.\n\n"
        f"Triage: {triage.reason}")


def resolve_with_model(cfg: JevConfig, ws: Workspace, triage: cls.Triage, tier: str,
                       runner=run) -> tuple[bool, float, str, str]:
    """Hand the conflicted tree to a model. Returns (ok, usd, model, detail).

    The cost is read from the CLI's own JSON (`total_cost_usd`), which is the
    figure the fleet ledger calls `reported`. When the payload cannot be parsed
    the attempt is still charged — at the tier's cap, flagged `estimated` by
    the caller — because an unreadable run is the one most likely to have been
    expensive.

    Before any spend the CLI's version is read through the same runner: one
    older than headless.MIN_CLI rejects `--permission-prompts`, so the tier is
    refused at $0 rather than charged for an argument error.
    """
    policy = cfg.tier(tier)
    if not policy.model:
        return False, 0.0, "", f"no model configured for {tier}"
    # A local tier (§ 30.3) talks to the node's pinned model through the same
    # capped argv, in an environment built from scratch: no credential, no
    # inherited ANTHROPIC_*/CLAUDE_CODE_* setting, the Ollama endpoint added.
    # Its spend is $0 metered whatever the CLI's list-price estimate says.
    local = policy.provider == "local"
    kw: dict = {}
    if local:
        pin = cfg.pin(tier)
        if pin is None:
            return False, 0.0, policy.model, f"{tier}: {policy.model} has no pin in ai_models.local"
        kw = {"env": local_env(pin, tier=tier), "inherit_env": False}
    probe = runner(["claude", "--version"], cwd=ws.path, timeout=60, **kw)
    if probe.code == 127:
        return False, 0.0, policy.model, "the `claude` CLI is not installed"
    version = headless.parse_version(probe.out)
    if not headless.at_least(version):
        return False, 0.0, policy.model, (f"the `claude` CLI is {headless.version_str(version) or 'unreadable'}; "
                                          f"this tier needs {headless.version_str(headless.MIN_CLI)} or later")
    argv = claude_argv(policy.model, _prompt(ws, triage), policy.max_usd, policy.max_turns)
    res = runner(argv, cwd=ws.path, timeout=1800, **kw)
    usd, detail, denied = 0.0, "", ""
    ws.session, ws.usage = "", {}
    try:
        payload = json.loads(res.out or "{}")
        if not isinstance(payload, dict):
            raise TypeError("the CLI payload is not an object")
        # The CLI's session id is the `session.id` its OTel spans carry in Phoenix: the ledger row
        # keeps it, and `dash observe evaluate` joins the row's outcome onto that session.
        ws.session = str(payload.get("session_id") or "")
        ws.usage = cli_usage(payload)
        usd = float(payload.get("total_cost_usd") or 0.0)
        detail = str(payload.get("subtype") or payload.get("result") or "")[:200]
        if not res.ok or payload.get("is_error"):
            # A failed run can still say `subtype: success` (the conversation ended; the run did not):
            # five shadow rows on 2026-11-30 read "shadow of tier1: success" and said nothing else.
            # The ledger gets the exit code and what the CLI said went wrong.
            errors = payload.get("errors")
            said = "; ".join(map(str, errors)) if isinstance(errors, list) and errors else payload.get("result")
            detail = f"{detail or 'error'} (exit {res.code}): {str(said or res.err).strip()}"[:200]
        denied = _denials(payload)
    except (ValueError, TypeError):
        usd, detail = policy.max_usd, "unparseable CLI output; charged at the tier cap"
    if local:
        usd = 0.0
    if res.code == 127:
        return False, 0.0, policy.model, "the `claude` CLI is not installed"
    detail = detail or ("ok" if res.ok else res.err.strip()[:200])
    if res.ok:
        staged = stage_resolved(ws)
        if staged:
            detail = f"{detail}; staged by JEV: {', '.join(staged)}"
    return res.ok, usd, policy.model, f"{detail}; {denied}" if denied else detail


def stage_resolved(ws: Workspace) -> list[str]:
    """`git add` every conflicted file the model left free of conflict markers
    but unstaged, after any model tier. Deterministic work a script does (JEV's
    tier 0 principle): in the jev-tier1-local eval set the local model wrote
    correct resolutions and then forgot the `git add` the prompt asks for, and
    run side by side on the same cases hosted Haiku did the same (2026-11-30),
    so a correct resolution failed validation and climbed to a dearer tier.
    A file that still has a marker is left
    unstaged, and validate() judges everything staged here exactly as it judges
    a model's own `git add`. Returns the paths it staged."""
    unmerged = set(git(["diff", "--name-only", "--diff-filter=U"], cwd=ws.path).out.split())
    staged: list[str] = []
    for f in ws.conflicted:
        path = ws.path / f.path
        if f.path not in unmerged or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(MARKER_RX.match(line) for line in text.splitlines()):
            continue
        if git(["add", "--", f.path], cwd=ws.path).ok:
            staged.append(f.path)
    return staged


#: What a local tier's environment never carries over from the parent: every
#: credential the loop runner keeps from an agent, and every setting that would
#: point the CLI somewhere else or change its limits.
_LOCAL_DROP_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_", "OTEL_")


#: The one OTEL_* variable a local tier DOES carry, built here and never inherited:
#: the resource labels Claude Code attaches to every metric datapoint, event and
#: span it exports, so the node's local-tier sessions can be told from any other
#: session in Prometheus, Elasticsearch and Phoenix (the same keys ai-run sets on
#: the loop runner's sessions, ai_activity.telemetry_attributes). The exporter
#: endpoint itself stays out of this environment: Claude Code reads it from the
#: user's ~/.claude/settings.json (`dash observe claude enable`), which is why
#: the local tier's spans reached the collector at all (docs/OBSERVABILITY.md).
TELEMETRY_ENV = "OTEL_RESOURCE_ATTRIBUTES"
_LABEL_RX = re.compile(r"[^a-z0-9._/:-]+")


def telemetry_label(value: str) -> str:
    """One label value in the form OTEL_RESOURCE_ATTRIBUTES allows: lowercase, no
    spaces, commas, quotes, semicolons, backslashes or `=`."""
    return re.sub(r"-{2,}", "-", _LABEL_RX.sub("-", str(value or "").strip().lower())).strip("-")[:80]


def telemetry_attributes(tier: str) -> str:
    """The labels of one local-tier session: the fleet source, the call site and the tier."""
    pairs = {"fleet.source": "jev-conflicts", "fleet.call_site": "local", "fleet.tier": telemetry_label(tier),
             "fleet.cost_source": "local"}
    return ",".join(f"{k}={v}" for k, v in pairs.items() if v)


def local_env(pin: LocalPin, environ: dict | None = None, tier: str = "tier1_local") -> dict[str, str]:
    """The WHOLE environment of a local-tier `claude -p` (run with
    inherit_env=False): the parent's minus every credential in
    headless.SECRET_ENV and every ANTHROPIC_*/CLAUDE_CODE_*/OTEL_* variable,
    plus the pinned endpoint and the context limits that keep Claude Code from
    assuming a 1M window and a 32k output reserve for an unknown model (with
    those defaults a multi-turn session never fit a 32k window and every
    attempt ended "Autocompact is thrashing"), plus the telemetry labels that
    name the session as this tier's (TELEMETRY_ENV; never an exporter setting)."""
    src = os.environ if environ is None else environ
    env = {k: v for k, v in src.items()
           if k not in headless.SECRET_ENV and not k.startswith(_LOCAL_DROP_PREFIXES)}
    env.update({
        "ANTHROPIC_BASE_URL": pin.endpoint,
        "ANTHROPIC_AUTH_TOKEN": "ollama",          # Ollama ignores it; the CLI needs one
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(pin.context),
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(pin.output),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        TELEMETRY_ENV: telemetry_attributes(tier),
    })
    return env


def local_pin_problem(pin: LocalPin, fetch=None) -> str | None:
    """Why the node's served model is not the pinned one, or None when it is.

    § 30.3 pins a local model by exact tag AND digest: the served manifest
    digest must equal `digest`, and the weights blob its Modelfile names must
    equal `weights`. Read from Ollama's own API on the pinned loopback
    endpoint; `fetch(path, body)` is a seam tests replace."""
    def _http(path: str, body: dict | None) -> dict:
        req = urllib.request.Request(pin.endpoint + path, method="POST" if body is not None else "GET",
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - loopback endpoint from the pin
            return json.loads(resp.read() or b"{}")

    get = fetch or _http
    try:
        tags = get("/api/tags", None)
        show = get("/api/show", {"model": pin.tag})
    except (OSError, ValueError) as exc:
        return f"the local model endpoint {pin.endpoint} did not answer ({exc})"
    served = next((m for m in (tags.get("models") or []) if m.get("name") == pin.tag), None)
    if served is None:
        return f"{pin.tag} is not served at {pin.endpoint} (rebuild it from its Modelfile)"
    if "sha256:" + str(served.get("digest") or "") != pin.digest:
        return f"{pin.tag} is served with digest sha256:{str(served.get('digest'))[:12]}…, not the pinned {pin.digest[:19]}…"
    weights = pin.weights.replace("sha256:", "sha256-")
    if weights not in str(show.get("modelfile") or ""):
        return f"{pin.tag}'s weights are not the pinned {pin.weights[:19]}…"
    return None


def _reset_trial_merge(ws: Workspace, pr: PullRequest, *, clean: bool = False) -> None:
    """Back to the trial merge every tier starts from: abort, re-check-out the
    head and merge the base in again. `clean` also removes untracked files, so
    nothing a shadow created can ride along into the next tier's commit."""
    git(["merge", "--abort"], cwd=ws.path)
    git(["checkout", "-B", pr.head, f"origin/{pr.head}"], cwd=ws.path)
    if clean:
        remove_untracked(ws.path)
    git(["merge", "--no-ff", f"origin/{pr.base}", "-m", f"Merge branch '{pr.base}' into {pr.head}"], cwd=ws.path)


def remove_untracked(repo_path: Path) -> list[str]:
    """What `git clean -f` would remove, done here: `clean` is not one of the
    git commands JEV issues (common._GIT_ALLOWED fails closed), and calling it
    raised JevError after every shadow attempt on the fleet's real pull
    requests (2026-11-30), which in resolve() would have aborted the very tier
    the shadow ran beside. Only paths git itself lists as untracked and not
    ignored are touched; each is unlinked without following a link, and one
    whose directory resolves outside the clone is left alone. Empty
    directories stay: git neither lists nor commits them. Returns the paths."""
    out = git_bytes(["ls-files", "-z", "--others", "--exclude-standard"], cwd=repo_path)
    if not out:
        return []
    root = repo_path.resolve()
    removed: list[str] = []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        rel = os.fsdecode(raw)
        target = repo_path / rel
        parent = target.parent.resolve()
        if parent != root and root not in parent.parents:
            continue
        if target.is_symlink() or target.is_file():
            target.unlink()
            removed.append(rel)
    return removed


def shadow_attempt(cfg: JevConfig, ws: Workspace, pr: PullRequest, triage: cls.Triage, shadow: str,
                   baseline, led: Ledger, *, dry_run: bool = False, runner=run, fetch=None) -> str:
    """Run a shadow tier beside the tier it shadows, on the same trial merge.

    It resolves, is validated exactly as a real tier is, and is recorded —
    outcome `shadow-pass` or `shadow-fail`, cost_source `local`, $0 — then the
    tree goes back to the trial merge, untracked files included. It never
    commits, never pushes, and is never an attempt (Ledger.attempts counts
    resolved and failed only), so the real tier sees exactly what it would have
    seen without it. A shadow that cannot run (a runner, a missing or
    mismatched pin, a dry run) writes no row: a run that attempts nothing
    writes nothing. Returns one note for the resolution's reason."""
    target = cfg.shadow_tiers.get(shadow, "?")
    if on_runner():
        return f"{shadow}: not run on a runner (a node-local tier)"
    pin = cfg.pin(shadow)
    if pin is None:
        return f"{shadow}: not run — its model has no ai_models.local pin"
    if dry_run:
        return f"{shadow}: would shadow {target} with {pin.tag} ($0, local)"
    problem = local_pin_problem(pin, fetch)
    if problem:
        return f"{shadow}: not run — {problem}"
    prior = ws.session
    done, _usd, model, detail = resolve_with_model(cfg, ws, triage, shadow, runner=runner)
    good, problems = False, []
    if done:
        if baseline is not None:
            baseline.waived.clear()
        good, problems = validate(ws.path, [f.path for f in ws.conflicted], baseline)
    outcome = "shadow-pass" if done and good else "shadow-fail"
    why = detail if not done else ("validated" if good else "validation failed — " + "; ".join(problems))
    led.append(Resolution(repo=pr.repo, pr=pr.number, tier=shadow, outcome=outcome, model=model,
                          cost_usd=0.0, cost_source="local", files=triage.file_count,
                          lines=triage.line_count, reason=f"shadow of {target}: {why}"[:400],
                          session=ws.session))
    _reset_trial_merge(ws, pr, clean=True)
    ws.session = prior  # the shadow's session is its row's; a later escalation must not inherit it
    return f"{shadow}: {outcome} ({why[:120]})"


def _merge_parents(repo_path: Path) -> list[str]:
    """HEAD, and MERGE_HEAD while a merge is in progress: the two sides whose
    own content a resolution may legitimately carry."""
    refs = ["HEAD"]
    if git(["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=repo_path).ok:
        refs.append("MERGE_HEAD")
    return refs


def _touched_paths(repo_path: Path, conflicted: Iterable[str] = ()) -> list[str]:
    """Every path the merge or its resolution changed: the conflicted files,
    whatever differs from HEAD in the index or the tree, and untracked files.
    NUL-separated and read as bytes, so no path is quoted or mis-decoded."""
    paths = {p for p in conflicted if p}
    for args in (["diff", "--name-only", "-z", "HEAD"], ["diff", "--name-only", "-z", "--cached"],
                 ["diff", "--name-only", "-z", "--diff-filter=U"],
                 ["ls-files", "-z", "--others", "--exclude-standard"]):
        out = git_bytes(args, cwd=repo_path)
        if out:
            paths.update(os.fsdecode(p) for p in out.split(b"\0") if p)
    return sorted(paths)


def _marker_lines(data: bytes) -> set[str]:
    return {line for line in data.decode("utf-8", "replace").splitlines() if MARKER_RX.match(line)}


def leftover_markers(repo_path: Path, conflicted: Iterable[str] = ()) -> list[str]:
    """The touched files that still hold a conflict marker neither parent has.

    Scoped twice, because a whole-tree sweep cannot tell a leftover from
    content: only files the merge touched are read (an untouched file was
    clean on both parents), and in those a marker-shaped line counts only if
    that exact line is in neither the HEAD nor the MERGE_HEAD version of the
    file. A reStructuredText heading underlined with exactly seven `=`, or an
    article that quotes a conflict on purpose, is pre-existing content on a
    parent and never fails validation; the `<<<<<<< HEAD` / `>>>>>>> main`
    lines git writes are in neither parent, so a real leftover still does.
    """
    parents = _merge_parents(repo_path)
    found: list[str] = []
    for rel in _touched_paths(repo_path, conflicted):
        path = repo_path / rel
        if path.is_symlink() or not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data:
            continue
        lines = _marker_lines(data)
        if not lines:
            continue
        known: set[str] = set()
        for ref in parents:
            blob = git_bytes(["show", f"{ref}:{rel}"], cwd=repo_path)
            if blob and b"\0" not in blob:
                known |= _marker_lines(blob)
        if lines - known:
            found.append(rel)
    return found


#: `git diff --check`'s report line: `<path>:<line>: <problem>`; the offending
#: content follows on lines that start with `+`.
_CHECK_LINE = re.compile(r"^(?!\+).+:\d+: (?P<problem>.+)$")


def _whitespace_errors(args: list[str], repo_path: Path) -> list[str]:
    """`git diff --check` problems other than a conflict marker.

    git reports a marker-shaped line as "leftover conflict marker" wherever the
    diff adds one — including a seven-`=` RST underline or a quoted conflict
    the base branch brought in, which is the parent's content, not a leftover.
    Markers are `leftover_markers`' to judge (scoped to the merge, compared
    with both parents); this keeps every other problem `--check` reports.
    """
    res = git(args, cwd=repo_path)
    problems = [m.group("problem") for m in map(_CHECK_LINE.match, res.out.splitlines()) if m]
    if not problems and res.out.strip():
        problems = [res.out.strip().splitlines()[0]]      # an unparsed report still fails closed
    return [p for p in problems if p.strip() != "leftover conflict marker"]


#: A named failure in a validator's output: `tools/run-all-tests.sh` prints
#: `[FAIL] <label>`, `tools/check-drift.sh` prints `✗ <what>`.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_FAIL_LINE = re.compile(r"^\s*(?:\[FAIL\]|✗)\s+(?P<what>\S.*?)\s*$")
_FAIL_SUMMARIES = ("One or more checks failed.",)
#: (repository, base commit, validator) -> (passed, the failures it named).
#: Kept for the life of the process, so one sweep runs a base's validator once
#: however many of that repo's pull requests need it.
_BASELINES: dict[tuple[str, str, str], tuple[bool, frozenset[str]]] = {}


def failure_signature(text: str) -> frozenset[str]:
    """The checks a validator's output names as failed, colour stripped, without its closing summary line."""
    names = set()
    for line in _ANSI.sub("", text).splitlines():
        m = _FAIL_LINE.match(line)
        if m and m.group("what") not in _FAIL_SUMMARIES:
            names.add(m.group("what"))
    return frozenset(names)


def on_runner() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


@dataclass
class Baseline:
    """What the base branch already fails, on this host.

    A resolution used to be judged by whether the repository's checks passed
    on the merged tree. On a host where a check fails on the base branch
    itself, every resolution was discarded, whatever it did: the hub's
    `tools/run-all-tests.sh` fails on a clean `main` on the maintainer's Mac
    (a local shellcheck's style findings; the fleet smoke check wanting
    project stacks up), so the local model tiers resolved 0 of 6 conflicts and
    the engine paid a second tier to fail the same way (2026-11-07 to 11-10).

    The question that matters is whether the RESOLUTION broke something. So a
    check that fails on the merged tree is run once more on the base commit, in
    a detached worktree of the same scratch clone (same host, same tools, no
    merge). It is excused only when the base fails it too AND the merged tree
    names no failure the base does not. It runs only when a check has already
    failed, so a healthy repository pays nothing.
    """
    repo_path: Path
    base_ref: str
    repo: str = ""
    waived: list[str] = field(default_factory=list)

    def base_sha(self) -> str:
        res = git(["rev-parse", self.base_ref], cwd=self.repo_path)
        return res.out.strip() if res.ok else ""

    def result(self, marker: str, argv: list[str]) -> tuple[bool, frozenset[str]] | None:
        """(passed, named failures) of one validator on the base commit; None when the base cannot be checked out."""
        sha = self.base_sha()
        if not sha:
            return None
        key = (self.repo or str(self.repo_path), sha, marker)
        if key not in _BASELINES:
            tree = Path(tempfile.mkdtemp(prefix="jev-base-")) / "tree"
            try:
                added = git(["worktree", "add", "--detach", str(tree), sha], cwd=self.repo_path)
                if not added.ok:
                    return None
                res = run(argv, cwd=tree, timeout=1800, env={"JEV_SPANS_ADVISORY": "1"})
                _BASELINES[key] = (res.ok, failure_signature(f"{res.out}\n{res.err}"))
            finally:
                git(["worktree", "remove", "--force", str(tree)], cwd=self.repo_path)
                shutil.rmtree(tree.parent, ignore_errors=True)
        return _BASELINES[key]

    def excuses(self, marker: str, argv: list[str], failing: frozenset[str]) -> tuple[bool, frozenset[str]]:
        """(excused, the failures that are new). Excused only when the base fails the same check and nothing is new."""
        base = self.result(marker, argv)
        if base is None or base[0]:
            return False, failing
        new = failing - base[1] if failing and base[1] else frozenset()
        if new:
            return False, new
        named = ", ".join(sorted(base[1]))[:120]
        self.waived.append(f"{marker} fails on {self.base_ref} too" + (f" ({named})" if named else ""))
        return True, frozenset()


def validate(repo_path: Path, conflicted: Iterable[str] = (),
             baseline: Baseline | None = None) -> tuple[bool, list[str]]:
    """Prove the resolution before it is pushed. Two universal checks, then the repo's own.

    `git diff --check` and a conflict-marker sweep are not optional extras:
    a model that "resolved" a conflict by leaving `<<<<<<<` in place produces
    a tree that builds in some languages and is wrong in all of them. The
    sweep reads only what the merge touched (`leftover_markers`; `conflicted`
    names the files git conflicted on, for a caller that has them), and owns
    the marker verdict: `--check`'s own marker report is set aside for it.

    With a `baseline`, a repo check that fails here is counted only when the
    base branch passes it, or when the merged tree names a failure the base
    does not (`Baseline`); what was excused is left in `baseline.waived`. The
    universal checks are never excused.
    """
    problems: list[str] = []
    leftovers = leftover_markers(repo_path, conflicted)
    if leftovers:
        problems.append("conflict markers remain in: " + ", ".join(leftovers[:10]))
    if _whitespace_errors(["diff", "--check", "HEAD"], repo_path):
        problems.append("git diff --check reports whitespace errors")
    if _whitespace_errors(["diff", "--check", "--cached"], repo_path):
        problems.append("git diff --check --cached reports whitespace errors")
    unresolved = git(["diff", "--name-only", "--diff-filter=U"], cwd=repo_path)
    if unresolved.out.strip():
        problems.append("unmerged paths remain: " + ", ".join(unresolved.out.split()[:10]))
    skip = _main_only_generators(repo_path)
    for marker, argv in VALIDATORS:
        if not (repo_path / marker).is_file() or marker in skip:
            continue
        # A generated SPAN is regenerated on main after merge, so a stale one
        # is not a reason to discard a resolution (docs/JEV.md).
        res = run(argv, cwd=repo_path, timeout=1800, env={"JEV_SPANS_ADVISORY": "1"})
        if res.ok:
            continue
        failing = failure_signature(f"{res.out}\n{res.err}")
        if baseline is not None:
            excused, failing = baseline.excuses(marker, argv, failing)
            if excused:
                continue
        # Name what failed. The last line of a long report is its summary ("OK", a count), which is
        # how a ledger row came to read "tools/run-all-tests.sh failed: OK".
        text = (res.err or res.out).strip()
        detail = "; ".join(sorted(failing))[:160] or (text.splitlines()[-1][:160] if text else "")
        problems.append(f"{marker} failed: {detail}" if detail else f"{marker} failed")
    return not problems, problems


def commit_and_push(ws: Workspace, message: str) -> tuple[bool, str]:
    """Record the merge and push it to the pull request's own branch.

    A merge commit, never a rebase and never `--force`: the pull request's
    history belongs to whoever opened it, and a force-push would discard review
    comments anchored to the commits it replaces.
    """
    git(["add", "-A"], cwd=ws.path)
    committed = git(["commit", "--no-verify", "-m", message], cwd=ws.path)
    if not committed.ok and "nothing to commit" not in (committed.out + committed.err):
        return False, committed.err.strip() or committed.out.strip()
    pushed = git(["push", "origin", f"HEAD:refs/heads/{ws.pr.head}"], cwd=ws.path)
    return pushed.ok, (pushed.err.strip() or "pushed")


def escalate(cfg: JevConfig, pr: PullRequest, triage: cls.Triage, extra: str = "",
             dry_run: bool = False) -> None:
    """Label the pull request for a human and leave the triage report behind."""
    body = (f"### JEV conflict triage\n\n{triage.report()}\n"
            f"{extra}\n\nJEV does not resolve this one. It never merges, never force-pushes and "
            f"never uses `--admin`; a human owns it from here. Remove the "
            f"`{cfg.needs_human_label}` label to let JEV look again.\n")
    if dry_run:
        print(body)
        return
    gh(["pr", "comment", str(pr.number), "--repo", pr.repo, "--body", body])
    gh(["label", "create", cfg.needs_human_label, "--repo", pr.repo, "--color", "B60205",
        "--description", "JEV could not resolve this conflict", "--force"])
    gh(["pr", "edit", str(pr.number), "--repo", pr.repo, "--add-label", cfg.needs_human_label])


# --------------------------------------------------------------------------- #
# the ladder
# --------------------------------------------------------------------------- #
def deferred(pr: PullRequest, triage: cls.Triage, tiers: list[str], notes: list[str] | None = None) -> Resolution:
    """A conflict this host won't spend a model on, left for a local session. It
    is not a human's yet, so it gets no label and no comment; the only ledger row
    it may get is the CI memo `resolve` writes when tier 0 failed validation.
    The notes of the tiers this host did try (tier 0's failed validators) ride on
    the reason, so the log and the ledger say why the script tier was rejected."""
    reason = f"needs {tiers[0]}, which runs in a local session (tools/dash conflicts sweep)"
    if notes:
        reason += " — " + "; ".join(notes)
    return Resolution(repo=pr.repo, pr=pr.number, tier=tiers[0], outcome="deferred", cost_source="no-spend",
                      files=triage.file_count, lines=triage.line_count, reason=reason[:400])


# --------------------------------------------------------------------------- #
# the CI deferral memo (bamr87/bamr87#1131)
# --------------------------------------------------------------------------- #
#: a path absent on the base side (deleted there, or a lookup that failed) keys as this
MISSING_BLOB = "-"


def memo_key(blobs: dict[str, str]) -> str:
    """The digest of the base-side blob ids of the conflicted paths. It survives the
    daily data and submodule commits on the base (they do not touch these paths) and
    changes as soon as the base changes a file that is actually in conflict; the
    head commit is the other half of the memo, kept beside it as `head_sha`."""
    text = "".join(f"{path}\t{blobs.get(path) or MISSING_BLOB}\n" for path in sorted(blobs))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def local_base_blobs(ws: Workspace, pr: PullRequest) -> dict[str, str]:
    """The base-side blob id of each conflicted path, read from the trial merge's clone."""
    out: dict[str, str] = {}
    for f in ws.conflicted:
        res = git(["rev-parse", "--verify", "--quiet", f"origin/{pr.base}:{f.path}"], cwd=ws.path)
        out[f.path] = res.out.strip() if res.ok and res.out.strip() else MISSING_BLOB
    return out


def remote_base_blobs(pr: PullRequest, paths: Iterable[str]) -> dict[str, str] | None:
    """The same ids read through the contents API, before anything is cloned: one
    call per path. None when a lookup fails for any reason other than the path being
    absent, so an unreadable answer never counts as a match."""
    out: dict[str, str] = {}
    for path in paths:
        res = gh(["api", f"repos/{pr.repo}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(pr.base)}",
                  "--jq", "if type == \"object\" then .sha else \"\" end"])
        if res.ok and res.out.strip():
            out[path] = res.out.strip()
        elif "Not Found" in (res.err or "") or "HTTP 404" in (res.err or ""):
            out[path] = MISSING_BLOB
        else:
            return None
    return out


def memoised_deferral(pr: PullRequest, led: Ledger) -> Resolution | None:
    """On a runner, the deferral a previous run recorded for this exact head and key,
    returned before `trial_merge` clones anything. A changed head or a changed key
    finds nothing, and tier 0 runs again. Local sessions never consult it."""
    if not on_runner() or not pr.head_sha:
        return None
    row = led.memo(pr.repo, pr.number, pr.head_sha)
    if row is None:
        return None
    paths = [str(p) for p in (row.get("memo_paths") or [])]
    blobs = remote_base_blobs(pr, paths) if paths else None
    if blobs is None or memo_key(blobs) != row.get("memo_key"):
        return None
    reason = (f"memoised: tier 0 already failed validation at {pr.head_sha[:12]} with the same base-side "
              f"conflicted files — {row.get('reason') or ''}")
    return Resolution(repo=pr.repo, pr=pr.number, tier=str(row.get("tier") or cls.TIER1), outcome="deferred",
                      cost_source="no-spend", files=int(row.get("files") or 0), lines=int(row.get("lines") or 0),
                      reason=reason[:400], head_sha=pr.head_sha, memo_key=str(row.get("memo_key")),
                      memo_paths=paths)


def gate_for_review(pr: PullRequest, tier: str, own_gate: bool = False) -> None:
    """A model chose how two changes fit together, which is a non-trivial conflict
    resolution, so a second reader reads it before an agent merges it (§ 12.7, § 12.8)."""
    if own_gate:
        gh(["label", "create", GATE_LABEL, "--repo", pr.repo, "--color", "B60205",
            "--description", "Needs Amr's decision", "--force"])
        gh(["pr", "edit", str(pr.number), "--repo", pr.repo, "--add-label", GATE_LABEL])
        gh(["pr", "comment", str(pr.number), "--repo", pr.repo, "--body",
            f"JEV resolved this PR's merge conflicts with a model ({tier}) and validated the result with the repo's own "
            f"checks. This repo's constitution keeps such a resolution with the maintainer: the merge commit is the one to read."])
        return
    gh(["label", "create", REVIEW_LABEL, "--repo", pr.repo, "--color", "FBCA04",
        "--description", "A session that wrote none of it reads it before an agent merges it", "--force"])
    gh(["pr", "edit", str(pr.number), "--repo", pr.repo, "--add-label", REVIEW_LABEL])
    gh(["pr", "comment", str(pr.number), "--repo", pr.repo, "--body",
        f"JEV resolved this PR's merge conflicts with a model ({tier}) and validated the result with the repo's own "
        f"checks. A model chose how the two sides fit, so this needs a second read before an agent merges it (§ 12.8): "
        f"start with the merge commit, and take the `{REVIEW_LABEL}` label off when the read is recorded here."])


def sweep(cfg: JevConfig, repos: list[str] | None, *, dry_run: bool = False, scheduled: bool = False,
          ledger: Ledger | None = None, say=print) -> dict:
    """One pass over every conflicting PR: what a local session runs. A failure on
    one PR never stops the rest: an unreachable repo is no reason to leave the
    other conflicts sitting there."""
    led = ledger if ledger is not None else Ledger.load()
    tally: dict[str, int] = {}
    switch = sprint_switch(scheduled)
    for pr in scan(cfg, repos):
        try:
            res = resolve(cfg, pr, dry_run=dry_run, scheduled=scheduled, ledger=led, switch=switch)
            outcome, line = res.outcome, f"{res.outcome} at {res.tier} (${res.cost_usd:.2f}): {res.reason}"
        except (JevError, OSError, subprocess.SubprocessError) as exc:
            outcome, line = "error", str(exc)[:300]
        tally[outcome] = tally.get(outcome, 0) + 1
        say(f"{pr.ref}: {line}")
    say("swept: " + (", ".join(f"{n} {k}" for k, n in sorted(tally.items())) or "nothing is conflicting"))
    return tally


def sprint_switch(scheduled: bool):
    """The expedite sprint's switch for this process, read at most once and only
    for a pull request in the active sprint's repositories (tools/jev/sprints.py)."""
    return sp.once(lambda: sp.read_switch(scheduled=scheduled, reader=sp.gh_reader(hub_repo())))


def resolve(cfg: JevConfig, pr: PullRequest, *, dry_run: bool = False, scheduled: bool = False,
            ledger: Ledger | None = None, workdir: Path | None = None, switch=None) -> Resolution:
    """Triage one pull request and climb the tier ladder until something sticks.

    A tier that fails validation is DISCARDED (`git merge --abort`) rather than
    pushed and fixed later: a half-resolved merge commit on somebody's branch is
    worse than the conflict it replaced, because the conflict is at least
    honest about needing attention.

    In an active expedite sprint's repositories (`budget.sprints`), the sprint's
    switch stops JEV outright, tier 0 included, and tiers 1 and 2 run only while
    the sprint's ceiling can absorb the tier's full cap: past it the conflict
    goes to `jev:needs-human` (constitution § 27.3).
    """
    led = ledger if ledger is not None else Ledger.load()
    budget = budget_state(cfg, led, scheduled=scheduled)
    ok, why = eligible(cfg, pr)
    if not ok:
        return Resolution(repo=pr.repo, pr=pr.number, tier="none", outcome="skipped",
                          cost_source="no-spend", reason=why)
    off = sp.switched_off(cfg.sprints, repo=pr.repo, now=sp.now_utc(), switch=switch or sprint_switch(scheduled))
    if off is not None:
        return Resolution(repo=pr.repo, pr=pr.number, tier="none", outcome="skipped",
                          cost_source="no-spend", reason=off.reason)

    memo = memoised_deferral(pr, led)
    if memo is not None:
        return memo

    ws = trial_merge(cfg, pr, workdir)
    try:
        if not ws.merge_failed:
            return Resolution(repo=pr.repo, pr=pr.number, tier=cls.TIER0, outcome="resolved",
                              cost_source="no-spend",
                              reason="the trial merge was clean — GitHub's mergeable state was stale")
        t1, t2 = cfg.tier(cls.TIER1), cfg.tier(cls.TIER2)
        triage = cls.classify(
            ws.conflicted, attempts=led.attempts(pr.repo, pr.number),
            id_collision=id_collision(ws.conflicted),
            squash_only=False, budget_exhausted=budget.exhausted,
            max_attempts=cfg.max_attempts,
            tier1_max_files=t1.max_files or 3, tier1_max_lines=t1.max_lines or 40,
            tier2_max_files=t2.max_files or 15, tier2_max_lines=t2.max_lines or 400)

        if triage.tier == cls.TIER3:
            escalate(cfg, pr, triage, dry_run=dry_run)
            return Resolution(repo=pr.repo, pr=pr.number, tier=cls.TIER3, outcome="escalated",
                              cost_source="no-spend", files=triage.file_count,
                              lines=triage.line_count, reason=triage.reason)

        reachable = [t for t in (cls.TIER0, cls.TIER1, cls.TIER2)
                     if (cls.TIER0, cls.TIER1, cls.TIER2).index(t)
                     >= (cls.TIER0, cls.TIER1, cls.TIER2).index(triage.tier)
                     and t in cfg.auto_tiers]
        ladder = [t for t in reachable if t in cfg.tiers_here()]
        local_only = [t for t in reachable if t not in ladder]
        if not ladder and local_only:
            return deferred(pr, triage, local_only)
        if not ladder:
            triage.reason = (f"{triage.tier} is not switched on (_data/fleet.yml jev.auto_tiers: "
                             f"{', '.join(cfg.auto_tiers)}) — {triage.reason}")
            escalate(cfg, pr, triage, dry_run=dry_run)
            return Resolution(repo=pr.repo, pr=pr.number, tier=cls.TIER3, outcome="escalated",
                              cost_source="no-spend", files=triage.file_count,
                              lines=triage.line_count, reason=triage.reason)
        spent, model, notes = 0.0, "", []
        tier0_rejected = False
        # Off a runner, a check the base branch already fails here is not held against the resolution
        # (`Baseline`). A runner's tree is clean, and a second run there would only spend minutes.
        baseline = None if on_runner() else Baseline(ws.path, f"origin/{pr.base}", repo=pr.repo)
        for tier in ladder:
            if tier == cls.TIER0:
                done, detail = resolve_tier0(ws)
                cost, used_model = 0.0, ""
            else:
                # Shadows first: they spend nothing, so a spent ceiling does not stop the
                # data they collect, and they reset the tree to the trial merge afterwards.
                for shadow in cfg.shadows_of(tier):
                    notes.append(shadow_attempt(cfg, ws, pr, triage, shadow, baseline, led, dry_run=dry_run))
                if not budget.affords(cfg.tier(tier).max_usd):
                    notes.append(f"{tier}: skipped, ${cfg.tier(tier).max_usd:g} would cross the "
                                 f"${budget.ceiling_usd:.2f} ceiling")
                    break
                held = sp.gate(cfg.sprints, repo=pr.repo, key=f"pr:{pr.repo}#{pr.number}", now=sp.now_utc(),
                               cost_usd=cfg.tier(tier).max_usd,
                               spend_of=lambda s: sp.spend(s, ai_ledger=sp.ai_ledger_path(), jev=led, ci=sp.ci_rows(),
                                                           pipeline=sp.pipeline_rows(), hub=hub_repo(),
                                                           extra=[(spent, "reported")] if spent else []))
                if held is not None:
                    notes.append(f"{tier}: skipped, {held.reason}")
                    break
                if dry_run:
                    notes.append(f"{tier}: would run {cfg.tier(tier).model} at "
                                 f"${cfg.tier(tier).max_usd:g}")
                    return Resolution(repo=pr.repo, pr=pr.number, tier=tier, outcome="dry-run",
                                      cost_source="no-spend", files=triage.file_count,
                                      lines=triage.line_count, reason="; ".join(notes)[:400])
                done, cost, used_model, detail = resolve_with_model(cfg, ws, triage, tier)
                spent += cost
                model = used_model or model
            notes.append(f"{tier}: {detail}")
            if not done:
                git(["checkout", "--", "."], cwd=ws.path)
                continue
            if baseline is not None:
                baseline.waived.clear()
            good, problems = validate(ws.path, [f.path for f in ws.conflicted], baseline)
            waived = list(baseline.waived) if baseline is not None else []
            if waived:
                notes.append(f"{tier}: not counted — " + "; ".join(waived)[:300])
            if not good:
                notes.append(f"{tier}: validation failed — {'; '.join(problems)[:300]}")
                tier0_rejected = tier0_rejected or tier == cls.TIER0
                git(["merge", "--abort"], cwd=ws.path)
                git(["checkout", "-B", pr.head, f"origin/{pr.head}"], cwd=ws.path)
                git(["merge", "--no-ff", f"origin/{pr.base}",
                     "-m", f"Merge branch '{pr.base}' into {pr.head}"], cwd=ws.path)
                continue
            if dry_run:
                return Resolution(repo=pr.repo, pr=pr.number, tier=tier, outcome="dry-run",
                                  model=model, cost_usd=round(spent, 4),
                                  cost_source="reported" if spent else "no-spend",
                                  files=triage.file_count, lines=triage.line_count,
                                  reason="; ".join(notes)[:400], session=ws.session)
            message = (f"merge: resolve conflicts with {pr.base} ({tier})\n\n"
                       f"Resolved by JEV ({tier}) and validated by the repository's own checks.\n"
                       f"{triage.reason}\n")
            if waived:
                message += ("\nNot counted, because the same check already fails on "
                            f"{pr.base} on the host that resolved this:\n"
                            + "".join(f"- {w}\n" for w in waived))
            pushed, detail = commit_and_push(ws, message)
            outcome = "resolved" if pushed else "failed"
            notes.append(f"push: {detail}")
            if pushed and tier != cls.TIER0:
                gate_for_review(pr, tier, pr.repo.lower() in cfg.own_gate_repos)
            res = Resolution(repo=pr.repo, pr=pr.number, tier=tier, outcome=outcome, model=model,
                             cost_usd=round(spent, 4),
                             cost_source="reported" if spent else "no-spend",
                             files=triage.file_count, lines=triage.line_count,
                             reason="; ".join(notes)[:400], session=ws.session if tier != cls.TIER0 else "")
            led.append(res)
            return res

        if local_only:
            res = deferred(pr, triage, local_only, notes)
            # The memo: tier 0's validation is the expensive part of a CI run (a full clone plus every
            # validator, ~14 min on the hub), so record that it failed at this head and key, once, and let
            # the next scheduled run defer before cloning. Runner only: a local session always retries.
            if tier0_rejected and on_runner() and pr.head_sha and not dry_run:
                res.head_sha, res.memo_paths = pr.head_sha, [f.path for f in ws.conflicted]
                res.memo_key = memo_key(local_base_blobs(ws, pr))
                known = led.memo(pr.repo, pr.number, pr.head_sha)
                if known is None or known.get("memo_key") != res.memo_key:
                    led.append(res)
            return res
        triage.reason = f"every automated tier failed or was unaffordable: {'; '.join(notes)[:300]}"
        escalate(cfg, pr, triage, dry_run=dry_run)
        res = Resolution(repo=pr.repo, pr=pr.number, tier=cls.TIER3, outcome="escalated",
                         model=model, cost_usd=round(spent, 4),
                         cost_source="reported" if spent else "no-spend",
                         files=triage.file_count, lines=triage.line_count, reason=triage.reason,
                         session=ws.session)
        if not dry_run:
            led.append(res)
        return res
    finally:
        if workdir is None:
            ws.cleanup()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def add_arguments(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("action", choices=("scan", "triage", "resolve", "sweep", "budget"))
    ap.add_argument("--pr", default="", help="owner/repo#number")
    ap.add_argument("--repo", default="", help="limit a scan to one owner/repo")
    ap.add_argument("--dry-run", action="store_true", help="decide and report, change nothing")
    ap.add_argument("--scheduled", action="store_true",
                    help="this is a cron run: stop at the scheduled share of the monthly cap")
    ap.add_argument("--json", action="store_true")


def _one(cfg: JevConfig, ref: str) -> PullRequest:
    repo, number = parse_ref(ref)
    for pr in open_prs(repo, cfg.scan_limit):
        if pr.number == number:
            return pr
    raise JevError(f"{ref} is not an open pull request")


def main(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.action == "budget":
        print(budget_state(cfg, Ledger.load(), scheduled=args.scheduled).summary())
        return 0
    if not cfg.enabled and args.action in ("resolve", "sweep") and not args.dry_run:
        print("jev.enabled is false in _data/fleet.yml — refusing to write. "
              "Use --dry-run, or switch it on.")
        return 1
    if args.action == "sweep":
        led = Ledger.load()
        tally = sweep(cfg, [args.repo] if args.repo else None, dry_run=args.dry_run,
                      scheduled=args.scheduled, ledger=led)
        if not args.dry_run and os.environ.get("JEV_WRITE_LEDGER", "1") != "0":
            led.save()
        return 1 if tally.get("error") else 0
    if args.action == "scan":
        prs = scan(cfg, [args.repo] if args.repo else None)
        if args.json:
            print(json.dumps([{"ref": p.ref, "title": p.title, "author": p.author,
                               "url": p.url, "eligible": eligible(cfg, p)[0],
                               "why": eligible(cfg, p)[1]} for p in prs], indent=2))
        else:
            for p in prs:
                ok, why = eligible(cfg, p)
                print(f"{'✓' if ok else '·'} {p.ref:<40} {p.title[:50]:<52} {why}")
            print(f"{len(prs)} conflicting pull request(s)")
        return 0
    if not args.pr:
        print("--pr owner/repo#number is required", flush=True)
        return 2
    pr = _one(cfg, args.pr)
    if args.action == "triage":
        ws = trial_merge(cfg, pr)
        try:
            led = Ledger.load()
            t1, t2 = cfg.tier(cls.TIER1), cfg.tier(cls.TIER2)
            triage = cls.classify(
                ws.conflicted, attempts=led.attempts(pr.repo, pr.number),
                id_collision=id_collision(ws.conflicted),
                budget_exhausted=budget_state(cfg, led, scheduled=args.scheduled).exhausted,
                max_attempts=cfg.max_attempts,
                tier1_max_files=t1.max_files or 3, tier1_max_lines=t1.max_lines or 40,
                tier2_max_files=t2.max_files or 15, tier2_max_lines=t2.max_lines or 400)
            print(json.dumps({"ref": pr.ref, "tier": triage.tier, "reason": triage.reason,
                              "files": [f.__dict__ for f in triage.files]}, indent=2)
                  if args.json else triage.report())
        finally:
            ws.cleanup()
        return 0

    led = Ledger.load()
    res = resolve(cfg, pr, dry_run=args.dry_run, scheduled=args.scheduled, ledger=led)
    if not args.dry_run and os.environ.get("JEV_WRITE_LEDGER", "1") != "0":
        led.save()
    print(json.dumps(res.__dict__, indent=2) if args.json
          else f"{res.repo}#{res.pr}: {res.outcome} at {res.tier} (${res.cost_usd:.2f}) — {res.reason}")
    return 0 if res.outcome in ("resolved", "dry-run", "escalated", "skipped", "deferred") else 1
