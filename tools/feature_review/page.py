"""The console page's document (/features/review): the ledger joined with the decisions, plus what the page shows.

Pure and free of any web framework, so the published snapshot (tools/console/snapshot.py) builds it on an
interpreter without FastAPI, and the console's routes (tools/console/feature_review_api.py) serve the same thing.
Docs: docs/FEATURE-REVIEW.md#deciding-the-week.
"""
from __future__ import annotations

from pathlib import Path

from . import ledger
from .config import ACTIONS, EFFORTS, PRIORITIES, config, load_fleet

RUNS_SHOWN = 6


def review_doc(root: Path, *, local: bool = True) -> dict:
    """The page's document. `local=False` is the published snapshot: the same facts, nothing writable."""
    doc = ledger.load(root / ledger.LEDGER)
    decisions = ledger.load_decisions(root / ledger.DECISIONS)
    cfg = config(load_fleet(root))
    present = bool(doc.get("generated_at"))
    return {
        "present": present, "writable": local, "week": doc.get("week"), "generated_at": doc.get("generated_at"),
        "summary": ledger.summary(doc, decisions) if present else {},
        "rows": ledger.view(doc, decisions),
        "clusters": [c for c in doc.get("clusters") or [] if isinstance(c, dict)],
        "capabilities": doc.get("capabilities") or [],
        "runs": list(reversed((doc.get("runs") or [])[-RUNS_SHOWN:])),
        "repos": doc.get("repos") or {}, "skipped": doc.get("skipped") or [],
        "actions": list(ACTIONS), "priorities": list(PRIORITIES), "efforts": list(EFFORTS),
        "config": {"weekday": cfg.get("weekday"), "run_usd": cfg.get("run_usd"), "monthly_usd": cfg.get("monthly_usd"),
                   "ai": bool(cfg["ai"].get("enabled", True)),
                   "models": {r: cfg[r].get("model") for r in ("critic", "librarian", "harmonizer")}},
        "commands": {"scan": "tools/dash features review scan", "run": "tools/dash features review run --yes",
                     "apply": "tools/dash features review apply --write"},
    }
