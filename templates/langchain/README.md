# fleet-langchain

> LangChain and LangGraph under the fleet's AI contract: Claude over the Claude Code OAuth login, the node's pinned local model through Ollama, a dollar, turn and token cap on every call, and one run record per call.

The fleet's Claude auth is OAuth only (`ai_auth` in [`_data/fleet.yml`](../../_data/fleet.yml), since 2026-11-15), so `langchain-anthropic`, which needs an API key, cannot run anywhere in it. Two repos had each written their own LangChain adapter around that: law-ai's `ChatProviderChain` and bashos's `ClaudeCodeChatModel`. This kit is the one shared adapter, held to the hub's rules by the hub's own tests, and it is what the Harness Console's LangChain agent runs on ([ADR 0024](../../docs/adr/0024-langchain-in-the-harness.md)).

## Install

Consumed by dependency, never copied: a repo takes every fix on its next install.

```bash
pip install "fleet-langchain[claude,local] @ git+https://github.com/bamr87/bamr87@main#subdirectory=templates/langchain"
```

| Extra | Adds | For |
| --- | --- | --- |
| (none) | `langchain-core` | the contract and `fleet_chat_model` |
| `claude` | `claude-agent-sdk` (its wheel carries the Claude Code CLI) | the Claude tier |
| `local` | `langchain-ollama` | the local tier (tool calling, $0 metered) |
| `api` | `langchain-anthropic` | the api tier, only where `CLAUDE_AUTH_ORDER` allows `api_key` |
| `agent` | `langchain` (`create_agent`), `langgraph`, `langchain-ollama`, `mcp` (2.x) | a LangGraph agent over the fleet MCP layer's tools (the console's `assist-local`) |
| `test` | `pytest`, `pytest-asyncio`, `langchain-ollama`, `langgraph` | the kit's own tests |

## Use

```python
from fleet_langchain import fleet_chat_model

llm = fleet_chat_model()                         # every setting from FLEET_LLM_* (below)
llm.invoke("Summarise this changelog in three lines")

chain = prompt | fleet_chat_model(chain="local")  # any LCEL pipeline or LangGraph node
```

`fleet_chat_model` checks each tier of the chain, builds the ones that can serve, and joins them with LangChain's own `with_fallbacks`: a Claude session that is refused, capped or out of its usage window is answered by the next tier, and each tier writes its own record, so a fallback is visible afterwards. The single tiers are importable too: `ChatClaudeCode.from_settings(s)` and `local_chat_model(s)`.

| Tier | Reaches | Tools | Cost |
| --- | --- | --- | --- |
| `claude_code` | Claude through the Claude Code CLI (`claude-agent-sdk`): one session per call with no tools, no MCP server and no settings or `CLAUDE.md` from the filesystem | no (a completion model) | reported by the CLI, API-equivalent (estimate) |
| `api` | Claude through `langchain-anthropic` with `ANTHROPIC_API_KEY` | yes | metered; priced later from tokens |
| `local` | the model `ai_models.local` pins, through Ollama, after the served digest is checked against the pin | yes | $0 metered (`cost_source: local`) |

## Configuration

Keyword arguments to `fleet_chat_model` win over the environment, which wins over the defaults.

| Variable | Default | Meaning |
| --- | --- | --- |
| `FLEET_LLM_ENABLED` | on | `false` stops every call: the kill switch (constitution § 17) |
| `FLEET_LLM_MODEL` | none | the Claude model, an exact id from `ai_models.allowed.anthropic`; named in config, never in code (UPS-OPS-16) |
| `FLEET_LLM_CHAIN` | `claude_code,local` | the tiers, in order |
| `FLEET_LLM_LOCAL_MODEL` | the first in `ai_models.allowed.local` | the local model's name |
| `FLEET_OLLAMA_URL`, then `OLLAMA_URL` | the pin's `endpoint` | the Ollama server: loopback, or the node's own container network (`http://ollama:11434`, `host.docker.internal`); a LAN address is refused (§ 30.1) |
| `CLAUDE_AUTH_ORDER` | `oauth` | the fleet's credential order: under `oauth` an API key in the environment is hidden from the CLI |
| `FLEET_LLM_MAX_BUDGET_USD` | `0.50` | dollar cap of one Claude call (`--max-budget-usd`) |
| `FLEET_LLM_MAX_TURNS` | `2` | turn cap of one Claude call |
| `FLEET_LLM_MAX_TOKENS` | `4096` | output-token cap of every tier |
| `FLEET_LLM_TIMEOUT_S` | `300` | wall-clock cap of one call |
| `FLEET_LLM_SOURCE`, `FLEET_LLM_CALL_SITE` | `fleet-langchain`, `app` | how the run records name the caller |
| `FLEET_LLM_RUN_LOG` | unset | a JSONL file every run record is appended to |

## What the contract holds

`fleet_langchain/contract.py` is stdlib only, so the hub's test suite holds it without LangChain installed:

- **Pinned models.** The ids are data: `fleet_models.json` is a snapshot of `ai_models`, and [`test_langchain_kit.py`](test_langchain_kit.py) fails when it drifts from `_data/fleet.yml` or when the code names a model (§ 13.3, ADR 0019). The hub passes its live `ai_models` instead of the snapshot.
- **The local pin.** A local model is used only when Ollama reports the pinned digest (§ 30.3); a re-pulled model is refused with the two digests named.
- **Auth.** `CLAUDE_AUTH_ORDER` decides; under `oauth` the API-key variables are set empty for the CLI, because it prefers a key it can see.
- **Caps.** Every Claude session carries `max_budget_usd`, `max_turns` and an output-token cap; every tier carries the token cap and the timeout.
- **Records.** Every call, a failed one too, writes one record in the AI ledger's field names ([run-record schema](../../.github/scripts/dash-gen/README.md)) plus `tier`, `cost_label` and `kit`: to the `fleet_langchain.runs` logger (the record under `extra["fleet_run"]`, so the ELK kit's JSON formatter ships it) and to `FLEET_LLM_RUN_LOG`. A session that ends without a result is charged at its cap as `estimated`, never read as $0 (§ 29.2). A record holds counts, never a prompt, an answer or a credential.

## Local entry point

```bash
python -m fleet_langchain doctor            # the chain, each tier's readiness and why, the caps; calls no model
python -m fleet_langchain ask "question" --chain local
```

## Limits

- The `claude_code` tier is a completion model: no tool calling and no token streaming. An agent with tools runs on `local` or `api`.
- One Claude call is one CLI start, about two seconds before the first token.
- Qwen3's thinking is off by default on the local tier (`reasoning=False`): with it on, a short output cap is spent on hidden thinking and the answer comes back empty. Pass `reasoning=True` to keep it.

## Tests

```bash
python3 templates/langchain/test_langchain_kit.py      # the contract, stdlib + PyYAML (python-tests.yml runs it)
pip install -e "templates/langchain[test]" && pytest templates/langchain   # the LangChain classes, offline
```
