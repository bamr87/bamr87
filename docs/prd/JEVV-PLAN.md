# Plan — JEVV: seven phases from scope to the first adopted loop

> The phased delivery plan for JEVV, the typed decision library: seven phases, each with deliverables, tests, an exit condition, a rollback and dependencies.

- **Status:** Draft / proposed. Nothing here is implemented, and no issue, epic, feature or roadmap entry has been filed for it.
- **Design:** [JEVV.md](JEVV.md): requirements R1 to R7, success measures and the decisions for the maintainer.
- **Governing rules:** [constitution](../constitution.md) § 10.8 (prior art first), § 13 (evals), § 35 (value is advisory) and § 36 (flow and freeze); [ADR 0017](../adr/0017-withdraw-typed-decision-gates.md) decision 5.

Numbers are marked as in the PRD: _measured_, _vendor claim_ or _target_.

## 1. Shape of the plan

| Phase | Delivers | Changes a live loop? | Needs from the maintainer |
| --- | --- | --- | --- |
| 0 Decide scope | Four answers and an ADR | No | The answers |
| 1 Core | Types, rules and cache routes, decision log | No, nothing calls it | Nothing |
| 2 Baseline | Labelled past conflicts and a report on today's rules | Adds log rows only | A copy of the Mac's local ledger |
| 3 Local route | Local model route and calibration | No | The node's model server running, and GPU time |
| 4 Value | Ranking by value and effort | No | The policy values |
| 5 Shadow | Advice logged beside the conflict engine | Adds log rows only | Nothing |
| 6 Adopt | One question at a time may decide | Yes, one question per pull request | A gated merge for each |

Phases 3 and 4 do not depend on each other. If either stops, the other continues, and phase 5 runs with whichever routes exist.

```mermaid
flowchart LR
  P0[0 Scope] --> P1[1 Core]
  P1 --> P2[2 Baseline]
  P2 --> P3[3 Local route]
  P2 --> P4[4 Value]
  L[jevv library in fredgar-ai] --> P4
  P2 --> P5[5 Shadow]
  P3 -.-> P5
  P4 -.-> P5
  P5 --> P6[6 Adopt one loop]
```

**Rules for every phase**

- One pull request per phase at most in review at a time, opened only after `python3 tools/flow.py gate --repo bamr87/bamr87` says there is room.
- No new scheduled workflow, registered agent or amendment before 2027-01-31 (§ 36.4). Everything runs inside existing local commands and existing CI jobs. The local route in phase 3 calls a model, but it is not one of the four kinds of agent § 29 names (a CI agent step, a local loop step, a scheduled local job, a JEV tier). Its closest precedent, the merge judge, has no entry in `_data/agents.yml` either. The phase 0 ADR confirms that reading; if the maintainer reads it as an agent, phase 3 waits for the freeze to end.
- No metered spend. A phase that turns out to need any stops and asks.
- Each phase is useful if the next never happens.

## 2. Phases

### Phase 0 — Decide scope

- **Deliverables:** the maintainer's answers to PRD § 14; a new ADR for the typed-decision design, as ADR 0017 decision 5 requires; after approval, the feature, requirement and roadmap fragments, numbered at merge. The ADR also says what happens to the entries that still describe the withdrawn design: FR86 to FR88, NFR17, HUB-088, FF-0043 and [AGENTIC-SDLC.md](AGENTIC-SDLC.md).
- **Tests:** `tools/check-drift.sh`, `governance_lint.py check` and `number verify` pass on the pull request.
- **Exit:** the ADR is accepted, and the four answers are recorded in it.
- **Rollback:** close the pull request. Nothing else exists yet.
- **Depends on:** the maintainer.

### Phase 1 — Core types, rules route and decision log

- **Deliverables:** `tools/jev/typed/` with its `SCHEMA.md`, holding the types, both confidence formulas, the router, the rules and cache routes, the off switch and the log; the `jev.typed` block in `_data/fleet.yml` and its settings schema; `.fleet/typed/` in `.gitignore`; a strict type check in the existing Python test job; a section in [JEV.md](../JEV.md) that includes the names table. No loop imports it.
- **Tests:** R1, R2 (formulas), R3 (order and stopping), R5 (privacy, one record per reply) and R6 (fallback, off, high-risk refusal), each as listed in the PRD; an import test proving the package reaches nothing else in the hub.
- **Exit:** every test passes; `mypy --strict` reports nothing; p95 is under 5 ms for the rules and cache routes including the log write, over 1,000 calls on the node (_target_).
- **Rollback:** delete the directory and its settings block. Nothing calls it.
- **Depends on:** phase 0.

### Phase 2 — Baseline from past conflict-tier choices

- **Deliverables:**
  - A replay tool that re-merges past conflicted merges in scratch storage and records each one's shape and the accepted resolution's digest. The count to expect is 561 across 44 repositories (measured 2026-12-24).
  - A tier 0 result for each case, from running the tier 0 script on it.
  - One result record per tier tried in the live conflict engine. This adds log rows and changes no choice.
  - A baseline report: how often the rule's first tier finished, spend per finished conflict, and spend that ended with a person. It includes the Mac's ledger.
- **Tests:** the replay writes nothing to any repository, checked by comparing refs and objects before and after; running it twice gives the same cases; planted near-copies stay on one side of the split; the engine's chosen tier is identical with the new logging on and off over the 31 `jev-classify` cases.
- **Exit:** at least 500 cases carry a tier 0 result (_target_); 73 sampled results are checked by a session that did not build the labeller, with no error, which puts the lower 95% bound on label accuracy at 95%; the baseline report is published with totals only.
- **Stop if:** fewer than 500 cases can be labelled. Then collect live results first and keep class success rates in the meantime.
- **Rollback:** revert the logging change. The replay data is scratch and can be rebuilt.
- **Depends on:** phase 1. The logging change touches the conflict engine, so it gets a second read (§ 12.8).

### Phase 3 — Local model route and calibration

- **Deliverables, in this order:**
  1. A latency check: one-token answers from the pinned model over 200 calls, and whether the server returns token probabilities. The node's model server was stopped on 2026-12-24, so neither is measured yet.
  2. The local backend, with the existing pin check before every call, no credential in its environment, and one run record per model call (§ 29.2).
  3. An eval set for the question, with about 20 real cases (§ 13.1) and some hostile ones, and the set's name added to the model's pin (§ 30.3).
  4. Replay of the 289 tier-1-sized conflicts through the local tier to label "will the local tier finish this?": about 11 hours and 3.6 kWh of GPU time (derived from measured averages), in batches.
  5. A calibrator per question, fitted on one part of the cases and judged on another, split by repository and date.
- **Tests:** the backend contract suite (R7); a wrong model digest refuses before any call; a changed prompt or model drops the calibration; the eval set passes on the pinned model.
- **Exit, all on unseen cases:** calibration error is 0.05 or less over at least 600 cases, or the interval is reported with no verdict; the route beats the class success rate on Brier score; p95 is under 500 ms with the model loaded (_targets_).
- **Stop if:** the route does not beat the class success rate. Leave it off, record the result, and go on with rules and rates.
- **Rollback:** remove `local` from the question's routes. That is one line.
- **Depends on:** phase 2; the node.

A single question may not reach 600 cases: the 561 replayed conflicts fall just short, and only 289 of them suit the local tier. In that case the route can still run in shadow with its interval shown, but it cannot be adopted in phase 6 until live results fill the gap.

### Phase 4 — Value and effort ranking

- **Deliverables:** the `jevv` library's valuation, prioritisation and unknown-handling parts in fredgar-ai (planned there as FREDGAR-027 to FREDGAR-029); its first vendored snapshot in the hub with the parity check (HUB-154); `_data/jevv/policy.yml` with the maintainer's values; the adapter from calibrated probabilities to `Valuer`; the expected-cost-to-finish advice for the conflict ladder.
- **Tests:** R4's golden examples, including the PRD's worked one; an unknown input is never ranked; byte-identical output for identical input; an import check that the value step cannot reach a route, a network client or a model; the vendored copy matches its recorded commit and hash.
- **Exit:** on unseen replay cases, following the advice would cost no more per finished conflict than the current rules, with the 95% interval stated; the report names the input that would flip each close ranking.
- **Rollback:** turn the ranking off. Answers keep working without it.
- **Depends on:** phase 2; the library in fredgar-ai, which has no code today; the policy values, which only the maintainer sets (amendment [0042](../amendments/0042-jevv-value-layer.md)).

### Phase 5 — Shadow beside the live conflict engine

- **Deliverables:** `tools/dash conflicts sweep` and `conflicts triage` ask the questions and log the advice next to the rule's choice. The rule's tier always runs. Triage makes no attempt, so advice can also be logged for conflicts a person resolves, and joined later to the accepted merge. A written review compares the two.
- **Tests:** the engine's chosen tier, commands and commits are identical with shadow on, off and failing; the off switch stops it within one run; the log holds no planted secret.
- **Exit:** at least 14 days and 100 live decisions with results; a result recorded for 90% of decisions; advice no worse than the rules on the same conflicts; no conflict handled differently because of the shadow (_targets_). The review is written and linked for the maintainer.
- **Expected pace:** the fleet's history shows 114 conflicted merges in the first 24 days of December (measured), but only 4 resolutions made by JEV itself can be found in that history (measured, by commit message). Logging at triage is what makes 100 decisions realistic. If 60 days pass without them, report what there is and ask.
- **Rollback:** set the question's mode to `off`.
- **Depends on:** phase 2, and whichever of phases 3 and 4 passed.

### Phase 6 — Adopt one loop at a time

- **Deliverables:** one gated pull request per question, moving its mode from `shadow` to `decide`, for its highest confidence band only. The written review is attached. The conflict tier goes first, since § 35.6 already allows it.
- **Tests:** the loop's own suite; the question's eval set; a drill that breaks the route in use and shows the loop back on its rules.
- **Exit, per question:** 14 days in `decide` with results no worse than the shadow period and no human gate overridden. The next band, or the next loop, opens only then.
- **Goes back to shadow by itself when:** the band's lower 95% bound on success falls below the rule's rate, calibration error passes 0.05 at 600 or more cases, or the model, prompt or question changes.
- **Rollback:** set the mode back to `shadow`. That is one line, and the rules never left.
- **Depends on:** phase 5; the maintainer's merge. A loop other than the conflict tier may use probabilities under its own gated change, but may not be driven by _value_ without an amendment to § 35.

**Order after the conflict tier.** Loops with the most recorded results come first (measured with `tools/dash learn`, last 90 days):

| Loop | Question | Resolved outputs | Note |
| --- | --- | --- | --- |
| Issue pipeline | Is this issue ready to implement? | 41 | The pinned local model passed only 7 of 14 intake cases (measured, 2026-12-08), so rules and rates come first |
| Fleet doctor | Is this failure flaky, real or an outage? | 16 | Too few so far. 17 of the 41 doctor issues closed as not planned carry the `backlog-reset` label, which says nothing about their quality |
| Repo scout | Is this proposal worth filing? | 83 | Most results, and mostly rejections. Possibly the clearest gain |

## 3. Requirement and measure coverage

| Requirement | First tested | Measured by |
| --- | --- | --- |
| R1 Typed | Phase 1 | Strict type check, negative file, malformed answers |
| R2 Calibrated | Phase 1 formulas, phase 3 calibration | Calibration error and Brier score on unseen cases |
| R3 Cascading | Phase 1 | Share of decisions per route, and calls avoided |
| R4 Valued | Phase 4 | Spend and person time per finished conflict |
| R5 Measured | Phase 1 | Share of decisions with a result |
| R6 Safe | Phases 1 and 5 | Zero changes in loop behaviour in shadow; zero gates overridden |
| R7 Pluggable | Phase 1 with a fake backend, phase 3 with a real one | One contract suite, every backend |

| Success measure | First number | Judged in |
| --- | --- | --- |
| Latency | Phase 1 (rules, cache), phase 3 (local) | Phase 5 |
| Cost against a frontier model | Phase 2, from recorded tokens and list prices | Phase 5 |
| Calibration error | Phase 3 | Phase 6 |
| Quality against the current rules | Phase 2 | Phases 5 and 6 |
| Results recorded | Phase 2 | Phase 5 |

## 4. Design for failure

| Failure | What happens |
| --- | --- |
| Model server down, slow or serving another model | That route is skipped; the cascade abstains; the loop uses its rule |
| Log cannot be written | The answer is still returned; the run reports the gap |
| Budget unreadable | Paid routes refuse; free routes continue |
| Calibration missing or out of date | The route may answer in shadow and never in `decide` |
| Results stop arriving | The recorded share drops below 90%; no band is promoted |
| JEVV raises an unexpected error | The caller's one wrapper logs it and keeps the rule |
| Fleet paused (§ 17) | No question is asked |

## 5. Splitting into its own repository

Not part of phases 0 to 6. The conditions are in PRD § 10. When all hold, the work is: name the consolidation (§ 22.2), move `tools/jev/typed/` with its history, publish it, and replace the hub's directory with whatever form the amended § 35.3 allows. The import test from phase 1 keeps that move mechanical.
