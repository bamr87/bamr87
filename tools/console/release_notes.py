#!/usr/bin/env python3
"""release_notes — the fleet's pending releases, compiled change by change and reviewed by an agent.

Every repo releases through release-please (docs/RELEASES.md): a release pull
request carries the next version and its changelog, and merging it is the
release. This reads every open release pull request the PR queue knows, then
its changelog and, for each entry, the commit and the pull request behind it, so
one page says what each release ships. The model is
`tools/fleetcore/releasenotes.py` (`release-notes/v1`); the console's
`/releases`, `/api/releases`, the MCP's `release_notes` and `tools/dash
releases` all render it.

  list     every pending release: its version and bump, its changes by kind,
           the flags (a bump smaller than its changes, a breaking change, a
           repeated entry, a change that came without a pull request) and its
           review. Reads GitHub for what is older than release_notes.ttl_s.
  show     one release in full, or its notes as Markdown (--markdown)
  review   the reviewer, `local:release-notes`: one capped, tool-less Claude
           session per release (dash-gen ai-run: the AI ledger, the dollar cap)
           that reads the release as data and writes a summary, up to five
           highlights, the risks, whether the version fits and a verdict (ship,
           check, hold). A highlight that cites no entry of the release is
           dropped. Without --yes it prints the plan and spends nothing. A
           review is kept until the release pull request changes.

It never posts, labels, merges or edits anything on GitHub: the reviews stay on
this machine in .fleet/releases/ (owner-only; DASH_RELEASES_DIR moves it).
Docs: docs/RELEASE-NOTES.md.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))
import decision_index as di  # noqa: E402
import pr_queue as Q  # noqa: E402
from gh_projects import redact  # noqa: E402
from fleetcore import releasenotes as rn  # noqa: E402

DASH_GEN = str(ROOT / "tools" / "dash-gen")
CACHE_SCHEMA = "release-notes-read/v1"
SOURCE = "release notes review"
BODY_BATCH = 10      # release pull requests per body query
COMMIT_BATCH = 25    # commits per query
OWNER_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
NAME_RX = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
SHA_RX = re.compile(r"^[0-9a-f]{7,40}$")
#: The reviewer reads only its prompt: every tool is denied, no MCP server is attached, and the working
#: directory is an empty temporary one (no CLAUDE.md, nothing to read).
DENIED_TOOLS = ("Bash", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Grep", "Glob", "WebFetch", "WebSearch",
                "Agent", "Task", "TodoWrite")

PR_FIELDS = ("number title url body mergedAt additions deletions changedFiles author { login } "
             "labels(first: 8) { nodes { name } }")
COMMIT_FIELDS = ("... on Commit { oid messageHeadline additions deletions changedFilesIfAvailable "
                 "associatedPullRequests(first: 1) { nodes { " + PR_FIELDS + " } } }")


def state_dir(root: Path = ROOT) -> Path:
    p = os.environ.get("DASH_RELEASES_DIR")
    return Path(p).expanduser() if p else root / ".fleet" / "releases"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# The read: each release pull request's changelog, then what is behind each entry
# --------------------------------------------------------------------------- #
def _repo_args(repo: str) -> tuple[str, str] | None:
    owner, _, name = str(repo).partition("/")
    if not (OWNER_RX.match(owner) and NAME_RX.match(name)):
        return None
    return json.dumps(owner), json.dumps(name)


def bodies_query(rows: list[dict]) -> str:
    parts = []
    for i, r in enumerate(rows):
        args = _repo_args(r["repo"])
        if args and str(r.get("number") or "").isdigit():
            parts.append(f"r{i}: repository(owner: {args[0]}, name: {args[1]}) {{ pullRequest(number: {int(r['number'])}) "
                         "{ body headRefOid updatedAt } }")
    return "query { " + " ".join(parts) + " rateLimit { cost remaining } }"


def changes_query(repo: str, shas: list[str], prs: list[int]) -> str:
    args = _repo_args(repo)
    if not args:
        raise ValueError(f"not a repo: {repo!r}")
    inner = [f'c{i}: object(expression: "{s}") {{ {COMMIT_FIELDS} }}' for i, s in enumerate(shas) if SHA_RX.match(s)]
    inner += [f"p{i}: pullRequest(number: {int(n)}) {{ {PR_FIELDS} }}" for i, n in enumerate(prs)]
    return f"query {{ repository(owner: {args[0]}, name: {args[1]}) {{ {' '.join(inner)} }} rateLimit {{ cost remaining }} }}"


def pr_facts(node: Any) -> dict | None:
    if not isinstance(node, dict) or not node.get("number"):
        return None
    return {"number": node["number"], "title": node.get("title"), "url": node.get("url"), "body": node.get("body"),
            "merged_at": node.get("mergedAt"), "additions": node.get("additions"), "deletions": node.get("deletions"),
            "files": node.get("changedFiles"), "author": (node.get("author") or {}).get("login"),
            "labels": [x.get("name") for x in ((node.get("labels") or {}).get("nodes") or []) if isinstance(x, dict)]}


def commit_facts(node: Any) -> dict | None:
    if not isinstance(node, dict) or not node.get("oid"):
        return None
    prs = ((node.get("associatedPullRequests") or {}).get("nodes") or [])
    out = {"headline": node.get("messageHeadline"), "additions": node.get("additions"), "deletions": node.get("deletions"),
           "files": node.get("changedFilesIfAvailable")}
    pr = pr_facts(prs[0]) if prs else None
    if pr:
        out["pr"] = pr
    return out


def fresh(row: dict, c: dict | None, ttl: float, now: float) -> bool:
    return bool(c and c.get("for_updated_at") == row.get("updated_at") and now - float(c.get("read_at") or 0) <= ttl)


def read_releases(rows: list[dict], cache: dict[str, dict], cfg: dict, *, budget: di.Budget, http: Callable, token: Any,
                  now: float, force: bool = False) -> dict:
    """Read the changelog of every release whose read is missing or old, then the commit and pull request
    behind each of its entries (at most `max_entries`), inside `budget`. `cache` is updated in place."""
    want = [r for r in rows if force or not fresh(r, cache.get(r["key"]), cfg["ttl_s"], now)]
    report: dict[str, Any] = {"wanted": len(want), "read": 0, "requests": 0, "errors": []}
    if not want:
        return report
    tok = token() if callable(token) else token
    if not tok:
        report["errors"].append({"stage": "releases", "kind": "no_token", "message": "no GitHub token to read the releases"})
        return report

    def ask(query: str) -> dict | None:
        try:
            data, partial = di.gql(query, {}, http=http, tok=tok, budget=budget)
        except di.Upstream as exc:
            if len(report["errors"]) < 10:
                report["errors"].append({"stage": "releases", "kind": exc.kind, "message": redact(str(exc))[:300]})
            if exc.kind in di.GLOBAL_FAILURES:
                raise
            return None
        report["requests"] += 1
        for text in partial[:2]:
            report["errors"].append({"stage": "releases", "kind": "graphql_partial", "message": text})
        return data

    try:
        for start in range(0, len(want), BODY_BATCH):
            chunk = want[start:start + BODY_BATCH]
            data = ask(bodies_query(chunk))
            if data is None:
                continue
            for i, row in enumerate(chunk):
                pr = ((data.get(f"r{i}") or {}).get("pullRequest") or {})
                if not pr:
                    continue
                body = str(pr.get("body") or "")
                entry = {"body": body, "head_sha": pr.get("headRefOid"), "for_updated_at": row.get("updated_at"),
                         "read_at": now, "facts": {}, "prs": {}}
                shas, numbers = [], []
                for e in [e for c in rn.parse_changelog(body) for s in c["sections"] for e in s["items"]]:
                    if len(shas) + len(numbers) >= cfg["max_entries"]:
                        break
                    if e["sha"] and e["sha"] not in shas:
                        shas.append(e["sha"])
                    elif not e["sha"] and e["prs"] and e["prs"][0] not in numbers:
                        numbers.append(e["prs"][0])
                for s0 in range(0, max(len(shas), len(numbers)), COMMIT_BATCH):
                    part_s, part_n = shas[s0:s0 + COMMIT_BATCH], numbers[s0:s0 + COMMIT_BATCH]
                    got = ask(changes_query(row["repo"], part_s, part_n))
                    repo_node = (got or {}).get("repository") or {}
                    for j, _ in enumerate(part_s):
                        facts = commit_facts(repo_node.get(f"c{j}"))
                        if facts:
                            entry["facts"][str(repo_node[f"c{j}"]["oid"]).lower()] = facts
                    for j, n in enumerate(part_n):
                        facts = pr_facts(repo_node.get(f"p{j}"))
                        if facts:
                            entry["prs"][str(n)] = facts
                cache[row["key"]] = entry
                report["read"] += 1
    except di.Upstream:
        pass  # a global failure (auth, rate limit, network, budget) is in report["errors"]; what was read is kept
    return report


# --------------------------------------------------------------------------- #
# The document: the one function every surface calls
# --------------------------------------------------------------------------- #
REFRESH = di.REFRESH_MODES
VIEWS = ("full", "compact")


def load_reviews(root: Path = ROOT) -> dict:
    doc = Q._read(state_dir(root) / "reviews.json")
    if not isinstance(doc, dict) or doc.get("schema") != rn.REVIEWS_SCHEMA:
        return {"schema": rn.REVIEWS_SCHEMA, "reviews": {}, "runs": []}
    doc.setdefault("reviews", {})
    doc.setdefault("runs", [])
    return doc


def save_reviews(root: Path, doc: dict) -> str | None:
    doc["reviews"] = dict(sorted(doc["reviews"].items(), key=lambda kv: kv[1].get("at") or "")[-300:])
    doc["runs"] = doc["runs"][-50:]
    return Q._write(state_dir(root) / "reviews.json", doc)


def notes(root: Path = ROOT, *, refresh: str = "auto", budget_s: float | None = None, http: Callable | None = None,
          token: Any = None, now: Callable[[], float] | None = None, repo: str = "", pr: str = "", view: str = "full") -> dict:
    """Every pending release inside `budget_s`: the PR queue's release pull requests (its index and detail
    read get at most half the budget), then each changelog and the changes behind it, then the model with
    the stored reviews laid over it. A slow GitHub gives a dated, partial answer that says what is old."""
    if refresh not in REFRESH:
        raise ValueError(f"refresh must be one of {', '.join(REFRESH)}")
    if view not in VIEWS:
        raise ValueError(f"view must be one of {', '.join(VIEWS)}")
    if pr and not Q.REF_RX.match(pr):
        raise ValueError("pr must be owner/repo#number")
    cfg = rn.config(Q.load_fleet(root))
    clock = now or time.time
    budget = di.Budget(min(di.BUDGET_MAX_S, max(di.BUDGET_MIN_S, float(budget_s or cfg["budget_s"]))))
    http = http or di._http
    token = token if token is not None else di.resolve_token
    qdoc = Q.queue(root, refresh="never" if refresh == "never" else "auto",
                   budget_s=max(di.BUDGET_MIN_S, budget.left() * 0.5), http=http, token=token, now=now,
                   filters={"kind": "release"}, limit=1000)
    rows = [r for r in qdoc.get("rows") or [] if r.get("key")]
    cache_path = state_dir(root) / "read.json"
    stored = Q._read(cache_path)
    cache = dict((stored or {}).get("releases") or {}) if (stored or {}).get("schema") == CACHE_SCHEMA else {}
    cache = {k: v for k, v in cache.items() if k in {r["key"] for r in rows}}  # a release that merged leaves the cache
    t = clock()
    report: dict[str, Any] = {"wanted": 0, "read": 0, "errors": []}
    if refresh != "never" and rows:
        report = read_releases(rows, cache, cfg, budget=budget, http=http, token=token, now=t, force=refresh == "force")
    warnings = list(qdoc.get("warnings") or [])
    failed = Q._write(cache_path, {"schema": CACHE_SCHEMA, "releases": cache})
    if failed:
        warnings.append(failed)
    releases = []
    for row in rows:
        c = cache.get(row["key"]) or {}
        if c.get("head_sha") and not row.get("head_sha"):
            row = dict(row, head_sha=c["head_sha"])
        read_at = datetime.fromtimestamp(float(c["read_at"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if c.get("read_at") else None
        rel = rn.release(row, c.get("body"), c.get("facts"), cfg, read_at=read_at,
                         prs={int(k): v for k, v in (c.get("prs") or {}).items() if str(k).isdigit()})
        if not c:
            rel["unread"] = True
            rel["flags"] = [f for f in rel["flags"] if f != "not-changelog"]
        releases.append(rel)
    old = sum(1 for r in rows if not fresh(r, cache.get(r["key"]), cfg["ttl_s"], t))
    if old:
        warnings.append(f"the changelog of {old} of {len(rows)} release(s) is not current: "
                        "`tools/dash releases --refresh force` reads them again")
    status = qdoc.get("status", "unavailable")
    if status == "fresh" and old:
        status = "partial"
    reviews = load_reviews(root)
    doc = rn.digest(releases, reviews["reviews"], cfg, datetime.fromtimestamp(t, timezone.utc),
                    status=status, complete=status == "fresh",
                    queue={k: qdoc.get(k) for k in ("status", "index")},
                    read={"wanted": report.get("wanted", 0), "read": report.get("read", 0), "stale": old, "ttl_s": cfg["ttl_s"]},
                    budget_s=budget.seconds, elapsed_s=round(budget.spent(), 2),
                    warnings=warnings, errors=list(qdoc.get("errors") or []) + list(report.get("errors") or []),
                    runs=reviews["runs"][-10:])
    if repo:
        want = repo.lower()
        doc["releases"] = [r for r in doc["releases"] if want in (r["repo"].lower(), r["repo"].lower().split("/")[-1])]
    if pr:
        doc["releases"] = [r for r in doc["releases"] if r["key"].lower() == pr.lower()]
    doc["matched"] = len(doc["releases"])
    if view == "compact":
        doc["releases"] = [rn.compact(r) for r in doc["releases"]]
        doc.pop("flags", None)
        doc.pop("runs", None)
    return doc


# --------------------------------------------------------------------------- #
# The reviewer: local:release-notes
# --------------------------------------------------------------------------- #
def run_session(prompt: str, cfg: dict, hub_repo: str) -> tuple[str, dict]:
    """One capped, tool-less `claude -p` session through `dash-gen ai-run` (the AI ledger, the dollar cap,
    the usage-limit skip): the prompt from a file, an empty working directory, no MCP server, every tool
    denied. Returns the answer's text and what the run cost."""
    with tempfile.TemporaryDirectory(prefix="release-notes-") as tmp:
        t = Path(tmp)
        (t / "prompt.txt").write_text(prompt, encoding="utf-8")
        (t / "mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")
        work = t / "work"
        work.mkdir()
        argv = [DASH_GEN, "ai-run", "--source", SOURCE, "--repo", hub_repo, "--cwd", str(work),
                "--prompt-file", str(t / "prompt.txt"), "--result-file", str(t / "result.json"),
                "--outcome-file", str(t / "outcome.json"), "--timeout", str(int(cfg["timeout_s"])),
                "--max-budget-usd", f"{float(cfg['budget_usd']):g}", "--usage-limit", "skip", "--meta", "origin=local",
                "--", "--model", str(cfg["model"]), "--max-turns", str(int(cfg["max_turns"])),
                "--permission-mode", "dontAsk", "--setting-sources", "user", "--strict-mcp-config",
                "--mcp-config", str(t / "mcp.json"), "--disallowedTools", *DENIED_TOOLS]
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=int(cfg["timeout_s"]) + 120)

        def read(name: str) -> dict:
            try:
                out = json.loads((t / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
            return out if isinstance(out, dict) else {}
        result, outcome = read("result.json"), read("outcome.json")
    cost = outcome.get("cost_usd") if isinstance(outcome.get("cost_usd"), (int, float)) else result.get("total_cost_usd")
    return str(result.get("result") or ""), {"cost_usd": round(float(cost), 4) if isinstance(cost, (int, float)) else None,
                                             "turns": result.get("num_turns"), "outcome": outcome.get("kind"),
                                             "exit": proc.returncode, "stderr": redact(proc.stderr[-600:])}


def review(root: Path = ROOT, keys: list[str] | None = None, *, limit: int | None = None, yes: bool = False,
           again: bool = False, say: Callable[[str], None] = print, session: Callable = run_session,
           doc: dict | None = None, now: Callable[[], datetime] = _now) -> int:
    """Review the pending releases that have no current review (or the ones named) with one capped session
    each. Without `yes` it prints the plan and spends nothing. 0 when every session gave a usable review
    or there was nothing to do; 1 when every session failed or the reviewer is off; 2 without `claude`."""
    fleet = Q.load_fleet(root)
    rc = rn.config(fleet)["review"]
    if not rc["enabled"]:
        say("release notes review: off (_data/fleet.yml release_notes.review.enabled is false)")
        return 1
    keys = list(keys or [])
    for k in keys:
        if not Q.REF_RX.match(k):
            raise ValueError(f"{k!r}: a release is named owner/repo#number")
    doc = doc if doc is not None else notes(root, refresh="auto")
    rels = {r["key"]: r for r in doc.get("releases") or []}
    missing = [k for k in keys if k not in rels]
    if missing:
        say("not a pending release (merged, closed, or not a release pull request): " + ", ".join(missing))
    stored = load_reviews(root)
    cap = max(1, min(int(limit or rc["max_per_run"]), 50))
    todo = rn.candidates(list(rels.values()), stored["reviews"], [k for k in keys if k in rels], again)
    more = len(todo) - cap
    todo = todo[:cap]
    usd = float(rc["budget_usd"])
    say(f"release notes review: {len(todo)} release(s) to review — {rc['model']}, at most ${usd:g} a release, "
        f"${usd * len(todo):g} in all ({rn.COST_LABEL})" + (f"; {more} more wait for the next run" if more > 0 else ""))
    for k in todo:
        r = rels[k]
        say(f"  {k}  {r.get('previous') or '?'} → {r.get('version') or '?'}  {r['counts']['entries']} change(s)"
            + ("  (its review is stale)" if r.get("review_state") == "stale" else ""))
    if not todo:
        say("  nothing to do: every pending release with a changelog has a current review")
        return 0
    if not yes:
        say("  plan only: add --yes to run it (it spends; each session is capped and recorded in the AI ledger)")
        return 0
    if session is run_session and not shutil.which("claude"):
        say("release notes review: no `claude` CLI on PATH; nothing run")
        return 2
    hub_repo = str((fleet.get("hub") or {}).get("repo") or "bamr87/bamr87")
    failed = 0
    for k in todo:
        rel = rels[k]
        text, meta = session(rn.review_prompt(rel), rc, hub_repo)
        run = {"at": rn._iso(now()), "key": k, "version": rel.get("version"), "model": rc["model"],
               "cost_usd": meta.get("cost_usd"), "turns": meta.get("turns"), "outcome": meta.get("outcome")}
        try:
            got = rn.parse_review(text, rel, model=str(rc["model"]), now=now(), cost_usd=meta.get("cost_usd"))
        except ValueError as exc:
            failed += 1
            run["error"] = str(exc)[:200]
            stored["runs"].append(run)
            said = " ".join(text.split())[:200]
            say(f"  {k}: no usable review ({exc}; outcome {meta.get('outcome')}, exit {meta.get('exit')})"
                + (f" — it said: {said}" if said else ""))
            continue
        stored["reviews"][k] = got
        run["verdict"] = got["verdict"]
        stored["runs"].append(run)
        say(f"  {k} {rel.get('version') or ''}: {got['verdict']}, risk {got['risk']}, {len(got['highlights'])} highlight(s)"
            + (f", {got['dropped']} citation(s) set aside" if got.get("dropped") else "")
            + f" · ${float(meta.get('cost_usd') or 0):.4f} {rn.COST_LABEL}")
    problem = save_reviews(root, stored)
    if problem:
        say(f"  the reviews could not be saved: {problem}")
        return 1
    say(f"  wrote {state_dir(root) / 'reviews.json'}")
    return 1 if failed == len(todo) else 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
FLAG_SHORT = {"bump-low": "bump too small", "bump-high": "bump too large", "breaking": "breaking", "repeats": "repeats",
              "no-pr": "no PR", "partial": "partly read", "checks": "checks", "not-changelog": "no changelog"}


def render(doc: dict) -> str:
    c = doc["counts"]
    rv = c["reviews"]
    out = [f"release notes: {c['releases']} pending release(s) in {c['repos']} repo(s) · {c['entries']} change(s), "
           f"{c['user_facing']} a user notices · reviews: {rv['current']} current, {rv['stale']} stale, {rv['none']} none "
           f"({doc.get('status')})"]
    for r in doc["releases"]:
        kinds = ", ".join(f"{k} {n}" for k, n in r["counts"]["kinds"].items())
        verdict = (r.get("review") or {}).get("verdict") if r.get("review_state") == "current" else r.get("review_state")
        out.append(f"  {r['key']:<34} {r.get('previous') or '?':>8} → {r.get('version') or '?':<9} {r.get('bump') or '':<7} "
                   f"{r['counts']['entries']:>3} change(s) [{kinds}]  {verdict}"
                   + (f"  ! {', '.join(FLAG_SHORT.get(f, f) for f in r['flags'])}" if r.get("flags") else ""))
        if r.get("review_state") == "current":
            out.append(f"      {r['review']['summary']}")
    for w in doc.get("warnings") or []:
        out.append(f"  ! {w}")
    if c["reviews"]["none"] or c["reviews"]["stale"]:
        out.append("  review them: tools/dash releases review --yes (one capped session each; the console asks first)")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dash releases", description="The fleet's pending releases, compiled change by "
                                 "change and reviewed by an agent (docs/RELEASE-NOTES.md).")
    sub = ap.add_subparsers(dest="cmd")
    ls = sub.add_parser("list", help="every pending release with its changes, flags and review (the default)")
    for p in (ap, ls):
        p.add_argument("--repo", default="", help="one repo (owner/name or name)")
        p.add_argument("--refresh", default="auto", choices=REFRESH, help="auto: read what is old; never: cache only; force: read all")
        p.add_argument("--budget", type=float, default=0, help="seconds the read may take (default release_notes.budget_s)")
        p.add_argument("--json", action="store_true")
        p.add_argument("--compact", action="store_true", help="with --json: each release in a few hundred characters")
    sh = sub.add_parser("show", help="one release in full, or its notes as Markdown")
    sh.add_argument("--pr", required=True, help="owner/repo#number")
    sh.add_argument("--markdown", action="store_true", help="the release notes as Markdown, ready to paste")
    sh.add_argument("--json", action="store_true")
    rv = sub.add_parser("review", help="the reviewer: one capped session per release without a current review")
    rv.add_argument("--pr", action="append", default=[], help="owner/repo#number (repeatable; default: every one due)")
    rv.add_argument("--limit", type=int, default=0, help="releases this run reviews (default release_notes.review.max_per_run)")
    rv.add_argument("--again", action="store_true", help="review a release that already has a current review")
    rv.add_argument("--yes", action="store_true", help="run it: it spends, capped and recorded in the AI ledger")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "review":
            return review(ROOT, args.pr, limit=args.limit or None, yes=args.yes, again=args.again)
        if args.cmd == "show":
            doc = notes(ROOT, refresh="auto", pr=args.pr)
            if not doc["releases"]:
                print(f"{args.pr} is not a pending release pull request", file=sys.stderr)
                return 1
            r = doc["releases"][0]
            print(json.dumps(r, indent=2) if args.json else r["markdown"], end="" if not args.json else "\n")
            return 0
        doc = notes(ROOT, refresh=args.refresh, budget_s=args.budget or None, repo=args.repo,
                    view="compact" if args.compact else "full")
    except ValueError as exc:
        print(f"dash releases: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(doc, indent=2) if args.json else render(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
