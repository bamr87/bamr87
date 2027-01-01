"""Resource master and append-only measurement journal for advisory planning."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import capacity

UTC = timezone.utc
TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def _units(value, scale=1):
    if type(value) not in (int, float):
        return None
    try:
        n = Decimal(str(value)) * scale
        if n.is_finite() and 0 <= n <= capacity.MAX_INT and n == int(n):
            return int(n)
    except InvalidOperation:
        pass
    return None


def _time(raw):
    try:
        dt = datetime.fromisoformat(str(raw).replace(" UTC", "+00:00"))
        return dt.astimezone(UTC) if dt.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _obj(value):
    return value if isinstance(value, dict) else {}


def readings(actions, registry, ai, nodes, now=None):
    """Normalize authoritative meters only. A window or gauge replaces its prior reading."""
    now = now or datetime.now(UTC)
    rows = []
    actions, registry, ai, nodes = map(_obj, (actions, registry, ai, nodes))

    def add(key, label, unit, owner, source, stamp, period, basis, value, supply=None,
            quality="reported", ttl=36 * 3600):
        at = _time(stamp)
        if not at or at > now or not period or value is None:
            quality, value, supply = "unknown", None, None
        stale = bool(at and (now - at).total_seconds() > ttl)
        rows.append(dict(resource=key, label=label, unit=unit, owner=owner, source=source,
                         observed=at.isoformat() if at else None, period=period, basis=basis,
                         value=value, supply=supply, quality=quality, stale=stale, revision=1))

    billing = _obj(actions.get("billing"))
    trend = _obj(_obj(registry.get("trends")).get("actions_minutes"))
    stamp = actions.get("generated_at")
    at = _time(stamp)
    month = billing.get("this_month")
    valid = (at and month == at.strftime("%Y-%m") and billing.get("scope") == "account"
             and billing.get("fetched_at") == at.date().isoformat())
    used = _units(billing.get("minutes_this_month")) if valid else None
    config_at = _time(registry.get("generated_at"))
    matched = (valid and config_at and config_at <= now and config_at.date() == at.date()
               and trend.get("source") == "billing" and _units(trend.get("billed_this_month")) == used)
    add("actions.billed", "Actions billed", "minutes", "GitHub account", "actions_usage.yml",
        stamp, month if valid else None, "month to date", used,
        _units(trend.get("budget_monthly")) if matched else None)
    rows[-1]["ceilingAt"] = config_at.isoformat() if matched else None
    rows[-1]["stale"] |= month != now.strftime("%Y-%m")

    def window(doc):
        days = _units(doc.get("window_days"))
        return f"rolling {days} days" if days else None

    totals = _obj(actions.get("totals"))
    partial = any(totals.get(k) for k in ("sampled", "truncated", "runs_missed"))
    add("actions.jobs", "Runner time", "seconds", "GitHub runners", "actions_usage.yml",
        stamp, window(actions), "job time",
        _units(totals.get("total_min"), 60) if actions.get("minutes_basis") == "job-minutes" else None,
        quality="partial" if partial else "reported")
    repos = ai.get("by_repo")
    repos = repos if isinstance(repos, list) else []
    names = [str(_obj(r).get("repo") or "").strip().casefold() for r in repos]
    for key in TOKENS:
        counts = [_units(_obj(r).get(key)) for r in repos]
        ok = names and all(names) and len(set(names)) == len(names) and None not in counts
        add("ai." + key, key.replace("_", " ").capitalize(), "tokens", "Fleet CI", "ai_usage.yml",
            ai.get("generated"), window(ai), "reported usage", _units(sum(counts)) if ok else None,
            quality="partial" if _obj(ai.get("totals")).get("ci_unpriced_runs") else "reported")
    for key, label, quality in (("ci_cost_usd", "Measured", "reported"),
                                ("ci_estimated_usd", "Estimated", "estimated")):
        add("ai." + key, label + " API equivalent", "USD cents", "Fleet CI", "ai_usage.yml",
            ai.get("generated"), window(ai), "API equivalent only",
            _units(_obj(ai.get("totals")).get(key), 100), quality=quality)
    for node in nodes.get("nodes") or []:
        node = _obj(node)
        name = node.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        up = (node.get("enabled") is True and node.get("probed") is True
              and node.get("reachable") is True and node.get("status") == "up")
        for field, label in (("mem_available", "Free RAM"), ("disk_free", "Free disk")):
            value = _units(_obj(node.get("capacity")).get(field)) if up else None
            add(f"node.{name}.{field}", name + " · " + label, "bytes", name, "nodes.status_doc",
                nodes.get("generated_at"), "instant", "free gauge", value, value, ttl=120)
    return rows


def record(path: Path, rows):
    """Serialize imports. Identity is resource and source instant, never the polling time."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS master(
            resource TEXT, revision INTEGER, definition TEXT, PRIMARY KEY(resource, revision))""")
        db.execute("""CREATE TABLE IF NOT EXISTS readings(
            seq INTEGER PRIMARY KEY, resource TEXT, observed TEXT, payload TEXT, delta INTEGER,
            recorded TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(resource, observed))""")
        result = []
        for row in rows:
            row = dict(row)
            result.append(row)
            definition = {k: row[k] for k in ("resource", "revision", "unit", "label", "owner", "source", "basis")}
            ref = row["resource"], row["revision"]
            db.execute("INSERT OR IGNORE INTO master VALUES(?,?,?)", (*ref, json.dumps(definition)))
            saved = db.execute("SELECT definition FROM master WHERE resource=? AND revision=?", ref).fetchone()
            if json.loads(saved[0]) != definition:
                raise ValueError("Resource definition changed without a new revision")
            if row["value"] is None:
                continue
            key, at = row["resource"], row["observed"]
            payload = json.dumps({k: v for k, v in row.items() if k != "stale"}, sort_keys=True)
            last = db.execute("SELECT observed,payload,seq FROM readings WHERE resource=? "
                              "ORDER BY observed DESC LIMIT 1", (key,)).fetchone()
            delta = None
            if last:
                if at < last[0] or (at == last[0] and payload != last[1]):
                    row.update(quality="conflict", value=None, supply=None)
                    continue
                if at == last[0]:
                    row["entry"] = last[2]
                    continue
                prev = json.loads(last[1])
                if (row["basis"] == "month to date" and row["period"] == prev["period"]
                        and row["revision"] == prev["revision"]):
                    delta = row["value"] - prev["value"]
            row["entry"] = db.execute(
                "INSERT INTO readings(resource,observed,payload,delta) VALUES(?,?,?,?)",
                (key, at, payload, delta)).lastrowid
        history = [dict(json.loads(data), entry=seq, delta=delta, recorded=recorded + " UTC")
                   for seq, data, delta, recorded in db.execute(
                       "SELECT seq,payload,delta,recorded FROM readings ORDER BY seq DESC LIMIT 100")]
        master = [json.loads(d) for d, in db.execute("SELECT definition FROM master ORDER BY resource,revision")]
    return dict(schema="fleet-resources/v1", advisoryOnly=True, master=master, resources=result, entries=history)


def preview(row, quantity, per_job, allowance=None):
    """Single-meter as-of analysis. Only use a hypothetical allowance for unbounded counters."""
    if row["value"] is None:
        raise ValueError("No reliable measurement")
    supply = row["supply"]
    if allowance is not None:
        if supply is not None:
            raise ValueError("Cannot replace recorded supply")
        supply = allowance
    pool = dict(resource=row["resource"], unit=row["unit"], supply=supply,
                used=0 if row["basis"] == "free gauge" else row["value"], perJob=per_job)
    result = capacity.plan(dict(period=row["period"], quantity=quantity, resources=[pool]))
    result.update(observed=row["observed"], quality=row["quality"], stale=row["stale"],
                  entry=row.get("entry"), hypothetical=allowance is not None)
    return result


def replay(path, request):
    """Preview a pinned journal entry, without polling or modifying the ledger."""
    if set(request) - {"entry", "quantity", "perJob", "allowance"}:
        raise ValueError("Unexpected preview field")
    entry = request.get("entry")
    if type(entry) is not int or not 1 <= entry <= capacity.MAX_INT:
        raise ValueError("Invalid entry number")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        saved = db.execute("SELECT payload FROM readings WHERE seq=?", (entry,)).fetchone()
    if not saved:
        raise ValueError("Entry not found")
    row = json.loads(saved[0])
    at, now = _time(row["observed"]), datetime.now(UTC)
    gauge = row["basis"] == "free gauge"
    stale = (now - at).total_seconds() > (120 if gauge else 36 * 3600)
    if row["basis"] == "month to date":
        stale |= row["period"] != now.strftime("%Y-%m")
    return preview(dict(row, entry=entry, stale=stale), request.get("quantity"),
                   request.get("perJob"), request.get("allowance"))
