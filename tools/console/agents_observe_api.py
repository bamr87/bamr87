"""Console routes for agents-observe: GET /api/agents/observe/* (read-only).

Each route calls agents_observe.py, which GETs only an allowlist of
agents-observe paths. Added by add_routes so app.py stays inside its size.
"""
from __future__ import annotations

import agents_observe as observe


UNREADABLE = "agents-observe could not be read; the console's log has the reason"


def add_routes(app, require_token) -> None:
    from fastapi import Depends, HTTPException, Query
    from starlette.concurrency import run_in_threadpool

    def _run(fn, **kw):
        try:
            return fn(**kw)
        except observe.ObserveError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        except Exception as exc:  # noqa: BLE001
            import sys
            sys.stderr.write(f"[console] agents-observe: {exc}\n")
            raise HTTPException(status_code=502, detail=UNREADABLE) from None

    @app.get("/api/agents/observe/status", dependencies=[Depends(require_token)])
    async def observe_status() -> dict:
        """agents-observe health, version, newest event, counts. Read-only."""
        return await run_in_threadpool(_run, observe.status)

    @app.get("/api/agents/observe/sessions", dependencies=[Depends(require_token)])
    async def observe_sessions(
        window: str = Query(default="24h", max_length=8),
        project: str = Query(default="", max_length=80),
        host: str = Query(default="", max_length=8),
        agent_class: str = Query(default="", max_length=40),
        state: str = Query(default="", max_length=16),
        limit: int = Query(default=25, ge=1, le=observe.MAX_SESSIONS),
        timeline: bool = Query(default=False),
    ) -> dict:
        """Sessions in the window, folded with twindash's state rules; timeline adds each one's activity lane."""
        return await run_in_threadpool(
            _run, observe.sessions, window=window, project=project, host=host,
            agent_class=agent_class, state=state, limit=limit, timeline=timeline,
        )

    @app.get("/api/agents/observe/session", dependencies=[Depends(require_token)])
    async def observe_session(
        session: str = Query(..., min_length=1, max_length=80),
        include: str = Query(default="summary", max_length=80),
    ) -> dict:
        """One session: header, and optional prompts, tools, failures, the subagent tree, usage, compactions, and links."""
        return await run_in_threadpool(_run, observe.session_detail, session=session, include=include)

    @app.get("/api/agents/observe/events", dependencies=[Depends(require_token)])
    async def observe_events(
        session: str = Query(..., min_length=1, max_length=80),
        since: str = Query(default="", max_length=40),
        hook: str = Query(default="", max_length=40),
        search: str = Query(default="", max_length=200),
        limit: int = Query(default=50, ge=1, le=observe.MAX_EVENTS),
        offset: int = Query(default=0, ge=0, le=100000),
    ) -> dict:
        """Folded event timeline for one session. GET events may correct stored status upstream."""
        return await run_in_threadpool(
            _run, observe.events, session=session, since=since, hook=hook,
            search=search, limit=limit, offset=offset,
        )

    @app.get("/api/agents/observe/waiting", dependencies=[Depends(require_token)])
    async def observe_waiting(window: str = Query(default="24h", max_length=8)) -> dict:
        """Sessions with an open ask (permission, question, approval) vs stale pending flags and idle notices."""
        return await run_in_threadpool(_run, observe.waiting, window=window)

    @app.get("/api/agents/observe/flow", dependencies=[Depends(require_token)])
    async def observe_flow(window: str = Query(default="24h", max_length=8)) -> dict:
        """Working, waiting and idle time, who needs the maintainer now, and slow tools by p50 and p95."""
        return await run_in_threadpool(_run, observe.flow, window=window)

    @app.get("/api/agents/observe/summary", dependencies=[Depends(require_token)])
    async def observe_summary(
        window: str = Query(default="24h", max_length=8),
        group_by: str = Query(default="project", max_length=16),
        timeline: bool = Query(default=False),
    ) -> dict:
        """Window totals and one grouping: hooks, tools, failures and their causes, denials, tokens and cost where
        transcripts exist, cost per day and what subagents took; timeline adds each group's activity lane."""
        return await run_in_threadpool(_run, observe.summary, window=window, group_by=group_by, timeline=timeline)
