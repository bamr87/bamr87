#!/usr/bin/env python3
"""evals_jev — the eval runner's three JEV model roles (tools/evals.py is the runner; docs/EVALS.md):

  jev-tier1-local   JEV's local tier resolving real three-way conflicts through
                    `resolve_with_model("tier1_local")`, graded by JEV's own `validate()` and the lines a
                    correct resolution keeps; `--model <hosted id>` runs the same cases on tier 1's envelope.
  jev-merge-judge   the merge-intent judge (tools/jev/judge.py) labelling resolutions of those conflicts.
  jev-owner-question  the typed question of issue triage (tools/jev/triage.py): must the owner act first?

All run on the node's pinned local model at $0 metered (constitution § 30.3) and say how they ran: the
runner, the served digest, turns and tokens (ADR 0027 L3). Imported by tools/evals.py, which keeps their
names; tests: tools/test_evals.py."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import yaml

import eval_runs
from eval_runs import EVALS_DIR, RUNNER_OLLAMA, RUNNER_SYSTEMONE, CaseResult, RoleResult, claude_runner, load_set, stopped


# --------------------------------------------------------------------------- #
# adapter: jev-tier1-local — JEV's local tier on real three-way conflicts
#
# Constitution § 30.3: a local model runs a JEV tier only where its eval set
# passes. Each case is one file's base / ours (the pull request) / theirs (main);
# the adapter builds the repository, merges main into the branch so git writes
# the markers, and hands the tree to JEV's own resolve_with_model("tier1_local")
# — the shipped prompt, the capped argv, the credential-free environment, the
# pin check — then to JEV's own validate() and the case's content checks. The
# dry run builds every case and proves it conflicts inside tier 1's envelope,
# offline. A model run spends $0 metered (cost_source local).
# --------------------------------------------------------------------------- #
LOCAL_TIER = "tier1_local"


def _local_case_repo(case: dict) -> tuple[Path, list]:
    """A real repository mid-merge for one case: (path, conflicted files)."""
    from tools.jev import classify as jcls
    inp = case["input"]
    rel = str(inp["path"])
    repo = Path(tempfile.mkdtemp(prefix="eval-jev-local-")) / "repo"
    repo.mkdir(parents=True)

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)

    git("init", "-q", "-b", "main")
    git("config", "user.name", "eval")
    git("config", "user.email", "eval@example.com")
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(inp["base"], encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "base")
    git("checkout", "-qb", "feature")
    target.write_text(inp["ours"], encoding="utf-8")
    git("commit", "-qam", "the pull request's change")
    git("checkout", "-q", "main")
    target.write_text(inp["theirs"], encoding="utf-8")
    git("commit", "-qam", "main's change")
    git("checkout", "-q", "feature")
    if git("merge", "--no-ff", "main", "-m", "Merge branch 'main' into feature").returncode == 0:
        return repo, []
    hunks, lines = jcls.count_conflict_hunks(target.read_text(encoding="utf-8"))
    return repo, [jcls.ConflictFile(path=rel, hunks=hunks, lines=lines, kind=jcls.kind_of(rel))]


def content_problems(expected: dict, text: str) -> tuple[list[str], list[str]]:
    """What a resolution's text is missing and what it wrongly still has: (lost, kept).

    A `contains` entry is a LINE the resolution must have: it has to start a line (after the line's
    indentation, or at column 0 when the entry itself gives its indentation), and what follows it on that
    line is free (a comma that depends on what comes next). Read as a bare substring, the check passed a file
    the local model had written as ONE line with literal `\n` escapes between the keys (2026-12-08): every
    expected string was in it, validate() found no marker, and it was not YAML. An `absent` entry is a
    substring anywhere: a fragment that must be gone is gone from every line."""
    lines = text.splitlines()

    def has(entry: str) -> bool:
        if entry[:1].isspace():
            return any(line.startswith(entry) for line in lines)
        return any(line.lstrip().startswith(entry) for line in lines)

    return ([s for s in expected.get("contains") or [] if not has(s)],
            [s for s in expected.get("absent") or [] if s in text])


def validate_jev_tier1_local(data: dict, cfg: dict) -> list[str]:
    """Offline: the tier is configured and pinned, and every case is a real
    conflict inside tier 1's envelope with checks to grade the resolution by."""
    from tools.jev import classify as jcls
    from tools.jev.common import JevError, load_config
    errs: list[str] = []
    try:
        jcfg = load_config(cfg)
    except JevError as exc:
        return [f"_data/fleet.yml jev: {exc}"]
    policy = jcfg.tier(LOCAL_TIER)
    if policy.provider != "local" or jcfg.pin(LOCAL_TIER) is None:
        return [f"jev.tiers.{LOCAL_TIER} must be a provider: local tier with a pin in ai_models.local"]
    evals = (((cfg.get("ai_models") or {}).get("local") or {}).get(policy.model) or {}).get("evals") or []
    if data.get("role") not in evals:
        errs.append(f"ai_models.local.{policy.model}.evals does not name this set ({data.get('role')})")
    t1 = jcfg.tier(jcls.TIER1)
    for case in data["cases"]:
        cid, inp, exp = case["id"], case["input"], case["expected"]
        missing = [k for k in ("path", "base", "ours", "theirs") if not isinstance(inp.get(k), str)]
        if missing:
            errs.append(f"{cid}: input needs {missing}")
            continue
        if not isinstance(exp.get("contains"), list) or not exp["contains"]:
            errs.append(f"{cid}: expected.contains must list the lines a correct resolution keeps")
        repo, conflicted = _local_case_repo(case)
        shutil.rmtree(repo.parent, ignore_errors=True)
        if not conflicted:
            errs.append(f"{cid}: the three versions merge cleanly — nothing to resolve")
            continue
        tri = jcls.classify(conflicted, tier1_max_files=t1.max_files or 3, tier1_max_lines=t1.max_lines or 40)
        if tri.tier != jcls.TIER1:
            errs.append(f"{cid}: triages to {tri.tier}, not tier1 ({tri.reason})")
    return errs


def _tier_for(jcfg, model: str | None, allowed: list[str]):
    """(jev config, tier) a run of this set uses: the local tier, or — with --model naming a hosted model in
    ai_models.allowed — tier 1's envelope on that model, so the same cases compare local and hosted (a
    Phoenix experiment each). Returns an error string instead when the model is not allowed."""
    import dataclasses
    local = jcfg.tier(LOCAL_TIER)
    if not model or model == local.model:
        return jcfg, LOCAL_TIER, ""
    if model not in allowed:
        return jcfg, "", f"--model {model!r} is not in ai_models.allowed {allowed}"
    from tools.jev import classify as jcls
    tier = dataclasses.replace(jcfg.tier(jcls.TIER1), model=model)
    return dataclasses.replace(jcfg, tiers={**jcfg.tiers, jcls.TIER1: tier}), jcls.TIER1, ""


def run_jev_tier1_local(data: dict, res: RoleResult, *, cfg: dict, dry_run: bool, model: str | None = None,
                        judge: bool = False, **_) -> None:
    """`judge`: also ask the merge-intent judge (tools/jev/judge.py) about each resolution; its verdict goes
    into the case's `actual.judge` — reported, and recorded in a Phoenix experiment, never the case's grade."""
    from tools.jev import classify as jcls
    from tools.jev import conflicts as cf
    from tools.jev.common import load_config
    errs = validate_jev_tier1_local(data, cfg)
    if errs:
        res.errors.extend(errs)
        return
    if dry_run:
        for case in data["cases"]:
            res.cases.append(CaseResult(case["id"], True, case["expected"], detail="conflicts in tier 1 (dry run)"))
        return
    hosted = [m for kind, ids in (((cfg.get("ai_models") or {}).get("allowed")) or {}).items()
              if kind != "local" for m in (ids or [])]
    jcfg, tier, bad = _tier_for(load_config(cfg), model, hosted)
    if bad:
        res.errors.append(bad)
        return
    if tier == LOCAL_TIER:
        problem = cf.local_pin_problem(jcfg.pin(LOCAL_TIER))
        if problem:
            res.errors.append(f"{LOCAL_TIER}: {problem}")
            return
    if shutil.which("claude") is None:
        res.errors.append("the `claude` CLI is not installed; use --dry-run for an offline check")
        return
    judge_cfg = _judge_or_error(cfg, res) if judge else None
    res.model = jcfg.tier(tier).model
    res.runner = claude_runner()   # both arms: the Claude Code CLI, on the node's Ollama for the local tier
    if tier == LOCAL_TIER:
        pin = jcfg.pin(LOCAL_TIER)
        res.digest = eval_runs.served_digest(pin.endpoint, pin.tag) or None
    for case in data["cases"]:
        inp, exp, rel = case["input"], case["expected"], case["input"]["path"]
        repo, conflicted = _local_case_repo(case)
        started = time.monotonic()
        try:
            ws = cf.Workspace(path=repo, pr=cf.PullRequest(repo=f"eval/{case['id']}", number=0, author="eval",
                                                           base="main", head="feature"),
                              conflicted=conflicted, merge_failed=True)
            ok, usd, _model, detail = cf.resolve_with_model(jcfg, ws, jcls.classify(conflicted), tier)
            res.cost_usd += usd
            if not ok:  # did the model fail, or was there none to ask? a hosted call that cost nothing never reached one
                gone = cf.local_pin_problem(jcfg.pin(LOCAL_TIER)) if tier == LOCAL_TIER else "" if usd else detail
                if gone:
                    res.errors.append(stopped(case["id"], gone, data, res))
                    return
            good, problems = cf.validate(repo, [rel], None) if ok else (False, [detail])
            text = (repo / rel).read_text(encoding="utf-8") if (repo / rel).is_file() else ""
            lost, kept = content_problems(exp, text)
            why = problems + [f"missing {s!r}" for s in lost] + [f"still has {s!r}" for s in kept]
            actual = {"resolved": ok, "validated": good}
            if ws.session:
                actual["session"] = ws.session
            if ok:
                actual["result"] = text[:4000]  # what a reviewer of the Phoenix experiment reads the verdicts against
            # The judge asks what validate() cannot: only a validated resolution is one to judge. A file that
            # still has markers is not a resolution, and a rule reading its lines said keeps_both of one.
            if judge_cfg is not None and good:
                actual["judge"] = _judgment(judge_cfg, rel, inp, text)
            res.cases.append(CaseResult(case["id"], ok and good and not lost and not kept, exp, actual,
                                        "; ".join(why)[:300], secs=round(time.monotonic() - started, 1),
                                        usd=round(usd, 4)).ran({k: v for k, v in ws.usage.items() if k != "secs"}))
        finally:
            shutil.rmtree(repo.parent, ignore_errors=True)


# --------------------------------------------------------------------------- #
# adapter: jev-merge-judge — the merge-intent judge (tools/jev/judge.py), a role
# of the node's pinned local model (§ 30.3). It stays `shadow` until this set
# passes; a dry run checks every case offline, a model run spends $0 metered.
# --------------------------------------------------------------------------- #
def _judge_or_error(cfg: dict, res: RoleResult):
    from tools.jev.common import JevError
    from tools.jev.judge import load_judge
    try:
        return load_judge(cfg)
    except JevError as exc:
        res.errors.append(f"judge: {exc}")
        return None


def _judgment(judge_cfg, rel: str, inp: dict, text: str) -> dict:
    from tools.jev.judge import judge_merge
    v = judge_merge(judge_cfg, rel, inp["base"], inp["ours"], inp["theirs"], text)
    return {"name": judge_cfg.annotation_name, "label": v.label, "score": v.score, "explanation": v.explanation,
            "error": v.error, "model": v.model, "decided_by": v.decided_by, "status": judge_cfg.status,
            "secs": round(v.secs, 1)}


def _judge_conflicts() -> dict[str, dict]:
    """The jev-tier1-local cases' inputs, by id: the conflicts the judge's cases point at."""
    data = load_set(EVALS_DIR / "jev-tier1-local" / "cases.yml")
    return {c["id"]: c["input"] for c in data.get("cases") or []}


def validate_jev_merge_judge(data: dict, cfg: dict) -> list[str]:
    from tools.jev.judge import LABELS
    errs: list[str] = []
    probe = RoleResult(role="jev-merge-judge", mode="model")
    if _judge_or_error(cfg, probe) is None:
        return probe.errors
    try:
        conflicts = _judge_conflicts()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"test/evals/jev-tier1-local/cases.yml: {exc}"]
    for case in data["cases"]:
        cid, inp, exp = case["id"], case["input"], case["expected"]
        if inp.get("conflict") not in conflicts:
            errs.append(f"{cid}: input.conflict {inp.get('conflict')!r} is not a jev-tier1-local case")
        if not isinstance(inp.get("result"), str) or not inp["result"].strip():
            errs.append(f"{cid}: input.result must be the resolution to judge")
        if exp.get("label") not in LABELS[:2]:
            errs.append(f"{cid}: expected.label must be keeps_both or drops_a_side")
    labels = {c["expected"].get("label") for c in data["cases"]}
    if labels != {"keeps_both", "drops_a_side"}:
        errs.append("the set must hold both verdicts: a judge that always says one passes half by default")
    return errs


def run_jev_merge_judge(data: dict, res: RoleResult, *, cfg: dict, dry_run: bool, model: str | None = None,
                        **_) -> None:
    from tools.jev.judge import judge_merge
    errs = validate_jev_merge_judge(data, cfg)
    if errs:
        res.errors.extend(errs)
        return
    if dry_run:
        for case in data["cases"]:
            res.cases.append(CaseResult(case["id"], True, case["expected"], detail="well formed (dry run)"))
        return
    judge_cfg = _judge_or_error(cfg, res)
    if model and model != judge_cfg.model:
        res.errors.append(f"the judge runs only on its pinned model ({judge_cfg.model}, evaluators.judge): "
                          f"--model {model} would test and record that one instead")
        return
    conflicts = _judge_conflicts()
    res.model = judge_cfg.model
    # the judge calls the node's model server itself (tools/jev/judge.py): no agent runner in between
    res.runner = f"{RUNNER_OLLAMA} {eval_runs.server_version(judge_cfg.pin.endpoint)}".strip()
    res.digest = eval_runs.served_digest(judge_cfg.pin.endpoint, judge_cfg.pin.tag) or None
    for case in data["cases"]:
        src, exp = conflicts[case["input"]["conflict"]], case["expected"]
        v = judge_merge(judge_cfg, src["path"], src["base"], src["ours"], src["theirs"], case["input"]["result"])
        if v.error and v.error.startswith(("not judged", "the judge call failed")):
            res.errors.append(stopped(case["id"], v.error, data, res))
            return
        res.cases.append(CaseResult(case["id"], v.label == exp["label"], exp,
                                    {"label": v.label, "decided_by": v.decided_by},
                                    (v.error or v.explanation)[:300], secs=round(v.secs, 1),
                                    turns=int(v.decided_by == "model"), tokens_in=v.tokens_in, tokens_out=v.tokens_out))


# --------------------------------------------------------------------------- #
# adapter: jev-owner-question — the typed question the pinned decision model answers about an issue
# --------------------------------------------------------------------------- #
def validate_jev_owner_question(data: dict, cfg: dict) -> list[str]:
    """Offline: the pin takes typed questions and names this set, and the cases hold both answers."""
    from tools.jev.common import JevError, load_local_pins
    try:
        pin = load_local_pins(cfg).get(str(data.get("model") or ""))
    except JevError as exc:
        return [str(exc)]
    if pin is None or pin.api != "systemone":
        return [f"model {data.get('model')!r} is not an ai_models.local pin with api: systemone"]
    errs = []
    if data.get("role") not in (cfg["ai_models"]["local"][pin.model].get("evals") or []):
        errs.append(f"ai_models.local.{pin.model}.evals does not name this set ({data.get('role')})")
    for case in data["cases"]:
        if not all(isinstance(case["input"].get(k), str) for k in ("title", "body")):
            errs.append(f"{case['id']}: input needs a title and a body")
        if case["expected"].get("to") not in ("person", "agent"):
            errs.append(f"{case['id']}: expected.to must be person or agent")
    if len({c["expected"].get("to") for c in data["cases"]}) < 2:
        errs.append("the set needs both answers, or a model that always says one passes it")
    always = sum(1 for c in data["cases"] if c["expected"].get("to") == "agent")
    if not isinstance(data.get("min_pass"), int) or data["min_pass"] <= always:
        errs.append(f"min_pass must beat the rules, which say agent every time and pass {always}")
    return errs


def run_jev_owner_question(data: dict, res: RoleResult, *, cfg: dict, dry_run: bool, model: str | None = None,
                           **_) -> None:
    from tools.jev import triage
    from tools.jev.common import load_local_pins
    from tools.jev.typed import InvalidAnswer, parse_questions, service
    errs = validate_jev_owner_question({**data, "model": model or data.get("model")}, cfg)
    if errs:
        res.errors.extend(errs)
        return
    res.min_pass = None if dry_run else data["min_pass"]
    if dry_run:
        res.cases = [CaseResult(c["id"], True, c["expected"], detail="well formed (dry run)") for c in data["cases"]]
        return
    pin = load_local_pins(cfg)[str(model or data["model"])]
    res.model = pin.model
    res.runner = f"{RUNNER_SYSTEMONE} {eval_runs.server_version(pin.endpoint)}".strip()
    res.digest = eval_runs.served_digest(pin.endpoint, pin.tag) or None
    questions = parse_questions(triage.QUESTIONS)
    for case in data["cases"]:
        started = time.monotonic()
        try:
            reply = service.ask(pin, triage.state(case["input"]["title"], case["input"]["body"]), questions, timeout_s=60)
        except (service.Unavailable, InvalidAnswer) as exc:
            res.errors.append(stopped(case["id"], exc, data, res))
            return
        chance = reply.noul("owner").probabilities["true"]
        got, want = triage.says(chance), case["expected"]["to"]
        res.cases.append(CaseResult(case["id"], got == want, case["expected"], {"to": got, "chance": round(chance, 3)},
                                    "" if got == want else f"said {got} at {chance:.2f}, expected {want}",
                                    secs=round(time.monotonic() - started, 1), turns=1,
                                    tokens_in=reply.tokens_in, tokens_out=reply.tokens_out))
