"""The console's door to the Hugging Face model plane (ADR 0033 H5): GET /api/model-plane and
GET /api/model-plane/profile/{repo}.

Both run the plane's own command in the projects/model-plane submodule through
tools/fleetcore/modelplane.py, the reader the MCP tool `model_plane` shares. The document is
`fleet-model-plane-view/v1`: the plane's status (store, card, runtimes, models, repos, findings), the
account and its collections, and the models a runtime advertises but cannot load. A plane that is not
checked out answers 200 with `available: false` and the reason, so the page can say what to do.
`probe=0` skips asking the node's loopback servers. Read-only: nothing here pulls, loads, evaluates or
writes. The routes are added to the app itself by `add_routes`, as in xe_api and pr_api.
Docs: docs/HUGGINGFACE.md.
"""
from __future__ import annotations

import sys

from fleetcore import modelplane

UNREADABLE = "the model plane could not be read; the console's log has the reason"


def add_routes(app, require_token) -> None:
    """Add GET /api/model-plane and GET /api/model-plane/profile/{repo} to `app`, behind `require_token`."""
    from fastapi import Depends, HTTPException, Query
    from starlette.concurrency import run_in_threadpool

    @app.get("/api/model-plane", dependencies=[Depends(require_token)])
    async def model_plane_doc(probe: bool = Query(default=True)) -> dict:
        """The model plane: catalog, store, runtimes, repo profiles, findings and the account's collections."""
        try:
            return await run_in_threadpool(modelplane.document, modelplane.HUB, probe=probe)
        except Exception as exc:  # document() never raises by design; anything else is a bug worth a log line
            sys.stderr.write(f"[console] model plane: {exc}\n")
            raise HTTPException(status_code=502, detail=UNREADABLE)

    @app.get("/api/model-plane/profile/{repo}", dependencies=[Depends(require_token)])
    async def model_plane_profile(repo: str, probe: bool = Query(default=True)) -> dict:
        """One repo's model profile: each role's model, its candidates, their state and their latest scores."""
        try:
            return await run_in_threadpool(modelplane.profile, modelplane.HUB, repo, probe=probe)
        except ValueError:
            raise HTTPException(status_code=400, detail="not a repo name")
        except modelplane.NoProfile:
            raise HTTPException(status_code=404, detail=f"{repo} has no model profile")
        except modelplane.PlaneUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except modelplane.PlaneError as exc:
            sys.stderr.write(f"[console] model plane profile {repo}: {exc}\n")
            raise HTTPException(status_code=502, detail=UNREADABLE)
