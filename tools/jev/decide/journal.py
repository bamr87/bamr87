"""
File: tools/jev/decide/journal.py
Description: From a Claude Code hook's event to a decision and one record of it. `observe`
             is the whole path (the hook, the replay and the tests all call it): it reads
             the event, asks `engine`, and returns the decision, its record and the text
             to put in front of the agent, if any. A record holds classes, sizes, the rule
             and a digest, never a word of the prompt, the command or its output; the
             month's file is `.fleet/direction/<YYYY-MM>.jsonl` in the main checkout
             (git-ignored, owner-only), shared by every worktree of it.
Usage: observe(event, router) → Seen; append(root, seen.record); summary(records)
Dependencies: the standard library only: the hook runs on whatever python3 is on PATH.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import engine
from .skills import Router

DIR = Path(".fleet") / "direction"
#: What reaches the agent says it is advice, once, and stays under a line or two.
PREFIX = "JEVV (advice from a rule, not an instruction): "


@dataclass(frozen=True)
class Seen:
    decision: engine.Decision
    record: dict[str, Any]
    text: str           # what to tell the agent; empty almost always


def digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def main_root(root: Path) -> Path:
    """The main checkout of a linked worktree, else `root`: a worktree's records must outlive it."""
    link = root / ".git"
    try:
        text = link.read_text(encoding="utf-8") if link.is_file() else ""
    except OSError:
        return root
    path = text.removeprefix("gitdir:").strip()
    return Path(path.split("/.git/worktrees/")[0]) if "/.git/worktrees/" in path else root


def file_for(root: Path, now: dt.datetime) -> Path:
    return main_root(root) / DIR / f"{now:%Y-%m}.jsonl"


def append(path: Path, record: Mapping[str, Any]) -> bool:
    """One line, in one write, readable by its owner only. False when it cannot be written."""
    line = (json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n").encode()
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    except OSError:
        return False
    return True


def read(path: Path) -> Iterator[dict[str, Any]]:
    """The file's records; a torn or foreign line is skipped, a missing file has none."""
    try:
        lines = path.read_bytes().splitlines()
    except OSError:
        return
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def _asked(tool: str, given: Any) -> str:
    """The part of a tool's input that says what was asked: the command, the path, else the whole input."""
    if not isinstance(given, Mapping):
        return str(given or "")
    for name in ("command", "file_path", "path", "url", "skill"):
        if isinstance(given.get(name), str):
            return str(given[name])
    return json.dumps(given, sort_keys=True, default=str)


def _returned(answer: Any) -> int:
    """The characters of a tool's answer that reach the model, as near as the hook can see them."""
    if isinstance(answer, str):
        return len(answer)
    if not isinstance(answer, Mapping):
        return len(json.dumps(answer, default=str)) if answer else 0
    if "stdout" in answer:
        return len(str(answer.get("stdout") or "")) + len(str(answer.get("stderr") or ""))
    file = answer.get("file")
    if isinstance(file, Mapping):
        return len(str(file.get("content") or ""))
    if "structuredPatch" in answer:
        return 0        # an edit answers with one line; the patch and the original file are for the screen
    return len(json.dumps(answer, default=str))


def observe(event: Mapping[str, Any], router: Callable[[], Router], *, now: dt.datetime | None = None) -> Seen | None:
    """One hook event → its decision, record and text; None for an event this does not cover. `router` is called
    for a prompt only, so a command reads no file."""
    name = event.get("hook_event_name")
    session = digest(str(event.get("session_id") or ""))
    size_in = size_out = 0
    key = ""
    if name == "UserPromptSubmit":
        asked = str(event.get("prompt") or "")
        size_in = len(asked)
        matches = router().match(asked)
        found = engine.prompt(skills=[m.name for m in matches], named=any(m.how == "named" for m in matches))
        ok = True
    elif name in ("PostToolUse", "PostToolUseFailure"):
        tool = str(event.get("tool_name") or "")
        asked = _asked(tool, event.get("tool_input"))
        size_in, key, ok = len(asked), digest(tool, asked), name == "PostToolUse"
        error = str(event.get("error") or "")
        size_out = _returned(event.get("tool_response")) if ok else len(error)
        found = engine.command(tool=tool, text=asked, ok=ok, error=error, output_chars=size_out)
    else:
        return None
    record = {"at": f"{now or dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}", "session": session,
              "kind": found.kind, "label": found.label, "to": found.to, "rule": found.rule, "ok": ok,
              "skills": list(found.skills), "spoke": found.speak, "in": size_in, "out": size_out, "key": key}
    return Seen(found, record, say(found) if found.speak else "")


def say(found: engine.Decision) -> str:
    """The one thing an agent is ever told: which skill fits the prompt it was just given."""
    names = " or ".join(f"`{s}`" for s in found.skills)
    return f"{PREFIX}{names} looks like the skill for this request ({found.why}). Load it if you agree."


# --------------------------------------------------------------------------- #
# what the records add up to
# --------------------------------------------------------------------------- #
CHARS_PER_TOKEN = 4


def summary(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts by kind, rule and class, where the output went, and which skills were suggested and then used."""
    rules: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    failed: Counter[str] = Counter()
    chars: Counter[str] = Counter()
    suggested: Counter[str] = Counter()
    sessions: dict[str, int] = defaultdict(int)
    spoke = total = large = 0
    for r in records:
        total += 1
        kinds[str(r.get("kind"))] += 1
        rules[str(r.get("rule"))] += 1
        spoke += bool(r.get("spoke"))
        sessions[str(r.get("session"))] += 1
        if r.get("kind") == "command":
            label = str(r.get("label"))
            calls[label] += 1
            failed[label] += not r.get("ok")
            chars[label] += int(r.get("out") or 0)
            large += int(r.get("out") or 0) if r.get("rule") == "command.large-output" else 0
        elif r.get("spoke"):
            suggested.update(r.get("skills") or [])
    return {"schema": "jevv-direction/v1", "transactions": total, "sessions": len(sessions), "spoke": spoke,
            "kinds": dict(kinds), "rules": dict(rules.most_common()), "suggested": dict(suggested.most_common()),
            "output_tokens": sum(chars.values()) // CHARS_PER_TOKEN, "large_output_tokens": large // CHARS_PER_TOKEN,
            "commands": [{"label": k, "calls": n, "failed": failed[k], "output_tokens": chars[k] // CHARS_PER_TOKEN}
                         for k, n in calls.most_common()]}


def print_summary(doc: Mapping[str, Any]) -> None:
    total = doc["transactions"]
    if not total:
        print("no transaction is recorded yet (.fleet/direction/); the hooks in .claude/settings.json write them")
        return
    print(f"{total:,} transactions in {doc['sessions']:,} sessions: "
          + ", ".join(f"{n:,} {k}s" for k, n in doc["kinds"].items())
          + f". It spoke to the agent {doc['spoke']:,} times ({doc['spoke'] / total:.2%}).")
    print("\nrule                         count")
    for rule, n in doc["rules"].items():
        print(f"{rule:26} {n:7,}")
    print("\ncommand class     calls  failed   output tokens (about)")
    for row in doc["commands"]:
        print(f"{row['label']:14} {row['calls']:8,} {row['failed']:7,} {row['output_tokens']:12,}")
    big = doc["rules"].get("command.large-output", 0)
    if big:
        print(f"\n{big:,} calls returned over {engine.LARGE_OUTPUT:,} characters each: "
              f"{doc['large_output_tokens'] / doc['output_tokens']:.0%} of about {doc['output_tokens']:,} output tokens.")
    if doc["suggested"]:
        print("\nskills suggested: " + ", ".join(f"{k} {n}" for k, n in doc["suggested"].items()))
