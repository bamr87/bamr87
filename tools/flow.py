#!/usr/bin/env python3
"""flow — the factory's flow rules (constitution § 36, amendment flow-first).

Three checks, one config block (`_data/fleet.yml` `flow:`):

  freeze   offline, for a pull request: during a freeze, a change may not add an
           amendment proposal, a scheduled workflow or a registered agent.
           Drift check (w) runs it. Exits 1 on a breach, 0 otherwise.
  wip      live, for a person or a loop: open pull requests per repository
           against the WIP limits. One GitHub search, so it never runs on a
           pull request (a PR check never reads the whole fleet).
  gate     live, for a loop about to open a pull request in one repository:
           exits 3 when that repository is at its WIP limit, 0 when there is
           room. A loop that gets 3 files nothing and spends nothing.
  labels   live: held issues and pull requests (`agent:hold`, `needs-amr`)
           older than `flow.labels.max_age_days`, which § 36.3 says are
           decided or released, never left to age.

Stdlib + PyYAML; the live commands shell out to `gh api` (REST only).

  python3 tools/flow.py freeze --base origin/main
  python3 tools/flow.py wip [--json]
  python3 tools/flow.py gate --repo bamr87/README
  python3 tools/flow.py labels [--json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "wip": {"per_repo": 5, "hub": 15, "fleet": 60, "owners": ["bamr87"]},
    "freeze": {"until": None, "exempt": []},
    "labels": {"held": ["agent:hold", "needs-amr"], "max_age_days": 14},
}
PROPOSED_RX = re.compile(r"^docs/amendments/proposed/(?P<slug>[a-z0-9][a-z0-9-]*)\.md$")
WORKFLOW_RX = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$|^templates/.+/workflows/[^/]+\.ya?ml$")
SCHEDULE_RX = re.compile(r"^\s*schedule\s*:", re.M)


def config(root: Path = ROOT) -> dict:
    from fleetcore import settings  # noqa: PLC0415 - ADR 0021: one reader for the central config
    flow = settings.load(root).get("flow", {}) or {}
    out = {}
    for key, default in DEFAULTS.items():
        merged = dict(default)
        merged.update(flow.get(key) or {})
        out[key] = merged
    return out


def frozen(cfg: dict, today: dt.date) -> bool:
    until = cfg["freeze"].get("until")
    if not until:
        return False
    if isinstance(until, str):
        until = dt.date.fromisoformat(until)
    return today <= until


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def _agents_total(text: str | None) -> int | None:
    if not text:
        return None
    m = re.search(r"^totals:\s*\n\s+agents:\s*(\d+)", text, re.M)
    return int(m.group(1)) if m else None


def freeze_breaches(root: Path, base: str, cfg: dict) -> list[str]:
    """What this branch adds that the freeze forbids, judged against `base`."""
    exempt = {str(x) for x in cfg["freeze"].get("exempt") or []}
    added = [ln.split("\t", 1)[1] for ln in _git(root, "diff", "--name-status", "--no-renames", f"{base}...HEAD").splitlines()
             if ln.startswith("A\t")]
    out = []
    for path in added:
        m = PROPOSED_RX.match(path)
        if m and m.group("slug") not in exempt and m.group("slug") != "README":
            out.append(f"{path}: a new amendment proposal during the freeze (§ 36.4); refile it after "
                       f"{cfg['freeze']['until']}, or fold it into an existing rule")
        if WORKFLOW_RX.match(path):
            text = (root / path).read_text(errors="replace") if (root / path).exists() else ""
            if SCHEDULE_RX.search(text) and path not in exempt:
                out.append(f"{path}: a new scheduled workflow during the freeze (§ 36.4); run it on demand instead")
    try:
        before = _agents_total(_git(root, "show", f"{base}:_data/agents.yml"))
    except subprocess.CalledProcessError:
        before = None
    path = root / "_data" / "agents.yml"
    after = _agents_total(path.read_text() if path.exists() else None)
    if before is not None and after is not None and after > before:
        out.append(f"_data/agents.yml: {after - before} new agent(s) during the freeze (§ 36.4); "
                   "retire one for each one you add, or wait for the freeze to end")
    return out


def _gh(path: str) -> dict:
    res = subprocess.run(["gh", "api", "-X", "GET", path], capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"gh api {path}: {res.stderr.strip()[:200]}")
    return json.loads(res.stdout)


def _search(query: str, cap: int = 1000) -> list[dict]:
    items, page = [], 1
    while len(items) < cap:
        from urllib.parse import quote
        doc = _gh(f"search/issues?q={quote(query)}&per_page=100&page={page}")
        batch = doc.get("items") or []
        items += batch
        if len(batch) < 100:
            break
        page += 1
    return items


def _repo_of(item: dict) -> str:
    return "/".join(str(item.get("repository_url", "")).split("/")[-2:])


def limit_for(repo: str, cfg: dict) -> int:
    over = (cfg["wip"].get("repos") or {}).get(repo)
    if over is not None:
        return int(over)
    return int(cfg["wip"]["hub"] if repo.lower() == "bamr87/bamr87" else cfg["wip"]["per_repo"])


def wip(cfg: dict) -> dict:
    owners = " ".join(f"user:{o}" for o in cfg["wip"]["owners"])
    items = _search(f"is:pr is:open {owners}")
    per: dict[str, int] = {}
    for it in items:
        per[_repo_of(it)] = per.get(_repo_of(it), 0) + 1
    rows = sorted(({"repo": r, "open": n, "limit": limit_for(r, cfg), "over": n >= limit_for(r, cfg)}
                   for r, n in per.items()), key=lambda x: (-x["open"], x["repo"]))
    total = sum(per.values())
    return {"total": total, "fleet_limit": int(cfg["wip"]["fleet"]), "fleet_over": total >= int(cfg["wip"]["fleet"]),
            "repos": rows}


def labels(cfg: dict, today: dt.date) -> list[dict]:
    owners = " ".join(f"user:{o}" for o in cfg["wip"]["owners"])
    cutoff = today - dt.timedelta(days=int(cfg["labels"]["max_age_days"]))
    out = []
    for label in cfg["labels"]["held"]:
        for it in _search(f'is:open label:"{label}" {owners} updated:<{cutoff.isoformat()}'):
            out.append({"repo": _repo_of(it), "number": it["number"], "label": label, "title": it["title"][:90],
                        "updated": str(it.get("updated_at", ""))[:10], "url": it.get("html_url")})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="flow", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze", help="offline: what this branch adds that the freeze forbids")
    f.add_argument("--base", default="origin/main")
    f.add_argument("--today", default=None, help="YYYY-MM-DD (tests)")
    w = sub.add_parser("wip", help="live: open pull requests per repository against the WIP limits")
    w.add_argument("--json", action="store_true")
    g = sub.add_parser("gate", help="live: exit 3 when a repository is at its WIP limit")
    g.add_argument("--repo", required=True)
    lb = sub.add_parser("labels", help="live: held items older than the label limit")
    lb.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    cfg = config()
    today = dt.date.fromisoformat(args.today) if getattr(args, "today", None) else dt.date.today()

    if args.cmd == "freeze":
        if not frozen(cfg, today):
            print("no freeze in force (_data/fleet.yml flow.freeze.until)")
            return 0
        try:
            found = freeze_breaches(ROOT, args.base, cfg)
        except subprocess.CalledProcessError as exc:
            print(f"cannot diff against {args.base}: {exc.stderr.strip()[:200]}")
            return 0
        for line in found:
            print(f"  {line}")
        print(f"freeze until {cfg['freeze']['until']}: " + (f"{len(found)} breach(es)" if found else "nothing added that it forbids"))
        return 1 if found else 0

    if args.cmd == "wip":
        doc = wip(cfg)
        if args.json:
            print(json.dumps(doc, indent=1))
        else:
            for r in doc["repos"]:
                print(f"{'FULL' if r['over'] else '    '} {r['open']:>3}/{r['limit']:<3} {r['repo']}")
            print(f"fleet: {doc['total']}/{doc['fleet_limit']} open pull requests"
                  + (" — at the fleet limit: finish before starting (§ 36.1)" if doc["fleet_over"] else ""))
        return 0

    if args.cmd == "gate":
        doc = wip(cfg)
        row = next((r for r in doc["repos"] if r["repo"].lower() == args.repo.lower()), None)
        n, cap = (row["open"] if row else 0), limit_for(args.repo, cfg)
        if doc["fleet_over"] or n >= cap:
            why = "the fleet" if doc["fleet_over"] else args.repo
            print(f"WIP limit reached for {why} ({n}/{cap} here, {doc['total']}/{doc['fleet_limit']} fleet): "
                  "open nothing new; finish or close an open pull request first (§ 36.1)")
            return 3
        print(f"room: {n}/{cap} open in {args.repo}, {doc['total']}/{doc['fleet_limit']} fleet")
        return 0

    if args.cmd == "labels":
        rows = labels(cfg, today)
        if args.json:
            print(json.dumps(rows, indent=1))
        else:
            for r in rows:
                print(f"{r['updated']} {r['label']:<11} {r['repo']}#{r['number']} {r['title']}")
            print(f"{len(rows)} held item(s) older than {cfg['labels']['max_age_days']} days: decide or release each (§ 36.3)")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
