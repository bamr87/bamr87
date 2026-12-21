#!/usr/bin/env python3
"""The Hugging Face model plane on a fleet node (ADR 0033, docs/HUGGINGFACE.md).

`_data/hf_models.yml` names every open-weight model the fleet pulls from the
Hugging Face Hub: the repository, the commit, and each file's digest; the
runtime on the node that serves it; the sets it is pulled in. It is the supply
side; which repo uses which model for what, and how each choice is measured, is
`_data/hf_profiles.yml` (fleetcore.hfprofiles). This module reads the catalog
and holds the node to it:

  load()          the catalog, parsed
  validate()      the catalog against its own rules and the trust policy:
                  pinned revisions and digests, safe weight formats only (no
                  pickle), trusted publishers and licences, runtimes, sets,
                  consumers that are registry repos, presets that name pinned files
  status_doc()    THE document (`fleet-hf-models/v1`): each model on disk and
                  served, each runtime answering, each repo's state, findings
  plan()          what a pull of some sets or models would fetch, the free
                  space it leaves, and the exact commands
  pull()          runs a plan (`--apply` only): `hf download` at the pinned
                  revision, each file's digest checked, a MANIFEST row per file
  verify()        the store held to the catalog (sizes; digests with --deep)
  resolve()       the catalog held to the Hub (its API at each revision)
  preset_text()   llama.cpp's router preset for every model it serves

The catalog is not the allowlist: a model runs harness work only when it is
pinned in `_data/fleet.yml` `ai_models.local` and its eval set passes (§ 30.3).
The code names no model and no publisher: every one comes from the catalog,
and tools/test_fleetcore_hfmodels.py holds that.

What reaches outside the process: `status` asks the node's loopback servers what
they serve (`--offline` skips it); `resolve` reads the Hub's public API; `pull
--apply` runs the `hf` CLI. Everything else reads files.

    python3 -m fleetcore.hfmodels [status|json|check|plan|pull|verify|resolve|preset]
    python3 -m fleetcore.hfmodels [profile|specialization|load|eval|env]   (fleetcore.hfprofiles)
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import settings, yamlio

HUB = Path(__file__).resolve().parents[2]
SCHEMA = "fleet-hf-models/v1"
CATALOG = Path("_data") / "hf_models.yml"
REGISTRY = Path("_data") / "projects.yml"
HUB_API = "https://huggingface.co/api/models"

FITS = ("card", "split", "offload", "cpu")
MODEL_STATES = ("candidate", "serving", "retired")
REPO_STATES = ("aligned", "env", "change", "conflict", "optional")
RUNTIME_STATES = ("active", "planned")
RUNTIME_KINDS = ("server", "library", "batch")
FRAMEWORK_STATES = ("adopted", "candidate", "not-adopted")
# What a framework row holds: why it is not adopted, or where it runs and its role.
FRAMEWORK_KEYS = ("status", "where", "role", "why")
PLACEHOLDERS = ("ollama", "llama", "speaches", "hf_home")
# A fine-tune whose purpose is to remove a model's refusals is refused by name.
REFUSED_WORDS = re.compile(r"abliterat|uncensor|heretic", re.I)
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")

Fetch = Callable[[str], Any]


class CatalogError(Exception):
    """The catalog cannot be read, or a plan cannot be made from it."""


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #
def load(root: Path) -> dict:
    path = Path(root) / CATALOG
    try:
        doc = yamlio.load(path)
    except OSError as exc:
        raise CatalogError(f"{CATALOG} cannot be read ({exc})") from exc
    if not isinstance(doc, dict):
        raise CatalogError(f"{CATALOG} is not a mapping")
    return doc


def context(root: Path) -> dict:
    """What validate() checks the catalog against: the registry's repos, the hub's
    own name, and the local pins of `ai_models`."""
    root = Path(root)
    slugs: set[str] = set()
    try:
        for row in yamlio.load(root / REGISTRY) or []:
            slugs.add(str(row.get("slug") or row.get("name")))
    except OSError:
        pass
    # The settings of this root as the file says, with no overlay: a missing or
    # unreadable file leaves no hub and no pins, which `validate` reports.
    s = settings.load(path=root / settings.FILE)
    hub = str(s.get("hub.repo", "") or "").split("/")[-1] or None
    pins = set((s.get("ai_models.local", {}) or {}).keys())
    return {"repos": slugs | ({hub} if hub else set()), "hub": hub, "pins": pins}


def models(cat: dict) -> dict[str, dict]:
    return {str(k): (v or {}) for k, v in (cat.get("models") or {}).items()}


def model_bytes(model: dict) -> int:
    return sum(int(f.get("bytes") or 0) for f in model.get("files") or [])


def hf_home(cat: dict) -> Path:
    return Path(str((cat.get("store") or {}).get("hf_home") or "~/.cache/huggingface")).expanduser()


def snapshot_path(home: Path | str, repo: str, revision: str, path: str = "") -> Path:
    """Where the Hub's own cache keeps a file of a repo at a commit."""
    base = Path(home) / "hub" / ("models--" + repo.replace("/", "--")) / "snapshots" / revision
    return base / path if path else base


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate(cat: dict, ctx: dict | None = None) -> list[str]:
    """Every rule the catalog breaks, as one line each; empty when it is sound."""
    ctx = ctx or {"repos": set(), "hub": None, "pins": set()}
    out: list[str] = []
    if cat.get("schema") != SCHEMA:
        out.append(f"schema must be {SCHEMA} (got {cat.get('schema')!r})")
    store = cat.get("store") or {}
    for key in ("hf_home", "manifest", "free_floor_gb"):
        if store.get(key) in (None, ""):
            out.append(f"store.{key} is missing")
    gpu = cat.get("gpu") or {}
    budget = float(gpu.get("vram_gb") or 0) - float(gpu.get("headroom_gb") or 0)
    trust = cat.get("trust") or {}
    formats = set(trust.get("formats") or [])
    refuse = list(trust.get("refuse") or [])
    licences = set(trust.get("licenses") or [])
    publishers = set()
    for group in (trust.get("publishers") or {}).values():
        publishers |= set(group or [])
    runtimes = cat.get("runtimes") or {}
    for name, rt in runtimes.items():
        rt = rt or {}
        if rt.get("status") not in RUNTIME_STATES:
            out.append(f"runtimes.{name}: status must be one of {', '.join(RUNTIME_STATES)}")
        if rt.get("kind") not in RUNTIME_KINDS:
            out.append(f"runtimes.{name}: kind must be one of {', '.join(RUNTIME_KINDS)}")
        if rt.get("kind") == "server" and not (rt.get("endpoint") and rt.get("fleet_url")):
            out.append(f"runtimes.{name}: a server names its endpoint and its fleet_url")
        if rt.get("lists_by", "id") not in ("id", "repo"):
            out.append(f"runtimes.{name}: lists_by is id (the catalog's) or repo (the Hub's)")
    caps = set((cat.get("capabilities") or {}).keys())
    sets = set((cat.get("sets") or {}).keys())
    repos_ok = set(ctx.get("repos") or ())
    for mid, m in models(cat).items():
        where = f"models.{mid}"
        repo = str(m.get("repo") or "")
        if repo.count("/") != 1:
            out.append(f"{where}: repo must be <owner>/<name> (got {repo!r})")
            continue
        owner = repo.split("/")[0]
        if publishers and owner not in publishers:
            out.append(f"{where}: {owner} is not a trusted publisher (trust.publishers)")
        if REFUSED_WORDS.search(repo):
            out.append(f"{where}: {repo} is a fine-tune that removes refusals; the trust policy refuses it")
        if not HEX40.match(str(m.get("revision") or "")):
            out.append(f"{where}: revision must be a 40-hex commit, never a branch or tag")
        if m.get("capability") not in caps:
            out.append(f"{where}: capability {m.get('capability')!r} is not in capabilities")
        for extra in m.get("also") or []:
            if extra not in caps:
                out.append(f"{where}: also names {extra!r}, which is not a capability")
        lic = m.get("license")
        if licences and lic not in licences and not m.get("license_exception"):
            out.append(f"{where}: licence {lic!r} is not in trust.licenses and no license_exception says why")
        fmt = m.get("format")
        if formats and fmt not in formats:
            out.append(f"{where}: format {fmt!r} is not one the trust policy admits")
        rt_name = m.get("runtime")
        rt = runtimes.get(rt_name)
        if rt is None:
            out.append(f"{where}: runtime {rt_name!r} is not in runtimes")
        elif fmt not in (rt.get("formats") or []):
            out.append(f"{where}: {rt_name} does not serve {fmt}")
        if m.get("fit") not in FITS:
            out.append(f"{where}: fit must be one of {', '.join(FITS)}")
        vram = float(m.get("vram_gb") or 0)
        if m.get("fit") == "card" and budget and vram > budget:
            out.append(f"{where}: {vram} GB does not fit the card's {budget:g} GB; say split or offload")
        if m.get("status") not in MODEL_STATES:
            out.append(f"{where}: status must be one of {', '.join(MODEL_STATES)}")
        for s in m.get("sets") or []:
            if s not in sets:
                out.append(f"{where}: set {s!r} is not in sets")
        for c in m.get("consumers") or []:
            if repos_ok and c not in repos_ok:
                out.append(f"{where}: consumer {c!r} is not a registry repo or the hub")
        if m.get("harness") and (m["harness"].get("pin") not in ctx.get("pins", set())):
            out.append(f"{where}: harness.pin {m['harness'].get('pin')!r} is not in ai_models.local")
        files = m.get("files") or []
        if not files:
            out.append(f"{where}: no files")
        names = set()
        for f in files:
            path = str(f.get("path") or "")
            names.add(path)
            base = path.rsplit("/", 1)[-1]
            if any(fnmatch.fnmatch(base, pat) for pat in refuse):
                out.append(f"{where}: {path} is a pickle format the trust policy refuses")
            if not isinstance(f.get("bytes"), int) or f["bytes"] < 0:
                out.append(f"{where}: {path} needs its size in bytes")
            has_lfs, has_git = "sha256" in f, "git" in f
            if has_lfs == has_git:
                out.append(f"{where}: {path} needs exactly one digest, sha256 (an LFS file) or git (a small one)")
            elif has_lfs and not HEX64.match(str(f["sha256"])):
                out.append(f"{where}: {path} sha256 must be 64 hex")
            elif has_git and not HEX40.match(str(f["git"])):
                out.append(f"{where}: {path} git must be the 40-hex blob id")
        # speaches lists and loads a model from its card's metadata; without the
        # card it refuses the model ("does not contain a valid model card").
        if rt and rt.get("needs_card") and "README.md" not in names:
            out.append(f"{where}: {rt_name} reads the model card; pin README.md with the weights")
        preset = m.get("preset") or {}
        if preset and rt_name != "llama-server":
            out.append(f"{where}: preset is llama-server's; this model runs on {rt_name}")
        for key in ("mmproj", "model-draft"):
            if key in preset and str(preset[key]) not in names:
                out.append(f"{where}: preset {key} names {preset[key]!r}, which is not one of its files")
    for tag, row in (cat.get("ollama_library") or {}).items():
        row = row or {}
        if not str(row.get("digest") or "").startswith("sha256:") or not HEX64.match(str(row["digest"])[7:]):
            out.append(f"ollama_library.{tag}: digest must be sha256:<64 hex>")
        if row.get("pin") and row["pin"] not in ctx.get("pins", set()):
            out.append(f"ollama_library.{tag}: pin {row['pin']!r} is not in ai_models.local")
    for name, row in (cat.get("frameworks") or {}).items():
        row = row or {}
        if row.get("status") not in FRAMEWORK_STATES:
            out.append(f"frameworks.{name}: status must be one of {', '.join(FRAMEWORK_STATES)}")
        for key in sorted(set(row) - set(FRAMEWORK_KEYS), key=str):
            out.append(f"frameworks.{name}: unknown key {key!r}; known: {', '.join(FRAMEWORK_KEYS)}")
        need = "why" if row.get("status") == "not-adopted" else "role"
        if not row.get(need):
            out.append(f"frameworks.{name}: {row.get('status')} needs a {need}")
    # A key with no value is what an unquoted comma inside `{ … }` leaves behind:
    # the text after it becomes a key of its own, and the value before it is cut.
    for section in ("models", "frameworks", "runtimes"):
        for name, row in (cat.get(section) or {}).items():
            for key, value in (row or {}).items():
                if value is None:
                    out.append(f"{section}.{name}: {key!r} has no value (an unquoted comma in a flow mapping?)")
    return out


# --------------------------------------------------------------------------- #
# The node: disk and servers
# --------------------------------------------------------------------------- #
def file_digest(path: Path, kind: str) -> str:
    """`sha256` of the content, or `git`: the blob id Git gives the same bytes."""
    h = hashlib.sha256() if kind == "sha256" else hashlib.sha1()  # noqa: S324 - Git's blob id is SHA-1 by definition
    if kind == "git":
        h.update(b"blob %d\0" % path.stat().st_size)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def file_state(home: Path, repo: str, revision: str, f: dict, *, deep: bool = False) -> str:
    """ok, missing, size (the bytes differ) or digest (with deep: the content differs)."""
    p = snapshot_path(home, repo, revision, str(f["path"]))
    if not p.exists():
        return "missing"
    if p.stat().st_size != int(f.get("bytes") or 0):
        return "size"
    if deep:
        kind = "sha256" if "sha256" in f else "git"
        if file_digest(p, kind) != f[kind]:
            return "digest"
    return "ok"


def disk_state(cat: dict, mid: str, *, deep: bool = False) -> dict:
    m = models(cat)[mid]
    home = hf_home(cat)
    states = {str(f["path"]): file_state(home, m["repo"], m["revision"], f, deep=deep) for f in m.get("files") or []}
    have = sum(1 for s in states.values() if s == "ok")
    whole = "present" if have == len(states) else ("absent" if all(s == "missing" for s in states.values()) else "partial")
    return {"state": whole, "files": states}


def _http_json(url: str, timeout: float = 4.0) -> Any:
    req = urllib.request.Request(url, headers={"accept": "application/json", "user-agent": "fleet-hfmodels"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - loopback servers and the Hub's public API
        return json.loads(resp.read() or b"null")


def served(cat: dict, fetch: Fetch | None = None) -> dict:
    """Which models each server runtime answers with. Never raises: a server that
    does not answer is `answering: false`."""
    get = fetch or _http_json
    out = {}
    for name, rt in (cat.get("runtimes") or {}).items():
        rt = rt or {}
        if rt.get("kind") != "server":
            continue
        base = str(rt["endpoint"]).rstrip("/")
        row = {"answering": False, "models": {}, "status": rt.get("status")}
        try:
            if name == "ollama":
                for m in (get(base + "/api/tags") or {}).get("models") or []:
                    row["models"][m.get("name")] = "sha256:" + str(m.get("digest") or "")
            else:
                # llama.cpp's router lists every preset entry with its state
                # (loaded, unloaded, loading); speaches lists what it can load.
                for m in (get(base + "/v1/models") or {}).get("data") or []:
                    row["models"][m.get("id")] = (m.get("status") or {}).get("value") if isinstance(m.get("status"), dict) else None
            row["answering"] = True
        except (OSError, ValueError, urllib.error.URLError) as exc:
            row["error"] = str(exc)[:160]
        out[name] = row
    return out


def free_bytes(path: Path) -> int | None:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


# --------------------------------------------------------------------------- #
# The document
# --------------------------------------------------------------------------- #
def status_doc(root: Path, *, probe: bool = True, fetch: Fetch | None = None) -> dict:
    root = Path(root)
    cat = load(root)
    ctx = context(root)
    problems = validate(cat, ctx)
    findings = [{"level": "error", "rule": "catalog", "message": p} for p in problems]
    home = hf_home(cat)
    gpu = cat.get("gpu") or {}
    budget = float(gpu.get("vram_gb") or 0) - float(gpu.get("headroom_gb") or 0)
    servers = served(cat, fetch) if probe else {}
    ms = models(cat)
    resident = sum(float(m.get("vram_gb") or 0) for m in ms.values() if (m.get("preset") or {}).get("load-on-startup"))
    rows, by_set, on_disk = [], {}, 0
    for mid, m in ms.items():
        disk = disk_state(cat, mid) if home.exists() else {"state": "absent", "files": {}}
        size = model_bytes(m)
        if disk["state"] == "present":
            on_disk += size
        for s in m.get("sets") or []:
            by_set[s] = by_set.get(s, 0) + size
        srv = servers.get(m.get("runtime"))
        rt = (cat.get("runtimes") or {}).get(m.get("runtime")) or {}
        listed_as = m.get("repo") if rt.get("lists_by") == "repo" else mid
        # A server that reads the store lists a model it could not load when the
        # files are missing (the router lists every preset entry): served means
        # listed and, for such a server, on disk.
        is_served = None if not srv or not srv["answering"] else \
            (listed_as in srv["models"] and (not rt.get("mount") or disk["state"] == "present"))
        is_loaded = bool(is_served and srv["models"].get(listed_as) == "loaded")
        rows.append({"id": mid, "capability": m.get("capability"), "repo": m.get("repo"), "revision": m.get("revision"),
                     "runtime": m.get("runtime"), "sets": m.get("sets") or [], "status": m.get("status"),
                     "bytes": size, "disk": disk["state"], "served": is_served, "loaded": is_loaded, "fit": m.get("fit"),
                     "vram_gb": m.get("vram_gb"), "consumers": m.get("consumers") or [],
                     "harness": (m.get("harness") or {}).get("pin")})
        if disk["state"] == "partial":
            missing = [p for p, s in disk["files"].items() if s != "ok"]
            findings.append({"level": "warn", "rule": "partial", "message": f"{mid}: {len(missing)} file(s) missing or the wrong size ({missing[0]} …)"})
        vram = float(m.get("vram_gb") or 0)
        if m.get("runtime") == "llama-server" and not (m.get("preset") or {}).get("load-on-startup") and budget and vram + resident > budget:
            findings.append({"level": "note", "rule": "card-alone", "message": f"{mid} ({vram:g} GB) needs the card without the {resident:g} GB "
                                                                               f"the resident models hold: unload them first"})
    prefix = str(((cat.get("runtimes") or {}).get("ollama") or {}).get("import_prefix") or "fleet/")
    lib = cat.get("ollama_library") or {}
    ollama = servers.get("ollama") or {}
    for tag, digest in (ollama.get("models") or {}).items():
        row = lib.get(tag)
        if row is None and tag.startswith(prefix) and tag[len(prefix):].split(":")[0] in ms:
            continue  # a Hub GGUF a profile imported into Ollama (`dash hf load`)
        if row is None:
            findings.append({"level": "warn", "rule": "unknown-served", "message": f"Ollama serves {tag}, which is neither in "
                                                                                  f"ollama_library nor pulled from the Hub"})
        elif row.get("digest") != digest:
            findings.append({"level": "warn", "rule": "digest-drift", "message": f"Ollama serves {tag} as {digest[:19]}…, not the "
                                                                                f"catalog's {str(row.get('digest'))[:19]}…"})
    from . import hfprofiles  # the demand side reads this module; imported here, not at the top

    repos = hfprofiles.summary(root)
    free = free_bytes(home)
    return {
        "schema": SCHEMA, "node": cat.get("node"),
        "store": {"hf_home": str(home), "exists": home.exists(), "free_bytes": free,
                  "floor_bytes": int(float((cat.get("store") or {}).get("free_floor_gb") or 0) * 1e9)},
        "gpu": {"vram_gb": gpu.get("vram_gb"), "budget_gb": budget, "resident_gb": resident},
        "runtimes": {k: {"status": (v or {}).get("status"), "kind": (v or {}).get("kind"),
                         "answering": (servers.get(k) or {}).get("answering"),
                         "served": sorted((servers.get(k) or {}).get("models") or {})}
                     for k, v in (cat.get("runtimes") or {}).items()},
        "models": rows, "repos": repos, "findings": findings,
        "summary": {"models": len(rows), "bytes": sum(r["bytes"] for r in rows), "bytes_on_disk": on_disk,
                    "by_set": by_set, "present": sum(1 for r in rows if r["disk"] == "present"),
                    "repos": {s: sum(1 for r in repos if r["state"] == s) for s in REPO_STATES},
                    "errors": len(problems)},
    }


# --------------------------------------------------------------------------- #
# Plan, pull, verify, resolve
# --------------------------------------------------------------------------- #
def select(cat: dict, sets=(), ids=()) -> list[str]:
    ms = models(cat)
    unknown = [i for i in ids if i not in ms] + [s for s in sets if s not in (cat.get("sets") or {})]
    if unknown:
        raise CatalogError(f"not in the catalog: {', '.join(unknown)}")
    return [mid for mid, m in ms.items() if mid in ids or set(sets) & set(m.get("sets") or [])]


def plan(root: Path, *, sets=(), ids=(), free: int | None = None) -> dict:
    """What pulling these models fetches, what it leaves free, and the commands. Reads only."""
    cat = load(root)
    problems = validate(cat, context(root))
    chosen = select(cat, sets, ids)
    if not chosen:
        raise CatalogError("name a set (--set) or a model (--model)")
    home = hf_home(cat)
    store = cat.get("store") or {}
    cli = str(store.get("hf_cli") or "hf")
    ms = models(cat)
    fetch_rows, commands, bytes_needed = [], [], 0
    for mid in chosen:
        m = ms[mid]
        todo = [f for f in m.get("files") or [] if file_state(home, m["repo"], m["revision"], f) != "ok"]
        if not todo:
            continue
        for f in todo:
            fetch_rows.append({"model": mid, "repo": m["repo"], "revision": m["revision"], "path": f["path"], "bytes": int(f["bytes"])})
            bytes_needed += int(f["bytes"])
        paths = " ".join(_sh(str(f["path"])) for f in todo)
        commands.append(f"HF_HOME={_sh(str(home))} {_sh(cli)} download {m['repo']} {paths} --revision {m['revision']}")
    if any(ms[m].get("runtime") == "llama-server" for m in chosen):
        commands.append("tools/dash hf preset --write && install -D -m 644 infra/hf/llama-models.ini "
                        "~/.config/fleet/llama-models.ini && systemctl --user restart llama-server")
    free = free_bytes(home) if free is None else free
    floor = int(float(store.get("free_floor_gb") or 0) * 1e9)
    refused = None
    cli_ok = bool(shutil.which(cli)) or Path(cli).expanduser().is_file()
    if problems:
        refused = f"the catalog breaks {len(problems)} rule(s): {problems[0]}"
    elif free is not None and free - bytes_needed < floor:
        refused = f"it would leave {_gb(free - bytes_needed)} free, under the {_gb(floor)} floor"
    elif fetch_rows and not cli_ok:
        refused = f"the hf CLI is not at {cli} (infra/hf/README.md#the-hf-cli installs it)"
    return {"models": chosen, "cli": cli, "cli_ok": cli_ok, "fetch": fetch_rows, "bytes": bytes_needed, "free_bytes": free,
            "free_after": None if free is None else free - bytes_needed, "floor_bytes": floor,
            "commands": commands, "refused": refused, "hf_home": str(home), "manifest": store.get("manifest")}


def pull(root: Path, the_plan: dict, *, run: Callable = subprocess.run, today: str | None = None) -> dict:
    """Run a plan: download at the pinned revision, check every file's digest, and
    append one MANIFEST row per file that checks. Stops at the first failure."""
    if the_plan.get("refused"):
        raise CatalogError(f"refused: {the_plan['refused']}")
    cat = load(root)
    ms = models(cat)
    home = hf_home(cat)
    done, failed = [], []
    for cmd in the_plan["commands"]:
        if cmd.startswith("tools/dash hf preset"):
            continue
        proc = run(["sh", "-c", cmd], check=False)
        if getattr(proc, "returncode", 1) != 0:
            failed.append({"command": cmd, "returncode": getattr(proc, "returncode", None)})
            break
    rows = []
    for row in the_plan["fetch"]:
        m = ms[row["model"]]
        f = next(x for x in m["files"] if x["path"] == row["path"])
        state = file_state(home, m["repo"], m["revision"], f, deep=True)
        (done if state == "ok" else failed).append({**row, "state": state})
        if state == "ok":
            digest = f"sha256:{f['sha256']}" if "sha256" in f else f"git:{f['git']}"
            rows.append(f"| {row['model']} | https://huggingface.co/{m['repo']} | {m['revision']} | {row['path']} | {digest} "
                        f"| {today or dt.date.today().isoformat()} |")
    manifest = the_plan.get("manifest")
    if rows and manifest:
        with open(Path(manifest).expanduser(), "a", encoding="utf-8") as fh:
            fh.write("\n".join(rows) + "\n")
    refs = [mid for mid in the_plan["models"] if disk_state(cat, mid)["state"] == "present" and point_ref(home, ms[mid])]
    return {"ok": not failed, "done": done, "failed": failed, "manifest_rows": len(rows), "refs": refs}


def ref_path(home: Path | str, repo: str) -> Path:
    return Path(home) / "hub" / ("models--" + repo.replace("/", "--")) / "refs" / "main"


def point_ref(home: Path | str, m: dict) -> bool:
    """Point the cache's `refs/main` at the pinned revision, so a consumer that
    asks for the repo by name alone (speaches, a library's from_pretrained)
    resolves offline to the pin and to nothing else. True when it was changed."""
    p = ref_path(home, m["repo"])
    if p.exists() and p.read_text(encoding="utf-8").strip() == m["revision"]:
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(m["revision"], encoding="utf-8")
    return True


def verify(root: Path, *, ids=(), deep: bool = False) -> dict:
    cat = load(root)
    chosen = list(ids) or [mid for mid in models(cat)]
    rows = {mid: disk_state(cat, mid, deep=deep) for mid in select(cat, (), chosen)}
    home, ms = hf_home(cat), models(cat)
    for mid, r in rows.items():
        if r["state"] == "present":
            ref = ref_path(home, ms[mid]["repo"])
            r["ref"] = "ok" if ref.exists() and ref.read_text(encoding="utf-8").strip() == ms[mid]["revision"] else "unpinned"
    bad = {mid: r for mid, r in rows.items() if r["state"] == "partial" or r.get("ref") == "unpinned"
           or any(s in ("size", "digest") for s in r["files"].values())}
    return {"models": rows, "bad": sorted(bad), "deep": deep}


def resolve(root: Path, *, ids=(), fetch: Fetch | None = None) -> dict:
    """Each model's files as the Hub's API gives them at the pinned revision, and
    whether the repo's default branch has moved past it."""
    get = fetch or (lambda url: _http_json(url, timeout=30))
    cat = load(root)
    out = {}
    for mid in select(cat, (), list(ids) or list(models(cat))):
        m = models(cat)[mid]
        row: dict = {"drift": [], "newer": None}
        try:
            info = get(f"{HUB_API}/{m['repo']}/revision/{m['revision']}?blobs=true")
            head = get(f"{HUB_API}/{m['repo']}")
        except (OSError, ValueError, urllib.error.URLError) as exc:
            out[mid] = {"error": str(exc)[:160]}
            continue
        hub_files = {s["rfilename"]: s for s in info.get("siblings") or []}
        for f in m.get("files") or []:
            s = hub_files.get(f["path"])
            if s is None:
                row["drift"].append(f"{f['path']}: not in the repo at {m['revision'][:10]}")
                continue
            lfs = (s.get("lfs") or {}).get("sha256")
            want = f.get("sha256") or f.get("git")
            have = lfs if "sha256" in f else s.get("blobId")
            if int(s.get("size") or 0) != int(f.get("bytes") or 0) or want != have:
                row["drift"].append(f"{f['path']}: the Hub says {s.get('size')} bytes, {str(have)[:12]}…")
        if head.get("sha") and head["sha"] != m["revision"]:
            row["newer"] = head["sha"]
        out[mid] = row
    return out


# --------------------------------------------------------------------------- #
# Wiring
# --------------------------------------------------------------------------- #
def preset_text(cat: dict) -> str:
    """llama.cpp's router preset (`--models-preset`): one section per model the
    catalog serves there, its files at the pinned snapshot as the container sees them."""
    rt = (cat.get("runtimes") or {}).get("llama-server") or {}
    mount = str(rt.get("mount") or "/hf")
    lines = ["; GENERATED by `tools/dash hf preset --write` from _data/hf_models.yml — do not hand-edit.",
             "; llama.cpp's server in router mode (infra/hf/llama-server.container) reads it with --models-preset.",
             "version = 1", "", "[*]", "n-gpu-layers = 999", "flash-attn = on", "load-on-startup = false"]
    for mid, m in models(cat).items():
        if m.get("runtime") != "llama-server":
            continue
        files = [str(f["path"]) for f in m.get("files") or []]
        preset = dict(m.get("preset") or {})
        projector = preset.pop("mmproj", None)
        weights = [p for p in files if p != projector]
        first = sorted(weights)[0]
        snap = snapshot_path(mount, m["repo"], m["revision"])
        lines += ["", f"; {m['repo']}@{m['revision'][:12]} — {m.get('capability')}", f"[{mid}]", f"model = {snap / first}"]
        if projector:
            lines.append(f"mmproj = {snap / projector}")
        for k, v in preset.items():
            lines.append(f"{k} = {'true' if v is True else 'false' if v is False else v}")
    return "\n".join(lines) + "\n"


def _sh(s: str) -> str:
    return s if re.fullmatch(r"[A-Za-z0-9_./:@=+-]+", s) else "'" + s.replace("'", "'\\''") + "'"


def _gb(n: int | float | None) -> str:
    return "?" if n is None else f"{n / 1e9:,.1f} GB"


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #
def _table(rows: list[list], head: list[str]) -> str:
    cells = [head] + [[str(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(head))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in cells)


def status_text(doc: dict) -> str:
    mark = {True: "yes", False: "no", None: "-"}
    rows = [[r["id"], r["capability"], r["runtime"], ",".join(r["sets"]), _gb(r["bytes"]), r["fit"], r["disk"],
             "loaded" if r.get("loaded") else mark[r["served"]]]
            for r in doc["models"]]
    out = [_table(rows, ["MODEL", "CAPABILITY", "RUNTIME", "SETS", "SIZE", "FIT", "DISK", "SERVED"]), ""]
    rt = [[k, v["kind"], v["status"], mark.get(v["answering"], "-"), len(v["served"])] for k, v in doc["runtimes"].items()]
    out += [_table(rt, ["RUNTIME", "KIND", "STATUS", "ANSWERING", "MODELS"]), ""]
    sm, st = doc["summary"], doc["store"]
    out.append(f"{sm['present']} of {sm['models']} model(s) in the store ({_gb(sm['bytes_on_disk'])} of {_gb(sm['bytes'])}) · "
               f"{st['hf_home']} {'exists' if st['exists'] else 'does not exist'}, {_gb(st['free_bytes'])} free")
    out.append("sets: " + " · ".join(f"{k} {_gb(v)}" for k, v in sorted(sm["by_set"].items())))
    out.append("repos: " + " · ".join(f"{n} {k}" for k, n in sm["repos"].items() if n))
    for f in doc["findings"]:
        out.append(f"{f['level']:<5}  {f['rule']:<15}  {f['message']}")
    return "\n".join(out)


def plan_text(p: dict) -> str:
    out = [f"{len(p['models'])} model(s): {', '.join(p['models'])}",
           f"to fetch: {len(p['fetch'])} file(s), {_gb(p['bytes'])} · free {_gb(p['free_bytes'])} → {_gb(p['free_after'])} "
           f"(floor {_gb(p['floor_bytes'])})"]
    out += ["", *p["commands"]] if p["commands"] else ["", "nothing to fetch: every file is in the store"]
    out.append("")
    out.append(f"REFUSED: {p['refused']}" if p["refused"] else "dry run. `tools/dash hf pull … --apply` runs it (a deploy step, § 10.5).")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dash hf", description="The Hugging Face model plane on the node: the catalog, the store, "
                                                             "what is served, and what a pull would take.")
    ap.add_argument("--root", default=os.environ.get("FLEET_HOME") or str(HUB), help="the checkout whose catalog is read")
    sub = ap.add_subparsers(dest="cmd")
    st = sub.add_parser("status", help="each model on disk and served, each runtime, the repos, findings (the default)")
    st.add_argument("--offline", action="store_true", help="do not ask the node's servers")
    js = sub.add_parser("json", help="the document (fleet-hf-models/v1)")
    js.add_argument("--offline", action="store_true")
    sub.add_parser("check", help="validate the catalog; exit 1 on any broken rule")
    for name, helptext in (("plan", "what a pull would fetch, and the commands; reads only"),
                           ("pull", "run the plan: needs --apply (a deploy step on the node)")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--set", dest="sets", action="append", default=[], help="a set from the catalog (repeatable)")
        p.add_argument("--model", dest="ids", action="append", default=[], help="a model id (repeatable)")
        p.add_argument("--profile", help="the Hub models a repo's profile loads (_data/hf_profiles.yml)")
        p.add_argument("--candidates", action="store_true", help="with --profile: its candidates too")
        p.add_argument("--json", action="store_true")
        if name == "pull":
            p.add_argument("--apply", action="store_true", help="download for real; without it this is `plan`")
    v = sub.add_parser("verify", help="the store held to the catalog: sizes, and digests with --deep")
    v.add_argument("--model", dest="ids", action="append", default=[])
    v.add_argument("--deep", action="store_true", help="hash every file (minutes per 10 GB on the archive disk)")
    r = sub.add_parser("resolve", help="the catalog held to the Hub's API at each revision (network)")
    r.add_argument("--model", dest="ids", action="append", default=[])
    e = sub.add_parser("env", help="the variables a repo sets to use the plane, from its profile")
    e.add_argument("repo")
    e.add_argument("--from", dest="where", choices=("host", "fleet", "fleet-net"), default="host",
                   help="host: a process on the node; fleet: a container on the core's `fleet` network; "
                        "fleet-net: a project's container")
    pf = sub.add_parser("profile", help="a repo's models per role, on disk, served and scored (no repo: every profile)")
    pf.add_argument("repo", nargs="?")
    pf.add_argument("--json", action="store_true")
    pf.add_argument("--offline", action="store_true", help="do not ask the node's servers")
    sp = sub.add_parser("specialization", help="a domain's roles, candidates, benchmarks and the models considered")
    sp.add_argument("name")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--offline", action="store_true")
    ld = sub.add_parser("load", help="put a repo's models where it reaches them: import into Ollama, load on the servers")
    ld.add_argument("repo")
    ld.add_argument("--role", dest="roles", action="append", default=[], help="one role (repeatable)")
    ld.add_argument("--candidates", action="store_true", help="its candidates too")
    ld.add_argument("--apply", action="store_true", help="import and load for real (a deploy step on the node)")
    ld.add_argument("--json", action="store_true")
    ev = sub.add_parser("eval", help="measure a role's models on its benchmarks: the commands, --run runs them")
    ev.add_argument("target", help="a profile (a repo) or a specialization")
    ev.add_argument("--role", required=True)
    ev.add_argument("--model", dest="models", action="append", default=[], help="a model (repeatable); default: the role's")
    ev.add_argument("--benchmark", dest="benchmarks", action="append", default=[], help="a benchmark (repeatable)")
    ev.add_argument("--limit", type=int, help="items a task (a sample); default: the benchmark's own limit")
    ev.add_argument("--full", action="store_true", help="every item of every task")
    ev.add_argument("--run", action="store_true", help="run each command on the node and read the scores")
    ev.add_argument("--record", action="store_true", help="with --run: append the scores to _data/hf_eval_runs.yml")
    ev.add_argument("--json", action="store_true")
    pr = sub.add_parser("preset", help="llama.cpp's router preset for the models it serves")
    pr.add_argument("--write", action="store_true", help="write it to the runtime's preset file")
    pr.add_argument("--check", action="store_true", help="exit 1 when the committed preset differs")
    a = ap.parse_args(argv)
    root = Path(a.root).expanduser()
    from . import hfprofiles  # the demand side: profiles, specializations, benchmarks

    try:
        if a.cmd in (None, "status", "json"):
            doc = status_doc(root, probe=not getattr(a, "offline", False))
            print(json.dumps(doc, indent=2) if a.cmd == "json" else status_text(doc))
            return 0
        if a.cmd == "check":
            cat, ctx = load(root), context(root)
            prof = hfprofiles.load(root)
            problems = validate(cat, ctx) + hfprofiles.validate(prof, cat, ctx) + \
                hfprofiles.validate_runs(hfprofiles.load_runs(root), prof, cat)
            print("\n".join(problems) if problems else f"{CATALOG}, {hfprofiles.PROFILES} and {hfprofiles.RUNS}: sound")
            return 1 if problems else 0
        if a.cmd in ("plan", "pull"):
            ids = list(a.ids) + (hfprofiles.hub_ids(root, a.profile, candidates=a.candidates) if a.profile else [])
            p = plan(root, sets=a.sets, ids=ids)
            if a.cmd == "pull" and a.apply:
                result = pull(root, p)
                print(json.dumps(result, indent=2) if a.json else
                      f"{'ok' if result['ok'] else 'FAILED'}: {len(result['done'])} file(s) checked, "
                      f"{result['manifest_rows']} MANIFEST row(s), {len(result['refs'])} ref(s) pointed at the pin; "
                      f"failed: {result['failed'] or 'none'}")
                return 0 if result["ok"] else 1
            print(json.dumps(p, indent=2) if a.json else plan_text(p))
            return 1 if p["refused"] else 0
        if a.cmd == "verify":
            res = verify(root, ids=a.ids, deep=a.deep)
            for mid, row in res["models"].items():
                bad = {k: s for k, s in row["files"].items() if s != "ok"}
                print(f"{row['state']:<8} {mid}" + (f"  ({len(bad)} file(s): {', '.join(sorted(set(bad.values())))})" if bad else "")
                      + ("  (refs/main does not name the pin: `dash hf pull` points it)" if row.get("ref") == "unpinned" else ""))
            return 1 if res["bad"] else 0
        if a.cmd == "resolve":
            res = resolve(root, ids=a.ids)
            for mid, row in res.items():
                if "error" in row:
                    print(f"error    {mid}: {row['error']}")
                    continue
                print(f"{'drift' if row['drift'] else 'pinned':<8} {mid}" + (f"  (newer upstream: {row['newer'][:12]})" if row["newer"] else ""))
                for d in row["drift"]:
                    print(f"         {d}")
            return 1 if any(r.get("drift") or "error" in r for r in res.values()) else 0
        if a.cmd == "env":
            for k, val in hfprofiles.env(root, a.repo, where=a.where).items():
                print(f"{k}={val}")
            return 0
        if a.cmd == "profile":
            if not a.repo:
                print(json.dumps(hfprofiles.summary(root), indent=2) if a.json else hfprofiles.list_text(root))
                return 0
            doc = hfprofiles.profile_doc(root, a.repo, probe=not a.offline)
            print(json.dumps(doc, indent=2) if a.json else hfprofiles.profile_text(doc))
            return 0
        if a.cmd == "specialization":
            doc = hfprofiles.specialization_doc(root, a.name, probe=not a.offline)
            print(json.dumps(doc, indent=2) if a.json else hfprofiles.specialization_text(doc))
            return 0
        if a.cmd == "load":
            lp = hfprofiles.load_plan(root, a.repo, roles=a.roles, candidates=a.candidates)
            done = hfprofiles.load_apply(root, lp) if a.apply else None
            print(json.dumps({"plan": lp, "done": done}, indent=2) if a.json else hfprofiles.load_text(lp, done))
            return 1 if done is not None and not all(d["ok"] for d in done) else 0
        if a.cmd == "eval":
            if a.record and not a.run:
                raise CatalogError("--record keeps the scores of a run: add --run")
            ep = hfprofiles.eval_plan(root, a.target, a.role, models=a.models, benchmarks=a.benchmarks,
                                      limit=a.limit, full=a.full)
            results = hfprofiles.eval_run(root, ep) if a.run else None
            kept = hfprofiles.record(root, hfprofiles.run_rows(results, load(root))) if a.record and results else 0
            print(json.dumps({"plan": ep, "results": results, "recorded": kept}, indent=2) if a.json else
                  hfprofiles.eval_text(ep, results) + (f"\n\nrecorded {kept} run(s) in {hfprofiles.RUNS}" if a.record else ""))
            return 1 if results is not None and any(r.get("ok") is False for r in results) else 0
        if a.cmd == "preset":
            cat = load(root)
            text = preset_text(cat)
            target = root / str(((cat.get("runtimes") or {}).get("llama-server") or {}).get("preset") or "infra/hf/llama-models.ini")
            if a.write:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
                print(f"wrote {target.relative_to(root)}")
                return 0
            if a.check:
                same = target.exists() and target.read_text(encoding="utf-8") == text
                print(f"{target.relative_to(root)}: {'current' if same else 'STALE — tools/dash hf preset --write'}")
                return 0 if same else 1
            print(text, end="")
            return 0
    # Run as `python -m fleetcore.hfmodels`, this module is __main__ and hfprofiles
    # imports a second copy, so its errors derive from that copy's CatalogError.
    except (CatalogError, hfprofiles.hfmodels.CatalogError) as exc:
        print(f"dash hf: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
