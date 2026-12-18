#!/usr/bin/env python3
"""prdeps — what ties open pull requests together, which to take first, and the order to merge them in.

Pure, like prqueue.py and prdecide.py: no network, no process, no write. The
queue (`tools/console/pr_queue.py`) hands it the open pull requests it already
read, and a merge plan hands it the ones it read live.

  dependencies  three kinds of tie between two open pull requests of the queue:
                  stacked   B's base branch is A's head branch (same repo): B
                            builds on A, so A merges first;
                  declared  B's description says it depends on A ("depends on
                            #12", "after bamr87/hub#7", "stacked on …"): A first;
                  overlap   A and B change the same file in one repo and base:
                            the second to merge may conflict, so it is read
                            again after the first. An overlap is a risk, not an
                            order: clusters are built from the first two kinds,
                            and the files shared are listed on their own.
                A path open in `HOT` or more pull requests of one repo and base
                (a changelog, an index) is named as a hot path and ties nothing,
                so one busy file does not chain a whole repo together. A pull
                request whose changed files were not all read is `partial`:
                its overlaps may be missing, never invented.
  priority      a score with the reasons that make it, and a tier P0–P3: a
                security fix, a question waiting on the maintainer, pull
                requests that build on it, nothing left before it merges, age;
                a draft, one with its author, or one waiting on another counts
                less. It orders; it decides nothing.
  merge order   for a batch: what builds on what merges after it, then the one
                that unblocks most, then the one that overlaps least, then the
                oldest; and after each step, the later ones that share its files.
                A batch member that waits on an open pull request outside the
                batch is held, with the reason.
  script        the merge batch as a shell script the maintainer runs himself.
                The console never merges (constitution § 11.2, amendment 0040);
                each line is pinned to the head commit that was planned
                (`--match-head-commit`), and the script stops at the first refusal.

Docs: docs/PR-QUEUE.md#dependencies-priority-and-the-merge-batch.
"""
from __future__ import annotations

import re
import shlex
from typing import Any, Iterable

#: A path open in this many pull requests of one repo and base is a hot path: named, never a tie.
HOT = 4
#: Phrases that make the references after them, on the same line, dependencies.
DEP_PHRASE = re.compile(
    r"\b(?:depends?\s+on|dependent\s+on|stacked\s+on(?:\s+top\s+of)?|builds?\s+on(?:\s+top\s+of)?|based\s+on|"
    r"blocked\s+by|waits?\s+(?:on|for)|waiting\s+(?:on|for)|requires|needs|(?:merge|land)s?\s+(?:it\s+)?after|"
    r"after)\b\s*:?", re.I)
#: owner/repo#12, a pull request URL, or #12 (this repo).
REF = re.compile(r"(?:https?://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})/pull/(\d{1,7})"
                 r"|\b([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})#(\d{1,7})"
                 r"|(?<![\w/])#(\d{1,7}))\b")
FENCE = re.compile(r"^\s*(```|~~~)")
REFS_MAX = 10

TIERS = (("P0", 50), ("P1", 30), ("P2", 15))
STRONG = ("stacked", "declared")


def declared_refs(body: str | None, repo: str) -> list[str]:
    """The pull requests a description names as what it depends on, as `owner/repo#n`, in the order named.
    Only a reference after a dependency phrase on the same line counts ("Closes #4" is not one); code blocks
    and HTML comments are skipped. The text is data read from GitHub: it is matched, never followed."""
    if not body:
        return []
    text = re.sub(r"<!--.*?-->", "", str(body), flags=re.S)
    out: list[str] = []
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = DEP_PHRASE.search(line)
        while m:
            rest = line[m.end():]
            stop = re.search(r"[.;!?](?:\s|$)", rest)  # one sentence after the phrase
            for r in REF.finditer(rest[:stop.start()] if stop else rest):
                if r.group(3):
                    key = f"{r.group(1)}/{r.group(2)}#{int(r.group(3))}"
                elif r.group(6):
                    key = f"{r.group(4)}/{r.group(5)}#{int(r.group(6))}"
                else:
                    key = f"{repo}#{int(r.group(7))}"
                if key.lower() not in {k.lower() for k in out}:
                    out.append(key)
            m = DEP_PHRASE.search(line, m.end())
        if len(out) >= REFS_MAX:
            break
    return out[:REFS_MAX]


def _canon(key: str) -> str:
    return str(key).lower()


def analyse(prs: Iterable[dict], open_elsewhere: Iterable[dict] = ()) -> dict:
    """The ties between `prs`, each `{key, repo, number, head, base, paths (list or None), partial, refs}`.
    `open_elsewhere` are other open pull requests (`{key, repo, head}`) that are not in `prs`: a tie to one of
    them is `external` (it waits on something outside). A reference to a pull request in neither list is dropped:
    it was merged or closed, or is not the fleet's, and orders nothing. Returns `by_key` (per pull request:
    `after`, `blocks`, `overlaps`, `external`, `cluster`), `clusters` (pull requests tied by stacked or declared
    dependencies, two or more, each in its merge order), `shared` (the files two or more of them change, by the
    pull requests that change them) and `hot` (hot paths by repo)."""
    nodes = {_canon(p["key"]): p for p in prs if p.get("key")}
    outside = {_canon(p["key"]): p for p in open_elsewhere if p.get("key") and _canon(p["key"]) not in nodes}
    by: dict[str, dict] = {k: {"after": [], "blocks": [], "overlaps": [], "external": []} for k in nodes}
    heads: dict[tuple[str, str], list[str]] = {}
    for k, p in nodes.items():
        if p.get("head"):
            heads.setdefault((str(p.get("repo")).lower(), str(p["head"])), []).append(k)
    outside_heads: dict[tuple[str, str], str] = {(str(p.get("repo")).lower(), str(p.get("head"))): k
                                                 for k, p in outside.items() if p.get("head")}

    def tie(before: str, after: str, kind: str) -> None:
        if before == after or any(_canon(x["key"]) == before for x in by[after]["after"]):
            return
        by[after]["after"].append({"key": nodes[before]["key"], "why": kind})
        by[before]["blocks"].append({"key": nodes[after]["key"], "why": kind})

    for k, p in nodes.items():
        repo = str(p.get("repo")).lower()
        for other in heads.get((repo, str(p.get("base") or "")), []):
            tie(other, k, "stacked")
        if (repo, str(p.get("base") or "")) in outside_heads:
            by[k]["external"].append({"key": outside[outside_heads[(repo, str(p.get("base")))]]["key"], "why": "stacked",
                                      "open": True})
        for ref in p.get("refs") or []:
            c = _canon(ref)
            if c in nodes:
                tie(c, k, "declared")
            elif c in outside:
                by[k]["external"].append({"key": outside[c]["key"], "why": "declared", "open": True})

    # Overlaps, by repo and base; a hot path ties nothing.
    lanes: dict[tuple[str, str], list[str]] = {}
    for k, p in nodes.items():
        lanes.setdefault((str(p.get("repo")).lower(), str(p.get("base") or "")), []).append(k)
    hot: dict[str, list[dict]] = {}
    shared_sets: dict[tuple[str, str, tuple[str, ...]], list[str]] = {}
    for (repo, base), keys in lanes.items():
        touched: dict[str, list[str]] = {}
        for k in keys:
            for path in set(nodes[k].get("paths") or []):
                touched.setdefault(path, []).append(k)
        hot_paths = {path for path, ks in touched.items() if len(ks) >= HOT}
        for path in sorted(hot_paths):
            hot.setdefault(nodes[keys[0]]["repo"], []).append(
                {"path": path, "base": base, "count": len(touched[path]), "keys": sorted(nodes[x]["key"] for x in touched[path])})
        for path, ks in sorted(touched.items()):
            if 2 <= len(ks) and path not in hot_paths:
                shared_sets.setdefault((nodes[keys[0]]["repo"], base, tuple(sorted(nodes[x]["key"] for x in ks))), []).append(path)
        for i, a in enumerate(sorted(keys)):
            pa = set(nodes[a].get("paths") or []) - hot_paths
            for b in sorted(keys)[i + 1:]:
                shared = sorted(pa & (set(nodes[b].get("paths") or []) - hot_paths))
                if shared:
                    by[a]["overlaps"].append({"key": nodes[b]["key"], "paths": shared[:3], "shared": len(shared)})
                    by[b]["overlaps"].append({"key": nodes[a]["key"], "paths": shared[:3], "shared": len(shared)})

    # Clusters: connected by a stacked or declared tie. An overlap orders nothing, and chained through every
    # file two pull requests share it made one cluster of most of the hub (19 of 26 on 2026-12-12).
    seen: set[str] = set()
    clusters: list[dict] = []
    for start in sorted(nodes):
        if start in seen:
            continue
        stack, members = [start], []
        while stack:
            k = stack.pop()
            if k in seen:
                continue
            seen.add(k)
            members.append(k)
            for edge in by[k]["after"] + by[k]["blocks"]:
                stack.append(_canon(edge["key"]))
        if len(members) > 1:
            order = [step["key"] for step in merge_order([nodes[m]["key"] for m in members], {"by_key": _public(by, nodes)})]
            cid = f"c{len(clusters) + 1}"
            for m in members:
                by[m]["cluster"] = cid
            edges = sorted({(e["key"], nodes[m]["key"], e["why"]) for m in members for e in by[m]["after"]})
            clusters.append({"id": cid, "keys": order, "repos": sorted({nodes[m]["repo"] for m in members}),
                             "strong": len(edges), "overlaps": sum(len(by[m]["overlaps"]) for m in members) // 2,
                             "edges": [{"from": a, "to": b, "why": w} for a, b, w in edges]})
    for k, p in nodes.items():
        by[k]["partial"] = bool(p.get("partial"))
    shared = [{"repo": repo, "base": base, "keys": list(ks), "paths": sorted(paths)[:8], "files": len(paths)}
              for (repo, base, ks), paths in shared_sets.items()]
    shared.sort(key=lambda g: (-len(g["keys"]), -g["files"], g["repo"], g["keys"]))
    return {"by_key": _public(by, nodes), "clusters": clusters, "shared": shared, "hot": hot}


def _public(by: dict[str, dict], nodes: dict[str, dict]) -> dict[str, dict]:
    return {nodes[k]["key"]: v for k, v in by.items()}


def summary(deps: dict | None) -> dict | None:
    """One pull request's ties for its row: empty lists and false fields left out; None when it has none."""
    if not deps:
        return None
    out = {k: v for k, v in deps.items() if v not in (None, [], False)}
    return out or None


def priority(r: dict, deps: dict | None = None) -> dict:
    """How soon a pull request deserves attention: a score, its tier and the reasons that make it. It orders
    the page and the merge batch; who may merge, and whether, is still the gate's and readiness's."""
    why: list[str] = []
    score = 0

    def add(points: int, reason: str) -> None:
        nonlocal score
        score += points
        why.append(f"{'+' if points >= 0 else '−'}{abs(points)} {reason}")

    kinds = set(r.get("kinds") or [])
    deps = deps or {}
    if "security" in kinds:
        add(40, "a security fix")
    if any(d.get("open") for d in r.get("decisions") or []):
        add(25, "a question waits on you")
    blocks = len(deps.get("blocks") or [])
    if blocks:
        add(min(36, 12 * blocks), f"{blocks} pull request{'s' if blocks != 1 else ''} build{'' if blocks != 1 else 's'} on it")
    if (r.get("readiness") or {}).get("verdict") == "ready" or r.get("group") in ("decide", "agent-merge"):
        add(20, "only its merge is left" if r.get("group") == "decide" else "nothing is left before it merges")
    if "release" in kinds:
        add(10, "a release")
    if "ratification" in kinds:
        add(10, "records a ratification")
    age = int(r.get("age_days") or 0)
    if age >= 7:
        add(min(15, 3 * (age // 7)), f"open {age} days")
    if int(r.get("idle_days") or 0) >= 14:
        add(5, f"idle {r.get('idle_days')} days")
    waits = [d["key"] for d in deps.get("after") or []] + [d["key"] for d in deps.get("external") or [] if d.get("open", True)]
    if waits:
        add(-20, "waits on " + ", ".join(waits[:2]) + (f" and {len(waits) - 2} more" if len(waits) > 2 else ""))
    if r.get("draft"):
        add(-15, "a draft")
    elif (r.get("next") or {}).get("who") == "author":
        add(-10, "with its author")
    tier = next((t for t, floor in TIERS if score >= floor), "P3")
    return {"score": score, "tier": tier, "why": why}


def merge_order(keys: Iterable[str], analysed: dict, held: dict[str, str] | None = None) -> list[dict]:
    """The order to merge `keys` in: a pull request after every one in the batch it builds on or depends on;
    then the one more of the batch builds on, then the one with fewer overlaps in the batch, then the oldest
    (repo, number). Each step lists the earlier ones it waits for (`after`) and the later ones that share its
    files (`recheck`: read again once this one merges). `held` (key → why) are left out of the order and
    returned last with their reason. A cycle is broken by that same preference, and says so."""
    by = analysed.get("by_key") or {}
    held = {_canon(k): v for k, v in (held or {}).items()}
    batch = [k for k in dict.fromkeys(keys) if _canon(k) not in held]
    inb = {_canon(k) for k in batch}
    canon = {_canon(k): k for k in batch}

    def deps_of(k: str) -> list[str]:
        return [_canon(e["key"]) for e in (by.get(k) or {}).get("after") or [] if _canon(e["key"]) in inb]

    def rank(k: str) -> tuple:
        info = by.get(k) or {}
        blocks = sum(_canon(e["key"]) in inb for e in info.get("blocks") or [])
        overlaps = sum(_canon(e["key"]) in inb for e in info.get("overlaps") or [])
        repo, _, num = k.rpartition("#")
        return (-blocks, overlaps, repo.lower(), int(num) if num.isdigit() else 0)

    waiting = {_canon(k): set(deps_of(k)) for k in batch}
    done: list[str] = []
    steps: list[dict] = []
    while len(done) < len(batch):
        free = [canon[c] for c in waiting if c not in done and not (waiting[c] - set(done))]
        cycle = not free
        if cycle:
            free = [canon[c] for c in waiting if c not in done]
        pick = sorted(free, key=rank)[0]
        c = _canon(pick)
        done.append(c)
        step = {"key": pick, "step": len(done), "after": [canon[d] for d in sorted(waiting[c]) if d in done and d != c]}
        if cycle:
            step["cycle"] = True
        steps.append(step)
    position = {_canon(s["key"]): s["step"] for s in steps}
    for s in steps:
        later = [e for e in (by.get(s["key"]) or {}).get("overlaps") or []
                 if position.get(_canon(e["key"]), 0) > s["step"]]
        if later:
            s["recheck"] = [{"key": e["key"], "paths": e.get("paths") or [], "shared": e.get("shared", 0)} for e in later]
    for k, why in held.items():
        steps.append({"key": next((x for x in keys if _canon(x) == k), k), "step": None, "held": why})
    return steps


def held_in(keys: Iterable[str], analysed: dict) -> dict[str, str]:
    """The batch members that wait on an open pull request outside the batch: key → why."""
    by = analysed.get("by_key") or {}
    inb = {_canon(k) for k in keys}
    out: dict[str, str] = {}
    for k in keys:
        info = by.get(k) or {}
        outside = [e["key"] for e in info.get("after") or [] if _canon(e["key"]) not in inb]
        outside += [e["key"] for e in info.get("external") or [] if e.get("open")]
        if outside:
            out[k] = "waits on " + ", ".join(outside[:3]) + ", open and not in this batch: merge it first, or add it"
    return out


SCRIPT_HEAD = """#!/usr/bin/env bash
# Merge batch @PLAN@, planned @WHEN@: @COUNT@ pull request(s), in dependency order.
# Run it yourself, under your own gh login: the console never merges (constitution § 11.2,
# amendment 0040). Each merge is pinned to the head commit planned here (--match-head-commit),
# so GitHub refuses one that moved; the script stops at the first refusal or conflict, and
# running it again skips what is already merged.
set -euo pipefail

merged() { [ "$(gh pr view "$1" --repo "$2" --json state --jq .state)" = MERGED ]; }
# After an earlier merge into the same base, GitHub needs a moment to say whether the next one merges.
ready() {
  local n=$1 repo=$2 state=UNKNOWN i
  for i in $(seq 1 18); do
    state=$(gh pr view "$n" --repo "$repo" --json mergeable --jq .mergeable)
    [ "$state" != UNKNOWN ] && break
    sleep 5
  done
  if [ "$state" != MERGEABLE ]; then
    echo "stopped at $repo#$n: GitHub says $state (it may conflict after the merges above)." >&2
    exit 1
  fi
}
"""


# The plan's warning that a later member must be read again: the script says it once, after the merge.
RECHECK = "once it merges, "


def script(plan_id: str, when: str, steps: list[dict]) -> str:
    """The merge batch as a shell script. `steps` are `{key, repo, number, argv, step, after, recheck, held,
    notes}` in merge order; a held step is a comment, never a command."""
    runnable = [s for s in steps if s.get("argv") and not s.get("held")]
    out = [SCRIPT_HEAD.replace("@PLAN@", plan_id).replace("@WHEN@", when).replace("@COUNT@", str(len(runnable)))]
    for n, s in enumerate(runnable, 1):
        repo, num = s["repo"], str(s["number"])
        out.append(f"\n# {n}/{len(runnable)} {s['key']}" + (f" — {s['title']}" if s.get("title") else ""))
        if s.get("after"):
            out.append("#   after " + ", ".join(s["after"]))
        for note in s.get("notes") or []:
            if not (s.get("recheck") and str(note).startswith(RECHECK)):
                out.append(f"#   ! {note}")
        out.append(f"if merged {shlex.quote(num)} {shlex.quote(repo)}; then echo 'already merged: {s['key']}'; else")
        if s["argv"][:3] == ["gh", "pr", "merge"]:
            out.append(f"  ready {shlex.quote(num)} {shlex.quote(repo)}")
        out.append("  " + shlex.join(s["argv"]))
        out.append("fi")
        for r in s.get("recheck") or []:
            out.append(f"#   then {r['key']} shares {r.get('shared') or len(r.get('paths') or [])} file(s) with it: "
                       + ", ".join(r.get("paths") or []))
    skipped = [s for s in steps if s.get("held") or not s.get("argv")]
    if skipped:
        out.append("\n# Not in this run:")
        out += [f"#   {s['key']}: {s.get('held') or s.get('skip') or 'nothing to run'}" for s in skipped]
    out.append(f"\necho 'merge batch {plan_id}: done'")
    return "\n".join(out) + "\n"


def by_cluster(rows: Iterable[dict]) -> dict[str, list[str]]:
    """Row keys by the cluster id their `deps` carries (rows with no tie are left out)."""
    out: dict[str, list[str]] = {}
    for r in rows:
        cid = ((r.get("deps") or {}).get("cluster"))
        if cid:
            out.setdefault(cid, []).append(r["key"])
    return out


def node_of(key: str, repo: str, number: Any, head: Any, base: Any, files: Any, files_total: Any, refs: Any) -> dict:
    """One pull request as `analyse` reads it, from what the queue or a live read holds."""
    paths = [f.get("path") if isinstance(f, dict) else str(f) for f in files] if isinstance(files, list) else None
    paths = [p for p in paths or [] if p] if paths is not None else None
    partial = paths is None or (files_total is not None and int(files_total or 0) > len(paths))
    return {"key": key, "repo": repo, "number": number, "head": head, "base": base, "paths": paths, "partial": partial,
            "refs": list(refs or [])}
