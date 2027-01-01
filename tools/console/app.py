#!/usr/bin/env python3
"""
app — the Harness Console's HTTP surface (FastAPI).

Thin by design: every route is a call into core.py (state, allowlist, jobs,
contract). Run it with tools/console/run.sh (native) or `docker compose up -d
console`; open http://127.0.0.1:4001/. Interactive API docs at /docs. Both
serve it through dispatch.py, which puts the Django backend (backend/, ADR
0006) beside it on /admin/, /accounts/ and /api/v1/ and runs this module's
Host and token checks (host_refusal, token_ok) in front of Django too.

Security posture: loopback by default; an optional shared secret
(DASH_CONSOLE_TOKEN) is required as `Authorization: Bearer …` on every /api
route when set — the knob for running the console anywhere but localhost.
Binding to loopback is not on its own enough: a page on any site can make the
browser resolve its own hostname to 127.0.0.1 (DNS rebinding) and then speak
to this origin as same-origin, which for a console that can dispatch
workflows and run --apply fan-outs with the operator's FLEET_TOKEN is a real
lever. So every request's Host header is checked against a loopback allowlist
(extend it with DASH_CONSOLE_ALLOWED_HOSTS when fronting the console with a
proxy or a real hostname).
A Content-Security-Policy rides alongside that guard: the page is a built
bundle with no inline script, so `script-src 'self'` holds; frame-src names
the observability UIs the Observe pages embed and the fleet frontends the Apps
page frames (the launcher's own origins, nothing wider), and frame-ancestors
'self' lets only this console frame itself (the Desktop opens its own pages as
windows) and stops every other origin embedding it. The WebSocket the Terminal
page uses never passes through HTTP middleware, so tui_bridge.py repeats the
Host check and adds an Origin check of its own.
Credentials: jobs inherit the process environment exactly like a terminal
would, and every status document reports credential NAMES and presence only —
never a value or a prefix. The /api/auth routes let the operator hand this
process a credential (it lives in the environment a job inherits, dies with the
process, and is written to the gitignored .env only on an explicit confirm) or
hand a GitHub token to `gh auth login --with-token` over stdin, so the one
surface meant to be self-sufficient no longer dead-ends at "go find a
terminal". DASH_CONSOLE_AUTH=off refuses every credential write.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets as _secrets
import sqlite3
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, StreamingResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import code_state
import core
import langgraph_proxy  # /api/langgraph/*: the LangChain page's door to the LangGraph server (ADR 0024)
import decision_index
import gh_projects as gp
import hub_docs  # /api/docs, /doc-assets: the hub's documentation, the Docs page
import github_link as ghl
import page_bridge
import pr_api
import pr_queue
import site_docs
import switches
import tui_bridge
import live
import claude_telemetry
import telemetry_query
import orchestration_api  # /api/orchestration: the loop index, one record per loop (docs/ORCHESTRATION.md)

# The core both surfaces share (tools/fleetcore): the fleet views the TUI
# renders, the keys v1 table, and the bashOS palette.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import xe_api, agents_observe_api, model_plane_api, jev_api, space_api  # noqa: E402  /api/xe/meter; /api/agents/observe/*; /api/model-plane, /api/space (read-only); /api/jevv/*, /api/jev/*
from fleetcore import capacity as fcapacity, resources as fresources  # noqa: E402
from fleetcore import apps as fapps  # noqa: E402
from fleetcore import graph as fgraph  # noqa: E402
from fleetcore import keys as fkeys  # noqa: E402
from fleetcore import learn as flearn  # noqa: E402
from fleetcore import theme as ftheme  # noqa: E402
from fleetcore import views as fviews  # noqa: E402

# The page: a React + Mantine app (web/), built by run.sh into web/dist.
WEB_DIST = Path(os.environ.get("CONSOLE_WEB_DIST") or (Path(__file__).resolve().parent / "web" / "dist"))
jobs = core.JobManager()
# The page bridge: one per process, shared with core._assist (which checks a page session exists before it
# starts a session for it). Its ceiling is _data/fleet.yml assistant.page_access, read on every command.
page = page_bridge.BRIDGE
page.ceiling = core.assistant_page_access
page.fleet_ceiling = core.assistant_fleet_pages
# The audit: a file in the hub checkout (.fleet/assist/, where a restart keeps it and the lake reads it)
# and the same line on stderr, which the console container's log keeps and the log plane ships.
page.audit_path = core.page_audit_path()
page.audit_stream = sys.stderr


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Per-project health is ephemeral: on a fresh clone (or after a week off)
    # start `dash-gen health` as a normal, timed-out job so the Apps view is not
    # blank. Non-blocking — the server answers while it runs (core.auto_health).
    core.auto_health(jobs)
    yield


app = FastAPI(title=core.finstance.describe(core.INSTANCE)["title"], version="1.0.0",
              description="Local control plane for the fleet's AI harnesses and schedules — "
                          "with the local data lake, Phoenix traces and the content atlas.",
              lifespan=lifespan)

# Hosts this console answers to. Loopback names only by default; a deployment
# behind a proxy or on a real hostname names itself in DASH_CONSOLE_ALLOWED_HOSTS
# (comma-separated) — and should also set DASH_CONSOLE_TOKEN.
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]", "0.0.0.0"} | {
    h.strip().lower() for h in (os.environ.get("DASH_CONSOLE_ALLOWED_HOSTS") or "").split(",") if h.strip()
}
# The public site — this same page, built static for GitHub Pages — can be
# pointed at a running console ("Connect a console" on its Connect page). That
# is a page on another origin driving an API that can dispatch workflows and
# write secrets, and https://bamr87.github.io is the origin of EVERY Pages site
# the account publishes, not only this one. So the origin is admitted (CORS,
# and the Terminal page's WebSocket) only while the console requires its bearer
# token: without DASH_CONSOLE_TOKEN a remote page is told why it is refused.
# DASH_CONSOLE_PAGES_ORIGIN overrides the default (empty switches it off);
# DASH_CONSOLE_ALLOWED_ORIGINS adds more.
_PAGES_ORIGIN = os.environ.get("DASH_CONSOLE_PAGES_ORIGIN", "https://bamr87.github.io")
REMOTE_ORIGINS = {o.strip().rstrip("/").lower() for o in
                  [_PAGES_ORIGIN, *(os.environ.get("DASH_CONSOLE_ALLOWED_ORIGINS") or "").split(",")]
                  if o.strip()}
tui = tui_bridge.TuiBridge(ALLOWED_HOSTS, REMOTE_ORIGINS)


#: where a page of another fleet site talks to the bridge (templates/assistant/fleet-assist.js)
FLEET_PAGE_PREFIX = "/api/assist/fleet/"


def host_refusal(header: str | None) -> str | None:
    """Why a request's Host header is refused, or None when the console answers
    to it. The one check both halves of the console run: this app's middleware
    below, and the dispatcher in front of the Django backend (dispatch.py)."""
    host = (header or "").rsplit(":", 1)[0].strip().lower()
    if host and host not in ALLOWED_HOSTS:
        return (f"host '{host}' is not allowed — the console answers on loopback only; "
                "set DASH_CONSOLE_ALLOWED_HOSTS to serve another hostname")
    return None


@app.middleware("http")
async def guard_host(request: Request, call_next):
    """Reject a rebound hostname before any route sees it (see module docstring)."""
    reason = host_refusal(request.headers.get("host"))
    if reason:
        return JSONResponse(status_code=421, content={"detail": reason})
    return await call_next(request)


# Paths FastAPI renders itself: Swagger UI loads its script from a CDN and
# boots it inline, so the page's strict policy would blank it.
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
_HOST_RX = re.compile(r"^[A-Za-z0-9.\-]+(:\d{1,5})?$|^\[[0-9A-Fa-f:.]+\](:\d{1,5})?$")


def content_policy(path: str, host: str) -> str:
    """The Content-Security-Policy for one response.

    The console page is a built bundle: every script is a file under
    /assets, none is inline, so `script-src 'self'` holds and an injected
    <script> cannot run — the policy the hand-written page (one file of inline
    script) could never carry. Styles keep 'unsafe-inline' because Mantine and
    xterm.js set style attributes; that admits no script.

    frame-src names the observability UIs the Observe pages embed
    (_data/fleet.yml `observability.portal.frame_src`). frame-ancestors is
    'self': the Desktop opens this console's own pages as windows, so the page
    may be framed by this origin and by no other — it can dispatch workflows
    with the operator's FLEET_TOKEN, and a page that could be embedded
    elsewhere could be clicked through. Every ancestor must be this origin, so
    a fleet app framed here cannot frame the console in turn. Swagger UI
    (/docs) keeps 'none': nothing opens it in a window. connect-src names the page's own ws://
    origin explicitly, for the Terminal page, because older Safari does not
    let 'self' cover WebSocket schemes; the Host is echoed only when it is a
    plain host[:port], so a crafted Host cannot inject a directive.

    The Apps page frames the fleet's own frontends and asks each address
    whether it answers, so frame-src and connect-src also name the launcher's
    origins (fleetcore.apps.target_origins): exactly the live sites and
    loopback dev ports the two registries declare for an app the page can
    show, each a plain scheme://host[:port]. No wildcard: a new origin is a
    registry change, reviewed like any other.
    """
    frames = " ".join(core.frame_src())
    apps_src = " ".join(fapps.target_origins(core.INSTANCE))
    if path.startswith("/diagrams/"):
        # The archify diagrams boot from inline script. They run sandboxed with
        # no same-origin access (the page frames them the same way), so the
        # script they need cannot reach this console's API or its token.
        return ("sandbox allow-scripts allow-popups allow-downloads; default-src 'self' data: blob: 'unsafe-inline' "
                "https://fonts.googleapis.com https://fonts.gstatic.com; frame-ancestors 'self'")
    if path.startswith(_DOCS_PATHS):
        return f"frame-src 'self' {frames}".strip() + "; frame-ancestors 'none'"
    ws = f" ws://{host} wss://{host}" if host and _HOST_RX.match(host) else ""
    return "; ".join([
        "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
        # The GitHub page shows the connected account's avatar.
        "img-src 'self' data: https://avatars.githubusercontent.com", "font-src 'self' data:", f"connect-src 'self'{ws} {apps_src}".strip(),
        f"frame-src 'self' {frames} {apps_src}".strip(), "frame-ancestors 'self'",
        "object-src 'none'", "base-uri 'self'", "form-action 'self'",
    ])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = content_policy(
        request.url.path, (request.headers.get("host") or "").strip())
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _cors(origin: str) -> dict:
    return {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
            "Access-Control-Max-Age": "600"}


@app.middleware("http")
async def remote_page(request: Request, call_next):
    """CORS for the public site (REMOTE_ORIGINS above), and nothing else.

    A preflight is always answered for a listed origin — including Chrome's
    Private Network Access opt-in, since the page is public and this console is
    on loopback — so the real request can arrive and be refused with a reason
    the page can read. The refusal is the point: no token configured, no
    remote page."""
    origin = (request.headers.get("origin") or "").rstrip("/")
    # A fleet page's own calls (/api/assist/fleet/…) carry no token by design and answer their own CORS.
    if (not origin or origin.lower() not in REMOTE_ORIGINS or not request.url.path.startswith("/api")
            or request.url.path.startswith(FLEET_PAGE_PREFIX)):
        return await call_next(request)
    headers = _cors(origin)
    if request.method == "OPTIONS":
        if request.headers.get("access-control-request-private-network") == "true":
            headers["Access-Control-Allow-Private-Network"] = "true"
        return Response(status_code=204, headers=headers)
    if not os.environ.get("DASH_CONSOLE_TOKEN"):
        return JSONResponse(status_code=403, headers=headers, content={
            "detail": "this console admits a remote page only while it requires a token — "
                      "restart it with DASH_CONSOLE_TOKEN set, then paste that token on the Connect page"})
    response = await call_next(request)
    for k, v in headers.items():
        response.headers[k] = v
    return response


# Added last, so it is outermost and compresses the finished response with the
# headers above already on it. The documents are JSON and the page is one
# script: /api/work went over the wire as 770 KB and the script as 1.3 MB. An
# event stream is left alone (Starlette excludes text/event-stream, which
# test_console.py holds). No minimum size: the middlewares above hand every
# response on as a stream, so its length is not known here.
app.add_middleware(GZipMiddleware, compresslevel=5)


def token_ok(authorization: str | None) -> bool:
    """True when DASH_CONSOLE_TOKEN is unset, or the Authorization header carries
    it as a bearer token. Shared with the dispatcher in front of Django."""
    expected = os.environ.get("DASH_CONSOLE_TOKEN")
    if not expected:
        return True
    # constant-time: the token is a shared secret, so don't leak its prefix
    # through comparison timing.
    # RFC 7235: the scheme is case-insensitive, and neither side should fail
    # on stray whitespace from a paste or an env file.
    scheme, _, credential = (authorization or "").strip().partition(" ")
    return scheme.lower() == "bearer" and _secrets.compare_digest(
        credential.strip().encode(), expected.strip().encode())


def require_token(authorization: str | None = Header(default=None)) -> None:
    if not token_ok(authorization):
        raise HTTPException(status_code=401, detail="console token required")


class JobRequest(BaseModel):
    op: str
    params: dict = Field(default_factory=dict)
    confirm: bool = False


class ContractUpdate(BaseModel):
    changes: dict


class CredentialUpdate(BaseModel):
    name: str
    value: str
    persist: bool = False
    confirm: bool = False


class EditorialDecision(BaseModel):
    site: str
    action: str                    # approve | reject | add | status | remove
    key: str
    fields: dict = Field(default_factory=dict)


class EditorialSite(BaseModel):
    fields: dict


class VoicesEdit(BaseModel):
    """An edit of the voice model: the whole `voices/v1` document as the page holds it."""
    data: dict
    plan_id: str = Field("", max_length=16)


class WorkPlan(BaseModel):
    plan: dict = Field(default_factory=dict)
    confirm: bool = False


class LibraryEntry(BaseModel):
    """One experience-library entry to write on the working tree (docs/HARNESS-REFINEMENT.md)."""
    loop: str = Field(..., max_length=64)
    step: str = Field(..., max_length=64)
    domain: str = Field(..., max_length=64)
    item: str = Field(..., max_length=200)
    run_id: str = Field(..., max_length=128)
    adopted: str = Field(..., max_length=64)
    cue: str = Field(..., max_length=400)
    lesson: str = Field(..., max_length=800)
    evidence: str = Field(..., max_length=1200)
    confidence: str = Field(..., max_length=16)
    date: str = Field("", max_length=10)
    source: str = Field("human", max_length=16)
    notes: str = Field("", max_length=2000)
    edits: list[dict] = Field(default_factory=list)
    diff: str | None = Field(None, max_length=262_144)


class PageOpen(BaseModel):
    """A page starts sharing itself with the assistant (page_bridge.py)."""
    mode: str = Field("ask", max_length=8)


class PagePair(BaseModel):
    on: bool = True


class PageResult(BaseModel):
    """What the page did with one command. `result` is whatever the action returns, capped and scrubbed by
    the bridge; `kind` says why it was not done (declined by the person, refused by a page rule, page)."""
    id: str = Field(..., max_length=12)
    ok: bool
    result: dict | list | str | None = None
    error: str | None = Field(None, max_length=2000)
    kind: str | None = Field(None, max_length=16)


class PageCommand(BaseModel):
    """One action a session's page tool asks of one open page: an allowlisted action and its arguments.
    The page's session id rides here, in the body, never in the address: an access log keeps addresses."""
    sid: str = Field("", max_length=64)
    action: str = Field(..., max_length=16)
    args: dict = Field(default_factory=dict)
    client: str = Field("dock", max_length=16)


class PageAttach(BaseModel):
    code: str = Field(..., max_length=32)


class SharedPageEnd(BaseModel):
    #: the eight characters the shared pages list and the audit log call a session — never its id
    id: str = Field(..., pattern=r"^[0-9a-f]{8}$")


class WorkflowDraft(BaseModel):
    text: str = Field(..., max_length=200_000)
    id: str = Field("draft", max_length=64)


class WorkflowScaffold(BaseModel):
    kind: str
    id: str = Field(..., max_length=64)
    name: str = Field("", max_length=120)
    cron: str = Field("", max_length=64)
    purpose: str = Field("", max_length=2000)


class OAuthStart(BaseModel):
    flow: str = "device"           # device | web
    store: str = "session"         # session | gh | env
    scopes: str = ""
    confirm: bool = False


class GithubDisconnect(BaseModel):
    target: str = "session"        # session | gh


class GithubAction(BaseModel):
    action: str
    params: dict = Field(default_factory=dict)
    confirm: bool = False


class GithubAuth(BaseModel):
    action: str = "login"          # login | logout
    token: str | None = None


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "repo_root": str(core.REPO_ROOT), "jobs": len(jobs.order),
            "instance": str(core.INSTANCE), "code": code_state.document()}  # `code.stale`: restart to load the checkout


@app.get("/api/instance")
def instance() -> dict:
    """Whose fleet this console shows: the instance root, the framework root and
    the instance's identity (ADR 0011, `fleet-instance/v1`)."""
    return core.finstance.describe(core.INSTANCE)


@app.get("/api/state", dependencies=[Depends(require_token)])
def state() -> dict:
    return core.load_state()


@app.get("/api/capabilities", dependencies=[Depends(require_token)])
def caps() -> dict:
    return core.capabilities() | {"mode": "console"}


@app.get("/api/ops", dependencies=[Depends(require_token)])
def ops() -> list[dict]:
    return core.list_ops()


@app.get("/api/jobs", dependencies=[Depends(require_token)])
def list_jobs() -> list[dict]:
    """Every job, newest first, each with its derived state, age_s, idle_s,
    stall_s and diagnostics (docs/job-status.md)."""
    return jobs.list()


@app.post("/api/jobs", dependencies=[Depends(require_token)], status_code=201)
def submit_job(req: JobRequest) -> dict:
    try:
        job = jobs.submit(req.op, req.params, req.confirm)
    except core.finstance.OtherInstance as exc:   # ADR 0011: the operation cannot act on this instance yet
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except (PermissionError, core.JobConflict, core.JobUnavailable) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return job.to_dict()


@app.delete("/api/jobs", dependencies=[Depends(require_token)])
def clear_jobs(status: str = Query(default="finished", max_length=64)) -> dict:
    """Forget finished jobs and delete their logs. `finished` is every finished
    state; otherwise a comma list of succeeded, failed, cancelled, interrupted.
    A running or queued job is never cleared."""
    wanted = core.FINISHED_STATES if status == "finished" else tuple(
        s.strip() for s in status.split(",") if s.strip())
    try:
        return jobs.clear(wanted)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_token)])
def job_log(job_id: str, offset: int = Query(default=0, ge=0)) -> dict:
    try:
        return jobs.tail(job_id, offset)
    except KeyError:
        raise HTTPException(status_code=404, detail="no such job")


@app.get("/api/jobs/{job_id}/status", dependencies=[Depends(require_token)])
def job_status(job_id: str) -> dict:
    """What one job is doing now, without its log: the raw status, then state
    (queued, running, stalled, done, failed), age_s, idle_s, stall_s and
    diagnostics (queue_wait, collector_lag, long_step, no_heartbeat) —
    docs/job-status.md. The MCP's job_status reads this."""
    try:
        return jobs.status(job_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="no such job")


@app.post("/api/jobs/{job_id}/cancel", dependencies=[Depends(require_token)])
def cancel_job(job_id: str) -> dict:
    try:
        return jobs.cancel(job_id).to_dict()
    except KeyError:
        raise HTTPException(status_code=404, detail="no such job")


@app.get("/api/live", dependencies=[Depends(require_token)])
def live_snapshot() -> dict:
    """Fleet bot activity in one document — the /live page (live.py)."""
    return live.snapshot(jobs)


@app.get("/api/live/stream", dependencies=[Depends(require_token)])
async def live_stream(interval: float = Query(default=5.0, ge=1.0, le=60.0)) -> StreamingResponse:
    """Server-sent events: one /api/live snapshot every `interval` seconds."""
    import asyncio, json as _json
    from starlette.concurrency import run_in_threadpool

    async def gen():
        while True:
            doc = await run_in_threadpool(live.snapshot, jobs)
            yield f"event: live\ndata: {_json.dumps(doc, default=str)}\n\n"
            await asyncio.sleep(interval)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


jev_api.add_routes(app, require_token); xe_api.add_routes(app, require_token); agents_observe_api.add_routes(app, require_token); model_plane_api.add_routes(app, require_token); space_api.add_routes(app, require_token, lambda: core.INSTANCE)  # read-only, but for jev_api's question to the node's model


@app.get("/api/claude-telemetry", dependencies=[Depends(require_token)])
def claude_telemetry_doc(window: str = Query(default="24h", pattern="^(1h|24h|7d)$"),
                         session: str | None = Query(default=None, max_length=64),
                         limit: int = Query(default=20, ge=1, le=100)) -> dict:
    """Claude Code's native OTel telemetry (claude_telemetry.py): Prometheus metrics + ES events, read-only."""
    try:
        return claude_telemetry.snapshot(window, session, limit)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


def _telemetry_query(fn, **kw) -> dict:
    """A telemetry_query.py call: a refused query is the caller's 422, an unreachable store a 502."""
    try:
        return fn(**kw)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except telemetry_query.UpstreamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/telemetry/prom", dependencies=[Depends(require_token)])
def telemetry_prom(query: str = Query(..., min_length=1, max_length=telemetry_query.MAX_QUERY_CHARS),
                   start: str | None = Query(default=None, max_length=40),
                   end: str | None = Query(default=None, max_length=40),
                   step: str | None = Query(default=None, max_length=16)) -> dict:
    """PromQL over claude_code_* metrics only (telemetry_query.py): ≤ 200 series, ≤ 30-day window, 10 s."""
    return _telemetry_query(telemetry_query.prom_query, query=query, start=start, end=end, step=step)


@app.get("/api/telemetry/logs", dependencies=[Depends(require_token)])
def telemetry_logs(repo: str | None = Query(default=None, max_length=201),
                   run: str | None = Query(default=None, max_length=20),
                   trace: str | None = Query(default=None, max_length=64),
                   session: str | None = Query(default=None, max_length=64),
                   event: str | None = Query(default=None, max_length=64),
                   level: str | None = Query(default=None, max_length=10),
                   since: str | None = Query(default=None, max_length=40),
                   until: str | None = Query(default=None, max_length=40),
                   text: str | None = Query(default=None, max_length=telemetry_query.MAX_TEXT_CHARS),
                   limit: int = Query(default=20, ge=1, le=telemetry_query.MAX_HITS)) -> dict:
    """Log hits from Elasticsearch logs-fleet.*, a node's journal and triage left out (telemetry_query.py): ≤ 100, allowlisted fields, redacted."""
    return _telemetry_query(telemetry_query.logs_search, repo=repo, run=run, trace=trace, session=session,
                            event=event, level=level, since=since, until=until, text=text, limit=limit)


@app.get("/api/telemetry/traces", dependencies=[Depends(require_token)])
def telemetry_traces(session: str | None = Query(default=None, max_length=128),
                     trace_id: str | None = Query(default=None, max_length=32),
                     slowest: bool = Query(default=False),
                     since: str | None = Query(default=None, max_length=40),
                     limit: int = Query(default=10, ge=1, le=telemetry_query.MAX_SPANS)) -> dict:
    """Spans or traces of Phoenix project claude-code-otel (telemetry_query.py): ≤ 50, 10 s."""
    return _telemetry_query(telemetry_query.traces_query, session=session, trace_id=trace_id, slowest=slowest,
                            since=since, limit=limit)


@app.get("/api/lake", dependencies=[Depends(require_token)])
def lake(probe: bool = Query(default=True)) -> dict:
    """The local data lake + Phoenix reachability (dash-gen lake status --json)."""
    return core.lake_status(probe)


@app.get("/api/lake/runs", dependencies=[Depends(require_token)])
def lake_runs(limit: int = Query(default=50, ge=1, le=500)) -> list[dict]:
    return core.lake_runs(limit)


@app.get("/api/lake/lines", dependencies=[Depends(require_token)])
def lake_lines() -> list[dict]:
    """Every workflow in the lake with its GitFactory provenance and kill switch."""
    return core.lake_lines()


@app.get("/api/lake/review", dependencies=[Depends(require_token)])
def lake_review(days: int = Query(default=30, ge=1, le=3650),
                repo: str | None = Query(default=None),
                limit: int = Query(default=10, ge=1, le=100)) -> dict:
    """Local Claude Code sessions + CI agent runs, unified and analyzed."""
    return core.lake_review(days, repo, limit)


@app.get("/api/lake/recall", dependencies=[Depends(require_token)])
def lake_recall(q: str = Query(min_length=1, max_length=300),
                days: int = Query(default=30, ge=1, le=3650),
                repo: str | None = Query(default=None, max_length=100),
                limit: int = Query(default=10, ge=1, le=50)) -> dict:
    """Keyword recall over the lake's stored Claude Code sessions (`lake recall --json`):
    read-only, one result per session, each excerpt redacted. A query with no words is a 422."""
    try:
        return core.lake_recall(q, days, repo, limit)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.get("/api/index/coverage", dependencies=[Depends(require_token)])
def index_coverage() -> dict:
    """Chunk counts per submodule, plus scanner blind spots (dot-directories)."""
    return core.index_coverage()


@app.get("/api/index/search", dependencies=[Depends(require_token)])
def index_search(q: str = Query(default="", max_length=500)) -> dict:
    """Semantic search over the code index, hits below the contract floor dropped."""
    return core.index_query("search", q)


@app.get("/api/index/harmonize", dependencies=[Depends(require_token)])
def index_harmonize(q: str = Query(default="", max_length=500)) -> dict:
    """Which submodules share a pattern, and which do not."""
    return core.index_query("harmonize", q)


@app.get("/api/observability", dependencies=[Depends(require_token)])
def observability() -> dict:
    """The Observe tab's document: the three planes, the Kilo code index, the
    dataset sizes against the disk budget, the ship ledger, and the embed URLs."""
    return core.observe_status()


@app.get("/api/content", dependencies=[Depends(require_token)])
def content(site: str | None = Query(default=None, max_length=64)) -> dict:
    """The content atlas: every declared site analyzed from the lake (topics,
    activity, aging, hygiene, pillar coverage) with its editorial suggestions."""
    try:
        return core.content_report(site)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/content/{site}/docs", dependencies=[Depends(require_token)])
def content_docs(site: str, view: str = Query(default="all", max_length=80),
                 q: str = Query(default="", max_length=120),
                 limit: int = Query(default=200, ge=1, le=1000)) -> list[dict]:
    try:
        return core.content_documents(site, view=view, q=q, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/content/{site}/brief", dependencies=[Depends(require_token)])
def content_brief(site: str) -> dict:
    try:
        return core.content_brief(site)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/work", dependencies=[Depends(require_token)])
def work() -> dict:
    """The Work board: every open issue, PR, roadmap spec, spec package and
    BACKLOG.md item on six lanes, in the order the loops take them, with each
    loop's capacity and the next run's cut line (dash-gen work_board.py)."""
    return core.work_board()


def _resource_db():
    state = Path(os.environ.get("DASH_CONSOLE_STATE") or core.INSTANCE / ".fleet" / "console")
    return state / "resource-ledger.sqlite3"


@app.post("/api/capacity/record", dependencies=[Depends(require_token)])
def capacity_record(request: dict) -> dict:
    """Journal existing fleet meters locally. No caller readings, probes or job submission."""
    if request:
        raise HTTPException(status_code=422, detail="Expected an empty object")
    docs = [core.load_yaml(core.DATA / f"{name}.yml")
            for name in ("actions_usage", "harness_registry", "ai_usage")]
    rows = fresources.readings(*docs, core._NODES.get("doc", {}))
    try:
        return fresources.record(_resource_db(), rows)
    except (OSError, sqlite3.Error, ValueError):
        raise HTTPException(status_code=503, detail="Local resource ledger unavailable") from None


@app.post("/api/capacity/replay", dependencies=[Depends(require_token)])
def capacity_replay(request: dict) -> dict:
    """Run an advisory as-of scenario on a recorded meter."""
    try:
        return fresources.replay(_resource_db(), request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except (OSError, sqlite3.Error):
        raise HTTPException(status_code=503, detail="Local resource ledger unavailable") from None


@app.post("/api/capacity/preview", dependencies=[Depends(require_token)])
def capacity_preview(scenario: dict) -> dict:
    """Read-only fleet-capacity/v1 projection. Does not reserve, dispatch or write settings."""
    try:
        return fcapacity.plan(scenario)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.post("/api/work/preview", dependencies=[Depends(require_token)])
def work_preview(req: WorkPlan) -> dict:
    """The board as a plan would leave it — nothing is written."""
    try:
        return core.work_board(req.plan)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/work/apply", dependencies=[Depends(require_token)])
def work_apply(req: WorkPlan) -> dict:
    """Apply a board plan: issue label moves through the GitHub write path
    (confirm-gated, fleet-scoped, logged), roadmap.yml and work_queue.yml in
    the working tree. Returns per-change results and the git diff; never commits."""
    def labels(nwo: str, number: int, add: list[str], remove: list[str]) -> dict:
        return ghl.act(nwo, "issue.labels", {"number": number, "add": add, "remove": remove}, confirm=True)
    try:
        return core.work_apply(req.plan, req.confirm, label_writer=labels)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.get("/api/work/item", dependencies=[Depends(require_token)])
def work_item(key: str = Query(..., max_length=200)) -> dict:
    """One item's drill-down: the board's row plus its source record (the
    roadmap entry, the spec's tasks and text, the BACKLOG.md line)."""
    try:
        return core.work_item(key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/sprints", dependencies=[Depends(require_token)])
def sprints() -> dict:
    """The live expedite-sprint records (_data/sprints/, `sprint/v1`, constitution § 27.7):
    gates with who and when, phase, items, spend against the cap, trip wires, the DORA
    placeholder and the retro, with the lint's findings. Read-only by design: a record
    changes only by a pull request, so no route writes one."""
    return core.sprints_doc()


@app.get("/api/refine", dependencies=[Depends(require_token)])
def refine() -> dict:
    """Harness refinement (JEV capability three, docs/HARNESS-REFINEMENT.md): the hub's surface
    check, the fleet sweep, one Propose–Probe–Compose plan per loop, the experience library, the
    evidence trees and the review queue of unfiled loop-run previews."""
    return core.refine_doc()


@app.get("/api/refine/evidence/{stamp}", dependencies=[Depends(require_token)])
def refine_evidence(stamp: str) -> dict:
    """One evidence tree's manifest and file list (.fleet/refine/<stamp>/)."""
    try:
        return core.refine_evidence_doc(stamp)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/refine/evidence/{stamp}/file", dependencies=[Depends(require_token)])
def refine_evidence_file(stamp: str, path: str = Query(..., max_length=300)) -> dict:
    """One file of an evidence tree, as the redacted text the proposer would read."""
    try:
        return core.refine_evidence_file(stamp, path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/refine/review/{run_id}/file", dependencies=[Depends(require_token)])
def refine_review_file(run_id: str, path: str = Query(..., max_length=300)) -> dict:
    """A reviewed preview's text: a run's summary, an item's publish-plan.md or one body."""
    try:
        return core.refine_review_file(run_id, path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/refine/library", dependencies=[Depends(require_token)], status_code=201)
def refine_library_add(req: LibraryEntry) -> dict:
    """Write one experience entry on the working tree — validated and leak-checked, never committed;
    a person reviews it and the pull request carries it (the human-gated inbox)."""
    try:
        return core.refine_library_add(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/langchain", dependencies=[Depends(require_token)])
def langchain() -> dict:
    """The LangChain page (ADR 0024): the local agent's switch, settings, model pin, kit and recent runs."""
    return core.assist_local.status_doc()


langgraph_proxy.add_routes(app, require_token)  # /api/langgraph/*


@app.get("/api/assist", dependencies=[Depends(require_token)])
def assist() -> dict:
    """The in-page assistant: its configuration (_data/fleet.yml assistant:), the tools a session gets,
    and why it cannot run here, if it cannot."""
    return core.assist_doc()


@app.get("/api/assist/activity", dependencies=[Depends(require_token)])
def assist_activity(days: int = Query(default=7, ge=0, le=365), limit: int = Query(default=50, ge=0, le=500)) -> dict:
    """How the assistant is observed: its messages (the AI ledger), what its sessions did to pages (the page
    bridge's audit), the fleet pages sharing themselves right now, and its entry in the agent inventory.
    Read-only; `days` 0 is all time. No session id, no typed text, no prompt."""
    return core.assist_activity_doc(days, limit)


@app.post("/api/assist/shared-pages/end", dependencies=[Depends(require_token)])
def shared_page_end(req: SharedPageEnd) -> dict:
    """The operator ends one fleet page's sharing, by the eight characters the list shows. Token-guarded, and
    not one of the token-free fleet routes: a page cannot end another page's session. 404 no such session,
    409 when two sessions answer to the id (nothing is ended). The answers are fixed sentences."""
    try:
        return page.end(req.id)
    except page_bridge.NoSession:
        raise HTTPException(status_code=404, detail="no fleet page is sharing itself under that id: it was "
                                                    "closed or dropped as idle")
    except page_bridge.Ambiguous:
        raise HTTPException(status_code=409, detail="more than one shared page answers to that id: nothing "
                                                    "was ended. Reload the list")
    except ValueError:
        raise HTTPException(status_code=400, detail="id must be the eight characters the shared pages list shows")


# --- the page bridge (page_bridge.py) ----------------------------------------
# Two sides share these routes. The PAGE's side — open, close, mode, pair, next,
# result — is what the dock calls for its own tab. The SESSION's side — command,
# attach — is what the MCP layer's page tools call. A session id is the
# capability on both: 128 random bits, issued to the page that opened it and
# handed on only to the one MCP process core._assist starts for it, or to a
# second session that presents the pairing code the person switched on.
def _page(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except page_bridge.NoSession as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0] if exc.args else exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except page_bridge.Refused as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except page_bridge.Busy as exc:
        raise HTTPException(status_code=429, detail=str(exc))


@app.post("/api/assist/page", dependencies=[Depends(require_token)], status_code=201)
def page_open(req: PageOpen) -> dict:
    """This tab starts sharing itself with the assistant: a session the dock then long-polls. Refused (403)
    while assistant.page_access is off; opens as `look` when the ceiling is look."""
    return _page(page.open, req.mode)


@app.get("/api/assist/page/{sid}", dependencies=[Depends(require_token)])
def page_describe(sid: str) -> dict:
    return _page(page.describe, sid)


@app.delete("/api/assist/page/{sid}", dependencies=[Depends(require_token)])
def page_close(sid: str) -> dict:
    """The tab stops sharing. Anything a session was waiting on is told the page closed."""
    return {"closed": page.close(sid)}


@app.put("/api/assist/page/{sid}/mode", dependencies=[Depends(require_token)])
def page_mode(sid: str, req: PageOpen) -> dict:
    """The person's choice for this tab: look, ask or act (the ceiling still applies)."""
    return _page(page.set_mode, sid, req.mode)


@app.put("/api/assist/page/{sid}/pair", dependencies=[Depends(require_token)])
def page_pair(sid: str, req: PagePair) -> dict:
    """Switch pairing on (a fresh single-use code, shown in the dock) or off."""
    return _page(page.pair, sid, req.on)


@app.get("/api/assist/page/{sid}/next", dependencies=[Depends(require_token)])
def page_next(sid: str, wait: float = Query(default=page_bridge.POLL_MAX_S, ge=0, le=page_bridge.POLL_MAX_S)) -> dict:
    """The tab's long poll: the next command for it, or `command: null` after `wait` seconds. A sync route,
    so it waits on a threadpool thread; page_bridge.MAX_SESSIONS bounds how many can."""
    return _page(page.next, sid, wait)


@app.post("/api/assist/page/{sid}/result", dependencies=[Depends(require_token)])
def page_result(sid: str, req: PageResult) -> dict:
    _page(page.result, sid, req.id, req.ok, req.result, req.error, req.kind)
    return {"ok": True}


@app.post("/api/assist/page-command", dependencies=[Depends(require_token)])
def page_command(req: PageCommand) -> dict:
    """One allowlisted action on that tab, for a session's page tool; waits for the page (and, in ask mode,
    for the person). Answers {ok, result} or {ok: false, kind, error}: a refusal, a decline and a timeout
    are answers the session reads. 400 a malformed action, 404 no such session, 429 a cap."""
    return _page(page.command, req.sid, req.action, req.args, req.client)


@app.post("/api/assist/page-attach", dependencies=[Depends(require_token)])
def page_attach(req: PageAttach) -> dict:
    """A second Claude Code session presents the pairing code read off a dock. 403 a wrong or spent code,
    429 after too many wrong ones."""
    return _page(page.attach, req.code)


# --- pages of the fleet's other sites and apps (templates/assistant, ADR 0014) ----
# A page that carries the kit's payload shares itself with this console the way
# the console's own page does, from its own origin. These calls take NO console
# token, on purpose: a fleet page must never hold one, and a page session is an
# offer to be driven — holding one grants nothing here. What guards them instead:
#   - the Origin must be an address the registries declare for a fleet frontend
#     (fleetcore.apps.target_origins: each frontend's live site and loopback dev
#     ports), so a stranger's page cannot open sessions or fill the cap;
#   - every call after `open` names its session, and a session answers only to
#     the origin that opened it;
#   - the session id rides in the body, never in the address, so no access log
#     keeps it; each call is a POST of JSON sent as text/plain, a "simple"
#     request with no preflight to lose while a page unloads;
#   - assistant.fleet_pages is the ceiling, and these sessions have their own cap.
# A session reaches such a page only by pairing (page-attach above).
_FLEET_VERBS = ("open", "next", "result", "mode", "pair", "close")
_FLEET_BODY_MAX = 256_000
_LOOPBACK_ORIGIN = re.compile(r"^(https?)://(127\.0\.0\.1|localhost)(:\d{1,5})?$")


def fleet_page_origins() -> set[str]:
    """The origins a fleet page may share itself from: what the app launcher already names for the page's
    Content-Security-Policy, with each loopback dev port under both of its names (the registry writes
    127.0.0.1; a dev server is as often opened as localhost). DASH_CONSOLE_ASSIST_ORIGINS adds more — a
    fixture or a site not registered yet."""
    out: set[str] = set()
    for o in fapps.target_origins(core.INSTANCE):
        o = o.rstrip("/").lower()
        out.add(o)
        m = _LOOPBACK_ORIGIN.match(o)
        if m:
            out.update(f"{m[1]}://{h}{m[3] or ''}" for h in ("127.0.0.1", "localhost"))
    out.update(o.strip().rstrip("/").lower()
               for o in (os.environ.get("DASH_CONSOLE_ASSIST_ORIGINS") or "").split(",") if o.strip())
    return out


def _fleet_origin(request: Request) -> str | None:
    origin = (request.headers.get("origin") or "").rstrip("/").lower()
    return origin if origin and origin in fleet_page_origins() else None


def _fleet_cors(origin: str) -> dict:
    return {"Access-Control-Allow-Origin": origin, "Vary": "Origin", "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "600"}


@app.options(FLEET_PAGE_PREFIX + "{verb}")
def fleet_page_preflight(verb: str, request: Request) -> Response:
    """A preflight, for a browser that sends one (a deployed site reaching loopback asks Private Network
    Access first). Answered for a registered fleet origin only."""
    origin = _fleet_origin(request)
    if origin is None or verb not in _FLEET_VERBS:
        return Response(status_code=403)
    headers = _fleet_cors(origin)
    if request.headers.get("access-control-request-private-network") == "true":
        headers["Access-Control-Allow-Private-Network"] = "true"
    return Response(status_code=204, headers=headers)


@app.post(FLEET_PAGE_PREFIX + "{verb}")
async def fleet_page(verb: str, request: Request) -> JSONResponse:
    """One call from a fleet page's own payload: open (share this tab), next (its long poll), result,
    mode, pair, close. 403 an origin the registries do not declare, or fleet pages switched off; 404 no such
    session for this origin; 429 a cap.

    This route is reached with no token, from another origin, so it answers in its own words and never
    repeats an exception's text: what went wrong is told by which kind of exception it was and by the
    ceiling, both of which are this console's to say."""
    origin = _fleet_origin(request)
    if origin is None:
        return JSONResponse(status_code=403, content={
            "detail": "this console shares the assistant with registered fleet pages only: the page's origin "
                      "must be a frontend entry_url in _data/projects.yml or a dev port in _data/ports.yml"})
    headers = _fleet_cors(origin)

    def answer(status: int, doc: dict) -> JSONResponse:
        return JSONResponse(status_code=status, content=doc, headers=headers)

    if verb not in _FLEET_VERBS:
        return answer(404, {"detail": f"no such call: one of {', '.join(_FLEET_VERBS)}"})
    raw = await request.body()
    if len(raw) > _FLEET_BODY_MAX:
        return answer(413, {"detail": "the body is too large"})
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return answer(400, {"detail": "the body must be JSON"})
    if not isinstance(body, dict):
        return answer(400, {"detail": "the body must be a JSON object"})
    sid = body.get("sid") if isinstance(body.get("sid"), str) else ""
    try:
        if verb == "open":
            doc = page.open(str(body.get("mode") or "ask"), origin, body.get("page"))
        elif verb == "next":
            wait = body.get("wait", page_bridge.POLL_MAX_S)
            if isinstance(wait, bool) or not isinstance(wait, (int, float)) or not math.isfinite(wait):
                wait = page_bridge.POLL_MAX_S
            # the long poll blocks on the bridge's condition: off the event loop, like the sync routes above
            doc = await run_in_threadpool(page.fleet_next, sid, origin, float(wait), body.get("page"))
        elif verb == "result":
            error, kind = body.get("error"), body.get("kind")
            page.fleet_result(sid, origin, body.get("id"), body.get("ok") is True, body.get("result"),
                              error if isinstance(error, str) else None, kind if isinstance(kind, str) else None)
            doc = {"ok": True}
        elif verb == "mode":
            doc = page.fleet_mode(sid, origin, str(body.get("mode") or ""))
        elif verb == "pair":
            doc = page.fleet_pair(sid, origin, body.get("on") is not False)
        else:
            doc = {"closed": page.fleet_close(sid, origin)}
    except page_bridge.Ended:
        # said apart from a session that went idle, so the page's panel can tell the person who ended it
        return answer(404, {"detail": "the console ended this page's sharing. Share the page again to carry on",
                            "ended": "console"})
    except page_bridge.NoSession:
        return answer(404, {"detail": "no such page session: it was closed or dropped as idle. Share the page again"})
    except ValueError:
        return answer(400, {"detail": f"that is not a valid `{verb}` call"})
    except page_bridge.Refused:
        ceiling = page.fleet_ceiling()
        why = ("fleet pages are off" if ceiling not in ("look", "act") else "page actions are off")
        return answer(403, {"detail": f"{why}: _data/fleet.yml assistant.fleet_pages is "
                                      f"{ceiling if ceiling in page_bridge.CEILINGS else 'off'}"})
    except page_bridge.Busy:
        return answer(429, {"detail": "too many pages already share themselves with the assistant, or too many "
                                      "calls at once: close one, or wait a moment"})
    return answer(201 if verb == "open" else 200, doc)


@app.get("/api/workflows", dependencies=[Depends(require_token)])
def workflows() -> dict:
    """The workflow atlas: every hub workflow and composite action — triggers,
    crons, inputs, jobs, actions used, secrets, kill switch, Claude call sites —
    with the lint findings and the README's retirement table."""
    return core.workflow_atlas()


@app.get("/api/workflows/health", dependencies=[Depends(require_token)])
def workflows_health(days: int = Query(30, ge=1, le=365)) -> dict:
    """Run health per workflow from the local lake, each failure classified
    (capacity · config · transient · dependency · defect)."""
    return core.workflow_health(days)


@app.post("/api/workflows/lint", dependencies=[Depends(require_token)])
def workflows_lint(req: WorkflowDraft) -> dict:
    """Lint a draft workflow against the hub's standards. Nothing is written."""
    try:
        return core.workflow_lint(req.text, req.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/workflows/scaffold", dependencies=[Depends(require_token)])
def workflows_scaffold(req: WorkflowScaffold) -> dict:
    """Preview a new workflow from a template that passes every rule, with the
    companion edits. Nothing is written — the `workflow-new` operation writes."""
    try:
        return core.workflow_scaffold(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/editorial/decision", dependencies=[Depends(require_token)])
def editorial_decision(req: EditorialDecision) -> dict:
    """Approve/reject a suggestion, add or move a directive — _data/editorial.yml
    in the working tree, comments preserved; returns the git diff."""
    try:
        return core.editorial_decide(req.site, req.action, req.key, req.fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.put("/api/editorial/{site}", dependencies=[Depends(require_token)])
def editorial_site(site: str, req: EditorialSite) -> dict:
    """Set a site's narrative / audience / voice, or upsert one pillar."""
    try:
        return core.editorial_update(site, req.fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.get("/api/voices", dependencies=[Depends(require_token)])
def voices_doc() -> dict:
    """The fleet voice model (_data/voices/voices.yml): the file, its
    tools/voices.py check errors, its drift from origin/main, the form's enums."""
    return core.voices_doc()


@app.post("/api/voices/preview", dependencies=[Depends(require_token)])
def voices_preview(req: VoicesEdit) -> dict:
    """An edit validated, rendered and diffed against main, with its plan id — nothing is written."""
    return core.voices_preview(req.data)


@app.post("/api/voices/stage", dependencies=[Depends(require_token)])
def voices_stage(req: VoicesEdit) -> dict:
    """Stage a previewed edit (outside the working tree) for the `voices-pr` op,
    which files it — a dry run, then behind confirm one draft PR."""
    try:
        return core.voices_stage(req.data, req.plan_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.get("/api/contract", dependencies=[Depends(require_token)])
def contract() -> dict:
    return core.read_contract()


@app.put("/api/contract", dependencies=[Depends(require_token)])
def update_contract(req: ContractUpdate) -> dict:
    try:
        return core.update_contract(req.changes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.get("/api/config", dependencies=[Depends(require_token)])
def config() -> dict:
    """Every editable knob of _data/fleet.yml with its current value."""
    return core.read_config()


@app.put("/api/config", dependencies=[Depends(require_token)])
def update_config(req: ContractUpdate) -> dict:
    """Apply changes to fleet.yml (comments preserved) and return the git diff."""
    try:
        return core.update_config(req.changes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.get("/api/auth", dependencies=[Depends(require_token)])
def auth() -> dict:
    """Credential presence + provenance, gh login state, .env facts. No values."""
    return core.auth_status()


@app.put("/api/auth/credential", dependencies=[Depends(require_token)])
def set_credential(req: CredentialUpdate) -> dict:
    try:
        return core.set_credential(req.name, req.value, req.persist, req.confirm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.delete("/api/auth/credential/{name}", dependencies=[Depends(require_token)])
def clear_credential(name: str, purge: bool = Query(default=False)) -> dict:
    try:
        return core.clear_credential(name, purge)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.post("/api/auth/github", dependencies=[Depends(require_token)])
def auth_github(req: GithubAuth) -> dict:
    """Sign the gh CLI in with a pasted token (stdin, never argv) or sign it out."""
    try:
        if req.action == "logout":
            return core.gh_logout()
        if req.action != "login":
            raise ValueError("action must be 'login' or 'logout'")
        return core.gh_login(req.token or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.get("/api/project/{name}", dependencies=[Depends(require_token)])
def project(name: str) -> dict:
    """One project, every signal joined on its name: the registry entry, the
    Apps row and its every open item (fleetcore — what the TUI shows), its
    harness deployment and crons, the attention that names it, and its runs
    and workflows in the lake. The page's project drill-down."""
    try:
        detail = core.project_detail(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"no registry project named '{name}'")
    view = fviews.dash_view(core.INSTANCE, repo=name)
    detail["row"] = next((r for r in view["rows"] if r["name"] == name), None)
    detail["inbox"] = view["inbox"]
    return detail


@app.get("/api/project/{name}/readme", dependencies=[Depends(require_token)])
def project_readme(name: str) -> dict:
    """The repo's README from its checkout on this machine, for the generated
    repo app (ADR 0005 F1). Never part of the public snapshot."""
    try:
        return core.project_readme(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"no registry project named '{name}'")


# --------------------------------------------------------------------------- #
# The site — profile, long-form pages, posts, public registries (site_docs.py).
# The same documents the static Pages build writes, so Home, Portfolio and
# Writing render here exactly as they do in public. Drafts show here only.
# --------------------------------------------------------------------------- #
def _site_errors(fn):
    try:
        return fn()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"not found: {exc.args[0]}")


@app.get("/api/site", dependencies=[Depends(require_token)])
def site_index() -> dict:
    return site_docs.site_index(include_drafts=True)


@app.get("/api/site/page/{slug}", dependencies=[Depends(require_token)])
def site_page(slug: str) -> dict:
    return _site_errors(lambda: site_docs.page(slug))


@app.get("/api/site/post/{slug}", dependencies=[Depends(require_token)])
def site_post(slug: str) -> dict:
    return _site_errors(lambda: site_docs.post(slug, include_drafts=True))


@app.get("/api/data/{name}", dependencies=[Depends(require_token)])
def site_data(name: str):
    """One committed registry from site_docs.PUBLIC_DATA, as JSON."""
    return _site_errors(lambda: site_docs.data(name))


hub_docs.add_routes(app, require_token)  # /api/docs, /api/docs/{address}, /doc-assets/{path}


@app.get("/api/tui/status", dependencies=[Depends(require_token)])
def tui_status() -> dict:
    """Can the Terminal page start the terminal dash here, and how many run."""
    return tui.status()


@app.websocket("/api/tui")
async def tui_socket(websocket: WebSocket) -> None:
    """The terminal dash on a pty, relayed to xterm.js (tui_bridge.py: the
    Host + Origin checks, the hello-frame token, the session cap)."""
    await tui.serve(websocket)


# --------------------------------------------------------------------------- #
# GitHub — OAuth App sign-in + fleet repo management (github_link.py)
# --------------------------------------------------------------------------- #
def _gh_errors(fn):
    try:
        return fn()
    except ghl.GitHubError as exc:
        raise HTTPException(status_code=exc.status if 400 <= exc.status < 600 else 502, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))


@app.get("/api/github/status", dependencies=[Depends(require_token)])
def github_status() -> dict:
    """Who the console is on GitHub: login, token source and kind, scopes, rate
    limit, and the OAuth App's configuration. Never a token."""
    return ghl.status()


@app.post("/api/github/oauth/start", dependencies=[Depends(require_token)])
def github_oauth_start(req: OAuthStart, request: Request) -> dict:
    """Begin an OAuth App sign-in: the device flow (a code to type at
    github.com/login/device) or the browser flow (a URL to open)."""
    if req.flow == "device":
        return _gh_errors(lambda: ghl.start_device(req.store, req.scopes, req.confirm))
    if req.flow == "web":
        return _gh_errors(lambda: ghl.start_web(req.store, req.scopes, request.headers.get("host") or "", req.confirm))
    raise HTTPException(status_code=400, detail="flow must be 'device' or 'web'")


@app.get("/api/github/oauth/device/{flow_id}", dependencies=[Depends(require_token)])
def github_oauth_poll(flow_id: str) -> dict:
    try:
        return _gh_errors(lambda: ghl.poll_device(flow_id))
    except KeyError:
        raise HTTPException(status_code=404, detail="no such sign-in — start again")


@app.get(ghl.CALLBACK_PATH, include_in_schema=False)
def github_oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None,
                          error_description: str | None = None) -> RedirectResponse:
    """GitHub sends the browser back here. A top-level navigation carries no
    bearer token, so this route is guarded by the flow's single-use `state`
    (minted by an authenticated /oauth/start) plus PKCE, and by the Host
    allowlist like every route. The token never reaches the browser: the
    page is redirected with a status word only."""
    try:
        result = ghl.finish_web(code, state, error_description or error)
    except (PermissionError, ValueError, RuntimeError, ghl.GitHubError) as exc:
        result = {"status": "error", "message": str(exc)}
    from urllib.parse import urlencode
    q = {"oauth": result.get("status") or "error"}
    if result.get("status") != "connected":
        q["message"] = (result.get("message") or "")[:200]
    return RedirectResponse(f"/github?{urlencode(q)}", status_code=303)


@app.post("/api/github/disconnect", dependencies=[Depends(require_token)])
def github_disconnect(req: GithubDisconnect) -> dict:
    return _gh_errors(lambda: ghl.disconnect(req.target))


@app.get("/api/github/fleet", dependencies=[Depends(require_token)])
def github_fleet() -> dict:
    """Which repos are writable (the hub owns them) and which control-plane
    workflows may be dispatched with which inputs — the rules the public page
    applies to itself when it talks to GitHub directly."""
    return {"owner": ghl._hub_owner(), "hub": ghl._hub(), "repos": ghl.fleet_repos(),
            "dispatchable": core.dispatchable()}


@app.get("/api/github/repos", dependencies=[Depends(require_token)])
def github_repos() -> list[dict]:
    """Every repo the connected account can see, newest push first, with the
    fleet's own (writable) ones marked."""
    return _gh_errors(ghl.list_repos)


@app.get("/api/github/repos/{owner}/{repo}", dependencies=[Depends(require_token)])
def github_repo(owner: str, repo: str) -> dict:
    return _gh_errors(lambda: ghl.repo_detail(f"{owner}/{repo}"))


@app.get("/api/github/repos/{owner}/{repo}/issues/{number}", dependencies=[Depends(require_token)])
def github_issue(owner: str, repo: str, number: int) -> dict:
    return _gh_errors(lambda: ghl.issue_thread(f"{owner}/{repo}", number))


@app.get("/api/github/repos/{owner}/{repo}/pulls/{number}/specs", dependencies=[Depends(require_token)])
def github_pull_specs(owner: str, repo: str, number: int) -> dict:
    """The spec packages a pull request touches, read at its head with the
    spec-driven kit's rules, and the BACKLOG.md items it adds or moves."""
    return _gh_errors(lambda: ghl.pull_specs(f"{owner}/{repo}", number))


@app.post("/api/github/repos/{owner}/{repo}/actions", dependencies=[Depends(require_token)])
def github_action(owner: str, repo: str, req: GithubAction) -> dict:
    """One write to a fleet repo (issues, runs, workflows) — confirm-gated,
    limited to repos the hub owns, recorded in the action log."""
    return _gh_errors(lambda: ghl.act(f"{owner}/{repo}", req.action, req.params, req.confirm))


@app.get("/api/github/log", dependencies=[Depends(require_token)])
def github_log() -> list[dict]:
    return ghl.action_log()


@app.get("/api/fleet", dependencies=[Depends(require_token)])
def fleet_view(q: str = Query(default="", max_length=120), sort: str = Query(default="featured", max_length=20),
               health: str | None = Query(default=None, max_length=10),
               repo: str | None = Query(default=None, pattern=r"^[A-Za-z0-9._-]{1,64}$")) -> dict:
    """The terminal dash's Apps / Inbox / Harness data — fleetcore.views, the
    same objects and the same filter/sort functions tools/tui renders with, so
    the two surfaces cannot disagree."""
    return fviews.dash_view(core.INSTANCE, q=q, sort=sort, health=health, repo=repo)


@app.get("/api/fleet/docker", dependencies=[Depends(require_token)])
def fleet_docker() -> dict:
    """Containers on every DASH_DOCKER_HOST, attributed to registry rows. In
    the compose service there is no Docker socket on purpose (a write-capable
    console holding one would be root on the Docker host), so each host reports
    its error and the terminal dash's Docker tab is where containers live."""
    return fviews.dash_view(core.INSTANCE, docker=True)["docker"]


@app.get("/api/nodes", dependencies=[Depends(require_token)])
def nodes_view() -> dict:
    """Where hub workloads run (fleetcore.nodes.status_doc; docs/PLATFORM.md):
    each node's role, on/off state, reachability, capacity and hub services,
    the placement rows and the drift — the document `tools/dash node status
    --json` prints and the MCP's fleet_nodes returns. Read-only. A node that is
    not enabled is never probed; an unreachable one is `unknown`, never a 5xx;
    concurrent polls share one answer for core.NODES_TTL seconds."""
    return core.nodes_doc()


@app.get("/api/apps", dependencies=[Depends(require_token)])
def apps_view() -> dict:
    """The app portal's launcher (fleetcore.apps): every registry frontend with
    its live address and its local dev stack's, the device matrix and the
    counts — the document `tools/dash apps` prints and the Apps page frames
    from. Addresses only: whether one answers is the browser's to find out,
    because a frame loads from where the reader sits, not from this process."""
    return fapps.apps_view(core.INSTANCE)


orchestration_api.add_routes(app, require_token)  # /api/orchestration, /api/orchestration/{loop}


@app.get("/api/graph", dependencies=[Depends(require_token)])
def graph_view(action: str = Query(default="summary", pattern=r"^[a-z]{1,10}$"),
               node: str = Query(default="", max_length=200), to: str = Query(default="", max_length=200),
               text: str = Query(default="", max_length=120), kind: str = Query(default="", pattern=r"^[a-z]{0,12}$"),
               depth: int | None = Query(default=None, ge=1, le=6), limit: int | None = Query(default=None, ge=1, le=500), base: str = Query(default="", max_length=120, pattern=r"^[A-Za-z0-9._/@^~{}-]{0,120}$")) -> dict:
    """One question of the fleet graph (fleetcore.graph; docs/FLEET-GRAPH.md), as `tools/dash graph --json`:
    `action` is summary · find · show · impact · lineage · path · check · report · diff (vs `base`) · export ·
    modules. A depth or limit left out is the `graph:` block's in _data/fleet.yml."""
    try:
        return fgraph.view(core.INSTANCE, action=action, node=node, to=to, text=text, kind=kind, depth=depth,
                           limit=limit, base=base)
    except KeyError as exc:  # a node that does not resolve, or resolves to several
        raise HTTPException(status_code=404, detail=str(exc.args[0] if exc.args else exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/learn", dependencies=[Depends(require_token)])
def learn_view(loop: str = Query(default="", pattern=r"^[a-z0-9-]{0,40}$"), slots: int = Query(default=5, ge=1, le=50),
               limit: int = Query(default=12, ge=1, le=200)) -> dict:
    """Outcome learning, shadow only (fleetcore.learn; docs/LEARNING.md): what
    happened to each loop's output, the estimate per loop and per repo, the
    plan for the next slots and the replay test, from the local lake opened
    read-only. `available: false` says why when the lake cannot answer."""
    try:
        return flearn.view(core.INSTANCE, loop=loop, slots=slots, limit=limit)
    except flearn.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/decisions", dependencies=[Depends(require_token)])
def decisions(kind: str = Query(default="", pattern=r"^[a-z_]{0,20}$"),
              repo: str = Query(default="", max_length=140),
              limit: int = Query(default=50, ge=0, le=decision_index.MAX_LIMIT),
              refresh: str = Query(default="auto", pattern=r"^[a-z]{1,10}$"),
              budget: float = Query(default=0, ge=0, le=30)) -> dict:
    """What waits on the maintainer across the fleet, in one call (decision_index;
    docs/DECISION-INDEX.md): needs-amr items, pull requests awaiting ratification,
    failing or major Dependabot pull requests and ready-to-merge pull requests,
    from the local index. `refresh` is auto (read GitHub when the index is past
    its TTL) · never · force; `budget` is the wall clock in seconds (0 = the
    fleet.yml default), past which the answer is partial and says so. Read-only:
    the document `tools/dash decisions --json` prints and the MCP's
    decision_queue returns. Never part of the public snapshot."""
    try:
        return decision_index.queue(core.INSTANCE, kind=kind, repo=repo, limit=limit, refresh=refresh,
                                    budget_s=budget or None, token=lambda: ghl.token_source()[1])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# GitHub Projects (v2), read-only (gh_projects.py; docs/PROJECTS-FRAMEWORK.md § 3a,
# epic #468 P1). PROJECTS_TOKEN when it is set, else the console's own GitHub
# identity; the token's NAME is in the answer, never its value. GET only: the
# write half (gh_projects_write.py, constitution § 11) is not imported here.
def _projects_token() -> tuple[str | None, str | None]:
    return gp.resolve_token(ghl.token_source)


@app.get("/api/gh-projects", dependencies=[Depends(require_token)])
def gh_projects(owner: str = Query(default="", max_length=40), closed: bool = True, refresh: bool = False,
                budget: float = Query(default=0, ge=0, le=gp.BUDGET_MAX_S)) -> dict:
    """Every Projects (v2) board of every fleet owner (gp.OWNERS) in one document: each owner `ok` with
    its projects, or `scope_missing` / `error` / `skipped` with the reason. `status` is fresh · partial ·
    scope_missing · unavailable; `owner` narrows it, `closed=false` drops closed projects, `refresh`
    skips the TTL cache, `budget` is the wall clock in seconds (0 = 15). Never part of the public
    snapshot: a private project's title must not reach Pages. The MCP's gh_projects returns it."""
    try:
        return gp.projects_view(owner=owner, include_closed=closed, refresh=refresh, budget_s=budget or None,
                                token=_projects_token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/gh-projects/{project_id}/items", dependencies=[Depends(require_token)])
def gh_project_items(project_id: str, limit: int = Query(default=gp.ITEMS_LIMIT, ge=0, le=gp.MAX_ITEMS),
                     offset: int = Query(default=0, ge=0, le=gp.MAX_ITEMS),
                     status: str = Query(default="", max_length=80),
                     kind: str = Query(default="", pattern=r"^(issue|pr|draft)?$"),
                     q: str = Query(default="", max_length=120), refresh: bool = False,
                     budget: float = Query(default=0, ge=0, le=gp.BUDGET_MAX_S)) -> dict:
    """One project's items, normalised (kind, repo#number, title, state, field values, FEAT/FR refs,
    closing issues, commits) and paged: the read stops at MAX_ITEMS and says so (`capped`); `limit`
    and `offset` page it, `status` / `kind` / `q` filter it, `counts` cover every item read. 404 when
    no such project is readable with the console's token. The MCP's gh_project_items returns it."""
    try:
        return gp.items_view(project_id, limit=limit, offset=offset, status=status, kind=kind, q=q,
                             refresh=refresh, budget_s=budget or None, token=_projects_token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except gp.NotReadable as exc:
        raise HTTPException(status_code=404, detail=gp.redact(str(exc)))
@app.get("/api/stars", dependencies=[Depends(require_token)])
def stars_view() -> dict:
    """The open-source radar (fleetcore.stars over tools/stargazer.py; docs/STARGAZER.md): the committed
    `_data/stars.json` — the account's stars with category, health, star velocity and their closest fleet
    projects, the trending queries, each fleet project's matches, what to review and the feed. Public data:
    the published build carries the same document, and the page filters it in the browser. The
    `stars-refresh` operation rewrites it; the MCP's fleet_stars reads slices of it."""
    return core.stars_doc()


@app.get("/api/prs", dependencies=[Depends(require_token)])
def prs(repo: str = Query(default="", max_length=140), kind: str = Query(default="", pattern=r"^[a-z_]{0,20}$"),
        who: str = Query(default="", pattern=r"^[a-z]{0,10}$"), gate: str = Query(default="", pattern=r"^(|gated|ungated)$"),
        batch: str = Query(default="", max_length=200), check: str = Query(default="", pattern=r"^[a-z_]{0,20}$"),
        flag: str = Query(default="", pattern=r"^[a-z-]{0,24}$"), verdict: str = Query(default="", pattern=r"^[a-z-]{0,12}$"),
        refresh: str = Query(default="auto", pattern=r"^[a-z]{1,10}$"), budget: float = Query(default=0, ge=0, le=60),
        limit: int = Query(default=500, ge=0, le=1000), offset: int = Query(default=0, ge=0, le=10000),
        group: str = Query(default="", pattern=r"^[a-z-]{0,16}$"), view: str = Query(default="full", pattern=r"^(full|compact)$"),
        priority: str = Query(default="", pattern=r"^(|P[0-3])$")) -> dict:
    """The PR queue (pr_queue.py over fleetcore.prqueue; docs/PR-QUEUE.md): every open pull request of the
    hub and the registry repos with its checks collapsed per check, the review gate, the merge method and
    who moves it next, plus the fan-out batches and the bulk actions with their switches. Each row also
    says where the page disagrees with that reading (`flags`: a gated pull request with no needs-amr label,
    a next-action comment the facts contradict or none at all, unticked tasks); `flag` filters on one. `groups`
    is the queue by decision (`group` filters); `priority` (P0-P3) and `deps` come from the whole queue. Read-only."""
    try:
        return pr_queue.queue(core.INSTANCE, refresh=refresh, budget_s=budget or None, limit=limit, offset=offset, view=view,
                              token=lambda: ghl.token_source()[1],
                              filters={"repo": repo, "kind": kind, "who": who, "gate": gate, "batch": batch, "check": check,
                                       "flag": flag, "verdict": verdict, "group": group, "priority": priority})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class PrPlanRequest(BaseModel):
    action: str = Field(pattern=r"^[a-z-]{2,20}$")
    prs: list[str] = Field(min_length=1, max_length=50)
    params: dict = Field(default_factory=dict)
    by: str = Field("", max_length=64)          # who proposes it (an agent's label); shown to whoever confirms
    rationale: str = Field("", max_length=500)  # why, shown with the plan


@app.post("/api/prs/plan", dependencies=[Depends(require_token)])
def prs_plan(req: PrPlanRequest) -> dict:
    """Plan one bulk action over the selected pull requests from LIVE GitHub: each one's exact op (the
    argv, the comment's bytes, the run ids) or why it is skipped, under a deterministic plan_id. Writes
    only the plan file (.fleet/prqueue/plans/); the `prs-act` / `prs-agent` operation applies it by
    that id after the confirm, and refuses it if a pull request moved since."""
    try:
        return pr_queue.plan(req.action, req.prs, req.params, root=core.INSTANCE, by=req.by, rationale=req.rationale)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/prs/plan/{plan_id}", dependencies=[Depends(require_token)])
def prs_plan_get(plan_id: str) -> dict:
    """A stored plan, as previewed."""
    try:
        doc = pr_queue.stored_plan(plan_id, core.INSTANCE)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if doc is None:
        raise HTTPException(status_code=404, detail="no such plan")
    return doc


pr_api.add_routes(app, require_token, lambda: core.INSTANCE)  # /api/prs/detail, /api/prs/plans, /api/releases


class SwitchPreview(BaseModel):
    scope: str = Field(pattern=r"^(loop|repo|group|all)$")
    key: str = Field("", max_length=120)
    target: str = Field(pattern=r"^(on|off)$")
    reason: str = Field(..., max_length=300)


@app.get("/api/switches", dependencies=[Depends(require_token)])
def switches_doc(refresh: bool = Query(default=False)) -> dict:
    """The loop switches (constitution § 17, switches.py): every `_data/fleet.yml` `switches.loops` record,
    grouped by repository, with its live variable (one list call per repository through the console's
    token source, cached 30 s; `refresh` reads again), the effective state, the map's state, drift, any
    hold, and whether this console could flip it. Reads no secret; never part of the public snapshot."""
    try:
        return switches.document(core.INSTANCE, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/switches/preview", dependencies=[Depends(require_token)])
def switches_preview(req: SwitchPreview) -> dict:
    """Preview a flip of one loop, every loop of a repository, a group or every loop, with a required
    reason: per loop the variable's current → new value and the exact _data/fleet.yml diff the apply
    would write. Writes nothing but the plan file (.fleet/switches/plans/); the `switches-apply`
    operation applies it by its plan_id behind the confirm."""
    try:
        return switches.plan(req.scope, req.key, req.target, req.reason, root=core.INSTANCE)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/prs/result/{plan_id}", dependencies=[Depends(require_token)])
def prs_result(plan_id: str) -> dict:
    """What an applied plan did, one result per pull request (written by `tools/dash prs apply --apply`)."""
    try:
        doc = pr_queue.stored_result(plan_id, core.INSTANCE)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if doc is None:
        raise HTTPException(status_code=404, detail="no result for this plan yet")
    return doc


@app.get("/api/keys")
def keymap() -> list[dict]:
    """keys v1 — the one keymap the page and the TUI both bind (fleetcore.keys)."""
    return fkeys.as_json("web")


@app.get("/api/theme")
def theme_tokens() -> dict:
    """The bashOS palette as data (fleetcore.theme.TOKENS): the Terminal page
    colours xterm.js from the DARK roles, which the TUI always draws in."""
    return {"tokens": ftheme.TOKENS, "levels": ftheme.LEVEL_ROLE}


@app.get("/theme.css", include_in_schema=False)
def theme_css() -> Response:
    return Response(ftheme.css(), media_type="text/css")


@app.get("/api", include_in_schema=False)
def api_root() -> JSONResponse:
    return JSONResponse({"routes": sorted({r.path for r in app.routes
                                            if getattr(r, "path", "").startswith("/api/")})
                         + ["/docs"]})


_DIAGRAM_RX = re.compile(r"^[a-z0-9-]+\.[a-z]+\.html$")


@app.get("/diagrams/{name}", include_in_schema=False)
def diagram(name: str) -> Response:
    """docs/diagrams/<name>.<type>.html — the Harness health page embeds them, as
    the public build does from its own copy (build-pages.sh)."""
    path = core.REPO_ROOT / "docs" / "diagrams" / name
    if not _DIAGRAM_RX.match(name) or not path.is_file():
        raise HTTPException(status_code=404, detail="no such diagram")
    return FileResponse(path, media_type="text/html", headers={"Cache-Control": "no-cache"})


# --------------------------------------------------------------------------- #
# The page. Every path that is not an API route, /docs or /theme.css is the
# single-page app: a file from web/dist when one exists there, index.html
# otherwise, so /projects/zer0-mistakes is a deep link a reload keeps.
# --------------------------------------------------------------------------- #
_UNBUILT = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Harness Console</title>
<link rel="stylesheet" href="/theme.css"><style>body{font:15px/1.5 system-ui,sans-serif;margin:0;
background:var(--page);color:var(--ink)}main{max-width:640px;margin:12vh auto;padding:0 16px}
code,pre{font-family:ui-monospace,Menlo,monospace}pre{background:var(--surface);padding:12px;
border:1px solid var(--border);border-radius:8px}</style></head><body><main>
<h1>Harness Console</h1><p>The API is running, but the page has not been built yet.</p>
<pre>cd tools/console/web &amp;&amp; npm install &amp;&amp; npm run build</pre>
<p><code>tools/dash console</code> does this on start whenever <code>npm</code> is on the PATH.
The API itself is browsable at <a href="/docs">/docs</a>.</p></main></body></html>"""


def _dist_file(path: str) -> Path | None:
    if not path:
        return None
    root = WEB_DIST.resolve()
    candidate = (root / path).resolve()
    if candidate.is_file() and root in candidate.parents:
        return candidate
    return None


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def spa(path: str) -> Response:
    if path == "api" or path.startswith("api/"):
        raise HTTPException(status_code=404, detail="no such API route")
    hit = _dist_file(path)
    if hit:
        # Vite fingerprints everything under assets/, so it can be cached for good.
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(hit, headers={"Cache-Control": cache})
    index = WEB_DIST / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return HTMLResponse(_UNBUILT, status_code=503)
