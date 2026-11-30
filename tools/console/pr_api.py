#!/usr/bin/env python3
"""pr_api — the PR queue's routes for one pull request in full and for the plans.

  GET /api/prs/detail?pr=owner/repo#n   one pull request read live (pr_detail.detail): the queue's row for
                                        it, its description, the changed files and which the review gate
                                        holds, the open review threads, the reviews, the questions.
  GET /api/prs/plans?state=pending      the plans waiting for a confirm, what was applied and by whom, and
                                        the audit record's tail (pr_detail.plans).

Both are read-only and behind the console's token, and neither is ever part of the public snapshot: a
private repo's text can pass through them. They live here, and not in app.py, because app.py is held to
its size (docs/ARCHITECTURE.md); app.py includes this router. Docs: docs/PR-QUEUE.md.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Query

import decision_index as di
import pr_detail
import pr_queue


def router(require_token: Callable, instance: Callable[[], Path]) -> APIRouter:
    """The routes, behind `require_token`; `instance()` is the checkout this console shows (ADR 0011)."""
    r = APIRouter(dependencies=[Depends(require_token)])

    @r.get("/api/prs/detail")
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

    @r.get("/api/prs/plans")
    def prs_plans(state: str = Query(default="pending", pattern=r"^(pending|applied|all)$")) -> dict:
        """The stored plans, newest first: the ones waiting for a confirm (who proposed each and why, and
        whether an agent may apply it under standing approval) or the applied ones with who applied them."""
        return pr_detail.plans(instance(), state=state)

    return r
