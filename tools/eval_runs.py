#!/usr/bin/env python3
"""eval_runs — the model half of the eval runner (tools/evals.py): one headless call, which tells
"the model failed" from "there was no model to ask", and the row a finished run leaves in
_data/eval_runs.yml (ADR 0019, docs/AI-MODELS.md). Tests: tools/test_evals.py,
tools/test_fleetcore_aimodels.py."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
EVALS_DIR = ROOT / "test" / "evals"
#: The recorded model runs: what `tools/dash ai switch` reads as proof that a role passes on a
#: model (ADR 0019, docs/AI-MODELS.md). This runner is its only writer.
RUNS_YML = ROOT / "_data" / "eval_runs.yml"
RUNS_HEADER = """\
# _data/eval_runs.yml — recorded eval runs (schema eval-runs/v1; ADR 0019, docs/AI-MODELS.md).
# WRITTEN ONLY by `python3 tools/evals.py run <role> --model <id> --record`. Never edit a row by
# hand: a row is the evidence that a role's eval set passed on a model, and `tools/dash ai switch`
# reads a switch as safe only from it. One row per model run, oldest first; the latest row for a
# role and a model decides. A row is proof only when `scope` is `all` (the whole set ran),
# `failed` is 0, `set` still matches the set in the tree and `under_test` still matches what the
# set tests (its prompt, step spec and caps). Cost is API-equivalent (estimate).
"""


class NoResult(RuntimeError):
    """The call ended before the model could answer: a spent usage window, a refused credential, a
    timeout. Capacity or plumbing, so it stops the run as an error and is never a failed case."""


def claude_json(argv: list[str]) -> dict:
    """The CLI's JSON envelope for one headless call. Running out of turns is the model's own
    failure to answer; any other error is NoResult."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=300, check=False)
    except subprocess.TimeoutExpired as exc:
        raise NoResult(f"claude did not finish in {exc.timeout:g}s") from exc
    try:
        envelope = json.loads(proc.stdout)
    except ValueError:
        envelope = {}
    envelope = envelope if isinstance(envelope, dict) else {}
    if envelope.get("subtype") == "error_max_turns":
        raise RuntimeError("the model used its one turn without answering")
    if proc.returncode != 0 or envelope.get("is_error") or not envelope:
        said = proc.stderr.strip() or str(envelope.get("result") or envelope.get("subtype") or "no JSON on stdout")
        raise NoResult(f"claude exited {proc.returncode}: {said[:200]}")
    return envelope


def record_runs(results: list, cfg: dict, *, path: Path | None = None, evals_dir: Path | None = None,
                today: str | None = None, instance: Path | None = None) -> list[str]:
    """Append one row per model run to _data/eval_runs.yml and say what was written. A dry run, a
    deterministic role and a run that stopped on an error leave no row: none of them is a result
    on a model. A run that took only some cases is recorded as a sample, which is never proof."""
    from fleetcore import aimodels  # the reader of this file owns the shape of a row

    path = RUNS_YML if path is None else path
    evals_dir = EVALS_DIR if evals_dir is None else evals_dir
    allowed = (cfg.get("ai_models") or {}).get("allowed") or {}
    today = today or dt.date.today().isoformat()
    rows, notes = [], []
    for res in results:
        if res.mode != "model" or res.dry_run or not res.model or res.errors or not res.cases:
            notes.append(f"not recorded: {res.role} ({'dry run' if res.dry_run else 'no model run to record'})")
            continue
        cases = evals_dir / res.role / "cases.yml"
        try:
            doc = yaml.safe_load(cases.read_text(encoding="utf-8"))
            ids = {c.get("id") for c in doc["cases"]}
        except (OSError, KeyError, TypeError, yaml.YAMLError):
            doc, ids = {}, set()
        ran = {c.id for c in res.cases}  # by id: one case asked three times is not three cases
        scope = aimodels.WHOLE_SET if ids and ran == ids else f"{len(ran)} of {len(ids)} cases"
        provider = next((str(p) for p, models in allowed.items() if res.model in (models or [])), None)
        under_test = aimodels.tested(ROOT if instance is None else instance, doc)[0]
        rows.append(aimodels.run_record(res.role, res.model, provider, res.passed, res.failed, scope,
                                        aimodels.set_hash(cases), res.cost_usd, today, under_test))
        notes.append(f"recorded: {res.role} on {res.model} ({scope}: {res.passed} passed, {res.failed} failed) → {path.name}")
    if rows:
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except OSError:
            doc = {}
        runs = [r for r in doc.get("runs") or [] if isinstance(r, dict)] if isinstance(doc, dict) else []
        body = yaml.safe_dump({"schema": aimodels.RUNS_SCHEMA, "runs": runs + rows}, sort_keys=False, allow_unicode=True, width=1000)
        path.write_text(RUNS_HEADER + body, encoding="utf-8")
    return notes
