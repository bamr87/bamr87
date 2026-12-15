#!/usr/bin/env python3
"""eval_status — what each eval set tests and how its recorded runs stand (constitution § 13.2).

The read half of the eval runner (tools/evals.py): `list` shows every set with what it is bound to
and its last recorded run, and `stale` is the check a pull request gets, at $0: a change to a
prompt, a step spec, a cap, a model or the set itself leaves the set unmeasured until a run on the
new text is recorded. Nothing here calls a model or the network, and nothing is written.

The digests and the states are tools/fleetcore/aimodels.py's (`set_hash`, `tested`, `eval_state`),
so this, `tools/dash ai` and the run recorder (tools/eval_runs.py) read one definition of "proven".
Tests: tools/test_eval_status.py. Docs: docs/EVALS.md.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
COMMANDS = ("list", "stale")
STALE_SCHEMA = "evals-stale/v1"
#: a set with no recorded run at all: a change to it is unmeasured, as every earlier change was
NO_BASELINE = "no baseline"
SPENDS = "spends: a person starts it, § 13.6"
#: the same for a model a node of ours serves (`ai_models.allowed.local`)
ON_NODE = "$0 metered, on the node that serves the model: a person starts it"


def _aimodels():
    from fleetcore import aimodels  # tools/ is on the path of every caller (the runner, its tests)
    return aimodels


def _yaml(path: Path) -> dict:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return doc if isinstance(doc, dict) else {}


def set_model(doc: dict, settings: dict) -> str | None:
    """The model a set is held to: its own `model:`, or the setting its `model_from:` names."""
    if doc.get("model"):
        return str(doc["model"])
    node = settings
    for key in str(doc.get("model_from") or "").split("."):
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, str) and node else None


def sets(instance: Path = ROOT) -> list[dict]:
    """Every eval set in a tree with what it tests: the parts, their hashes and the one digest."""
    am = _aimodels()
    settings = _yaml(instance / am.SETTINGS_FILE)
    out = []
    top = instance / am.EVALS_DIR
    for path in sorted(top.glob("*/cases.yml")) if top.is_dir() else []:
        doc = _yaml(path)
        under_test, tests = am.tested(instance, doc)
        cases = doc.get("cases")
        out.append({"role": path.parent.name, "mode": str(doc.get("mode") or "unknown"),
                    "model": set_model(doc, settings), "target": str(doc.get("target") or ""),
                    "cases": len(cases) if isinstance(cases, list) else 0,
                    "set": am.set_hash(path), "under_test": under_test, "tests": tests})
    return out


def binding_errors(data: dict, cfg: dict, instance: Path = ROOT) -> list[str]:
    """Why a set's `under_test:` cannot stand: a model-backed set must name what it tests, every part
    must be readable, and no part may be a model (the model is the run's own key)."""
    am = _aimodels()
    entries = data.get("under_test")
    if entries is None:
        return (["under_test is missing: a model-backed set names the prompt, step spec and caps it tests, "
                 "so a recorded run can say which text it ran (docs/EVALS.md)"] if data.get("mode") == "model" else [])
    if not isinstance(entries, list) or not entries:
        return ["under_test must be a non-empty list of files and `{fleet: key}` settings"]
    block = cfg.get("ai_models") or {}
    models = {m for ids in (block.get("allowed") or {}).values() for m in (ids or [])} | set(block.get("local") or {})
    models.add(set_model(data, cfg))
    errs = []
    for part in am.tested(instance, data)[1]:
        if part["kind"] == "file" and not am.in_tree(part["what"]):
            errs.append(f"under_test: {part['what']} is not a path inside the tree")
        elif part["sha"] is None:
            errs.append(f"under_test: {part['what']} cannot be read"
                        + ("" if part["kind"] == "file" else ": no such key in _data/fleet.yml"))
        elif part["kind"] == "setting" and isinstance(part["value"], str) and part["value"] in models:
            errs.append(f"under_test: {part['what']} is a model ({part['value']}). The model is the run's own key, "
                        "and a switch must not void the run that proved it: drop the entry")
    return errs


def listing(instance: Path = ROOT) -> list[dict]:
    """Every set with what it is bound to and how it stands: `state` is the set on its own model
    (proven · partial · stale · failed · unproven), `no baseline` when no run of it was ever
    recorded, `deterministic` when there is no model run to record."""
    am = _aimodels()
    runs = am.eval_runs(instance)
    out = []
    for s in sets(instance):
        mine = [r for r in runs if r.get("role") == s["role"]]
        last = ({k: mine[-1].get(k) for k in ("date", "model", "scope", "passed", "failed", "cost_usd")}
                if mine else None)
        if s["mode"] != "model":
            state, why = "deterministic", "no model run to record: it runs in full on every pull request"
        elif last is None:
            state, why = NO_BASELINE, "no run of this set is recorded"
        else:
            on = am.eval_state(runs, s, s["model"] or last["model"])
            state, why = on["state"], on["why"]
        out.append({**s, "last": last, "state": state, "why": why,
                    # a run on the model the set is held to; a run on another model is no baseline for it
                    "measured_on": sorted({str(r.get("model")) for r in mine})})
    return out


def _short(digest: str | None) -> str:
    return (digest or "unreadable")[:19]


def render_listing(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        head = [r["mode"]] + ([r["model"] or "no model named"] if r["mode"] == "model" else []) + [f"{r['cases']} cases"]
        lines.append(f"{r['role']}  ({' · '.join(head)})")
        if r["tests"]:
            width = max(len(_part(p)) for p in r["tests"])
            for i, part in enumerate(r["tests"]):
                lines.append(f"  {'tests' if i == 0 else '':<11}{_part(part):<{width}}  {_short(part['sha'])}")
            lines.append(f"  {'under test':<11}{_short(r['under_test'])}  (the set itself: {_short(r['set'])})")
        else:
            lines.append(f"  {'tests':<11}{r['target'] or 'not declared'}"
                         + (" — NOT BOUND: it has no under_test" if r["mode"] == "model" else " (its code, called directly)"))
        last = r["last"]
        if last:
            lines.append(f"  {'last run':<11}{last['date']} on {last['model']}: {last['passed']} passed, "
                         f"{last['failed']} failed ({last['scope']})")
            lines.append(f"  {'stands':<11}{r['state']} on {r['model'] or last['model']}: {r['why']}")
        else:
            lines.append(f"  {'last run':<11}{r['state'] if r['state'] == NO_BASELINE else r['why']}")
    return "\n".join(lines)


def _part(part: dict) -> str:
    return f"{part['what']} = {json.dumps(part['value'])}" if part["kind"] == "setting" and part["sha"] else part["what"]


# --------------------------------------------------------------------------- #
# what a change touched
# --------------------------------------------------------------------------- #
def at_ref(instance: Path, ref: str, dest: Path) -> Path:
    """The eval sets, the settings and the files those sets test as they were at `ref`, under `dest`."""
    am = _aimodels()

    def git(*args: str) -> bytes | None:
        proc = subprocess.run(["git", "-C", str(instance), *args], capture_output=True, check=False)
        return proc.stdout if proc.returncode == 0 else None

    listed = git("ls-tree", "-r", "--name-only", ref, "--", str(am.EVALS_DIR))
    if listed is None:
        raise ValueError(f"cannot read {ref!r} in {instance}: not a commit this checkout has")
    sets_then = [n for n in listed.decode().splitlines() if n.endswith("/cases.yml")]

    def export(rel: str) -> bytes | None:
        blob = git("show", f"{ref}:{rel}")
        if blob is not None:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_bytes(blob)
        return blob

    export(str(am.SETTINGS_FILE))
    for rel in sets_then:
        try:
            doc = yaml.safe_load(export(rel) or b"")
        except yaml.YAMLError:
            continue
        for entry in (doc.get("under_test") or []) if isinstance(doc, dict) else []:
            if isinstance(entry, str) and am.in_tree(entry):   # it is written under `dest`, never beside it
                export(entry)
    return dest


def sets_at(instance: Path, base: str) -> dict[str, dict]:
    """The eval sets as they were at `base`, by role."""
    with tempfile.TemporaryDirectory() as tmp:
        return {s["role"]: s for s in sets(at_ref(instance, base, Path(tmp)))}


def touched(instance: Path, before: dict[str, dict]) -> dict[str, list[str]]:
    """Per set, what of it differs from `before` (`sets_at`): its cases, a part it tests, its model.
    Empty when nothing does."""
    out: dict[str, list[str]] = {}
    for s in sets(instance):
        was = before.get(s["role"])
        if was is None:
            out[s["role"]] = ["the set is new"]
            continue
        old = {p["what"]: p["sha"] for p in was["tests"]}
        new = {p["what"]: p["sha"] for p in s["tests"]}
        what = ["its cases (cases.yml)"] if was["set"] != s["set"] else []
        if new and not old:
            what.append("it names what it tests for the first time")
        else:
            what += [w for w in new if old.get(w) != new[w]]
            what += [f"{w} (no longer tested)" for w in old if w not in new]
        if was["model"] and was["model"] != s["model"]:      # naming its model for the first time moves nothing
            what.append(f"its model ({was['model']} → {s['model'] or 'none named'})")
        if what:
            out[s["role"]] = what
    return out


def stale_report(instance: Path = ROOT, base: str | None = None) -> dict:
    """The model-backed sets that are not proven on what is in the tree. With `base`, only the sets
    this change touched: a pull request answers for what it changed, not for the whole backlog."""
    rows = [r for r in listing(instance) if r["mode"] == "model"]
    before = sets_at(instance, base) if base else {}
    changed = touched(instance, before) if base else None
    on_node = ((_yaml(instance / _aimodels().SETTINGS_FILE).get("ai_models") or {}).get("allowed") or {}).get("local") or []
    findings = []
    for r in rows:
        if r["state"] == "proven" or (changed is not None and r["role"] not in changed):
            continue
        cases = " --all-cases" if r["role"] == "console-assist" else ""
        # the set was measured on its model, or on the one this change moved it from
        measured = {r["model"], (before.get(r["role"]) or {}).get("model")} & set(r["measured_on"])
        findings.append({"role": r["role"], "model": r["model"], "state": r["state"], "why": r["why"],
                         # a set never measured on its model cannot regress: it warns. One that was is stale.
                         "level": "stale" if measured else "warn",
                         "changed": changed.get(r["role"]) if changed is not None else None,
                         "rerun": f"python3 tools/evals.py run {r['role']}{cases} --record",
                         "cost": ON_NODE if r["model"] in on_node else SPENDS})
    return {"schema": STALE_SCHEMA, "base": base, "sets": len(rows),
            "touched": sorted(changed) if changed is not None else None, "findings": findings}


def render_stale(report: dict, github: bool = False) -> str:
    scope = f"touched since {report['base']}" if report["base"] else "in the tree"
    found = report["findings"]
    lines = [f"eval sets {scope}: {len(found)} of {report['sets']} model-backed set(s) "
             f"{'is' if len(found) == 1 else 'are'} not proven on what {'this change leaves' if report['base'] else 'is there'}"]
    for f in found:
        said = f"{f['role']} on {f['model'] or 'no model named'}: {f['state']} ({f['why']})"
        lines.append(f"  {'WARN ' if f['level'] == 'warn' else 'STALE'} {said}")
        if f["changed"]:
            lines.append(f"        changed: {', '.join(f['changed'])}")
        lines.append(f"        rerun:   {f['rerun']}   ({f['cost']})")
        if github:
            lines.append(f"::warning title=Eval set {f['role']} is unmeasured::{said}. "
                         + (f"Changed: {', '.join(f['changed'])}. " if f["changed"] else "") + f"Rerun: {f['rerun']} ({f['cost']})")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# the two commands of tools/evals.py
# --------------------------------------------------------------------------- #
def add_commands(sub) -> None:
    ls = sub.add_parser("list", help="every eval set: what it tests, the digest, its last recorded run or `no baseline`")
    ls.add_argument("--json", action="store_true", help="the listing as JSON")
    ls.add_argument("--names", action="store_true", help="only the role names, one per line")
    st = sub.add_parser("stale", help="the model-backed sets not proven on the prompt, caps, model and cases in the tree ($0: no model)")
    st.add_argument("--base", metavar="REF", help="only the sets changed since this commit (a pull request's base)")
    st.add_argument("--strict", action="store_true",
                    help="exit 1 when a set measured on its model is stale (a set never measured on it only warns)")
    st.add_argument("--json", action="store_true", help="the report as JSON")
    st.add_argument("--github", action="store_true", help="also print a ::warning:: line per finding")


def command(args, instance: Path = ROOT) -> int:
    if args.cmd == "list":
        rows = listing(instance)
        print("\n".join(r["role"] for r in rows) if args.names
              else json.dumps(rows, indent=2) if args.json else render_listing(rows))
        return 0
    try:
        report = stale_report(instance, args.base)
    except ValueError as exc:
        print(f"error: {exc}")
        return 2
    print(json.dumps(report, indent=2) if args.json else render_stale(report, github=args.github))
    return 1 if args.strict and any(f["level"] == "stale" for f in report["findings"]) else 0
