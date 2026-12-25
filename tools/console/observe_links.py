"""What an agent session is connected to, and how its work splits.

agents_observe.py folds a session's events into what it did. This module answers what that work belongs to:

  refs_of     the pull requests and issues a session opened, merged, changed or read
  parents_of  which agent started which subagent; lineage() orders them as a tree with rolled-up cost
  run_of      the harness run that started the session (`dash ai run`, a loop attempt), from this node's ledger
  traces_of   its traces in Phoenix
  cost_days   what its prompts cost on each day

A link is only made from an exact match: a URL a tool returned, a repo and number a call named, or the session's
own id. A branch name, a number in a prompt or a time that fits proves nothing, so it is left out. Everything
here reads; nothing writes.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import core
import telemetry_query

HOW = ("opened", "merged", "changed", "read")       # strongest first: a pull request opened and then read was opened
MAX_REFS = 40
MAX_FANOUT = 8
SEVERAL = "several models"
LAUNCHERS = ("Agent", "Task")

GH_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/(pull|issues)/(\d+)")
# One gh command where a shell would run one, and its arguments up to whatever ends it.
GH_CMD = re.compile(r"(?:^|[;&|(])[ \t]*(?:[A-Z_]+=\S*[ \t]+)*gh[ \t]+(pr|issue)[ \t]+([a-z-]+)([^\n;&|)]*)", re.M)
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?^\s*\1\b", re.S | re.M)      # text a command is given, not run
GH_REPO = re.compile(r"(?:-R|--repo)[=\s]+['\"]?([\w.-]+/[\w.-]+)")
GH_VERBS = {**dict.fromkeys(("edit", "comment", "close", "reopen", "review", "ready", "update-branch"), "changed"),
            **dict.fromkeys(("view", "diff", "checks"), "read"), "merge": "merged"}
# The GitHub MCP server's tools, whatever prefix a runtime gives them.
MCP_TOOLS = {"merge_pull_request": ("pull", "merged"), "update_pull_request": ("pull", "changed"),
             "update_pull_request_branch": ("pull", "changed"), "pull_request_review_write": ("pull", "changed"),
             "pull_request_read": ("pull", "read"), "add_issue_comment": ("issues", "changed"),
             "issue_write": ("issues", "changed"), "issue_read": ("issues", "read")}
MCP_NEW = {"create_pull_request": "pull", "issue_write": "issues"}


def _said(payload: dict) -> str:
    """What a tool returned, as text."""
    said = payload.get("tool_response")
    if isinstance(said, dict) and isinstance(said.get("stdout"), str):
        return said["stdout"]
    return said if isinstance(said, str) else json.dumps(said, ensure_ascii=False, default=str)


def _given(payload: dict) -> dict:
    given = payload.get("tool_input")
    return given if isinstance(given, dict) else {}


def _from_shell(command: str, payload: dict):
    if "gh" not in command:
        return
    # gh prints a new address on a line of its own. That line is the proof, so the call may sit in a script the
    # command wrote and ran; any other address in the output is only mentioned.
    made = set(re.findall(r"\bgh\s+(pr|issue)\s+create\b", command))
    for ln in _said(payload).splitlines() if made else ():
        if (m := GH_URL.fullmatch(ln.strip())) and {"pull": "pr", "issues": "issue"}[m[2]] in made:
            yield m[1], m[2], int(m[3]), "opened"
    for kind, verb, rest in GH_CMD.findall(HEREDOC.sub("", command)):
        how = GH_VERBS.get(verb)
        if not how or (how == "merged" and "--auto" in rest):       # --auto asks for a merge that may never come
            continue
        if m := GH_URL.search(rest):
            yield m[1], m[2], int(m[3]), how
        elif (repo := GH_REPO.search(rest)) and (n := re.search(r"(?:^|\s)#?(\d{1,7})(?=\s|$)", rest)):
            yield repo[1], "pull" if kind == "pr" else "issues", int(n[1]), how


def _from_mcp(tool: str, payload: dict):
    name = tool.rsplit("__", 1)[-1]
    asked = _given(payload)
    number = next((asked[k] for k in ("pullNumber", "pull_number", "issue_number") if asked.get(k)), None)
    if name in MCP_NEW and not number:
        if m := GH_URL.search(_said(payload)):
            yield m[1], m[2], int(m[3]), "opened"
        return
    if name not in MCP_TOOLS or not str(number or "").isdigit() or not (asked.get("owner") and asked.get("repo")):
        return
    kind, how = MCP_TOOLS[name]
    if how == "merged" and not re.search(r'merged\\?"\s*:\s*true', _said(payload)):
        return
    yield f"{asked['owner']}/{asked['repo']}", kind, int(number), how


def refs_of(events: list[dict]) -> dict:
    """The pull requests and issues a session acted on: everything it `did` to each, and `how`, the strongest of it.
    The strongest link comes first, and the newest of each kind."""
    found: dict[tuple[str, int], dict] = {}
    for at, e in enumerate(events):
        p = e.get("payload") or {}
        if e.get("hookName") != "PostToolUse" or not isinstance(p, dict):
            continue
        command = _given(p).get("command") or _given(p).get("cmd")
        for repo, kind, number, how in (_from_shell(command, p) if isinstance(command, str)
                                        else _from_mcp(str(p.get("tool_name") or ""), p)):
            ref = found.setdefault((repo.lower(), number), {"repo": repo, "number": number, "kind": kind, "did": set()})
            ref["at"] = at
            ref["did"].add(how)
            if kind == "pull":          # GitHub answers for a pull request under /issues/ too
                ref["kind"] = kind
    for r in found.values():
        r["did"] = sorted(r["did"], key=HOW.index)
        r["how"] = r["did"][0]
    rows = sorted(found.values(), key=lambda r: (HOW.index(r["how"]), -r["at"]))
    for r in rows:
        del r["at"]
        r["url"] = f"https://github.com/{r['repo']}/{r['kind']}/{r['number']}"
    return {"refs": rows[:MAX_REFS], "refs_omitted": max(0, len(rows) - MAX_REFS)}


def parents_of(events: list[dict], stats: dict) -> dict[str, str]:
    """{subagent id: the agent that started it}, from the Agent call that launched it."""
    asked: dict[str, str] = {}
    parents: dict[str, str] = {}
    for e in events:
        p = e.get("payload") or {}
        if not isinstance(p, dict) or p.get("tool_name") not in LAUNCHERS:
            continue
        by = str(e.get("agentId") or "")
        if p.get("tool_use_id"):
            asked[str(p["tool_use_id"])] = by
        said = p.get("tool_response")
        if isinstance(said, dict) and said.get("agentId"):
            parents[str(said["agentId"])] = by
    for s in stats.get("subagents") or []:
        if isinstance(s, dict) and s.get("agentId") and (by := asked.get(str(s.get("toolUseId") or ""))):
            parents.setdefault(str(s["agentId"]), by)
    return parents


def lineage(rows: list[dict], parents: dict[str, str], whole: dict, own_tools: int) -> list[dict]:
    """A session's agents in tree order: `parent` (null when no launch was recorded), `depth`, and `with_children`,
    what an agent and every agent under it did together. A sum with an unknown part is null, not a smaller number.

    The store has no numbers for the main agent. `whole` is what the whole session did ({tool_calls, cost_usd,
    delegated_usd}): that is the main agent with its children, and its own cost is what the subagents did not spend.
    """
    ids = {r["id"] for r in rows}
    main = next((r["id"] for r in rows if r.get("main")), None)
    under: dict[str | None, list[dict]] = {}
    for r in rows:
        if r["id"] == main:
            r["parent"] = None
            continue
        parent = parents.get(r["id"])
        r["parent"] = parent if parent in ids and parent != r["id"] else None
        under.setdefault(r["parent"] or main, []).append(r)
    out: list[dict] = []
    seen: set[str] = set()

    def total(part: list[dict], key: str) -> float | None:
        values = [r[key] for r in part]
        return None if None in values else round(sum(values), 4)

    def walk(row: dict, depth: int) -> list[dict]:
        seen.add(row["id"])
        row["depth"] = depth
        out.append(row)
        below = [row]
        for child in sorted(under.get(row["id"], []), key=lambda r: (r.get("started_at") is None, r.get("started_at") or "")):
            if child["id"] not in seen:
                below += walk(child, depth + 1)
        # An agent that left only a stop event did nothing this can count.
        count = sum(1 for r in below[1:] if r["parent"] or r["usage_available"] or r["tool_calls"])
        row["with_children"] = {"subagents": count, "tool_calls": total(below, "tool_calls"),
                                "cost_usd": total(below, "cost_usd")}
        if row["id"] == main:
            row["with_children"].update(tool_calls=whole["tool_calls"], cost_usd=whole["cost_usd"])
            row["tool_calls"] = own_tools
            if whole["cost_usd"] is not None and whole["delegated_usd"] is not None:
                row.update(usage_available=True, cost_usd=round(whole["cost_usd"] - whole["delegated_usd"], 4))
        return below

    for r in ([x for x in rows if x["id"] == main] + rows if main else rows):
        if r["id"] not in seen:         # a launch loop, or a store with no main agent: still listed, at the top
            walk(r, 0 if r["id"] == main else 1)
    return out


def ledger_path() -> Path:
    return Path(os.environ.get("DASH_AI_LEDGER") or "~/.claude/ai-activity-ledger.json").expanduser()


def run_of(sid: str, clean: Callable[[Any], str]) -> dict | None:
    """The harness run that started this session, or None: `dash ai run` and the loop runner choose the session id
    themselves and record it, so the match is exact. `clean` redacts a value."""
    try:
        runs = json.loads(ledger_path().read_text()).get("runs") or {}
    except (OSError, ValueError, AttributeError):
        return None
    row = runs.get(sid) or next((r for r in runs.values() if isinstance(r, dict) and r.get("session_id") == sid), None)
    if not isinstance(row, dict):
        return None
    keep = ("source", "origin", "loop", "step", "item", "run_id", "attempt_id", "outcome")
    return {k: clean(row[k])[:120] if row.get(k) not in (None, "") else None for k in keep}


def traces_of(sid: str) -> dict:
    """How many traces Phoenix holds for this session, and where to open them."""
    try:
        doc = telemetry_query.phoenix_session(sid)
    except (ValueError, telemetry_query.UpstreamError) as e:
        return {"available": False, "count": None, "url": None, "reason": str(e)}
    count = len(doc.get("traces") or []) if doc else 0
    return {"available": True, "count": count, "reason": None,
            "url": f"{core.PHOENIX_UI.rstrip('/')}/redirects/sessions/{sid}" if count else None}


def add_days(days: dict[str, dict], stats: dict, since_ms: int, zone: Any, key: Callable[[dict], str]) -> None:
    """Add what each prompt cost to the day it was asked on. A prompt's cost includes the subagents it started."""
    for p in stats.get("prompts") or []:
        cents, at = p.get("costCents"), p.get("timestamp")
        if not isinstance(at, (int, float)) or at < since_ms:
            continue
        day = days.setdefault(datetime.fromtimestamp(at / 1000, zone).strftime("%Y-%m-%d"),
                              {"prompts": 0, "unpriced": 0, "cost": 0.0, "groups": Counter()})
        day["prompts"] += 1
        if not isinstance(cents, (int, float)):
            day["unpriced"] += 1
            continue
        day["cost"] += cents / 100
        day["groups"][key(p)] += cents / 100


def day_rows(days: dict[str, dict]) -> list[dict]:
    """Oldest day first. A day no prompt was asked on is left out; the reader draws it as an empty one."""
    return [{"day": d, "prompts": v["prompts"], "unpriced_prompts": v["unpriced"], "cost_usd": round(v["cost"], 2),
             "groups": {k: round(c, 2) for k, c in v["groups"].most_common()}} for d, v in sorted(days.items())]


def prompt_model(prompt: dict) -> str:
    """The model a prompt ran on. One that ran on several is not split: the transcript has one cost for it."""
    models = [str(m) for m in prompt.get("models") or []]
    return models[0] if len(models) == 1 else SEVERAL if models else "(none)"


def fanout(rows: list[dict], total_cost: float) -> dict:
    """How much the sessions of a window handed to subagents: one row per session that started any, from its
    transcript. The store also lists agents that left only a stop event; they are not counted here."""
    known = [r for r in rows if r["cost_usd"] is not None]
    cost = round(sum(r["cost_usd"] for r in known), 2)
    top = sorted(rows, key=lambda r: (-(r["cost_usd"] or 0), -r["subagents"]))[:MAX_FANOUT]
    return {"sessions": len(rows), "subagents": sum(r["subagents"] for r in rows), "cost_usd": cost,
            "unpriced_sessions": len(rows) - len(known),
            "share_of_cost": round(cost / total_cost, 3) if total_cost else None, "top": top}
