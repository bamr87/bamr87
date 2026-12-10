# ADR 0022 — A home-grown coding model on the x870e node: the fleet owns the yardstick, the harness, the data and the adapters, serves an open-weight base under them, and a class of work moves to it only on recorded parity

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1028 (merged 2026-12-08 by @bamr87)
- **Date**: 2026-11-29
- **Deciders**: proposed by an agent at the maintainer's request (2026-11-29: "Build an epic plan to build and train a local LLM for coding in the x870e machine. The goal is to customize, train, and optimize a home grown model. The goal is to design and build a local harness model that can be optimized to match accuracy and quality of more advanced models such as fable."), and directed by him the same day on what the sessions are for ("the claude code sessions is not being used for training data, but will be used to review/compare/analyze/derive into knowledge sources that can be augmented or contextually engineered to be used by a local LLMs. the sessions will be used for validation and evaluation of the entire harness/RAG. in other words, we want to analyze and infer from the metadata of the sessions, commits, and context and output learnings and standards.")
- **Related**: constitution § 10.5, § 10.7–10.9, § 11.8, § 13.1–13.4 and § 13.8–13.9, § 17, § 26, § 28, § 29, § 30 ([amendment 0033](../amendments/0033-onprem-compute.md)); [docs/LOCAL-MODEL.md](../LOCAL-MODEL.md) (the plan and its phases); [docs/ONPREM-COMPUTE.md](../ONPREM-COMPUTE.md) (the node); [docs/EVALS.md](../EVALS.md), [docs/JEV.md](../JEV.md), [docs/LEARNING.md](../LEARNING.md), [docs/HARNESS-REFINEMENT.md](../HARNESS-REFINEMENT.md) (the experience library and the incident reflector), [docs/KILO.md](../KILO.md); [ADR 0003](0003-fleet-platform-nodes-iac-and-scale-out.md) (nodes), [ADR 0004](0004-recursive-harness-refinement.md) (harness refinement), [ADR 0009](0009-agentic-efficacy-model.md) (the agent inventory), [ADR 0010](0010-fleet-graph-and-outcome-learning.md) (outcomes); ADR 0019 (provider switch, proposed in pull request #1005); epic #632 (the agent-loop contract); `FF-NEW:local-coding-model`

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

### Needs assessment

**Who needs what.** The maintainer asked for three things: a coding model that runs on his own machine, one he can customize and train, and a harness around it that can be optimized until its quality matches the frontier hosted models. The ratified on-premise plan ([ONPREM-COMPUTE.md](../ONPREM-COMPUTE.md), constitution § 30) stops short of this: it gives local models embeddings, bulk text work and a small conflict tier, and says they do not do implementation or review. The same day he set what the fleet's Claude Code sessions are for. They are not training data. They are analysed, with the commits and the context around them, into learnings and standards that a local model reads as context, and they are what the harness and its retrieval are validated against.

**Evidence: what the machine can do.** Read from vendor documentation and community reports on 2026-11-29; the sources and their confidence are in [LOCAL-MODEL.md, section 2](../LOCAL-MODEL.md#2-the-machine-and-what-it-can-do).

- It has one Radeon RX 9070 XT with 16 GB of memory. There is no CUDA. AMD's ROCm supports the card for PyTorch training on Ubuntu and RHEL only, so training runs in AMD's Ubuntu container.
- A first slice already runs on it, as the hub's documents of 2026-11-29 record: SteamOS with rootless Podman, Ollama with ROCm in a container, a pinned Qwen3 8B at about 88 tokens a second, JEV's local tier in shadow and Kilo Code's routing. The harness's own prompt takes 12,000 to 18,000 of that model's 32,768 tokens. Nothing has been trained on it.
- It can serve a dense model of about 27 billion parameters at about 4 bits per weight, entirely on the card, with a context window of 32,000 to 36,000 tokens.
- It can train adapters for models up to about 9 billion parameters, and only on short examples. The published floor for 4-bit adapter training of a 27-billion-parameter model is 22 GB, which this card does not have. On a 16 GB card, an 8-billion-parameter model trained at 2,048 tokens and failed at 4,096.
- One open community report says half-precision training faults this card within about 100 steps and full precision is stable. It is unanswered and untested on the current ROCm release.

**Evidence: the gap.** On Terminal-Bench 2.1 as run by one independent lab, the best open-weight model that fits this card scored 58.4 and the best hosted model 87.6. On SWE-bench Verified, which that lab has archived as saturated, the figures were 86.0 and 97.0. Both open-weight figures are for full-precision weights; no benchmark of the 4-bit builds this card runs was found. Independent runs of models under 14 billion parameters sit between 16 and 30 on the first benchmark. No model that fits this machine matches a frontier hosted model in general, and nothing in this record claims one will.

**Evidence: what moves a small model, and what does not.**

- Fine-tuning weak bases on agent trajectories bought 15 to 50 points in published work, at a cost between 40 GPU-days and several thousand datacenter GPU-hours. The strongest 2026 bases gained less, and one 27-billion-parameter model gained nothing from a reinforcement-learning run.
- Training on one repository's own tasks is the result closest to this ask: 8,000 trajectories from a single repository matched or beat the teacher model on two repositories of three.
- Harness gains are real for weak models and small for strong ones. Sampling several attempts and selecting by tests bought 6 to 17 points for 8 to 16 times the inference. Trimming old tool output under a tight context window took one model from 43 to 72 solved tasks of 169. Swapping one whole harness for another on a fixed strong model moved scores 2 to 5 points, about the size of rerun noise.

**Evidence: what the fleet already has, and what it lacks.**

- The yardstick is too small. The hub has five eval sets with 97 cases, one of them deterministic. The only model result on record is the pinned local model's 4 of 8 on its own set. Twenty paired cases can only show a gap larger than about 16 points; showing that two systems are within 5 points takes several hundred test-graded tasks.
- The raw material exists: 14,109 commits across 41 repositories and 1,959 in the hub, and 761 merged pull requests in the lake's window.
- Most of a local runner's controls exist: JEV's tier ladder discards a failed attempt and hands it up, runs in a throwaway workspace and ledgers every attempt; the code index, the context pack and the experience library already feed an agent its context; outcome learning already reads what landed and what was rejected.
- The knowledge base exists in small. The lake holds each local session as rows per session, per turn and per tool call: 1,673 sessions and 114,295 tool calls, 2,575 of them failed. The experience library holds 10 human-reviewed lessons that the context pack hands to every local attempt, and the incident reflector turns a week of incidents into candidate lessons. Nothing mines the whole record, joins a session to what became of its work, turns a repeated lesson into a standard, or measures whether a lesson helps. The lake's turn table failed SQLite's integrity check on 2026-11-29.

**Constraints.**

- § 13.3 and § 13.4: a model is pinned by exact version, and a step moves to a cheaper model only if its evals still pass. § 30.3 adds: pinned by tag and digest under a `local` provider, no secret, never a session's default model.
- § 26, § 28 and § 30.3: Claude Code with an allowed Anthropic model is the executor for implementation and review. This record does not change that.
- § 10.5 and § 13.6: every step that changes the node is a deploy the maintainer approves. § 10.7: cost is stated honestly; local inference is $0 metered and still draws power.
- § 29: every scheduled job that reaches a model is a registered agent with a switch, a cap, a run record and KPIs.
- The hosted providers' terms. Anthropic's Usage Policy, as read on 2026-11-29 (effective 2026-11-12), bars using outputs to train an AI model without Anthropic's prior authorization, and makes no exception for personal use. OpenAI's policies carry a comparable bar and extend it to labels, scores, rewards and filters. The text names training; it does not name reading one's own sessions or giving what was learned from them to another model as context. That is this record's reading of public pages, not legal advice. The lake holds 1,673 Claude Code sessions. Of the 16,068 commits in the hub and its 41 repositories, 3,579 carry an agent co-author trailer and 4,027 have a bot or agent author; the two overlap, and both undercount. The earliest trailer is dated 2025-07-03, and 2,843 commits predate 2025.
- One GPU: serving and training cannot run at once.

**If nothing is decided.** The node serves stock models with whatever harness arrives with them, and nobody can say whether a change helped. A fine-tune is attempted on trust, on data nobody recorded the origin of. The first open-weight model good enough to take real work goes unnoticed, because nothing measures it on the fleet's own tasks.

### Prior art survey (§ 10.8)

| Candidate | Fit | Decision |
| --- | --- | --- |
| Pretraining a model from scratch | Thousands of datacenter GPU-days; one 16 GB card cannot | Rejected. Home-grown means the parts in decision 1 |
| An open-weight base, served quantized | The 27-billion-parameter class fits at 4 bits and is the strongest that does | **Adopted** as the base, chosen by the ladder and never by reputation |
| llama.cpp's server | Adapters at start, grammar and schema-constrained output, prompt cache, OpenAI and Anthropic Messages endpoints, a mature Vulkan path on this card | **Adopted** to serve the adapted model |
| Ollama | The ratified serving layer; bakes an adapter in at create time, and its current docs no longer describe adapters | Kept for embeddings and stock models, as ratified |
| vLLM on ROCm | Loads and unloads adapters at run time; AMD documents it for this card, with long warm-up on Radeon | Deferred: revisit if adapter switching binds |
| Hugging Face PEFT and TRL with bitsandbytes; Unsloth | AMD validates the first on this card (October 2026); both document 4-bit adapter training on ROCm | **Adopted** as the trainer, in AMD's Ubuntu container |
| Training over Vulkan; llama.cpp's own fine-tune | Shown only on models under 2 billion parameters, or marked work in progress | Rejected |
| Claude Code's CLI against a local Anthropic-compatible endpoint | The fleet's existing runner and controls, with a local model behind it; JEV's local tier already runs this way, in shadow | Candidate runner, judged on the ladder and the conformance suite |
| Kilo Code as the hub configures it | A local worker under an Opus orchestrator and a Sonnet validator; it runs on the node today | Candidate runner, scored as the hybrid it is, with its hosted spend beside its pass rate |
| OpenCode | A provider-neutral agent loop; bashOS already runs on it | Candidate runner, judged the same way |
| HarnessRouter and the Unified Harness Protocol | One API over many harnesses | Not adopted here: ADR 0019 already borrows its conformance idea, and the harness-protocol PRD keeps it as an optional adapter |
| Writing an agent loop | Full control | Rejected unless every candidate runner fails conformance |
| SWE-smith, R2E-Gym, SWE-rebench: tasks mined or synthesized from a repository, validated by tests | Builds graded tasks from history with no teacher model | **Borrowed** for the ladder and the data factory |
| Training on trajectories from an open-weight teacher (SERA, SWE-Master, Open-SWE-Traces) | Reached 50 to 62 on SWE-bench Verified with no proprietary teacher | **Borrowed**: the teacher is an open-weight model run locally |
| Training on a hosted model's sessions | The richest data the fleet holds | Rejected: the provider's policy bars it without prior authorization, and the maintainer has directed that they are not training data |
| The experience library, the incident reflector and the lake's session tables (ADR 0004) | Human-reviewed lessons that the context pack already hands to every local attempt; a weekly reflection over incidents | **Extended** into the knowledge base: the whole record mined, learnings ratcheted into standards, and what they add measured |
| Memory distilled from past trajectories, in published 2026 work (abstracts only) | 4.7 points on SWE-bench Verified in one study; helpful when summarized and selected well and of little or negative benefit when not; no gain over a plain agent given the same tokens in a study of web agents | **Borrowed** with its caution: selection under a budget, measured on the dev split |
| Raw session transcripts retrieved into the local model's context | The whole record, unreviewed | Rejected as the default: private text, large, and not checked by anyone. `tools/dash lake recall` stays a lever to measure |
| Rejection-sampling the model's own successes | Mixed: one study lost points, a later one gained by masking failed steps | Tried late, behind the ladder |
| Renting a GPU for a training run | A few dollars to a few tens of dollars for the hours an adapter needs | An option at a gate, never a default |

**Build versus adopt.** Adopt the base, the server, the trainer and the runner. Build what cannot be bought because it is made of the fleet's own work: the ladder, the knowledge base, the data factory with its provenance rules, the promotion rule, and the thin commands that tie them to the controls the hub already has.

## Decision

1. **Home-grown means the parts the fleet can own.** The base is an open-weight model, chosen by evals and replaceable in one line. What the fleet builds and keeps is the yardstick (a coding eval ladder from its own history), the harness (the runner's configuration, context and verification), the knowledge base (learnings and standards drawn from the fleet's own sessions, commits and context), the data (verified tasks with recorded provenance), the adapters trained on that data, and the loop that improves them. The base improves on its own as open models are released; these parts are what compound.
2. **The local system sits below the hosted tiers and hands every failure up.** A local attempt that fails a deterministic check is discarded and the next tier takes the task, as JEV does today. Adding the local system can therefore cost time and energy, and it lowers the quality of what lands only where a deterministic check misses a fault: [JEV.md](../JEV.md) records a local resolution that passed `validate()` and still dropped a dependency. So a local result is read against what the next tier would have done until its rung is held (decision 4), and that is what "no regression" means here.
3. **The yardstick comes first.** Before anything is trained, a coding eval ladder is mined from the fleet's own history, graded by tests and gates, split by time into train, dev and test, and run on the hosted models so the gap is a number. `test/evals/` holds it and `tools/evals.py` runs it; results are kept as ADR 0019 keeps them.
4. **Parity is per rung, paired and recorded.** The ladder has rungs from classification to scoped implementation ([LOCAL-MODEL.md, section 4](../LOCAL-MODEL.md#4-the-yardstick-rungs-and-parity)). The local system holds a rung when, on the same test-split tasks, its pass rate is not worse than the hosted incumbent's by more than a margin fixed before the run, no guard case fails, and the runner passes conformance. A rung with too few tasks to show that states its minimum detectable difference and is not called parity.
5. **Levers are pulled cheapest first, and kept only on a measured gain.** The order is: the base, the scaffold (constrained tool calls, context budget), retrieval and the knowledge base, test-time compute (several attempts selected by tests, in the node's idle hours), a verifier, then weights. Tuning reads the dev split only; the test split is read for promotion decisions and nothing else.
6. **Serve the strongest base the card holds, train what the card can, and rent only at a gate.** The served coding model is the largest that fits at 4 bits. Adapters the card can train (small bases, short examples) are trained on the node. An adapter the card cannot train is a rented GPU for a few hours, and that is a spend the maintainer approves each time, with only data the data rule allows leaving the house.
7. **Training signals come from execution and from people, never from a hosted model.** Nothing a hosted model wrote is used to train unless its provider has authorized that in writing: not a session transcript, not a judge's verdict used as a label, score, reward or filter, and, until the maintainer has settled the question with the provider, not code or issues an agent session authored. Until then the training corpus is built from permissively licensed public data, from tasks over repositories and history that people wrote, and from trajectories that open-weight models produce locally and execution verifies. The fleet's agent-touched history and its sessions are used to measure and to learn from as context (decision 13), not to train. Claude Code builds the machinery and produces none of the examples. A hosted model's work is measured against and analysed, and never trained on.
8. **Everything trained is traceable.** A dataset has a manifest (sources, counts, licenses, split dates, redaction report, hash). A training run has a manifest (base digest, dataset hash, configuration, seed, hours, energy). A served model is pinned by tag and digest under `ai_models.allowed.local` (§ 13.3, § 30.3), and the pin names the adapter's digest and the dataset's hash.
9. **Promotion is champion against challenger, and it is gated.** A new adapter or harness configuration replaces the current one only when it beats it on the target rung by more than noise, regresses no other rung past the margin, passes the guard set, and loads in the serving runtime with matching outputs. The change is a pull request that carries the recorded runs; no agent merges it. Demotion is automatic and needs nobody's approval.
10. **The runner is adopted and held to the same controls.** The local runner is one of the candidates above, chosen on the ladder. It passes ADR 0019's conformance suite or declares each control it cannot give. It holds no GitHub credential: it proposes, and a separate filer applies, as the scout does. It is never the default model of a session (§ 30.3).
11. **The loop is a registered agent.** The collector, the trainer and the judge run on a timer on the node behind a § 17 switch that ships off, with caps in hours and energy, a run record with cost source `local`, and an entry in `_data/agents.yml` (§ 29). Serving and training share one GPU through a lease; work that prefers the local system waits or falls back, and says which (§ 30.2).
12. **Who executes is unchanged.** Rungs up to bounded repair are tiers under § 13.4 and § 30.3 and need no new rule. Implementation work on a local runner needs the executor amendment ADR 0019 already names as its last phase, and only the maintainer ratifies one.
13. **The fleet's sessions are a knowledge source and an evaluation set, never a training set.** By the maintainer's direction, the Claude Code sessions, the commits and the context around them are analysed, from their metadata, into learnings and standards. A learning is an experience-library entry and reaches `main` by a reviewed pull request, as now. A learning that holds across enough cases is proposed as a standard, a check where one can be written and a rule where it cannot, by a gated change. The local system reads both as context: retrieved by repository, kind of work and cue, under a token budget, and measured like any other lever. The same record validates the harness and its retrieval, through sets graded by recorded files, by execution and by counts, never by a model and never by likeness to a hosted transcript; a promotion still rests on the ladder alone. Two walls hold. Nothing derived from a hosted session is a training example, a label, a reward or a filter, or sits in the context of a trajectory collected for training. And a knowledge pack built for an eval run holds only items older than the tasks it is run on.

### Phases

Each phase after P0 is a sub-issue of the tracking epic that follows acceptance; scope, acceptance criteria and guardrails for each are in [LOCAL-MODEL.md, section 7](../LOCAL-MODEL.md#7-the-phases).

| Phase | Delivers | Changes a machine or spends? |
| --- | --- | --- |
| P0, this pull request | This record, the plan, the roadmap entry | No |
| P1, the node | Enrolment finished; the server for adapted models; the training container; smoke runs that settle the precision fault and the adapter-to-server path | The node; the maintainer deploys |
| P2, the yardstick | The ladder, its splits and graders; the hosted baseline; the gap table | The baseline spends on the subscription, capped and approved |
| P3, the runner | One runner adopted, conformant, in shadow, with no credential | The node runs it |
| P4, the knowledge base | Learnings and standards mined from the sessions, commits and context; retrieval over them; the retrieval, trap and effort sets | A capped reflector session spends on the subscription; the rest is $0 |
| P5, harness before weights | Each cheap lever measured on the dev split, the knowledge base among them; the harness-only ceiling | Energy only |
| P6, the data factory | Verified tasks with provenance; the first dataset manifest | Energy only |
| P7, the first adapter | One adapter trained, converted, judged, and promoted or rejected | Energy; a rented GPU only if approved |
| P8, the loop | Collect, train, judge and propose, on a timer | Energy; behind a switch |
| P9, earned work | A rung moved to the local system on recorded parity | A gated change per rung |
| P10, surfaces | The parity table on the console, the CLI and the MCP server | No |

## Consequences

**Positive**

- The question "can a local model do this work?" gets a number per class of work, on the fleet's own tasks, instead of an opinion.
- Quality is held by the same gates as today: the local system only adds attempts, and a failed one is discarded. A fault a gate misses is the one way it can lower what lands, and decision 2 says how that is watched.
- The ladder outlives every model. When a better open-weight base is released, trying it is one line and one run.
- The fleet gains a coding eval large enough to judge any model change, hosted ones included, which § 13 asks for and the hub does not have.
- The data rule is written to keep the project inside the hosted providers' terms, the provenance scan tests what it admits, and every training example's origin is answerable.
- The knowledge base serves every agent from the day its first learnings land, the hosted ones included, because the context pack already feeds each local attempt. It is worth having even if no local model ever takes a rung.

**Negative**

- General parity with a frontier hosted model is not on offer on this hardware, and the plan says so. The likely outcome is that the lower rungs move and the upper ones do not.
- The card cannot train the model it serves best. The strongest adapter needs a rented GPU or more memory, so "trained on the x870e" is true for small adapters and not for that one.
- The data rule keeps the richest data the fleet holds, its own agent sessions, out of training, along with every commit since 2025-07-03 that the maintainer has not attested (in the hub, all but 19 of its 2,332 commits on 2026-12-10). What remains to train on is older history, public data and self-generated trajectories, and one study found the last can make a model worse. The sessions inform the knowledge base instead.
- The knowledge base competes for a small window: the harness's own prompt takes 12,000 to 18,000 of the pinned model's 32,768 tokens. Published evidence that added context helps is mixed, so it has to earn its tokens item by item.
- An adapter is trained without the knowledge base in its context and served with it. That mismatch is the price of the wall, and the ladder measures what it costs.
- The yardstick is real work before any visible result, and its baseline spends on the subscription.
- Many fleet repositories are sites and scripts with few tests, so the ladder may rest mostly on the hub and a few others, and say less about the rest.
- It is one more large epic in a hub whose backlog already grows faster than it closes.

## Alternatives considered

- **Fine-tune first and measure afterwards** — without the ladder a gain cannot be told from noise, and the published evidence says strong bases often gain nothing.
- **Train on the fleet's Claude Code sessions** — the largest and best data available, and barred by the provider's policy without prior authorization. The maintainer has directed that the sessions are analysed and evaluated against instead (decision 13).
- **Give the local model the raw session transcripts as retrieved context** — nobody has reviewed them, they hold private text, and they are large against a 32,768-token window. Reviewed learnings carry the lesson in fewer tokens.
- **Buy more memory or rent a large GPU now** — it may be the right answer, and gate G3 exists to decide it with measurements. Deciding it first would spend on a guess.
- **Use a hosted open-weight model through an inference provider** — not local, and not what was asked. It remains a useful comparison arm on the ladder.
- **Wait for better open-weight models** — they will come, and the ladder and harness are what make their arrival usable in a day.
- **Stop at the ratified plan's local tier** — a reasonable place to stop, and the plan can stop there at any gate. It gives no way to know when a local model has earned more.
- **Let the local model take implementation work once it passes** — that is the executor decision, which belongs to an amendment and to the maintainer.

## Supersedes / Superseded by

- Supersedes: none. It extends phase P6 of [ONPREM-COMPUTE.md](../ONPREM-COMPUTE.md#9-rollout), which stays the node's plan
- Superseded by: none

## Correction (2026-12-10)

A second read after this record was accepted (constitution § 12.8) found three statements in it and its plan ([LOCAL-MODEL.md](../LOCAL-MODEL.md)) that the rules it cites do not allow:

- **The training loop opened its own promotion pull request** from a scheduled timer. § 11.8 lets no unattended local run file anything, as the plan's own reflector section says. The loop now leaves the pull request as a preview, and a person files it.
- **Class A admitted agent-written work.** It was defined by a missing agent marker, but agent commits are not always marked, and some carry the `bamr87` login. That contradicted decision 7. Class A is now history shown to be written by people: before the first agent trailer (2025-07-03) only from a repository with no model-calling workflow, a pull request or merge only when every commit it brings in qualifies, and a presumption the provenance scan tests; anything else, of any date, only by the maintainer's attestation. Work that fails those tests is class E, and issues from before the cutoff count only by attestation. In the hub that leaves 19 commits in class A without an attestation. The positive and negative consequences now say so.
- **Decision 2 said the local system cannot lower quality.** A deterministic check can miss a fault, and JEV has recorded one. The decision now says where the risk lies and how it is held, and so do the first positive consequence and the plan's opening.

A rented GPU also receives nothing from a private repository.
