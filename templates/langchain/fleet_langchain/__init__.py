"""fleet-langchain: LangChain and LangGraph under the bamr87 fleet's AI contract.

    from fleet_langchain import fleet_chat_model
    llm = fleet_chat_model()                      # FLEET_LLM_MODEL, FLEET_LLM_CHAIN, … from the environment
    llm.invoke("Summarise this changelog")        # Claude over OAuth, else the pinned local model

`fleet_langchain.contract` is stdlib only; the LangChain classes load on first use, so a tool that only
reads the contract (the hub's tests, `python -m fleet_langchain doctor`) needs no LangChain installed.
"""
from __future__ import annotations

from typing import Any

from .contract import (COST_LABEL, KIT_VERSION, ContractError, FleetLLMError, LLMDisabled, NoTierAvailable,
                       Settings, settings)

__version__ = KIT_VERSION
__all__ = ["COST_LABEL", "KIT_VERSION", "ContractError", "FleetLLMError", "LLMDisabled", "NoTierAvailable",
           "Settings", "settings", "fleet_chat_model", "ChatClaudeCode", "local_chat_model", "FleetRunLog"]

_LAZY = {"fleet_chat_model": "chain", "ChatClaudeCode": "claude_code", "local_chat_model": "local",
         "FleetRunLog": "local"}


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        from importlib import import_module
        return getattr(import_module(f".{_LAZY[name]}", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
