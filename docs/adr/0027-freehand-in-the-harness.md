# ADR 0027 — FreeHand in the harness: its idea tried on Claude Code first, the tool measured in a container, and no fleet call site until an eval set decides

- **Status**: proposed
- **Date**: 2026-12-08
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-08: "Build a plan to implement https://github.com/microsoft/FreeHand"); the maintainer accepts or rejects it in this PR's review
- **Related**: [ADR 0002](0002-agent-step-specs-and-local-runner.md) (step specs, the local runner and its sandbox posture), [ADR 0004](0004-recursive-harness-refinement.md) (Harness²), [ADR 0009](0009-agentic-efficacy-model.md) (the efficacy KPIs), ADR 0019 (#1005, proposed: what a model switch takes), [ADR 0024](0024-langchain-in-the-harness.md) (LangChain as a contract-bound kit), epic #632 ([the harness protocol](../prd/HARNESS-PROTOCOL.md)), #963 (OpenAI on the ChatGPT login), [docs/KILO.md](../KILO.md), [docs/HARNESS-OPS.md](../HARNESS-OPS.md#the-harness-standard), constitution § 10.5, § 10.8, § 10.9, § 13, § 17, § 26, § 29, § 30

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

### Needs assessment

**Who needs what.** The maintainer asked for a plan to implement [microsoft/FreeHand](https://github.com/microsoft/FreeHand), an agent harness released on 2026-12-01 whose paper ([arXiv 2612.02442](https://arxiv.org/abs/2612.02442)) reports higher scores at about half the cost of the first-party harnesses, Claude Code included. The fleet's efficacy contract already names the number that claim is about: accepted outcomes per dollar (ADR 0009). So the question for the hub is whether FreeHand, or the idea behind it, raises that number on the fleet's own work, inside the fleet's own rules.

**Evidence from the hub that the idea is worth a test.**

- Harness surface has cost the fleet before. In bamr87/bamr87#89 a prompt and its tool allowlist drifted apart: 12 of 26 turns were denied and every scheduled run spent $0.55 API-equivalent (estimate) for nothing (ADR 0002).
- A smaller toolbox fixed a real failure. With Kilo's 22 tools the local model sent an edit's arguments to `bash`; with six tools it stopped doing so ([docs/KILO.md](../KILO.md)).
- ADR 0019 (proposed) plans a runner seam, a second provider in shadow and an executor decision, and epic #632 wants a new harness to be one adapter (US4). Neither has a concrete second harness to be tested against.

**Evidence against expecting much.** FreeHand's own abstract says "with lower-tier models the first-party harnesses win again", and its usage guide lists Claude Sonnet 5.5 among the lower-tier examples. Most fleet agent steps run on `claude-sonnet-5-5` or `claude-haiku-5-5` (repo-scout, the JEV tiers); the Opus doctor of `fleet-pulse.yml` and interactive sessions are the only places its reported gain would apply. The benchmark figures are the authors' own and nobody else has reproduced them yet.

**If nothing is decided.** Nothing breaks. The fleet keeps one executor, and the cost of its harness surface stays unmeasured.

### What FreeHand is

Read on 2026-12-08 from the repository's docs on `main` and from the source of the `freehand-ai` 0.1.3 wheel on PyPI (unpacked and read, never installed or run). Where the two disagree, the source is what is stated here.

| | Fact |
| --- | --- |
| Design | One tool, `bash`. A seven-line system prompt (`prompt.md`, about 200 words). The model edits its own transcript file to manage its context. After every turn the framework appends one line: turn, context size, tokens, cost, elapsed time. Automatic compaction exists and is off by default |
| Maturity | MIT, Microsoft. `Development Status :: 3 - Alpha`. Four releases in six days (0.1.0 on 2026-12-01, 0.1.3 on 2026-12-06). About 20,000 lines of Python; three runtime dependencies (`prompt_toolkit`, `rich`, `anthropic`). macOS and Linux |
| Headless | `freehand -p TASK`, with `--json` for one event a line (`session`, `model_call`, `text`, `tool_start`, `tool_end`, `context_edit`, …, `result`). The `result` event carries `status`, `summary`, `model` and `usage` (`model_calls`, `tool_calls`, `input_tokens`, `cached_tokens`, `cache_write_tokens`, `output_tokens`, `cost_usd`). Exit 0, 1 (error or a usage limit), 2 (could not start), 130 |
| Caps | `max_turns` (headless default 1000) and `max_cost_usd` (default none) are keys of a session's `config.json`. In 0.1.3 no flag sets either, and the global settings copied into a new session (`USER_SETTINGS` in `session.py`) do not include them. A run stopped by either cap exits 0, with `status` `stopped_max_turns` or `stopped_max_cost`. A model whose price FreeHand does not know accrues a cost of 0, so `max_cost_usd` never trips on it |
| Safety | "No sandbox and no approval prompt": every command runs with the caller's permissions, in headless mode too. Environment variables, keys included, reach every command unless `shell_environment_policy` filters them. A `pre_bash` hook can refuse a command; hooks, MCP servers and settings come only from the person's own `config.json`, never from a repository |
| Context | In a trusted folder the first message carries every `AGENTS.md` from the repository root down (or `CLAUDE.md`) and one line per skill under `.agents/skills/` and `.freehand/skills/`. Headless never asks about trust: an untrusted folder runs without them. Trust is a key in `config.json` |
| Auth | Default: its own ChatGPT-plan sign-in. Claude models need `ANTHROPIC_API_KEY` (or a Bedrock, Foundry or Vertex credential); its usage guide says "Claude subscriptions cannot be used" |
| Records | A lossless call trace per session (`freehand trace --verify` rebuilds every request against its hash), session export, `freehand stats`. No telemetry and no OpenTelemetry |
| Container use | Its own guide: `python:3.12-slim`, the project at `/work`, a named volume for `FREEHAND_HOME`, never the home directory, `~/.ssh` or the Docker socket. Its Harbor adapter runs the whole runtime inside a task container from a prepared session directory (`prompt.md`, `config.json`, `task.md`, then `run.sh`) and reads cost from `.state/meta.json` |

### Prior-art survey

| Candidate | Fit |
| --- | --- |
| FreeHand | The subject. Small, MIT, and the only one here built on the one-tool premise. Alpha, and it meets four fleet rules badly (next table) |
| Claude Code with a reduced tool set | The JEV engine already passes `--tools` and `--allowedTools` from the step spec (`tools/jev/headless.py`). Tests the one-tool idea on the OAuth login, with the dollar cap and the sandbox the fleet already has. No new harness |
| pi (`badlogic/pi-mono`) | What FreeHand says it was adapted from. Not surveyed further: FreeHand is the maintained descendant of the idea |
| Kilo Code ([docs/KILO.md](../KILO.md)) | Already here as the maintainer's editor harness. The opposite design (many tools, routed agents); its measured seeded bug is reused below as a smoke case |
| Codex CLI on the ChatGPT login (#963) | A second route under review for images and non-code review. Not a coding executor here (§ 26) |
| LangChain kit ([ADR 0024](0024-langchain-in-the-harness.md)) | A model adapter bound to the fleet contract. Shows the shape a third-party piece takes here; not a coding harness |
| HarnessRouter and UHP | A routing layer that could wrap FreeHand later. [The harness-protocol PRD](../prd/HARNESS-PROTOCOL.md) already keeps it as an optional adapter; a trial does not need it |

### Where FreeHand meets the fleet's rules

| Fleet rule | FreeHand 0.1.3 | What follows |
| --- | --- | --- |
| Claude auth is OAuth only: `ai_auth.default: oauth`, the API key off since 2026-11-15 | Claude needs an API key | Every Claude call through FreeHand is metered spend outside the subscription. A fleet call site would need a gated `ai_auth` lane; until then it is a trial with its own key and ceiling, never summed with API-equivalent figures (§ 10.7) |
| Every headless call carries a dollar cap and a turn cap (the harness standard's `budget-cap`, `turn-cap`) | A fresh `freehand -p` run can be given neither, and a capped stop exits 0 | Never a bare `freehand -p`. Runs use the session-directory mode, where the caller writes `config.json`, under an outer wall-clock timeout, and the outcome is read from `result.status` |
| The local agent's Bash runs in a sandbox with no network (ADR 0002's posture); nothing on the Mac changes (§ 10.5, ADR 0023) | No sandbox, and the model call needs the network | Container only, on the workload node or a throwaway runner. No home directory, SSH agent, Docker socket or `FLEET_TOKEN`; `shell_environment_policy` at `inherit: core`; egress to the model host only |
| Pinned models from `ai_models.allowed` (§ 13.3) | Reported on GPT-6-astra, Claude Opus 5.5 and Gemini 4 Carbon | The trial runs `claude-opus-5-5` only. Adding a model or a provider is ADR 0019's gated change |
| Claude Code is the executor (§ 26) | — | FreeHand opens no fleet PR under this ADR. Anything past shadow needs an amendment, which is direction and not proposed here |
| One run record per model call, never $0 for an unknown cost (§ 29.2) | `usage` carries tokens and a cost from a built-in price table; an unknown price reads 0 | The adapter writes the fleet record, names the price table as `cost_source`, and refuses a model FreeHand cannot price |
| An eval set per role (§ 13.1), rerun on change (§ 13.2) | — | A new set, shared by every arm below |
| Dependencies are always latest | Alpha, releasing every other day | No pin. Each recorded run states the FreeHand version, and the adapter refuses a `--json` `schema` it does not know |

## Decision

1. **The idea is tested before the tool.** FreeHand's portable claim is that a frontier model does better with one tool and almost no instructions. Claude Code can be run that way from the existing engine, on the existing login, cap and sandbox. That arm costs no new credential and no new harness, so it runs first, and its result bounds what FreeHand itself could add.
2. **FreeHand runs only in a container, only capped, and only on `claude-opus-5-5`.** The container follows the third row above. A run is started from a session directory the caller prepares, with `max_cost_usd`, `max_turns` and the workspace's trust written by the caller, a `pre_bash` policy hook, and an outer timeout. The outcome is `result.status`, never the exit code.
3. **One eval set decides.** `evals/harness-bakeoff/` holds about 20 real past fleet tasks (§ 13.1), each a repository state, a task and a grading command, in the shape `jev-tier1-local` already uses for conflicts. Every arm runs the whole set. Each run records pass rate, cost and its source, turns, wall clock and tool errors, with the harness version.
4. **No fleet call site before the gate.** Until gate G1 passes, FreeHand has no entry in `harnesses.standard.routes`, no workflow, no loop step, no schedule and no fleet secret. The trial key is the maintainer's, lives in FreeHand's own store inside the container volume, and is not a fleet credential (the Kilo precedent).
5. **If it is adopted, it arrives through the seams already planned.** The adapter is built on ADR 0019's runner seam and epic #632's contract (US4), so FreeHand cannot arrive with weaker caps or records than Claude Code. It is not a second engine beside `tools/jev/headless.py`.
6. **Not decided here.** A second provider or model, FreeHand as the executor of any implementation work (§ 26), FreeHand on the local model, and a bashOS engine change, which is that repository's own decision.

### Phases

| Phase | What | Done when | Needs from the maintainer |
| --- | --- | --- | --- |
| F0 Record | This ADR. After acceptance, one epic with a sub-issue per phase below | The PR is merged | The merge; a yes to file the epic (§ 11) |
| F1 The idea on Claude Code | The `harness-bakeoff` set and its graders. Arm A: each task as the fleet runs it today. Arm B: the same model, cap and sandbox with the tool set reduced to Bash and the appended instructions cut to the task | `tools/test_evals.py` validates the set offline; one whole recorded run per arm | Nothing new: subscription usage inside `budget.local_usd` |
| F2 The sandbox | A `freehand` compose profile placed on the workload node: an image from `_data/fleet.yml` `images:`, `freehand-ai` from PyPI, a volume for `FREEHAND_HOME`, a throwaway clone as the workspace, egress to the model host only. A runner that prepares the session directory and reads the result. `docs/FREEHAND.md`, with the seeded bug of [docs/KILO.md](../KILO.md) measured | `freehand doctor` passes in the container; a run with `max_cost_usd` set stops at it and is reported as stopped; a denied command is refused by the hook; nothing outside the workspace volume changes | A deploy yes for the node (§ 10.5, § 30.1); a metered Anthropic key with a workspace spend limit |
| F3 Arm C | FreeHand with `claude-opus-5-5` on the whole set, once with the hub's `AGENTS.md` and skills loaded and once without | One whole recorded run per variant; metered cost reported beside, never summed with, arms A and B | The trial ceiling (proposed: $2 a task, $40 in all, metered) |
| G1 The gate | Read the three arms | The verdict is recorded in this ADR as a phase line: adopt for a named class of step, borrow only, or stop | The verdict |
| F4 The adapter | Only after "adopt": the executor adapter on ADR 0019's seam; `harnesses.standard.routes.freehand` and detectors for caps carried in `config.json` (`harness_registry.py` `CONTROL_CHECKS`); `vars.FREEHAND_ENABLED`, off unless `true`; the `_data/agents.yml` entry; fleet ledger records; an F5 entry in `.vscode/launch.json` | `tools/dash harnesses` grades the route with no gap; drift check (p) is green; the `harness-bakeoff` set passes through the adapter | A gated `ai_auth` lane for the metered key; the gated `harnesses.standard` change |
| F5 One step in shadow | One propose-only Opus step run beside Claude Code for 14 days; `tools/dash learn` compares where each one's output lands. It files nothing | The shadow record covers 14 days | The step; an amendment before FreeHand's output is ever filed |

**Proposed thresholds for G1** (the maintainer's to change). *Adopt* for a class of step when arm C's pass rate on the whole set is not below arm A's and its cost per passed task is at least 25% lower, on comparable figures. *Borrow only* when arm B reaches at least half of arm C's gain over arm A: the change then goes into the tunable half of the step specs through `tools/dash refine`, with the evals rerun (§ 13.2), and FreeHand stops at F3. *Stop* otherwise, and the set stays as the fleet's harness benchmark.

## Consequences

**Positive**

- The fleet gets a harness benchmark of its own tasks whatever the verdict. ADR 0019's second provider and epic #632's first adapter can be judged on the same set.
- The cheapest arm runs first. If a reduced tool set on Claude Code gets most of the gain, the fleet keeps one executor, one login and one sandbox.
- FreeHand's four hard edges (auth, caps, sandbox, exit code) are met before anything scheduled can reach it.

**Negative**

- Real metered spend for the first time since 2026-11-15, small and capped, with its own key to provision and later revoke.
- A third-party alpha tool whose prepared-session-directory mode is used by its own benchmark adapter but is not promised as an interface. The runner may need rework at any release.
- Building about 20 graded tasks is most of F1's work, and a set that small can only show a large difference.
- The container is the only safety boundary. A mistake in its mounts or egress exposes whatever it can reach.

## Alternatives considered

- **Adopt FreeHand as a fleet route now** — it would break the OAuth-only rule, run uncapped unless wrapped, and run unsandboxed. Each is a standing rule that came from an incident.
- **Use FreeHand's ChatGPT-plan sign-in to avoid metered spend** — no OpenAI model is in `ai_models.allowed`, which is ADR 0019's decision. FreeHand keeps its own OAuth client, so it would also be a second refresher beside #963's one-writer design.
- **Give FreeHand the Claude subscription token** — FreeHand does not support it and says so. That login is Claude Code's.
- **Run it on the node's local model at $0** — FreeHand's own result says weaker models do worse with it, the model's price is unknown to it so the dollar cap would cap nothing, and § 30.3 keeps a local model from being a session's default. A later arm at most.
- **Write a one-tool loop in-house** — arm B tests the idea with no new loop. A new loop is more harness to own, which is the cost this ADR sets out to measure.
- **Only use it as the maintainer's interactive tool** — allowed today inside a container, with no ADR, as Kilo is. It answers nothing about the fleet; F2 provides the container either way.
- **Wait for 1.0** — costs nothing to revisit. F1 does not depend on FreeHand at all, so it is worth doing now.
- **Ask upstream for `--max-cost-usd` and `--max-turns`** — worth doing, and it would retire the session-directory workaround. It is a write to someone else's repository, so it is the maintainer's to send.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
