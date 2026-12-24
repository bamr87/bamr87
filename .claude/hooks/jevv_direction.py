#!/usr/bin/env python3
"""UserPromptSubmit, PostToolUse and PostToolUseFailure hook: JEVV's decision for every transaction.

Every prompt, and every tool call with its output, gets one rule-based decision (who acts next, which
skill applies) and one record of it (tools/jev/decide/, docs/JEV.md "Direction for every transaction").

Contract:
  stdin  : the hook's JSON (`hook_event_name`, `session_id`, and `prompt` or `tool_name` + `tool_input` +
           `tool_response` / `error`).
  stdout : usually nothing. When a rule has something worth an agent's attention, one line of
           `additionalContext`: the skill that fits the prompt. A tool call is recorded and never answered.
  record : .fleet/direction/<YYYY-MM>.jsonl, owner-only and git-ignored: classes, sizes and digests, no text.
Advice only: it never blocks, changes or refuses anything, calls no model and opens no connection.
Fail-open: any error -> exit 0 silently.
Opt out  : JEVV_DIRECTION in {0,off,false,no} disables it.
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    if os.environ.get("JEVV_DIRECTION", "").strip().lower() in ("0", "off", "false", "no"):
        return
    event = json.load(sys.stdin)
    sys.path.insert(0, str(ROOT))
    from tools.jev.decide import journal, skills

    now = dt.datetime.now(dt.timezone.utc)
    seen = journal.observe(event, lambda: skills.Router(skills.load(ROOT)), now=now)
    if seen is None:
        return
    journal.append(journal.file_for(ROOT, now), seen.record)
    if seen.text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event["hook_event_name"],
                                                 "additionalContext": seen.text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001  a hook must never cost a session its turn
        pass
    sys.exit(0)
