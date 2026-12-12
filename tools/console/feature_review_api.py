#!/usr/bin/env python3
"""feature_review_api — the weekly feature review's routes (ADR 0030, docs/FEATURE-REVIEW.md).

  GET  /api/features/review          the week: the summary, every finding joined with its decision and its state
                                     on the page (new · open · held · approved · applied · dismissed · resolved ·
                                     expired), the cross-repo clusters, the capability table, the last runs
  POST /api/features/review/decide   ONE action on many findings: approve · modify · hold · dismiss, with a note and,
                                     for modify, the edits; writes _data/feature_decisions.yml in the working tree
  POST /api/features/review/apply    the approved findings as roadmap and feature fragments: `write: false` shows
                                     the files, `write: true` writes them to the working tree and marks the
                                     decisions applied; never commits

Behind the console's token. The pass (`tools/dash features review run`) is the only writer of
_data/feature_review.yml; these routes write only the decisions and, on apply, the fragments — the same posture as
the editorial plan's approve and reject. The published snapshot carries `review_doc` read-only. They live here,
and not in app.py, because app.py is held to its size (docs/ARCHITECTURE.md); app.py calls `add_routes` once.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS.parent) not in sys.path:      # `tools.feature_review` is a package of the hub root
    sys.path.insert(0, str(_TOOLS.parent))
from tools.feature_review import apply as fr_apply  # noqa: E402
from tools.feature_review import gather as fr_gather  # noqa: E402
from tools.feature_review import ledger as fr_ledger  # noqa: E402
from tools.feature_review.config import ACTIONS, config, hub_repo, load_fleet  # noqa: E402

RUNS_SHOWN = 6


class Decide(BaseModel):
    keys: list[str] = Field(..., min_length=1, max_length=500)
    action: str = Field(..., pattern=r"^(approve|modify|hold|dismiss)$")
    note: str | None = Field(default=None, max_length=500)
    edits: dict[str, str] | None = None
    by: str | None = Field(default=None, max_length=64)


class Apply(BaseModel):
    write: bool = False


def review_doc(root: Path, *, local: bool = True) -> dict:
    """The page's document. `local=False` is the published snapshot: the same facts, nothing writable."""
    doc = fr_ledger.load(root / fr_ledger.LEDGER)
    decisions = fr_ledger.load_decisions(root / fr_ledger.DECISIONS)
    cfg = config(load_fleet(root))
    present = bool(doc.get("generated_at"))
    return {
        "present": present, "writable": local, "week": doc.get("week"), "generated_at": doc.get("generated_at"),
        "summary": fr_ledger.summary(doc, decisions) if present else {},
        "rows": fr_ledger.view(doc, decisions),
        "clusters": [c for c in doc.get("clusters") or [] if isinstance(c, dict)],
        "capabilities": doc.get("capabilities") or [],
        "runs": list(reversed((doc.get("runs") or [])[-RUNS_SHOWN:])),
        "repos": doc.get("repos") or {}, "skipped": doc.get("skipped") or [],
        "actions": list(ACTIONS), "priorities": ["P0", "P1", "P2", "P3"], "efforts": ["S", "M", "L", "XL"],
        "config": {"weekday": cfg.get("weekday"), "run_usd": cfg.get("run_usd"), "monthly_usd": cfg.get("monthly_usd"),
                   "ai": bool(cfg["ai"].get("enabled", True)),
                   "models": {r: cfg[r].get("model") for r in ("critic", "librarian", "harmonizer")}},
        "commands": {"scan": "tools/dash features review scan", "run": "tools/dash features review run --yes",
                     "apply": "tools/dash features review apply --write"},
    }


def _git_diff(root: Path, paths: list[str]) -> str:
    if not paths:
        return ""
    try:
        out = subprocess.run(["git", "-C", str(root), "diff", "--no-color", "--", *paths], capture_output=True,
                             text=True, timeout=20)
        return out.stdout[-20000:]
    except (OSError, subprocess.SubprocessError):
        return ""


def add_routes(app: FastAPI, require_token: Callable, instance: Callable[[], Path]) -> None:
    """Add the routes to `app`, behind `require_token`; `instance()` is the checkout this console shows (ADR 0011)."""
    guarded = [Depends(require_token)]

    @app.get("/api/features/review", dependencies=guarded)
    def features_review() -> dict:
        """The week's feature findings, joined with the maintainer's decisions."""
        return review_doc(instance())

    @app.post("/api/features/review/decide", dependencies=guarded)
    def features_review_decide(req: Decide) -> dict:
        """One action on many findings, written to _data/feature_decisions.yml in the working tree."""
        root = instance()
        doc = fr_ledger.load(root / fr_ledger.LEDGER)
        decisions = fr_ledger.load_decisions(root / fr_ledger.DECISIONS)
        try:
            res = fr_ledger.decide(decisions, doc, req.keys, req.action, by=req.by or "console",
                                   today=dt.date.today(), note=req.note, edits=req.edits)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if res["decided"]:
            (root / fr_ledger.DECISIONS).write_text(fr_ledger.dump_decisions(decisions), encoding="utf-8")
        return {**res, "summary": fr_ledger.summary(doc, decisions), "diff": _git_diff(root, [str(fr_ledger.DECISIONS)])}

    @app.post("/api/features/review/apply", dependencies=guarded)
    def features_review_apply(req: Apply) -> dict:
        """The approved findings as files: shown, or written to the working tree (never committed)."""
        root = instance()
        doc = fr_ledger.load(root / fr_ledger.LEDGER)
        decisions = fr_ledger.load_decisions(root / fr_ledger.DECISIONS)
        today = dt.date.today()
        steps = fr_apply.plan(root, doc, decisions, fr_gather.load_registry(root), today, hub_repo(load_fleet(root)))
        written: list[str] = []
        if req.write and steps:
            written = fr_apply.write(root, steps, decisions, today)
            (root / fr_ledger.DECISIONS).write_text(fr_ledger.dump_decisions(decisions), encoding="utf-8")
        return {"steps": steps, "written": written, "wrote": bool(written),
                "diff": _git_diff(root, [str(fr_ledger.DECISIONS)]) if written else ""}
