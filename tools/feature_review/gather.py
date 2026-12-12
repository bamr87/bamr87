"""Gather: what every repository says it does, read from git at the tip of its branch.

Each repository is read at `origin/<branch>` as of its last fetch (the rule
uplift follows), falling back to HEAD: a session's uncommitted edits or a
feature branch someone left checked out never become findings. Everything is
local git and files: no network, no model, no write.

  load_targets(hub, projects, fleet)   the hub and every registry repo with a checkout
  read_repo(target, cfg)               one repo: features, PRD requirements, README summary,
                                       declared dependencies, its tree, a fingerprint
  read_radar(hub)                      the open-source radar's matches per project (_data/stars.json)
  read_roadmap(hub)                    the roadmap's titles per project, numbered and pending

Docs: docs/FEATURE-REVIEW.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import hub_owners

REQ_RX = re.compile(r"^\s*(?:[-*]|\d+\.)\s+\**(N?FR\d+)\**\s*[:.—–-]\s*(.+?)\s*$", re.M)
REQ_ID_RX = re.compile(r"\bN?FR\d+\b")
CATALOG_RX = re.compile(r"<!--\s*features:start.*?-->(.*?)<!--\s*features:end", re.S)
CATALOG_ID_RX = re.compile(r"\[([A-Z][A-Z0-9-]*-\d+)\]")
GOALS_RX = re.compile(r"^#{2,3}\s*(?:\d+(?:\.\d+)*\.?\s*)?(goals?|missions?|overview|problem)\b.*$", re.I | re.M)
MANIFESTS = ("package.json", "requirements.txt", "requirements-dev.txt", "pyproject.toml", "Gemfile", "go.mod",
             "Cargo.toml")


@dataclass
class Target:
    name: str
    nwo: str
    path: Path
    branch: str
    status: str = "active"
    category: str = ""
    description: str = ""
    hub: bool = False


@dataclass
class RepoFacts:
    name: str
    nwo: str
    ref: str = ""
    sha: str = ""
    features_file: str | None = None
    features: list[dict] = field(default_factory=list)
    prd_file: str | None = None
    requirements: dict[str, str] = field(default_factory=dict)
    catalog_ids: list[str] | None = None
    goals: str = ""
    readme: str = ""
    deps: list[str] = field(default_factory=list)
    tree: set[str] = field(default_factory=set)
    fingerprint: str = ""
    error: str | None = None

    def brief(self) -> dict:
        return {"name": self.name, "nwo": self.nwo, "ref": self.ref, "sha": self.sha[:12],
                "features_file": self.features_file, "features": len(self.features), "prd_file": self.prd_file,
                "requirements": len(self.requirements), "deps": len(self.deps), "fingerprint": self.fingerprint,
                "error": self.error}


def _git(repo: Path, *args: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return proc.returncode, proc.stdout


def main_checkout(hub: Path) -> Path:
    """The checkout that owns the submodules: a linked worktree's own `projects/` is empty."""
    rc, out = _git(hub, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(out.strip()).parent if rc == 0 and out.strip() else hub


def default_projects_dir(hub: Path) -> Path:
    env = os.environ.get("FEATURE_REVIEW_PROJECTS") or os.environ.get("UPLIFT_PROJECTS")
    if env:
        return Path(env).expanduser()
    here = hub / "projects"
    if here.is_dir() and any((p / ".git").exists() for p in here.iterdir()):
        return here
    return main_checkout(hub) / "projects"


def _nwo(url: str) -> str | None:
    m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", str(url or ""))
    return f"{m.group(1)}/{m.group(2)}" if m else None


def load_registry(hub: Path) -> list[dict]:
    try:
        data = yaml.safe_load((hub / "_data" / "projects.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return []
    rows = data if isinstance(data, list) else (data or {}).get("projects") if isinstance(data, dict) else []
    return [r for r in rows or [] if isinstance(r, dict) and r.get("name")]


def load_targets(hub: Path, projects: Path, fleet: dict, cfg: dict, only: list[str] | None = None) -> tuple[list[Target], list[dict]]:
    """→ (targets, skipped). The hub first, then every owned, eligible registry repo with a checkout."""
    owners = {o.lower() for o in hub_owners(fleet)}
    statuses = {str(s) for s in cfg.get("statuses") or []}
    hub_nwo = str(((fleet.get("hub") or {}) if isinstance(fleet, dict) else {}).get("repo") or "bamr87/bamr87")
    targets = [Target(name="bamr87", nwo=hub_nwo, path=main_checkout(hub), branch="main", hub=True,
                      category="dash", description="The fleet's control plane")]
    skipped: list[dict] = []
    for row in load_registry(hub):
        name = str(row["name"])
        nwo = _nwo(row.get("repo_url") or "")
        status = str(row.get("status") or "active")
        if not nwo or nwo.split("/")[0].lower() not in owners:
            skipped.append({"repo": name, "reason": "not owned by a fleet owner"})
            continue
        if status not in statuses:
            skipped.append({"repo": name, "reason": f"status {status}"})
            continue
        rel = str(row.get("submodule_path") or f"projects/{name}")
        path = projects / Path(rel).name if rel.startswith("projects/") else projects.parent / rel
        if not (path / ".git").exists():   # the relative path only: this file is public, the home folder is not
            skipped.append({"repo": name, "reason": f"no checkout at {rel}"})
            continue
        targets.append(Target(name=name, nwo=nwo, path=path, branch=str(row.get("branch") or "main"), status=status,
                              category=str(row.get("category") or ""), description=str(row.get("description") or "")))
    if only:
        want = {o.lower() for o in only}
        targets = [t for t in targets if t.name.lower() in want or t.nwo.lower() in want]
    return targets, skipped


def _ref(repo: Path, branch: str) -> tuple[str, str]:
    for ref in (f"origin/{branch}", "HEAD"):
        rc, out = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if rc == 0 and out.strip():
            return ref, out.strip()
    return "", ""


def _show(repo: Path, ref: str, rel: str) -> str | None:
    rc, out = _git(repo, "show", f"{ref}:{rel}")
    return out if rc == 0 else None


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def readme_summary(text: str, n: int = 600) -> str:
    """The README's first prose paragraph: no heading, badge, HTML, table or front matter."""
    body = re.sub(r"^---\n.*?\n---\n", "", text or "", flags=re.S)
    for para in re.split(r"\n\s*\n", body):
        p = para.strip()
        if not p or p.startswith(("#", "<", "|", "[![", "!", "```", "---", ">")):
            continue
        return _clip(re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", p), n)
    return ""


def prd_requirements(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in REQ_RX.finditer(text or ""):
        out.setdefault(m.group(1), _clip(m.group(2), 300))
    return out


def prd_goals(text: str, n: int = 900) -> str:
    """The PRD's overview, goals and missions sections, clipped: what a new feature must serve."""
    out: list[str] = []
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if GOALS_RX.match(line):
            chunk = []
            for nxt in lines[i + 1:]:
                if re.match(r"^#{1,3}\s", nxt):
                    break
                chunk.append(nxt)
            out.append(" ".join(chunk))
    return _clip(" ".join(out), n)


def catalog_ids(text: str) -> list[str] | None:
    m = CATALOG_RX.search(text or "")
    return sorted(set(CATALOG_ID_RX.findall(m.group(1)))) if m else None


def dependencies(files: dict[str, str]) -> list[str]:
    """Declared package names from the manifests at the repo root, as `<ecosystem>:<name>` (js, py, rb, go, rs),
    lower-case, best effort: two libraries compete only inside one ecosystem."""
    names: set[tuple[str, str]] = set()
    pkg = files.get("package.json")
    if pkg:
        try:
            data = json.loads(pkg)
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                names.update(("js", n) for n in (data.get(key) or {}).keys())
        except (ValueError, AttributeError):
            pass
    for key in ("requirements.txt", "requirements-dev.txt"):
        for line in (files.get(key) or "").splitlines():
            m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line)
            if m and not line.strip().startswith(("#", "-")):
                names.add(("py", m.group(1)))
    py = files.get("pyproject.toml") or ""
    for block in re.findall(r"dependencies\s*=\s*\[(.*?)\]", py, re.S):
        names.update(("py", n) for n in re.findall(r"[\"']\s*([A-Za-z0-9][A-Za-z0-9._-]*)", block))
    names.update(("rb", n) for n in re.findall(r"^\s*gem\s+[\"']([^\"']+)[\"']", files.get("Gemfile") or "", re.M))
    gomod = files.get("go.mod") or ""
    names.update(("go", m.split("/")[-1])
                 for m in re.findall(r"^\s*(?:require\s+)?([a-z0-9.-]+\.[a-z]+/[^\s]+)\s+v", gomod, re.M))
    cargo = files.get("Cargo.toml") or ""
    m = re.search(r"^\[dependencies\](.*?)(?:^\[|\Z)", cargo, re.S | re.M)
    if m:
        names.update(("rs", n) for n in re.findall(r"^\s*([A-Za-z0-9_-]+)\s*=", m.group(1), re.M))
    return sorted({f"{eco}:{n.strip().lower()}" for eco, n in names if n.strip()})


def _feature_rows(text: str | None) -> tuple[list[dict], str | None]:
    if text is None:
        return [], None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return [], f"the feature index does not parse: {str(exc).splitlines()[0]}"
    rows = data.get("features") if isinstance(data, dict) else data if isinstance(data, list) else None
    if not isinstance(rows, list):
        return [], "the feature index has no `features:` list"
    out = []
    for r in rows:
        if isinstance(r, dict) and r.get("id"):
            out.append(r)
    return out, None


def read_repo(t: Target, cfg: dict) -> RepoFacts:
    facts = RepoFacts(name=t.name, nwo=t.nwo)
    ref, sha = _ref(t.path, t.branch)
    if not ref:
        facts.error = "no commit to read (no origin/<branch>, no HEAD)"
        return facts
    facts.ref, facts.sha = ref, sha
    rc, out = _git(t.path, "ls-tree", "-r", "--name-only", ref)
    facts.tree = set(out.splitlines()) if rc == 0 else set()
    files: dict[str, str] = {}
    for rel in cfg["files"]["features"]:
        if rel in facts.tree:
            text = _show(t.path, ref, rel)
            facts.features, facts.error = _feature_rows(text)
            facts.features_file = rel
            files["features"] = text or ""
            break
    for rel in cfg["files"]["prd"]:
        if rel in facts.tree:
            text = _show(t.path, ref, rel) or ""
            facts.prd_file = rel
            facts.requirements = prd_requirements(text)
            facts.catalog_ids = catalog_ids(text)
            facts.goals = prd_goals(text)
            files["prd"] = text
            break
    for rel in cfg["files"]["readme"]:
        if rel in facts.tree:
            text = _show(t.path, ref, rel) or ""
            facts.readme = readme_summary(text)
            files["readme"] = text
            break
    manifests = {m: _show(t.path, ref, m) or "" for m in MANIFESTS if m in facts.tree}
    facts.deps = dependencies(manifests)
    h = hashlib.sha256()
    for key in ("features", "prd", "readme"):
        h.update(key.encode() + b"\0" + (files.get(key) or "").encode() + b"\0")
    h.update("\n".join(facts.deps).encode())
    facts.fingerprint = h.hexdigest()[:16]
    return facts


def read_radar(hub: Path) -> dict[str, dict]:
    """project → {terms, libraries: [{nwo, description, topics, stars, health, verdict, idea, starred}]} from the
    committed radar. Suspect repos and the fleet's own never appear: the radar already leaves them out of matches."""
    try:
        doc = json.loads((hub / "_data" / "stars.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    repos = doc.get("repos") if isinstance(doc.get("repos"), dict) else {}
    ai_reviews = ((doc.get("ai") or {}).get("reviews") or {}) if isinstance(doc.get("ai"), dict) else {}
    out: dict[str, dict] = {}
    for f in doc.get("fleet") or []:
        if not isinstance(f, dict) or not f.get("project"):
            continue
        libs = []
        for src in ("starred", "discovered"):
            for nwo in f.get(src) or []:
                r = repos.get(nwo) or {}
                if r.get("suspect") or r.get("archived"):
                    continue
                ai = r.get("ai") or ai_reviews.get(nwo) or {}
                libs.append({"nwo": nwo, "description": _clip(r.get("description") or "", 220),
                             "topics": list(r.get("topics") or [])[:12], "stars": r.get("stars"),
                             "health": r.get("health"), "starred": src == "starred",
                             "verdict": ai.get("verdict"), "idea": _clip(((ai.get("ideas") or [""])[0]) or "", 140)})
        out[str(f["project"])] = {"terms": list(f.get("terms") or []), "libraries": libs}
    return out


def read_roadmap(hub: Path) -> dict[str, list[str]]:
    """project → the titles the roadmap already holds for it (numbered and pending), lower-case."""
    out: dict[str, list[str]] = {}

    def add(row: Any) -> None:
        if isinstance(row, dict) and row.get("title"):
            out.setdefault(str(row.get("project") or "bamr87"), []).append(str(row["title"]))
    try:
        rows = yaml.safe_load((hub / "_data" / "roadmap.yml").read_text(encoding="utf-8")) or []
    except (OSError, yaml.YAMLError):
        rows = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("status") not in ("shipped", "declined"):
            add(row)
    for frag in sorted((hub / "_data" / "roadmap.d").glob("*.yml")):
        try:
            add(yaml.safe_load(frag.read_text(encoding="utf-8")))
        except (OSError, yaml.YAMLError):
            continue
    return out
