# ADR 0027 — FreeHand on the local model: every agent run moves to the x870e node, a class of work leaves Claude when its eval set passes locally, and the rules that assumed a Claude login are revised

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1139 (merged 2026-12-08 by @bamr87)
- **Date**: 2026-12-08
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-08: "Build a plan to implement https://github.com/microsoft/FreeHand"), and redirected by him the same day ("I want to use the local llm instead of claude. the oauth only rule needs to be revised. the plan is to move all the harness and runs to the local server."), and given its goal ("the goal is to delegate work, sub-contract requests to xe, and utilize its capacity efficiently and continuously", where "xe" is read as the x870e node); he then decided D1 to D5 ("go with your recommendations on D1-D5"); the maintainer accepts or rejects it in this PR's review
- **Related**: the proposed amendment `local-executor` in this pull request ([amendment log](../amendments/README.md)) and the roadmap entry `agent-runs-on-the-local-node`, numbered at merge; [ADR 0002](0002-agent-step-specs-and-local-runner.md) (step specs, the local runner, its sandbox posture), [ADR 0003](0003-fleet-platform-nodes-iac-and-scale-out.md) (nodes), [ADR 0009](0009-agentic-efficacy-model.md) (the efficacy KPIs), [ADR 0019](0019-ai-providers-switchable-without-regression.md) (what a model switch takes; merged 2026-12-08 with its first phase: [docs/AI-MODELS.md](../AI-MODELS.md)), [ADR 0022](0022-home-grown-local-coding-model.md) (a home-grown coding model on the node, and the eval ladder; merged 2026-12-08: [docs/LOCAL-MODEL.md](../LOCAL-MODEL.md)), [ADR 0023](0023-edge-only-mac.md) (the edge-only Mac), [ADR 0024](0024-langchain-in-the-harness.md) (the LangChain adapter and its `local` tier), epic #632 ([the harness protocol](../prd/HARNESS-PROTOCOL.md)); [docs/ONPREM-COMPUTE.md](../ONPREM-COMPUTE.md), [infra/ollama/](../../infra/ollama/README.md), [docs/JEV.md](../JEV.md), [docs/KILO.md](../KILO.md), [docs/AI-INTEGRATION.md](../AI-INTEGRATION.md), [docs/HARNESS-OPS.md](../HARNESS-OPS.md#the-harness-standard); constitution § 10.5, § 10.8, § 10.9, § 11.8, § 12.3, § 13, § 17, § 26, § 28, § 29, § 30

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

### Needs assessment

**Who needs what.** The maintainer asked for a plan to implement [microsoft/FreeHand](https://github.com/microsoft/FreeHand), an agent harness released on 2026-12-01, and then set its direction: the local model instead of Claude, every harness and run on the local server, and the OAuth-only rule revised. Its goal, in his words, is to delegate work, sub-contract requests to the node, and use its capacity efficiently and continuously. The first version of this record, earlier in this pull request, proposed FreeHand on `claude-opus-5-5` with a metered key and set the local model aside. The direction reverses that: no Claude credential is involved, and Claude becomes the incumbent each class of work leaves, not the model FreeHand is tried on.

**What "every harness and run" is today.** `_data/agents.yml` registers 147 agents across 42 repositories: 129 agent steps in GitHub Actions (50 scheduled, 38 event-driven, 41 mention handlers), 9 scheduled local jobs, 5 loop steps and 4 JEV tiers. The hub owns 31 of them. By model, 72 name `claude-sonnet-5-5`, 10 `claude-opus-5-5`, 3 `claude-haiku-5-5`, 1 names both Haiku and Sonnet, 3 already name the local `qwen3-8b-cc`, and 58 name none.

**Evidence for the move.**

- Every Claude agent shares one subscription window. The standing rule "a spent Claude usage window is capacity, not a defect" exists because scheduled agents run into it.
- One credential, `CLAUDE_CODE_OAUTH_TOKEN`, is written into every fleet repository by the rotation loop (`harnesses.baseline.require_oauth_secret`). A run on the local model needs no credential at all.
- The node is there. Ollama serves a pinned model on the x870e's GPU, on loopback, at about 88 tokens a second ([infra/ollama/](../../infra/ollama/README.md), measured 2026-11-29). Three registered agents already run on it: JEV's local tier in shadow, the console's `assist-local`, and the LangGraph server.
- FreeHand suits a small window. Its system prompt is seven lines and it has one tool. The pinned model's window is 32,768 tokens, of which Claude Code's system prompt takes about 12,000 and Kilo Code's about 18,000.
- A smaller toolbox has already fixed a real failure here. With Kilo's 22 tools the local model sent an edit's arguments to `bash`; with six it stopped ([docs/KILO.md](../KILO.md)).

**Evidence against expecting it to be quick.**

- The pinned model is an 8B model. The hub's only evidence of it doing agent work is the eight conflict cases of `jev-tier1-local`, and [docs/KILO.md](../KILO.md) bounds its local worker to about three files and 200 lines.
- FreeHand's own paper ([arXiv 2612.02442](https://arxiv.org/abs/2612.02442)) reports its gain on frontier models and says "with lower-tier models the first-party harnesses win again". On a small model FreeHand may do worse than the local harness the fleet already has. That is measured before anything moves (phase L3).
- One GPU serves one stream (`OLLAMA_NUM_PARALLEL=1`). Every run in the fleet would queue behind every other.
- Six eval sets exist. Their five model sets cover issue intake, the CI failure analyst, the console assistant, the merge judge and tier-1 conflicts. Nothing yet grades the doctor, repository evolution, the scout, the implement tier, the weekly lanes or pull request review, and review and design have no automatic grader at all.
- FreeHand is alpha: four releases in its first six days.

**If nothing is decided.** Nothing breaks. The fleet stays on the subscription, and the node keeps serving three agents.

### Two moves, not one

The direction holds two moves that can be made separately.

- **Place**: where a run happens. Today that is a GitHub-hosted runner or the Mac. The target is the node.
- **Model**: what answers. Today that is Claude on the subscription login. The target is the pinned local model.

Place depends on neither FreeHand nor an eval: § 30.2 already lets a Claude Code session run on an enrolled node. Model does depend on evidence. § 13.4 moves a step to a cheaper model only if its evals still pass, and § 30.3 says the same of a local one. This record keeps § 13.4 as it is. It is the one rule here the direction did not ask to change, and it is what keeps the move from lowering the quality of what lands.

### What FreeHand is, on a local model

Read on 2026-12-08 from the repository's docs on `main` and from the source of the `freehand-ai` 0.1.3 wheel on PyPI (unpacked and read, never installed or run). Where the two disagree, the source is what is stated here.

| | Fact |
| --- | --- |
| Design | One tool, `bash`. A seven-line system prompt. The model edits its own transcript file to manage its context. After every turn the framework appends one line: turn, context size, tokens, cost, elapsed time |
| Maturity | MIT, Microsoft. `Development Status :: 3 - Alpha`. 0.1.0 on 2026-12-01, 0.1.3 on 2026-12-06. About 20,000 lines of Python, three runtime dependencies. macOS and Linux |
| Local route | Provider `openai-chat` with an `api_base`: requests go to `{api_base}/chat/completions` with `tools` and streaming. It ships a connection preset for Ollama (`http://localhost:11434/v1`, `auth: none`) and sends an `Authorization` header only when a key is configured. The model must support tool calls |
| Headless | `freehand -p TASK`, with `--json` for one event a line, ending in a `result` event with `status`, `summary`, `model` and `usage` (model calls, tool calls, input and output tokens, cost). Its benchmark adapter runs the whole runtime from a prepared session directory (`prompt.md`, `config.json`, `task.md`, then `run.sh`) and reads progress from `.state/meta.json` |
| Caps | `max_turns` (headless default 1000) and `max_cost_usd` are keys of a session's `config.json`; in 0.1.3 no flag sets either, and a fresh `freehand -p` run can be given neither. A dollar cap caps nothing on a $0 model. There is no token cap. A run stopped by a cap exits 0, with the reason in `status` |
| Cost | A model whose price FreeHand does not know accrues a cost of 0 and is marked `cost_known: false`. `pricing_per_token` is a session key, so the caller can state the price as zero |
| Context | With `context_window` set, automatic compaction (off by default) starts at the window less `reserve_tokens`. The defaults reserve 16,384 tokens and keep the last 20,000, which do not fit a 32,768 window: they are set per model in `compaction.model_overrides` |
| Agent context | In a trusted folder the first message carries every `AGENTS.md` from the repository root down. The hub's is about 32 KB, roughly 8,000 tokens, a quarter of the pinned window. Headless never asks about trust: an untrusted folder runs without it |
| Safety | "No sandbox and no approval prompt": every command runs with the caller's permissions. A `pre_bash` hook can refuse a command; hooks and settings come only from `FREEHAND_HOME`, never from a repository. With a local model the run needs no internet and holds no credential |

### Prior-art survey

| Candidate | Fit |
| --- | --- |
| FreeHand | The subject, and by the maintainer's direction the first tried. Small, MIT, and the only one here built for one tool and almost no prompt |
| The Claude Code CLI on the local endpoint | The incumbent: JEV's `tier1_local` runs this way in shadow, with `ANTHROPIC_BASE_URL` at Ollama. It has the fleet's flags (a tool allowlist, a turn cap). It spends about 12,000 tokens of the window on its prompt, needed overrides to stop it assuming a 1M window ("Autocompact is thrashing"), and depends on Anthropic's CLI accepting another endpoint. The arm FreeHand has to beat |
| The LangChain adapter ([ADR 0024](0024-langchain-in-the-harness.md)) | Already the fleet's route for model calls that are not agent sessions: its `local` tier checks the served digest, and `assist-local` is a read-tool agent on it. It has no shell by design. It keeps the work that needs no tool loop |
| Kilo Code ([docs/KILO.md](../KILO.md)) | The maintainer's editor harness: a local worker under a hosted orchestrator and validator. A hybrid, so not a way off Claude |
| OpenCode | A candidate runner in ADR 0022; bashOS already runs on it. Next to try if FreeHand fails gate G1 |
| A self-hosted Actions runner on the node | Moves place without changing how a step starts. § 30.5 allows one only for `schedule` and `workflow_dispatch` workflows on the default branch, behind fences, and the fleet's repositories are public. Not a route for event-driven steps |
| HarnessRouter and UHP | A routing layer that could wrap FreeHand later; [the harness-protocol PRD](../prd/HARNESS-PROTOCOL.md) keeps it as an optional adapter |

### Where the direction meets the fleet's rules

| Rule | Where it lives | What it says today | What it becomes | Changed by |
| --- | --- | --- | --- | --- |
| Who executes | Constitution § 26.1, § 10.9 | Every software change "is executed by Claude Code"; AI work runs "in a local Claude Code session" | A local executor may execute a class of work, under the conditions below | Amendment `local-executor`, in this pull request |
| A local model in a session | Constitution § 30.3 | It "never becomes the default model of a session. Claude Code with an allowed Anthropic model stays the executor for implementation and review" | It is the model of a session, and an executor, only under a new § 30.6: pinned, eval passed and recorded, capped, in a container with no credential, proposing through a filer, switched and registered | The same amendment |
| Claude auth is OAuth only | The `AGENTS.md` standing rule; `_data/fleet.yml` `ai_auth`; the `claude-auth` and `claude-run` actions; `ai-lane.yml` | Every model call takes a Claude credential in the repository's `CLAUDE_AUTH_ORDER`, default `oauth`, the API key disabled since 2026-11-15 | A call takes its credential from its route. A local route carries none. A Claude route follows `CLAUDE_AUTH_ORDER` as now, and stays OAuth only until the last one is gone | Phase L1, held for the maintainer |
| Every repository holds the OAuth secret | `harnesses.baseline.require_oauth_secret: true` | A repository without `CLAUDE_CODE_OAUTH_TOKEN` is a coverage gap | Asked only of a repository that still has an agent on a Claude route | L1 for the rule; L7 for each removal |
| The `auth-ordered`, `budget-cap` and `turn-cap` controls | `harnesses.standard.controls`, their detectors in `harness_registry.py`, `test_ai_budget.py` | Written as Claude Code's flags: `CLAUDE_AUTH_ORDER`, `--max-budget-usd`, `--max-turns` | Written as what they hold: a credential by route; a ceiling in dollars on a Claude route and in turns, tokens and wall-clock time on a $0 route; a turn cap wherever the runner takes it | L1 |
| The routes | `harnesses.standard.routes` | No local route: a local harness is not a fleet route | A local route is listed, and becomes standard when its runner passes gate G1 | L1 lists it; G1 decides |

Unchanged, and relied on: § 13.3 (a pin by tag and digest), § 13.4 (cheaper only if green), § 30.2 (work that prefers the node falls back or waits, and says which), § 30.4 (local runs are $0 metered, carry the cost source `local`, and state their energy), § 30.5 (the runner fences), § 10.5 and ADR 0023 (nothing new on the Mac), § 12 (the same gates and review for every pull request).

## Decision

1. **Place and model move separately.** Every run moves to the node as soon as its deploy step allows, on whatever model it uses today. A class of work then moves to the local model on its own evidence.
2. **FreeHand runs the local agent sessions, and only those.** Work that needs no tool loop (deciding, labelling, a bounded analysis) goes through the single-call `local` tier ADR 0024 already built. FreeHand takes the work that needs a shell and a working tree.
3. **FreeHand runs in a container on the node, with no credential and no network beyond the model server.** A run starts from a session directory the fleet's runner prepares. The runner writes `config.json`: the provider and endpoint, the pinned model, `max_turns`, the context window and compaction settings, a price of zero, a filtered shell environment and an untrusted folder. It checks the served digest against the pin first, holds a token and a wall-clock ceiling from outside, and reads the outcome from `result.status`, never from the exit code.
4. **FreeHand cannot give a tool allowlist, and that is declared.** Its one tool is a shell, so the container is what bounds a run: an unprivileged user, the work tree as the only writable mount, no home directory, no SSH agent, no container socket.
5. **The runner proposes; a filer files.** The container holds no GitHub credential. A run's output is a diff and a result. A separate filer, outside the container, opens the pull request on the OPS remote-write path (§ 11.8), and the pull request says which model and runner wrote it and meets the same gates and review as any other.
6. **A class moves on its eval set, in three steps.** Shadow: the local attempt is recorded and never used, as JEV's local tier is today. First: the local attempt is used when it passes its checks, and the hosted tier above it takes what fails. Sole: the hosted tier is removed, and a failed attempt waits for a person. Each step is a gated change that carries the recorded runs. The classes are the rungs of ADR 0022's ladder, and where its parity rule exists for a rung, that rule decides. A class of work here is a kind of work one eval set grades: in `_data/fleet.yml`, the agents an `ai_models.evals` entry covers. It is not one of the model classes of `ai_models.classes`, which say which model a kind of work is bound to; `local` there is the model a class of work moves to. The move uses what ADR 0019's first phase put on `main`: the recorded run is a row in `_data/eval_runs.yml`, and `tools/dash ai switch` says whether every agent the move touches is proven.
7. **Event-driven steps leave Actions; Actions does not arrive on the node.** A poller on the node reads what a step would have reacted to, applies the trusted-author rule, and queues the task. GitHub Actions keeps the deterministic work: tests, the drift gate, the site build.
8. **The node is a sub-contractor with one queue.** One operation hands the node a task: a repository state, an instruction, the check that grades it, its ceilings and a lane. A Claude Code session, a loop step, the console and the poller all use that one operation, from `tools/dash`, the console and the fleet MCP server, and each gets back a diff, the check's result and the run record. The model server takes one stream, so the queue holds a lease on it and orders work by lane: a person waiting, then an event, then a schedule, then fill. What a caller may do with a result follows decision 6: in shadow it is recorded and never used.
9. **Idle time is spent on evidence.** When no task is waiting, the queue runs fill work, in units short enough that a waiting person's task starts at the next boundary: shadow attempts of the classes still on Claude, eval-set runs, and several attempts at one task with the check choosing among them. That is the work whose records let a class move, so the node's spare capacity is what pays for the move. The queue reports the card's busy share, the wait by lane, and accepted outcomes per kilowatt-hour, which is what the efficacy contract's accepted outcomes per dollar becomes on a $0 route.
10. **The rules change in two layers.** The constitutional layer is the amendment in this pull request. It binds no class by itself: it makes each later move a one-line change with evidence, not another amendment. The harness-standard layer, the OAuth-only rule included, is phase L1, and it changes in the same pull request as the detectors that grade it.
11. **The base model is chosen by the ladder.** FreeHand is first tried on the pinned `qwen3-8b-cc`, because it and its eval sets exist. A stronger base is ADR 0022's choice; a new pin re-runs every eval set the old one held.
12. **Not decided here.** What the maintainer runs in his own interactive sessions; training (ADR 0022); a second hosted provider (ADR 0019); bashOS's engine, which is that repository's decision.

### Phases

| Phase | What | Done when | Needs from the maintainer |
| --- | --- | --- | --- |
| L0 Record and rule | This ADR and the amendment `local-executor` (constitution § 10.9, § 26.1, § 30.3, new § 30.6). After the merge, one epic with a sub-issue per phase below | The pull request is merged | The merge, which accepts the plan and ratifies the amendment; a yes to file the epic (§ 11) |
| L1 The standard learns a local route | One pull request, opened with `needs-amr`: `ai_auth` by route, with a `local` method that names no secret; `require_oauth_secret` asked only where a Claude route remains; `auth-ordered`, `budget-cap` and `turn-cap` restated, with their detectors and `test_ai_budget.py`; the local route listed, not yet standard; the `AGENTS.md` standing rule, its agent-roles table and [docs/AI-INTEGRATION.md](../AI-INTEGRATION.md) rewritten to match | `tools/dash harnesses` grades every Claude route exactly as before, held by a golden test, and grades a local fixture with no gap; `tools/check-drift.sh` is green | The merge. Since the merge-gate amendment merged on 2026-12-08, a change to a fleet standard or to credentials needs only a second read (§ 12.8); this one revises a rule the maintainer asked to revise, so it carries `needs-amr` and waits for him (§ 12.3) |
| L2 FreeHand on the node | A `freehand` container profile on the node: an image built from the PyPI release with its version recorded, the `fleet` network, egress to `ollama` only, an unprivileged user, no secret. The runner of decision 3, and the queue and hand-off operation of decision 8. A kill switch, off unless `true`; the `_data/agents.yml` entry; run records with the cost source `local`; `docs/FREEHAND.md`; an F5 entry in `.vscode/launch.json` | In the container: a tool-calling round trip against the pinned model; a run stopped at its turn, token or time ceiling is reported as stopped, never as passed; a command that reaches for the network fails; nothing outside the work tree changes; a wrong digest is refused; the switch stops it; a task handed to the node from a session comes back with its diff, its check's result and its record | A deploy yes for the node (§ 10.5, § 30.1) |
| L3 The first measurement | `jev-tier1-local` on the same pinned model through two runners: the Claude Code CLI on the local endpoint, as JEV runs it today, and FreeHand. `t1-intake`, `pr-ai-analysis` and `console-assist` on the local model through ADR 0024's adapter. Each run records the runner and its version, the model's digest, pass or fail, turns, tokens, wall clock and energy. The eval runner (`tools/evals.py run --record`) calls a model only through the Claude Code CLI today, and its row in `_data/eval_runs.yml` names no runner: this phase gives it a second runner and adds those fields to the row. These runs are the queue's first fill work (decision 9) | One whole recorded run per arm | Nothing: $0 metered |
| G1 The runner | Read L3 | The verdict is recorded in this ADR as a phase line: FreeHand is the local runner, or the incumbent stays and OpenCode is tried next | The verdict |
| L4 Every run on the node | [ONPREM-COMPUTE.md](../ONPREM-COMPUTE.md#9-rollout)'s session-host phases, widened: systemd timers for the local jobs, the loop steps and the JEV sweeps; the hub's scheduled agent steps run from their local entry points on the node, and their workflow steps are switched off; a local entry point for each step that lacks one (efficacy rule R6 has 75 open); the queue's lanes and its report (decisions 8 and 9) | Each moved agent's inventory entry names the node as its trigger and its hosted step is off; the queue reports the card's busy share, the wait by lane and accepted outcomes per kilowatt-hour | Each deploy; each switch |
| L5 Classes move to the local model | Per class, the three steps of decision 6. The order is deciding and explaining (single call), then repair (FreeHand). The eval set for a class that has none is written first. Until a class's set passes locally, Claude Code runs it on the node with the local attempt first (D1). Review, design and the close-out stay on Claude until a sample the maintainer grades (D2) | A gated pull request per step, carrying the recorded runs; the pin's `evals` list names the set | Each merge |
| L6 Events without Actions | The poller and the filer of decisions 5 and 7, in one repository first; then a kit change that turns the seeded workflows' agent steps off, fanned out as pull requests | The first repository's event-driven and mention steps are answered from the node for 14 days, with latency and outcomes recorded | The first repository; the fan-out |
| L7 Implementation, and the credential leaves | Scoped implementation through FreeHand under § 30.6, on the base ADR 0022's ladder picks. Claude reviews what it writes, and the maintainer where the pull request is gated (D4). A repository with no Claude route left stops receiving `CLAUDE_CODE_OAUTH_TOKEN` from the rotation loop, and the audit lists its secret as removable | Per class and per repository | Each binding; each secret removal, which is a repository setting and his alone |

**Proposed threshold for G1** (the maintainer's to change). FreeHand becomes the local runner when, on `jev-tier1-local` and the same pinned model, it passes at least as many cases as the incumbent, every stop at a ceiling is reported as a stop, and each control of § 30.6 is shown by a test or declared as missing. Eight cases cannot show parity. They can show a runner that does not work, which is what this gate is for; a class's own move is decided on its own set.

### Decisions that are the maintainer's

Decided on 2026-12-08, in his words: "go with your recommendations on D1-D5".

| | Question | Decided | Not chosen |
| --- | --- | --- | --- |
| D1 | What runs a class before its eval set passes locally? | Claude Code on the node, with the local attempt first and Claude above it. Nothing stops and nothing lands worse | Switched off until it passes: Claude would leave at once, and the doctor, repository evolution, the implement tier and the weekly lanes would stop meanwhile |
| D2 | Review, design and the close-out have no automatic grader. How do they move? | They stay on Claude until a sample the maintainer grades says otherwise | They move on his word; they stop |
| D3 | Which base is FreeHand first measured on? | The pinned 8B model now. ADR 0022's ladder picks the larger base | A larger base pinned before L3 |
| D4 | Who reviews what a local executor wrote? | Claude, and the maintainer where the pull request is gated. A second pinned local model takes review over only when review itself has moved under D2. This row listed its options without marking one; this is the one that follows from D2 and from § 30.6 (d), and it is his to correct | A second pinned model reviewing from the start |
| D5 | Does the amendment ride in this pull request? | It does: one merge accepts the plan and ratifies the rule | Split into its own pull request |

## Consequences

**Positive**

- A run on the local model holds no credential and needs no internet, so the container is a tighter boundary than any hosted agent step has today.
- Local runs are $0 metered and stop drawing on the subscription window. Hosted runner minutes fall as agent steps leave Actions.
- `CLAUDE_CODE_OAUTH_TOKEN` leaves each repository whose agents have all moved: one secret fewer in up to 42 places, and less for the rotation loop to do.
- FreeHand gives the pinned window back: its prompt is a few hundred tokens where the incumbent's is about 12,000.
- The node's idle time produces the recorded runs that let classes move, so its spare capacity is used and the move does not wait on anyone's attention.
- The harness standard stops being written in one vendor's flags, which is what ADR 0019 and epic #632 need from it too.

**Negative**

- The quality risk is real. Nothing in the hub's records says the pinned 8B model can do scoped implementation, and FreeHand's own result predicts it does worse than a first-party harness on a small model. Decision 6 is what contains that risk; it does not remove the wait.
- One stream at about 88 tokens a second is at most about 7.6 million generated tokens a day if the card never idled, before prompt evaluation. The queue's real throughput is unknown until L4 measures it, and a person waiting on a mention will wait longer than they do now. Continuous use is also continuous power draw, stated as energy beside the runs (§ 30.4).
- The node becomes the place everything runs. § 30.2 still holds, so when it is down, work waits and says so; once a class is sole, nothing takes it over.
- A third-party alpha tool, used through a session-directory mode its own benchmark adapter uses but its docs do not promise. The runner may need rework at any release, and the fleet's rule is no version pin.
- Polling is slower than an event, and the poller and filer are new machinery to own.
- ADR 0019 and ADR 0022 merged on 2026-12-08, while this pull request was open. Each says who executes is unchanged and puts the executor amendment last (ADR 0019's phase P6, ADR 0022's decision 12). This record brings that step forward and changes nothing else in them. If it is ratified, their two lines describe the order as it was planned, not as it happened.

## Alternatives considered

- **Keep the first version: FreeHand on `claude-opus-5-5` with a metered key** — superseded by the maintainer's direction. It also needed the one thing the fleet switched off on 2026-11-15, an Anthropic API key.
- **Keep the Claude Code CLI as the local runner and skip FreeHand** — it works today and has the fleet's flags. It is the incumbent arm in L3, and it stays if FreeHand does not beat it. It costs a third of the window and keeps the local route dependent on Anthropic's CLI.
- **Give the LangChain agent a shell** — ADR 0024 keeps it read-only by design. A shell tool there would be a new agent loop written in-house, which is more harness to own than adopting one.
- **Put a self-hosted runner on the node and leave every workflow as it is** — the least work. § 30.5 forbids it for anything a fork can trigger, and 79 of the 129 agent steps are event-driven or mention handlers.
- **Switch every Claude agent off now** — the direction taken literally, and the option D1 did not choose. Everything above bounded repair would stop until a local model can do it.
- **A hosted open-weight model through a gateway** — stronger models at once, but it is a new metered key and not the local server.
- **Pin a larger base first and adopt FreeHand later** — the measurement in L3 is cheap and says whether the runner or the base is the limit, which decides what to spend effort on next.
- **Leave the executor amendment until last, as ADR 0019 and ADR 0022 order it** — their order was written before the direction. The amendment as drafted binds nothing until a class's evidence exists, so ratifying it first costs nothing and removes a second constitutional change later.
- **Ask upstream for `--max-turns` and a token cap** — worth doing, and it would retire the session-directory workaround. It is a write to someone else's repository, so it is the maintainer's to send.

## Supersedes / Superseded by

- Supersedes: none in whole. In part: the order in which [ADR 0019](0019-ai-providers-switchable-without-regression.md) (phase P6) and [ADR 0022](0022-home-grown-local-coding-model.md) (decision 12) place the executor amendment. Their other decisions stand
- Superseded by: none
