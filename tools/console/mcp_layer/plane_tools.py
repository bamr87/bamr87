"""The MCP tool `model_plane`: the Hugging Face model plane (ADR 0033 H5) through the console's
/api/model-plane and /api/model-plane/profile/{repo}, or, with no console or one without the route, the
same reader (tools/fleetcore/modelplane.py, through the legacy `t_model_plane`) in this process.
Read-only. Registered from server.py.
"""
from __future__ import annotations

import re
from typing import Any

from mcp_layer.client import ConsoleError

REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


def register(mcp, console, call, kit) -> None:
    """Add `model_plane` to `mcp`. `kit` carries READ and fleet_fn (the legacy tools, in process)."""

    @mcp.tool(annotations=kit.READ)
    def model_plane(repo: str = "") -> Any:
        """The Hugging Face model plane on the x870e node (ADR 0033, docs/HUGGINGFACE.md), read by running the
        projects/model-plane submodule: every pinned open-weight model with its runtime, size, fit and whether the
        store holds it and a server serves it; each runtime; each repo's profile state and next step; the plane's
        findings; the models a runtime advertises but cannot load (`unloadable`); and the account's collections,
        counts only. With `repo`, that repo's profile: each role's model, candidates, their state and latest
        scores. `available: false` carries the reason. The console's /api/model-plane; with no console (or one
        without the route) the same fleetcore reader answers in this process. Read-only."""
        def run():
            if repo and not REPO.fullmatch(repo):
                raise ConsoleError(f"not a repo name: {repo!r}")
            path = f"/api/model-plane/profile/{repo}" if repo else "/api/model-plane"
            try:
                doc = console.get(path)
            except ConsoleError as e:
                if e.status not in (None, 404) or (repo and e.status == 404 and "no model profile" in str(e)):
                    raise
                return kit.fleet_fn("t_model_plane")({"repo": repo})
            if repo or not isinstance(doc, dict) or not doc.get("available"):
                return doc
            account = dict(doc.get("account") or {})
            account["collections"] = [{k: v for k, v in col.items() if k != "items"} for col in account.get("collections") or []]
            return {**doc, "account": account}
        return call(run)
