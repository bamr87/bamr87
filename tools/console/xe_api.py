"""The console's door to the hourly xe meter (tools/xe_meter): GET /api/xe/meter.

The meter's host timer writes the checkout's gitignored .fleet/xe-meter/; this route returns the latest
report, and `refresh=1` measures the machine again. A refresh reaches the node's Prometheus and live feed
only from a console running on the host (tools/xe_meter/README.md). The route is added to the app itself
by `add_routes`, as in pr_api and orchestration_api, so everything that walks `app.routes` sees a plain
route. Docs: docs/OBSERVABILITY.md.
"""
from __future__ import annotations

import sys

import xe_meter.meter as xe_meter

UNREADABLE = "the xe meter could not produce a report; the console's log has the reason"


def add_routes(app, require_token) -> None:
    """Add GET /api/xe/meter to `app`, behind `require_token`."""
    from fastapi import Depends, HTTPException, Query
    from starlette.concurrency import run_in_threadpool

    @app.get("/api/xe/meter", dependencies=[Depends(require_token)])
    async def xe_meter_doc(refresh: bool = Query(default=False)) -> dict:
        """The latest hourly xe report. refresh=1 measures the machine again."""
        try:
            return await run_in_threadpool(xe_meter.current, refresh)
        except Exception as exc:  # the meter reads files, sockets and subprocesses; any of them can fail
            sys.stderr.write(f"[console] xe meter: {exc}\n")
            raise HTTPException(status_code=502, detail=UNREADABLE)
