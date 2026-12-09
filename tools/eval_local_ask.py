#!/usr/bin/env python3
"""eval_local_ask — one question to the node's pinned local model through the fleet-langchain kit's
`local` tier (ADR 0024, templates/langchain), for the eval runner (tools/evals.py, ADR 0027 phase L3).

The eval runner is stdlib and PyYAML; the kit needs langchain-core and langchain-ollama. So the runner
starts this file with a Python that has them (tools/eval_runs.py `langchain_python`), once per case,
as it starts `claude -p` for a hosted model. This file holds no model call of its own: it builds
`fleet_chat_model(chain="local")` from the hub's live `ai_models` block and invokes it, so the pin and
digest check, thinking off, temperature 0, the output cap and the run record are the kit's.

Request, on stdin, one JSON object:
    {"prompt": "...", "system": "..." | null, "model": "<a name in ai_models.allowed.local>",
     "ai_models": {...the _data/fleet.yml block...}, "max_tokens": 4096, "timeout_s": 300}
Answer, on stdout, one JSON object:
    {"answer": "...", "runs": [<the kit's run records: usage, duration_s, tier, model, outcome>],
     "runner": "fleet-langchain <kit version>"}
Exit: 0 answered; 2 the kit refused (kill switch, pin or digest mismatch, no server: nothing was asked);
      1 the call failed.
"""
from __future__ import annotations

import json
import logging
import sys


def main() -> int:
    request = json.load(sys.stdin)
    try:
        from fleet_langchain import contract
        from fleet_langchain.chain import fleet_chat_model
        from langchain_core.messages import HumanMessage, SystemMessage
    except ImportError as exc:
        print(f"refused: {exc} — this Python has no fleet-langchain[local] (FLEET_LANGCHAIN_PYTHON)", file=sys.stderr)
        return 2
    records: list[dict] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            run = getattr(record, "fleet_run", None)
            if run:
                records.append(run)

    contract.log.addHandler(Keep())
    contract.log.setLevel(logging.INFO)
    messages = [SystemMessage(request["system"])] if request.get("system") else []
    messages.append(HumanMessage(request["prompt"]))
    try:
        llm = fleet_chat_model(ai_models=request.get("ai_models"), chain="local", local_model=request["model"],
                               max_tokens=int(request.get("max_tokens") or contract.DEFAULT_MAX_TOKENS),
                               timeout_s=float(request.get("timeout_s") or contract.DEFAULT_TIMEOUT_S),
                               source="eval", call_site="tools/evals.py")
        reply = llm.invoke(messages)
    except contract.ContractError as exc:      # the kill switch, the pin, the digest, no tier: no model was asked
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - whatever the call raised is the answer to "why is there no result"
        print(f"failed: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        return 1
    json.dump({"answer": contract.text_of(reply.content), "runs": records,
               "runner": f"fleet-langchain {contract.KIT_VERSION}"}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
