"""Offline fixtures: a scripted claude_agent_sdk, so no test starts a CLI, needs a login or spends."""
from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Any

import pytest


@dataclass
class TextBlock:
    text: str


@dataclass
class AssistantMessage:
    content: list
    model: str = "fake"


@dataclass
class ResultMessage:
    subtype: str = "success"
    is_error: bool = False
    num_turns: int = 1
    session_id: str = "sess-123"
    total_cost_usd: float | None = 0.0123
    usage: dict = field(default_factory=lambda: {"input_tokens": 11, "output_tokens": 7,
                                                 "cache_creation_input_tokens": 100, "cache_read_input_tokens": 5})
    result: str | None = "scripted answer"
    api_error_status: int | None = None


class ClaudeAgentOptions:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs


class FakeSDK(types.ModuleType):
    """`query` replays `script` (a list of messages, or an exception to raise) and keeps every call."""

    def __init__(self) -> None:
        super().__init__("claude_agent_sdk")
        self.AssistantMessage, self.TextBlock, self.ResultMessage = AssistantMessage, TextBlock, ResultMessage
        self.ClaudeAgentOptions = ClaudeAgentOptions
        self.script: Any = [AssistantMessage([TextBlock("scripted answer")]), ResultMessage()]
        self.calls: list[dict] = []

    async def query(self, *, prompt: str, options: ClaudeAgentOptions):
        self.calls.append({"prompt": prompt, "options": options.kwargs})
        if isinstance(self.script, BaseException):
            raise self.script
        for message in self.script:
            yield message


@pytest.fixture
def sdk(monkeypatch):
    fake = FakeSDK()
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", fake)
    return fake


@pytest.fixture
def clean_env(monkeypatch):
    for var in ("FLEET_LLM_ENABLED", "FLEET_LLM_MODEL", "FLEET_LLM_CHAIN", "FLEET_LLM_RUN_LOG", "CLAUDE_AUTH_ORDER",
                "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "FLEET_OLLAMA_URL"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch
