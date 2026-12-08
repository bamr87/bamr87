"""fleet_chat_model: tier order, fallbacks, refusals; and the local tier's pin and records."""
from __future__ import annotations

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.messages import AIMessage

from conftest import ResultMessage
from fleet_langchain import chain, contract
from fleet_langchain.local import FleetRunLog, local_chat_model

READY = contract.Probes(claude=lambda: (True, "fake cli"), api=lambda: (True, "fake api"),
                        local=lambda m, url: (True, "fake ollama"))


def test_claude_failure_falls_back_to_local(sdk, clean_env, monkeypatch):
    sdk.script = [ResultMessage(subtype="error_during_execution", is_error=True, api_error_status=429)]
    import fleet_langchain.local as local_mod
    monkeypatch.setattr(local_mod, "local_chat_model", lambda s, check=False, **kw: FakeListChatModel(responses=["local"]))
    llm = chain.fleet_chat_model(env={}, model="claude-haiku-5-5", probes=READY)
    assert llm.invoke("q").content == "local"
    assert len(sdk.calls) == 1


def test_no_tier_names_every_reason(clean_env):
    down = contract.Probes(claude=lambda: (False, "no cli"), local=lambda m, url: (False, "no ollama"))
    with pytest.raises(contract.NoTierAvailable) as err:
        chain.fleet_chat_model(env={}, model="claude-haiku-5-5", probes=down)
    assert "claude_code: no cli" in str(err.value) and "local: no ollama" in str(err.value)


def test_api_tier_needs_the_order_and_a_key(clean_env):
    s = contract.settings({}, model="claude-haiku-5-5", chain="api")
    assert "does not allow api_key" in contract.plan(s, {}, READY)[0].reason
    s = contract.settings({}, model="claude-haiku-5-5", chain="api", auth_order="api_key")
    assert "no ANTHROPIC_API_KEY" in contract.plan(s, {}, READY)[0].reason


def test_kill_switch_refuses_the_whole_chain(clean_env):
    with pytest.raises(contract.LLMDisabled):
        chain.fleet_chat_model(env={"FLEET_LLM_ENABLED": "false"}, chain="local", probes=READY)


def test_local_model_refuses_a_digest_it_was_not_pinned_to(clean_env, monkeypatch):
    monkeypatch.setattr(contract, "local_status", lambda m, url: (False, "serves digest abc, not the pinned 832"))
    with pytest.raises(contract.ContractError, match="not the pinned"):
        local_chat_model(contract.settings({}, chain="local"))


def test_local_model_is_bound_to_the_pin(clean_env):
    s = contract.settings({}, chain="local", max_tokens=64, ollama_url="http://ollama:11434")
    llm = local_chat_model(s, check=False)
    spec = s.models["local"][s.local_model]
    assert llm.model == spec["tag"] and llm.base_url == "http://ollama:11434"
    assert llm.num_ctx == spec["context"] and llm.num_predict == 64 and llm.reasoning is False
    assert any(isinstance(cb, FleetRunLog) for cb in llm.callbacks)


def test_local_runs_are_recorded_at_zero_metered(clean_env, tmp_path):
    import json
    import uuid
    s = contract.settings({}, chain="local", run_log=str(tmp_path / "runs.jsonl"))
    cb = FleetRunLog(s, tier=contract.TIER_LOCAL, model="qwen3-8b-cc")
    run = uuid.uuid4()
    cb.on_chat_model_start({}, [], run_id=run)
    msg = AIMessage("hi", usage_metadata={"input_tokens": 9, "output_tokens": 3, "total_tokens": 12})
    cb.on_llm_end(LLMResult(generations=[[ChatGeneration(message=msg)]]), run_id=run)
    record = json.loads((tmp_path / "runs.jsonl").read_text())
    assert record["cost_source"] == "local" and record["total_cost_usd"] == 0.0 and record["cap_usd"] == 0.0
    assert record["usage"]["input"] == 9 and record["usage"]["output"] == 3 and record["tier"] == "local"
