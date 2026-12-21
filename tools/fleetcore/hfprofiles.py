#!/usr/bin/env python3
"""Model profiles on the Hugging Face model plane (ADR 0033, docs/HUGGINGFACE.md#profiles).

`_data/hf_models.yml` is the supply side: what is trusted, pinned and served.
`_data/hf_profiles.yml` is the demand side, and this module reads it:

  stacks            the eval harnesses on the node, and how each reaches a model
  benchmarks        what a role is measured on: a stack, its tasks, its metric
  specializations   a domain's roles, the candidates for each, the benchmarks
                    that measure them, and the domain models considered and why not
  profiles          each fleet repo: per role, the model it loads now, the runtime
                    it reaches it through, the candidates to measure next, its
                    variables, the benchmark a switch is held to, what blocks one

  validate()        the profiles against their rules and the catalog
  ref()             a model reference (a catalog id or an Ollama tag), resolved
  profile_doc()     one repo's profile against the node: on disk, served, scored
  load_plan()       what loading a repo's models would do; load_apply() does it
  eval_plan()       the commands that measure a role's models on its benchmarks;
                    eval_run() runs them and reads the scores; record() keeps them
  env()             a repo's variables, filled for the node or a container

Nothing here allows a model for harness work: that is `ai_models.local` with its
eval set green (§ 30.3). A repo's switch is its own pull request, held to its
gate. The code names no model, publisher or benchmark: every one comes from the
two files, and tools/test_fleetcore_hfprofiles.py holds that.

What reaches outside the process: `profile` and `load` ask the node's loopback
servers what they serve; `load --apply` imports and warms models on them; `eval
--run` runs each stack's command. Everything else reads files.
"""
from __future__ import annotations

import datetime as dt
import http.client
import json
import os
import re
import shlex
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import hfmodels, yamlio

SCHEMA = "fleet-hf-profiles/v1"
RUNS_SCHEMA = "fleet-hf-eval-runs/v1"
PROFILES = Path("_data") / "hf_profiles.yml"
RUNS = Path("_data") / "hf_eval_runs.yml"

REPO_STATES = hfmodels.REPO_STATES
STATUSES = ("active", "planned")
# How a stack's command reaches a model: an OpenAI-compatible server, the
# weights in the store loaded by the stack's own library, or a hub pin.
ACCESS = ("openai", "in-process", "pinned")
# How a run's scores are read: lm-eval's results_*.json, a summary.json of
# {task: score}, the hub runner's --json, or a repo's report row by row.
READERS = ("results-json", "summary-json", "evals-json", "report-rows")
# Which runtimes a weight format may be served through. A Hub GGUF may also be
# served through Ollama, imported from the store (`load`).
VIA_BY_FORMAT = {"gguf": ("llama-server", "ollama"), "safetensors": ("in-process", "hf-lab"),
                 "ctranslate2": ("speaches", "in-process"), "onnx": ("speaches", "in-process")}
SERVERS = ("llama-server", "ollama", "speaches")
ENV_PLACEHOLDERS = hfmodels.PLACEHOLDERS + ("served", "base", "repo", "revision")
CMD_PLACEHOLDERS = ("venv", "hub", "served", "slug", "base", "repo", "revision", "snapshot", "tasks", "out", "limit",
                    "prompts", "pin", "repo_dir", "runs_dir")


def slug(name: str) -> str:
    """A served name made safe for one path segment: an Ollama tag's colon and an
    import's or a Hub repo's slash would make a file name odd or a directory."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)

Fetch = Callable[[str], Any]
Post = Callable[[str, dict], Any]


class ProfileError(hfmodels.CatalogError):
    """The profiles cannot be read, or a plan cannot be made from them."""


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #
def load(root: Path) -> dict:
    path = Path(root) / PROFILES
    try:
        doc = yamlio.load(path)
    except OSError as exc:
        raise ProfileError(f"{PROFILES} cannot be read ({exc})") from exc
    if not isinstance(doc, dict):
        raise ProfileError(f"{PROFILES} is not a mapping")
    return doc


def load_runs(root: Path) -> list[dict]:
    path = Path(root) / RUNS
    if not path.exists():
        return []
    doc = yamlio.load(path) or {}
    return [r for r in (doc.get("runs") or []) if isinstance(r, dict)]


def _section(doc: dict, key: str) -> dict[str, dict]:
    return {str(k): (v or {}) for k, v in (doc.get(key) or {}).items()}


def ref(cat: dict, name: str) -> dict | None:
    """A model reference resolved: a catalog id (`hub`) or an Ollama library tag
    (`ollama`; `:latest` may be left off). None when it names neither."""
    ms = hfmodels.models(cat)
    if name in ms:
        m = ms[name]
        return {"name": name, "kind": "hub", "capability": m.get("capability"), "also": list(m.get("also") or []),
                "format": m.get("format"), "runtime": m.get("runtime"), "repo": m.get("repo"),
                "revision": m.get("revision"), "vram_gb": float(m.get("vram_gb") or 0), "prompts": m.get("prompts") or {},
                "pin": (m.get("harness") or {}).get("pin"), "files": m.get("files") or [],
                "projector": (m.get("preset") or {}).get("mmproj")}
    lib = {str(k): (v or {}) for k, v in (cat.get("ollama_library") or {}).items()}
    tag = name if name in lib else (f"{name}:latest" if f"{name}:latest" in lib else None)
    if tag is None:
        return None
    row = lib[tag]
    return {"name": tag, "kind": "ollama", "capability": row.get("capability"), "also": [], "format": "gguf",
            "runtime": "ollama", "repo": row.get("hf_twin"), "revision": row.get("digest"), "vram_gb": 0.0,
            "prompts": row.get("prompts") or {}, "pin": row.get("pin"), "files": [], "projector": None}


def vias(r: dict) -> tuple[str, ...]:
    """The runtimes a model may be served through."""
    if r["kind"] == "ollama":
        return ("ollama",)
    allowed = VIA_BY_FORMAT.get(str(r.get("format")), ())
    return tuple(dict.fromkeys((r["runtime"], *allowed)))


def served_name(cat: dict, r: dict, via: str) -> str:
    """The name a runtime knows the model by."""
    if via == "llama-server":
        return r["name"]
    if via == "ollama":
        if r["kind"] == "ollama":
            return r["name"]
        prefix = str(((cat.get("runtimes") or {}).get("ollama") or {}).get("import_prefix") or "fleet/")
        return f"{prefix}{r['name']}"
    return str(r.get("repo") or r["name"])


def capable(r: dict, capability: str) -> bool:
    return capability == r.get("capability") or capability in (r.get("also") or [])


def role_capability(prof: dict, profile: dict, role: str) -> str | None:
    """A profile role's capability: the one its specializations give the role."""
    specs = _section(prof, "specializations")
    for s in profile.get("specializations") or []:
        row = (specs.get(s) or {}).get("roles", {}).get(role)
        if row:
            return row.get("capability")
    return None


def _placeholders(text: str) -> list[str]:
    return re.findall(r"\{([a-z_]+)\}", text)


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate(prof: dict, cat: dict, ctx: dict | None = None) -> list[str]:
    """Every rule the profiles break, as one line each; empty when they are sound."""
    ctx = ctx or {"repos": set(), "hub": None, "pins": set()}
    out: list[str] = []
    if prof.get("schema") != SCHEMA:
        out.append(f"schema must be {SCHEMA} (got {prof.get('schema')!r})")
    caps = set((cat.get("capabilities") or {}).keys())
    repos_ok = set(ctx.get("repos") or ())
    stacks, benches = _section(prof, "stacks"), _section(prof, "benchmarks")
    specs, profiles = _section(prof, "specializations"), _section(prof, "profiles")

    for name, st in stacks.items():
        where = f"stacks.{name}"
        if st.get("status") not in STATUSES:
            out.append(f"{where}: status must be one of {', '.join(STATUSES)}")
        measures = st.get("measures")
        if measures != "any":
            for c in measures or []:
                if c not in caps:
                    out.append(f"{where}: measures {c!r}, which is not a capability")
        if st.get("status") == "active" and st.get("reads") not in READERS:
            out.append(f"{where}: reads must be one of {', '.join(READERS)}")
        for access, template in (st.get("command") or {}).items():
            if access not in ACCESS:
                out.append(f"{where}: command.{access} is not one of {', '.join(ACCESS)}")
            for ph in _placeholders(str(template)):
                if ph not in CMD_PLACEHOLDERS:
                    out.append(f"{where}: command.{access} uses {{{ph}}}; known: {', '.join(CMD_PLACEHOLDERS)}")
        if st.get("status") == "active" and st.get("reads") != "report-rows" and not st.get("command"):
            out.append(f"{where}: an active stack names its command")

    for name, b in benches.items():
        where = f"benchmarks.{name}"
        st = stacks.get(str(b.get("stack")))
        if st is None:
            out.append(f"{where}: stack {b.get('stack')!r} is not in stacks")
            continue
        if b.get("status", "active") not in STATUSES:
            out.append(f"{where}: status must be one of {', '.join(STATUSES)}")
        if not b.get("what"):
            out.append(f"{where}: needs a `what`")
        if b.get("status", "active") == "active" and st.get("status") != "active":
            out.append(f"{where}: active, on the planned stack {b['stack']}")
        if st.get("reads") == "report-rows":
            if b.get("repo") not in repos_ok and repos_ok:
                out.append(f"{where}: repo {b.get('repo')!r} is not a registry repo")
            for key in ("command", "report", "rows", "key", "value"):
                if b.get("status", "active") == "active" and not b.get(key):
                    out.append(f"{where}: a repo's harness names its {key}")
            for ph in _placeholders(str(b.get("command") or "")):
                if ph not in CMD_PLACEHOLDERS:
                    out.append(f"{where}: command uses {{{ph}}}; known: {', '.join(CMD_PLACEHOLDERS)}")
        elif b.get("status", "active") == "active" and not b.get("tasks"):
            out.append(f"{where}: names no tasks")
        if b.get("status", "active") == "active" and not b.get("metric"):
            out.append(f"{where}: names no metric")

    def check_model(where: str, name: str, capability: str | None) -> dict | None:
        r = ref(cat, str(name))
        if r is None:
            out.append(f"{where}: {name!r} is neither a catalog model nor an Ollama library tag")
            return None
        if capability and not capable(r, capability):
            out.append(f"{where}: {name} is {r.get('capability')}, not {capability}")
        return r

    def check_bench(where: str, bid: str, capability: str | None) -> None:
        b = benches.get(str(bid))
        if b is None:
            out.append(f"{where}: benchmark {bid!r} is not in benchmarks")
            return
        measures = (stacks.get(str(b.get("stack"))) or {}).get("measures")
        if capability and measures != "any" and capability not in (measures or []):
            out.append(f"{where}: {bid} runs on {b.get('stack')}, which does not measure {capability}")

    for name, s in specs.items():
        where = f"specializations.{name}"
        if not s.get("title"):
            out.append(f"{where}: needs a title")
        for role, row in (s.get("roles") or {}).items():
            row = row or {}
            rw = f"{where}.roles.{role}"
            cap = row.get("capability")
            if cap not in caps:
                out.append(f"{rw}: capability {cap!r} is not in the catalog's capabilities")
            if not row.get("candidates"):
                out.append(f"{rw}: names no candidates")
            for c in row.get("candidates") or []:
                check_model(rw, c, cap)
            for bid in row.get("benchmarks") or []:
                check_bench(rw, bid, cap)
        for repo, why in (s.get("considered") or {}).items():
            if str(repo).count("/") != 1 or not why:
                out.append(f"{where}.considered: {repo!r} needs <owner>/<name> and a reason")

    for name, p in profiles.items():
        where = f"profiles.{name}"
        if repos_ok and name not in repos_ok:
            out.append(f"{where}: not a registry repo or the hub")
        if p.get("state") not in REPO_STATES:
            out.append(f"{where}: state must be one of {', '.join(REPO_STATES)}")
        for s in p.get("specializations") or []:
            if s not in specs:
                out.append(f"{where}: specialization {s!r} is not in specializations")
        if not p.get("specializations"):
            out.append(f"{where}: names no specialization")
        for var, value in (p.get("env") or {}).items():
            for ph in _placeholders(str(value)):
                if ph not in hfmodels.PLACEHOLDERS:
                    out.append(f"{where}: env {var} uses {{{ph}}}; a profile-wide variable knows {', '.join(hfmodels.PLACEHOLDERS)}")
        for role, row in (p.get("roles") or {}).items():
            row = row or {}
            rw = f"{where}.roles.{role}"
            cap = role_capability(prof, p, role)
            if cap is None:
                out.append(f"{rw}: no specialization of {name} has a {role} role")
            names = ([row["model"]] if row.get("model") else []) + list(row.get("candidates") or [])
            if not names:
                out.append(f"{rw}: names neither a model nor candidates")
            via = row.get("via")
            for n in names:
                r = check_model(rw, n, cap)
                if r is not None and via and via not in vias(r):
                    out.append(f"{rw}: {n} cannot be served through {via} (it can through {', '.join(vias(r))})")
            if via and via not in (cat.get("runtimes") or {}):
                out.append(f"{rw}: via {via!r} is not a runtime")
            for var, value in (row.get("env") or {}).items():
                for ph in _placeholders(str(value)):
                    if ph not in ENV_PLACEHOLDERS:
                        out.append(f"{rw}: env {var} uses {{{ph}}}; known: {', '.join(ENV_PLACEHOLDERS)}")
                if row.get("env") and not row.get("model"):
                    out.append(f"{rw}: env without a model to fill it")
                    break
            if row.get("gate"):
                check_bench(rw, row["gate"], cap)
    # A key with no value is what an unquoted comma inside `{ … }` leaves behind.
    for section in ("stacks", "benchmarks", "specializations", "profiles"):
        for name, row in _section(prof, section).items():
            for key, value in row.items():
                if value is None:
                    out.append(f"{section}.{name}: {key!r} has no value (an unquoted comma in a flow mapping?)")
            for role, rrow in (row.get("roles") or {}).items() if section in ("specializations", "profiles") else ():
                for key, value in (rrow or {}).items():
                    if value is None:
                        out.append(f"{section}.{name}.roles.{role}: {key!r} has no value")
    return out


def validate_runs(runs: list[dict], prof: dict, cat: dict) -> list[str]:
    out: list[str] = []
    benches = _section(prof, "benchmarks")
    for i, r in enumerate(runs):
        where = f"runs[{i}]"
        if r.get("benchmark") not in benches:
            out.append(f"{where}: benchmark {r.get('benchmark')!r} is not in benchmarks")
        if ref(cat, str(r.get("model"))) is None:
            out.append(f"{where}: model {r.get('model')!r} is not in the catalog")
        if not isinstance(r.get("score"), (int, float)):
            out.append(f"{where}: score must be a number")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("date") or "")):
            out.append(f"{where}: date must be YYYY-MM-DD")
    return out


# --------------------------------------------------------------------------- #
# The node: what each model is, where it lives, and its recorded scores
# --------------------------------------------------------------------------- #
# Where a caller runs, and the runtime key that holds a server's address from there:
# a process on the node, a container on the core's `fleet` network, or a project's
# container on `fleet-net` (ADR 0026), where the core's services carry fleet- aliases.
WHERE = {"host": "endpoint", "fleet": "fleet_url", "fleet-net": "fleet_net_url"}


def _base(cat: dict, via: str, where: str = "host") -> str:
    rt = (cat.get("runtimes") or {}).get(via) or {}
    return str(rt.get(WHERE[where]) or "").rstrip("/")


def model_state(cat: dict, r: dict, via: str, servers: dict) -> dict:
    """On disk (a Hub model) and served (through `via`), as far as is known."""
    disk = None
    if r["kind"] == "hub":
        disk = hfmodels.disk_state(cat, r["name"])["state"] if hfmodels.hf_home(cat).exists() else "absent"
    srv = servers.get(via) if via in SERVERS else None
    name = served_name(cat, r, via)
    served = None
    if srv and srv.get("answering"):
        names = set(srv.get("models") or {})
        served = name in names or (via == "ollama" and f"{name}:latest" in names)
        # A server that reads the store cannot load what is not on disk, listed or not.
        if served and ((cat.get("runtimes") or {}).get(via) or {}).get("mount") and disk not in (None, "present"):
            served = False
    return {"disk": disk, "served": served, "served_as": name}


def latest_scores(runs: list[dict]) -> dict[tuple[str, str], dict]:
    """The newest recorded run of each (benchmark, model)."""
    out: dict[tuple[str, str], dict] = {}
    for r in runs:
        out[(str(r.get("benchmark")), str(r.get("model")))] = r
    return out


def role_view(cat: dict, prof: dict, profile: dict | None, role: str, row: dict, servers: dict, scores: dict,
              spec_names: list[str]) -> dict:
    specs = _section(prof, "specializations")
    cap = None
    bench_ids: list[str] = []
    for s in spec_names:
        srow = (specs.get(s) or {}).get("roles", {}).get(role) or {}
        if srow:
            cap = cap or srow.get("capability")
            bench_ids += [b for b in srow.get("benchmarks") or [] if b not in bench_ids]
    if row.get("gate") and row["gate"] not in bench_ids:
        bench_ids.insert(0, row["gate"])
    names = ([row["model"]] if row.get("model") else []) + [c for c in row.get("candidates") or [] if c != row.get("model")]
    models = []
    for n in names:
        r = ref(cat, n)
        if r is None:
            continue
        via = row.get("via") or r["runtime"]
        st = model_state(cat, r, via, servers)
        models.append({"name": r["name"], "kind": r["kind"], "bound": n == row.get("model"), "via": via, **st,
                       "vram_gb": r["vram_gb"],
                       "scores": {b: (scores.get((b, r["name"])) or {}).get("score") for b in bench_ids}})
    benches = _section(prof, "benchmarks")
    return {"role": role, "capability": cap, "gate": row.get("gate"), "blocked": row.get("blocked"),
            "benchmarks": [{"id": b, "stack": (benches.get(b) or {}).get("stack"),
                            "status": (benches.get(b) or {}).get("status", "active"),
                            "what": (benches.get(b) or {}).get("what")} for b in bench_ids],
            "models": models}


def _servers(cat: dict, probe: bool, fetch: Fetch | None) -> dict:
    return hfmodels.served(cat, fetch) if probe else {}


def profile_doc(root: Path, repo: str, *, probe: bool = True, fetch: Fetch | None = None) -> dict:
    root = Path(root)
    cat, prof = hfmodels.load(root), load(root)
    profiles = _section(prof, "profiles")
    if repo not in profiles:
        raise ProfileError(f"{repo} has no profile (known: {', '.join(sorted(profiles))})")
    p = profiles[repo]
    servers = _servers(cat, probe, fetch)
    scores = latest_scores(load_runs(root))
    specs = list(p.get("specializations") or [])
    roles = [role_view(cat, prof, p, role, row or {}, servers, scores, specs) for role, row in (p.get("roles") or {}).items()]
    return {"schema": SCHEMA, "repo": repo, "state": p.get("state"), "specializations": specs, "today": p.get("today"),
            "harness": p.get("harness"), "next": p.get("next"), "roles": roles,
            "runtimes": {k: v.get("answering") for k, v in servers.items()}}


def specialization_doc(root: Path, name: str, *, probe: bool = True, fetch: Fetch | None = None) -> dict:
    root = Path(root)
    cat, prof = hfmodels.load(root), load(root)
    specs = _section(prof, "specializations")
    if name not in specs:
        raise ProfileError(f"{name} is not a specialization (known: {', '.join(sorted(specs))})")
    s = specs[name]
    servers = _servers(cat, probe, fetch)
    scores = latest_scores(load_runs(root))
    roles = [role_view(cat, prof, None, role, {"candidates": (row or {}).get("candidates") or []}, servers, scores, [name])
             for role, row in (s.get("roles") or {}).items()]
    used_by = sorted(k for k, v in _section(prof, "profiles").items() if name in (v.get("specializations") or []))
    return {"schema": SCHEMA, "specialization": name, "title": s.get("title"), "why": s.get("why"), "roles": roles,
            "considered": dict(s.get("considered") or {}), "profiles": used_by}


def summary(root: Path) -> list[dict]:
    """One row per profile, for `dash hf` and the plane's document."""
    try:
        prof = load(root)
    except ProfileError:
        return []
    rows = []
    for name, p in _section(prof, "profiles").items():
        roles = p.get("roles") or {}
        rows.append({"repo": name, "state": p.get("state"), "specializations": list(p.get("specializations") or []),
                     "roles": len(roles), "bound": sum(1 for r in roles.values() if (r or {}).get("model")),
                     "next": p.get("next")})
    return rows


def hub_ids(root: Path, repo: str, *, candidates: bool = False, roles=()) -> list[str]:
    """The catalog models a profile pulls: each role's model, and its candidates too."""
    cat, prof = hfmodels.load(root), load(root)
    p = _section(prof, "profiles").get(repo)
    if p is None:
        raise ProfileError(f"{repo} has no profile")
    out: list[str] = []
    for role, row in (p.get("roles") or {}).items():
        row = row or {}
        if roles and role not in roles:
            continue
        names = ([row["model"]] if row.get("model") else []) + (list(row.get("candidates") or []) if candidates else [])
        for n in names:
            r = ref(cat, n)
            if r and r["kind"] == "hub" and r["name"] not in out:
                out.append(r["name"])
    return out


# --------------------------------------------------------------------------- #
# Load: put a repo's models where it reaches them
# --------------------------------------------------------------------------- #
def load_plan(root: Path, repo: str, *, roles=(), candidates: bool = False, fetch: Fetch | None = None) -> dict:
    """What loading a repo's models would do, one step per model. Reads only."""
    root = Path(root)
    cat, prof = hfmodels.load(root), load(root)
    p = _section(prof, "profiles").get(repo)
    if p is None:
        raise ProfileError(f"{repo} has no profile")
    servers = hfmodels.served(cat, fetch)
    gpu = cat.get("gpu") or {}
    budget = float(gpu.get("vram_gb") or 0) - float(gpu.get("headroom_gb") or 0)
    steps, seen = [], set()
    for role, row in (p.get("roles") or {}).items():
        row = row or {}
        if roles and role not in roles:
            continue
        names = ([row["model"]] if row.get("model") else []) + (list(row.get("candidates") or []) if candidates else [])
        for n in names:
            r = ref(cat, n)
            if r is None:
                continue
            via = row.get("via") or r["runtime"]
            if (r["name"], via) in seen:
                continue
            seen.add((r["name"], via))
            st = model_state(cat, r, via, servers)
            step = {"role": role, "model": r["name"], "via": via, "served_as": st["served_as"], "capability": r["capability"],
                    "vram_gb": r["vram_gb"], "bound": n == row.get("model")}
            srv = servers.get(via) or {}
            if r["kind"] == "hub" and st["disk"] != "present":
                step.update(action="pull", detail=f"not in the store: tools/dash hf pull --profile {repo}"
                                                  f"{' --candidates' if candidates else ''} --apply")
            elif via in SERVERS and not srv.get("answering"):
                step.update(action="down", detail=f"{via} does not answer: systemctl --user start {via}")
            elif via == "ollama" and r["kind"] == "ollama" and not st["served"]:
                step.update(action="missing", detail=f"Ollama does not have {r['name']}; it is pinned by digest in "
                                                     f"ollama_library, so pull it by hand and check the digest")
            elif via == "ollama" and r["kind"] == "hub" and not st["served"]:
                step.update(action="import", detail=f"import the pinned GGUF into Ollama as {st['served_as']}, then warm it")
            elif via in ("llama-server", "ollama"):
                step.update(action="warm", detail=f"load {st['served_as']} on {via}")
            else:
                step.update(action="ready", detail=f"{via}: the repo loads it from the store itself")
            steps.append(step)
    warm = [s for s in steps if s["action"] in ("warm", "import")]
    need = sum(s["vram_gb"] for s in warm)
    notes = []
    if budget and need > budget:
        notes.append(f"the models to warm hold {need:g} GB together, over the card's {budget:g} GB: each runtime "
                     f"unloads its least recently used model as the next one loads")
    return {"repo": repo, "steps": steps, "vram_gb": need, "budget_gb": budget, "notes": notes,
            "blocked": [s for s in steps if s["action"] in ("pull", "down", "missing")]}


def _http_post(url: str, body: dict, timeout: float = 600.0) -> Any:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST", headers={"content-type": "application/json",
                                                                         "user-agent": "fleet-hfprofiles"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - the node's loopback servers
        raw = resp.read() or b"null"
    try:
        return json.loads(raw)
    except ValueError:
        # A streamed reply is one JSON object a line; the last one carries the outcome.
        lines = [ln for ln in raw.decode().splitlines() if ln.strip()]
        return json.loads(lines[-1]) if lines else None


def ollama_import(base: str, name: str, path: Path, digest: str, *, timeout: float = 3600.0) -> dict:
    """Import a pinned GGUF into Ollama: push the file as a blob under its own
    digest, then create the model from it. Ollama keeps its own copy."""
    u = urllib.parse.urlsplit(base)
    conn = http.client.HTTPConnection(u.hostname or "127.0.0.1", u.port or 80, timeout=timeout)
    blob = f"/api/blobs/sha256:{digest}"
    conn.request("HEAD", blob)
    resp = conn.getresponse()
    resp.read()
    pushed = False
    if resp.status != 200:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            conn.request("POST", blob, body=fh, headers={"content-length": str(size)})
            resp = conn.getresponse()
            detail = resp.read().decode(errors="replace")[:200]
        if resp.status not in (200, 201):
            raise ProfileError(f"Ollama refused the blob for {name}: HTTP {resp.status} {detail}")
        pushed = True
    conn.close()
    out = _http_post(f"{base}/api/create", {"model": name, "files": {path.name: f"sha256:{digest}"}, "stream": False},
                     timeout=timeout)
    if not isinstance(out, dict) or out.get("error") or out.get("status") not in (None, "success"):
        raise ProfileError(f"Ollama could not create {name}: {out}")
    return {"pushed": pushed, "created": name}


def load_apply(root: Path, the_plan: dict, *, post: Post | None = None,
               importer: Callable[..., dict] = ollama_import) -> list[dict]:
    """Do a load plan: import what Ollama lacks, then load each model so its first
    request does not wait. A step that cannot run is reported, never forced."""
    cat = hfmodels.load(Path(root))
    send = post or _http_post
    home = hfmodels.hf_home(cat)
    done = []
    for s in the_plan["steps"]:
        row = {**s, "ok": s["action"] == "ready", "result": s["detail"]}
        try:
            if s["action"] == "import":
                r = ref(cat, s["model"])
                assert r is not None
                ggufs = [f for f in r["files"] if str(f["path"]).endswith(".gguf") and f["path"] != r["projector"]]
                if len(ggufs) != 1:
                    raise ProfileError(f"{s['model']} has {len(ggufs)} weight files; Ollama imports one GGUF")
                f = ggufs[0]
                path = hfmodels.snapshot_path(home, str(r["repo"]), str(r["revision"]), str(f["path"]))
                importer(_base(cat, "ollama"), s["served_as"], path, str(f["sha256"]))
                s = {**s, "action": "warm"}
            if s["action"] == "warm":
                if s["via"] == "llama-server":
                    send(f"{_base(cat, 'llama-server')}/models/load", {"model": s["served_as"]})
                elif s["capability"] == "embed":
                    send(f"{_base(cat, 'ollama')}/api/embed", {"model": s["served_as"], "input": "warm"})
                else:
                    send(f"{_base(cat, 'ollama')}/api/generate", {"model": s["served_as"], "prompt": "", "stream": False})
                row.update(ok=True, result=f"{s['served_as']} loaded on {s['via']}")
        except (OSError, ValueError, urllib.error.URLError, ProfileError) as exc:
            row.update(ok=False, result=str(exc)[:240])
        done.append(row)
    return done


# --------------------------------------------------------------------------- #
# Eval: measure a role's models on its benchmarks
# --------------------------------------------------------------------------- #
def _target(prof: dict, target: str) -> tuple[str, dict, list[str]]:
    """A profile (a repo) or a specialization, as the roles and specializations it means."""
    profiles, specs = _section(prof, "profiles"), _section(prof, "specializations")
    if target in profiles:
        p = profiles[target]
        return "profile", {k: (v or {}) for k, v in (p.get("roles") or {}).items()}, list(p.get("specializations") or [])
    if target in specs:
        roles = {k: {"candidates": (v or {}).get("candidates") or []} for k, v in (specs[target].get("roles") or {}).items()}
        return "specialization", roles, [target]
    raise ProfileError(f"{target} is neither a profile nor a specialization")


def _fill(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\{([a-z_]+)\}", lambda mt: values.get(mt.group(1), mt.group(0)), template)


def eval_plan(root: Path, target: str, role: str, *, models=(), benchmarks=(), limit: int | None = None,
              full: bool = False, stamp: str | None = None) -> dict:
    """The commands that measure a role's models on its benchmarks. Reads only.
    A benchmark's own `limit` samples each task unless `--full` or `--limit`."""
    root = Path(root)
    cat, prof = hfmodels.load(root), load(root)
    kind, roles, spec_names = _target(prof, target)
    if role not in roles:
        raise ProfileError(f"{target} has no {role} role (it has: {', '.join(roles)})")
    row = roles[role]
    stacks, benches = _section(prof, "stacks"), _section(prof, "benchmarks")
    specs = _section(prof, "specializations")
    names = list(models) or ([row["model"]] if row.get("model") else []) + [c for c in row.get("candidates") or []
                                                                              if c != row.get("model")]
    bench_ids = list(benchmarks)
    if not bench_ids:
        if row.get("gate"):
            bench_ids.append(row["gate"])
        for s in spec_names:
            for b in ((specs.get(s) or {}).get("roles", {}).get(role) or {}).get("benchmarks") or []:
                if b not in bench_ids:
                    bench_ids.append(b)
    unknown = [b for b in bench_ids if b not in benches]
    if unknown:
        raise ProfileError(f"not a benchmark: {', '.join(unknown)}")
    store = cat.get("store") or {}
    runs_dir = str(store.get("evals") or "/var/mnt/llm/evals")
    stamp = stamp or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rows = []
    for n in names:
        r = ref(cat, n)
        if r is None:
            raise ProfileError(f"{n} is neither a catalog model nor an Ollama tag")
        via = row.get("via") or r["runtime"]
        for bid in bench_ids:
            b = benches[bid]
            st = stacks.get(str(b.get("stack"))) or {}
            out_dir = f"{runs_dir}/{bid}/{slug(r['name'])}/{stamp}"
            item = {"model": r["name"], "via": via, "benchmark": bid, "stack": b.get("stack"), "out": out_dir,
                    "reads": st.get("reads"), "command": None, "skip": None, "env": {}}
            n_limit = None if full else (limit if limit is not None else b.get("limit"))
            item["limit"] = int(n_limit) if n_limit else 0
            if b.get("status", "active") != "active" or st.get("status") != "active":
                item["skip"] = f"{bid} is planned: {b.get('what')}"
                rows.append(item)
                continue
            if st.get("reads") == "report-rows":
                access, template = "repo", str(b.get("command") or "")
            elif st.get("reads") == "evals-json":
                access = "pinned"
                template = str((st.get("command") or {}).get("pinned") or "")
                if not r.get("pin"):
                    item["skip"] = f"{r['name']} is not pinned in ai_models.local; the hub's sets run only on a pin (§ 30.3)"
            else:
                # A server is asked over its OpenAI-compatible API; a library or batch
                # runtime's model is loaded from the store by the stack itself.
                access = "openai" if via in SERVERS else "in-process"
                template = str((st.get("command") or {}).get(access) or "")
            if not template and not item["skip"]:
                item["skip"] = f"{b.get('stack')} has no way to reach a model served through {via}"
            prompts = ""
            if r.get("prompts"):
                for key, flag in (("query", "--query-prompt"), ("document", "--document-prompt")):
                    if r["prompts"].get(key):
                        prompts += f" {flag} {shlex.quote(str(r['prompts'][key]))}"
            snapshot = ""
            if r["kind"] == "hub":
                snapshot = str(hfmodels.snapshot_path(hfmodels.hf_home(cat), str(r["repo"]), str(r["revision"])))
            served = served_name(cat, r, via)
            values = {"venv": str(st.get("venv") or ""), "hub": str(root), "served": served, "slug": slug(served),
                      "base": _base(cat, via), "repo": str(r.get("repo") or ""), "revision": str(r.get("revision") or ""),
                      "snapshot": snapshot, "tasks": ",".join(str(t) for t in b.get("tasks") or []), "out": out_dir,
                      "limit": f" --limit {item['limit']}" if item["limit"] else "", "prompts": prompts,
                      "pin": str(r.get("pin") or ""), "runs_dir": runs_dir,
                      "repo_dir": str(root / "projects" / str(b.get("repo") or ""))}
            item["command"] = _fill(template, values) if template else None
            item["env"] = {str(k): _fill(str(v), values) for k, v in (st.get("env") or {}).items()}
            if access == "repo":
                item["cwd"] = values["repo_dir"]
                item["report"] = _fill(str(b.get("report") or ""), values)
            rows.append(item)
    return {"target": target, "kind": kind, "role": role, "stamp": stamp, "runs": rows}


def _read_lm_eval(out: Path, tasks: list[str], metric: str) -> dict[str, float]:
    files = sorted(out.rglob("results_*.json"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise ProfileError(f"no results_*.json under {out}")
    res = (json.loads(files[-1].read_text(encoding="utf-8")).get("results") or {})
    scores = {}
    for task in tasks or list(res):
        row = res.get(task) or {}
        key = next((k for k in row if k == metric or k.startswith(f"{metric},")), None)
        if key is not None and isinstance(row[key], (int, float)):
            scores[task] = float(row[key])
    return scores


def _read_rows(report: Path, rows_key: str, key: str, value: str) -> dict[str, float]:
    doc = json.loads(report.read_text(encoding="utf-8"))
    return {str(r[key]): float(r[value]) for r in doc.get(rows_key) or [] if isinstance(r.get(value), (int, float))}


def read_scores(item: dict, bench: dict, stdout: str = "") -> dict[str, float]:
    reads = item.get("reads")
    tasks = [str(t) for t in bench.get("tasks") or []]
    if reads == "results-json":
        return _read_lm_eval(Path(item["out"]), tasks, str(bench.get("metric")))
    if reads == "summary-json":
        doc = json.loads((Path(item["out"]) / "summary.json").read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in (doc.get("scores") or {}).items()}
    if reads == "evals-json":
        doc = json.loads(stdout)
        rows = doc if isinstance(doc, list) else [doc]
        return {str(r["role"]): r["passed"] / max(1, r["passed"] + r["failed"]) for r in rows}
    if reads == "report-rows":
        return _read_rows(Path(item["report"]), str(bench.get("rows")), str(bench.get("key")), str(bench.get("value")))
    raise ProfileError(f"no reader {reads!r}")


def stack_version(st: dict) -> str | None:
    """The stack's package version in its virtualenv, when it says which."""
    pkg, venv = st.get("package"), st.get("venv")
    if not (pkg and venv):
        return None
    try:
        proc = subprocess.run([f"{venv}/bin/python", "-c", f"import importlib.metadata as m; print(m.version({pkg!r}))"],
                              capture_output=True, text=True, timeout=60, check=False)
    except OSError:
        return None
    return f"{pkg} {proc.stdout.strip()}" if proc.returncode == 0 and proc.stdout.strip() else None


def eval_run(root: Path, the_plan: dict, *, run: Callable = subprocess.run, today: str | None = None) -> list[dict]:
    """Run each command of a plan on the node and read its scores. A run that
    fails, or that its reader cannot read, is reported with no score."""
    prof = load(Path(root))
    benches, stacks = _section(prof, "benchmarks"), _section(prof, "stacks")
    results = []
    for item in the_plan["runs"]:
        if item["skip"] or not item["command"]:
            results.append({**item, "ok": None, "score": None})
            continue
        Path(item["out"]).mkdir(parents=True, exist_ok=True)
        env = {**os.environ, **item["env"]}
        started = time.monotonic()
        proc = run(["sh", "-c", item["command"]], cwd=item.get("cwd") or None, env=env, capture_output=True, text=True,
                   check=False)
        secs = round(time.monotonic() - started)
        (Path(item["out"]) / "run.log").write_text((proc.stdout or "") + (proc.stderr or ""), encoding="utf-8")
        row = {**item, "ok": proc.returncode == 0, "secs": secs, "score": None, "scores": {},
               "version": stack_version(stacks.get(str(item["stack"])) or {}), "date": today or dt.date.today().isoformat()}
        if proc.returncode != 0:
            row["error"] = ((proc.stderr or proc.stdout or "").strip().splitlines() or ["exit " + str(proc.returncode)])[-1][:240]
        else:
            try:
                scores = read_scores(item, benches[item["benchmark"]], proc.stdout or "")
                row["scores"] = scores
                row["score"] = round(sum(scores.values()) / len(scores), 4) if scores else None
                if not scores:
                    row.update(ok=False, error="the run left no score for the benchmark's tasks")
            except (OSError, ValueError, KeyError, ProfileError) as exc:
                row.update(ok=False, error=str(exc)[:240])
        results.append(row)
    return results


def run_rows(results: list[dict], cat: dict) -> list[dict]:
    """The rows `record` keeps: one per run that finished with a score."""
    rows = []
    for r in results:
        if not r.get("ok") or r.get("score") is None:
            continue
        m = ref(cat, r["model"]) or {}
        rows.append({"date": r["date"], "benchmark": r["benchmark"], "model": r["model"], "via": r["via"],
                     "revision": str(m.get("revision") or "")[:19], "stack": r.get("version") or r["stack"],
                     "limit": r.get("limit") or 0, "score": r["score"],
                     "scores": {k: round(v, 4) for k, v in (r.get("scores") or {}).items()}, "secs": r.get("secs")})
    return rows


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def record(root: Path, rows: list[dict]) -> int:
    """Append rows to _data/hf_eval_runs.yml, block style. The file's only writer."""
    path = Path(root) / RUNS
    if not path.exists():
        path.write_text(f"# The recorded benchmark runs of _data/hf_profiles.yml; written only by\n"
                        f"# `tools/dash hf eval … --run --record` (docs/HUGGINGFACE.md#specializations-and-benchmarks).\n"
                        f"schema: {RUNS_SCHEMA}\nruns:\n", encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    if re.search(r"^runs:\s*\[\]\s*$", text, re.M):
        text = re.sub(r"^runs:\s*\[\]\s*$", "runs:", text, flags=re.M)
    lines = []
    for r in rows:
        lines.append(f"  - date: {_scalar(r['date'])}")
        for key in ("benchmark", "model", "via", "revision", "stack", "limit", "score", "secs"):
            if r.get(key) is not None:
                lines.append(f"    {key}: {_scalar(r[key])}")
        if r.get("scores"):
            lines.append("    scores:")
            lines += [f"      {_scalar(k)}: {_scalar(v)}" for k, v in r["scores"].items()]
    path.write_text(text.rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


# --------------------------------------------------------------------------- #
# Wiring
# --------------------------------------------------------------------------- #
def env(root: Path, repo: str, *, where: str = "host") -> dict[str, str]:
    """A repo's variables with the plane filled in: its profile's own, then each
    role's for the model it loads (`{served}` is the name the runtime knows it by).
    `where` is a key of WHERE. A variable that needs a server with no address
    from there is refused, never filled with an empty URL."""
    root = Path(root)
    cat, prof = hfmodels.load(root), load(root)
    p = _section(prof, "profiles").get(repo)
    if p is None:
        raise ProfileError(f"{repo} has no profile (known: {', '.join(sorted(_section(prof, 'profiles')))})")
    if where not in WHERE:
        raise ProfileError(f"--from must be one of {', '.join(WHERE)}")
    servers = {"ollama": "ollama", "llama": "llama-server", "speaches": "speaches"}
    values = {ph: _base(cat, rt, where) for ph, rt in servers.items()} | {"hf_home": str(hfmodels.hf_home(cat))}

    def fill(var: str, template: str, vals: dict[str, str], base_of: str = "") -> str:
        for ph in re.findall(r"\{([a-z_]+)\}", template):
            if ph in servers and not vals[ph] or ph == "base" and not vals["base"]:
                rt = servers.get(ph, base_of)
                raise ProfileError(f"{repo}: {var} needs {rt}, which has no address from {where} "
                                   f"(runtimes.{rt}.{WHERE[where]})")
        return _fill(template, vals)

    out = {str(k): fill(str(k), str(v), values) for k, v in (p.get("env") or {}).items()}
    for role, row in (p.get("roles") or {}).items():
        row = row or {}
        r = ref(cat, str(row.get("model") or ""))
        if r is None:
            continue
        via = row.get("via") or r["runtime"]
        vals = {**values, "served": served_name(cat, r, via), "base": _base(cat, via, where),
                "repo": str(r.get("repo") or ""), "revision": str(r.get("revision") or "")}
        out.update({str(k): fill(str(k), str(v), vals, via) for k, v in (row.get("env") or {}).items()})
    return out


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #
def _mark(v: Any) -> str:
    return {True: "yes", False: "no", None: "-"}.get(v, str(v))


def _score(v: Any) -> str:
    return "-" if v is None else f"{v:.3f}"


def role_text(r: dict) -> list[str]:
    head = f"{r['role']} ({r['capability']})"
    if r.get("gate"):
        head += f" · gate {r['gate']}"
    out = [head]
    if r.get("blocked"):
        out.append(f"  blocked: {r['blocked']}")
    bench = [b["id"] + ("" if b["status"] == "active" else " (planned)") for b in r["benchmarks"]]
    rows = [[("* " if m["bound"] else "  ") + m["name"], m["via"], _mark(m["disk"]), _mark(m["served"]),
             *[_score(m["scores"].get(b["id"])) for b in r["benchmarks"]]] for m in r["models"]]
    out += ["  " + ln for ln in hfmodels._table(rows, ["MODEL", "VIA", "DISK", "SERVED", *bench]).splitlines()]
    return out


def profile_text(doc: dict) -> str:
    out = [f"{doc['repo']} · {doc['state']} · {', '.join(doc['specializations'])}"]
    if doc.get("today"):
        out.append(f"today: {doc['today']}")
    if doc.get("harness"):
        out.append(f"harness: {doc['harness']}")
    out.append("")
    for r in doc["roles"]:
        out += role_text(r) + [""]
    out.append("* the model the profile loads now; the rest are candidates. Scores are each benchmark's latest "
               "recorded run (_data/hf_eval_runs.yml).")
    if doc.get("next"):
        out.append(f"next: {doc['next']}")
    return "\n".join(out)


def specialization_text(doc: dict) -> str:
    out = [f"{doc['specialization']} — {doc['title']}"]
    if doc.get("why"):
        out.append(doc["why"])
    out.append(f"profiles: {', '.join(doc['profiles']) or 'none'}")
    out.append("")
    for r in doc["roles"]:
        out += role_text(r) + [""]
    if doc["considered"]:
        out.append("considered and not taken:")
        out += [f"  {k}: {v}" for k, v in doc["considered"].items()]
    return "\n".join(out)


def list_text(root: Path) -> str:
    prof = load(root)
    rows = [[r["repo"], r["state"], ",".join(r["specializations"]), r["roles"], r["bound"]] for r in summary(root)]
    specs = _section(prof, "specializations")
    srows = [[k, v.get("title"), len(v.get("roles") or {}),
              ",".join(sorted(p for p, pv in _section(prof, "profiles").items() if k in (pv.get("specializations") or [])))]
             for k, v in specs.items()]
    return "\n".join([hfmodels._table(rows, ["PROFILE", "STATE", "SPECIALIZATIONS", "ROLES", "LOADED"]), "",
                      hfmodels._table(srows, ["SPECIALIZATION", "TITLE", "ROLES", "PROFILES"]), "",
                      "tools/dash hf profile <repo> · tools/dash hf specialization <name>"])


def load_text(p: dict, done: list[dict] | None = None) -> str:
    rows = [[s["role"], s["model"], s["via"], s["served_as"], s["action"], s["detail"]] for s in p["steps"]]
    out = [hfmodels._table(rows, ["ROLE", "MODEL", "VIA", "SERVED AS", "ACTION", "DETAIL"])]
    out += [f"note: {n}" for n in p["notes"]]
    if done is None:
        out.append("dry run. `--apply` imports and loads (a deploy step on the node, § 10.5).")
    else:
        out += ["", *[f"{'ok' if d['ok'] else 'FAILED':<7}{d['model']}: {d['result']}" for d in done]]
    return "\n".join(out)


def eval_text(p: dict, results: list[dict] | None = None) -> str:
    out = [f"{p['kind']} {p['target']}, role {p['role']}: {len(p['runs'])} run(s)"]
    for item in results or p["runs"]:
        lim = f" · {item['limit']} a task" if item.get("limit") else " · whole tasks"
        out.append(f"\n{item['model']} via {item['via']} on {item['benchmark']} ({item['stack']}{lim})")
        if item.get("skip"):
            out.append(f"  skip: {item['skip']}")
            continue
        if results is None:
            for k, v in item["env"].items():
                out.append(f"  {k}={shlex.quote(v)}")
            out.append(f"  {('cd ' + shlex.quote(item['cwd']) + ' && ') if item.get('cwd') else ''}{item['command']}")
        elif item.get("ok"):
            out.append(f"  score {item['score']:.4f} in {item['secs']} s: " +
                       ", ".join(f"{k} {v:.3f}" for k, v in item["scores"].items()))
        else:
            out.append(f"  FAILED: {item.get('error')} (log: {item['out']}/run.log)")
    if results is None:
        out.append("\ndry run. `--run` runs each command on the node; `--record` keeps the scores.")
    return "\n".join(out)
