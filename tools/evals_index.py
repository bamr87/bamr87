#!/usr/bin/env python3
"""
File: tools/evals_index.py
Description: The `index-supplement` eval role (test/evals/index-supplement, docs/EVALS.md):
             the code index's embedder on the dot-directories the hub indexes
             itself (_data/fleet.yml observability.indexing.supplement,
             constitution § 30.3). `validate` is the offline half, run by
             tools/test_evals.py on every pull request: the embedder is pinned
             and names the set, the set carries its two thresholds, and every
             case asks a question whose answer is a file under an indexed
             tree. `run` is the model half, on the node at $0 metered: each
             question is embedded by the pinned model and answered by the
             workspace collection and the supplement as they would be served.
             The index module is handed in (tools/evals.py loads it), so this
             file imports nothing of the hub's and holds no copy of the search.
Usage: python3 tools/evals.py run index-supplement [--dry-run]
"""
from __future__ import annotations

import time
from pathlib import Path


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate(data: dict, cfg: dict, icfg: dict, root: Path) -> list[str]:
    """Offline. `icfg` is fleet_index.analysis_config() of this tree's contract."""
    model, trees = icfg["model"], icfg["supplement"]["paths"]
    errs: list[str] = []
    pin = ((cfg.get("ai_models") or {}).get("local") or {}).get(model) or {}
    if not pin:
        errs.append(f"ai_models.local.{model} is missing: the index's embedder runs an embedding job only "
                    f"when it is pinned (constitution § 30.3)")
    elif data.get("role") not in (pin.get("evals") or []):
        errs.append(f"ai_models.local.{model}.evals does not name this set ({data.get('role')})")
    top_k, cases = data.get("top_k"), data["cases"]
    if not _count(top_k) or not 1 <= top_k <= icfg["limit"]:
        errs.append(f"top_k must be an integer from 1 to the contract's limit ({icfg['limit']})")
    if not _count(data.get("min_pass")) or not 1 <= data["min_pass"] <= len(cases):
        errs.append(f"min_pass must be an integer from 1 to the number of cases ({len(cases)})")
    for case in cases:
        cid, query, paths = case["id"], case["input"].get("query"), case["expected"].get("paths")
        if not isinstance(query, str) or len(query.split()) < 3:
            errs.append(f"{cid}: input.query must be the question in words")
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
            errs.append(f"{cid}: expected.paths must list the file(s) that answer it")
            continue
        for path in paths:
            if not any(path.startswith(f"{tree}/") for tree in trees):
                errs.append(f"{cid}: {path} is not under a tree the supplement indexes ({', '.join(trees)})")
            elif not (root / path).is_file():
                errs.append(f"{cid}: {path} is not a file in this tree")
    return errs


def run(data: dict, cfg: dict, icfg: dict, fi, root: Path) -> tuple[list[str], list[str], list[dict]]:
    """(errors, notes, case rows). A row is the keyword arguments of evals.CaseResult."""
    # The set measures the search as it would be served, which is how `serve` earns its `true`.
    icfg = {**icfg, "supplement": {**icfg["supplement"], "serve": True}}
    problem = fi.pin_problem(icfg, cfg)
    if problem:
        return [problem], [], []
    state = fi.supplement_sync(icfg, root=root, apply=False)
    if state["error"] or not state["present"]:
        return [state["error"] or f"the supplement collection {state['collection']} is not built — "
                                  f"tools/dash index supplement --apply"], [], []
    notes = []
    stale = len(state["changed"]) + len(state["removed"])
    if stale:
        notes.append(f"{stale} file(s) of {', '.join(state['paths'])} are newer in this tree than in the index: "
                     f"the set ran against the index as it is")
    top_k, floor, rows = data["top_k"], icfg["min_score"], []
    for case in data["cases"]:
        started = time.monotonic()
        hits, error = fi.search_hits(case["input"]["query"], icfg, icfg["limit"])
        if error:
            return [error], notes, []
        ranked = [h["filePath"] for h in hits if h["score"] >= floor]
        want = case["expected"]["paths"]
        rank = next((i + 1 for i, path in enumerate(ranked) if path in want), None)
        ok = rank is not None and rank <= top_k
        detail = "" if ok else (f"first at rank {rank}, outside the top {top_k}" if rank
                                else f"none of {want} is among the {len(ranked)} hits at or above {floor}")
        rows.append({"id": case["id"], "passed": ok, "expected": case["expected"],
                     "actual": {"rank": rank, "top": ranked[:3]}, "detail": detail,
                     "secs": round(time.monotonic() - started, 2)})
    return [], notes, rows


def grade(data: dict, res, cfg: dict, fi, icfg: dict, root: Path, dry_run: bool, case_result) -> None:
    """The role's run as tools/evals.py's adapter reports it: `res` is its RoleResult, `case_result` its CaseResult."""
    res.errors.extend(validate(data, cfg, icfg, root))
    if res.errors:
        return
    if dry_run:
        res.cases.extend(case_result(case["id"], True, case["expected"], detail="well formed (dry run)") for case in data["cases"])
        return
    res.min_pass, res.model = data["min_pass"], icfg["model"]
    errors, notes, rows = run(data, cfg, icfg, fi, root)
    res.errors.extend(errors)
    res.notes.extend(notes)
    res.cases.extend(case_result(**row) for row in rows)
