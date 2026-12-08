"""The node's pinned local model as a LangChain chat model, and the callback that records its runs.

`local_chat_model` returns langchain-ollama's ChatOllama bound to the tag `ai_models.local` pins, after
checking that the server reports the pinned digest (constitution § 30.3): a re-pulled or swapped model is
refused, never used quietly. It supports tool calling, so it is the tier a LangGraph agent with tools runs
on. Its runs are $0 metered and are recorded with `cost_source: local`, never summed with API figures
(§ 30.4).
"""
from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from . import contract


class FleetRunLog(BaseCallbackHandler):
    """One run record per model call of a chat model that does not write its own (the local and api tiers)."""

    def __init__(self, s: contract.Settings, *, tier: str, model: str) -> None:
        self.settings, self.tier, self.model = s, tier, model
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(self, serialized: dict, messages: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._started[run_id] = time.monotonic()

    def _cost(self) -> tuple[float | None, str]:
        # the local tier is $0 metered; an api-tier call is priced later from its tokens, never read as $0
        return (0.0, "local") if self.tier == contract.TIER_LOCAL else (None, "tokens")

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        usage: dict = {}
        for generations in response.generations:
            for gen in generations:
                meta = getattr(getattr(gen, "message", None), "usage_metadata", None) or {}
                for key in ("input_tokens", "output_tokens"):
                    usage[key] = usage.get(key, 0) + int(meta.get(key) or 0)
        cost, source = self._cost()
        contract.emit(contract.run_record(
            self.settings, tier=self.tier, model=self.model, outcome="ok", cost_usd=cost, cost_source=source,
            usage=contract.usage_of(usage, 1), started=self._started.pop(run_id, None)), self.settings.run_log)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        cost, source = self._cost()
        outcome = "timeout" if isinstance(error, TimeoutError) else "agent_error"
        contract.emit(contract.run_record(
            self.settings, tier=self.tier, model=self.model, outcome=outcome, cost_usd=cost, cost_source=source,
            started=self._started.pop(run_id, None), error=f"{error.__class__.__name__}: {error}"),
            self.settings.run_log)


def local_chat_model(s: contract.Settings, *, check: bool = True, **kwargs: Any):
    """ChatOllama on the pinned local model. `check=False` skips the digest check (a caller that has just
    run it, as the chain does); `kwargs` reach ChatOllama (temperature, format, reasoning, …)."""
    contract.check_enabled(s)
    try:
        from langchain_ollama import ChatOllama
    except ImportError as exc:
        raise contract.ContractError("langchain-ollama is not installed: pip install 'fleet-langchain[local]'") from exc
    m = contract.local_model(s.local_model, s.models)
    if check:
        ok, why = contract.local_status(m, s.ollama_url)
        if not ok:
            raise contract.ContractError(why)
    # reasoning=False: Qwen3 otherwise thinks first, and a short output cap is spent on hidden thinking with an
    # empty answer (measured 2026-12-01: 50 tokens, content ''); reasoning=True returns it in additional_kwargs
    options: dict[str, Any] = {"temperature": 0, "num_ctx": m.context, "num_predict": min(s.max_tokens, m.output),
                               "reasoning": False, "client_kwargs": {"timeout": s.timeout_s}}
    options.update(kwargs)
    callbacks = list(options.pop("callbacks", None) or []) + [FleetRunLog(s, tier=contract.TIER_LOCAL, model=m.name)]
    return ChatOllama(model=m.tag, base_url=s.ollama_url, callbacks=callbacks, **options)
