#!/usr/bin/env python3
"""Seed the sandboxed console's PR queue and decision index from recorded fixtures.

The sandbox (test/verify/console.yml) runs the Harness Console with no GitHub
credential, so the PR queue and the decision queue would read "unavailable".
They are served instead from a recorded snapshot of public pull requests:

    python3 test/verify/console/seed.py            # into $DASH_DECISIONS_INDEX and $DASH_PRQUEUE_DIR
    python3 test/verify/console/seed.py capture <decisions/index.json> <prqueue/detail.json>

`capture` rebuilds fixtures/ from a live console's index files: private repos
and their items are dropped, `searches` is left out (the console then accepts
the index under any search config), and each pull request keeps only its
failing checks and first ten files (the totals keep the full counts).

Seeding stamps every read time 30 minutes ahead, so the console treats the
snapshot as fresh (`now - at <= ttl_s`) for the length of a demo and never asks
GitHub for it. Standard library only.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
INDEX = FIXTURES / "decision-index.json"
DETAIL = FIXTURES / "pr-detail.json"
AHEAD_S = 1800
MAX_FILES = 10
MAX_CONTEXTS = 6


def capture(index_path: str, detail_path: str) -> None:
    index = json.loads(Path(index_path).read_text(encoding="utf-8"))
    detail = json.loads(Path(detail_path).read_text(encoding="utf-8"))
    private = {name for name, meta in index.get("repos", {}).items() if meta.get("private")}
    keep = lambda rec: not rec.get("private") and rec.get("repo") not in private  # noqa: E731
    index["prs"] = {k: v for k, v in index.get("prs", {}).items() if keep(v)}
    index["issues"] = {k: v for k, v in index.get("issues", {}).items() if keep(v)}
    index["repos"] = {k: v for k, v in index.get("repos", {}).items() if k not in private}
    index.pop("searches", None)
    index["last"] = None
    prs = {}
    for pid, rec in detail.get("prs", {}).items():
        if pid not in index["prs"]:
            continue
        rec = dict(rec)
        rec["files"] = (rec.get("files") or [])[:MAX_FILES]
        failing = [c for c in rec.get("contexts") or [] if (c.get("conclusion") or c.get("state") or "").upper() not in ("SUCCESS", "SKIPPED", "NEUTRAL")]
        rec["contexts"] = [{k: c.get(k) for k in ("__typename", "name", "context", "status", "state", "conclusion", "detailsUrl", "targetUrl") if c.get(k) is not None} for c in failing[:MAX_CONTEXTS]]
        prs[pid] = rec
    detail = {"schema": detail.get("schema"), "prs": prs}
    FIXTURES.mkdir(exist_ok=True)
    INDEX.write_text(json.dumps(index, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
    DETAIL.write_text(json.dumps(detail, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
    print(f"captured {len(index['prs'])} pull requests, {len(index['issues'])} issues, {len(index['repos'])} repos "
          f"({len(private)} private repo(s) dropped) → {FIXTURES}")


def seed() -> None:
    target_index = os.environ.get("DASH_DECISIONS_INDEX")
    target_dir = os.environ.get("DASH_PRQUEUE_DIR")
    if not target_index or not target_dir:
        sys.exit("seed.py: DASH_DECISIONS_INDEX and DASH_PRQUEUE_DIR must point into the sandbox (test/verify/console.yml sets them)")
    at = time.time() + AHEAD_S
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    for stage in index.get("stages", {}).values():
        stage["at"] = at
    for rec in [*index.get("prs", {}).values(), *index.get("issues", {}).values()]:
        rec["seen_at"] = at
        if isinstance(rec.get("enrich"), dict):
            rec["enrich"]["at"] = at
            rec["enrich"]["for_updated_at"] = rec.get("updated_at")
    detail = json.loads(DETAIL.read_text(encoding="utf-8"))
    for pid, rec in detail.get("prs", {}).items():
        rec["read"] = True
        rec["read_at"] = at
        if pid in index.get("prs", {}):
            rec["for_updated_at"] = index["prs"][pid].get("updated_at")
    Path(target_index).parent.mkdir(parents=True, exist_ok=True)
    Path(target_dir).mkdir(parents=True, exist_ok=True)
    Path(target_index).write_text(json.dumps(index), encoding="utf-8")
    (Path(target_dir) / "detail.json").write_text(json.dumps(detail), encoding="utf-8")
    print(f"seeded {len(index.get('prs', {}))} pull requests and {len(index.get('issues', {}))} issues into the sandbox")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "capture":
        capture(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 1:
        seed()
    else:
        sys.exit(__doc__)
