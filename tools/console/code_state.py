"""Which code this console process runs, against what is on disk now.

Python reads a module once. When the checkout moves under a running console (a pull, a branch switch,
an edit), the process keeps the routes and the logic it loaded at start, while everything it reads
live (the git head, the data files) is the new checkout's. On 2026-11-30 the console on the on-premise
node had started five minutes before a pull: it reported the new head, and answered 404 "no such API
route" for `/api/prs/plans`, a route its own source defined. Nothing said why.

`document()` says it: when the process started, the head it started on, and which loaded modules were
written on disk since. `/api/health` carries it as `code`, so the MCP's `console_overview` shows it, and
the MCP layer adds its hint to a "no such API route" error (`mcp_layer/server.py`).

A file's modification time against the process's start is the test, not a git diff: it also catches an
uncommitted edit, costs one `stat` per loaded module, and needs no git on the hot path. A module first
imported after the checkout moved is the new code beside the old; it counts too, because a process
running two versions of its own code wants the same restart. With `CONSOLE_RELOAD=1` uvicorn restarts
on an edit, so nothing is ever stale. No network, no write.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # the framework checkout whose code this process runs
STARTED = time.time()
TTL_S = 10.0       # /api/health is polled by the container's healthcheck: stat the modules at most this often
SLACK_S = 2.0      # a file written in the second the process started, or a little clock skew on a bind mount
MAX_FILES = 8      # paths named in the document; `changed` is the whole count
RESTART = "restart the console to load it (`docker compose restart console`, or stop and start `tools/dash console`)"

_CACHE: dict = {}
_LOCK = threading.Lock()


def head(root: Path = ROOT) -> str | None:
    """The checkout's short head, or None when git cannot say."""
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root), capture_output=True,
                              text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (proc.stdout.strip() or None) if proc.returncode == 0 else None


LOADED_HEAD = head()


def changed_modules(root: Path = ROOT, started: float = STARTED, modules: dict | None = None) -> list[str]:
    """Loaded modules under `root` whose file was written after `started`, as paths relative to `root`.
    A virtualenv under the root (`.venv-console`) is the interpreter's packages, not this checkout's code."""
    out = set()
    for mod in list((sys.modules if modules is None else modules).values()):
        name = getattr(mod, "__file__", None)
        if not name:
            continue
        try:
            path = Path(name).resolve()
            rel = path.relative_to(root)
        except (ValueError, OSError):
            continue
        if any(part.startswith(".venv") or part == "site-packages" for part in rel.parts):
            continue
        try:
            if path.stat().st_mtime > started + SLACK_S:
                out.add(rel.as_posix())
        except OSError:
            out.add(rel.as_posix())   # loaded, and gone from disk since: also not what the checkout holds
    return sorted(out)


def document(root: Path = ROOT, started: float = STARTED, modules: dict | None = None, fresh: bool = False) -> dict:
    """`code-state/v1`: `stale` is true when a loaded module changed on disk since the process started;
    `hint` then says what to do. Cached for TTL_S (a `modules` argument or `fresh` reads again)."""
    with _LOCK:
        cached = modules is None and not fresh and _CACHE and time.monotonic() - _CACHE["at"] < TTL_S
        if cached:
            return _CACHE["doc"]
        files = changed_modules(root, started, modules)
        doc = {
            "schema": "code-state/v1",
            "started_at": datetime.fromtimestamp(started, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "loaded_head": LOADED_HEAD,
            "stale": bool(files),
            "changed": len(files),
            "files": files[:MAX_FILES],
        }
        if files:
            now = head(root)   # git only once something changed: never on the healthy path
            doc["head"] = now
            moved = f" (it started on {LOADED_HEAD}, the checkout is at {now})" if LOADED_HEAD and now and LOADED_HEAD != now else ""
            doc["hint"] = (f"{len(files)} loaded module(s) changed on disk since this console started at "
                           f"{doc['started_at']}{moved}: it is serving the older code; {RESTART}")
        if modules is None:
            _CACHE.update(at=time.monotonic(), doc=doc)
        return doc
