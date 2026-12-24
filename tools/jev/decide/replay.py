"""
File: tools/jev/decide/replay.py
Description: Replay this machine's past Claude Code sessions through the same `observe` the
             hook calls, and write nothing: how many transactions there were, how many got
             a decision, how often it would have spoken, how long a decision takes, and
             whether any record would have carried text it must not. Run it after a rule
             changes, before the change ships.
Usage: python3 -m tools.jev decide replay [--days N] [--json]
Dependencies: the standard library only.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from collections.abc import Iterator, Mapping
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from . import engine, journal
from .skills import Router, load

TRANSCRIPTS = Path.home() / ".claude" / "projects"
_INJECTED = re.compile(r"<(ide_\w+|system-reminder)>.*?</\1>", re.S)
#: A user row that no person or program sent as a request: a command's echo, an interruption, a summary.
_NOT_A_PROMPT = ("<", "[Request", "This session is being")
_HEX = re.compile(r"[0-9a-f]{16}|")
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
_RULE = re.compile(r"(?:prompt|command)\.[a-z-]+")
LABELS = frozenset({"", "shell", "mcp", "other", *(n for n, _ in engine._COMMANDS), *engine._TOOLS.values()})


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def events(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """(a stable id, the event a hook would have received) for each transaction in one transcript."""
    calls: dict[str, tuple[str, Any]] = {}
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"type":"user"' not in line and '"tool_use"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            content = (row.get("message") or {}).get("content")
            base = {"session_id": row.get("sessionId") or path.stem}
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            for b in blocks:
                if b.get("type") == "tool_use":
                    calls[str(b.get("id"))] = (str(b.get("name")), b.get("input"))
                elif b.get("type") == "tool_result" and str(b.get("tool_use_id")) in calls:
                    ref = str(b["tool_use_id"])
                    tool, given = calls[ref]
                    answer = row.get("toolUseResult")
                    raw = b.get("content")
                    text = raw if isinstance(raw, str) else _text(raw)
                    event = {**base, "tool_name": tool, "tool_input": given}
                    if b.get("is_error"):
                        yield ref, {**event, "hook_event_name": "PostToolUseFailure", "error": text}
                    else:
                        yield ref, {**event, "hook_event_name": "PostToolUse",
                                    "tool_response": answer if isinstance(answer, dict) else text}
            if row.get("type") == "user" and not row.get("isMeta") and not row.get("isSidechain"):
                text = _INJECTED.sub("", _text(content)).strip()
                if text and not text.startswith(_NOT_A_PROMPT):
                    yield str(row.get("uuid")), {**base, "hook_event_name": "UserPromptSubmit", "prompt": text}


def strays(record: Mapping[str, Any], names: frozenset[str]) -> list[str]:
    """The record's values that are not a size, a digest, a time or one of our own words: there must be none."""
    checks = {"at": bool(_TIME.fullmatch(str(record["at"]))), "session": bool(_HEX.fullmatch(record["session"])),
              "key": bool(_HEX.fullmatch(record["key"])), "kind": record["kind"] in engine.KINDS,
              "to": record["to"] in engine.DELEGATES, "rule": bool(_RULE.fullmatch(record["rule"])),
              "label": record["label"] in LABELS, "skills": set(record["skills"]) <= names,
              "ok": isinstance(record["ok"], bool), "spoke": isinstance(record["spoke"], bool),
              "in": isinstance(record["in"], int), "out": isinstance(record["out"], int)}
    return [k for k in record if not checks.get(k)]


def _one(job: tuple[Path, Path]) -> list[tuple[str, dict[str, Any] | None, float, list[str]]]:
    path, root = job
    router = Router(load(root))
    names = frozenset(s.name for s in router.skills)
    out: list[tuple[str, dict[str, Any] | None, float, list[str]]] = []
    try:
        for ref, event in events(path):
            start = time.perf_counter()
            seen = journal.observe(event, lambda: router)
            took = (time.perf_counter() - start) * 1000
            if seen is None:
                out.append((ref, None, took, []))
                continue
            out.append((ref, seen.record, took, strays(seen.record, names)))
    except OSError:
        return out
    return out


def replay(root: Path, transcripts: Path = TRANSCRIPTS, days: int = 0, workers: int = 4) -> dict[str, Any]:
    """The summary of every past transaction, each counted once though a resumed session copies its history."""
    since = time.time() - days * 86400 if days else 0.0
    paths = sorted((p for p in transcripts.rglob("*.jsonl") if p.stat().st_mtime >= since),
                   key=lambda p: -p.stat().st_size)
    seen: set[str] = set()
    records: list[dict[str, Any]] = []
    times: list[float] = []
    stray: Counter[str] = Counter()
    undecided = 0
    with ProcessPoolExecutor(max_workers=min(workers, os.cpu_count() or 1)) as pool:
        for rows in pool.map(_one, ((p, root) for p in paths)):
            for ref, record, took, bad in rows:
                if ref in seen:
                    continue
                seen.add(ref)
                times.append(took)
                stray.update(bad)
                if record is None:
                    undecided += 1
                else:
                    records.append(record)
    times.sort()

    def at(share: float) -> float | None:
        return round(times[min(len(times) - 1, int(len(times) * share))], 3) if times else None

    return {**journal.summary(records), "transcripts": len(paths), "undecided": undecided,
            "fields_with_foreign_text": dict(stray), "decision_ms": {"p50": at(0.5), "p95": at(0.95), "max": at(1.0)}}


def print_replay(doc: Mapping[str, Any]) -> None:
    journal.print_summary(doc)
    ms = doc["decision_ms"]
    print(f"\n{doc['transcripts']} transcripts read, nothing written. Without a decision: {doc['undecided']}. A decision took "
          f"{ms['p50']} ms (median), {ms['p95']} ms (95th percentile), {ms['max']} ms at most, before the hook's own start.")
    bad = doc["fields_with_foreign_text"]
    print("Records that would have carried text: " + (", ".join(f"{k} {n}" for k, n in bad.items()) if bad else "none") + ".")
