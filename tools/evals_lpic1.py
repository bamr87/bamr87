"""The LPIC-1 adapter of tools/evals.py: the node's pinned model does labs of bashOS's course.

  lpic1-labs  a lab's task goes to the model with the section of the notes that fits; its script runs in a
              fresh practice machine without internet, and the lab's own check.sh says what is done

The harness is the course's (`lpic-1/lab pupil`, bash-365/bashos ADR 0010), so that a person can repeat a
case with one command. It asks the node's model server, runs what the model wrote in rootless Podman, and
this file reads its JSON. The course is the submodule projects/bashos, or the directory that LPIC1_COURSE
names: a worktree of the hub has no submodules.

Tests: tools/test_evals_lpic1.py.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import eval_runs
from eval_runs import CaseResult, RoleResult

ROOT = Path(__file__).resolve().parent.parent
RUNNER = "lpic1-pupil"
TIMEOUT = 3600  # for the whole set; one lab takes about a minute


def course() -> Path:
    return Path(os.environ.get("LPIC1_COURSE") or ROOT / "projects" / "bashos" / "lpic-1")


def validate_lpic1_labs(data: dict, cfg: dict) -> list[str]:
    """Offline: the pin names this set, and every case is a lab of the half that nobody tunes on."""
    pin = ((cfg.get("ai_models") or {}).get("local") or {}).get(str(data.get("model") or ""))
    if pin is None:
        return [f"model {data.get('model')!r} is not an ai_models.local pin"]
    errs = []
    if data.get("role") not in (pin.get("evals") or []):
        errs.append(f"ai_models.local.{data['model']}.evals does not name this set ({data.get('role')})")
    if not isinstance(data.get("min_pass"), int) or not 0 < data["min_pass"] <= len(data["cases"]):
        errs.append("min_pass must be a number of cases")
    labs = course() / "labs"
    for case in data["cases"]:
        lab, share = case["input"].get("lab"), case["expected"].get("work")
        if not re.fullmatch(r"\d{3}\.\d-[a-z0-9-]+", str(lab)):
            errs.append(f"{case['id']}: input.lab must be the directory of a lab")
        elif int(lab.split("-")[0].split(".")[1]) % 2:
            errs.append(f"{case['id']}: {lab} belongs to the half that the course is tuned on")
        elif labs.is_dir() and not (labs / lab / "check.sh").is_file():
            errs.append(f"{case['id']}: the course has no lab {lab}")
        if not isinstance(share, (int, float)) or not 0 < share <= 1:
            errs.append(f"{case['id']}: expected.work must be a share between 0 and 1")
    return errs


def run_lpic1_labs(data: dict, res: RoleResult, *, cfg: dict, dry_run: bool, model: str | None = None, **_) -> None:
    from tools.jev import conflicts as cf
    from tools.jev.common import load_local_pins
    data = {**data, "model": model or data.get("model")}
    errs = validate_lpic1_labs(data, cfg)
    if errs:
        res.errors.extend(errs)
        return
    res.min_pass = None if dry_run else data["min_pass"]
    if dry_run:
        res.cases = [CaseResult(c["id"], True, c["expected"], detail="well formed (dry run)") for c in data["cases"]]
        return
    pin = load_local_pins(cfg)[data["model"]]
    if not (course() / "agents" / "pupil.py").is_file():
        res.errors.append(f"no course with a pupil at {course()}: update the submodule, or set LPIC1_COURSE")
        return
    problem = cf.local_pin_problem(pin)
    if problem:
        res.errors.append(f"local model {pin.model}: {problem}")
        return
    res.model = pin.model
    res.digest = eval_runs.served_digest(pin.endpoint, pin.tag) or None
    try:
        found = ask(pin, [c["input"]["lab"] for c in data["cases"]])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        res.errors.append(f"the course's harness: {exc}")
        return
    res.runner = f"{RUNNER} {found['harness']}"
    items = {item["id"]: item for item in found["items"]}
    for case in data["cases"]:
        item = items.get(case["input"]["lab"])
        if item is None:
            res.errors.append(f"{case['id']}: the harness gave no result")
            return
        share = item["done"] / item["points"] if item["points"] else 0.0
        res.cases.append(CaseResult(case["id"], share >= case["expected"]["work"], case["expected"],
                                    {"work": round(share, 2), "whole": item["passed"], "tries": item["tries"]}, item["detail"][:300],
                                    secs=round(item["seconds"], 1), turns=item["calls"],
                                    tokens_in=item["tokens_in"], tokens_out=item["tokens_out"]))


def ask(pin, labs: list[str]) -> dict:
    """One run of the course's harness over the labs. It refuses another digest than the pin's."""
    command = [str(course() / "lab"), "pupil", "labs", *labs, "--read", "--look", "--json", "--model", pin.tag, "--url", pin.endpoint,
               "--digest", pin.digest, "--window", str(pin.context)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=TIMEOUT, check=False)
    if done.returncode:
        raise ValueError((done.stderr or done.stdout).strip()[-400:] or f"ended with {done.returncode}")
    return json.loads(done.stdout)
