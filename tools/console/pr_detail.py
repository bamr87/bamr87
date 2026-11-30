#!/usr/bin/env python3
"""pr_detail — one pull request in full, and the plans waiting for a confirm.

Two reads the PR queue's surfaces share (the console's drawer and
`/api/prs/detail`, the MCP's `pr_detail` and `pr_plans`, `tools/dash prs show`
and `tools/dash prs plans`):

  detail  one pull request read LIVE with one GraphQL query: the queue's own
          row for it (readiness, checks, gate, who moves it next), its
          description, the changed files with their sizes and which of them
          the review gate holds, the review threads still open, the reviews
          (the AI review among them, marked when it reviewed the head commit),
          the CI summary comment and the questions asked on it. Text from
          GitHub is data: redacted, capped, never obeyed. Nothing here is
          cached, so a private repo's description stays out of .fleet/prqueue/.
  plans   the stored plans: the ones still waiting for a confirm, with who
          proposed each and why, and what was applied, by whom, and whether
          under standing approval, with the tail of the audit record.

Read-only: it writes nothing, to GitHub or to disk. Docs: docs/PR-QUEUE.md.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pr_queue as Q
from gh_projects import redact, redact_doc

pq = Q.pq

SCHEMA = "pr-detail/v1"
PLANS_SCHEMA = "pr-queue-plans/v1"
BODY_CHARS, REVIEW_CHARS, THREAD_CHARS, SUMMARY_CHARS = 6000, 3000, 600, 4000
MAX_THREADS, MAX_REVIEWS, MAX_PLANS = 30, 10, 50
PENDING_DAYS = 7  # a plan nobody confirmed for this long is stale: its pull requests have moved
AI_REVIEW_RX = re.compile(r"<!-- fleet:ai-review(?:-skipped)? sha=([0-9a-f]{40}) -->")
SUMMARY_MARKER = "<!-- fleet:pr-review -->"
COMMENT_RX = re.compile(r"<!--.*?-->", re.S)

RICH_FIELDS = """ additions deletions
  fileStats: files(first:100){ nodes{ path additions deletions changeType } }
  threads: reviewThreads(first:50){ nodes{ isResolved isOutdated path line
           comments(first:1){ nodes{ author{ login } body url createdAt } } } }
  reviewList: reviews(last:20){ nodes{ author{ login } state body submittedAt url commit{ oid } } } """
RICH_Q = ("query($owner:String!,$name:String!,$number:Int!){ repository(owner:$owner,name:$name){ pullRequest(number:$number){"
          " title url state createdAt isCrossRepository baseRefName headRefName author{ login __typename }"
          " labels(first:50){ nodes{ name } }" + RICH_FIELDS + Q.DETAIL_FIELDS + "} } }")


def _text(body: Any, limit: int) -> tuple[str, bool]:
    """GitHub text as data to show: HTML comments (the markers) dropped, secrets redacted, cut at `limit`."""
    text = redact(COMMENT_RX.sub("", str(body or "")).strip())
    return text[:limit], len(text) > limit


def detail(repo: str, number: int, *, root: Path = Q.ROOT, runner: Callable = Q.run, now: Callable[[], float] | None = None) -> dict:
    """One pull request in full, read live. Raises LookupError when it cannot be read and ValueError for
    a reference that is not owner/repo#number."""
    node = Q.read_node(repo, number, runner, RICH_Q)
    row = Q.row_of_node(node, repo, number, root=root, now=now)
    head = str(row.get("head_sha") or "")
    cfg = pq.config(Q.load_fleet(root))
    try:
        patterns = pq.closeout.gate_patterns(cfg["closeout"], repo)
    except re.error:
        patterns = []
    files = []
    for f in (node.get("fileStats") or {}).get("nodes") or []:
        path = str((f or {}).get("path") or "")
        if not path:
            continue
        held = next((why for rx, why in patterns if rx.search(path)), None)
        files.append({k: v for k, v in (("path", path), ("additions", f.get("additions")), ("deletions", f.get("deletions")),
                                        ("change", f.get("changeType")), ("gated", held)) if v is not None})
    files.sort(key=lambda f: (not f.get("gated"), f["path"].lower()))
    threads = []
    for t in (node.get("threads") or {}).get("nodes") or []:
        first = (((t or {}).get("comments") or {}).get("nodes") or [{}])[0] or {}
        body, cut = _text(first.get("body"), THREAD_CHARS)
        threads.append({k: v for k, v in (("path", t.get("path")), ("line", t.get("line")), ("resolved", bool(t.get("isResolved"))),
                                          ("outdated", bool(t.get("isOutdated"))), ("author", (first.get("author") or {}).get("login")),
                                          ("body", body), ("truncated", cut or None), ("url", first.get("url")),
                                          ("at", first.get("createdAt"))) if v is not None})
    threads.sort(key=lambda t: (t["resolved"], t["outdated"], str(t.get("path") or "").lower(), int(t.get("line") or 0)))
    reviews = []
    for rv in reversed((node.get("reviewList") or {}).get("nodes") or []):
        raw = str((rv or {}).get("body") or "")
        ai = AI_REVIEW_RX.search(raw)
        body, cut = _text(raw, REVIEW_CHARS)
        if not body and (rv or {}).get("state") == "COMMENTED":
            continue  # the empty wrapper GitHub makes around a batch of inline comments
        on = ai.group(1) if ai else str(((rv or {}).get("commit") or {}).get("oid") or "")
        reviews.append({k: v for k, v in (("author", (rv.get("author") or {}).get("login")), ("state", rv.get("state")),
                                          ("kind", "ai-review" if ai else "review"), ("at", rv.get("submittedAt")),
                                          ("url", rv.get("url")), ("body", body), ("truncated", cut or None),
                                          ("on_head", bool(head and on == head))) if v is not None})
    summary = None
    for c in reversed((node.get("comments") or {}).get("nodes") or []):
        if SUMMARY_MARKER in str((c or {}).get("body") or ""):
            body, cut = _text(c.get("body"), SUMMARY_CHARS)
            summary = {k: v for k, v in (("body", body), ("truncated", cut or None), ("url", c.get("url")),
                                         ("updated_at", c.get("updatedAt"))) if v is not None}
            break
    body, cut = _text(node.get("body"), BODY_CHARS)
    clock = now or time.time
    n = int(number)
    return redact_doc({
        "schema": SCHEMA, "read_at": Q._iso(datetime.fromtimestamp(clock(), timezone.utc)), "key": f"{repo}#{n}",
        "state": node.get("state"), "row": row, "body": body, "body_truncated": cut,
        "size": {"additions": node.get("additions"), "deletions": node.get("deletions"), "files": row.get("files")},
        "files": files, "files_truncated": int(row.get("files") or 0) > len(files),
        "threads": threads[:MAX_THREADS], "threads_open": sum(not t["resolved"] for t in threads),
        "reviews": reviews[:MAX_REVIEWS], "ai_review": next((r for r in reviews if r["kind"] == "ai-review"), None),
        "summary": summary,
        "commands": {"view": f"gh pr view {n} --repo {repo} --web", "diff": f"gh pr diff {n} --repo {repo}",
                     "checkout": f"gh pr checkout {n} --repo {repo}", **({"next": row["next"]["command"]} if row["next"].get("command") else {})},
    })


def render_detail(doc: dict) -> str:
    row = doc["row"]
    size = doc.get("size") or {}
    out = [f"{row['title']}", f"{row['url']}  ·  {'draft' if row.get('draft') else str(doc.get('state') or '').lower()}  ·  "
           f"+{size.get('additions')} −{size.get('deletions')} in {size.get('files')} file(s)  ·  by {row.get('author')}",
           f"next: {pq.WHO_TITLES.get(row['next']['who'], row['next']['who'])}: {row['next']['action']} — {row['next']['why']}", "",
           Q.render_ready(row)]
    for d in row.get("decisions") or []:
        out += ["", f"question [{d['id']}] " + ("OPEN" if d.get("open") else f"answered {(d.get('decided') or {}).get('choice')}") + f": {d['question']}"]
        out += [f"  {'(x)' if o.get('chosen') else '( )'} {o['key']}. {o['text']}" + ("   ← suggested" if d.get("suggested") == o["key"] else "")
                for o in d.get("options") or []]
    gated = [f for f in doc.get("files") or [] if f.get("gated")]
    if gated:
        out += ["", f"gated files ({len(gated)}):"] + [f"  {f['path']}  +{f.get('additions', 0)} −{f.get('deletions', 0)}" for f in gated[:12]]
    open_threads = [t for t in doc.get("threads") or [] if not t["resolved"]]
    if open_threads:
        out += ["", f"open review threads ({doc.get('threads_open')}):"]
        out += [f"  {t.get('path')}:{t.get('line') or '?'}  {t.get('author')}: {str(t.get('body') or '').splitlines()[0][:140] if t.get('body') else ''}"
                for t in open_threads[:10]]
    ai = doc.get("ai_review")
    if ai:
        out += ["", "AI review" + ("" if ai.get("on_head") else " (of an earlier commit)") + f": {ai.get('url')}",
                *("  " + ln for ln in str(ai.get("body") or "").splitlines()[:12])]
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Plans: what waits for a confirm, and what was applied
# --------------------------------------------------------------------------- #
def _age_days(stamp: Any, now: float) -> float | None:
    try:
        at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0.0, (now - at.timestamp()) / 86400)


def plans(root: Path = Q.ROOT, *, state: str = "pending", limit: int = MAX_PLANS, now: Callable[[], float] | None = None) -> dict:
    """The stored plans, newest first. `pending` is a plan with something to do that nobody applied and
    that is younger than PENDING_DAYS; `applied` carries its result. Each says who proposed it and why,
    and whether an agent may apply it under standing approval; `audit` is the audit record's tail."""
    if state not in ("pending", "applied", "all"):
        raise ValueError("state must be pending, applied or all")
    clock = now or time.time
    base = Q.state_dir(root)
    try:
        files = sorted((base / "plans").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        files = []
    out, counts = [], {"pending": 0, "applied": 0, "stale": 0}
    for path in files:
        doc = Q._read(path)
        if not isinstance(doc, dict) or doc.get("schema") != pq.PLAN_SCHEMA or not re.fullmatch(r"[0-9a-f]{16}", str(doc.get("plan_id") or "")):
            continue
        result = Q._read(base / "results" / path.name)
        result = result if isinstance(result, dict) else None
        age = _age_days(doc.get("created_at"), clock())
        todo = int((doc.get("counts") or {}).get("do") or 0)
        kind = "applied" if result else "stale" if (age is None or age > PENDING_DAYS or not todo) else "pending"
        counts[kind] += 1
        if state != "all" and kind != state:
            continue
        if len(out) >= limit:
            continue
        item = {"plan_id": doc["plan_id"], "action": doc.get("action"), "title": doc.get("title"), "op": doc.get("op"),
                "state": kind, "created_at": doc.get("created_at"), "counts": doc.get("counts"), "enabled": doc.get("enabled"),
                "proposed_by": doc.get("proposed_by"), "rationale": doc.get("rationale"), "standing": doc.get("standing"),
                "keys": [i.get("key") for i in doc.get("items") or [] if i.get("do")][:50],
                "params": {k: v for k, v in (doc.get("params") or {}).items() if k in ("note", "reason", "task", "question", "choice", "id")}}
        if result:
            item["result"] = {k: result.get(k) for k in ("applied_at", "actor", "standing", "ok", "failed")}
        out.append({k: v for k, v in item.items() if v not in (None, {}, [])})
    cfg = pq.config(Q.load_fleet(root))
    return redact_doc({"schema": PLANS_SCHEMA, "state": state, "plans": out, "counts": counts,
                       "standing": pq.standing_view(cfg), "standing_used": Q.standing_ops(root, clock()),
                       "audit": list(reversed(Q.audit_lines(root, 40)))})


def render_plans(doc: dict) -> str:
    c, st = doc["counts"], doc["standing"]
    out = [f"plans: {c['pending']} waiting for a confirm · {c['applied']} applied · {c['stale']} stale",
           "standing approval: " + (f"ON for {', '.join(st['actions'])}; {doc['standing_used']} of {st['per_hour']} ops used this hour"
                                    if st["enabled"] else "off")]
    for p in doc["plans"]:
        who = f" · proposed by {p['proposed_by']}" if p.get("proposed_by") else ""
        res = p.get("result") or {}
        tail = (f" · applied {res.get('applied_at')} by {res.get('actor')}" + (" (standing)" if res.get("standing") else "")
                + f": {res.get('ok')} ok, {res.get('failed')} failed") if res else ""
        out.append(f"  {p['plan_id']}  {p.get('title')}: {(p.get('counts') or {}).get('do', 0)} to do{who}{tail}")
        if p.get("rationale"):
            out.append(f"      why: {p['rationale']}")
    return "\n".join(out)
