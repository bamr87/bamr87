"""The console's door to the space map (constitution § 41; docs/SPACE-MAP.md): GET /api/space and
GET /api/space/{repo}.

  GET /api/space          every repository: files, bytes and lines by type, git history, what is worth a review,
                          and the files several repositories each keep (`fleet-space/v1`)
  GET /api/space/{repo}   one repository, file by file, with its findings (`repo-space/v1`)

`view=brief` answers either without the file lists, which is what the MCP tool `fleet_space` asks for; there `path`
narrows a repository to one folder and `rule` to one finding. Both read git objects of the checkouts through
tools/fleetcore/space.py and write nothing. They carry file names of private repositories, so they sit behind the
console's token and are never part of the public snapshot. The routes are added to the app itself by `add_routes`,
as in xe_api and pr_api.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from fleetcore import space

VIEW = r"^(full|brief)$"


def add_routes(app, require_token: Callable, instance: Callable[[], Path]) -> None:
    """Add GET /api/space and GET /api/space/{repo} to `app`, behind `require_token`; `instance()` is the checkout
    this console shows (ADR 0011)."""
    from fastapi import Depends, HTTPException, Query
    guarded = [Depends(require_token)]

    @app.get("/api/space", dependencies=guarded)
    def space_fleet(view: str = Query(default="full", pattern=VIEW), limit: int = Query(default=0, ge=0, le=200)) -> dict:
        """What every repository holds, by size and type, what is worth a review, and what several of them each keep."""
        return space.fleet(instance()) if view == "full" else space.view(instance(), limit=limit)

    @app.get("/api/space/{repo}", dependencies=guarded)
    def space_repo(repo: str, view: str = Query(default="full", pattern=VIEW), path: str = Query(default="", max_length=500),
                   rule: str = Query(default="", max_length=40), limit: int = Query(default=0, ge=0, le=200)) -> dict:
        """One repository, file by file (`view=full`), or one folder of it with its largest files and findings
        (`view=brief`). A repository that is not checked out answers 200 with `available: false` and the reason."""
        try:
            return space.repo(instance(), repo) if view == "full" else space.view(instance(), repo, path, rule, limit)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0]))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
