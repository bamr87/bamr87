#!/usr/bin/env python3
"""
runs_listing — one repo's GitHub Actions run window, listed once.

`list_window_runs` lists every run CREATED in a date range, splitting the range
whenever it reaches GitHub's 1,000-result listing cap, and reports what it
could not list (`truncated`, `runs_missed`, `error`). `dash-gen actions`
(actions_analytics) lists the fleet's window with it and writes what it listed
to .dash-lake/actions_runs_listing.json (runs_listing_payload /
write_runs_listing); `dash-gen ai-usage` (ai_usage_collector) reads that file
back (read_runs_listing) instead of listing the same window again (#1087).

Split out of actions_analytics.py, which re-exports every name here, so the
analytics module stays under the architecture contract's line limit.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

RUNS_LISTING_SCHEMA = "actions-runs-listing/v1"
# Only what ai_usage_collector.collect_ci reads from a run.
RUNS_LISTING_FIELDS = ("id", "status", "conclusion", "path", "name", "event", "created_at",
                       "updated_at", "run_attempt", "html_url", "logs_url")

# Listing. A `created`-filtered run listing returns at most 1,000 results, and
# its `total_count` saturates (2,500 for the hub's 14 days, which held 2,994),
# so a range at or above the cap is split in half until each half is under it.
LIST_CAP = 1000
MIN_SPLIT_SECONDS = 600     # a 10-minute range at the cap is reported truncated, not split


def as_utc(value: dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def iso_z(value: dt.datetime) -> str:
    return as_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_window_runs(api, nwo: str, start: dt.datetime, end: dt.datetime,
                     max_runs: int = 0) -> dict:
    """Every run CREATED in [start, end], paged by date range — no silent cap.

    A `created`-filtered listing returns at most LIST_CAP results and its
    `total_count` saturates, so a range at or above the cap is split in half
    (newest half first) until each piece is under it. What still cannot be
    listed — a `max_runs` cap, an API error, a 10-minute range with 1,000 runs
    in it — is REPORTED: `truncated: true` and `runs_missed` (GitHub's count
    minus what was listed; a range that errored before its count is known
    makes `runs_missed` a lower bound, `error` says which).
    """
    out = {"runs": [], "in_window": 0, "truncated": False, "runs_missed": 0, "error": None}
    seen: set[int] = set()
    stack = [(as_utc(start), as_utc(end))]
    while stack:
        a, b = stack.pop()
        capped = bool(max_runs) and len(out["runs"]) >= max_runs
        params = {"created": f"{iso_z(a)}..{iso_z(b)}", "per_page": 1 if capped else 100, "page": 1}
        try:
            first = api.get(f"/repos/{nwo}/actions/runs", params, kind="list")
        except Exception as exc:  # noqa: BLE001 - reported, never fatal
            out["truncated"] = True
            out["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
            continue
        total = int(first.get("total_count") or 0)
        if total >= LIST_CAP and (b - a).total_seconds() > MIN_SPLIT_SECONDS:
            mid = a + (b - a) / 2
            mid = mid.replace(microsecond=0)
            stack.append((a, mid))                                  # older half: popped second
            stack.append((mid + dt.timedelta(seconds=1), b))        # newer half: popped first
            continue
        out["in_window"] += total
        got = [] if capped else list(first.get("workflow_runs") or [])
        page = 1
        batch = got
        while (batch and len(got) < min(total, LIST_CAP) and len(batch) == 100
               and not (max_runs and len(out["runs"]) + len(got) >= max_runs)):
            page += 1
            try:
                data = api.get(f"/repos/{nwo}/actions/runs",
                               {**params, "per_page": 100, "page": page}, kind="list")
            except Exception as exc:  # noqa: BLE001
                out["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
                break
            batch = data.get("workflow_runs") or []
            got += batch
        if max_runs:
            got = got[: max(0, max_runs - len(out["runs"]))]
        for run in got:
            if run.get("id") not in seen:
                seen.add(run.get("id"))
                out["runs"].append(run)
        if total > len(got):
            out["truncated"] = True
            out["runs_missed"] += total - len(got)
    return out


def runs_listing_payload(listings: dict[str, dict], window_start: dt.datetime,
                         window_end: dt.datetime, max_runs: int = 0) -> dict:
    """The per-repo window listings, trimmed to RUNS_LISTING_FIELDS, as the
    JSON `dash-gen ai-usage --runs-listing` reuses. `listings` maps owner/repo
    to a list_window_runs result."""
    return {
        "schema": RUNS_LISTING_SCHEMA,
        "window_start": iso_z(as_utc(window_start)),
        "window_end": iso_z(as_utc(window_end)),
        "max_runs": int(max_runs or 0),
        "repos": {
            nwo: {"in_window": listing["in_window"], "truncated": bool(listing["truncated"]),
                  "runs_missed": listing["runs_missed"], "error": listing["error"],
                  "runs": [{k: run.get(k) for k in RUNS_LISTING_FIELDS} for run in listing["runs"]]}
            for nwo, listing in listings.items()
        },
    }


def write_runs_listing(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")))
    tmp.replace(path)


def hand_off_runs_listing(path: Path, payload: dict) -> bool:
    """Write the listing for `ai-usage`, or warn and go on: the hand-off only
    saves that step a second listing, so a full disk or a bad path must not
    cost this sweep its job cache and its snapshot."""
    try:
        write_runs_listing(path, payload)
    except OSError as exc:
        print(f"::warning::runs listing not written to {path} ({exc}); ai-usage will list the window live")
        return False
    sys.stderr.write(f"Runs listing: {len(payload['repos'])} repos -> {path}\n")
    return True


def read_runs_listing(path: Path | None) -> dict | None:
    """The listing file, or None when it is absent, unreadable or another schema."""
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != RUNS_LISTING_SCHEMA:
        return None
    return data
