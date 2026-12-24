"""The Hugging Face model plane as the hub's surfaces read it (ADR 0033 phase H5).

The plane is its own repository, bamr87/model-plane, checked out as the projects/model-plane submodule
(docs/HUGGINGFACE.md). This module never imports it: it runs the plane's own command, `bin/model-plane`,
with FLEET_HOME set to the hub, and composes what it prints into one document for the console's
GET /api/model-plane, the console MCP layer's `model_plane` tool and its offline twin in mcp_server.

  document(root, probe)    fleet-model-plane-view/v1: the plane's status document (`model-plane json`:
                           store, card, runtimes, models, repos, findings, summary), the account and its
                           collections (`model-plane account collections --json`, plus each collection's
                           slug from the plane's account/collections.yml), the models a runtime advertises
                           but cannot load, and where it was read from. Never raises: a plane that is not
                           checked out, or whose command fails, is `available: false` with the reason.
  profile(root, repo)      one repo's profile (`model-plane profile <repo> --json`): its roles, each
                           candidate's state and its latest scores. Raises NoProfile, PlaneUnavailable or
                           PlaneError.
  compact(doc)             the document without the collections' items, for an agent's context.

Reading is free: `probe=False` adds `--offline`, so the plane does not ask the node's loopback servers.
Nothing here downloads, loads, evaluates or writes; those stay the plane's own deploy steps.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

HUB = Path(__file__).resolve().parents[2]
SCHEMA = "fleet-model-plane-view/v1"
PLANE = Path("projects") / "model-plane"
BIN = PLANE / "bin" / "model-plane"
COLLECTIONS = PLANE / "account" / "collections.yml"
REPO_URL = "https://github.com/bamr87/model-plane"          # the registry's repo_url for model-plane
HUB_COLLECTION = "https://huggingface.co/collections/{slug}"
REPO_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")  # a registry name; the plane is run without a shell
TIMEOUT = 60       # seconds; `json` asks three loopback servers, each with its own short timeout
REASON_MAX = 300   # characters of the plane's own message kept in a reason


class PlaneUnavailable(Exception):
    """The plane is not checked out here, or its command cannot start."""


class PlaneError(Exception):
    """The plane's command ran and refused, or printed something that is not its document."""


class NoProfile(PlaneError):
    """The plane has no profile for that repo."""


def checkout(root: Path = HUB) -> str | None:
    """Why the plane cannot be run from `root`, or None when it can."""
    cmd = Path(root) / BIN
    if not cmd.is_file():
        return f"{PLANE} is not checked out here: git submodule update --init {PLANE}"
    if not os.access(cmd, os.X_OK):
        return f"{BIN} is not executable in this checkout"
    return None


def _first_line(text: str) -> str:
    line = next((x.strip() for x in (text or "").splitlines() if x.strip()), "")
    return line[:REASON_MAX]


def run(root: Path, args: list[str]) -> object:
    """Run `bin/model-plane <args>` with FLEET_HOME set to `root`, and parse what it prints as JSON."""
    root = Path(root)
    reason = checkout(root)
    if reason:
        raise PlaneUnavailable(reason)
    env = {**os.environ, "FLEET_HOME": str(root)}
    try:
        r = subprocess.run([str(root / BIN), *args], capture_output=True, text=True, cwd=root, env=env,
                           timeout=TIMEOUT, check=False)
    except subprocess.TimeoutExpired as exc:
        raise PlaneError(f"`model-plane {' '.join(args)}` did not answer within {TIMEOUT} s") from exc
    except OSError as exc:
        raise PlaneUnavailable(f"`model-plane` could not start: {exc.strerror or exc}") from exc
    if r.returncode != 0:
        said = _first_line(r.stderr) or _first_line(r.stdout) or f"exit {r.returncode}"
        cls = NoProfile if "has no profile" in said else PlaneError
        raise cls(said)
    try:
        return json.loads(r.stdout)
    except ValueError as exc:
        raise PlaneError(f"`model-plane {' '.join(args)}` did not print a JSON document") from exc


def commit(root: Path = HUB) -> str | None:
    """The plane checkout's commit, short, or None when git cannot say."""
    try:
        r = subprocess.run(["git", "-C", str(Path(root) / PLANE), "rev-parse", "--short=12", "HEAD"],
                           capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def slugs(root: Path = HUB) -> dict[str, str]:
    """Each specialization's collection slug on the Hub, from the plane's account/collections.yml
    (written only by `model-plane account collections --apply`); {} when it has none yet."""
    path = Path(root) / COLLECTIONS
    if not path.is_file():
        return {}
    import yaml  # PyYAML: only when the file is there
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    got = doc.get("collections") if isinstance(doc, dict) else None
    return {str(k): str(v) for k, v in (got or {}).items() if v} if isinstance(got, dict) else {}


def unloadable(status: dict) -> list[dict]:
    """Models a runtime advertises that are not whole in the store: a client that picks one from the
    runtime's own list fails to load it. Only runtimes that name models by their catalog id count."""
    out = []
    models = [m for m in status.get("models") or [] if isinstance(m, dict)]
    for name, rt in (status.get("runtimes") or {}).items():
        served = set((rt or {}).get("served") or [])
        for m in models:
            if m.get("runtime") == name and m.get("id") in served and m.get("disk") != "present":
                out.append({"runtime": name, "model": m.get("id"), "disk": m.get("disk"),
                            "bytes": m.get("bytes")})
    return out


def _collections(plan: dict, known: dict[str, str]) -> list[dict]:
    rows = []
    for c in plan.get("collections") or []:
        if not isinstance(c, dict):
            continue
        slug = known.get(str(c.get("specialization")))
        items = [i for i in c.get("items") or [] if isinstance(i, dict)]
        rows.append({"specialization": c.get("specialization"), "title": c.get("title"),
                     "description": c.get("description"), "private": c.get("private"), "slug": slug,
                     "url": HUB_COLLECTION.format(slug=slug) if slug else None, "count": len(items),
                     "items": items})
    return rows


def document(root: Path = HUB, *, probe: bool = True) -> dict:
    """The page's document, fleet-model-plane-view/v1. Never raises."""
    root = Path(root)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    source = {"repo": REPO_URL, "path": str(PLANE), "commit": None, "probed": probe}
    base = {"schema": SCHEMA, "read_at": now, "source": source}
    try:
        status = run(root, ["json"] if probe else ["json", "--offline"])
    except (PlaneUnavailable, PlaneError) as exc:
        return {**base, "available": False, "reason": str(exc)}
    source["commit"] = commit(root)
    if not isinstance(status, dict):
        return {**base, "available": False, "reason": "`model-plane json` printed something that is not its document"}
    account: dict = {"user": None, "collections": [], "reason": None}
    try:
        plan = run(root, ["account", "collections", "--json"])
        if isinstance(plan, dict):
            account.update(user=plan.get("user"), collections=_collections(plan, slugs(root)))
    except (PlaneUnavailable, PlaneError) as exc:
        account["reason"] = str(exc)
    return {**base, "available": True, "plane": status, "account": account, "unloadable": unloadable(status)}


def profile(root: Path, repo: str, *, probe: bool = True) -> dict:
    """One repo's profile from the plane. ValueError for a name that is not a registry name."""
    if not REPO_RX.match(repo or ""):
        raise ValueError(f"not a repo name: {repo!r}")
    doc = run(Path(root), ["profile", repo, "--json"] if probe else ["profile", repo, "--json", "--offline"])
    if not isinstance(doc, dict):
        raise PlaneError("`model-plane profile` printed something that is not a profile")
    return doc


def compact(doc: dict) -> dict:
    """`doc` with each collection's items dropped (their count stays): an agent's view."""
    if not doc.get("available"):
        return doc
    account = dict(doc.get("account") or {})
    account["collections"] = [{k: v for k, v in c.items() if k != "items"} for c in account.get("collections") or []]
    return {**doc, "account": account}
