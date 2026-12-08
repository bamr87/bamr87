#!/usr/bin/env python3
"""
langgraph_proxy — the console's same-origin door to the LangGraph server (ADR 0024).

The LangChain page's server mode talks to the `langgraph` service (profile `langchain`: `langgraph dev` serving the
`fleet` graph from tools/console/langgraph.json) through the console, never directly. So the browser stays on the
console's origin (the page's CSP keeps `connect-src 'self'`), every call passes the console's token and its
DNS-rebinding guard, and only the API's chat surface is forwarded: the server's health and info, assistants,
threads and runs, by GET and POST, streamed answers (server-sent events) passed through as they arrive.

The server is LANGGRAPH_URL: `http://langgraph:2024` in the console container (docker-compose.yml), else
`http://127.0.0.1:<BAMR87_LANGGRAPH_PORT, default 8120>` on the host. A server that is not up is a 502 that says so.
"""
from __future__ import annotations

import os
import re

from fastapi import Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

#: the LangGraph API paths the chat needs; nothing else (no store, no crons, no admin) is forwarded. A segment
#: may not start with a dot, so `threads/../store` — which the upstream URL would normalize to /store — is refused.
_SEG = r"/[A-Za-z0-9_-][A-Za-z0-9._-]*"
ALLOWED = re.compile(rf"^(ok|info|assistants({_SEG})*|threads({_SEG})*|runs({_SEG})*)$")
#: response headers passed back; hop-by-hop and the server's own CORS headers are not
PASS_HEADERS = ("content-type", "content-location", "cache-control")
PREFIX = "/api/langgraph"

def server_url(env: dict | None = None) -> str:
    env = os.environ if env is None else env
    named = (env.get("LANGGRAPH_URL") or "").strip().rstrip("/")
    return named or f"http://127.0.0.1:{env.get('BAMR87_LANGGRAPH_PORT') or 8120}"


async def forward(path: str, request: Request):
    if not ALLOWED.match(path):
        return JSONResponse({"detail": f"{PREFIX}/{path} is not forwarded: only ok, info, assistants, threads and runs"},
                            status_code=404)
    try:
        import httpx
    except ImportError:
        return JSONResponse({"detail": "the LangGraph proxy needs httpx in the console's Python "
                                       "(templates/langchain[agent] brings it)"}, status_code=503)
    base = server_url()
    client = httpx.AsyncClient(timeout=httpx.Timeout(connect=5.0, read=600.0, write=30.0, pool=5.0))
    # identity: the bytes are relayed as they come (aiter_raw), so a compressed body would reach the browser without
    # its content-encoding and parse as garbage; an event stream is better uncompressed anyway (measured: httpx asks
    # for gzip/br/zstd by default and the server obliged, which broke every streamed answer)
    headers = {"content-type": request.headers.get("content-type") or "application/json",
               "accept": request.headers.get("accept") or "*/*", "accept-encoding": "identity"}
    if request.headers.get("last-event-id"):   # a reloaded page rejoining a resumable run picks up where it was
        headers["last-event-id"] = request.headers["last-event-id"]
    try:
        upstream = await client.send(
            client.build_request(request.method, f"{base}/{path}", params=request.query_params,
                                 content=await request.body(), headers=headers),
            stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        return JSONResponse({"detail": f"the LangGraph server at {base} did not answer ({exc.__class__.__name__}): "
                                       "start it with `tools/dash up --profile langchain`"}, status_code=502)

    async def relay():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(relay(), status_code=upstream.status_code,
                             headers={k: upstream.headers[k] for k in PASS_HEADERS if k in upstream.headers})


def add_routes(app, require_token=None) -> None:
    """Add the forwarding route to `app`, behind `require_token` when one is given. It is added to the app itself
    and not through an included router, so everything that walks `app.routes` still sees plain routes (as pr_api)."""
    dependencies = [Depends(require_token)] if require_token else []
    app.api_route(PREFIX + "/{path:path}", methods=["GET", "POST"], dependencies=dependencies)(forward)
