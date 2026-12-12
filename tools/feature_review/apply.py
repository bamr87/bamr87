"""Apply: approved findings become the records the fleet already executes. Working tree only; never commits.

  plan(hub, ledger, decisions, registry, today)   → [{key, path, text, what}] for every approved or modified
                                                  decision not yet applied:
      _data/roadmap.d/<slug>.yml               every kind: a roadmap entry (FF-NEW, status approved,
                                               source feature-review:<key>) for the finding's repository, with
                                               the exact field edit or requirement text when it carries one
      docs/features/features.d/<slug>.yml      a suggestion for the hub itself, also: a planned feature
                                               (HUB-NEW) with its requirement under prd_new, so the hub's
                                               index and PRD gain both when the pull request merges
  write(hub, steps, decisions, today)            writes the files, marks the decisions applied

The roadmap, the PM review, the Work board, the backlog fan-out and the issue
pipeline take it from there; Claude Code executes (constitution § 26), the
maintainer merges (§ 12), and the numbers are assigned at merge (§ 2).

Docs: docs/FEATURE-REVIEW.md#apply.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import yaml

CATEGORY = {"validate": "fix", "critique": "enhancement", "suggest": "feature", "library": "research",
            "harmonize": "infra", "spec": "docs"}
SLUG_RX = re.compile(r"[^a-z0-9]+")


def slug(text: str, key: str) -> str:
    base = SLUG_RX.sub("-", str(text or "").lower()).strip("-")[:48].strip("-") or "finding"
    return f"{base}-{key[3:9]}"


def _repo_url(repo: str, nwo: str | None, registry: dict[str, dict], hub_nwo: str) -> tuple[str, str]:
    """(registry project name, https URL) for a finding's target; the hub is `bamr87`."""
    if repo in ("bamr87", hub_nwo):
        return "bamr87", f"https://github.com/{hub_nwo}"
    row = registry.get(repo) or {}
    url = row.get("repo_url") or (f"https://github.com/{nwo}" if nwo else f"https://github.com/{hub_nwo}")
    return repo, str(url).removesuffix(".git")


def _edit_text(f: dict) -> str | None:
    e = f.get("edit")
    if isinstance(e, dict) and e.get("feature"):
        return (f"In {e.get('file') or 'features/features.yml'}, feature {e['feature']}: set `{e['field']}` "
                f"from {e.get('from')!r} to {e.get('to')!r}.")
    s = f.get("spec")
    if isinstance(s, dict) and s.get("text"):
        return f"PRD change ({s.get('change')}{' ' + s['requirement'] if s.get('requirement') else ''}): \"{s['text']}\"."
    return None


def roadmap_entry(f: dict, d: dict, *, project: str, url: str, today: dt.date) -> dict:
    edits = d.get("edits") or {}
    title = str(edits.get("title") or f.get("title") or "")[:120]
    proposal = str(edits.get("proposal") or f.get("proposal") or "")
    exact = _edit_text(f)
    items = f.get("items") or []
    if items:
        proposal += " Items: " + "; ".join(f"{i.get('id') + ': ' if i.get('id') else ''}{i.get('detail')}"
                                          for i in items[:12]) + (f"; and {f['more']} more" if f.get("more") else "")
    if exact:
        proposal += " Exact change: " + exact
    acceptance = [str(a) for a in (f.get("acceptance") or []) if str(a).strip()] or ["the finding is addressed"]
    entry = {
        "id": "FF-NEW", "slug": None, "title": title, "project": project, "repo_url": url, "status": "approved",
        "priority": edits.get("priority") or f.get("priority") or "P2",
        "effort": edits.get("effort") or f.get("effort") or "M",
        "category": CATEGORY.get(str(f.get("kind")), "enhancement"),
        "problem": str(f.get("detail") or f.get("title") or "")[:1000],
        "proposal": proposal[:2400].strip(),
        "acceptance": acceptance[:6],
        "source": f"feature-review:{f['key']}",
        "created": today.isoformat(),
        "issue_url": None,
    }
    if d.get("note"):
        entry["risks"] = [f"Maintainer's note: {d['note']}"]
    return entry


def feature_fragment(f: dict, d: dict, *, fslug: str, today: dt.date) -> dict:
    edits = d.get("edits") or {}
    title = str(edits.get("title") or f.get("title") or "")[:120]
    text = str(edits.get("proposal") or f.get("proposal") or "")[:600]
    return {
        "id": "HUB-NEW", "slug": fslug, "title": title, "description": text, "implemented": False,
        "status": "planned", "surface": "infra", "link": "PRD.md", "docs": "PRD.md",
        "tags": ["feature-review", "planned"], "date": today.isoformat(),
        "tests": {"na": "planned: its tests arrive with the implementation"},
        "prd": [f"FR-NEW:{fslug}"],
        "prd_new": [{"key": fslug, "kind": "FR", "text": (str(f.get("detail") or "") + " " + text).strip()[:400]}],
    }


def _yaml(entry: dict, comment: str) -> str:
    return f"# {comment}\n" + yaml.safe_dump(entry, sort_keys=False, allow_unicode=True, width=110)


def plan(hub: Path, ledger: dict, decisions: dict, registry: list[dict], today: dt.date,
         hub_nwo: str = "bamr87/bamr87") -> list[dict]:
    by_key = {f["key"]: f for f in ledger.get("findings") or [] if isinstance(f, dict) and f.get("key")}
    reg = {str(r.get("name")): r for r in registry if isinstance(r, dict)}
    steps = []
    for key, d in sorted((decisions.get("decisions") or {}).items()):
        if not isinstance(d, dict) or d.get("action") not in ("approve", "modify") or d.get("applied"):
            continue
        f = by_key.get(key)
        if not f:
            continue
        target = str((d.get("edits") or {}).get("repo") or f.get("repo") or "bamr87")
        project, url = _repo_url(target, f.get("nwo") if target == f.get("repo") else None, reg, hub_nwo)
        s = slug(str((d.get("edits") or {}).get("title") or f.get("title")), key)
        entry = roadmap_entry(f, d, project=project, url=url, today=today)
        entry["slug"] = s
        rel = Path("_data/roadmap.d") / f"{s}.yml"
        steps.append({"key": key, "path": rel.as_posix(), "what": "roadmap",
                      "text": _yaml(entry, f"Feature review {key} ({f.get('kind')}, {f.get('role')}) approved "
                                           f"{d.get('at')} — tools/dash features review apply (docs/FEATURE-REVIEW.md)")})
        if f.get("kind") == "suggest" and project == "bamr87":
            frel = Path("docs/features/features.d") / f"{s}.yml"
            steps.append({"key": key, "path": frel.as_posix(), "what": "feature",
                          "text": _yaml(feature_fragment(f, d, fslug=s, today=today),
                                        f"Feature review {key}: a planned hub feature — numbered at merge")})
    return steps


def write(hub: Path, steps: list[dict], decisions: dict, today: dt.date) -> list[str]:
    """Write every step's file (never over an existing one) and mark its decision applied. → paths written."""
    written: dict[str, list[str]] = {}
    for s in steps:
        p = hub / s["path"]
        if p.exists():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(s["text"], encoding="utf-8")
        written.setdefault(s["key"], []).append(s["path"])
    store = decisions.get("decisions") or {}
    for key, paths in written.items():
        if key in store:
            store[key]["applied"] = {"at": today.isoformat(), "files": paths}
    return [p for ps in written.values() for p in ps]
