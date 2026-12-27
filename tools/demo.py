#!/usr/bin/env python3
"""
File: tools/demo.py
Description: THE DEMO of a repo (constitution § 39, docs/DEMO.md): one manifest
             that tells the repo's story, run end to end in a sandbox, and what
             that run left behind.

             demo/demo.yml   the story: the foundations (the architecture) and
                             the chapters, each scene a command, a scenario
                             walked in a browser, or a test. Written by hand.
             demo.json       the record: what every scene printed and showed, at
                             which commit, in which sandbox. Written by `run`.
             README.md       the tour: the record as a document. Generated.
             demo spans      any other document quotes a scene between two
                             comments, and the text between them is generated.

             Everything is in the demo. A feature the index calls implemented
             that no scene shows is walked and tested by its own scenarios and
             tests; one that has neither, and a foundation no scene shows, fails
             `check`. There is no waiver.

             The room it runs in is tools/demo_sandbox.py.
Author: bamr87
Created: 2026-12-26
Usage:
  python3 tools/demo.py check  [REPO] [--json]       the manifest, its coverage, the record and what was generated from it
  python3 tools/demo.py plan   [REPO] [--json]       what a run would do
  python3 tools/demo.py run    [REPO] [--only IDS] [--worktree] [--write] [--out DIR] [--jobs N]
                                                     record in a container; --write updates the repo's record and documents
  python3 tools/demo.py render [REPO] [--write]      regenerate the documents from the record (default: say what is stale)
  python3 tools/demo.py init   [REPO] [--write]      a first manifest, read from what the repo already says about itself
Exit: 0 good · 1 a gap, a stale file or a failed scene · 2 it could not run
Dependencies: PyYAML, and a container engine for `run`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

import demo_sandbox
import features_index

HUB = Path(__file__).resolve().parent.parent
KIT = HUB / "templates" / "demo"
MANIFESTS = ("demo/demo.yml", "docs/demo/demo.yml")     # the fleet's place, then the hub's (its root holds no module folders)
SCHEMA, RECORD_SCHEMA = "demo/v1", "demo-run/v1"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
STEP_KINDS = ("run", "scenario", "test")
STALE_DAYS = 90
LEVELS = {"seen": "seen in the browser", "run": "run in the terminal", "tested": "its tests ran"}
SPAN_OPEN = re.compile(r"^<!-- demo:(scene|foundations|summary)(?: ([a-z0-9-]+))? -->$")
SPAN_CLOSE = "<!-- /demo -->"
FENCE = re.compile(r"^(`{3,}|~{3,})")
# A recording is published. The sandbox holds no credential, so a match means something is wrong: refuse, never mask.
SECRET = re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}|\bsk-(?:ant|proj)-[A-Za-z0-9_-]{20,}"
                    r"|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")


class DemoError(ValueError):
    """The demo cannot be read, run or written (one-line message)."""


def as_list(v) -> list:
    return [] if v is None else list(v) if isinstance(v, (list, tuple)) else [v]


# --------------------------------------------------------------------------- #
# The manifest
# --------------------------------------------------------------------------- #
class Demo:
    """One repo's manifest, with the feature index and verify config it draws on."""

    def __init__(self, repo: Path):
        self.repo = Path(repo).resolve()
        self.path = next((self.repo / m for m in MANIFESTS if (self.repo / m).is_file()), None)
        if self.path is None:
            raise DemoError(f"no demo manifest ({' or '.join(MANIFESTS)}); start one with tools/demo.py init")
        try:
            data = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise DemoError(f"{self.rel(self.path)}: not readable YAML ({str(exc).splitlines()[0]})") from exc
        if not isinstance(data, dict):
            raise DemoError(f"{self.rel(self.path)}: the top level must be a mapping")
        self.data = data
        self.dir = self.path.parent
        self.record_path = self.repo / str(data.get("record") or self.rel(self.dir / "demo.json"))
        self.tour_path = self.dir / "README.md"
        self.media_dir = self.dir / "media"
        self.verify_cfg = features_index.load_verify_cfg(self.repo)
        self.verify_dir = features_index.verify_dir(self.repo)
        self.scenarios = {s["id"]: s for s in features_index.load_scenarios(self.repo, self.verify_cfg)}
        self.features = self._features()
        self.foundations = [f for f in as_list(data.get("foundations")) if isinstance(f, dict)]
        self.chapters = [c for c in as_list(data.get("chapters")) if isinstance(c, dict)]
        self.scenes = [s for c in self.chapters for s in as_list(c.get("scenes")) if isinstance(s, dict)]

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.repo).as_posix()

    def _features(self) -> dict[str, dict]:
        """Every implemented feature: the index's, and the ones pending in features.d/ under the id a merge will replace."""
        rows = [f for f in features_index.analyze(self.repo)["features"] if f["implemented"]]
        index, _ = features_index.find_index(self.repo)
        prefix = next((f["id"].rsplit("-", 1)[0] for f in rows), "FEATURE")
        for frag in sorted(index.parent.glob("features.d/*.yml")) if index else []:
            f = yaml.safe_load(frag.read_text(encoding="utf-8")) or {}
            if not f.get("implemented"):
                continue
            fid = f"{prefix}-NEW:{f.get('slug') or frag.stem}"
            back = [s["path"] for s in self.scenarios.values() if fid in s["features"]]
            rows.append({"id": fid, "title": str(f.get("title") or ""), "surface": str(f.get("surface") or ""), "link": f.get("link"),
                         "docs": f.get("docs"), "tests": [t for t in as_list(f.get("tests")) if isinstance(t, str) and (self.repo / t).exists()],
                         "scenarios": sorted({*(s for s in as_list(f.get("scenarios")) if (self.repo / str(s)).is_file()), *back})})
        return {f["id"]: f for f in rows}

    # what a scene does ----------------------------------------------------- #
    @staticmethod
    def steps(scene: dict) -> list[dict]:
        out = []
        for kind in STEP_KINDS:
            for item in as_list(scene.get(kind)):
                spec = dict(item) if isinstance(item, dict) else {}
                if kind == "run":
                    out.append({"kind": "run", "cmd": str(spec.get("cmd") or item).strip(), **{k: spec[k] for k in ("expect", "cwd", "lines", "timeout_s") if k in spec}})
                elif kind == "scenario":
                    out.append({"kind": "scenario", "id": str(spec.get("id") or item), "shots": [str(x) for x in as_list(spec.get("shots"))]})
                else:
                    out.append({"kind": "test", "path": str(item)})
        return out

    @classmethod
    def digest(cls, scene: dict) -> str:
        """Changes when what the scene DOES changes; its wording is free."""
        return hashlib.sha256(json.dumps(cls.steps(scene), sort_keys=True, default=str).encode()).hexdigest()[:12]

    def proofs(self, feature: dict) -> list[str]:
        """What shows a feature no scene was written for: its own scenarios and its own tests."""
        by_path = {s["path"]: i for i, s in self.scenarios.items()}
        walks = [f"scenario:{by_path[p]}" for p in feature["scenarios"] if p in by_path]
        return walks + [f"test:{t}" for t in feature["tests"] if self.test_command(t)]

    def test_command(self, path: str) -> dict | None:
        """How to run one test file, or None when the path is not something that runs."""
        full = self.repo / path
        for rule in as_list(self.data.get("test_commands")):
            if isinstance(rule, dict) and full.match(str(rule.get("match"))):
                return {"cmd": str(rule["run"]).replace("{path}", path)}
        if full.is_dir():
            return {"cmd": f"python3 -m pytest -q {path}"} if any(full.rglob("test_*.py")) else None
        if not full.is_file():
            return None
        name, ext = full.name, full.suffix
        if ext == ".py":
            runs = "__main__" in full.read_text(encoding="utf-8", errors="replace")
            return {"cmd": f"python3 {path}" if runs else f"python3 -m pytest -q {path}"}
        if ext in (".mjs", ".cjs", ".js") and ".test." in name:
            return {"cmd": f"node --test {path}"}
        if ext in (".ts", ".tsx") and ".test." in name:
            pkg = next((p for p in full.parents if (p / "package.json").is_file()), None)
            if pkg and pkg.is_relative_to(self.repo):
                return {"cwd": pkg.relative_to(self.repo).as_posix(), "cmd": f"npx vitest run {full.relative_to(pkg).as_posix()}"}
        if ext == ".rb":
            return {"cmd": f"ruby -Itest -Ilib {path}"}
        if ext == ".sh":
            return {"cmd": f"bash {path}"}
        return None


def validate(d: Demo) -> tuple[list[str], list[str]]:
    """(what is wrong with the manifest's shape or what it points at, what is not in the demo)."""
    err: list[str] = []
    where = d.rel(d.path)
    if d.data.get("schema") != SCHEMA:
        err.append(f"{where}: expected `schema: {SCHEMA}`")
    for key in ("title", "summary"):
        if not str(d.data.get(key) or "").strip():
            err.append(f"{where}: missing `{key}`")
    if "network" in (d.data.get("sandbox") or {}):
        err.append(f"{where}: `sandbox.network` is not a setting: no scene has a network")
    for s in as_list((d.data.get("sandbox") or {}).get("services")):
        if not (isinstance(s, dict) and s.get("start") and str(s.get("ready") or "").startswith("http://127.0.0.1")):
            err.append(f"{where}: a service needs `start` (a command) and `ready` (the http://127.0.0.1 address that answers when it is up)")
    if not d.foundations:
        err.append(f"{where}: no `foundations`: the demo has to show what the repo is built on")
    if not d.scenes:
        err.append(f"{where}: no scenes")

    def slugs(rows: list[dict], what: str) -> set[str]:
        seen: set[str] = set()
        for row in rows:
            rid = str(row.get("id") or "")
            if not SLUG.match(rid):
                err.append(f"{where}: {what} id {rid!r} must be lower-case words joined by hyphens")
            elif rid in seen:
                err.append(f"{where}: {what} `{rid}` appears twice")
            seen.add(rid)
            if not str(row.get("title") or "").strip():
                err.append(f"{where}: {what} `{rid}` has no title")
        return seen

    base_ids = slugs(d.foundations, "foundation")
    slugs(d.scenes, "scene")
    slugs(d.chapters, "chapter")
    for f in d.foundations:
        if not str(f.get("summary") or "").strip():
            err.append(f"{where}: foundation `{f.get('id')}` has no summary")
        if not as_list(f.get("paths")):
            err.append(f"{where}: foundation `{f.get('id')}` names no `paths`")
        for rel in [*as_list(f.get("paths")), *as_list(f.get("docs"))]:
            if not (d.repo / str(rel).split("#")[0]).exists():
                err.append(f"{where}: foundation `{f.get('id')}` points at {rel}, which does not exist")
        for need in as_list(f.get("needs")):
            if need not in base_ids:
                err.append(f"{where}: foundation `{f.get('id')}` needs `{need}`, which is not a foundation")

    shown_f: set[str] = set()
    shown_b: set[str] = set()
    for s in d.scenes:
        sid = s.get("id")
        steps = d.steps(s)
        if not str(s.get("say") or "").strip():
            err.append(f"{where}: scene `{sid}` says nothing (`say:` is what the viewer should notice)")
        if not steps:
            err.append(f"{where}: scene `{sid}` does nothing (one of {', '.join(STEP_KINDS)})")
        for step in steps:
            if step["kind"] == "scenario" and step["id"] not in d.scenarios:
                err.append(f"{where}: scene `{sid}` walks `{step['id']}`, which is not a scenario")
            if step["kind"] == "test" and not d.test_command(step["path"]):
                err.append(f"{where}: scene `{sid}` runs {step['path']}, which is not a test this tool can run")
        for fid in as_list(s.get("features")):
            if fid not in d.features:
                err.append(f"{where}: scene `{sid}` shows {fid}, which is not an implemented feature")
        for bid in as_list(s.get("foundations")):
            if bid not in base_ids:
                err.append(f"{where}: scene `{sid}` shows `{bid}`, which is not a foundation")
        if not as_list(s.get("features")) and not as_list(s.get("foundations")):
            err.append(f"{where}: scene `{sid}` shows no feature and no foundation")
        shown_f.update(as_list(s.get("features")))
        shown_b.update(as_list(s.get("foundations")))

    gaps = [f"foundation `{b}` is not in the demo: no scene shows it" for b in sorted(base_ids - shown_b)]
    gaps += [f"{fid} ({f['title']}) is not in the demo: no scene shows it, and it names no scenario or test that can run"
             for fid, f in d.features.items() if fid not in shown_f and not d.proofs(f)]
    return err, gaps


# --------------------------------------------------------------------------- #
# The run
# --------------------------------------------------------------------------- #
def default_setup(repo: Path) -> list[str]:
    """What installing this repo means, when its manifest does not say (the order fleet-verify.yml uses)."""
    out = []
    if (repo / "requirements.txt").is_file():
        out.append("pip install --quiet -r requirements.txt")
    pyproject = repo / "pyproject.toml"
    if pyproject.is_file() and re.search(r"^\[(project|build-system)\]", pyproject.read_text(encoding="utf-8"), re.M):
        out.append("pip install --quiet -e .")
    if (repo / "package.json").is_file():
        out.append("npm install --no-audit --no-fund --no-package-lock")
    if (repo / "Gemfile").is_file():
        out.append("bundle config set --local path /sandbox/home/gems && bundle install --quiet")
    return out


def make_plan(d: Demo, only: set[str] | None = None, jobs: int = 4) -> dict:
    """What the sandbox does: the scenes' commands in order, then every scenario and test once."""
    known = {s["id"] for s in d.scenes} | set(d.features)
    if only and only - known:
        raise DemoError(f"--only names {', '.join(sorted(only - known))}: neither a scene nor a feature")
    runs, walks, tests, pictures = [], [], [], {}

    def need(step: dict) -> None:
        if step["kind"] == "scenario":
            if step["id"] not in walks:
                walks.append(step["id"])
            named = pictures.setdefault(step["id"], [])
            named.extend(x for x in step.get("shots") or [] if x not in named)
        elif step["path"] not in tests:
            tests.append(step["path"])

    for scene in d.scenes:
        if only and scene["id"] not in only:
            continue
        for i, step in enumerate(d.steps(scene)):
            if step["kind"] == "run":
                runs.append({k: v for k, v in step.items() if k != "kind"} | {"id": f"{scene['id']}/{i}"})
            else:
                need(step)
    for fid, feature in d.features.items():          # a feature a scene shows is still walked and tested by its own
        if only and fid not in only:
            continue
        for key in d.proofs(feature):
            kind, ref = key.split(":", 1)
            need({"kind": kind, "id": ref, "path": ref})

    box = d.data.get("sandbox") or {}
    setup = [str(c) for c in as_list(box.get("setup"))] or default_setup(d.repo)
    app = dict(d.verify_cfg.get("app") or {})
    runner = d.verify_dir / "runner.mjs"
    if walks:
        if not runner.is_file():
            raise DemoError(f"{d.rel(d.verify_dir)}/runner.mjs is missing: a scenario needs the verify kit's runner")
        kit = d.rel(d.verify_dir)
        setup.append(f"npm install --prefix {kit} --no-save --no-audit --no-fund --no-package-lock \"@playwright/test@$DEMO_PLAYWRIGHT\" yaml")
        setup += [str(app[k]) for k in ("install", "build") if app.get(k)]
    return {"remote": f"https://github.com/{nwo(d)}.git", "setup": setup, "services": as_list(box.get("services")) if runs else [],
            "jobs": jobs, "runs": runs, "scenarios": walks,
            "tests": [d.test_command(p) | {"path": p} for p in tests],
            "pictures": [{"scenario": i, "shots": shots} for i, shots in pictures.items()],
            "verify": {"app": app, "runner": d.rel(runner) if walks else "", "config": d.rel(d.verify_dir / "verify.yml") if walks else ""}}


def changed_since(d: Demo, ref: str) -> set[str]:
    """The scenes that do something else than they did at `ref`, and the features the index did not have there."""
    def at(path: Path) -> str:
        got = subprocess.run(["git", "-C", str(d.repo), "show", f"{ref}:{d.rel(path)}"], capture_output=True, text=True)
        return got.stdout if got.returncode == 0 else ""

    if subprocess.run(["git", "-C", str(d.repo), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], capture_output=True).returncode:
        raise DemoError(f"--since {ref}: no such commit in this checkout")
    before = yaml.safe_load(at(d.path)) or {}
    done = {s.get("id"): d.digest(s) for c in as_list(before.get("chapters")) for s in as_list(c.get("scenes"))}
    index, _ = features_index.find_index(d.repo)
    known = set(re.findall(r"\bid:\s*[\"']?([A-Z][A-Z0-9-]*-\d+)", at(index))) if index else set()
    return {s["id"] for s in d.scenes if done.get(s["id"]) != d.digest(s)} | {f for f in d.features if f not in known}


def nwo(d: Demo) -> str:
    """owner/name: the manifest's `repo`, else the origin remote's."""
    if d.data.get("repo"):
        return str(d.data["repo"])
    url = subprocess.run(["git", "-C", str(d.repo), "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else f"local/{d.repo.name}"


def load_record(d: Demo) -> dict | None:
    if not d.record_path.is_file():
        return None
    try:
        doc = json.loads(d.record_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DemoError(f"{d.rel(d.record_path)}: not readable JSON ({exc})") from exc
    if not isinstance(doc, dict) or doc.get("schema") != RECORD_SCHEMA:
        raise DemoError(f"{d.rel(d.record_path)}: expected `schema: {RECORD_SCHEMA}`")
    return doc


def cast_text(cast: dict, title: str) -> str:
    """The recording as an asciicast v2 file: a header line, then one line per event."""
    head = {"version": 2, "width": cast["width"], "height": cast["height"], "title": title}
    return "\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in [head, *cast["events"]]) + "\n"


def assemble(d: Demo, plan: dict, result: dict, previous: dict | None) -> dict:
    """The record: this run's results laid over what is still true of the last one. A scene or a proof this
    run did not touch keeps its own commit; one whose steps changed since is dropped, never carried."""
    stamp = {"commit": result["source"]["commit"][:12], "at": dt.datetime.now(dt.timezone.utc).date().isoformat()}
    prev = previous or {}
    proofs = dict(prev.get("proofs") or {})
    for path, got in result["tests"].items():
        proofs[f"test:{path}"] = {"ok": got["ok"], "ms": got["ms"], "exit": got["exit"], "tail": got["tail"],
                                  "cmd": next(t["cmd"] for t in plan["tests"] if t["path"] == path), **stamp}
    for sid, got in result["scenarios"].items():
        proofs[f"scenario:{sid}"] = {"ok": got["ok"], "title": got["title"] or d.scenarios[sid]["title"], "steps": got["steps"],
                                     "viewports": got["viewports"], "error": got["error"], "shots": result["media"].get(sid, []), **stamp}
    old = {s["id"]: s for c in prev.get("chapters") or [] for s in c["scenes"] if s.get("steps")}
    chapters = []
    for c in d.chapters:
        rows = []
        for s in as_list(c.get("scenes")):
            steps, fresh = [], False
            for i, step in enumerate(d.steps(s)):
                if step["kind"] == "run":
                    got = result["runs"].get(f"{s['id']}/{i}")
                    if got:
                        fresh = True
                        steps.append({"kind": "run", "cmd": step["cmd"], "ok": got["ok"], "error": got["error"], "exit": got["exit"], "ms": got["ms"],
                                      "text": got["text"], "lines": got["lines"], "lines_cut": got["lines_cut"], "cast": cast_text(got["cast"], step["cmd"])})
                else:
                    ref = f"{step['kind']}:{step.get('id') or step.get('path')}"
                    if ref in proofs:
                        steps.append({"kind": step["kind"], "proof": ref})
                        fresh = fresh or proofs[ref]["commit"] == stamp["commit"]
            row = {"id": s["id"], "digest": d.digest(s)}
            if len(steps) == len(d.steps(s)) and fresh:
                row |= {"steps": steps, "ok": all(x["ok"] if x["kind"] == "run" else proofs[x["proof"]]["ok"] for x in steps), **stamp}
            elif old.get(s["id"], {}).get("digest") == row["digest"]:
                row = old[s["id"]]
            else:
                continue
            rows.append(row)
        chapters.append({"id": c["id"], "scenes": rows})

    scenes = {s["id"]: s for c in chapters for s in c["scenes"]}
    features = []
    for fid, f in d.features.items():
        mine = [s["id"] for s in d.scenes if fid in as_list(s.get("features")) and s["id"] in scenes]
        keys = [k for k in d.proofs(f) if k in proofs]
        if not mine and not keys:
            continue
        kinds = {x["kind"] for i in mine for x in scenes[i]["steps"]} | {k.split(":")[0] for k in keys}
        level = "seen" if "scenario" in kinds else "run" if "run" in kinds else "tested"
        features.append({"id": fid, "title": f["title"], "surface": f["surface"], "link": f["link"], "docs": f["docs"], "level": level,
                         "ok": all(scenes[i]["ok"] for i in mine) and all(proofs[k]["ok"] for k in keys), "scenes": mine, "proofs": keys})
    used = {k for f in features for k in f["proofs"]} | {x["proof"] for s in scenes.values() for x in s["steps"] if "proof" in x}
    made = prev.get("recorded") if result["partial"] else None      # the last full run's: a scene carries its own commit
    record = {"schema": RECORD_SCHEMA, "repo": nwo(d),
              "recorded": made or {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                           "commit": result["source"]["commit"], "commit_date": result["source"]["commit_date"], "dirty": result["source"]["dirty"],
                           "seconds": result["seconds"], "sandbox": result["sandbox"]},
              "chapters": chapters, "features": features, "proofs": {k: proofs[k] for k in sorted(used)}}
    text = json.dumps(record, ensure_ascii=False)
    if SECRET.search(text):
        raise DemoError("the recording shows something shaped like a credential; nothing was written. Find what printed it")
    if str(Path.home()) in text:
        raise DemoError(f"the recording shows a path of this machine ({Path.home()}); nothing was written")
    return record


def view(d: Demo, record: dict) -> dict:
    """The record with the story around it, as the manifest tells it now: what is committed, and what the site, the
    tour and every quote are drawn from. Laying the story over a record that already has one changes nothing."""
    recs = {s["id"]: s for c in record["chapters"] for s in c["scenes"] if s.get("steps")}
    chapters = []
    for c in d.chapters:
        scenes = []
        for s in as_list(c.get("scenes")):
            r = recs.get(s["id"])
            r = r if r and r["digest"] == d.digest(s) else None        # it does something else now: what was recorded is not this
            scenes.append({"id": s["id"], "title": s["title"], "say": " ".join(str(s["say"]).split()), "features": as_list(s.get("features")),
                           "foundations": as_list(s.get("foundations")), "recorded": bool(r),
                           **({k: r[k] for k in ("digest", "ok", "commit", "at", "steps")} if r else {"steps": []})})
        chapters.append({"id": c["id"], "title": c["title"], "summary": " ".join(str(c.get("summary") or "").split()), "scenes": scenes})
    flat = [s for c in chapters for s in c["scenes"]]
    foundations = [{"id": f["id"], "title": f["title"], "summary": " ".join(str(f["summary"]).split()), "paths": as_list(f.get("paths")),
                    "docs": f.get("docs"), "needs": as_list(f.get("needs")), "scenes": [s["id"] for s in flat if f["id"] in s["foundations"]]}
                   for f in d.foundations]
    feats, proofs = record["features"], record["proofs"]
    # Every screen that was walked and is in no scene, so the site leaves nothing out. `id` is its address there.
    told = {x["proof"] for s in flat for x in s["steps"] if x["kind"] == "scenario"}
    taken = {s["id"] for s in flat}
    others = [{"id": f"walk-{sid}" if sid in taken else sid, "proof": key, "title": p["title"], "features": [f["id"] for f in feats if key in f["proofs"]]}
              for key, p in proofs.items() if key.startswith("scenario:") and key not in told for sid in [key.split(":", 1)[1]]]
    count = lambda rows: {"total": len(rows), "ok": sum(bool(x.get("ok")) for x in rows)}  # noqa: E731
    totals = {"scenes": count(flat), "foundations": len(foundations),
              "features": count(feats) | {k: sum(f["level"] == k for f in feats) for k in LEVELS},
              "commands": count([x for s in flat for x in s["steps"] if x["kind"] == "run"]),
              "scenarios": count([p for k, p in proofs.items() if k.startswith("scenario:")]),
              "tests": count([p for k, p in proofs.items() if k.startswith("test:")]),
              "pictures": sum(len(p.get("shots") or []) for p in proofs.values())}
    return record | {"title": d.data["title"], "summary": " ".join(str(d.data["summary"]).split()), "site": d.data.get("site"),
                     "manifest": d.rel(d.path), "tour": d.rel(d.tour_path), "media": d.rel(d.media_dir), "foundations": foundations, "chapters": chapters,
                     "others": others, "totals": totals}


def record_problems(d: Demo, record: dict | None) -> tuple[list[str], list[str]]:
    """(errors, warnings): whether the committed record is of this manifest, from a sandbox, and passed."""
    if record is None:
        return [f"{d.rel(d.record_path)} is missing: the demo was never recorded (tools/demo.py run --write)"], []
    err, warn = [], ([] if d.features else ["no feature index: the scenes are the only list of what this repo does"])
    made = record["recorded"]
    if made["sandbox"].get("kind") != "container" or made["sandbox"].get("network") != "none":
        err.append("the record was not made in the sandbox")
    if made.get("dirty"):
        err.append("the record shows uncommitted files; commit them and record again")
    recs = {s["id"]: s for c in record["chapters"] for s in c["scenes"] if s.get("steps")}
    for s in d.scenes:
        r = recs.get(s["id"])
        if r is None or r["digest"] != d.digest(s):
            err.append(f"scene `{s['id']}` {'is not in the record' if r is None else 'changed since it was recorded'}: tools/demo.py run --only {s['id']} --write")
        elif not r["ok"]:
            err.append(f"scene `{s['id']}` failed when it was recorded")
    for f in record["features"]:        # its own tests and scenarios; a scene that failed is named above
        if bad := [k.split(":", 1)[1] for k in f["proofs"] if not record["proofs"][k]["ok"]]:
            err.append(f"{f['id']} failed when it was recorded: {', '.join(bad)} (tools/demo.py run --only {f['id']} --write)")
    late = sorted(set(d.features) - {f["id"] for f in record["features"]})
    if late:
        warn.append(f"{len(late)} feature(s) joined the demo after it was recorded and show at the next run: {', '.join(late[:8])}")
    age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(made["at"].replace("Z", "+00:00"))).days
    if age > STALE_DAYS:
        warn.append(f"the record is {age} days old (over {STALE_DAYS})")
    return err, warn


# --------------------------------------------------------------------------- #
# The documents
# --------------------------------------------------------------------------- #
def cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def fence(text: str, info: str = "console") -> str:
    marks = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    return f"{marks}{info}\n{text}\n{marks}"


def secs(ms: int) -> str:
    return f"{ms / 1000:.1f} s" if ms < 90_000 else f"{ms / 60_000:.1f} min"


def shown_run(step: dict, max_lines: int = 40) -> str:
    lines = step["text"].split("\n")
    cut = step["lines_cut"] + max(0, len(lines) - max_lines)
    body = "\n".join([f"$ {step['cmd']}", *lines[:max_lines], *([f"… {cut} more line{'s' if cut != 1 else ''}"] if cut else [])])
    return fence(body)


def shown_pictures(proof: dict, title: str, media: str) -> str:
    shots = proof.get("shots") or []
    if not shots:
        return ""
    head = " | ".join(f"{s['viewport']} ({s['width']}×{s['height']})" for s in shots)
    row = " | ".join(f"![{cell(title)}: {s['name'].replace('-', ' ')}, {s['viewport']}]({media}/{s['file']})" for s in shots)
    return f"| {head} |\n|{' --- |' * len(shots)}\n| {row} |"


def shown_scene(v: dict, scene: dict, media: str, max_lines: int = 40) -> list[str]:
    out = []
    for step in scene["steps"]:
        if step["kind"] == "run":
            out.append(shown_run(step, max_lines))
            continue
        kind, ref = step["proof"].split(":", 1)
        p = v["proofs"][step["proof"]]
        if kind == "scenario":
            views = ", ".join(x["name"] for x in p["viewports"])
            out.append(f"**{'Walked' if p['ok'] else 'Failed'}:** {p['title']} (scenario `{ref}`, {p['steps']} steps over {views}).")
            out += [x for x in [shown_pictures(p, p["title"], media)] if x]
        else:
            out.append(shown_run({"cmd": p["cmd"], "text": "\n".join(p["tail"]), "lines_cut": 0}, max_lines))
    return out


def recorded_line(v: dict) -> str:
    r = v["recorded"]
    box = r["sandbox"]
    return (f"Recorded {r['at'][:10]} at commit [`{r['commit'][:7]}`](https://github.com/{v['repo']}/commit/{r['commit']}) in a throwaway container "
            f"(`{box['image']}`, Python {box['python']}, Node {box['node']}) with no network and no credential.")


def summary_line(v: dict) -> str:
    t = v["totals"]
    return (f"{t['features']['total']} features and {t['foundations']} foundations: {t['commands']['total']} commands run, "
            f"{t['scenarios']['total']} scenarios walked in a browser, {t['tests']['total']} test files run.")


def link_from(d: Demo, folder: Path):
    """A repo path → how a document in `folder` links to it, by the shortest way."""
    return lambda path: Path(os.path.relpath(d.repo / path, folder)).as_posix()


def foundations_block(v: dict, to, tour: str) -> str:
    """The architecture, as a drawing and as a table: the same rows."""
    names = {f["id"]: f["title"] for f in v["foundations"]}
    key = {fid: f"f{i}" for i, fid in enumerate(names)}
    graph = ["flowchart TD", *(f'  {key[i]}["{t}"]' for i, t in names.items()),
             *(f"  {key[n]} --> {key[f['id']]}" for f in v["foundations"] for n in f["needs"])]
    rows = ["| Foundation | What it is | Where | Shown in |", "| --- | --- | --- | --- |"]
    for f in v["foundations"]:
        title = f"[{f['title']}]({to(f['docs'])})" if f["docs"] else f["title"]
        rows.append(f"| {title} | {cell(f['summary'])} | {', '.join(f'`{p}`' for p in f['paths'])} | "
                    f"{', '.join(f'[{i}]({tour}#{i})' for i in f['scenes'])} |")
    return "\n\n".join([fence("\n".join(graph), "mermaid"), "\n".join(rows)])


def tour(d: Demo, v: dict) -> str:
    to = link_from(d, d.dir)
    media = d.media_dir.name
    link = lambda path, text: f"[{text}]({to(path)})"  # noqa: E731
    mark = lambda ok: "pass" if ok else "**fail**"  # noqa: E731
    out = [f"<!-- Generated by tools/demo.py from {d.path.name} and {d.record_path.name}. Do not edit: change the scene, then `demo.py run --write`. -->",
           f"# {v['title']}", f"> {v['summary']}", recorded_line(v), summary_line(v)]
    if v["site"]:
        out.append(f"Watch it on the site: <{v['site'].rstrip('/')}>.")
    out += ["## What it is built on", foundations_block(v, to, "")]
    for c in v["chapters"]:
        out.append(f"## {c['title']}")
        if c["summary"]:
            out.append(c["summary"])
        for s in c["scenes"]:
            out += [f'<a id="{s["id"]}"></a>', f"### {s['title']}", s["say"]]
            out += shown_scene(v, s, media) if s["recorded"] else ["_Not recorded yet._"]
            shows = [*(f"[{i}](#{i.lower().replace(':', '-')})" for i in s["features"]),
                     *(next(f["title"] for f in v["foundations"] if f["id"] == b) for b in s["foundations"])]
            out.append(f"Shows: {', '.join(shows)}.")
    out += ["## Every feature", "Each implemented feature of the index, and how this run showed it. A feature with no scene of its own is shown by its own scenarios and tests."]
    rows = ["| Feature | What | How | Result | Shown by |", "| --- | --- | --- | --- | --- |"]
    for f in v["features"]:
        by = [f"[{i}](#{i})" for i in f["scenes"]]
        for k in f["proofs"]:
            kind, ref = k.split(":", 1)
            by.append(f"scenario [{ref}](#walk-{ref})" if kind == "scenario" else link(ref, f"`{Path(ref).name}`"))
        rows.append(f'| <a id="{f["id"].lower().replace(":", "-")}"></a>{f["id"]} | {cell(f["title"])} | {LEVELS[f["level"]]} | {mark(f["ok"])} | {", ".join(dict.fromkeys(by))} |')
    out.append("\n".join(rows))
    walks = {k.split(":", 1)[1]: p for k, p in v["proofs"].items() if k.startswith("scenario:")}
    if walks:
        out += ["## On screen", "Every scenario this run walked, as the browser showed it."]
        for i, p in walks.items():
            out += [f'<a id="walk-{i}"></a>', f"### {p['title'] or i}", f"Scenario `{i}`: {mark(p['ok'])}{', ' + cell(p['error']) if p['error'] else ''}."]
            out += [f"- {x['name']}: {cell(x['error'])}" for x in p["viewports"] if not x["ok"]]
            out += [x for x in [shown_pictures(p, p["title"], media)] if x]
    return "\n\n".join(out) + "\n"


def span_body(d: Demo, v: dict, doc: Path, what: str, arg: str | None) -> str:
    """What stands between `<!-- demo:… -->` and `<!-- /demo -->` in a document."""
    to = link_from(d, doc.resolve().parent)
    tour_rel = to(d.rel(d.tour_path))
    if what == "summary":
        return f"{summary_line(v)} {recorded_line(v)} [Take the tour]({tour_rel}){f', or [watch it]({v['site']})' if v['site'] else ''}."
    if what == "foundations":
        return foundations_block(v, to, tour_rel)
    scene = next((s for c in v["chapters"] for s in c["scenes"] if s["id"] == arg), None)
    if scene is None:
        raise DemoError(f"{d.rel(doc)}: quotes scene `{arg}`, which is not in the demo")
    blocks = shown_scene(v, scene, to(v["media"]), 24) if scene["recorded"] else ["_Not recorded yet._"]
    return "\n\n".join([*blocks, f"From the demo: [{scene['title']}]({tour_rel}#{arg})."])


def span_documents(d: Demo) -> list[Path]:
    # A checkout with submodule.recurse=true refuses --untracked, and an error read as "no match" would leave every quote unchecked.
    got = subprocess.run(["git", "-C", str(d.repo), "-c", "submodule.recurse=false", "grep", "-lE", "--untracked",
                          "^<!-- demo:(scene|foundations|summary)", "--", "*.md"], capture_output=True, text=True)
    if got.returncode not in (0, 1):      # 1 is "nothing matched"
        raise DemoError(f"the documents that quote the demo cannot be listed: {got.stderr.strip()}")
    skip = (d.rel(d.dir) + "/", "templates/", "node_modules/")
    return [d.repo / p for p in got.stdout.splitlines() if not p.startswith(skip)]


def respan(text: str, body, where: str) -> str:
    """`text` with what stands between each pair of demo comments replaced by body(what, arg). A comment inside a
    code fence is an example of one, and stays."""
    out: list[str] = []
    lines = iter(text.split("\n"))
    fence_mark = ""
    for line in lines:
        out.append(line)
        mark = FENCE.match(line)
        if fence_mark:
            fence_mark = "" if mark and mark[1].startswith(fence_mark) else fence_mark
            continue
        if mark:
            fence_mark = mark[1]
            continue
        if m := SPAN_OPEN.match(line):
            if SPAN_CLOSE not in lines:             # reads on, up to and past the closing comment
                raise DemoError(f"{where}: `{line}` is never closed with `{SPAN_CLOSE}`")
            out += ["", *body(m[1], m[2]).split("\n"), "", SPAN_CLOSE]     # the blank lines Prettier would add
    return "\n".join(out)


def rendered(d: Demo, v: dict) -> dict[Path, str]:
    """Every generated document → its text: the record with the story in it, the tour, and each document that quotes it."""
    out = {d.record_path: json.dumps(v, ensure_ascii=False, indent=1) + "\n", d.tour_path: tour(d, v)}
    for doc in span_documents(d):
        out[doc] = respan(doc.read_text(encoding="utf-8"), lambda what, arg, doc=doc: span_body(d, v, doc, what, arg), d.rel(doc))
    return out


def stale_documents(d: Demo, v: dict) -> list[str]:
    return [d.rel(p) for p, text in rendered(d, v).items() if not p.is_file() or p.read_text(encoding="utf-8") != text]


def stale_media(d: Demo, record: dict) -> tuple[set[str], set[str]]:
    """(pictures the record names that are missing, pictures nothing names)."""
    named = {s["file"] for p in record["proofs"].values() for s in p.get("shots") or []}
    have = {p.name for p in d.media_dir.glob("*.webp")} if d.media_dir.is_dir() else set()
    return named - have, have - named


# --------------------------------------------------------------------------- #
# A first manifest
# --------------------------------------------------------------------------- #
def draft(repo: Path) -> str:
    """demo/demo.yml for a repo that has none: its README's title and tagline, its folders as foundations, its
    own test command as the first scene. A start to edit, and valid as it stands."""
    readme = next((repo / n for n in ("README.md", "readme.md") if (repo / n).is_file()), None)
    text = readme.read_text(encoding="utf-8") if readme else ""
    title = (re.search(r"^#\s+(.+)$", text, re.M) or [None, repo.name])[1].strip()
    tagline = (re.search(r"^>\s*(.+)$", text, re.M) or [None, f"What {repo.name} does, end to end."])[1].strip()
    rows = {}
    schema = repo / "SCHEMA.md"
    if schema.is_file():
        rows = {m[1]: m[2].strip() for m in re.finditer(r"^\|\s*`([\w.-]+)/`\s*\|\s*dir\s*\|\s*([^|]+)\|", schema.read_text(encoding="utf-8"), re.M)}
    listed = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True).stdout.splitlines()
    skip = {"docs", "test", "tests", "demo", "node_modules", "assets", "archive"}
    dirs = [x for x in dict.fromkeys(p.split("/")[0] for p in listed if "/" in p) if not x.startswith((".", "_")) and x not in skip]
    if not dirs:
        dirs = [readme.name if readme else listed[0]]
    foundations = [{"id": re.sub(r"[^a-z0-9]+", "-", x.lower()).strip("-") or "root", "title": x, "summary": rows.get(x) or f"TODO: what `{x}` is for.", "paths": [x]}
                   for x in dirs[:8]]
    pkg = json.loads((repo / "package.json").read_text(encoding="utf-8")) if (repo / "package.json").is_file() else {}
    cmd = ("npm test" if "test" in (pkg.get("scripts") or {}) else
           "python3 -m pytest -q" if any(re.search(r"(^|/)test_[^/]+\.py$", p) for p in listed) else
           "make test" if any(re.match(r"test:", ln) for ln in ((repo / "Makefile").read_text(encoding="utf-8").splitlines() if (repo / "Makefile").is_file() else [])) else
           "git ls-files | cut -d/ -f1 | sort | uniq -c | sort -rn")
    doc = {"foundations": foundations,
           "chapters": [{"id": "first-look", "title": "First look", "summary": tagline,
                         "scenes": [{"id": "it-works", "title": "It works from a clean checkout",
                                     "say": "TODO: what the viewer should notice. This is the repo's own command, run in a sandbox that has nothing but the checkout.",
                                     "foundations": [f["id"] for f in foundations], "run": cmd}]}]}
    head = (KIT / "demo.template.yml").read_text(encoding="utf-8")
    quote = lambda s: json.dumps(s, ensure_ascii=False)  # noqa: E731
    return (head.replace("__TITLE__", quote(f"{title}, end to end")).replace("__SUMMARY__", quote(tagline))
            + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=110))


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def examine(repo: Path) -> dict:
    """The verdict on one repo's demo, for the CLI, the conformance rules (UPS-QA-70..73, one key each) and the fleet's
    feature index. Never raises."""
    res: dict = {"present": False, "ok": False, "manifest": [], "unshown": [], "record": [], "stale": [], "notes": [],
                 "path": None, "tour": None, "shows": {"features": 0, "foundations": 0}, "recorded": None, "totals": None}
    try:
        d = Demo(repo)
        res |= {"present": True, "path": d.rel(d.path), "tour": d.rel(d.tour_path), "shows": {"features": len(d.features), "foundations": len(d.foundations)}}
        res["manifest"], res["unshown"] = validate(d)
        if not res["manifest"]:
            record = load_record(d)
            if os.environ.get("DEMO_RECORDING") == "1":     # a gate shown in the demo cannot judge the record being made of it
                res["notes"] = ["this is the recording itself: only the manifest is judged, and the record once it is written"]
                record = None
            else:
                res["record"], res["notes"] = record_problems(d, record)
            if record:
                v = view(d, record)
                res["recorded"], res["totals"] = v["recorded"], v["totals"]
                missing, extra = stale_media(d, record)
                res["stale"] = [*stale_documents(d, v), *(f"{d.rel(d.media_dir)}/{n}" for n in sorted(missing | extra))]
    except (DemoError, OSError, KeyError, TypeError, AttributeError, yaml.YAMLError) as exc:
        res["manifest" if not res["recorded"] else "record"].append(str(exc) if isinstance(exc, DemoError) else f"{type(exc).__name__}: {exc}")
    res["ok"] = res["present"] and not any(res[k] for k in ("manifest", "unshown", "record", "stale"))
    return res


def cmd_check(args) -> int:
    res = examine(args.repo)
    if args.json:
        print(json.dumps(res, indent=2, default=str))
        return 0 if res["ok"] else 1
    problems = [*res["manifest"], *res["unshown"], *res["record"], *(f"{s} is not what the record says (tools/demo.py render --write)" for s in res["stale"])]
    print(*(f"  ✗ {p}" for p in problems), *(f"  ! {n}" for n in res["notes"]), sep="\n") if problems or res["notes"] else None
    if t := res["totals"]:
        print(f"demo: {t['features']['total']} features ({t['features']['seen']} seen, {t['features']['run']} run, {t['features']['tested']} tested), "
              f"{t['foundations']} foundations, {t['scenes']['ok']} of {t['scenes']['total']} scenes passed, recorded {res['recorded']['at'][:10]}")
    print("demo: ok" if res["ok"] else f"demo: {len(problems)} problem(s)")
    return 0 if res["ok"] else 1


def refuse(d: Demo) -> None:
    err, gaps = validate(d)
    if err or gaps:
        raise DemoError("the manifest is not complete:\n  " + "\n  ".join([*err, *gaps]))


def cmd_plan(args) -> int:
    d = Demo(args.repo)
    refuse(d)
    p = make_plan(d, args.only, args.jobs)
    if args.json:
        print(json.dumps(p, indent=2))
        return 0
    print(f"setup, network on ({len(p['setup'])}):", *(f"  {c}" for c in p["setup"]), sep="\n")
    print(f"commands ({len(p['runs'])}):", *(f"  {r['id']:<34} {r['cmd']}" for r in p["runs"]), sep="\n")
    print(f"scenarios ({len(p['scenarios'])}): {', '.join(p['scenarios']) or 'none'}")
    print(f"tests ({len(p['tests'])}): {', '.join(t['path'] for t in p['tests']) or 'none'}")
    return 0


def write_documents(d: Demo, record: dict) -> list[str]:
    v = view(d, record)
    done = []
    for path, text in rendered(d, v).items():
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            done.append(d.rel(path))
    return done


def cmd_run(args) -> int:
    d = Demo(args.repo)
    refuse(d)
    if args.write and args.worktree:
        raise DemoError("--write records a commit, and --worktree shows files that are in none: commit first")
    if args.since:
        args.only = (args.only or set()) | changed_since(d, args.since)
        if not args.only:
            print(f"no scene and no feature changed since {args.since}: nothing to record")
            return 0
    plan = make_plan(d, args.only, args.jobs)
    log = lambda m: print(f"  {m}", file=sys.stderr, flush=True)  # noqa: E731
    head = subprocess.run(["git", "-C", str(d.repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    root = demo_sandbox.workdir(d.repo.name, head)
    packages = [str(p) for p in as_list((d.data.get("sandbox") or {}).get("packages"))]
    result = demo_sandbox.record(d.repo, plan, KIT / "Dockerfile", packages, root, overlay=args.worktree, log=log)
    record = assemble(d, plan, result | {"partial": bool(args.only)}, load_record(d) if args.only else None)
    media = Path(result["out"]) / "media"
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "demo.json").write_text(json.dumps(view(d, record), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if media.is_dir():
            shutil.copytree(media, args.out / "media", dirs_exist_ok=True)
        log(f"the record is in {args.out}")
    if args.write:
        if media.is_dir():
            shutil.copytree(media, d.media_dir, dirs_exist_ok=True)
        for name in stale_media(d, record)[1]:
            (d.media_dir / name).unlink()
        log(f"wrote {', '.join(write_documents(d, record))}")
    log(f"everything the run left is in {root}")
    failed = [f"scene {s['id']}" for c in record["chapters"] for s in c["scenes"] if not s["ok"]] + [f["id"] for f in record["features"] if not f["ok"]]
    print(summary_line(view(d, record)))
    print("failed: " + ", ".join(failed) if failed else "everything shown passed")
    return 1 if failed else 0


def cmd_render(args) -> int:
    d = Demo(args.repo)
    refuse(d)
    record = load_record(d)
    if record is None:
        raise DemoError("there is no record to render (tools/demo.py run --write)")
    if args.write:
        print("wrote " + ", ".join(write_documents(d, record) or ["nothing: every document is current"]))
        return 0
    stale = stale_documents(d, view(d, record))
    print("stale: " + ", ".join(stale) + " (--write)" if stale else "every document is current")
    return 1 if stale else 0


def cmd_init(args) -> int:
    if any((args.repo / m).is_file() for m in MANIFESTS):
        print("a demo manifest is already there; left alone")
        return 0
    text = draft(args.repo.resolve())
    if not args.write:
        print(text, end="")
        return 0
    path = args.repo / MANIFESTS[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"{MANIFESTS[0]}: written; edit the TODOs, then tools/demo.py run --write")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="demo.py", description="A repo's end-to-end demo: check it, record it in a sandbox, generate documents from it (docs/DEMO.md).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ids = lambda s: {x.strip() for x in s.split(",") if x.strip()} or None  # noqa: E731
    for name, fn, text in (("check", cmd_check, "the manifest, its coverage, the record, the documents"), ("plan", cmd_plan, "what a run would do"),
                           ("run", cmd_run, "record in the sandbox"), ("render", cmd_render, "regenerate the documents"), ("init", cmd_init, "a first manifest")):
        p = sub.add_parser(name, help=text)
        p.set_defaults(fn=fn)
        p.add_argument("repo", nargs="?", type=Path, default=Path("."))
        if name in ("check", "plan"):
            p.add_argument("--json", action="store_true")
        if name in ("plan", "run"):
            p.add_argument("--only", type=ids, default=None, metavar="IDS", help="scenes and features, comma-separated; the rest of the record is kept")
            p.add_argument("--jobs", type=int, default=6, help="tests and browser walks at a time (default 6)")
        if name == "run":
            p.add_argument("--since", metavar="REF", help="only the scenes and features that changed since this commit")
            p.add_argument("--worktree", action="store_true", help="show the uncommitted files too (never with --write)")
            p.add_argument("--out", type=Path, help="also leave the record and its pictures here")
        if name in ("run", "render", "init"):
            p.add_argument("--write", action="store_true", help="write into the repo")
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except (DemoError, demo_sandbox.SandboxError) as exc:
        print(f"demo: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
