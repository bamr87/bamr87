"""The console's door to JEV and jevv (ADR 0036, docs/JEV.md), the same on every node that runs the console:

  GET  /api/jevv/loops             what each loop achieved and what one accepted result cost (loop-evaluation/v1)
  POST /api/jevv/decide            who should act next on one prompt, command, CI failure or issue, and which skill fits
  GET  /api/jevv/queue             who should take each open issue in the pipeline's snapshot (jevv-queue/v1)
  GET  /api/jevv/direction         what the session hooks recorded this month: counts and sizes, no text
  GET  /api/jev                    whether a typed question would be answered now, and why not
  POST /api/jev/v1/systemone       ask typed questions of the pinned decision model

The `jevv` routes never call a model (constitution § 35.7). The last takes and returns the System One request, so a
client of that API works with its base address set to `<console>/api/jev`; which provider answers is a line in
_data/fleet.yml, and the caller neither knows nor chooses. Its answers are advice: no loop reads them, and each
one is recorded. Every route runs the code the command line runs (`python3 -m tools.jev value | decide | typed`).
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _jev():
    """JEV's and jevv's modules, imported from the hub root when first asked (core._jev's precedent)."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from tools.jev import common, typed  # noqa: PLC0415
    from tools.jev.decide import cli  # noqa: PLC0415
    from tools.jev.typed import service  # noqa: PLC0415
    from tools.jev.value import evaluate  # noqa: PLC0415
    return evaluate, service, typed, common, cli


def add_routes(app, require_token) -> None:
    """Add the routes to `app`, behind `require_token`. Plain functions: FastAPI runs them in its thread pool."""
    from fastapi import Body, Depends, Header, HTTPException, Query

    @app.get("/api/jevv/loops", dependencies=[Depends(require_token)])
    def jevv_loops(periods: int = Query(default=2, ge=1, le=6),
                   loop: str = Query(default="", pattern=r"^[a-z0-9-]{0,40}$")) -> dict:
        """What each loop filed, what was accepted, what it cost and the cost per accepted result, over the last
        `periods` 14-day spend records. Advisory; `available: false` says why when a record cannot be read."""
        evaluate, *_ = _jev()
        try:
            return evaluate.report(REPO_ROOT, periods=periods, loop=loop)
        except evaluate.learn.ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/jevv/decide", dependencies=[Depends(require_token)])
    def jevv_decide(event: dict = Body(...)) -> dict:
        """One event in, one decision out (jevv-decision/v1). `{"kind": "ci", "cause", "evidence", "workflow", "step",
        "attempt", "failures", "on_main"}`, `{"kind": "issue", "title", "body", "type", "size", "stage", …}`,
        `{"kind": "command", "tool", "text", "ok", "error", "output_chars"}` or `{"kind": "prompt", "text"}`.
        Rules only: no model is asked, nothing is recorded or changed. 400 names the field that is wrong."""
        *_, cli = _jev()
        try:
            return cli.ask(event, REPO_ROOT)
        except cli.engine.InvalidEvent as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/jevv/queue", dependencies=[Depends(require_token)])
    def jevv_queue(to: str = Query(default="", pattern=r"^(self|wait|rerun|script|agent|person)?$"),
                   limit: int = Query(default=100, ge=1, le=1000)) -> dict:
        """Who should take each open issue, highest priority first: an agent (and how strong), a person, or nobody
        yet, with the rule and what an agent has cost per accepted result. `to` keeps one taker's rows."""
        *_, cli = _jev()
        doc = cli.queue(REPO_ROOT)
        rows = [r for r in doc["rows"] if not to or r["to"] == to]
        return {**doc, "matched": len(rows), "rows": rows[:limit]}

    @app.get("/api/jevv/direction", dependencies=[Depends(require_token)])
    def jevv_direction(month: str = Query(default="", pattern=r"^(\d{4}-\d{2})?$")) -> dict:
        """What the session hooks decided over one month (this one when left out): transactions by kind and rule,
        calls and output size by command class, and the skills suggested. The records hold no text."""
        *_, cli = _jev()
        return cli.report(REPO_ROOT, month)

    @app.get("/api/jev", dependencies=[Depends(require_token)])
    def jev_status() -> dict:
        """Whether the pinned decision model would answer a typed question now: ready, mode, model, reason."""
        _, service, _, common, _ = _jev()
        return service.status(common.load_fleet())

    @app.post("/api/jev/v1/systemone", dependencies=[Depends(require_token)])
    def jev_ask(request: dict = Body(...), x_jev_caller: str = Header(default="", max_length=80)) -> dict:
        """Ask typed questions about a state: `{"state": …, "questions": {name: {"type": "noul" | "choice" |
        "score", "instructions": …, "criteria": …}}}`. Answers carry a probability per allowed answer and one
        confidence. 400 the request is wrong, 502 the model's answer is not one that was offered, 503 nothing
        answers now (off, unpinned, not serving): keep your own rule."""
        _, service, typed, common, _ = _jev()
        try:
            return service.answer(request, fleet=common.load_fleet(), root=REPO_ROOT, caller=x_jev_caller or "http")
        except typed.InvalidQuestion as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except typed.InvalidAnswer as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        except common.JevError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
