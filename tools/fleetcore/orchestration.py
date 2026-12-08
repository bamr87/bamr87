"""
orchestration — the hub's loops as one read model (`orchestration/v1`; docs/ORCHESTRATION.md).

A loop's settings live in many files: its cron in `_data/fleet.yml` `schedule:`
and again in its workflow, its kill switch in `switches.loops`, its agents in
`_data/agents.yml`, its dollar caps in `budget.call_sites`, its learning rule in
`learning.loops`, and its own knobs in a block of `fleet.yml` named after
something else (`scout:`, `remediation:`). This module joins them, one record per
loop, from the index in `fleet.yml` `orchestration.loops`, and says where each
value came from and where two of them disagree.

    build(root)            every loop, its switches, schedule, agents, budget and findings
    view(root, loop="")    the same, or one loop with every setting and the path it lives at
    check(doc)             the findings of severity `error`: the index itself is broken

Read-only and free: it reads committed files in the checkout, never the network,
the lake or a model, and writes nothing. The console serves it at
`/api/orchestration`; `python3 -m fleetcore.orchestration --check` (with `tools/`
on the path) fails when the index is broken.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from . import yamlio

SCHEMA = "orchestration/v1"
ROOT_DEFAULT = Path(__file__).resolve().parents[2]
KINDS = ("scheduled", "event", "mention", "dispatch", "local")
ENTRY_KEYS = frozenset({"title", "kind", "schedule", "blocks", "learning", "agents", "switches", "entry", "doc",
                        "console"})
CONSOLE_KEYS = frozenset({"id", "outputs", "ops"})
SEVERITIES = ("error", "warn", "info")
MAX_DEPTH = 4          # a setting nested deeper is shown as one value
MAX_LIST = 24          # a longer list is shown by its length


class ConfigError(ValueError):
    """`orchestration:` in _data/fleet.yml is missing or not the shape this module reads,
    or a file the join needs cannot be read or parsed. The message names the file and why."""


# --------------------------------------------------------------------------- #
# reading
# --------------------------------------------------------------------------- #
def _load(root: Path, rel: str) -> Any:
    """The file parsed, None when it is absent. A file that is there and cannot be
    read or parsed is a ConfigError, never an absent one."""
    try:
        return yamlio.load(root / rel)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ConfigError(f"{rel} cannot be read: {exc.strerror or type(exc).__name__}") from exc
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise ConfigError(f"{rel} does not parse{where}: {getattr(exc, 'problem', None) or type(exc).__name__}") from exc


def load_fleet(root: Path) -> dict:
    doc = _load(root, "_data/fleet.yml")
    if doc is None:
        raise ConfigError("_data/fleet.yml does not exist or is empty")
    if not isinstance(doc, dict):
        raise ConfigError("_data/fleet.yml is not a mapping")
    return doc


def load_agents(root: Path) -> list[dict]:
    doc = _load(root, "_data/agents.yml")
    rows = doc.get("agents") if isinstance(doc, dict) else None
    return [a for a in rows or [] if isinstance(a, dict) and a.get("id")]


def workflow_crons(root: Path, rel: str) -> list[str] | None:
    """The crons a workflow file declares under `on: schedule:` (None when the file is absent).
    YAML 1.1 reads the key `on` as True, so both spellings are looked up."""
    if not (root / rel).exists():
        return None
    doc = _load(root, rel)
    if not isinstance(doc, dict):
        raise ConfigError(f"{rel} is not a workflow: no mapping at its top level")
    on = doc.get("on", doc.get(True))
    if not isinstance(on, dict):
        return []
    return [str(s["cron"]) for s in on.get("schedule") or [] if isinstance(s, dict) and s.get("cron")]


def _strings(value, field: str, lid: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"orchestration.loops.{lid}.{field} must be a list of names")
    return list(value)


def index(fleet: dict) -> dict[str, dict]:
    """The validated `orchestration.loops` index: unknown keys, a kind that is not
    one of KINDS, or a field of the wrong shape are refused, so a typo is never
    read as an absent value."""
    block = fleet.get("orchestration")
    if not isinstance(block, dict) or not isinstance(block.get("loops"), dict) or not block["loops"]:
        raise ConfigError("_data/fleet.yml has no `orchestration.loops` index")
    if block.get("schema") != SCHEMA:
        raise ConfigError(f"orchestration.schema is {block.get('schema')!r}; this reader knows {SCHEMA}")
    out: dict[str, dict] = {}
    for lid, entry in block["loops"].items():
        if not isinstance(entry, dict):
            raise ConfigError(f"orchestration.loops.{lid} must be a mapping")
        unknown = sorted(set(entry) - ENTRY_KEYS)
        if unknown:
            raise ConfigError(f"orchestration.loops.{lid}: unknown key(s) {', '.join(unknown)}")
        if not isinstance(entry.get("title"), str) or not entry["title"].strip():
            raise ConfigError(f"orchestration.loops.{lid} needs a `title`")
        if entry.get("kind") not in KINDS:
            raise ConfigError(f"orchestration.loops.{lid}.kind must be one of {', '.join(KINDS)}")
        console = entry.get("console")
        if console is not None:
            if not isinstance(console, dict) or set(console) - CONSOLE_KEYS or not isinstance(console.get("id"), str):
                raise ConfigError(f"orchestration.loops.{lid}.console needs an `id` and only {', '.join(sorted(CONSOLE_KEYS))}")
            console = {"id": console["id"], "outputs": _strings(console.get("outputs"), "console.outputs", lid),
                       "ops": _strings(console.get("ops"), "console.ops", lid)}
        for field in ("schedule", "entry", "doc"):
            if entry.get(field) is not None and not isinstance(entry[field], str):
                raise ConfigError(f"orchestration.loops.{lid}.{field} must be a string")
        out[str(lid)] = {
            "title": entry["title"].strip(), "kind": entry["kind"], "schedule": entry.get("schedule"),
            "blocks": _strings(entry.get("blocks"), "blocks", lid),
            "learning": _strings(entry.get("learning"), "learning", lid),
            "agents": _strings(entry.get("agents"), "agents", lid),
            "switches": _strings(entry.get("switches"), "switches", lid) if "switches" in entry else None,
            "entry": entry.get("entry"), "doc": entry.get("doc"), "console": console,
        }
    return out


def schedule_key(schedule: dict, lid: str, entry: dict) -> str | None:
    """The loop's `schedule:` key: the one it names, else its id with `_` when that key exists."""
    if entry.get("schedule"):
        return entry["schedule"]
    snake = lid.replace("-", "_")
    return snake if snake in schedule else None


def console_loops(root: Path | str = ROOT_DEFAULT) -> list[dict]:
    """The rows the console's Loops page, the TUI and `tools/dash ops` read
    (`core.LOOPS`): the index entries with a `console:` block, in index order.
    ConfigError when the index does not load: the caller says so, never shows no loops."""
    fleet = load_fleet(Path(root))
    entries = index(fleet)
    schedule = fleet.get("schedule") or {}
    return [{"id": e["console"]["id"], "title": e["title"], "workflow": lid,
             "schedule_key": schedule_key(schedule, lid, e), "doc": e["doc"],
             "outputs": list(e["console"]["outputs"]), "local_ops": list(e["console"]["ops"])}
            for lid, e in entries.items() if e["console"]]


# --------------------------------------------------------------------------- #
# settings: every value of a loop, with the path it lives at
# --------------------------------------------------------------------------- #
def _scalar(value) -> Any:
    if isinstance(value, dict):
        return f"{{{len(value)} keys}}"
    if isinstance(value, list):
        if len(value) > MAX_LIST or not all(isinstance(v, (str, int, float, bool)) or v is None for v in value):
            return f"[{len(value)} items]"
    return value


def _key(part: str) -> str:
    """A path segment, quoted when it holds a dot or a colon (`budget.call_sites."repo-scout.yml:scout"`)."""
    return f'"{part}"' if any(c in part for c in '.: "') else part


def flatten(node, prefix: str, depth: int = 0) -> list[dict]:
    if isinstance(node, dict) and node and depth < MAX_DEPTH:
        rows: list[dict] = []
        for k, v in node.items():
            rows.extend(flatten(v, f"{prefix}.{_key(str(k))}", depth + 1))
        return rows
    return [{"path": prefix, "value": _scalar(node)}]


def _settings(fleet: dict, loop: dict) -> list[dict]:
    rows: list[dict] = []

    def add(source: str, node, prefix: str) -> None:
        for row in flatten(node, prefix):
            rows.append({**row, "source": source})

    sched = loop["schedule"]
    if sched["key"]:
        add("schedule", sched["contract"], f"schedule.{sched['key']}")
    for block in loop["blocks"]:
        if block in fleet:
            add(block, fleet[block], block)
    loops = (fleet.get("switches") or {}).get("loops") or {}
    for sw in loop["switches"]:
        record = loops.get(sw["key"]) or {}
        for field in ("state", "default", "verified", "reason", "set_by", "set_at"):
            if field in record:
                rows.append({"path": f"switches.loops.{_key(sw['key'])}.{field}", "value": record[field],
                             "source": "switches"})
    for site, usd in loop["budget"]["call_sites"].items():
        rows.append({"path": f"budget.call_sites.{_key(site)}", "value": usd, "source": "budget"})
    learning = (fleet.get("learning") or {}).get("loops") or {}
    for key in loop["learning"]["keys"]:
        if key in learning:
            add("learning", learning[key], f"learning.loops.{_key(key)}")
    overlays = (fleet.get("harness") or {}).get("agents") or {}
    for agent in loop["agents"]:
        if agent["id"] in overlays:
            add("harness.agents", overlays[agent["id"]], f"harness.agents.{_key(agent['id'])}")
    return rows


# --------------------------------------------------------------------------- #
# the join
# --------------------------------------------------------------------------- #
def _finding(severity: str, rule: str, message: str, loop: str | None = None, path: str | None = None) -> dict:
    return {"severity": severity, "rule": rule, "loop": loop, "path": path, "message": message}


def _models(value) -> list[str]:
    """An agent's model: one id, or a list when it escalates (JEV's tiers)."""
    if isinstance(value, str) and value:
        return [value]
    return [str(m) for m in value if m] if isinstance(value, list) else []


def _agent_row(a: dict) -> dict:
    budget = a.get("budget") if isinstance(a.get("budget"), dict) else {}
    switch = a.get("switch") if isinstance(a.get("switch"), dict) else {}
    return {
        "id": a["id"], "kind": a.get("kind"), "category": a.get("category"), "where": a.get("where"),
        "model": a.get("model"), "per_run_usd": budget.get("per_run_usd"), "trigger": a.get("trigger"),
        "switch": switch.get("loop") or switch.get("config") or switch.get("variable"),
        "kpis": a.get("kpis") or {}, "reads": sorted((a.get("reads") or {}).keys()),
        "run_record": a.get("run_record"), "local_entry": a.get("local_entry"),
        "gaps": [str(g) for g in a.get("gaps") or []], "graph_node": f"agent:{a['id']}",
    }


def hub_variables(fleet: dict, hub: str) -> dict[str, tuple[Any, str]]:
    """{VARIABLE: (the value fleet.yml declares for the hub, the path it lives at)}: the canonical
    `variables:`, then the hub's own `variable_overrides:` — keyed by owner/name or by its bare
    name, and only for a canonical variable, as tools/fleet-config.py applies them."""
    out = {str(k): (v, f"variables.{k}") for k, v in (fleet.get("variables") or {}).items()}
    overrides = fleet.get("variable_overrides")
    for repo, values in (overrides.items() if isinstance(overrides, dict) else ()):
        if str(repo) not in (hub, hub.split("/")[-1]) or not isinstance(values, dict):
            continue
        for k, v in values.items():
            if str(k) in out:
                out[str(k)] = (v, f"variable_overrides.{_key(str(repo))}.{k}")
    return out


def _switch_row(key: str, record: dict, variables: dict[str, tuple[Any, str]]) -> dict:
    gate = record.get("gate") if isinstance(record.get("gate"), dict) else {}
    var = gate.get("name") if gate.get("kind") == "repo_variable" else None
    value, path = variables.get(var, (None, None)) if var else (None, None)
    return {
        "key": key, "group": record.get("group"), "gate": gate.get("kind"), "name": gate.get("name"),
        "semantics": gate.get("semantics"), "default": record.get("default"), "state": record.get("state"),
        "verified": bool(record.get("verified")), "cron": record.get("cron"),
        "variable_value": value, "variable_path": path, "flip": record.get("flip"),
    }


def _loop(root: Path, fleet: dict, lid: str, entry: dict, hub_agents: list[dict], hub: str) -> tuple[dict, list[dict]]:
    findings: list[dict] = []
    schedule = fleet.get("schedule") or {}
    switch_map = (fleet.get("switches") or {}).get("loops") or {}
    variables = hub_variables(fleet, hub)
    call_sites = (fleet.get("budget") or {}).get("call_sites") or {}
    learning = fleet.get("learning") or {}

    workflow = None if entry["kind"] == "local" else f".github/workflows/{lid}.yml"
    crons = None
    if workflow:
        try:
            crons = workflow_crons(root, workflow)
            if crons is None:
                findings.append(_finding("error", "workflow-missing", f"{workflow} does not exist", lid, workflow))
        except ConfigError:   # a fixed sentence: findings are served and published, exception text is not
            findings.append(_finding("error", "workflow-unreadable",
                                     f"{workflow} exists but does not read as a workflow; actionlint names the line",
                                     lid, workflow))

    key = schedule_key(schedule, lid, entry)
    if entry["schedule"] and entry["schedule"] not in schedule:
        findings.append(_finding("error", "schedule-unknown", f"schedule.{entry['schedule']} does not exist", lid))
    contract = schedule.get(key) if key else None

    if entry["switches"] is not None:
        sw_keys = entry["switches"]
        for k in sw_keys:
            if k not in switch_map:
                findings.append(_finding("error", "switch-unknown", f"switches.loops.{k} does not exist", lid))
    else:
        sw_keys = [k for k, r in switch_map.items()
                   if k.startswith("hub/") and isinstance(r, dict) and r.get("workflow") == workflow]
    switches = [_switch_row(k, switch_map[k], variables) for k in sw_keys if isinstance(switch_map.get(k), dict)]

    named = set(entry["agents"])
    agents = [a for a in hub_agents
              if a["id"] in named or (workflow and a.get("where") == workflow) or a["id"].startswith(f"loop:{lid}/")]
    for missing in sorted(named - {a["id"] for a in agents}):
        findings.append(_finding("error", "agent-unknown", f"{missing} is not in _data/agents.yml", lid))
    rows = [_agent_row(a) for a in agents]

    sites = {k: v for k, v in call_sites.items() if str(k).startswith(f"{lid}.yml:")}
    learn_loops = learning.get("loops") or {}
    for k in entry["learning"]:
        if k not in learn_loops:
            findings.append(_finding("error", "learning-unknown", f"learning.loops.{k} does not exist", lid))
    for block in entry["blocks"]:
        if block not in fleet:
            findings.append(_finding("error", "block-unknown", f"_data/fleet.yml has no `{block}:` block", lid))
    if entry["doc"] and not (root / entry["doc"]).exists():
        findings.append(_finding("error", "doc-missing", f"{entry['doc']} does not exist", lid, entry["doc"]))
    if entry["entry"] and not (root / entry["entry"]).exists():
        findings.append(_finding("error", "entry-missing", f"{entry['entry']} does not exist", lid, entry["entry"]))

    # where the copies disagree
    if entry["kind"] == "scheduled" and crons == []:
        says = f"schedule.{key} is {contract!r}, but " if contract else ""
        findings.append(_finding("warn", "cron-missing",
                                 f"{says}{workflow} has no `on: schedule:` cron, so nothing starts this scheduled loop",
                                 lid, workflow))
    elif entry["kind"] == "scheduled" and not contract:
        findings.append(_finding("warn", "schedule-undeclared",
                                 "a scheduled loop with no `schedule:` key: its cadence is declared only in its workflow",
                                 lid))
    if contract and crons is not None and crons and str(contract) not in crons:
        findings.append(_finding("warn", "cron-drift",
                                 f"schedule.{key} is {contract!r} but {workflow} runs {', '.join(crons)}",
                                 lid, f"schedule.{key}"))
    for sw in switches:
        if contract and sw["cron"] and str(sw["cron"]) != str(contract):
            findings.append(_finding("warn", "switch-cron-drift",
                                     f"switches.loops.{sw['key']}.cron restates {sw['cron']!r}; schedule.{key} is {contract!r}",
                                     lid, f"switches.loops.{sw['key']}.cron"))
        value = sw["variable_value"]
        if value is not None and sw["semantics"] in ("opt_in", "opt_out"):
            on_by_value = str(value).lower() == "true" if sw["semantics"] == "opt_in" else str(value).lower() != "false"
            projected = "on" if on_by_value else "off"
            state = str(sw["state"] or "").lower()
            if state in ("on", "off") and state != projected:
                findings.append(_finding(
                    "warn", "switch-two-states",
                    f"switches.loops.{sw['key']} records {state}, but {sw['variable_path']} projects {value!r} "
                    f"({projected}) — two records of one switch", lid, sw["variable_path"]))
            elif state not in ("on", "off") and projected != str(sw["default"]).lower():
                # A canonical variable is its own record: the switches tool refuses to record it in the map.
                # The declared value is what `tools/dash config sync` sets, not a reading of the live one
                # (rotation.variables `source: hub`: the hub's live value wins there).
                findings.append(_finding(
                    "info", "switch-projected",
                    f"{sw['variable_path']} declares {value!r}, which turns {sw['key']} {projected} against its gate's "
                    f"default {sw['default']} once `tools/dash config sync` sets it; the switch record does not hold "
                    "this state, and the live variable decides", lid, sw["variable_path"]))
    for block in entry["blocks"]:
        node = fleet.get(block)
        if isinstance(node, dict) and node.get("enabled") is False and any(s["default"] == "on" for s in switches):
            findings.append(_finding("info", "block-off",
                                     f"{block}.enabled is false while the loop's switch defaults on: the block holds it off",
                                     lid, f"{block}.enabled"))
    gaps = sorted({g.split(":")[0] for a in rows for g in a["gaps"]})
    if gaps:
        findings.append(_finding("info", "agent-gaps",
                                 f"{sum(1 for a in rows if a['gaps'])} of {len(rows)} agents miss contract rule(s) "
                                 f"{', '.join(gaps)} (§ 29)", lid))

    per_run = [a["per_run_usd"] for a in rows if isinstance(a["per_run_usd"], (int, float))]
    record = {
        "id": lid, "title": entry["title"], "kind": entry["kind"], "ai": bool(rows),
        "workflow": workflow, "entry": entry["entry"], "doc": entry["doc"], "blocks": entry["blocks"],
        "console": entry["console"],
        "schedule": {"key": key, "contract": contract, "workflow": crons},
        "switches": switches,
        "agents": rows,
        "models": sorted({m for a in rows for m in _models(a["model"])}),
        "budget": {"call_sites": sites, "per_run_usd": max(per_run) if per_run else None},
        "learning": {"keys": entry["learning"], "mode": learning.get("mode")},
        "graph_node": f"workflow:{hub.lower()}:{lid}" if workflow else None,
        "findings": findings,
    }
    return record, findings


def _claims(loops: list[dict], fleet: dict, hub_agents: list[dict]) -> list[dict]:
    """Every hub switch, schedule key, hub agent, learning loop and call site belongs to exactly one loop."""
    findings: list[dict] = []
    kinds = {
        "switch": ([s["key"] for lp in loops for s in lp["switches"]],
                   [k for k in ((fleet.get("switches") or {}).get("loops") or {}) if k.startswith("hub/")]),
        "schedule": ([lp["schedule"]["key"] for lp in loops if lp["schedule"]["key"]],
                     list(fleet.get("schedule") or {})),
        "agent": ([a["id"] for lp in loops for a in lp["agents"]], [a["id"] for a in hub_agents]),
        "learning": ([k for lp in loops for k in lp["learning"]["keys"]],
                     list(((fleet.get("learning") or {}).get("loops") or {}))),
        "call-site": ([k for lp in loops for k in lp["budget"]["call_sites"]],
                      list(((fleet.get("budget") or {}).get("call_sites") or {}))),
    }
    for kind, (claimed, universe) in kinds.items():
        for item in sorted(set(universe) - set(claimed)):
            findings.append(_finding("error", f"{kind}-unclaimed", f"{kind} {item} belongs to no loop in the index"))
        for item in sorted({c for c in claimed if claimed.count(c) > 1}):
            findings.append(_finding("error", f"{kind}-claimed-twice", f"{kind} {item} belongs to more than one loop"))
    return findings


def _fleet_agents(agents: list[dict], hub: str) -> dict:
    by_repo: dict[str, dict] = {}
    for a in agents:
        repo = a.get("repo")
        if not a["id"].startswith("ci:") or not repo or repo == hub:
            continue
        row = by_repo.setdefault(repo, {"repo": repo, "agents": 0, "with_gaps": 0, "models": set()})
        row["agents"] += 1
        row["with_gaps"] += 1 if a.get("gaps") else 0
        row["models"].update(_models(a.get("model")))
    rows = [{**r, "models": sorted(r["models"])} for r in sorted(by_repo.values(), key=lambda r: (-r["agents"], r["repo"]))]
    return {"repos": len(rows), "agents": sum(r["agents"] for r in rows), "by_repo": rows}


def _build(root: Path) -> dict:
    fleet = load_fleet(root)
    entries = index(fleet)
    hub = str((fleet.get("hub") or {}).get("repo") or "")
    agents = load_agents(root)
    hub_agents = [a for a in agents if a.get("repo") == hub or not a["id"].startswith("ci:")]
    loops: list[dict] = []
    findings: list[dict] = []
    for lid, entry in entries.items():
        record, found = _loop(root, fleet, lid, entry, hub_agents, hub)
        loops.append(record)
        findings.extend(found)
    findings.extend(_claims(loops, fleet, hub_agents))
    tally = {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES}
    return {
        "schema": SCHEMA,
        "hub": hub,
        "sources": ["_data/fleet.yml (orchestration, schedule, switches, budget, learning, harness.agents, the loops' blocks)",
                    "_data/agents.yml", ".github/workflows/*.yml (on: schedule:)"],
        "totals": {
            "loops": len(loops), "ai": sum(1 for lp in loops if lp["ai"]),
            "agents": sum(len(lp["agents"]) for lp in loops),
            "by_kind": {k: sum(1 for lp in loops if lp["kind"] == k) for k in KINDS},
            "switches": sum(len(lp["switches"]) for lp in loops),
            "findings": tally,
        },
        "loops": loops,
        "findings": findings,
        "fleet_agents": _fleet_agents(agents, hub),
    }


def build(root: Path | str = ROOT_DEFAULT) -> dict:
    """The whole read model, rebuilt only when one of the files it reads changed.
    The value is shared: copy it before changing it."""
    root = Path(root)
    paths = [root / "_data" / "fleet.yml", root / "_data" / "agents.yml",
             *sorted((root / ".github" / "workflows").glob("*.yml"))]
    return yamlio.cached(("orchestration", str(root)), paths, lambda: _build(root))


def view(root: Path | str = ROOT_DEFAULT, loop: str = "") -> dict:
    """`build()` without the per-loop settings; with `loop`, that one loop with
    every setting it has and the path each lives at. KeyError when the loop is
    not in the index."""
    doc = build(root)
    if not loop:
        return doc
    record = next((lp for lp in doc["loops"] if lp["id"] == loop
                   or (lp["console"] and lp["console"]["id"] == loop)), None)
    if record is None:
        raise KeyError(f"no loop {loop!r} in orchestration.loops")
    fleet = load_fleet(Path(root))
    return {"schema": SCHEMA, "hub": doc["hub"], "loop": {**record, "settings": _settings(fleet, record)}}


def check(doc: dict) -> list[dict]:
    return [f for f in doc.get("findings") or [] if f["severity"] == "error"]


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="orchestration", description=__doc__.split("\n\n")[0])
    ap.add_argument("loop", nargs="?", default="", help="one loop id (e.g. repo-scout) with every setting")
    ap.add_argument("--root", default=str(ROOT_DEFAULT))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true", help="exit 1 when the index has an error finding")
    args = ap.parse_args(argv)
    try:
        doc = view(args.root, args.loop)
    except (ConfigError, KeyError) as exc:
        print(f"orchestration: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(doc, indent=2, default=str))
    elif args.loop:
        lp = doc["loop"]
        print(f"{lp['id']} — {lp['title']} ({lp['kind']})")
        for row in lp["settings"]:
            print(f"  {row['path']} = {row['value']!r}")
    else:
        for lp in doc["loops"]:
            sw = ",".join(s["key"] for s in lp["switches"]) or "-"
            print(f"{lp['id']:20} {lp['kind']:9} agents={len(lp['agents']):2} cron={lp['schedule']['contract'] or '-':14} "
                  f"switch={sw}")
        t = doc["totals"]["findings"]
        print(f"\n{doc['totals']['loops']} loops · findings: {t['error']} error, {t['warn']} warn, {t['info']} info")
    if args.check:
        errors = check(build(args.root))
        for f in errors:
            print(f"error {f['rule']}: {f['message']}", file=sys.stderr)
        return 1 if errors else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
