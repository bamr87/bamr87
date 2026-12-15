#!/usr/bin/env python3
"""pr_api — the PR queue's routes for one pull request in full and for the plans.

  GET /api/prs/detail?pr=owner/repo#n   one pull request read live (pr_detail.detail): the queue's row for
                                        it, its description, the changed files and which the review gate
                                        holds, the open review threads, the reviews, the questions.
  GET /api/prs/plans?state=pending      the plans waiting for a confirm, what was applied and by whom, and
                                        the audit record's tail (pr_detail.plans).
  GET /api/releases                     every pending release, change by change, with the reviewer's verdict
                                        (release_notes.notes; docs/RELEASE-NOTES.md).

All three are read-only and behind the console's token, and neither is ever part of the public snapshot: a
private repo's text can pass through them. They live here, and not in app.py, because app.py is held to
its size (docs/ARCHITECTURE.md); app.py calls `add_routes` once. The routes are added to the app itself
and not through an included router, so everything that walks `app.routes` still sees plain routes.
Docs: docs/PR-QUEUE.md, docs/RELEASE-NOTES.md.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Query

import decision_index as di
import github_link as ghl
import pr_detail
import pr_queue
import release_notes


def add_routes(app: FastAPI, require_token: Callable, instance: Callable[[], Path]) -> None:
    """Add the routes to `app`, behind `require_token`; `instance()` is the checkout this console shows (ADR 0011)."""
    guarded = [Depends(require_token)]

    @app.get("/api/prs/detail", dependencies=guarded)
    def prs_detail(pr: str = Query(..., min_length=3, max_length=160)) -> dict:
        """One pull request in full, read live with one GraphQL query: what the PR queue's drawer shows.
        Only a repo of the hub or the registry is read, by the registry's own spelling of it."""
        root = instance()
        try:
            repo, number = pr_queue.parse_refs([pr], 1, di.load_config(root).get("registry") or [])[0]
            return pr_detail.detail(repo, number, root=root)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/prs/plans", dependencies=guarded)
    def prs_plans(state: str = Query(default="pending", pattern=r"^(pending|applied|all)$")) -> dict:
        """The stored plans, newest first: the ones waiting for a confirm (who proposed each and why, and
        whether an agent may apply it under standing approval) or the applied ones with who applied them."""
        return pr_detail.plans(instance(), state=state)

    @app.get("/api/releases", dependencies=guarded)
    def releases(repo: str = Query(default="", max_length=140), pr: str = Query(default="", max_length=180),
                 refresh: str = Query(default="auto", pattern=r"^(auto|never|force)$"), budget: float = Query(default=0, ge=0, le=60),
                 view: str = Query(default="full", pattern=r"^(full|compact)$")) -> dict:
        """The release notes (release_notes.py over fleetcore.releasenotes): every open release-please pull
        request the PR queue knows, compiled change by change — the version and the bump the changes call
        for, each change by kind with the commit and the pull request behind it, the flags — with the
        reviewer's summary, highlights, risks and verdict laid over each (`review_state`: none, stale,
        current). `refresh=force` reads every changelog again. The reviewer itself is the `releases-review`
        operation (it spends, so it asks first)."""
        try:
            return release_notes.notes(instance(), refresh=refresh, budget_s=budget or None, repo=repo, pr=pr, view=view,
                                       token=lambda: ghl.token_source()[1])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
