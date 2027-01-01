"""Finite capacity preview for one bucket. No I/O in plan(), no reservation or dispatch.

One resource ID denotes one supply pool in one base unit. Orders are already in
dispatch preference order. Requirements on the same route are simultaneous
constraints. For an alternative route, submit a separate scenario.
"""
from __future__ import annotations

import argparse
import json
import sys

SCHEMA = "fleet-capacity/v1"
MAX_INT = 2**53 - 1  # round trips through console JSON without rounding
MAX_ROWS = 128
MAX_ORDERS = 500


def _object(value, fields, label):
    if not isinstance(value, dict) or set(value) - set(fields.split()):
        raise ValueError(f"{label}: expected an object with only {fields}")
    return value


def _name(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 160 or not value.isprintable():
        raise ValueError(f"{label}: expected a nonempty printable string of at most 160 characters")
    return value.strip()


def _number(value, label, minimum=0):
    if type(value) is not int or not minimum <= value <= MAX_INT:
        raise ValueError(f"{label}: expected a whole number from {minimum} to {MAX_INT}")
    return value


def _rows(values, limit, label):
    if not isinstance(values, list) or not 1 <= len(values) <= limit:
        raise ValueError(f"{label}: expected 1 to {limit} rows")
    return values


def _pool(row, single):
    fields = "resource unit supply unavailable used committed advisory"
    _object(row, fields + (" perJob" if single else ""), "resource")
    name = _name(row.get("resource"), "resource")
    unit = _name(row.get("unit"), "unit")
    advisory = row.get("advisory", False)
    if type(advisory) is not bool:
        raise ValueError("advisory must be boolean")
    # Explicit null is an unknown meter. Never turn missing supply into zero or infinity.
    if "supply" not in row:
        raise ValueError("supply is required (null for unknown)")
    supply = row["supply"]
    if supply is not None:
        _number(supply, "supply")
    deductions = {k: _number(row.get(k, 0), k) for k in ("unavailable", "used", "committed")}
    claimed = _number(sum(deductions.values()), "total claims")
    balance = None if supply is None else supply - claimed
    return dict(resource=name, unit=unit, supply=supply, advisory=advisory, **deductions,
                balance=balance, demand=0, allocated=0, remaining=balance)


def _order(order, pools):
    _object(order, "id quantity accepted cancelled receipts requirements", "order")
    key = _name(order.get("id"), "order id")
    quantity = _number(order.get("quantity"), "quantity")
    credits = {k: _number(order.get(k, 0), k) for k in ("accepted", "cancelled", "receipts")}
    needed = _number(quantity - sum(credits.values()), "open quantity")
    rates = order.get("requirements")
    if not isinstance(rates, dict) or not rates or not rates.keys() <= pools.keys():
        raise ValueError("requirements must map known resource IDs to positive units per job")
    limits = {}
    unknown = []
    for name, rate in rates.items():
        _number(rate, "per-job requirement", 1)
        pool = pools[name]
        pool["demand"] = _number(pool["demand"] + needed * rate, "aggregate demand")
        if pool["advisory"]:
            continue
        if pool["remaining"] is None:
            unknown.append(name)
        else:
            limits[name] = max(0, pool["remaining"]) // rate
    if not limits and not unknown:
        raise ValueError("each order requires a non-advisory resource")
    feasible = min(needed, *limits.values()) if limits else 0
    if unknown and needed:
        feasible = 0  # unplanned pending evidence, not a finding of zero capacity
        status = "unknown"
    else:
        status = "full" if feasible == needed else "partial" if feasible else "deferred"
    limiting = [k for k, n in limits.items() if n == feasible] if status in ("partial", "deferred") else []
    for name, rate in rates.items():
        pool = pools[name]
        pool["allocated"] += feasible * rate
        if pool["remaining"] is not None:
            pool["remaining"] -= feasible * rate
    return dict(id=key, quantity=quantity, **credits, needed=needed, feasible=feasible,
                remaining=needed - feasible, status=status, limiting=limiting, unknown=unknown)


def plan(scenario: dict) -> dict:
    """Plan a single batch or multiple ordered demands against the same uncommitted supply."""
    _object(scenario, "schema period quantity resources orders", "scenario")
    if scenario.get("schema", SCHEMA) != SCHEMA:
        raise ValueError(f"expected {SCHEMA}")
    period = _name(scenario.get("period", "scenario"), "period")
    single = "quantity" in scenario
    if single == ("orders" in scenario):
        raise ValueError("specify exactly one of quantity or orders")
    pools = {}
    rates = {}
    names = set()
    for row in _rows(scenario.get("resources"), MAX_ROWS, "resources"):
        pool = _pool(row, single)
        name = pool["resource"]
        if name.casefold() in names:
            raise ValueError("duplicate resource ID")
        names.add(name.casefold())
        pools[name] = pool
        if single:
            rates[name] = _number(row.get("perJob"), "perJob", 1)
    orders = ([dict(id="batch", quantity=scenario["quantity"], requirements=rates)] if single
              else _rows(scenario["orders"], MAX_ORDERS, "orders"))
    results = [_order(order, pools) for order in orders]
    if len({r["id"] for r in results}) != len(results):
        raise ValueError("duplicate order ID")
    for name, pool in pools.items():
        claims = pool["unavailable"] + pool["used"] + pool["committed"]
        _number(claims + pool["demand"], "total load")
        net = pool["balance"]
        pool["shortfall"] = None if net is None else max(0, pool["demand"] - net)
        if single:
            pool["perJob"] = rates[name]
            pool["jobs"] = None if net is None else max(0, net) // rates[name]
    result = dict(schema=SCHEMA, advisoryOnly=True, period=period, rows=list(pools.values()), orders=results)
    if single:
        result.update({k: results[0][k] for k in ("feasible", "remaining", "limiting", "status", "unknown")})
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Preview one fleet-capacity/v1 JSON scenario from stdin.")
    parser.parse_args(argv)
    try:
        result = plan(json.load(sys.stdin))
    except (ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
