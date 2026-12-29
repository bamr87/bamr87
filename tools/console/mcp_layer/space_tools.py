"""The MCP tool `fleet_space`: what every repository holds and what is worth cleaning up (constitution § 41,
docs/SPACE-MAP.md), through the console's /api/space and /api/space/{repo}, or, with no console or one without the
route, the same reader (tools/fleetcore/space.py, through the legacy `t_space`) in this process. Read-only.
Registered from server.py.
"""
from __future__ import annotations

from typing import Any

from mcp_layer import aci
from mcp_layer.client import ConsoleError


def register(mcp, console, call, kit) -> None:
    """Add `fleet_space` to `mcp`. `kit` carries READ, fleet_fn (the legacy tools, in process) and reg (a repository's
    registry name)."""

    @mcp.tool(annotations=kit.READ)
    def fleet_space(repo: str = "", path: str = "", rule: str = "", limit: int = 15) -> Any:
        """What each repository commits, by size, type and folder, and what is worth cleaning up (constitution § 41,
        docs/SPACE-MAP.md), read from git at each checkout's HEAD. Without `repo`: every repository, largest first,
        with its bytes, main type, git history and findings, and the files several repositories each keep. With
        `repo`: that repository or one folder of it (`path`): its totals by type, what is directly inside, its
        largest files, and each finding with the files behind it: large-file, heavy-image, unnamed-file, copy, built,
        history (bloat) and crowded-folder, long-file, deep-path (organize). A finding is a question, not a verdict:
        search and open a file before proposing to remove it. Untracked and ignored files are not counted. A
        repository that is not checked out is `available: false` with the reason. Read-only."""
        def run():
            if (path or rule) and not repo:
                raise ConsoleError("path and rule need a repo")
            name = kit.reg(repo)
            rows = max(1, min(limit, 200))
            args = {"view": "brief", **({"path": path, "rule": rule, "limit": rows} if name else {})}
            args = {k: v for k, v in args.items() if v}
            try:
                return console.get(f"/api/space/{aci.seg(name)}" if name else "/api/space", **args)
            except ConsoleError as e:
                if e.status not in (None, 404) or "is not a repository" in str(e) or "has no folder" in str(e):
                    raise
                return kit.fleet_fn("t_space")({"repo": name, "path": path, "rule": rule, "limit": rows if name else 0})
        return call(run)
