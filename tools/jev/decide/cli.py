"""
File: tools/jev/decide/cli.py
Description: `python3 -m tools.jev decide`: ask for one decision, list who should take every
             open issue and failing workflow, see what the hooks recorded, or replay past
             sessions. Everything reads; the only writer is the hook.
Usage: python3 -m tools.jev decide ask FILE|-        {"kind": "ci", "cause": "auth", …}; `-` reads stdin
       python3 -m tools.jev decide skills TEXT…
       python3 -m tools.jev decide queue [--to person|agent|…] [--limit N] [--json]
       python3 -m tools.jev decide report [--month YYYY-MM] [--json]
       python3 -m tools.jev decide replay [--days N] [--json]
Dependencies: PyYAML for `queue` (the committed snapshots); the rest is the standard library.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import engine, journal, replay
from .skills import Router, load

ROOT = Path(__file__).resolve().parents[3]
QUEUE_SCHEMA = "jevv-queue/v1"
#: The loop whose cost per accepted result stands for "an agent takes it" (tools/jev/value).
COST_LOOP = {"issue": "issue-pipeline", "ci": "fleet-doctor"}


def _unit_costs(root: Path) -> dict[str, float | None]:
    """What one accepted result has cost each kind's loop, from jevv's own evaluation; None when unknown."""
    from ...fleetcore import learn  # noqa: PLC0415  the hook needs neither, and they read the spend record
    from ..value import evaluate  # noqa: PLC0415
    try:
        doc = evaluate.report(root, periods=2)
    except (learn.ConfigError, OSError):
        return dict.fromkeys(COST_LOOP)
    unit = {row["loop"]: row.get("unit_cost_usd") for row in doc.get("loops") or []}
    return {kind: unit.get(loop) for kind, loop in COST_LOOP.items()}


def queue(root: Path = ROOT, *, costs: Mapping[str, float | None] | None = None) -> dict[str, Any]:
    """Who should take each open issue in the issue pipeline's snapshot, and what an agent has cost for one.

    The decision is the snapshot's own when it carries one (the pipeline had the issue's body); an older row is
    decided from its title, stage, size and gaps."""
    import yaml  # noqa: PLC0415  the hook must not pay for it
    path = root / "_data" / "issue_pipeline.yml"
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return {"schema": QUEUE_SCHEMA, "available": False, "reason": f"{path.name} cannot be read: {exc}", "rows": []}
    unit = dict(costs) if costs is not None else _unit_costs(root)
    router = Router(load(root))
    rows = []
    for item in doc.get("backlog") or []:
        given = item.get("direction")
        if isinstance(given, str) and given.count("/") == 2:
            to, tier, rule = given.split("/")
            why, skills = "decided from the whole issue when the queue was built", []
        else:
            found = decide_issue(item, router=router)
            to, tier, rule, why, skills = found.to, found.tier, found.rule, found.why, list(found.skills)
        rows.append({"ref": f"{item.get('nwo')}#{item.get('number')}", "title": item.get("title"), "to": to, "tier": tier,
                     "rule": rule, "why": why, "skills": skills, "priority": item.get("priority"),
                     "size": item.get("size"), "cost_usd": unit.get("issue") if to == "agent" else 0 if to == "wait" else None})
    order = {to: i for i, to in enumerate(engine.DELEGATES)}
    rows.sort(key=lambda r: (str(r["priority"] or "P9"), order[r["to"]], r["ref"]))
    return {"schema": QUEUE_SCHEMA, "available": True, "generated_at": str(doc.get("generated_at") or ""),
            "totals": dict(Counter(r["to"] for r in rows)), "agent_cost_usd": unit.get("issue"), "rows": rows}


def decide_issue(item: Mapping[str, Any], *, body: str = "", router: Router | None = None) -> engine.Decision:
    """One row of the issue pipeline (`_data/issue_pipeline.yml`, or its generator's own) → who takes it."""
    title = str(item.get("title") or "")
    labels = {str(label).lower() for label in item.get("labels") or []}
    gaps = [str(g.get("what") or g.get("id")) for g in item.get("gaps") or [] if g.get("by") == "human"]
    gaps += ["the `needs-amr` label"] if "needs-amr" in labels else []
    return engine.issue(title=title, body=body, type=str(item.get("type") or ""), size=str(item.get("size") or ""),
                        stage=str(item.get("stage") or ""), autonomy=str(item.get("autonomy") or ""), human_gaps=gaps,
                        open_blockers=len(item.get("open_blockers") or []),
                        skills=[m.name for m in router.match(title)] if router else ())


def _print_queue(doc: Mapping[str, Any], to: str, limit: int) -> None:
    if not doc["available"]:
        print(f"jevv: {doc['reason']}")
        return
    cost = doc["agent_cost_usd"]
    print(f"{len(doc['rows'])} open issues as of {doc['generated_at']}: "
          + ", ".join(f"{n} → {k}" for k, n in sorted(doc["totals"].items(), key=lambda kv: -kv[1]))
          + (f". An agent has cost ${cost:.2f} per accepted result here." if cost else ". What an agent costs is unknown."))
    shown = [r for r in doc["rows"] if not to or r["to"] == to]
    for r in shown[:limit]:
        who = f"{r['to']} ({r['tier']})" if r["tier"] else r["to"]
        print(f"  {r['priority'] or '-':3} {who:17} {r['ref']:32} {str(r['title'])[:70]}\n      {r['why']}"
              + (f" [{', '.join(r['skills'])}]" if r["skills"] else ""))
    if len(shown) > limit:
        print(f"  … {len(shown) - limit} more (--limit)")


def report(root: Path = ROOT, month: str = "") -> dict[str, Any]:
    """What the hooks recorded in one month (`YYYY-MM`; this month when empty)."""
    path = journal.file_for(root, dt.datetime.now(dt.timezone.utc))
    return journal.summary(journal.read(path.with_name(f"{Path(month).name}.jsonl") if month else path))


def ask(event: Mapping[str, Any], root: Path = ROOT) -> dict[str, Any]:
    """One event → its decision as a document. A prompt event may give its `text`: the router reads it here."""
    if event.get("kind") == "prompt" and "text" in event:
        if not isinstance(event["text"], str) or set(event) - {"kind", "text"}:
            raise engine.InvalidEvent("a prompt event takes `text`, or `skills` and `named`")
        matches = Router(load(root)).match(event["text"])
        event = {"kind": "prompt", "skills": [m.name for m in matches], "named": any(m.how == "named" for m in matches)}
    found = engine.decide(event)
    doc = found.doc()
    if found.to == "agent":
        doc["cost_usd"] = _unit_costs(root).get(found.kind)
    return doc


def add_arguments(p: argparse.ArgumentParser) -> None:
    sub = p.add_subparsers(dest="verb", required=True)
    one = sub.add_parser("ask", help="one event in, its decision out (JSON)")
    one.add_argument("file", help="a JSON file, or - for stdin")
    words = sub.add_parser("skills", help="the skills that fit a request")
    words.add_argument("text", nargs="+")
    q = sub.add_parser("queue", help="who should take each open issue")
    q.add_argument("--to", choices=engine.DELEGATES, default="", help="only the ones for this taker")
    q.add_argument("--limit", type=int, default=25)
    r = sub.add_parser("report", help="what the hooks recorded this month")
    r.add_argument("--month", default="", help="YYYY-MM")
    back = sub.add_parser("replay", help="run past sessions through the rules; writes nothing")
    back.add_argument("--days", type=int, default=0, help="only transcripts touched in the last N days")
    for s in (q, r, back):
        s.add_argument("--json", action="store_true")


def main(args: argparse.Namespace) -> int:
    if args.verb == "ask":
        try:
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            event = json.loads(text)
            if not isinstance(event, dict):
                raise engine.InvalidEvent("an event is a JSON object")
            print(json.dumps(ask(event), indent=1, ensure_ascii=False))
        except (OSError, ValueError) as exc:
            print(f"jevv: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.verb == "skills":
        found = Router(load(ROOT)).match(" ".join(args.text))
        print("\n".join(f"{m.name}  ({m.how})" for m in found) or "none")
        return 0
    if args.verb == "queue":
        doc = queue()
        if args.json:
            print(json.dumps(doc, indent=1, ensure_ascii=False))
        else:
            _print_queue(doc, args.to, args.limit)
        return 0 if doc["available"] else 1
    if args.verb == "report":
        doc = report(month=args.month)
        print(json.dumps(doc, indent=1)) if args.json else journal.print_summary(doc)
        return 0
    doc = replay.replay(ROOT, days=args.days)
    print(json.dumps(doc, indent=1)) if args.json else replay.print_replay(doc)
    return 1 if doc["fields_with_foreign_text"] or doc["undecided"] else 0
