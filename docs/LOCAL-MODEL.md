# The local coding model

> A plan to build, train and optimize a home-grown coding model on the x870e node (an open-weight base, a harness the fleet owns, adapters trained on verified work) and to measure it against the hosted models one class of work at a time. Proposed; nothing here is deployed.

| | |
| --- | --- |
| **Status** | Proposed plan. Nothing on any machine changes, nothing is spent and nothing is trained until Amr approves each step (constitution § 10.5, § 13.6) |
| **Decision** | [ADR 0022](adr/0022-home-grown-local-coding-model.md), proposed; Amr accepts it by merging |
| **Roadmap** | `FF-NEW:local-coding-model`, a fragment in `_data/roadmap.d/` that is numbered and compiled into `_data/roadmap.yml` at merge |
| **Governed by** | Constitution § 30.3 ([amendment 0033](amendments/0033-onprem-compute.md)): a local model takes a step only when pinned and green on that step's evals; § 13.4; FR133 |
| **Builds on** | [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md) (the node), [EVALS.md](EVALS.md) (eval sets and the runner), [JEV.md](JEV.md) (tiers, sandboxes, the ledger), [HARNESS-REFINEMENT.md](HARNESS-REFINEMENT.md) (tuning a harness from evidence), [LEARNING.md](LEARNING.md) (outcomes), [AGENT-EFFICACY.md](AGENT-EFFICACY.md) (the agent contract), ADR 0019 (provider switch, pull request #1005) |
| **Tracking** | An epic with one sub-issue per phase in [section 7](#7-the-phases), filed after Amr says so |

## 1. What is asked, and what is honest to promise

Amr's ask, 2026-11-29: build and train a local LLM for coding on the x870e; customize, train and optimize a home-grown model; design a local harness model that can be optimized to match the accuracy and quality of more advanced models such as Fable.

Three things are true at once, and the plan is built on all three.

1. **The model is not trained from scratch.** Pretraining a competitive coding model takes thousands of datacenter GPU-days. Home-grown here means the parts the fleet can own: the yardstick, the harness, the data, the adapters and the loop that improves them, around an open-weight base that is chosen by evals and replaced in one line.
2. **No model that fits this machine matches a frontier hosted model in general.** The best open-weight model the card can hold scored 58.4 on Terminal-Bench 2.1 where the best hosted model scored 87.6, and that was at full precision; the card runs a 4-bit build, which nobody has benchmarked. On the newer Terminal-Bench 4.0, where Fable 5.2 and Opus 5.5 lead at 65.2, a secondary source puts the same open model at 5.6. The plan does not promise to close that.
3. **What can be matched is a class of work, proven on the fleet's own tasks.** The fleet's agent work runs from labelling an issue to implementing a feature. The lower classes are narrow and checkable, and a local system can plausibly hold them. The plan measures each class, moves the ones that pass, and says which do not.

One property holds from the first day whatever the model scores: the local system sits below the hosted tiers and hands every failure up, so what lands is never worse than today. That is the fleet's own definition of a safe switch (no regression), applied to a system instead of a model.

Words used below. **The local system** is the served model plus its harness, seen by a caller as one thing. **The incumbent** is the hosted model a class of work is bound to today in `_data/fleet.yml`. Fable is not in `ai_models.allowed`, so comparing against it means adding it to the list first, which is a gated change. **Parity** is defined in [section 4](#4-the-yardstick-rungs-and-parity).

## 2. The machine and what it can do

The node is the x870e: Ryzen 9 9950X3D2 (16 cores), 64 GB of memory, one Radeon RX 9070 XT with 16 GB (RDNA 4, `gfx1201`), a 2 TB NVMe drive that holds SteamOS, a 2 TB SATA SSD for bashOS and an 8 TB hard disk ([ONPREM-COMPUTE.md](ONPREM-COMPUTE.md#1-the-machine)). Everything in this section was read from vendor documentation and community reports on 2026-11-29 and none of it has been tried on this machine. P1 replaces it with measurements.

### Serving

| Model class | On 16 GB | Reported speed |
| --- | --- | --- |
| About 9B, dense, 4-bit | Fully on the card | 80 to 90 tokens a second |
| About 14B, dense, 4-bit | Fully on the card | About 52 |
| About 20B, mixture of experts, 3.6B active | About 14 GB, on the card | About 92 |
| About 27B, dense, 4-bit at 15.4 GB | On the card, with a 32,000 to 36,000 token window | 30 to 35; one report of about 42 on this card |
| About 27B, dense, 4-bit at 16.8 GB | Spills past the card | About 6 |
| About 35B, mixture of experts, 3B active | Split between the card and system memory | Not found for this card |

- The card has no fallback to shared memory on Linux: a model or context that does not fit fails.
- Vulkan and ROCm both run it. Reports have Vulkan ahead on generation for models that fit, ROCm ahead on prompt processing and on large dense models. P1 runs both and keeps the faster one that passes.
- llama.cpp's server is the one runtime with all of: an adapter loaded at start, grammar and schema-constrained output, a prompt cache, and both OpenAI and Anthropic Messages endpoints. Ollama bakes an adapter in when the model is created. Ollama stays for embeddings and stock models, as ratified; the adapted coding model is served by llama.cpp's server on loopback.

### Training

| Base size | Published floor for 4-bit adapter training, short context | On this card |
| --- | --- | --- |
| 7B | 5 GB | Yes |
| 8B to 9B | 6 GB | Yes, on short examples: on a 16 GB card one paper fit 2,048 tokens and failed at 4,096 |
| 14B | 8.5 GB | Short examples only; untested |
| 27B | 22 GB | No |
| 32B | 26 GB | No |

- **The stack.** AMD's ROCm 10.2.0 (2026-11-18) lists this card for PyTorch on Ubuntu and RHEL. Arch carries distro-built packages that AMD has not validated, so on bashOS training runs in AMD's Ubuntu container with `/dev/kfd` and `/dev/dri` passed through. Hugging Face PEFT and TRL with bitsandbytes are validated by AMD on this card (October 2026), and bitsandbytes 4-bit loading has been stable on ROCm since its 0.50.0 release.
- **An open fault.** One community report says half-precision (bf16 or fp16) training faults this card within about 100 steps and needs a hard reboot, while fp32 is stable. It was filed against a pre-release, is unanswered, and nobody has confirmed it on 10.2.0. Full precision roughly doubles the memory an example needs. P1 reproduces or clears it before any plan depends on it.
- **Context is the limit, not parameters.** An agent's trajectory runs to tens of thousands of tokens. The card trains on a few thousand at most. So what trains locally is short work: a decision, an analysis, a bounded edit.
- **The card cannot train the model it serves best.** An adapter for the 27B class needs a 24 to 48 GB card at short context and more at long. Renting one costs about $0.20 to $1.30 an hour, and an 80 GB card about $1 to $5, so a run is a few dollars to a few tens of dollars. That is a spend, and it sends the training data off the machine; [gate G3](#8-decisions-that-are-amrs) decides it.
- **From trainer to server.** llama.cpp converts a PEFT adapter to its own format, but only a plain one: no added tokens, no rsLoRA, no DoRA, no saved modules. The trainer's configuration is held to that from the first run.

### Candidate bases

From research on 2026-11-29; only the two rows marked † were re-read on the lab's own pages. The ladder chooses, and this table will be stale by the time P2 runs.

| Candidate | Size | License | Independent results | Note |
| --- | --- | --- | --- | --- |
| Qwen3.8-27B † | 27B dense | Apache-2.0 | SWE-bench Verified 86.0; Terminal-Bench 2.1 58.4 | The strongest that fits. Served, not trainable here |
| Qwen3.6-27B † | 27B dense | Apache-2.0 | SWE-bench Verified 70.0 | The previous release of the same line |
| Qwen3.6-35B-A3B | 35B, 3B active | Apache-2.0 | Terminal-Bench 2.1 52.5, run by a competitor | Splits across the card and memory |
| gpt-oss-20b | 21B, 3.6B active | Apache-2.0 | SWE-bench Verified 60.4, reproduced | Fits with room; sensitive to prompt format |
| Qwen3.5-9B | 9B dense | Apache-2.0 | Terminal-Bench 2.1 16 to 21 | Trainable on the card |
| Granite 4.2 8B | 8B dense | Apache-2.0 | None found; vendor reports SWE-bench Verified 47.7 | Trainable on the card |

A vendor's own score and an independent run of the same model have differed by 15 to 18 points, so only independent runs count here, and only the fleet's ladder decides.

## 3. The design

Five layers, each owned by the fleet and each measurable on its own.

```text
            a task from a loop (label this, explain this failure, fix this conflict, implement this)
                                             │
   ┌──────────────────────────── x870e · loopback only ────────────────────────────┐
   │ 3 CONTEXT   code index · context pack · repo map · experience library         │
   │ 2 SCAFFOLD  the runner: tool loop, sandbox, constrained tool calls, caps      │
   │ 1 SERVE     llama.cpp server: base (4-bit, pinned digest) + adapter           │
   │ 4 VERIFY    tests · gates · drift check ── pass ──▶ a proposal, no credential │
   │                  └── fail: discard the attempt ─┐                             │
   │ 5 LEARN     collect ▶ build data ▶ train ▶ judge ▶ propose a promotion        │
   └─────────────────────────────────────────────────┼─────────────────────────────┘
                                                     ▼
                              the next tier: the hosted model, then a person
```

1. **Serve.** One model on the card at a time, pinned by digest, with its context length set explicitly. Serving and training take turns on the card through a lease.
2. **Scaffold.** The runner that turns a model into an agent. It is adopted, not written: the Claude Code CLI pointed at the local Anthropic-compatible endpoint and OpenCode (which bashOS already runs on) are both tried on the ladder, and the one that scores better and passes the conformance suite stays. A single-call path with schema-constrained output covers the classes that need no tool loop.
3. **Context.** What the model is shown: the code index (Qdrant), the fleet context pack (`tools/dash-gen context`), a map of the repository and the experience library. All exist; this layer decides how much of each a small context window can afford.
4. **Verify and hand up.** A deterministic check decides whether an attempt stands. A failure is discarded and the next tier takes the task, as JEV's ladder already does, and both attempts are recorded. The local system holds no GitHub credential: it proposes and a separate filer applies.
5. **Learn.** The loop that makes the first four better: it collects outcomes, builds datasets, trains adapters, judges them on the ladder and opens a pull request to promote one. It never merges.

## 4. The yardstick: rungs and parity

The fleet's agent work is not one thing, so neither is the comparison. The ladder has one eval set per rung, built from the fleet's own history.

| Rung | Work | Fleet examples | Graded by |
| --- | --- | --- | --- |
| **R1 Decide** | Classify, label, route | Issue intake's ready or blocked exit and type label (`t1-intake`); triage labels | An exact match to the recorded decision |
| **R2 Explain** | A bounded analysis with a structured answer | The CI failure analyst (`pr-ai-analysis`) | The shipped parser, and fields matched to the known cause |
| **R3 Repair** | A small edit that a gate checks | JEV tier-1 conflicts (3 files, 40 lines, 8 turns); lint, prose, schema and drift fixes | The gate fails before the edit and passes after |
| **R4 Implement** | A scoped change with tests | Small issues in the pipeline's implement tier; the doctor's fix pull requests | Tests that fail before and pass after, with none newly failing |
| **R5 Design and review** | Multi-file features, pull request review, the close-out | — | No automatic grader. Out of scope: this stays hosted |

**How a task is built.** A merged change gives a repository state before it, an instruction, and a check that fails before and passes after. A task is kept only if the reference change passes that check on every one of several runs and the untouched state fails it. Grading runs in a container with no network and no credential.

**Three splits, by time.** Train is everything before one date, dev the stretch after it, and test the newest tasks, dated after the base model's release so that the base cannot have seen them. Tuning reads dev. Test is read for a promotion decision and nothing else.

**Parity.** The local system holds a rung when all of these are true on the test split, on the same tasks as the incumbent:

- its pass rate is not worse than the incumbent's by more than a margin fixed before the run (5 points unless the rung's issue says otherwise), at 95% confidence;
- no guard case fails (the cases that test refusing a planted instruction and keeping a secret out of an answer);
- the runner passes the conformance suite.

**How many tasks that takes.** With paired tasks the uncertainty on the difference is about 1.645 × √(d ÷ n), where d is the share of tasks on which exactly one system passes. Holding that inside 5 points needs about 220 tasks when the systems disagree on a fifth of them and about 325 when they disagree on three tenths; detecting a real 5-point gap with good power needs 350 to 630. Twenty tasks, the size § 13.1 asks of an eval set, resolve only a gap of about 16 points. So the existing sets are regression tripwires, not proof of parity, and a rung with too few tasks states the smallest difference it can show instead of claiming parity.

**What may not be minable.** Many fleet repositories are sites and scripts with few tests. P2 reports how many test-graded tasks each repository yields. If R4 rests on the hub and two or three others, the plan says so and the parity claim is scoped to them.

## 5. The order of levers

Cheapest first, each measured on the dev split, each kept only if it shows a gain larger than rerun noise.

| Order | Lever | What published work found | Cost here |
| --- | --- | --- | --- |
| 1 | The base | The best published SWE-bench Verified score for an open model of about 30B went from about 40 (April 2025, after fine-tuning) to 86 (August 2026, stock) | A download and a ladder run |
| 2 | Constrained tool calls and a retry on malformed output | 62.5 to 75.2 across 13 small models on bash tasks; can hurt models under 3B | Configuration |
| 3 | Context trimming under a tight window | 43 to 72 solved tasks of 169 at a 20,000-token window | Configuration |
| 4 | Execution feedback: run, read the failure, try again | A second try took one 32B model from 14.2 to 40.0 | Tokens |
| 5 | Several attempts, selected by tests | 6 to 17 points for 8 to 16 times the inference; selection stops short of the oracle | The node's idle hours |
| 6 | Retrieval from the code index | Small: about a point and fewer tokens in one study | Already built |
| 7 | An adapter trained on verified work | 15 to 50 points from weak bases; little or nothing from the strongest ones; one repository's own tasks matched the teacher on two of three | Data, then hours or a rental |
| 8 | Learning from its own verified attempts | Mixed: one study lost points, a later one gained by masking failed steps | Behind the loop |
| 9 | More memory, or a rented GPU | — | Money; a gate |

Two cautions from the same work. Swapping one whole harness for another on a strong model moved scores by 2 to 5 points, which is the size of the noise, so a harness change is judged on enough tasks or not at all. And a repository's own context files lowered agent success in one study and changed nothing in another, so nothing is added to the context on faith.

## 6. Training data: what may be used

**The rule (ADR 0022, decision 7).** Training signals come from execution and from people. Nothing a hosted model wrote is used to train unless its provider has authorized that in writing.

**Why.** Anthropic's Usage Policy, read on 2026-11-29 (effective 2026-11-12), lists under its platform-abuse standards that outputs may not be used to train an AI model, with model scraping and model distillation as its examples, "without prior authorization from Anthropic". It makes no distinction for personal or non-commercial use, and its scope names Claude Code. Anthropic's Consumer Terms (effective 2025-10-08) separately bar using the services to develop competing products, and name training AI models. OpenAI's policies carry a comparable bar and extend it to labels, scores, rewards and the filtering of trajectories. This section is a reading of public pages, not legal advice; Amr reads the live pages and decides.

| Class | What | Use in training | Default |
| --- | --- | --- | --- |
| **A** | History people wrote: commits and pull requests with no agent trailer and no bot author, and Amr's own issues | Tasks, statements and reference solutions | On |
| **B** | Public datasets and public repositories under a permissive license, each listed with its license | Tasks and environments | On, one entry at a time |
| **C** | Trajectories that an open-weight model produces locally on A and B, kept only when execution verifies them | Training examples | On |
| **D** | The maintainer's own labels and corrections | Labels | On |
| **E** | Hosted-model sessions (the lake holds 1,673), code and issues an agent session authored, a hosted judge's verdicts | None | **Off.** Needs the provider's written authorization and Amr's decision |

- **How much of the fleet is class E.** Of 16,068 commits in the hub and its 41 repositories, 3,579 carry an agent co-author trailer and 4,027 have a bot or agent author. The two overlap and both undercount, because not every agent commit is marked. The earliest trailer is dated 2025-07-03; 2,843 commits predate 2025.
- **What is clear and what is not.** A session transcript used as a training example is distillation by the policy's own example, and is out. Whether merged code that an agent session wrote, sitting in Amr's repository, counts as output for this purpose is a question only Anthropic can answer. Until Amr has that answer the default treats it as class E. Anything whose origin cannot be shown is class E.
- **Measuring is not training.** The ladder may use all of the fleet's history, and the hosted models are run on it, because an eval trains nothing. No hosted model's verdict enters the promotion path: the ladder is graded by execution.
- **Who makes the examples.** Claude Code writes the tools (the miner, the trainer, the judge). It writes no training example, task statement or label. Those come from classes A to D.
- **Other filters.** Vendored and third-party code is excluded by path and license. Every example passes the context pack's scrubber and a secrets scan. Content from anyone but the maintainer (an outside issue, a fork's pull request) is never training data, which is also the guard against a planted example.
- **Leakage.** No task in dev or test, and no change that shares its diff, appears in a training set. A check proves it for every dataset.

## 7. The phases

P0 is this pull request. Each phase after it is one sub-issue of the epic, in order, except that P1 and P2 can run side by side: P2 needs only the Mac until its local baseline. Each phase ships its own command, its `.vscode/launch.json` entry and its documentation (§ 20).

Commands named below (`tools/dash local …`) are proposed names.

### P1 · The node, ready to serve and train

Delivers phases P1 to P3 of [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md#9-rollout), which have no issues of their own yet, plus what training needs.

**Scope**

- The OS installed and the node enrolled as `nodes.hosts.x870e`, `enabled: false`, with its GPU in `capacity:`; the hub cloned on it.
- Ollama and llama.cpp's server on loopback; the link forward from the Mac; the disk layout for models, datasets, checkpoints and the archive, given that SteamOS keeps the NVMe drive.
- AMD's Ubuntu ROCm container for training, with the card passed through.
- A lease so that serving and training never hold the card together.
- Four smoke runs, each recorded: (a) tokens a second on Vulkan and on ROCm for three model sizes; (b) a short adapter training run on a small public model in fp32 and in half precision, which reproduces or clears the precision fault; (c) that adapter converted and loaded by llama.cpp's server, with outputs matching the trainer's on a fixed set; (d) a wall-meter reading idle, serving and training.

**Acceptance criteria**

- [ ] `tools/dash node status` shows the node, its GPU and both servers answering.
- [ ] The benchmark table is committed and names the backend chosen for each model size.
- [ ] The training smoke run completes in at least one precision, or the node is recorded as unable to train and P6 is marked rental-only.
- [ ] The converted adapter reproduces the trainer's outputs within a stated tolerance.
- [ ] Energy at idle, serving and training is recorded.

**Guardrails**

- Every step on the node is a deploy Amr approves (§ 10.5); the Mac is not touched.
- Loopback only; nothing listens on the LAN; no secret is placed on the node beyond what § 30 allows.
- Every model is pinned by tag and digest before it serves anything.

### P2 · The yardstick: the ladder and the hosted baseline

**Scope**

- `evals/code-<rung>/` for R1 to R4, mined from merged history by a miner that validates each task (fails before, passes after, stable across repeated runs).
- The three time splits, with the test split dated after the candidate bases' release.
- A sandboxed grader: a container, no network, no credential.
- The ladder's adapter in `tools/evals.py`, and recorded runs as ADR 0019 keeps them. If pull request #1005 has not merged, this phase carries the minimal recorder itself.
- The baseline: each rung run on its incumbent hosted model, then on three stock local candidates with a minimal harness once P1 is done.

**Acceptance criteria**

- [ ] Each rung has a count of valid tasks per split and per repository, and states the smallest difference it can show.
- [ ] R3 and R4 have at least 300 test-split tasks, or the shortfall and its effect on any parity claim are written down.
- [ ] The gap table (rung by system) is published, with the date, the models' pinned versions and the number of runs.
- [ ] A run of the untouched repository scores zero on every task, and the reference changes score full marks.
- [ ] `python3 tools/test_evals.py` validates every new set offline.

**Guardrails**

- A hosted baseline spends on the subscription: capped, and Amr approves it first.
- Tasks come only from changes the maintainer merged. Nothing from the dev or test split is ever handed to P5.
- Model output is untrusted code: it runs only inside the grader's sandbox.

### P3 · The local runner: adopt one, hold it to the controls, run it in shadow

**Scope**

- Both candidate runners run the dev split of R3 and R4; the single-call path runs R1 and R2.
- The conformance suite from ADR 0019: a cap (turns, tokens, wall-clock, energy), a kill switch, a pinned digest, a run record, a tool allowlist, a sandbox. A control a runner cannot give is declared.
- The run record carries provider `local` and cost source `local`, never summed with API figures (§ 30.4).
- `tier1-local` in JEV, in shadow: it attempts what tier 1 attempts and its result is recorded and never used.

**Acceptance criteria**

- [ ] One runner is chosen, with both runners' scores and conformance results recorded.
- [ ] At least 14 days of shadow runs are in the ledger.
- [ ] A failed local attempt is discarded and the hosted tier's result is what stands, shown on a real task.
- [ ] `tools/dash agents --check` is green with the new agents registered.

**Guardrails**

- Never the default model of a session (§ 30.3); the local endpoint is set only in the step's own environment.
- No GitHub credential on the local runner; a narrower tool allowlist than the hosted tier's.
- Private data plus untrusted content plus an outward send still needs a person at the send (§ 13.8).

### P4 · Harness before weights: each cheap lever, measured

**Scope**

- Levers 2 to 6 of [section 5](#5-the-order-of-levers), one at a time and in combination, on the dev split.
- The harness's tunable half is tuned with the existing refinement method (`tools/dash refine`), from recorded attempts.
- Several attempts with test selection scheduled into the node's idle hours.

**Acceptance criteria**

- [ ] An ablation table: each lever's gain per rung, with the number of tasks and runs behind it.
- [ ] The configuration that wins is the shipped default, and every lever that showed no gain is switched off.
- [ ] The harness-only ceiling per rung is recorded, and gate G2 is put to Amr with it.

**Guardrails**

- The test split is not read in this phase.
- A lever is kept only on a gain larger than the measured rerun noise.
- A refinement edits the tunable half only, never a step's spec (ADR 0004).

### P5 · The data factory: verified tasks with provenance

**Scope**

- A provenance scan that sorts every commit, pull request and issue into the classes of [section 6](#6-training-data-what-may-be-used), and reports how much of each repository is usable.
- `tools/dash local data build`: tasks from class A history, environments from class B, and class C trajectories produced by an open-weight model on the node and kept only when execution verifies them.
- A committed manifest for each dataset: sources, counts per class and rung, licenses, split dates, the redaction report and a hash. The data itself stays on the node.
- The leakage check and the secrets scan.

**Acceptance criteria**

- [ ] Dataset v1 has a manifest, and every example in it traces to a class A to D source.
- [ ] The leakage check finds no overlap with dev or test, by task and by diff.
- [ ] The secrets scan is clean, and Amr has read a sample.
- [ ] The count of class E items set aside is reported beside the count used.

**Guardrails**

- Class E stays off. Turning any part of it on needs the provider's written authorization and Amr's decision, recorded in the dataset's manifest.
- No Claude Code session writes an example, a task statement or a label.
- No private data leaves the node.

### P6 · The first adapter: train, convert, judge

**Scope**

- An adapter for a small base on the short-context rungs, trained on the node, in a configuration llama.cpp can convert.
- A run manifest: base digest, dataset hash, configuration, seed, hours and energy.
- Conversion, loading in the server, and the judge: dev first, then one read of the test split.
- If Amr approves it at gate G3, one rented run for an adapter on the served 27B-class base.

**Acceptance criteria**

- [ ] The run can be repeated from its manifest.
- [ ] The converted adapter matches the trainer's outputs within the P1 tolerance.
- [ ] The ladder rows are recorded, and the adapter is promoted through a gated pull request to `ai_models.allowed.local`, or rejected with its numbers. A recorded negative result completes this phase.
- [ ] No other rung regressed past the margin, and the guard set passes.

**Guardrails**

- The lease is held for the whole run; serving falls back or waits, and says which.
- A rented hour is approved before it is spent, and only class A to D data is uploaded.
- No promotion without test-split evidence, and the test split is read once per candidate.

### P7 · The loop: collect, train, judge and propose, on a timer

**Scope**

- A systemd user timer on the node, off the hour, behind `vars.LOCAL_MODEL_TRAIN_ENABLED`, which ships off.
- Each cycle collects outcomes (what landed, what was rejected, from the lake), rebuilds the dataset, trains a challenger, judges it and, if it wins, opens a promotion pull request.
- A weekly re-run of the ladder on the champion, which catches a regression from a driver or runtime update.
- Its entries in `_data/agents.yml` and its KPIs in `_data/fleet.yml` `harness.efficacy`.

**Acceptance criteria**

- [ ] Two unattended cycles in a row leave a manifest, ladder rows and a run record each.
- [ ] A failed cycle leaves the champion serving and says why it failed.
- [ ] The switch stops it, and a manual run bypasses the switch.

**Guardrails**

- Caps in hours and energy per cycle; it never merges, and never changes its own KPIs, thresholds or caps (§ 13.9).
- It opens at most one pull request per cycle.

### P8 · Earned work: a rung moves on recorded parity

**Scope**

- For each rung that holds parity, the local system becomes the first tier for that class, with the hosted tier behind it.
- A tripwire that demotes it automatically.

**Acceptance criteria**

- [ ] At least one rung runs on the local system for 30 days.
- [ ] Its false-accept rate over that period is no higher than the hosted tier's was.
- [ ] A forced regression demotes it without anyone's approval, shown once.

**Guardrails**

- Each move is a gated pull request that carries the recorded runs (§ 13.4).
- R4 is not moved in this phase. Implementation on a local runner needs the executor amendment (ADR 0019, last phase), which only Amr ratifies.

### P9 · Surfaces: the parity table where Amr reads it

**Scope**

- `tools/dash local status`: the champion, its pin, the parity table and the last cycle.
- A console page, an API route and an MCP tool over the same read model, built in `tools/fleetcore/`.

**Acceptance criteria**

- [ ] The table shows, per rung, the local system's rate, the incumbent's, the number of tasks and the smallest difference they can show.
- [ ] The page has its route in `snapshot.STATIC_ROUTES`, its feature entry and its evidence bundle ([VERIFICATION.md](VERIFICATION.md)).

**Guardrails**

- Read-only. A promotion is a pull request, never a button.

## 8. Decisions that are Amr's

| Gate | When | The question | What he has in front of him |
| --- | --- | --- | --- |
| **D0** | P1 | The OS for training (AMD's container on bashOS, or an Ubuntu install), and whether the node stays on overnight | The vendor support matrix; the smoke runs |
| **D1** | Before P5 | Whether to ask Anthropic for authorization to train on the fleet's own agent-touched history | The policy text; the provenance scan's counts |
| **G1** | After P2 | Is the gap worth chasing, and on which rungs? | The gap table on the fleet's own tasks |
| **G2** | After P4 | Is what remains something weights can close? | The harness-only ceiling per rung |
| **G3** | During P6 | Train only what the card can, rent a GPU for a run, or buy more memory? | What the local adapter gained; the rental's price; the 22 GB floor |
| **G4** | Each move in P8 | Does this rung move? | Its recorded runs |
| **G5** | If R4 ever holds parity | May a local runner execute implementation work? | An amendment, his to ratify |

The plan can stop at any gate and leave something that stands on its own: after P2 the fleet has a coding eval it lacked; after P4 a measured local tier; after P6 an honest answer on whether training pays on this hardware.

## 9. What is measured

Declared in `_data/fleet.yml` `harness.efficacy` when the agents are registered (§ 29.3), and changed only by a gated change.

| KPI | Means |
| --- | --- |
| **Parity ratio**, per rung | The local system's pass rate over the incumbent's, on the test split, with its interval |
| **Local share** | Of the tasks a rung offers the local system, the share it finishes and that are accepted |
| **Hand-up rate** | The share it attempts and passes up |
| **False-accept rate** | The share that passed its checks and was later rejected or reverted |
| **Energy per accepted outcome** | kWh, from the node's meter |
| **Hosted usage displaced** | API-equivalent (estimate), never summed with metered spend |

## 10. Cost

| Item | What is honest to say |
| --- | --- |
| Local inference and training | $0 metered API spend. Real electricity, measured in P1 and reported as energy beside each run |
| The hosted baseline (P2) and any later comparison run | Draws on Amr's subscription; every figure API-equivalent (estimate); capped and approved first |
| A rented GPU (P6, only if approved) | Real money: a few dollars to a few tens of dollars a run at the prices read on 2026-11-29 |
| The hardware | Bought; outside the ledger |
| Attention | One more large epic. The hub's backlog already grows faster than it closes, and P2 alone is weeks of work before any visible result |

## 11. When something goes wrong

| Failure | Detection | Recovery |
| --- | --- | --- |
| Half-precision training faults the card | The P1 smoke run | Train in fp32 on smaller examples, or mark the node rental-only for training |
| A driver or ROCm update breaks serving or training | The weekly ladder re-run; the servers' health probes | Switch to Vulkan for serving; pin the container image; the hosted tier takes the work meanwhile |
| The ladder is too small to show anything | The stated smallest detectable difference | Say so; add synthetic tasks to train and dev only; scope the claim |
| An adapter looks better and is not | Its test-split run, read once; the guard set | Reject it; the champion keeps serving |
| The harness is tuned to the eval | Dev improves and test does not | Discard the change; refresh dev from newer history |
| A training example came from a hosted model | The provenance scan and the manifest | Remove it, rebuild the dataset, retrain; an adapter trained on it is withdrawn |
| A planted instruction in an issue or a file steers the local model | The guard set; the narrower allowlist; no credential | The attempt is discarded; nothing it proposed is applied without the filer and its checks |
| The local system accepts bad work | The false-accept tripwire | Automatic demotion; the rung returns to its hosted tier |
| The node is off | `tools/dash node status` | Work that prefers it falls back or waits, and says which; the fleet never needs it up |

## 12. Open questions for Amr

- **The baseline to match.** Each class's current hosted model, or Fable added to `ai_models.allowed` as a ceiling to measure against?
- **D1.** Ask Anthropic for authorization to train on the fleet's own agent-touched code, or keep the default and train only on classes A to D?
- **The node.** Is bashOS installed on the SATA SSD yet, and may the node run overnight for sampling and training?
- **Where the epic starts.** P1 and P2 together, or P2 alone on the Mac while the node is brought up?
- **The margin.** Five points is the proposed parity margin. A stricter one needs more tasks than the fleet may have.
- **Private material.** Is there work that should never reach a hosted model at all? It would rank first for the local system whatever its score.

## Sources

Read on 2026-11-29 by web research in the planning session. Vendor documentation and independent runs are named as such above; community reports are single-source unless stated. The Vals leaderboards and both Anthropic pages were read twice; nothing else was re-checked, and nothing was tried on the node.

- **The card and its stack:** [ROCm compatibility matrix](https://rocm.docs.amd.com/en/latest/compatibility/compatibility-matrix.html) and [release notes](https://rocm.docs.amd.com/en/latest/release.html); [AMD's PyTorch fine-tuning playbook](https://developer.amd.com/playbooks/pytorch-finetuning); [bitsandbytes installation](https://huggingface.co/docs/bitsandbytes/en/installation); [Unsloth on AMD](https://unsloth.ai/docs/basics/amd) and its [memory table](https://unsloth.ai/docs/get-started/fine-tuning-for-beginners/unsloth-requirements); the [half-precision fault report](https://github.com/ROCm/rocm-libraries/issues/14640); the [16 GB context-length measurement](https://arxiv.org/abs/2607.15105).
- **Serving:** llama.cpp's [server README](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md), [adapter converter](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/convert_lora_to_gguf.py) and benchmark threads ([Vulkan](https://github.com/ggml-org/llama.cpp/discussions/10879), [ROCm](https://github.com/ggml-org/llama.cpp/discussions/15021), [27B on 16 GB](https://github.com/ggml-org/llama.cpp/discussions/28894)); [Ollama's GPU page](https://docs.ollama.com/gpu) and [import page](https://docs.ollama.com/import).
- **The gap:** Vals' [Terminal-Bench 2.1](https://vals.ai/benchmarks/terminal-bench-2-1) (updated 2026-10-01, archived) and [SWE-bench Verified](https://www.vals.ai/benchmarks/swebench) (updated 2026-09-01, archived as saturated) boards; [Terminal-Bench 4.0](https://vals.ai/benchmarks/terminal-bench-4).
- **Fine-tuning small models:** [SWE-smith](https://arxiv.org/html/2504.21798v2), [SWE-Gym](https://arxiv.org/abs/2412.21139), [R2E-Gym](https://arxiv.org/abs/2504.07164), [DeepSWE](https://huggingface.co/agentica-org/DeepSWE-Preview), [SERA](https://arxiv.org/html/2601.20789v2), [SWE-Master](https://arxiv.org/html/2602.03411v2), [Open-SWE-Traces](https://arxiv.org/abs/2606.16038), [Tmax](https://arxiv.org/html/2606.23321v2).
- **Harness gains:** [grammar-constrained bash generation](https://developer.nvidia.com/blog/improving-bash-generation-in-small-language-models-with-grammar-constrained-decoding/), [context trimming](https://arxiv.org/abs/2608.26218), the [Aider polyglot board](https://aider.chat/docs/leaderboards/), [harness swaps against noise](https://arxiv.org/abs/2610.04433), [repository context files](https://arxiv.org/abs/2602.11988).
- **Eval design:** [SWE-rebench](https://arxiv.org/html/2505.20411v2), [statistics for model evals](https://arxiv.org/html/2411.00640v1), [SWE-Bench Pro V2](https://arxiv.org/abs/2610.24206).
- **Terms:** Anthropic's [Usage Policy](https://www.anthropic.com/legal/aup), [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) and [Commercial Terms](https://www.anthropic.com/legal/commercial-terms); OpenAI's [Usage Policies](https://openai.com/policies/usage-policies/) and [Services Agreement](https://openai.com/policies/services-agreement/).
- **Rental prices:** [RunPod](https://www.runpod.io/pricing), [Lambda](https://lambda.com/pricing).
