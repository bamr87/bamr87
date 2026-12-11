# ADR 0024 — LangChain in the harness: one contract-bound adapter for the fleet, and a local-model agent the console runs

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1088 (merged 2026-12-08 by @bamr87)
- **Date**: 2026-12-01
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-01: "implement langchain into the fleet"; then "the goal is to have langchain integrated with the AI harness design/logic, and accessible through the console and leveraging the local LLM server")
- **Related**: constitution § 10.8 (prior art first), § 10.9 (local first), § 13.3 (pinned models), § 17 (switches), § 26 (Claude Code executes), § 29 (the efficacy contract), § 30.1, § 30.3 and § 30.4 (on-premise compute); UPS-OPS-16; [ADR 0009](0009-agentic-efficacy-model.md), [ADR 0013](0013-console-page-assistant.md), ADR 0019 (proposed in #1005: model ids are data, a switch is proven by evals), ADR 0022 (proposed in #1028: a home-grown coding model on the node); [templates/langchain/](../../templates/langchain/README.md), [tools/console/assist_local.py](../../tools/console/assist_local.py)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

### Needs assessment

**Who needs what.** The maintainer wants LangChain to be part of the harness, not beside it: built to the harness's rules, reachable from the Harness Console, and running on the node's local model server.

**Evidence, measured on 2026-12-01 in the hub and the checked-out submodules.**

- LangChain is already in the fleet, in four repos and three shapes. law-ai runs LangGraph and CrewAI behind its own `ChatProviderChain` (Claude over OAuth, an API key, Ollama). bashos runs a LangGraph kernel with its own `ClaudeCodeChatModel` over the Claude Agent SDK. githubai uses `langchain-anthropic` and `langchain-openai`. ragio-ai uses LlamaIndex on Ollama. Each wrote its own model adapter, and none is held to the hub's rules.
- `langchain-anthropic`, LangChain's own Claude integration, needs an API key. The fleet's Claude auth has been OAuth only since 2026-11-15 (`ai_auth`, AGENTS.md), so it cannot run anywhere in the fleet. Seven more repos (djangoerp, fredgar-ai, gitorio, lifehacker.dev, ocrmd, skills, zer0-cms) call the `anthropic` SDK directly.
- The console container has no `claude` CLI, so its three agent operations (assist, loop-run, prs-agent) report "unavailable" there by design. The node's Ollama serves the pinned `qwen3-8b-cc` on the same `fleet` network, and nothing in the console uses it.
- Local-model work today goes through the Claude Code CLI pointed at Ollama (JEV's `tier1_local`), which needs the CLI and failed three of three runs on real fleet pull requests on 2026-11-30, two of them because the harness's prompt overflowed the model's 32k context. The merge judge calls Ollama directly and fits.

**Constraints.**

- § 13.3 and ADR 0019: an exact model from `ai_models.allowed`, named in configuration, never in code.
- § 30.1 and § 30.3: a local model is reached on the node only, is pinned by tag and digest, runs a role only when the role's eval set passes on it, and receives no secret.
- § 30.4 and § 10.7: local runs are $0 metered, carry their own cost source, and are never summed with API figures.
- § 17 and § 29: a kill switch, a registered agent, one run record per run.
- § 26: Claude Code stays the executor of software changes. Nothing here implements, reviews or merges.
- The console's job runner runs a subprocess and only marks a job stalled; `core.py` is at its size limit.

**If nothing is decided.** Each repo keeps its own adapter, the next one is written for a key the fleet has turned off, and the console keeps an idle local model next to an assistant it cannot start.

### Prior art survey (§ 10.8)

| Candidate | Fit | Decision |
| --- | --- | --- |
| LangChain and LangGraph | The fleet's existing choice (law-ai, bashos, githubai); one chat-model interface, `with_fallbacks`, a ReAct agent (`create_agent`), tool calling on Ollama | **Adopted** as the library |
| `langchain-anthropic` | Claude for LangChain | Needs an API key: kept as an opt-in `api` tier behind `CLAUDE_AUTH_ORDER`, off by default |
| `langchain-ollama` | Ollama for LangChain, with tool calling | **Adopted** for the local tier |
| Community Claude Code wrappers ([langchain-claude-agent-sdk](https://pypi.org/project/langchain-claude-agent-sdk/), [langchain-claude-code](https://pypi.org/project/langchain-claude-code/), [langchain-claude-code-cli](https://pypi.org/project/langchain-claude-code-cli/), [open-langchain](https://pypi.org/project/open-langchain/)) | A LangChain model on the Claude Code login | Rejected: each would carry the fleet's OAuth credential through a small third-party package, and none holds the fleet's model list, caps or records. Borrowed: the shape |
| law-ai `ChatProviderChain`, bashos `ClaudeCodeChatModel` | The same need, solved twice in the fleet | **Borrowed**: the message folding, usage metadata and the Agent SDK session; neither is liftable (Django settings, bashos's engine) |
| `langchain-mcp-adapters` | MCP tools as LangChain tools | Would have been adopted; it requires `mcp<2`, and the hub's MCP layer is built on mcp 2's `MCPServer`, so they cannot share a venv. Built instead: a 20-line bridge on mcp 2's client. Revisit when the adapter supports mcp 2 |
| LiteLLM, OpenRouter | One API for many models | Rejected, as in ADR 0019: another hop and credential store, and no Claude Code OAuth |
| HarnessRouter (starred) | One API over agent harnesses | Not needed for a library call; the harness-protocol PRD keeps it as an optional adapter |
| CrewAI | Multi-agent crews (law-ai) | Out of scope: one agent with tools is the need; CrewAI also holds law-ai at Python 3.13 |
| LangGraph's server (`langgraph dev`, `langgraph-api`) | Threads, runs and streaming over HTTP for any LangGraph graph; what bashos and law-ai already run | **Adopted** as the `langgraph` compose service. On 2026-12-01 it resolves beside mcp 2 only with a pre-release `langgraph-api` (0.21.0.dev3), a fragility the always-latest install will surface |
| LangChain's Agent Chat UI (langchain-ai/agent-chat-ui) | A Next.js chat app for any LangGraph server | Rejected: archived upstream since 2026-11-03 with no successor named, so no further fixes, security ones included. Its hosted copy is the same code |
| LangGraph Studio | LangChain's own graph debugger over a LangGraph server | Not adopted: it needs a LangSmith login, an external service. The server's loopback port stays open to it for a person who has one |
| `@langchain/langgraph-sdk` (its React `useStream`) | Threads, streamed messages and tool calls in React; what Agent Chat UI was built on | **Adopted** for the console page's server mode: maintained by LangChain, a dependency like any other of the page |

**Build versus adopt.** Adopt LangChain, LangGraph, `langchain-ollama`, LangGraph's server and its React SDK. Build one small adapter package that binds them to the fleet's contract, a bridge from the hub's MCP layer to LangChain tools, a console page, and a same-origin proxy from the console to the server.

## Decision

1. **LangChain is the harness's library for model calls that are not Claude Code sessions.** A local-model agent, and an app's in-process model calls, use LangChain through one adapter. Claude Code stays the executor of software changes and reviews (§ 26).
2. **One adapter, consumed by dependency.** [`templates/langchain/`](../../templates/langchain/README.md) is the `fleet-langchain` package. It provides a chat model in three tiers joined by `with_fallbacks`:
   - `claude_code`: Claude through the Claude Code CLI on the OAuth login (claude-agent-sdk). Each call is a session with no tools, no MCP server and no filesystem settings, capped by dollars, turns and tokens. An API key in the environment is hidden unless `CLAUDE_AUTH_ORDER` allows it.
   - `api`: opt-in, through `langchain-anthropic`.
   - `local`: the pinned local model through Ollama, with the served digest checked first and a URL off the node refused.

   Its contract is stdlib only and held by the hub's tests. The model ids are a snapshot of `ai_models` the tests hold equal to `_data/fleet.yml`, so the code names no model. Every call writes one run record in the AI ledger's field names, and `FLEET_LLM_ENABLED=false` stops every call. Fleet repos install it from the hub; the console installs it from the checkout.
3. **The console runs a LangChain agent on the local model: the `assist-local` operation.** [`tools/console/assist_local.py`](../../tools/console/assist_local.py) runs as a console job.
   - **What runs.** LangChain's `create_agent` (a LangGraph ReAct loop) on the pinned local model, with the fleet MCP layer's read tools. The layer is started read-only (no writes, no `console_run`, no scope, no page) and narrowed to `langchain.tools`.
   - **What holds it.** It is capped by model calls, wall clock, output tokens and the length of each tool result. The MCP layer is started with the console's URL and token only, never a model credential.
   - **What it records.** One AI-ledger row per message (source `console assist-local`, `cost_source: local`, $0). It writes the same result and outcome files as `assist`, so the console renders both alike.
   - **Where it is reached.** The console's **LangChain** page (Operate → LangChain), the Operations page, `tools/dash ops run assist-local question=…`, and MCP `console_run`. On the page a conversation is a run of jobs sharing one id, and each follow-up replays the conversation so far from the console's own records, never from the request.
4. **The same agent is served over LangGraph's API, and the page talks to it through the console.**
   - **The server.** The `langgraph` compose service (profile `langchain`, `127.0.0.1:8120`) runs `langgraph dev` on `assist_local.make_graph`. That is the same `create_agent`, built per run, with a `ModelCallLimitMiddleware` cap inside the graph so a run is capped whatever its client asks. It builds no graph while `langchain.enabled` is false, and it keeps threads in its state volume.
   - **The door.** The console forwards `/api/langgraph/*` to it (`tools/console/langgraph_proxy.py`, `LANGGRAPH_URL`) behind its token and DNS-rebinding guard, so the browser stays on the console's origin. Only the chat surface is forwarded (health, info, assistants, threads, runs; no dot segments), and streams are relayed uncompressed.
   - **What the server graph adds** (`assist_local.server_middleware`; the console job has none of these, since a job cannot answer an interrupt):
     - **Interrupts:** LangChain's `HumanInTheLoopMiddleware` for the tools `langchain.approve_tools` lists (none by default), so such a call waits for a person to approve, edit or reject it.
     - **Generative UI:** a `tool_result` UI message after every tool call, attached to the AI message that made it. It carries the full result, which the tool keeps as its artifact while the model reads the cut text.
     - **Context:** a `context` state key. When the person has an artifact open, the model is told for that call only.
   - **The UI.** The LangChain page's server mode is built on `@langchain/langgraph-sdk`'s `useStream` and ports every user-facing feature of the archived Agent Chat UI (its 52 features were inventoried from source), the console's way:
     - **Conversation:** threads kept by the server and listed; answers streamed; edit, regenerate and branches.
     - **Tools:** tool-call and tool-result cards; the interrupt inbox (approve / edit / reject, several actions, mark resolved); the artifact panel fed by the generative-UI messages, rendered with a local component (no remote UI bundle).
     - **Input:** attachments (text files always; images and PDFs only when the served model lists `vision`); Markdown with code highlighting and math, both lazy-loaded.
     - **Reading:** stick-to-bottom.
     - **Left out:** the connection form and LangSmith key handling, because the console's fixed graph and token replace them.
   - **Registration.** It is `local:langgraph-server` in `harness.agents`, with the same switch, model and $0 budget. Its per-model-call records go to the service's state volume, not the host's AI ledger, which the inventory reports as a gap.
5. **It is a registered harness agent, off until it is proven.** It is `local:console-assist-local` in `harness.agents`: switch `langchain.enabled`, model `langchain.local_model`, $0 budget, record `ai-ledger`. It ships with `enabled: false`. Turning it on is a gated change that carries a passing eval set on the pinned model (§ 30.3). Its gaps are the same as the assistant's (the ledger store's missing columns, no reflector feed), reported while the efficacy checks run in shadow.

### Phases

| Phase | Delivers | Changes behaviour? |
| --- | --- | --- |
| P0, this pull request | This record; the kit; the `assist-local` op, its runner, prompt, settings and agent entry, off; the LangChain page (both modes); the `langgraph` service (profile `langchain`), the console's proxy and the server's agent entry; tests, browser evidence, `langchain-kit.yml` | No: the op is off, and the server is opt-in and builds no graph while off |
| P1, proof | The `console-assist-local` eval set and adapter (`tools/evals.py`), the role added to `ai_models.local.qwen3-8b-cc.evals`, a recorded passing run, then the gated flip of `langchain.enabled` | Yes, once the maintainer merges the flip |
| P2, the dock | An engine choice on the Assist page and the docked assistant (Claude or local), with per-engine availability, so a console without the CLI still has an assistant; screenshots under `test/evidence/` | Yes: a visible surface |
| P3, the fleet | One pull request per repo moving law-ai, bashos and githubai onto the kit (their own adapters retire), then the repos that call the `anthropic` SDK with a key | Per repo |
| P4, more of the node | Embeddings and retrieval over the fleet's documents with the node's embedding model, once that model is pinned in `ai_models.local` (a gated change); traces to Phoenix through OpenInference | Additive |

Every phase after P0 is its own pull request under the tracking epic that follows acceptance.

## Consequences

**Positive**

- The fleet's LangChain code has one Claude path that works under OAuth, and it is held to the hub's model list, caps and records by tests.
- The console gets a working assistant where it has none, at $0 metered, on hardware the fleet already runs.
- A local model enters the harness under the same rules as a Claude agent: a switch, a cap, an inventory entry and a ledger row.

**Negative**

- The console's Python gains LangChain, LangGraph, langchain-ollama and mcp; the install is not fatal to the console's start.
- An 8B model answers less reliably than Claude. Until P1 proves otherwise, the op stays off and its answers are unproven.
- The `claude_code` tier is a completion model with no tool calling and no token streaming, and each call is a CLI start of about two seconds.
- `core.py`'s size limit is raised by five lines (2010 to 2015) for the op's entry.
- The console page gains `@langchain/langgraph-sdk` and its peer `@langchain/core` (bundled; a missing peer once blanked every page).
- The server's records do not reach the host's AI ledger yet: the inventory shows that gap for `local:langgraph-server`.
- The pinned model is text-only (`completion, tools, thinking`), so image and PDF attachments stay off until a vision model is pinned; text files work today.
- The hub keeps a 20-line MCP bridge that an upstream adapter would replace once it supports mcp 2.

## Alternatives considered

- **Point the Claude Code CLI at Ollama (JEV's local tier) for the console** — needs the CLI the container lacks, and the harness's own prompt overflows the model's 32k context.
- **LangChain's Agent Chat UI as an `agent-chat` container** — archived upstream; see the survey.
- **The browser calling the LangGraph server directly** — a second origin in the page's CSP, the server's CORS opened, and no console token or DNS-rebinding guard in front of it.
- **An `engine` parameter on `assist`** — the console decides availability per operation, not per parameter, so `assist` would stay unavailable in the container whatever the engine.
- **Run the agent inside the console process** — the job runner is subprocess-only; a job also keeps LangChain out of `core.py`'s imports.
- **`langchain-mcp-adapters` in its own venv** — two Python environments for one job, and the console container's `.venv-mcp` is the host's.
- **Turn it on in this pull request** — § 30.3 asks for the eval set first.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
