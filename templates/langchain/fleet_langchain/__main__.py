"""python -m fleet_langchain doctor | ask — the kit's local entry point (constitution § 10.9).

    python -m fleet_langchain doctor [--json]            what this call site would do; calls no model
    python -m fleet_langchain ask "question" [--chain local] [--model <an id in ai_models.allowed>] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys

from . import contract


def _doctor(args: argparse.Namespace) -> int:
    s = contract.settings(**_overrides(args))
    doc = contract.describe(s, contract.plan(s))
    if args.json:
        print(json.dumps(doc, indent=2))
        return 0
    caps = doc["caps"]
    local = doc["local_model"]
    print(f"{doc['kit']} — the fleet's AI contract for LangChain")
    print(f"  kill switch  FLEET_LLM_ENABLED: {'on' if doc['enabled'] else 'OFF'}")
    print(f"  model        {doc['model'] or '(not set: FLEET_LLM_MODEL)'}   allowed: "
          f"{', '.join(doc['allowed']['anthropic'])}")
    print(f"  local model  {local['name']}  {local['tag']} @ {str(local['digest'])[:19]}  via {local['url']}")
    print(f"  auth order   {', '.join(doc['auth_order'])}")
    print(f"  caps         ${caps['max_budget_usd']:.2f} a call, {caps['max_turns']} turn(s), "
          f"{caps['max_tokens']} output tokens, {caps['timeout_s']:g} s")
    for i, t in enumerate(doc["chain"], 1):
        print(f"  {i}. {t['tier']:<12} {'ready' if t['available'] else 'no':<6} {t['reason']}")
    rec = doc["records"]
    print(f"  records      logger {rec['logger']}; JSONL {rec['run_log'] or '(FLEET_LLM_RUN_LOG unset)'}")
    print(f"  Costs are {doc['cost_label']}; a local run is $0 metered.")
    return 0 if any(t["available"] for t in doc["chain"]) else 1


def _ask(args: argparse.Namespace) -> int:
    from .chain import fleet_chat_model
    records: list[dict] = []

    class _Keep(contract.logging.Handler):
        def emit(self, record) -> None:   # the run records this call wrote, for the summary line
            run = getattr(record, "fleet_run", None)
            if run:
                records.append(run)

    contract.log.addHandler(_Keep())
    try:
        reply = fleet_chat_model(**_overrides(args)).invoke(args.question)
    except contract.FleetLLMError as exc:
        print(f"no answer: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"answer": contract.text_of(reply.content), "runs": records}, indent=2))
        return 0
    print(contract.text_of(reply.content).strip())
    for r in records:
        cost = "?" if r.get("total_cost_usd") is None else f"${r['total_cost_usd']:.4f}"
        print(f"-- {r['tier']} {r['model']} {r['outcome']} · {r['usage']['input']} in / {r['usage']['output']} out · "
              f"{cost} ({r['cost_source']}, {contract.COST_LABEL}) · {r['duration_s']} s", file=sys.stderr)
    return 0


def _overrides(args: argparse.Namespace) -> dict:
    keys = ("model", "chain", "local_model", "max_budget_usd", "max_turns", "max_tokens", "timeout_s")
    return {k: getattr(args, k) for k in keys if getattr(args, k, None) is not None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m fleet_langchain", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "ask"):
        p = sub.add_parser(name)
        if name == "ask":
            p.add_argument("question")
        p.add_argument("--model")
        p.add_argument("--chain", help="tiers in order, e.g. local or claude_code,local")
        p.add_argument("--local-model", dest="local_model")
        p.add_argument("--max-budget-usd", dest="max_budget_usd", type=float)
        p.add_argument("--max-turns", dest="max_turns", type=int)
        p.add_argument("--max-tokens", dest="max_tokens", type=int)
        p.add_argument("--timeout-s", dest="timeout_s", type=float)
        p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        return _doctor(args) if args.cmd == "doctor" else _ask(args)
    except contract.ContractError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
