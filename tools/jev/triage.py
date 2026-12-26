"""
File: tools/jev/triage.py
Description: One typed question for issue triage, in shadow: must the repository owner act on
             this issue before an agent can finish it? jevv's rules (tools/jev/decide) answer
             first and for free. The pinned decision model is asked only about the issues the
             rules would hand to an agent, which is where they miss most, and its answer is
             recorded beside theirs. Nothing reads it: no label, tier or queue changes
             (ADR 0036; `jev.typed.mode` has no value in which an answer is acted on).
             The model runs on this node, so an issue's text never leaves it, and the record
             keeps the issue's reference and digests, never its words.
Usage: python3 -m tools.jev typed triage [--limit N] [--json]
Tests: tools/test_jev_triage.py; test/evals/jev-owner-question/ holds the question to real issues.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .common import JevError
from .decide import cli as direction
from .decide.journal import main_root
from .typed import InvalidAnswer, service

SCHEMA = "jev-triage-shadow/v1"
CALLER = "triage"
QUESTIONS: dict[str, Any] = {"owner": {
    "type": "noul", "instructions": "Must the repository owner act on this issue before a coding agent can finish it?",
    "criteria": {"true": "It needs a decision, a credential, an account or repository setting, money, a deployment or an "
                         "approval that only the owner can give",
                 "false": "A coding agent can write the change as a pull request, and the owner only reviews it"}}}
#: What the model reads of a body. The bar and this length were chosen on 163 older issues, then scored once on 93
#: newer ones (docs/JEV.md, "The owner question, in shadow"). Change either and the eval set runs again.
BODY_CHARS = 3000
BAR = 0.30


def state(title: str, body: str) -> dict[str, str]:
    """What the model is shown. No labels: some of them say the answer."""
    return {"title": title, "body": (body or "")[:BODY_CHARS]}


def says(chance: float) -> str:
    return "person" if chance >= BAR else "agent"


def bodies(lake: Path, refs: Iterable[str]) -> dict[str, tuple[str, str]]:
    """`owner/repo#n` → (title, body) for the refs the lake holds, opened read-only."""
    if not lake.is_file():
        raise JevError(f"no lake at {lake}: `tools/dash lake sync` builds one")
    found = {}
    conn = sqlite3.connect(f"file:{lake}?mode=ro", uri=True)
    try:
        for ref in refs:
            nwo, _, number = ref.rpartition("#")
            row = conn.execute("SELECT title, body FROM issues WHERE nwo = ? AND number = ? AND is_pr = 0",
                               (nwo, int(number))).fetchone()
            if row:
                found[ref] = (str(row[0] or ""), str(row[1] or ""))
    except sqlite3.Error as exc:
        raise JevError(f"the lake cannot be read ({exc})") from None
    finally:
        conn.close()
    return found


def asked_before(rows: Iterable[Mapping[str, Any]], digest: str) -> dict[tuple[str, str], float]:
    """(ref, input digest) → the chance already recorded by this model for this question: an unchanged issue is not
    asked twice."""
    wanted = service.digest(QUESTIONS)
    return {(r["about"], r["input_sha256"]): r["answers"][0]["probabilities"][0] for r in rows
            if r.get("caller") == CALLER and r.get("outcome") == "answered" and r.get("about")
            and r.get("model_digest") == digest and r.get("questions_sha256") == wanted}


def run(fleet: dict[str, Any], *, root: Path, lake: Path, limit: int = 0, queue: Mapping[str, Any] | None = None,
        **seams: Any) -> dict[str, Any]:
    """Ask about every open issue the rules would hand to an agent. `seams` reach service.answer (tests)."""
    cfg = service.load_typed(fleet)
    if cfg.mode == "off" or cfg.pin is None:
        raise service.Unavailable(str(service.status(fleet)["reason"]))
    waiting = queue or direction.queue(root, costs={})
    if waiting.get("available") is False:
        raise JevError(str(waiting["reason"]))
    rows = [r for r in waiting["rows"] if r["to"] == "agent"]
    known = bodies(lake, [r["ref"] for r in rows])
    before = asked_before(service.records(root), cfg.pin.digest)
    out, took, new = [], [], 0
    for row in rows:
        if row["ref"] not in known:
            continue
        shown = state(*known[row["ref"]])
        chance = before.get((row["ref"], service.digest(shown)))
        if chance is None:
            if limit and new >= limit:
                continue
            doc = service.answer({"state": shown, "questions": QUESTIONS}, fleet=fleet, root=root, caller=CALLER,
                                 about=row["ref"], **seams)
            chance, new = doc["answers"]["owner"]["noul"], new + 1
            took.append(doc["jev"]["latency_ms"])
        out.append({"ref": row["ref"], "title": row["title"], "rule": row["rule"], "chance": chance, "says": says(chance)})
    out.sort(key=lambda r: (-r["chance"], r["ref"]))
    return {"schema": SCHEMA, "advisory": True, "model": cfg.pin.model, "bar": BAR, "from_rules": len(rows),
            "not_in_lake": len(rows) - len(known), "asked_now": new, "median_ms": statistics.median(took) if took else None,
            "would_send_to_person": sum(1 for r in out if r["says"] == "person"), "rows": out}


def print_report(doc: Mapping[str, Any]) -> None:
    speed = f", {doc['median_ms']:.0f} ms each" if doc["median_ms"] else ""
    print(f"{doc['model']} read {len(doc['rows'])} of the {doc['from_rules']} open issues the rules give to an agent "
          f"({doc['asked_now']} asked now{speed}; {doc['not_in_lake']} not in the lake).")
    print(f"It would send {doc['would_send_to_person']} of them to a person first. Shadow: nothing acts on this.\n")
    for r in doc["rows"]:
        if r["says"] == "person":
            print(f"  {100 * r['chance']:>3.0f}%  {r['ref']:<34} {str(r['title'])[:90]}")


def main(args: Any, fleet: dict[str, Any]) -> int:
    from ..fleetcore import learn  # noqa: PLC0415  only for where the lake is
    root = service.ROOT
    try:
        doc = run(fleet, root=root, lake=learn.lake_path(main_root(root)), limit=args.limit)
    except (JevError, InvalidAnswer) as exc:   # what was answered before it is recorded, and is not asked again
        print(f"jev typed triage: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(doc, indent=1)) if args.json else print_report(doc)
    return 0
