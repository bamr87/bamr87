# Plan — JEVV: seven phases from scope to the first adopted loop

> The phased delivery plan for JEVV, the financial evaluator for agent loops, and the typed decision library under it: seven phases, each with deliverables, tests, an exit condition, a rollback and dependencies.

- **Status:** Phase 0 is settled. Phase 1, direction for every transaction (PRD R11) and the first part of phase 4a are built. The rest is proposed, and no issue, epic, feature or roadmap entry has been filed for it.
- **Design:** [JEVV.md](JEVV.md): the model (§ 3), requirements R1 to R11, success measures and the maintainer's decisions. The record is [ADR 0036](../adr/0036-jevv-value-model.md).
- **Governing rules:** [constitution](../constitution.md) § 10.8 (prior art first), § 13 (evals), § 29 (agent efficacy), § 35 (value is advisory) and § 36 (flow and freeze); [ADR 0017](../adr/0017-withdraw-typed-decision-gates.md) decision 5.

Numbers are marked as in the PRD: _measured_, _vendor claim_, _target_ or _example_.

## 1. Shape of the plan

| Phase | Delivers | Changes a live loop? | Needs from the maintainer |
| --- | --- | --- | --- |
| 0 Decide scope | Six answers and an ADR | No | Done, except each loop's worth and minutes |
| 1 Evaluate | Core types, and an honest report of what each loop achieved and what one result cost | No | To use it for the restart review |
| 2 Value | Net gain and a direction for each loop, starting with the six that are off | No | Each loop's worth and minutes per output |
| 3 Compare | Cheaper alternatives tested on past data | No | A yes for each trial |
| 4 Typed decisions | Rules route, conflict baseline, then a local model route | Adds log rows only | The node's model server, GPU time, and the Mac's ledger |
| 5 Shadow | Advice logged beside what really happens | Adds log rows only | A short note on each piece of advice |
| 6 Adopt | One loop at a time | Yes, one change per pull request | A gated merge or a switch for each |

**Each phase has to earn the next.** Phase 1 is the cheapest version of JEVV and is useful alone. Phase 4 costs the most to build, so a loop starts using it only if phase 3 names one where a typed answer would pay. Its API and client came early, at the maintainer's request. One question runs in shadow since 2026-12-24, and nothing acts on its answers.

```mermaid
flowchart LR
  P0[0 Scope] --> P1[1 Evaluate]
  P1 --> P2[2 Value]
  L[jevv library in fredgar-ai] --> P2
  P2 --> P3[3 Compare]
  P3 -->|a typed answer would pay| P4[4 Typed decisions]
  P3 --> P5[5 Shadow]
  P4 -.-> P5
  P5 --> P6[6 Adopt one loop]
```

**Rules for every phase**

- One pull request per phase at most in review at a time, opened only after `python3 tools/flow.py gate --repo bamr87/bamr87` says there is room.
- No new scheduled workflow, registered agent or amendment before 2027-01-31 (§ 36.4). Everything runs inside existing local commands and existing CI jobs. The local route in phase 4c calls a model, but it is not one of the four kinds of agent § 29 names (a CI agent step, a local loop step, a scheduled local job, a JEV tier). Its closest precedent, the merge judge, has no entry in `_data/agents.yml` either. ADR 0036 records that reading.
- No metered spend. A phase that turns out to need any stops and asks.
- Each phase is useful if the next never happens.

## 2. Phases

### Phase 0 — Decide scope

- **Deliverables:** the maintainer's answers to PRD § 14; the ADR `jevv-value-model`, which § 35.10 already asks for, recording the evaluation rules, the typed-question design ADR 0017 decision 5 asks for, and the API; after approval, the feature, requirement and roadmap fragments, numbered at merge (approved and written on 2026-12-24). Still to do: settle the entries that still describe the withdrawn design: FR86 to FR88, NFR17, HUB-088, FF-0043 and [AGENTIC-SDLC.md](AGENTIC-SDLC.md).
- **Tests:** `tools/check-drift.sh`, `governance_lint.py check` and `number verify` pass on the pull request.
- **Exit:** the ADR is accepted, and the six answers are recorded in it.
- **Rollback:** close the pull request. Nothing else exists yet.
- **Depends on:** the maintainer.

### Phase 1 — Core types and loop evaluation

The cheapest useful version (PRD § 3.7). It adds no library, no policy file and no model.

- **Deliverables:**
  - The `Evaluation` type and its rules in the hub: bulk closes set aside, shared items credited once, spend split into measured and estimated.
  - A correction to `dash learn`: it shows bulk closes apart from rejections. Spend is read from the committed snapshots by the evaluator, because the local lake on this node holds only 10 priced agent runs (measured).
  - One report line per loop: runs, model cost, share measured, filed, accepted, both success rates, and model cost per accepted outcome.
  - The same report over HTTP on the node, at `GET /api/jevv/loops` (PRD R10).
  - A strict type check for the new module in the existing Python test job, and the names explained in [JEV.md](../JEV.md#what-each-loop-is-worth).
- **Tests:** R1 for the new types; R5 (privacy); R8, with the 2026-12-19 closes as a fixture; the table in PRD § 3.6 is reproduced from the same snapshots; the report writes nothing outside its own output.
- **Exit:** every loop above $5 a month has a line, or a stated reason why not; the maintainer has used the report in one real decision, such as whether a loop comes back.
- **Stop if:** the maintainer finds the report enough, or not useful. Either way the correction to `dash learn` stays.
- **Rollback:** revert the pull request. `dash learn` steers nothing today.
- **Depends on:** phase 0.

**Added at the maintainer's request: direction for every transaction (PRD R11).** It needs none of the later phases.

- **Deliverables:** the rules, the skill router, the hook and its record, the replay, the eval set `jevv-direction`, and the taker shown in the CI comment, the workflow health table and the issue snapshot.
- **Exit:** after 30 days of records, the maintainer has seen `decide report` and decides whether it stays. Skill advice that was not followed most of the time is cut back.
- **Rollback:** remove the three hook entries from `.claude/settings.json`. The CI and issue parts revert with the pull request.
- **Next step if it earns one:** let a pinned decision model answer, in shadow, where the rules abstain (phase 4c).

### Phase 2 — Baseline and loop valuation

- **Deliverables:**
  - The `jevv` library's valuation, prioritisation, unknown-handling and ledger parts in fredgar-ai (planned there as FREDGAR-027 to FREDGAR-029 and FREDGAR-031), and its first vendored snapshot in the hub with the parity check (HUB-154).
  - `_data/jevv/policy.yml`, and one value card for each of the six loops in PRD § 3.6. An agent drafts each card; the maintainer sets its worth and minutes. Each card lists "stop" and at least one other alternative, which is only assumed at this stage.
  - The adapters from spend, outcomes and the rate card (HUB-152), and a read-only report with net gain, break-even, direction and flip value.
  - **The restart review:** one page for the maintainer covering the six loops that are off, each with a direction and its best alternative.
  - A baseline: the same valuation run on each past 28-day period that has data, to show how steady the figures are.
- **Tests:** R4's golden examples; R9, with one fixture per direction; an unknown input is never ranked; identical input gives byte-identical output; an import check that the value code cannot reach a network client or a model; the vendored copy matches its recorded commit and hash.
- **Exit:** at least 90% of the six loops' spend has a direction other than `Define` (_target_); the maintainer has answered the restart review; each answer is recorded beside the advice.
- **Stop if:** most advice flips within the uncertainty of the worth. Then report break-even only.
- **Rollback:** remove the report. Phase 1's evaluation keeps working.
- **Depends on:** phase 1; the library in fredgar-ai, which has no code today; the policy values, which only the maintainer sets (amendment [0042](../amendments/0042-jevv-value-layer.md)).

### Phase 3 — Cheaper alternatives

- **Deliverables:**
  - Evidence for the alternatives phase 2 only assumed, and any better ones it suggests (PRD § 3.4).
  - A replay for each alternative that past data can test: a lower cadence or fewer targets by dropping past runs, a digest by regrouping past outputs, and a rule in place of a model on recorded cases.
  - A short trial proposal for each alternative that only a trial can test, with its cost, what it could reveal, and an end date. The maintainer approves each one.
  - A decision note on phase 4: which loop, which question, and what a typed answer would save after the cost of building it.
- **Tests:** a replay writes nothing to any repository; dropping no runs reproduces the original figures; an alternative below the floor is never advised.
- **Exit:** every loop's direction names its best alternative and how that is known; at least one alternative has moved from `assumed` to `replayed` or `measured`; the phase 4 note says yes or no.
- **Stop if:** no alternative beats the loop as it is. That is a useful answer. Record it and go to phase 5.
- **Rollback:** mark the alternatives as assumed again. Directions then go no further than `Try`.
- **Depends on:** phase 2.

### Phase 4 — Typed decisions, where they pay

Starts only on a yes from phase 3, or because the maintainer wants the conflict tier as a proving ground. Three steps, each its own pull request with its own exit.

#### 4a. Rules route and decision log

- **Built with phase 1:** ADR 0036; `tools/jev/typed/` with the question types, both confidence formulas, the one client for every provider, the pin check, the off switch and the log; the `jev.typed` settings; the API on the node; the merge-intent judge's typed path, used only by a pin that takes typed questions.
- **Deliverables still to come:** the router, the rules and cache routes, and the `other` option the library adds to a choice. No loop imports them.
- **Tests:** R1, R2 (formulas), R3 (order and stopping), R5 (privacy, one record per reply) and R6 (fallback, off, high-risk refusal), each as listed in the PRD; an import test proving the package reaches nothing else in the hub.
- **Exit:** every test passes; `mypy --strict` reports nothing; p95 is under 5 ms for the rules and cache routes including the log write, over 1,000 calls on the node (_target_).
- **Rollback:** delete the directory and its settings block. Nothing calls it.
- **Depends on:** phase 3's note, or the maintainer's choice.

#### 4b. Baseline from past conflict-tier choices

- **Deliverables:**
  - A replay tool that re-merges past conflicted merges in scratch storage and records each one's shape and the accepted resolution's digest. The count to expect is 561 across 44 repositories (measured 2026-12-24).
  - A tier 0 result for each case, from running the tier 0 script on it.
  - One result record per tier tried in the live conflict engine. This adds log rows and changes no choice.
  - A baseline report: how often the rule's first tier finished, spend per finished conflict, and spend that ended with a person. It includes the Mac's ledger.
- **Tests:** the replay writes nothing to any repository, checked by comparing refs and objects before and after; running it twice gives the same cases; planted near-copies stay on one side of the split; the engine's chosen tier is identical with the new logging on and off over the 31 `jev-classify` cases.
- **Exit:** at least 500 cases carry a tier 0 result (_target_); 73 sampled results are checked by a session that did not build the labeller, with no error, which puts the lower 95% bound on label accuracy at 95%; the baseline report is published with totals only.
- **Stop if:** fewer than 500 cases can be labelled. Then collect live results first and keep class success rates in the meantime.
- **Rollback:** revert the logging change. The replay data is scratch and can be rebuilt.
- **Depends on:** 4a. The logging change touches the conflict engine, so it gets a second read (§ 12.8).

#### 4c. Local model route and calibration

- **Deliverables, in this order:**
  1. A decision model chosen, pulled and pinned on the node. **Done 2026-12-24:** `kev-4b`, chosen from the four candidates that fit the card.
  2. A latency check over 200 calls, and the merge-intent judge's eval set run on that model beside today's. **Done 2026-12-24:** 152 live calls at 201 ms median and 281 ms p95; the judge's set passes 18 of 18, as on today's model, so there is no reason to move it.
  3. An eval set for the question, with about 20 real cases (§ 13.1) and some hostile ones, and the set's name added to the model's pin (§ 30.3).
  4. Replay of the 289 tier-1-sized conflicts through the local tier to label "will the local tier finish this?": about 11 hours and 3.6 kWh of GPU time (derived from measured averages), in batches.
  5. A calibrator per question, fitted on one part of the cases and judged on another, split by repository and date.
- **Tests:** the backend contract suite (R7); a wrong model digest refuses before any call; a changed prompt or model drops the calibration; the eval set passes on the pinned model.
- **Exit, all on unseen cases:** calibration error is 0.05 or less over at least 600 cases, or the interval is reported with no verdict; the route beats the class success rate on Brier score; p95 is under 500 ms with the model loaded (_targets_).
- **Stop if:** the route does not beat the class success rate. Leave it off, record the result, and go on with rules and rates.
- **Rollback:** remove `local` from the question's routes. That is one line.
- **Depends on:** 4b; the node.

A single question may not reach 600 cases: the 561 replayed conflicts fall just short, and only 289 of them suit the local tier. In that case the route can still run in shadow with its interval shown, but it cannot be adopted in phase 6 until live results fill the gap.

### Phase 5 — Shadow run

- **Deliverables:**
  - **For loops:** the valuation run by hand once a week, and logged beside what the maintainer actually did. No new schedule (§ 36.4). At the end of each month, predicted unit cost is compared with actual.
  - **For the conflict engine, if phase 4 ran:** `tools/dash conflicts sweep` and `conflicts triage` ask the questions and log the advice next to the rule's choice. The rule's tier always runs. Triage makes no attempt, so advice can also be logged for conflicts a person resolves, and joined later to the accepted merge.
  - A written review of both.
- **Tests:** no switch, label, budget or schedule changes because of a report; the engine's chosen tier, commands and commits are identical with shadow on, off and failing; the off switch stops it within one run; the log holds no planted secret.
- **Exit, loops:** eight weekly reports; actual unit cost inside the predicted range for 80% of loops; the maintainer acted on, or gave a reason against, 80% of the advice (_targets_).
- **Exit, conflict engine:** at least 14 days and 100 live decisions with results; a result recorded for 90% of decisions; advice no worse than the rules on the same conflicts; no conflict handled differently because of the shadow (_targets_).
- **Expected pace:** a loop that is off files nothing, so its predictions can be checked only after the maintainer turns it on. For conflicts, the fleet's history shows 114 conflicted merges in the first 24 days of December (measured), but only 4 resolutions made by JEV itself can be found in that history (measured, by commit message). Logging at triage is what makes 100 decisions realistic. If 60 days pass without enough of either, report what there is and ask.
- **Rollback:** stop running the report; set the question's mode to `off`.
- **Depends on:** phase 3; phase 4 only for the conflict engine's part.

### Phase 6 — Adopt one loop at a time

- **Deliverables, loops:** for one loop, the maintainer adopts its direction (restart, slower schedule, digest, or stop) through the existing switch or a normal pull request. JEVV then reports the realised gain against the predicted one. JEVV itself still changes nothing.
- **Deliverables, typed questions:** one gated pull request per question, moving its mode from `shadow` to `decide`, for its highest confidence band only. The written review is attached. The conflict tier goes first, since § 35.6 already allows it.
- **Tests:** the loop's own suite; the question's eval set; a drill that breaks the route in use and shows the loop back on its rules.
- **Exit, per loop:** one full period after the change, with the realised gain inside the predicted range or the miss explained.
- **Exit, per question:** 14 days in `decide` with results no worse than the shadow period and no human gate overridden. The next band, or the next loop, opens only then.
- **Goes back by itself:** a question returns to shadow when the band's lower 95% bound on success falls below the rule's rate, calibration error passes 0.05 at 600 or more cases, or the model, prompt or question changes.
- **Rollback:** undo the switch or schedule change, or set the mode back to `shadow`. Each is one line.
- **Depends on:** phase 5; the maintainer's merge or switch. A loop other than the conflict tier may use probabilities under its own gated change, but may not be driven by _value_ without an amendment to § 35.

**Where to look first.** The order follows spend and evidence (PRD § 3.6), not ease:

| Loop | 28-day model cost | First thing to settle | Likely alternative to test |
| --- | --- | --- | --- |
| Issue pipeline | $221.03 | What an implemented issue is worth. It has the best evidence and the most money | A cheaper model for its small issues |
| PR review analysis | $77.45, estimated | Whether anyone uses the analysis. No outcome is recorded | Rules for the common failures, a model for the rest |
| AI review | $36.05, estimated | The same | Merge into the loop above |
| Fleet doctor | $18.51 | More outcomes: only 5 are resolved outside bulk closes | Fewer runs, on repeated failures only |
| Repo evolution | $9.55 | What a merged improvement is worth | Run on request |
| Repo scout | $8.20 | How long a proposal takes to read | One digest a week |

The alternatives in the last column are suggestions to test. None has been evaluated.

## 3. Requirement and measure coverage

| Requirement | First tested | Measured by |
| --- | --- | --- |
| R1 Typed | Phase 1 | Strict type check, negative file, malformed answers |
| R2 Calibrated | 4a formulas, 4c calibration | Calibration error and Brier score on unseen cases |
| R3 Cascading | 4a | Share of decisions per route, and calls avoided |
| R4 Valued | Phase 2 | Net gain and cost per accepted outcome; for conflicts, spend and person time per finished conflict |
| R5 Measured | Phase 1 for loops, 4a for decisions | Share of spend measured; share of decisions with a result |
| R6 Safe | Phases 1, 4a and 5 | Zero changes in loop behaviour from advice; zero gates overridden |
| R7 Pluggable | Phase 1 with a stand-in server, 4c with a real one | One suite, every provider's published replies |
| R8 Evaluated | Phase 1 | Bulk closes and shared items handled as the fixtures say |
| R9 Compared | Phase 2, with evidence from phase 3 | Every direction names an alternative and how it is known |
| R10 Served | Phase 1 | The same document on the command line and over HTTP |
| R11 Directed | Beside phase 1 | Share of transactions decided and spoken on; the eval set; advice followed in the first 30 days |

| Success measure                   | First number                             | Judged in        |
| --------------------------------- | ---------------------------------------- | ---------------- |
| Loop spend that can be valued     | Phase 1                                  | Phase 2          |
| Loops with a purpose and a worth  | Phase 2                                  | Phase 2          |
| Prediction against result         | Phase 5                                  | Phase 6          |
| Advice worth reading              | Phase 2, from the restart review         | Phase 5          |
| JEVV's own return                 | Phase 2, as its own card                 | Every phase exit |
| Latency                           | 4a (rules, cache), 4c (local)            | Phase 5          |
| Cost against a frontier model     | 4b, from recorded tokens and list prices | Phase 5          |
| Calibration error                 | 4c                                       | Phase 6          |
| Quality against the current rules | 4b                                       | Phases 5 and 6   |
| Results recorded                  | 4b                                       | Phase 5          |

## 4. Design for failure

| Failure | What happens |
| --- | --- |
| A spend or outcome source is stale or missing | Stale: the report names it and its age, and no direction is given. Missing: there is no evaluation, and the reason is the answer |
| A value card is missing or incomplete | Unit cost and break-even only, with direction `Define` |
| Model server down, slow or serving another model | That route is skipped; the cascade abstains; the loop uses its rule |
| Log cannot be written | The answer is still returned; the run reports the gap |
| Budget unreadable | Paid routes refuse; free routes continue |
| Calibration missing or out of date | The route may answer in shadow and never in `decide` |
| Results stop arriving | The recorded share drops below 90%; no band is promoted |
| JEVV raises an unexpected error | The caller's one wrapper logs it and keeps the rule |
| Fleet paused (§ 17) | No question is asked |

## 5. Splitting into its own repository

Not part of phases 0 to 6. The conditions are in PRD § 10. When all hold, the work is: name the consolidation (§ 22.2), move `tools/jev/typed/` with its history, publish it, and replace the hub's directory with whatever form the amended § 35.3 allows. The import test from phase 4a keeps that move mechanical.
