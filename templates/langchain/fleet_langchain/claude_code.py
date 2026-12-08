"""Claude as a LangChain chat model, through the Claude Code CLI on the user's OAuth login.

`langchain-anthropic` needs an API key, and the fleet's Claude auth is OAuth only (ai_auth, 2026-11-15), so
this model starts one capped, isolated Claude Code session per call through Anthropic's own claude-agent-sdk:
the fleet's credential never passes through a third-party package. Each session has no tools, no MCP server
and no settings or CLAUDE.md from the filesystem; it is held to the call site's dollar cap, turn cap and
output-token cap; and it leaves one run record whether it answers or not.

It is a completion model: no tool calling and no token streaming (`stream` yields the whole answer once).
An agent that needs tools runs on the local tier or on the `api` tier.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
import time
from typing import Any, NoReturn

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict

from . import contract

_INSTALL = "claude-agent-sdk is not installed: pip install 'fleet-langchain[claude]'"


class ChatClaudeCode(BaseChatModel):
    """One capped, tool-less Claude Code session per call. Build it with `from_settings`."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    model: str
    settings: contract.Settings

    @classmethod
    def from_settings(cls, s: contract.Settings, **kwargs: Any) -> "ChatClaudeCode":
        return cls(model=contract.check_model(s.model, s.models), settings=s, **kwargs)

    @property
    def _llm_type(self) -> str:
        return "fleet-claude-code"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"model": self.model, "tier": contract.TIER_CLAUDE, "max_budget_usd": self.settings.max_budget_usd,
                "max_turns": self.settings.max_turns, "max_tokens": self.settings.max_tokens}

    async def _session(self, messages: list[BaseMessage]) -> AIMessage:
        s = self.settings
        contract.check_enabled(s)
        try:
            from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, query
        except ImportError as exc:
            raise contract.ContractError(_INSTALL) from exc
        env, auth = contract.claude_env(s, os.environ)
        system, prompt = contract.fold_messages((m.type, contract.text_of(m.content)) for m in messages)
        options = ClaudeAgentOptions(**contract.claude_options(s, self.model, system, env))
        started = time.monotonic()
        parts: list[str] = []
        result: Any = None
        try:
            async with asyncio.timeout(s.timeout_s):
                async for message in query(prompt=prompt, options=options):
                    if isinstance(message, AssistantMessage):
                        parts.extend(b.text for b in message.content if isinstance(b, TextBlock))
                    elif isinstance(message, ResultMessage):
                        result = message
        except TimeoutError as exc:
            self._fail("timeout", f"no answer within {s.timeout_s:g} s", started, auth, exc)
        except Exception as exc:  # the SDK's CLINotFoundError, ProcessError, CLIJSONDecodeError and the like
            self._fail("startup_failed" if not parts else "agent_error", f"{exc.__class__.__name__}: {exc}",
                       started, auth, exc)
        if result is None:
            self._fail("unparseable", "the session ended without a result record", started, auth, None)
        outcome = contract.outcome_of(result.subtype, result.is_error, getattr(result, "api_error_status", None))
        usage = contract.usage_of(result.usage, result.num_turns)
        record = contract.run_record(
            s, tier=contract.TIER_CLAUDE, model=self.model, outcome=outcome, cost_usd=result.total_cost_usd,
            cost_source="reported" if result.total_cost_usd is not None else "estimated", usage=usage,
            session_id=result.session_id, auth_method=auth, started=started,
            error=None if outcome == "ok" else (result.result or result.subtype))
        contract.emit(record, s.run_log)
        if outcome != "ok":
            raise contract.FleetLLMError(f"Claude Code ended {outcome} ({result.subtype})", outcome=outcome,
                                         record=record)
        text = result.result if isinstance(result.result, str) and result.result else "".join(parts)
        return AIMessage(
            content=text,
            usage_metadata=UsageMetadata(
                input_tokens=usage["input"] + usage["cache_write"] + usage["cache_read"],
                output_tokens=usage["output"],
                total_tokens=usage["input"] + usage["cache_write"] + usage["cache_read"] + usage["output"],
                input_token_details={"cache_creation": usage["cache_write"], "cache_read": usage["cache_read"]}),
            response_metadata={"model_name": self.model, "tier": contract.TIER_CLAUDE, "fleet_run": record},
        )

    def _fail(self, outcome: str, why: str, started: float, auth: str, exc: BaseException | None) -> NoReturn:
        """Record a session that gave no result. It may have spent, and nothing shows how much, so it is
        charged at its cap as `estimated` — the ledger's rule, so an unknown cost never reads as $0."""
        s = self.settings
        record = contract.run_record(s, tier=contract.TIER_CLAUDE, model=self.model, outcome=outcome,
                                     cost_usd=s.max_budget_usd, cost_source="estimated", auth_method=auth,
                                     started=started, error=why)
        contract.emit(record, s.run_log)
        raise contract.FleetLLMError(f"Claude Code session failed: {why}", outcome=outcome, record=record) from exc

    async def _agenerate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                         run_manager: Any = None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=await self._session(list(messages)))])

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                  run_manager: Any = None, **kwargs: Any) -> ChatResult:
        """A sync call: its own event loop, or a worker thread's when the caller is already inside one."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._agenerate(messages))
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, self._agenerate(messages)).result()
