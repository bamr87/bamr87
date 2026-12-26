# ADR 0036 — jevv values each loop and directs every transaction by rule, and JEV asks typed questions of any provider through one API on the x870e node

- **Status**: proposed
- **Date**: 2026-12-24
- **Deciders**: Amr (maintainer), who asked on 2026-12-24 that JEV and jevv "be wired through an API that is provider agnostic and/or run on the local xe machine" and that `jevv` decide what triage and CI issues to delegate, which skills to apply, and be "applied in every single transaction, command, input and output", and accepted the recommendations in [JEVV.md § 14](../prd/JEVV.md#14-decisions-for-the-maintainer)
- **Related**: [JEVV.md](../prd/JEVV.md) and [JEVV-PLAN.md](../prd/JEVV-PLAN.md); constitution § 13, § 29, § 30, § 35 and § 36.4; [ADR 0010](0010-fleet-graph-and-outcome-learning.md), [ADR 0017](0017-withdraw-typed-decision-gates.md) decision 5, [ADR 0019](0019-model-classes-and-provider-swaps.md), [ADR 0024](0024-langchain-in-the-harness.md), [ADR 0033](0033-hugging-face-model-plane.md)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

Two things were missing. Nothing said what an agent loop's results cost, so all six of the hub's largest loops are switched off with no financial basis for choosing which come back. And JEV had no way to ask a model a small question except by writing to one server's own chat format, as the merge-intent judge does.

The request adds a condition: whoever serves the model must be replaceable, and it should run on the x870e node. Four facts shape the answer, each checked on 2026-12-24:

- **There is now a shared request for typed questions.** TypeSafe published `POST /v1/systemone`: a state and named questions in, a probability for every allowed answer out. [Ollama](https://docs.ollama.com/api/systemone) (from 0.35.0) and [llama.cpp's server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) answer the same request.
- **The node already has both servers.** Its installed images are Ollama 0.40.19 and the model plane's pinned llama.cpp build, and both binaries contain the endpoint. Neither was running.
- **Many makers publish models for it.** Ollama's library lists 17 decision models, from NVIDIA, Cloudflare, Together AI, Liquid AI, Perplexity and Bespoke Labs among others.
- **Providers do not report confidence the same way.** On its documented example Ollama reports 0.89 where TypeSafe's published formula gives 0.97. llama.cpp's example matches the formula.

ADR 0017 withdrew the first typed-decision design and set the terms for another. § 35 defines `jevv` as advisory, with no model call.

The last request adds a second question to the first. Beside what a loop is worth, `jevv` should say **who acts next and with which skill**, for every CI failure, issue, prompt and command. Three facts shape that part, all measured on the same day:

- **The volume rules out a model.** This node's sessions hold 27,090 past prompts and tool calls. § 35.7 also forbids one on this path.
- **Classifiers exist, and none names a taker.** `classify_failure` names a failure's cause, and the issue pipeline names an issue's type, size and gaps.
- **Skills are missed.** On 38 past prompts where a hub skill fitted, the agent loaded one 8 times.

## Decision

### The value half: `jevv`

1. **A loop is evaluated from records the hub already commits.** `tools/jev/value/evaluate.py` joins the outcomes `tools/fleetcore/learn.py` reads with the spend in `_data/ai_usage.yml`, for whole 14-day periods. It gives each loop its accepted share as a range, its model cost with the share that was really measured, and the model cost of one accepted result.
2. **Four rules hold the figures.** A clean-up's closes are undecided, not rejected: `learning.bulk_close`, five or more of the loops' outputs closed unaccepted within an hour, applied in `learn.py` so that every surface agrees. Estimated spend is never shown as measured. An item two loops share is counted once in the totals. An unknown is named and is never zero.
3. **No net gain without the maintainer's numbers.** What a result is worth and how long a person spends on each output are recorded nowhere. Until a value card holds them, the report stops at unit cost, which is also the least a result must be worth for the loop to pay. The valuation arithmetic stays in the `jevv` library (§ 35.2).
4. **It cannot reach a model.** The package imports no network client and none of JEV's model code, and a test proves it (§ 35.7).

### The decision half: JEV's typed questions

5. **One request, any provider.** `tools/jev/typed/` speaks the System One request and nothing else. The provider is a line in `_data/fleet.yml`: `jev.typed.model` names an `ai_models.local` pin whose `api` is `systemone`. No code names a vendor or a model (ADR 0019).
6. **Answers are checked and made comparable.** An option nobody offered, probabilities that do not sum to 1, or a pick that is not the likeliest is no answer. Confidence is computed in the hub with one formula, and the provider's own figure is dropped.
7. **Local, pinned and checked.** The served digest is compared with the pin before every request (§ 30.3). The server is reached on loopback or the node's container network only (§ 30.1), and no request carries a credential.
8. **Advice only.** `jev.typed.mode` is `off` or `shadow`. There is no mode in which something acts on an answer. A loop that follows one needs that question's own eval set and a gated pull request. With no answer, a caller keeps its own rule.
9. **Every question leaves a record** in `.fleet/typed/decisions.jsonl`: digests of the state and the questions, the answers, the model's digest and the latency. No text of either is kept.

### Direction for every transaction

10. **One rule engine answers who acts next.** `tools/jev/decide/engine.py` takes one event (a prompt, a command with its output, a failed CI run, an issue) and names a taker, cheapest first: carry on, wait, re-run, one command, an agent of a given strength, a person. It reuses the existing classifiers and adds none. The PR comment, the workflow health table, the issue snapshot, the command line and the API all show this one answer.
11. **Skills come from the skills' own files.** A request matches a skill by its name, by a phrase its description quotes, or by a short tested list of words people really used.
12. **Every prompt and tool call of a hub session is covered** by one Claude Code hook. It records every decision and speaks rarely, because text given to an agent is paid for again on every later turn. A tool call is recorded in the background and never answered; only a prompt can be, with the skill that fits it. The hook cannot block, refuse or change anything, and any error in it is silent.
13. **The record holds no text**: classes, sizes, the rule and a digest, in a git-ignored file only its owner can read.
14. **A rule has to earn its place.** `decide replay` runs past sessions through today's rules, and the eval set `jevv-direction` holds the CI rules to their score. Two rules were built and removed: one for a call that fails three times, which never fired in 26,626 tool calls, and one that named the skill for a failed gate, which was wrong three times in four.

### The API

15. **All of it is served by the console that already runs on the node**, at its loopback address and behind its token: `GET /api/jevv/loops`, `POST /api/jevv/decide`, `GET /api/jevv/queue`, `GET /api/jevv/direction`, `GET /api/jev` and `POST /api/jev/v1/systemone`. The last takes and returns the System One request, so a client of that API works against the hub by changing its base address. The command line (`python3 -m tools.jev value`, `decide` and `typed`) runs the same code, for a machine that is not the node.
16. **The merge-intent judge is the first consumer.** Its question becomes two typed yes/no questions when its pin takes them. Today's pin does not, so its request is unchanged. A new pin runs the judge's eval set again before anything reads its verdicts.

### What this record settles about earlier rules

- **ADR 0017 decision 5.** This is the new design it asks for. It adds no vendor credential, gates nothing in CI, and acts on nothing before its accuracy is proven on the fleet's own history.
- **ADR 0024 decision 1.** LangChain stays the library for calls that return text. A typed question returns probabilities, which its chat interface does not carry, so it has this client. The judge was already outside it.
- **§ 35.12.** It says the layer reads Fleet work items, JEV triage and cost data. CI failures and issues are JEV triage. Prompts and commands are not named there, so this record reads their part as **JEV's** rules under `jevv`'s limits: advisory, no model, deterministic, and only the class, the size and the rule are kept. Merging this record accepts that reading. If the maintainer reads § 35.12 more narrowly, the hook's three entries in `.claude/settings.json` come out and the rest stands.
- **§ 35.9.** The hash-chained ledger is for valuations and their advice. The direction record is a local activity log, so it is not chained.
- **§ 29 and § 36.4.** Answering a question on request is not an agent: it has no schedule, no tools and no authority. Nothing is added to `_data/agents.yml`, and there is no new workflow or amendment.

## Consequences

**Positive**

- The restart review of the six loops has figures to stand on, and they can be produced again in under a second.
- A CI failure now names who acts on it. On 30 failures the rules had not seen, the answer was acceptable every time, against 23 for always sending an agent.
- Changing the maker of the decision model, or moving from Ollama to another server that proves its weights, is a settings change.
- `dash learn` now shows 55% of the scout's decided outputs as accepted and not 14%: all 61 of its rejections were closed in two clean-ups, 59 of them within ten minutes.

**Negative**

- Typed questions need a decision model on the node. When this record was written there was none; `kev-4b` was pinned the same day and answers in shadow, after a comparison on real issues ([JEV.md](../JEV.md#the-owner-question-in-shadow)). A hosted runner reaches no node, so CI gets no answers.
- Skill advice is right when given (4 of 5 on unseen prompts) and mostly absent: it missed 19 of 23.
- An issue is sent to a person more often than before, and 10 of 55 times without need.
- A loop's isolated run, a session in another repository and a plain terminal are not covered by the hook.
- The pin check reads Ollama's own API, so llama.cpp's server is refused until it can prove which weights it serves.
- A hosted provider is refused in code. Adding one needs a maintainer's decision, a credential, and a review of what leaves the machine (§ 13.8).
- The request is a vendor's, copied by others and governed by nobody. If it splits, `questions.py` is the one file that knows its shape.

## Alternatives considered

- **A gateway such as LiteLLM or OpenRouter** — ADR 0019 and ADR 0024 rejected it: another hop and another credential store. It also carries chat requests, not typed questions.
- **The OpenAI-style chat request with a JSON schema** — every provider has it, but it returns one answer and no probability. Ollama's compatible endpoint lists log probabilities as unsupported. Without a probability there is no confidence and no threshold.
- **One adapter per vendor** — more code, and each new provider would be a change to it.
- **A separate decision service on the node** — a second port, unit and token for three routes the console can serve.
- **Ask a model about every transaction** — 27,090 calls on the past sessions of one node, on a path where § 35.7 allows none. Where the rules abstain, a pinned decision model can be tried in shadow.
- **Block or rewrite a command from the hook** — § 35.1 keeps `jevv` advisory, and the permission rules already do that job.
- **Match a request to skills by shared words** — tried on 216 real prompts, and wrong more often than right.
- **Numbers from `dash learn` alone** — it has outcomes, and only the spend this node's lake happens to hold: ten priced runs.

## Supersedes / Superseded by

- Supersedes: none (ADR 0008 is already superseded by ADR 0017)
- Superseded by: none
