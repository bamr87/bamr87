"""ChatClaudeCode against a scripted SDK: the session's isolation, caps, auth and records."""
from __future__ import annotations

import json
import logging

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from conftest import ResultMessage
from fleet_langchain import contract
from fleet_langchain.claude_code import ChatClaudeCode


def model(**overrides) -> ChatClaudeCode:
    return ChatClaudeCode.from_settings(contract.settings({}, model="claude-haiku-5-5", **overrides))


def test_answer_usage_and_record(sdk, clean_env, tmp_path, caplog):
    log = tmp_path / "runs.jsonl"
    with caplog.at_level(logging.INFO, logger="fleet_langchain.runs"):
        reply = model(run_log=str(log)).invoke([SystemMessage("be brief"), HumanMessage("hi")])
    assert reply.content == "scripted answer"
    assert reply.usage_metadata["output_tokens"] == 7
    assert reply.usage_metadata["input_tokens"] == 11 + 100 + 5
    record = reply.response_metadata["fleet_run"]
    assert record["outcome"] == "ok" and record["cost_source"] == "reported"
    assert record["total_cost_usd"] == 0.0123 and record["auth_method"] == "oauth"
    assert record["usage"] == {"input": 11, "output": 7, "cache_write": 100, "cache_read": 5, "turns": 1}
    assert json.loads(log.read_text().strip()) == record
    assert any(getattr(r, "fleet_run", None) == record for r in caplog.records)


def test_session_is_isolated_and_capped(sdk, clean_env):
    model(max_budget_usd=0.2, max_turns=1, max_tokens=99).invoke([SystemMessage("sys"), HumanMessage("q")])
    opts = sdk.calls[0]["options"]
    assert opts["tools"] == [] and opts["setting_sources"] == [] and opts["mcp_servers"] == {}
    assert opts["strict_mcp_config"] is True
    assert opts["model"] == "claude-haiku-5-5"
    assert opts["max_budget_usd"] == 0.2 and opts["max_turns"] == 1
    assert opts["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "99"
    assert opts["system_prompt"].startswith("sys") and contract.NO_TOOLS_NOTE in opts["system_prompt"]
    assert sdk.calls[0]["prompt"] == "q"


def test_oauth_hides_an_api_key_from_the_cli(sdk, clean_env):
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    model().invoke("q")
    assert sdk.calls[0]["options"]["env"]["ANTHROPIC_API_KEY"] == ""
    assert sdk.calls[0]["options"]["env"]["ANTHROPIC_AUTH_TOKEN"] == ""


def test_api_key_order_leaves_the_key(sdk, clean_env):
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-allowed")
    reply = model(auth_order="api_key,oauth").invoke("q")
    assert "ANTHROPIC_API_KEY" not in sdk.calls[0]["options"]["env"]
    assert reply.response_metadata["fleet_run"]["auth_method"] == "api_key"


def test_budget_hit_raises_with_the_reported_cost(sdk, clean_env):
    sdk.script = [ResultMessage(subtype="error_max_budget_usd", is_error=True, total_cost_usd=0.5, result=None)]
    with pytest.raises(contract.FleetLLMError) as err:
        model().invoke("q")
    assert err.value.outcome == "budget_hit"
    assert err.value.record["cost_source"] == "reported" and err.value.record["total_cost_usd"] == 0.5


def test_a_crash_is_charged_at_the_cap(sdk, clean_env):
    sdk.script = RuntimeError("cli exploded")
    with pytest.raises(contract.FleetLLMError) as err:
        model(max_budget_usd=0.3).invoke("q")
    assert err.value.outcome == "startup_failed"
    assert err.value.record["cost_source"] == "estimated" and err.value.record["total_cost_usd"] == 0.3


def test_usage_limit_and_credential_outcomes(sdk, clean_env):
    for status, outcome in ((429, "usage_limit"), (401, "credential_rejected")):
        sdk.script = [ResultMessage(subtype="error_during_execution", is_error=True, api_error_status=status)]
        with pytest.raises(contract.FleetLLMError) as err:
            model().invoke("q")
        assert err.value.outcome == outcome


def test_kill_switch_stops_before_the_sdk(sdk, clean_env):
    clean_env.setenv("FLEET_LLM_ENABLED", "false")
    m = ChatClaudeCode.from_settings(contract.settings(model="claude-haiku-5-5"))
    with pytest.raises(contract.LLMDisabled):
        m.invoke("q")
    assert sdk.calls == []


def test_an_unlisted_model_is_refused(clean_env):
    with pytest.raises(contract.ContractError):
        contract.settings({}, model="claude-3-opus")


async def test_async_and_sync_inside_a_running_loop(sdk, clean_env):
    m = model()
    assert (await m.ainvoke("q")).content == "scripted answer"
    assert m.invoke("q").content == "scripted answer"   # a worker thread's loop, not a crash
