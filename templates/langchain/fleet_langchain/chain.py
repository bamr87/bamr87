"""`fleet_chat_model`: the one entry point a fleet app or the harness builds its model from.

It resolves the call site's settings, checks every tier of the chain (FLEET_LLM_CHAIN, default
`claude_code,local`), builds the ones that can serve and joins them with LangChain's own `with_fallbacks`,
so a Claude session that is refused, capped or out of its usage window is answered by the next tier. Each
tier writes its own run record, so a fallback is visible after the fact.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Mapping

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import Runnable

from . import contract

log = logging.getLogger("fleet_langchain")


def _build(tier: contract.Tier, s: contract.Settings, local_kwargs: Mapping[str, Any]) -> BaseChatModel:
    if tier.name == contract.TIER_CLAUDE:
        from .claude_code import ChatClaudeCode
        return ChatClaudeCode.from_settings(s)
    if tier.name == contract.TIER_LOCAL:
        from .local import local_chat_model
        return local_chat_model(s, check=False, **local_kwargs)
    from langchain_anthropic import ChatAnthropic

    from .local import FleetRunLog
    model = contract.check_model(s.model, s.models)
    return ChatAnthropic(model=model, max_tokens=s.max_tokens, timeout=s.timeout_s, max_retries=1,
                         callbacks=[FleetRunLog(s, tier=contract.TIER_API, model=model)])


def fleet_chat_model(*, env: Mapping[str, str] | None = None, ai_models: Mapping[str, Any] | None = None,
                     probes: contract.Probes | None = None, local_kwargs: Mapping[str, Any] | None = None,
                     **overrides: Any) -> Runnable:
    """A chat model under the fleet's AI contract. Keyword overrides (`model`, `chain`, `max_budget_usd`,
    `max_turns`, `max_tokens`, `timeout_s`, `source`, `call_site`, `run_log`, …) win over FLEET_LLM_*.
    Returns the first tier that can serve, with the rest as fallbacks; raises NoTierAvailable naming why
    each tier could not."""
    env = os.environ if env is None else env
    s = contract.settings(env, ai_models=ai_models, **overrides)
    contract.check_enabled(s)
    tiers = contract.plan(s, env, probes)
    built: list[BaseChatModel] = []
    for tier in tiers:
        if tier.available:
            built.append(_build(tier, s, local_kwargs or {}))
        else:
            log.info("tier %s skipped: %s", tier.name, tier.reason)
    if not built:
        raise contract.NoTierAvailable("no tier of the chain can serve: " +
                                       "; ".join(f"{t.name}: {t.reason}" for t in tiers))
    first, *rest = built
    return first.with_fallbacks(rest) if rest else first
