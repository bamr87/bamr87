"""
orchestration_api — the console's door to the loop index (fleetcore.orchestration; docs/ORCHESTRATION.md).

    GET /api/orchestration           every loop: its switches, schedule, agents, budget, learning keys, findings
    GET /api/orchestration/{loop}    one loop with every setting it has, where each lives, and which of
                                     them the Config page can edit today

Read-only: it reads committed files in the checkout through fleetcore and adds
what only the console knows — a cron in words, and whether a setting is one of the
Config page's fields (core.CONFIG_FIELDS). The documents are plain functions
(`index_doc`, `loop_doc`) because the static build (snapshot.py) renders them with
PyYAML alone; FastAPI is imported only when the app adds the routes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import core
from fleetcore import orchestration as forch

LOOP_ID = r"^[a-z0-9][a-z0-9_-]{0,47}$"


def _with_words(record: dict) -> dict:
    sched = record["schedule"]
    return {**record, "schedule": {**sched, "human": core.describe_cron(sched["contract"]) if sched["contract"] else None}}


def _log(exc: Exception) -> None:
    """The exact reason goes to the console's log; a response carries core.LOOPS_UNREADABLE,
    never an exception's text."""
    sys.stderr.write(f"[console] the loop index did not load: {exc}\n")


def index_doc(root: Path | None = None) -> dict:
    """The list document for `root` (default: the instance shown, as /api/graph and /api/learn),
    or `available: false` with what to do when the index does not load."""
    try:
        doc = forch.view(root or core.INSTANCE)
    except forch.ConfigError as exc:
        _log(exc)
        return {"schema": forch.SCHEMA, "available": False, "error": core.LOOPS_UNREADABLE, "loops": [], "findings": []}
    return {**doc, "available": True, "loops": [_with_words(lp) for lp in doc["loops"]]}


def loop_doc(loop: str, root: Path | None = None) -> dict:
    """One loop with every setting. Raises KeyError for a loop the index lacks and
    forch.ConfigError when the index does not load."""
    doc = forch.view(root or core.INSTANCE, loop)
    record = _with_words(doc["loop"])
    fields = core.CONFIG_FIELDS
    settings = [{**row, "editable": row["path"] in fields,
                 "kind": (fields.get(row["path"]) or {}).get("kind")} for row in record["settings"]]
    return {**doc, "loop": {**record, "settings": settings}}


def add_routes(app, require_token) -> None:
    """Add the two GET routes to `app`, behind `require_token`. They are added to the app itself and not
    through an included router, so everything that walks `app.routes` still sees plain routes (as pr_api)."""
    from fastapi import Depends, HTTPException, Path as PathParam

    guarded = [Depends(require_token)]

    @app.get("/api/orchestration", dependencies=guarded)
    def orchestration_index() -> dict:
        return index_doc()

    @app.get("/api/orchestration/{loop}", dependencies=guarded)
    def orchestration_loop(loop: str = PathParam(pattern=LOOP_ID)) -> dict:
        try:
            return loop_doc(loop)
        except forch.ConfigError as exc:
            _log(exc)
            raise HTTPException(status_code=500, detail=core.LOOPS_UNREADABLE)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no loop {loop!r} in orchestration.loops")
