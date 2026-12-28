"""evaluate — what each loop achieved over a period, and what one accepted result cost (`loop-evaluation/v1`).

The first half of jevv (docs/prd/JEVV.md § 3.2, R8). It joins two records the hub already keeps:

  outcomes  what became of each output a loop filed (tools/fleetcore/learn.py, from the local lake)
  spend     what each workflow's agent runs cost (`_data/ai_usage.yml`, one 14-day snapshot per period;
            earlier periods come from that file's own git history)

Four rules keep it honest: a clean-up's closes are undecided, not rejected (`learning.bulk_close`); spend
filled in from the median of other runs is never counted as measured; an item two loops share is counted
once in the totals; and an unknown is reported as unknown, never as zero. A unit cost is model cost only:
nothing records the time a person spends on an output, or what one is worth, so there is no net gain here.

Whichever provider ran a loop, its cost arrives in the same two fields, so loops on different models
compare directly. Reads only: no model, no network, no write (§ 35.1, § 35.7).

  python3 -m tools.jev value [--periods N] [--loop L] [--json]        GET /api/jevv/loops
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from tools.fleetcore import identity, learn, yamlio

SCHEMA = "loop-evaluation/v1"
ROOT = Path(__file__).resolve().parents[3]
USAGE = "_data/ai_usage.yml"
COST_LABEL = learn.COST_LABEL
MAX_PERIODS = 6
#: a workflow with no outcome record is listed once it costs this much a month (docs/prd/JEVV-PLAN.md phase 1)
LISTED_USD_PER_MONTH = Decimal(5)
CENT = Decimal("0.01")


class SpendError(RuntimeError):
    """The spend snapshot cannot be read; the message says which file."""


@dataclass(frozen=True, slots=True)
class Spend:
    """What a workflow's agent runs cost. `runs` leaves out the runs that spent nothing."""

    runs: int = 0
    measured_usd: Decimal = Decimal(0)
    estimated_usd: Decimal = Decimal(0)

    @property
    def usd(self) -> Decimal:
        return self.measured_usd + self.estimated_usd

    @property
    def measured_share(self) -> float | None:
        return round(float(self.measured_usd / self.usd), 3) if self.usd else None

    def __add__(self, other: Spend) -> Spend:
        return Spend(self.runs + other.runs, self.measured_usd + other.measured_usd,
                     self.estimated_usd + other.estimated_usd)


@dataclass(frozen=True, slots=True)
class Snapshot:
    start: dt.datetime
    end: dt.datetime
    spend: Mapping[str, Spend]


@dataclass(frozen=True, slots=True)
class Evaluation:
    """One loop over one period. `undecided` holds what has no verdict yet; `bulk_closed` is part of it."""

    loop: str
    filed: int
    accepted: int
    rejected: int
    stale: int
    undecided: int
    bulk_closed: int
    shared: int                 # accepted outputs another loop also counts
    spend: Spend | None         # None: nothing records this loop's spend apart from another's

    @property
    def success(self) -> tuple[float, float] | None:
        """(every bulk close read as a rejection, bulk closes left out); None with no verdict at all."""
        decided = self.accepted + self.rejected + self.stale
        if not decided:
            return None
        return round(self.accepted / (decided + self.bulk_closed), 3), round(self.accepted / decided, 3)

    @property
    def unit_cost_usd(self) -> Decimal | None:
        """Model cost of one accepted output: also the least one must be worth for the loop to pay."""
        if self.spend is None or not self.accepted:
            return None
        return (self.spend.usd / self.accepted).quantize(CENT)

    @property
    def missing(self) -> list[str]:
        out = []
        if self.spend is None:
            out.append("spend: its rule in learning.loops names no workflow, so its runs are paid under another loop")
        elif self.spend.usd and self.spend.measured_share != 1:
            out.append("spend: part of it is filled in from the median of other runs")
        if not self.accepted:
            out.append("unit cost: no accepted output in the period")
        out.append("a person's time per output, and what one accepted output is worth")
        return out


# --------------------------------------------------------------------------- #
# spend
# --------------------------------------------------------------------------- #
def parse_snapshot(doc: Any, where: str) -> Snapshot:
    try:
        end = dt.datetime.strptime(str(doc["generated"]), "%Y-%m-%d %H:%M UTC").replace(tzinfo=dt.timezone.utc)
        spend = {str(r["workflow"]): Spend(int(r["runs"]) - int(r.get("no_spend_runs") or 0),
                                           Decimal(str(r["cost_usd"])), Decimal(str(r.get("est_cost_usd") or 0)))
                 for r in doc["by_workflow"]}
        return Snapshot(end - dt.timedelta(days=int(doc["window_days"])), end, spend)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise SpendError(f"{where} is not an ai-usage snapshot ({type(exc).__name__}: {exc})") from None


def _git(root: Path, *args: str) -> str:
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout if proc.returncode == 0 else ""


def read_snapshots(root: Path, periods: int) -> list[Snapshot]:
    """The newest snapshot and the ones before it, newest first. Each earlier one is the version of the file
    committed nearest to where the later one's window starts. Fewer come back when history runs out."""
    try:
        out = [parse_snapshot(yamlio.load(root / USAGE), USAGE)]
    except (OSError, yaml.YAMLError) as exc:
        raise SpendError(f"{USAGE} cannot be read ({type(exc).__name__})") from None
    while len(out) < periods:
        before = (out[-1].start + dt.timedelta(hours=12)).isoformat()
        commit = _git(root, "log", "-1", "--format=%H", f"--before={before}", "--", USAGE).strip()
        text = _git(root, "show", f"{commit}:{USAGE}") if commit else ""
        if not text:
            break
        try:
            older = parse_snapshot(yamlio.parse(text), f"{USAGE} at {commit[:8]}")
        except yaml.YAMLError:
            break  # an old version nobody can read ends the history, like a gap does
        if abs(older.end - out[-1].start) > dt.timedelta(days=1):
            break  # the history has a gap here: a period with a hole in it would understate the spend
        out.append(older)
    return out


def workflow_keys(root: Path, cfg: Mapping[str, Any], hub: str) -> dict[str, str]:
    """loop -> the name its workflow's rows carry in the snapshot (`<repo>/<the workflow's name:>`)."""
    out = {}
    for loop, rule in cfg["loops"].items():
        path = root / ".github" / "workflows" / str(rule.get("workflow") or "")
        if rule.get("workflow") and path.is_file():
            name = next((ln[5:].strip().strip("\"'") for ln in path.read_text(encoding="utf-8").splitlines()
                         if ln.startswith("name:")), "")
            out[loop] = f"{hub}/{name}"
    return out


# --------------------------------------------------------------------------- #
# the evaluation
# --------------------------------------------------------------------------- #
def evaluate(rows: Sequence[dict[str, Any]], loops: Iterable[str], spend: Mapping[str, Spend],
             keys: Mapping[str, str]) -> list[Evaluation]:
    """One evaluation per loop, from outcome rows already cut to the period."""
    owners: dict[str, set[str]] = {}
    for r in rows:
        owners.setdefault(r["key"], set()).add(r["loop"])
    out = []
    for loop in loops:
        mine = [r for r in rows if r["loop"] == loop]
        n = learn.counts(mine)
        out.append(Evaluation(
            loop=loop, filed=len(mine), accepted=n["landed"], rejected=n["rejected"], stale=n["stale"],
            undecided=n["working"] + n["young"] + n["unread"] + n["bulk"], bulk_closed=n["bulk"],
            shared=sum(1 for r in mine if r["state"] == "landed" and len(owners[r["key"]]) > 1),
            spend=spend.get(keys[loop], Spend()) if loop in keys else None))
    return out


def _money(value: Decimal | None) -> float | None:
    return None if value is None else float(value.quantize(CENT))


def _spend_doc(s: Spend | None) -> dict[str, Any] | None:
    return None if s is None else {"runs": s.runs, "usd": _money(s.usd), "measured_share": s.measured_share}


def _loop_doc(e: Evaluation) -> dict[str, Any]:
    return {"loop": e.loop, "filed": e.filed, "accepted": e.accepted, "rejected": e.rejected, "stale": e.stale,
            "undecided": e.undecided, "bulk_closed": e.bulk_closed, "shared": e.shared,
            "success": None if e.success is None else dict(zip(("low", "high"), e.success)),
            "model_cost": _spend_doc(e.spend), "unit_cost_usd": _money(e.unit_cost_usd), "missing": e.missing}


def _source(name: str, as_of: dt.datetime | None, now: dt.datetime, limit: int | None) -> dict[str, Any]:
    age = None if as_of is None else round((now - as_of).total_seconds() / 86400, 1)
    return {"name": name, "as_of": None if as_of is None else as_of.strftime("%Y-%m-%dT%H:%M:%SZ"), "age_days": age,
            "limit_days": limit, "stale": age is not None and limit is not None and age > limit}


def report(root: Path | str = ROOT, *, periods: int = 2, loop: str = "", items: list[dict[str, Any]] | None = None,
           lake: Path | None = None, now: dt.datetime | None = None) -> dict[str, Any]:
    """The document every surface serves. Records that cannot be read are an answer (`available: false` and
    why), never an exception; a loop that does not exist raises learn.ConfigError."""
    root, now = Path(root), now or dt.datetime.now(dt.timezone.utc)
    fleet = learn.load_fleet(root)
    cfg = learn.load_config(fleet)
    if loop and loop not in cfg["loops"]:
        raise learn.ConfigError(f"no loop called {loop!r} in learning.loops (known: {', '.join(cfg['loops'])})")
    base: dict[str, Any] = {"schema": SCHEMA, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "advisory": True,
                            "cost_label": COST_LABEL}
    try:
        snapshots = read_snapshots(root, max(1, min(periods, MAX_PERIODS)))
        start, end = snapshots[-1].start, snapshots[0].end
        known = True
        if items is None:
            # As far back as `dash learn` reads, so a clean-up is recognised however short the period asked for.
            since = min(start, now - dt.timedelta(days=cfg["window_days"]))
            items, facts = learn.read_lake(lake or learn.lake_path(root), since)
            known = bool(facts["outcome_columns"])
    except (SpendError, learn.LakeError) as exc:
        return {**base, "available": False, "reason": str(exc), "loops": [], "no_outcomes": []}
    except sqlite3.Error as exc:
        return {**base, "available": False, "reason": f"the lake cannot be read ({exc})", "loops": [], "no_outcomes": []}

    # Marked over everything read, then cut: a clean-up closes outputs from many periods at once.
    rows = [r for r in learn.outcomes([dict(i, _outcomes_known=known) for i in items], cfg, now)
            if start <= r["created_at"] < end]
    spend: dict[str, Spend] = {}
    for snap in snapshots:
        for key, s in snap.spend.items():
            spend[key] = spend.get(key, Spend()) + s
    repo = identity.from_settings(fleet).repo or "bamr87/bamr87"
    keys = workflow_keys(root, cfg, repo.split("/")[-1])
    found = evaluate(rows, [loop] if loop else list(cfg["loops"]), spend, keys)

    days = sum((s.end - s.start).days for s in snapshots)
    floor = LISTED_USD_PER_MONTH * days / 30
    others = [] if loop else sorted(((k, s) for k, s in spend.items() if k not in keys.values() and s.usd >= floor),
                                    key=lambda kv: -kv[1].usd)
    slo = (((fleet.get("harness") or {}).get("sources") or {}).get("ai-usage") or {}).get("slo_days")
    source = _source("ai-usage", end, now, slo if isinstance(slo, int) else None)
    notes = []
    if len(snapshots) < periods:
        notes.append(f"{len(snapshots)} period(s) of spend could be read, not the {periods} asked for")
    if source["stale"]:
        notes.append(f"the spend record is {source['age_days']} days old (limit {slo}): these figures hold for the "
                     "stated period and say nothing about the days since")
    if not known:
        notes.append(f"the lake holds no outcomes yet: run `{learn.backfill_command(cfg)}`")
    mine = {r["key"]: r["state"] for r in rows if not loop or r["loop"] == loop}
    total = sum((e.spend for e in found if e.spend is not None), Spend())
    unread = sum((s for _, s in others), Spend())
    return {**base, "available": True,
            "period": {"start": start.strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d"), "days": days},
            "sources": [source], "loops": [_loop_doc(e) for e in found],
            "no_outcomes": [{"workflow": k, "model_cost": _spend_doc(s),
                             "reason": "nothing records whether its output helped"} for k, s in others],
            "totals": {"filed": len(mine), "accepted": sum(1 for s in mine.values() if s == "landed"),
                       "model_cost": _spend_doc(total), "no_outcomes_cost": _spend_doc(unread)},
            "notes": notes}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.0f}%"


def _usd(x: float | None) -> str:
    return "—" if x is None else f"${x:,.2f}"


def print_report(doc: Mapping[str, Any]) -> None:
    if not doc["available"]:
        print(f"no evaluation: {doc['reason']}")
        return
    p = doc["period"]
    print(f"what each loop achieved · outputs filed {p['start']} to {p['end']} · advisory, changes nothing")
    for note in doc["notes"]:
        print(f"  note: {note}")
    print(f"  {'loop':<30} {'paid runs':>9} {'model cost':>11} {'measured':>8} {'filed':>6} {'accepted':>8} "
          f"{'success':>10} {'per accepted':>12}")
    for lp in doc["loops"]:
        cost, ok = lp["model_cost"], lp["success"]
        rate = "—" if ok is None else _pct(ok["low"]) if ok["low"] == ok["high"] else f"{100 * ok['low']:.0f}–{_pct(ok['high'])}"
        spent = (f"{cost['runs']:>9} {_usd(cost['usd']):>11} {_pct(cost['measured_share']):>8}" if cost
                 else f"{'—':>9} {'—':>11} {'—':>8}")
        print(f"  {lp['loop']:<30} {spent} {lp['filed']:>6} {lp['accepted']:>8} {rate:>10} "
              f"{_usd(lp['unit_cost_usd']):>12}")
    for row in doc["no_outcomes"]:
        cost = row["model_cost"]
        print(f"  {row['workflow'][:30]:<30} {cost['runs']:>9} {_usd(cost['usd']):>11} {_pct(cost['measured_share']):>8} "
              f" {row['reason']}")
    t = doc["totals"]
    print(f"  {t['accepted']} of {t['filed']} outputs accepted, each counted once · "
          f"{_usd(t['model_cost']['usd'])} with outcomes, {_usd(t['no_outcomes_cost']['usd'])} without · {doc['cost_label']}")
    print("  per accepted = model cost only. A person's time and what a result is worth are not recorded, so no net gain.")


def add_arguments(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--periods", type=int, default=2, choices=range(1, MAX_PERIODS + 1), metavar="N",
                    help=f"how many 14-day spend snapshots to join, 1 to {MAX_PERIODS} (default 2)")
    ap.add_argument("--loop", default="", help="one loop of learning.loops")
    ap.add_argument("--json", action="store_true", help="print the document")


def main(args: argparse.Namespace) -> int:
    try:
        doc = report(periods=args.periods, loop=args.loop)
    except learn.ConfigError as exc:
        print(f"jev value: {exc}")
        return 2
    if args.json:
        print(json.dumps(doc, indent=1))
    else:
        print_report(doc)
    return 0 if doc["available"] else 1
