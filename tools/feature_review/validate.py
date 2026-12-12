"""The validator: every claim in a repo's feature index and PRD, checked against its files and each other.

Deterministic, $0. One finding per repository and rule, listing every item it
fired on (the first `max_items` in full), so a rule that fires forty times is
one decision for the maintainer, not forty.

  RULES               rule id → (kind, severity, title template, proposal)
  validate_repo(f)    one repository's findings (dicts; keys are assigned by the ledger)

Docs: docs/FEATURE-REVIEW.md#the-validator.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from .gather import REQ_ID_RX, RepoFacts

STATUSES = ("shipped", "partial", "planned", "deprecated", "tbd")
PATH_FIELDS = ("link", "docs")
PROOF_FIELDS = ("tests", "scenarios")

# rule → (kind, severity, priority, effort, title, proposal)
RULES: dict[str, tuple[str, str, str, str, str, str]] = {
    "no-index": ("validate", "medium", "P2", "M", "{repo} has no feature index",
                 "Seed `features/features.yml` from the verify kit (templates/verify/) with one entry per user-facing "
                 "capability, each tracing the PRD requirements it serves (`prd:`)."),
    "no-prd": ("spec", "medium", "P2", "M", "{repo} has no PRD",
               "Write `PRD.md` from the governance kit (templates/governance/): overview, goals and non-goals, and "
               "numbered requirements (FRn, NFRn) the feature index can trace to."),
    "index-error": ("validate", "high", "P1", "S", "{repo}: the feature index does not load",
                    "Fix the YAML so `python3 tools/features_index.py check .` passes."),
    "duplicate-id": ("validate", "high", "P1", "S", "{repo}: {n} feature id(s) used twice",
                     "Give each feature its own id; ids are stable, so renumber only the newer duplicate."),
    "invalid-status": ("validate", "medium", "P2", "S", "{repo}: {n} feature(s) with an unknown status",
                       "Use one of shipped, partial, planned, deprecated, tbd."),
    "dangling-path": ("validate", "medium", "P2", "S", "{repo}: {n} feature path(s) point at nothing",
                      "Point each `link`, `docs`, `tests` and `scenarios` entry at a file that exists on the default "
                      "branch, or remove it."),
    "status-contradiction": ("validate", "high", "P1", "S", "{repo}: {n} feature(s) whose status contradicts `implemented`",
                             "Make `status` and `implemented` agree: shipped and partial are implemented, planned is not."),
    "untraced": ("spec", "low", "P3", "S", "{repo}: {n} shipped feature(s) trace to no requirement",
                 "Name the PRD requirement each serves in `prd:`, or add the requirement it implies."),
    "unknown-requirement": ("spec", "medium", "P2", "S", "{repo}: {n} feature(s) cite a requirement the PRD does not have",
                            "Correct the `prd:` id, or add the missing requirement to the PRD."),
    "orphan-requirement": ("spec", "low", "P3", "M", "{repo}: {n} PRD requirement(s) no feature serves",
                           "Trace each to the feature that delivers it, plan the feature that will, or retire the "
                           "requirement."),
    "no-proof": ("validate", "low", "P3", "M", "{repo}: {n} shipped feature(s) with no test or scenario",
                 "Add a test or a user scenario for each (docs/VERIFICATION.md), or waive it with `{na: reason}`."),
    "stale-plan": ("critique", "low", "P3", "S", "{repo}: {n} planned feature(s) older than {days} days",
                   "Re-plan each (a roadmap entry with an owner), or mark it deprecated."),
    "catalog-missing": ("spec", "low", "P3", "S", "{repo}: the PRD has no generated feature catalog",
                        "Run `python3 <hub>/tools/governance_lint.py prd-sync . --write` to add the catalog block."),
    "catalog-drift": ("spec", "medium", "P2", "S", "{repo}: the PRD's feature catalog is out of step with the index",
                      "Run `python3 <hub>/tools/governance_lint.py prd-sync . --write`; never edit the block by hand."),
}


def _paths(value: Any) -> list[str]:
    """The repo-relative paths a field names; a URL, a site route (`/x`), a waiver or prose is not a path."""
    vals = value if isinstance(value, list) else [value]
    out = []
    for v in vals:
        if not isinstance(v, str):
            continue
        s = v.strip().split("#")[0].strip()
        if not s or s.startswith(("http://", "https://", "/", "mailto:")) or " " in s:
            continue
        if "/" in s or re.search(r"\.[A-Za-z0-9]{1,5}$", s):
            out.append(s.rstrip("/"))
    return out


def _exists(path: str, tree: set[str]) -> bool:
    if path in tree:
        return True
    prefix = path + "/"
    return any(p.startswith(prefix) for p in tree)


def _waived(value: Any) -> bool:
    return isinstance(value, dict) and "na" in value or (isinstance(value, list) and any(
        isinstance(v, dict) and "na" in v for v in value))


def _has(value: Any) -> bool:
    return bool(value) and not _waived(value)


def _date(value: Any) -> dt.date | None:
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def finding(rule: str, facts: RepoFacts, items: list[dict], cfg: dict, **fmt) -> dict:
    kind, severity, priority, effort, title, proposal = RULES[rule]
    cap = int(cfg.get("max_items") or 12)
    shown = items[:cap]
    evidence = [x for x in (facts.features_file, facts.prd_file) if x]
    return {
        "kind": kind, "role": "validator", "rule": rule, "repo": facts.name, "nwo": facts.nwo,
        "title": title.format(repo=facts.name, n=len(items), **fmt), "proposal": proposal,
        "detail": "; ".join(f"{i['id']}: {i['detail']}" if i.get("id") else i["detail"] for i in shown)
                  + (f"; … and {len(items) - cap} more" if len(items) > cap else ""),
        "items": shown, "more": max(0, len(items) - cap),
        "subject": {"features": [i["id"] for i in items if i.get("id") and not REQ_ID_RX.fullmatch(i["id"])][:40],
                    "requirements": [i["id"] for i in items if i.get("id") and REQ_ID_RX.fullmatch(i["id"])][:40]},
        "evidence": evidence, "severity": severity, "priority": priority, "effort": effort,
        "acceptance": [f"`{rule}` no longer fires for {facts.name} in the weekly feature review"],
    }


def validate_repo(facts: RepoFacts, cfg: dict, today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    out: list[dict] = []
    if facts.error and not facts.features_file and not facts.sha:
        return out                               # unreadable checkout: reported on the run, not as a finding
    if not facts.features_file:
        out.append(finding("no-index", facts, [{"detail": "no features/features.yml on the default branch"}], cfg))
    elif facts.error:
        out.append(finding("index-error", facts, [{"detail": facts.error}], cfg))
    if not facts.prd_file:
        out.append(finding("no-prd", facts, [{"detail": "no PRD.md or docs/PRD.md on the default branch"}], cfg))
    feats = facts.features
    if not feats:
        return out

    seen: dict[str, int] = {}
    for f in feats:
        seen[str(f["id"])] = seen.get(str(f["id"]), 0) + 1
    dup = [{"id": i, "detail": f"used {n} times"} for i, n in seen.items() if n > 1]
    if dup:
        out.append(finding("duplicate-id", facts, dup, cfg))

    bad_status, dangling, contra, untraced, unknown, unproven, stale = [], [], [], [], [], [], []
    cited: set[str] = set()
    stale_days = int(cfg.get("stale_planned_days") or 120)
    for f in feats:
        fid, status = str(f["id"]), str(f.get("status") or "").strip()
        impl = f.get("implemented")
        if status and status not in STATUSES:
            bad_status.append({"id": fid, "detail": f"status {status!r}"})
        for fld in (*PATH_FIELDS, *PROOF_FIELDS):
            for p in _paths(f.get(fld)):
                if not _exists(p, facts.tree):
                    dangling.append({"id": fid, "detail": f"{fld}: {p}"})
        if status in ("shipped", "partial") and impl is False:
            contra.append({"id": fid, "detail": f"status {status} but implemented: false"})
        elif status == "planned" and impl is True:
            contra.append({"id": fid, "detail": "status planned but implemented: true"})
        prd = [str(x) for x in (f.get("prd") or [])] if isinstance(f.get("prd"), list) else (
            [str(f["prd"])] if f.get("prd") else [])
        ids = [x for x in prd if REQ_ID_RX.fullmatch(x)]
        cited.update(ids)
        if status == "shipped" and (not ids and not any(x.startswith(("FR-NEW", "NFR-NEW")) for x in prd)):
            untraced.append({"id": fid, "detail": "prd: " + (", ".join(prd) if prd else "none")})
        if facts.requirements:
            for x in ids:
                if x not in facts.requirements:
                    unknown.append({"id": fid, "detail": f"cites {x}"})
        if status == "shipped" and not any(_has(f.get(k)) for k in PROOF_FIELDS) \
                and not any(_waived(f.get(k)) for k in PROOF_FIELDS):
            unproven.append({"id": fid, "detail": str(f.get("title") or "")[:80]})
        if status == "planned":
            d = _date(f.get("date"))
            if d and (today - d).days > stale_days:
                stale.append({"id": fid, "detail": f"planned since {d.isoformat()}"})
    for rule, items in (("invalid-status", bad_status), ("dangling-path", dangling),
                        ("status-contradiction", contra), ("untraced", untraced),
                        ("unknown-requirement", unknown), ("no-proof", unproven)):
        if items:
            out.append(finding(rule, facts, items, cfg))
    if stale:
        out.append(finding("stale-plan", facts, stale, cfg, days=stale_days))
    if facts.requirements:
        # Functional requirements only: an NFR (a quality bar) is usually served by everything, not one feature.
        orphans = [{"id": r, "detail": text[:120]} for r, text in facts.requirements.items()
                   if r.startswith("FR") and r not in cited]
        if orphans:
            out.append(finding("orphan-requirement", facts, orphans, cfg))
        if facts.catalog_ids is None:
            out.append(finding("catalog-missing", facts, [{"detail": f"{facts.prd_file} has no features:start block"}], cfg))
        else:
            ids = {str(f["id"]) for f in feats}
            missing = sorted(ids - set(facts.catalog_ids))
            extra = sorted(set(facts.catalog_ids) - ids)
            items = [{"id": i, "detail": "in the index, not the catalog"} for i in missing] + \
                    [{"id": i, "detail": "in the catalog, not the index"} for i in extra]
            if items:
                out.append(finding("catalog-drift", facts, items, cfg))
    return out
