# PRD — JEVV: a financial evaluator for agent loops, with typed decisions underneath

> Proposal for JEVV: it evaluates what an agent loop achieves, values that against its cost and its cheaper alternatives, and advises a direction. A typed decision library supplies one kind of cheaper alternative. Design only.

- **Status:** Scope settled on 2026-12-24 (§ 14). [ADR 0036](../adr/0036-jevv-value-model.md) records the design. Phase 1 (R8) and the first part of phase 4a (R1, R2's formulas, R7, R10) are built, and so is direction for every transaction (R11), added at the maintainer's request. No live loop acts on any of it. The rest is proposed.
- **Plan:** [JEVV-PLAN.md](JEVV-PLAN.md), phases 0 to 6. Requirements are called R1 to R11 here. They get ids, a feature entry and a roadmap entry only after the maintainer approves the scope.
- **Governing rules:** [constitution](../constitution.md) § 35 (value is advisory), § 22 (repository cap), § 36 (flow and freeze), § 13 (evals and risk tiers) and § 30.3 (local models); [ADR 0017](../adr/0017-withdraw-typed-decision-gates.md) decision 5 (the terms for a new typed-decision design).
- **Existing requirements it would serve:** FR86, FR87 and NFR17 (typed decisions); FR161, FR162 and NFR35 (the value layer).

**How numbers are marked.** _Measured_ means taken from this repository's files or from a command run on 2026-12-24, with the source named. _Vendor claim_ means published by TypeSafe AI and not reproduced here. _Target_ means proposed and not yet achieved. A figure worked out from others carries the marks of its inputs, and an input made up to show the arithmetic is marked _example_. Settings, such as a budget cap, cite their file. All model costs are API-equivalent (estimate).

## 1. Summary

The hub's agent loops have budgets, switches and run records. Nothing says what each loop is for, what its results are worth, or whether something cheaper would do the same job. A loop therefore keeps running, or is switched off, without a financial reason on record.

**JEVV is the financial evaluator for that choice.** For each loop it takes the loop's stated purpose, evaluates how often it met that purpose, values the result against its full cost, compares it with cheaper alternatives, and advises a direction: keep, grow, slow, switch, try, or stop. The same arithmetic works for one action, one task, one loop or the whole harness. It advises, and the maintainer decides.

The **typed decision library** is the part a loop calls while it runs. It answers small questions from rules, a cache or a small local model before a larger model is asked. It is one way to make a loop cheaper, so it is built only where a valuation shows it would pay.

**Recommendation:** start with a read-only evaluation of the loops that already have records, then value them. Use it first on a decision that is open now: all six of the hub's largest AI loops are switched off (measured, § 3.6), and someone has to decide which come back and in what form. Build inside the hub, create no repository, and keep value advisory.

**What the records already show** (measured over 28 days, § 3.6):

- The six loops used about $371 of model time. For 31% of it the cost is only an estimate and no outcome is recorded, so that part cannot be valued at all.
- The issue pipeline's model cost was $7.62 for each accepted result. The scout's was $0.82, yet the scout is probably the dearer loop once a person's reading time is counted.
- Conflict-tier selection, the first use case in the original request, is a good place to prove the typed library. It is not where the money is: this node's ledger holds $1.80.

## 2. What the existing decisions allow

Neither [ADR 0017](../adr/0017-withdraw-typed-decision-gates.md) nor [amendment 0042](../amendments/0042-jevv-value-layer.md) rules this design out. Both constrain it, and § 2.2 and § 2.5 are the two places where the maintainer's reading matters.

### 2.1 Why typed gates were withdrawn, and whether that still applies

ADR 0017 (Context) gives five reasons for withdrawing [ADR 0008](../adr/0008-typed-decisions-as-pipeline-gates.md):

| Reason in ADR 0017 | Still applies? | What JEVV does about it |
| --- | --- | --- |
| Nothing was built: no lockfile, action, module or eval set | Yes. Still true on 2026-12-24, and issues #738 and #740 to #744 are closed as not planned | Starts from past data and a shadow, not from a gate |
| The [research brief](../research/2026-11-21-typed-decision-layer-brief.md) argued against buying the TypeSafe Jev model | Yes | Uses the brief's patterns: two bands with abstention, an `other` option, shadow first, a cascade. No vendor model |
| AI work runs on the operator's login and in local sessions; ADR 0008 added a vendor credential and a hosted call from a runner | Yes (§ 10.9) | Runs locally, adds no credential, and falls back to the rules where no local model is reachable |
| Its names were taken by the decision index | Yes (`tools/dash decisions`, `/api/decisions`, `_data/fleet.yml` `decisions:`) | Uses none of those names (§ 11) |
| The money case was weak: Actions cost is $0 net | Yes, for skipping CI | Aims at agent spend and human handoffs instead, and says plainly where there is nothing to save |

Decision 5 of ADR 0017 sets the terms for a successor: a new ADR, starting from the brief, running behind the local loop runner before any CI gate, with no vendor credential, a free name, and accuracy proven on this fleet's own history before anything is trimmed or gated. This PRD is written to those terms. The ADR itself is a phase 0 deliverable.

### 2.2 Whether value is advisory only, and what would have to change

Yes. Constitution § 35.1 says `jevv` "produces ranked, explained recommendations and nothing else". § 35.6 keeps JEV's `classify.py` authoritative and lets `jevv` only log advice beside it. FR161 in [PRD.md](../../PRD.md) repeats both.

| To let value drive | What has to change | When |
| --- | --- | --- |
| JEV's conflict tier | § 35.6 already gives a path: shadow results, a written review of them, then a gated pull request the maintainer merges (§ 12.3) | After phase 5 |
| Whether a loop runs, slows, switches or stops | Nothing, for advice. Acting on it stays the maintainer's switch (§ 17). JEVV flipping a switch itself would need § 35.1 amended, and this PRD does not ask for that | Advice from phase 2 |
| Any other loop's choice | § 35.6 covers only JEV's tier advice, so § 35.1, § 35.6 and FR161 need an amendment | Not before 2027-01-31 (§ 36.4), unless the maintainer allows it in `flow.freeze.allow` |
| Money, irreversible or external actions | Nothing here proposes it. They wait for the maintainer (§ 13.6) | Never on this ladder |

### 2.3 What already exists to reuse

| Need | Reuse | Where |
| --- | --- | --- |
| Rules route for the first use case | The deterministic tier classifier and its 31-case eval set | [`tools/jev/classify.py`](../../tools/jev/classify.py), [`test/evals/jev-classify/`](../../test/evals/jev-classify/cases.yml) |
| Local model call with a typed answer | The merge-intent judge: pinned model, JSON-schema answer, temperature 0, rule first and model second | [`tools/jev/judge.py`](../../tools/jev/judge.py) |
| Pin check before a local call | `local_pin_problem` | [`tools/jev/conflicts.py`](../../tools/jev/conflicts.py) |
| Shadow beside a live tier | `shadow_attempt` and `jev.shadow_tiers` | [`tools/jev/conflicts.py`](../../tools/jev/conflicts.py), `_data/fleet.yml` `jev:` |
| Cost records and the budget check | `Resolution`, `Ledger`, `BudgetState.affords` | [`tools/jev/ledger.py`](../../tools/jev/ledger.py) |
| Small-sample success estimates and a replay test | The Beta estimate with time decay, and `replay` (Brier skill) | [`tools/fleetcore/learn.py`](../../tools/fleetcore/learn.py), [ADR 0010](../adr/0010-fleet-graph-and-outcome-learning.md) |
| Secret redaction and the fleet pause | `headless.Redactor`, `pause_gate` | [`tools/jev/headless.py`](../../tools/jev/headless.py), [`tools/jev/loop_host.py`](../../tools/jev/loop_host.py) |
| What became of each loop's output | `dash learn`: landed, rejected, stale or undecided per loop, with a range | [`tools/fleetcore/learn.py`](../../tools/fleetcore/learn.py), [LEARNING.md](../LEARNING.md) |
| Which loops exist, their owner, budget and KPI thresholds | The agent inventory and the five KPIs per kind of agent | [`_data/agents.yml`](../../_data/agents.yml), [ADR 0009](../adr/0009-agentic-efficacy-model.md) |
| What each loop spent | The daily AI usage snapshot, with measured and estimated cost kept apart | [`_data/ai_usage.yml`](../../_data/ai_usage.yml) |
| Money for human time and CI minutes | The rate card | [`_data/engagement_rates.yml`](../../_data/engagement_rates.yml) |
| Valuation math | **Planned, not built.** Amendment 0042 points to a `jevv/` library in fredgar-ai, and that repository holds only its amendment record and planned features FREDGAR-027 to FREDGAR-031. What exists there is `finance_formulas.py` (present value, NPV, payback) inside the Django app, which § 35.2 does not let the hub import | [fredgar-ai](https://github.com/bamr87/fredgar-ai) |

### 2.4 The repository count

The account holds **37 of 42** repositories (measured 2026-12-24 from the maintainer's GitHub login: 36 public, 1 private, 1 of them archived). There is room under the cap, but room is not enough: § 22.2 asks every new repository to be paired with a consolidation in the same request, and § 35.11 says `jevv` creates no repository.

### 2.5 What the word `jevv` covers

The repository already defines the name. In § 35, `jevv` is the **value layer** for JEV: a pure valuation library plus the hub code around it, giving ranked and explained advice. A financial evaluator for loops is that same idea, so this proposal and § 35 agree on the main concept. The name is not written as an acronym anywhere, so "Judge, Execute, Verify, Value" is new.

Three readings. The maintainer accepted the first two with § 14, and merging [ADR 0036](../adr/0036-jevv-value-model.md) accepts the third:

- **§ 35.7 says the `jevv` path "makes no model call, runs no eval".** Evaluating and valuing a loop complies: it reads results that already exist and runs nothing. The typed library's model routes (R2, R3) do call a model, so they belong to JEV, under § 13 and § 30.3, and pass plain numbers to `jevv`. A test keeps the two apart (R4).
- **§ 35.12 says the layer "reads Fleet work items, JEV triage and cost data".** A loop's valuation is built from its cost data and the outcomes of its work items. It ranks loops, not content, people or market positions, so it stays inside that line.
- **Prompts and commands are not named in § 35.12.** Direction for them (R11) is therefore JEV's, held to `jevv`'s limits: advisory, no model, deterministic, and no text kept.

## 3. The model: purpose, evaluation, valuation, direction

JEVV answers one question about a loop: **is it worth running the way it runs now, and if not, what should change?** It takes four steps in order, and a step with no answer stops the ones after it.

| Step | Question | Unit | Comes from |
| --- | --- | --- | --- |
| **Purpose** | What is the loop for, and what counts as success? | Words, and the worth of one success | The maintainer, on a value card |
| **Evaluation** | Did it do that, how often, and how sure are we? | Counts and rates | Records of runs and outcomes |
| **Valuation** | What was that worth, and what did it cost? | USD | A fixed formula and the policy file |
| **Direction** | What now? | One of eight words | A fixed rule; the maintainer decides |

Evaluation carries no worth, and valuation invents no outcome. Keeping them apart means a poor result cannot hide behind a generous price, and a good result cannot hide a poor price.

The steps apply at every level, and costs add up from one level to the next:

| Level | Evaluated by | Valued by |
| --- | --- | --- |
| Action or run | Did it finish and pass its checks? | R4's formula for one action |
| Task | What became of the issue or pull request? | Its worth, less the cost of every run spent on it |
| Loop | How many outputs were accepted, over a period? | § 3.3 |
| Goal or harness | How many of the goal's tasks were accepted? | The sum of its loops, with shared costs shown apart and not spread by guesswork |

### 3.1 Purpose: one value card per loop

A loop's card is a file in `_data/jevv/cards.d/` (planned, § 35.4). It states the purpose in one sentence, what an accepted outcome is, what one is worth, how many minutes a person spends on each output, what a wrong one costs, the lowest acceptable success rate, and the alternatives to compare. An agent may draft a card, and it is labelled as such until the maintainer sets the numbers.

No loop has this today. [`_data/agents.yml`](../../_data/agents.yml) records an owner, a trigger, a budget and KPI thresholds for 137 agents (measured), but not what a result is for or worth.

### 3.2 Evaluation: what the loop achieved

An evaluation covers one loop and one period. It counts outputs filed, accepted, rejected, stale and undecided, using ADR 0009's definition of an accepted outcome, and adds that ADR's five KPIs. For a single step inside a loop it reads the step's latest eval-set result (§ 13.1). Four rules keep it honest:

1. **A bulk close is not a verdict.** When five or more of the loops' outputs are closed unaccepted within an hour, they count as undecided and are shown apart. The count runs across loops, because one clean-up does.
2. **An estimated cost is not a measured one.** The share of spend that was really measured is part of the result.
3. **One result is credited once.** 9 of the scout's 12 accepted issues are also counted as the issue pipeline's (measured, last 90 days). The worth is booked where the work is finished, and the earlier loop is judged by what the chain would lose without it.
4. **Every figure says how it is known:** `measured`, `replayed` on past cases, or `assumed`.

### 3.3 Valuation: what that was worth

For a loop over one period:

`net = A × B − (M + N × h × r_h + U × r_h + E × L)`

| Term | Meaning | Source today |
| --- | --- | --- |
| _A_ | Accepted outcomes. The low end counts those accepted so far; the high end adds the undecided ones at the success rate seen outside bulk closes | `dash learn` |
| _B_ | Worth of one accepted outcome, USD | **None.** The value card, set by the maintainer |
| _M_ | Model cost, USD, API-equivalent (estimate) | `_data/ai_usage.yml` and the run ledgers |
| _N_, _h_ | Outputs filed, and a person's hours on each, accepted or not | _N_ is recorded. **_h_ is not:** the engagement register holds 12 estimates and no actual hours (measured) |
| _U_ | A person's hours keeping the loop running | **None** |
| _r_h_ | Cost of a person's hour | `_data/engagement_rates.yml` (150 today) |
| _E_, _L_ | Wrong outcomes, and the cost of one | Reverts are recorded in GitHub; the cost is on the value card |

- **Unit cost comes first.** The bracket divided by _A_ is the cost of one accepted outcome. It is also the **break-even**: what an outcome has to be worth for the loop to pay. It needs no guess about _B_, so it can be reported before any card exists.
- **Unknown is never zero** (§ 35.4). With no _B_ there is a unit cost and no net gain. With no _h_ the unit cost is labelled "model cost only".
- **Three prices, never added together** (§ 10.7): the API-equivalent estimate, which ranks loops; the cash actually paid; and the share of the usage allowance consumed. They differ a great deal. The live telemetry shows $3,683 API-equivalent this month against a flat $200 subscription (measured, 2026-12-24). So a cheaper loop saves allowance, not cash, until something is billed per token. The allowance's size is not published to the fleet, so its price is reported as unknown.
- **Time counts twice.** Waiting is priced as a cost of delay where the card gives one. A one-off cost that takes a year or more to recover is discounted at the policy's rate with the library's NPV; shorter comparisons use plain payback.

### 3.4 Cheaper alternatives: compared with what?

A loop is worth only what it adds over the best cheaper way to serve the same purpose. Every valuation therefore compares the loop with at least two alternatives, and "stop" is always one of them.

| Alternative, usually cheapest first | Typical saving |
| --- | --- |
| Stop | Everything, including the results |
| Run less often, or on fewer targets | Model cost and reading time |
| Deliver the same results in a form that is quicker to read | Reading time |
| Merge into a loop that already does most of it (§ 36.6) | Upkeep |
| Use a rule or script for the predictable part | Model cost |
| Ask a small local or cheaper model first (the typed library, R1 to R3) | Model cost |
| Adopt an existing tool (§ 10.8) | Upkeep |
| Let a person start it when needed | Unwanted results |

- "Cheaper" means a lower **full cost per accepted outcome**, including a person's time. A lower model price alone does not count.
- An alternative qualifies only if the low end of its success rate meets the floor on the card.
- Its gain is `net(alternative) − net(loop)`. Its **payback** is the one-off cost of switching divided by the monthly gain.
- An alternative known only by assumption can be advised as a trial and never as a switch. A trial is worth running only if the gain it could reveal is larger than the trial's cost.

### 3.5 Direction: what to do about it

The first row that matches is the advice. The rule is fixed, so the same inputs always give the same word.

| Direction | When |
| --- | --- |
| **Define** | The loop has no card, or its card has no worth. Unit cost and break-even are still shown |
| **Measure** | Less than 80% of its spend is measured (_target_), or fewer than 8 outcomes are resolved outside bulk closes (`learning.min_resolved`) |
| **Switch** | A measured or replayed alternative has the higher net gain across the whole range, and pays back within the policy's limit |
| **Try** | An assumed alternative would have the higher net gain, and a trial costs less than it could reveal |
| **Stop** | Net gain is below zero across the whole range |
| **Slow** | Net gain is above zero, but more output is waiting than people take up in four weeks (`learning.backlog_weeks.slow`) |
| **Grow** | Net gain is above zero, the most recent outcomes still pay, and there is work and budget left |
| **Keep** | Net gain is above zero and nothing cheaper qualifies |

When the range crosses zero, the advice is **Measure**, naming the one input that would settle it. Every report also names the value at which the advice would flip. JEVV never writes a switch, a schedule or a budget (§ 35.1). The rule in § 36.7 that switches off an agent with no accepted outcome in 30 days is unchanged.

### 3.6 What today's records say

Six hub loops, 2026-11-21 to 2026-12-19. Costs come from the two 14-day snapshots of `_data/ai_usage.yml` dated 12-05 and 12-19. Outcomes of what each loop filed in that period come from the `dash learn` rules, read on 2026-12-24 (all measured). The last column assumes a person spends five minutes on each output (_example_).

| Loop | Runs | Model cost | Filed | Accepted | Success rate: all closes / without bulk closes | Model cost per accepted | Full cost per accepted at 5 minutes each |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Issue pipeline | 28 | $221.03 | 36 | 29 | 85% / 97% | $7.62 | $23.14 |
| Repo evolution | 4 | $9.55 | 16 | 8 | 50% / 89% | $1.19 | $26.19 |
| Fleet doctor | 26 | $18.51 | 21 | 5 | 38% / 5 of 5 | $3.70 | $56.20 |
| Repo scout | 28 | $8.20 | 75 | 10 | 14% / 50% | $0.82 | $94.57 |
| PR review analysis | 431 with spend | $77.45, estimated | Not recorded | Not recorded | Unknown | Unknown | Unknown |
| AI review | 201 with spend | $36.05, estimated | Not recorded | Not recorded | Unknown | Unknown | Unknown |

The doctor's model cost also paid for 4 fix pull requests, 3 of them merged, so its unit costs are upper bounds.

1. **Evaluation can reverse the valuation.** On 2026-12-19, 59 of the scout's 61 rejected issues were closed within ten minutes, 52 of them filed in this period. The two closing comments read for this PRD say the issue was folded into a consolidated one and "nothing is lost". `dash learn` counts each as a rejection, which is why the scout reads as 14% and not 50%. All 7 of evolution's rejections fall in the same hour.
2. **The model bill is not the main cost.** At five minutes per output, a person's time is 67% of the pipeline's full cost and 99% of the scout's. The loop with the cheapest model run is then the dearest per result.
3. **31% of the spend cannot be valued.** The cost of both review loops is filled in from the median of other runs, and nothing records whether a review helped. Even with a card, their direction could not get past **Measure**.
4. **All six are off now.** Their workflows are disabled; the last runs were on 2026-12-19, and on 2026-12-14 for evolution. So the open question is which should come back, and in what form.

**A worked direction for the scout** (_example_: five minutes per output, and $75 for an accepted proposal, which is half an hour of a person's time):

| Option | Known by | Model cost | Reading time | Full cost per accepted | Net gain, 28 days |
| --- | --- | --- | --- | --- | --- |
| As it ran: 75 separate issues | Measured counts | $8.20 | 375 minutes | $94.57 | −$195.70 |
| One digest a week, 20 minutes each | Assumed | $8.20 | 80 minutes | $20.82 | +$541.80 |
| Stop | By definition | $0 | 0 | None | $0 |

The advice is **Try** the digest. It saves no model money at all. The cheaper alternative is the one that costs a person less, and the clean-up on 12-19 did much the same thing by hand. This table shows only the low end: the scout's 55 undecided issues could still raise what it achieved.

### 3.7 Does JEVV pay for itself?

JEVV has to pass its own test. The six loops used $370.78 in 28 days, API-equivalent. Finding a 30% saving (_example_) would be worth $111, which is 44 minutes of a person's time at the rate card, and no cash while the subscription is flat. Model savings alone would not justify much building. It pays if it saves a person's reading time, or if it stops or redirects a loop that is not worth running.

**JEVV has a cheaper alternative too:** correct `dash learn`. Setting bulk closes aside, reading spend from the committed snapshots and printing unit cost beside each loop needs no library, no policy file and no model. It would give most of the table in § 3.6 on demand. It would not give net gain, alternatives, payback or an audit trail. The plan therefore makes that correction phase 1, and goes on only if the maintainer finds the result useful for a real decision.

## 4. Users, goals and non-goals

| User | Asks | Gets |
| --- | --- | --- |
| The maintainer (first) | Which loops should run, in what form, and which should stop? | One line per loop: purpose, unit cost, net gain, best alternative, direction, and what would change the advice |
| The maintainer | Did last month's advice turn out right? | Predicted against actual gain |
| A loop author | Is this new loop worth building? | A card, a break-even, and the alternatives it has to beat |
| A loop, through the typed library | What should I do next, at the lowest cost that is good enough? | A typed answer with a confidence, or an abstention |
| The conflict engine (first caller of the typed library) | Will tier 0, tier 1 or tier 2 finish this conflict? | A probability per tier, and the cheapest expected way to finish |

**The conflict engine's question is a set of yes/no questions, not one four-way choice.** An attempt shows whether _that_ tier finished. It never shows whether another tier would have. So each attempt can label "will tier _t_ finish this?" and cannot label "which tier is best?". The value step then turns the per-tier probabilities into a ranking.

**Goals:** a stated purpose for every loop; an evaluation that separates results from housekeeping; one valuation method for actions, tasks, loops and goals; a comparison with cheaper alternatives every time; typed answers with a confidence that means something; a record that lets each prediction be checked.

**Non-goals**

- Not investment advice, accounting or billing, and no market data (§ 35.8). Figures are estimates for choosing between loops.
- Not a switch. It advises that a loop should stop, and the maintainer stops it.
- Not a reproduction of TypeSafe's Jev model, and not a model at all. The savings come from calls that are not made.
- Not an executor. "Execute" in the name is the loop acting on an allowed action; the library only returns an answer.
- Not a gate on CI, tests or merges. No test is skipped and no check is lowered by an answer.
- Not a replacement for `classify.py`, the review gate (§ 12) or the maintainer's order in `_data/work_queue.yml`.
- Not a ranking of content, people or market positions (§ 35.8, § 35.12).

## 5. Requirements

R4, R8 and R9 are the core. R1, R2, R3 and R7 describe the typed library. R5, R6 and R10 apply to both. R11 stands beside them: it needs neither a valuation nor a model.

### R1 Typed

A question is `bool`, `choice` or `score`, declared once with an id and a version. Input is a typed state; output is a typed reply.

- A `choice` always carries an `other` member that the library adds. `other` is never acted on; it goes to the next route or to a person.
- An answer outside the declared options, a distribution that does not sum to 1 within 0.001, or a missing option raises `InvalidAnswer`. It is never coerced to the nearest option. At the loop's edge the exception becomes "keep the existing rule", with the error logged.
- An abstention is a different type from an answer, so code that forgets to handle it does not type-check.

**Test:** the package passes `mypy --strict` with no ignores; a negative file (wrong state type, unhandled abstention) must fail to type-check; property tests feed malformed distributions and expect `InvalidAnswer` every time. The hub configures no Python type checker today (measured: the only mentions are in reference templates), so phase 1 adds one (`tools/test_jev_typed.py`).

### R2 Calibrated

Every answer carries a distribution over its options and one confidence number.

| Question | Confidence | Worked value |
| --- | --- | --- |
| `bool`, `choice` over _n_ options | `(p_max − 1/n) / (1 − 1/n)` | `bool` at 0.90 gives 0.80; four options at 0.85 also gives 0.80; uniform gives 0 |
| `score` over _n_ levels | `max(0, 1 − MAD / MAD_uniform)` | five levels at (0, 0.05, 0.15, 0.70, 0.10): MAD 0.35, MAD_uniform 1.20, confidence 0.71 |

`MAD` is the mean absolute distance from the mode. `MAD_uniform` is that of a uniform distribution around the middle of the scale, so it depends only on _n_. These match the formulas TypeSafe publishes for its own answers ([confidence docs](https://docs.typesafe.ai/confidence.md)), which keeps a future comparison like for like.

- **Confidence is not probability.** The same confidence of 0.80 is a probability of 0.90 with two options and 0.85 with four. Thresholds use confidence; calibration is always measured on the probability.
- **Each route is calibrated separately**, per question, from logged results. Changing the model, the prompt or the question version discards the calibration and returns that route to shadow.
- **Policy is not prediction.** "A lockfile conflict goes to a person" is a rule, not a forecast. It is logged with `basis: policy`, a point distribution, and is left out of calibration figures.
- With little data the estimate is a smoothed success rate for the class (the Beta estimate in `learn.py`), shown with its range. A fitted calibrator replaces it only when enough results exist (§ 8).

**Test:** golden values for both formulas; a uniform distribution gives 0 and a point gives 1; calibration error on cases the calibrator never saw.

### R3 Cascading

Routes run in order and stop at the first one that is confident enough: **rules, cache, small local model, larger model, person**.

- Each question declares its routes, a threshold per route, a deadline and a money limit. A route not listed is never tried.
- **High band:** return the answer. **Middle band:** go to the next route. **Low band or `other`:** go to a person, showing what each route said.
- "Person" does not block. The call returns `Abstained(needs_person=True)`, and the loop hands over the way it does today.
- The local route exists only where the pinned model answers. On a CI runner and on the Mac the cascade is rules, cache, abstain.
- The cache key is the question version, the input digest and the route's calibration version. A cached answer whose result turned out wrong is dropped.

**Test:** a fake route records its calls, so a confident rule proves no later route ran; timeouts, refusals and low confidence each move on exactly one step; no reachable route gives an abstention and never an exception.

### R4 Valued

Value is computed the same way at every level in § 3. A loop is valued over a period with § 3.3. A single action is valued before it runs, so it uses a probability in place of a count. For action _a_ with calibrated probability _p_:

`net(a) = p × B − M − W × r_w − H × r_h − (1 − p) × L`

| Term | Meaning | Unit | Source | Set by |
| --- | --- | --- | --- | --- |
| _p_ | Chance the action succeeds | 0 to 1 | R2, calibrated | Results |
| _B_ | Benefit if it succeeds | USD | Value card, `_data/jevv/cards.d/` (planned, § 35.4) | Maintainer; an agent's card is labelled as such |
| _M_ | Money the action costs | USD, API-equivalent (estimate) | Mean recorded cost for that action, `tools/jev/ledger.py` and the AI ledger | Results |
| _W_ | Time spent waiting | hours | Run records | Results |
| _r_w_ | Cost of an hour's delay | USD per hour | Policy, `_data/jevv/policy.yml` (planned, § 35.4) | Maintainer |
| _H_ | Human effort | hours | Policy until measured; no source exists today | Maintainer |
| _r_h_ | Cost of an hour of a person | USD per hour | `human.broker_rate_usd_hr` in `_data/engagement_rates.yml` (150 today) | Maintainer |
| _L_ | Cost of being wrong: finding, undoing and redoing it | USD | Policy per action, later the measured mean of reverts and reruns | Maintainer, then results |

- An unknown term leaves the action **unranked, with the reason**. It is never treated as zero (§ 35.4).
- For a ladder of tiers, _B_ is the same whichever tier finishes, so it cancels. The ranking becomes the lowest **expected cost to finish**: `finish(t) = M_t + (1 − p_t) × finish(next)`, ending in a person. This is the tier advice § 35.6 describes.
- The arithmetic lives once, in the `jevv` library (§ 35.2). JEVV calls it through a `Valuer` interface and holds no second copy.

_Worked example._ Mean recorded cost is $0.0041 for tier 1 (measured, n = 2) and $0.36 for tier 2 (measured, n = 5). Take success rates of 0.6 and 0.5 and ten minutes of a person's time at the rate card (_example_). Starting at tier 1 costs $5.15 to finish, starting at tier 2 costs $12.86, and going straight to a person costs $25.00. The person's ten minutes outweigh both model prices, so the success rate decides the ranking and the model price barely matters.

**Test:** golden examples, including this one and the scout table in § 3.6; the unit costs in § 3.6 are reproduced from the same snapshots; an unknown input is never ranked; the same inputs and policy give byte-identical output; an import check fails if the value step can reach a route, a network client or a model.

### R5 Measured

Every decision writes one record, and every result writes another that points to it (§ 7).

- The input is stored as a digest plus an allowlist of plain features (counts, file kinds). No prompt, diff, path, title or token is stored.
- Records go to a private, git-ignored file on the machine. `_data/` is public, so only totals may be published there, and never for a private repository.
- A failed write is reported and never stops the loop.

**Test:** planted secrets, home paths and private repository names never appear in a record; every reply has exactly one record; a full disk does not change the answer.

### R6 Safe

- **Allowlist.** The caller passes the actions it allows. The library cannot return any other.
- **Risk.** An action marked high (external, money, irreversible; § 13.6) is refused when the action is built, so it can never be ranked or chosen.
- **Human gates win.** A `needs-amr`, `agent:hold`, `blocked` or `jev:needs-human` label, a pin in `_data/work_queue.yml`, and the fleet pause are checked by the caller before it asks. A reply is not an approval.
- **Budgets.** A paid route runs only if the full cap of the call fits the existing `budget.jev` or `budget.loops`. There is no new budget.
- **Fallback.** Off, timeout, error, invalid answer or no confident route all mean the loop does what it does today.
- **Off switch.** `_data/fleet.yml` `jev.typed.mode` is `off` or `shadow`. `off` makes no call and reads no model, and is what an absent setting means. The fleet switches in § 17 win over it. A `decide` mode does not exist; phase 6 adds it, for one question at a time, in a gated change.
- **Untrusted text.** Pull-request text can be written by anyone. A question's encoder passes features, not free text, unless its eval set includes hostile inputs.

**Test:** for each failure above, the loop's result equals its result without JEVV; a high-risk action cannot be constructed; `off` performs no network call.

### R7 Pluggable

The model behind a question can be replaced by changing settings, never code. Every model route speaks one request, System One (`POST /v1/systemone`), which returns a probability for each allowed answer. One setting, `jev.typed.model`, names the pin that answers.

| Route | Status | Source of probabilities |
| --- | --- | --- |
| Rules | Phase 4a | Policy, or the class's recorded success rate |
| A decision model on the node, served by Ollama | Client built; off until a model is pinned | Native, one per allowed answer |
| The same through llama.cpp's server | Refused until the server can prove which weights it serves (§ 30.3) | The same |
| A hosted System One provider, such as TypeSafe | Refused in code | The same (vendor claim) |
| Claude, or any chat model | Not a route: a chat reply carries no probability | None |

Providers are interchangeable in code, not in trust: each needs its own calibration and shadow period (R2). No paid provider is required by any phase. Enabling a hosted one would need a maintainer decision, an entry in `ai_models.allowed` (§ 13.3), a credential that ADR 0017 decision 5 currently rules out, and a review of what fleet data leaves the machine (§ 13.8).

**Test:** one suite runs the client against a stand-in server that replies with two providers' published examples; it passes with no model installed. A pin that takes another request, an address off the node and an unpinned model are each refused.

### R8 Evaluated

Every loop that is valued has an evaluation first, following § 3.2.

- The result carries the period, the counts, the success range, the share of spend measured, and how each figure is known.
- Bulk closes are set aside, and an item two loops share is credited once.
- An evaluation names its period. When a source is past its freshness limit (`harness.sources`), the report says which one and by how much. The figures still hold for that period, and no direction is drawn from them.

**Test:** on a fixture with the 2026-12-19 closes, the scout's 59 count as undecided; an item with two loops' labels adds one accepted outcome to the chain; estimated spend never raises the measured share; a stale snapshot is named.

### R9 Compared

No loop gets a direction on its own figures alone.

- Every valuation includes "stop" and at least one more alternative from § 3.4, with full cost per accepted outcome, net gain, switching cost and payback.
- An assumed alternative can lead to `Try` and never to `Switch`.
- The advice names the best alternative, the reason, and the input value at which it would flip.
- Each piece of advice goes to the library's ledger (§ 35.9) and is later checked against what happened.

**Test:** one fixture per row of the direction table gives that row's word; a cheaper alternative below the floor is not advised; removing the alternatives raises an error and gives no advice; running it changes no switch, label, budget or file outside its own report and ledger.

### R10 Served

Both halves are reached through one API, on the console that already runs on the x870e node.

- `GET /api/jevv/loops` returns the evaluations. It never calls a model.
- `GET /api/jev` says whether a typed question would be answered now, and why not.
- `POST /api/jev/v1/systemone` takes and returns the System One request, so the caller needs no hub code and does not know which provider answered.
- The command line runs the same code, so a machine that is not the node loses only the model.
- No answer has a status of its own: `400` for a wrong request, `502` for an answer nobody offered, `503` when nothing answers. The caller then keeps its own rule.

**Test:** each status from its cause; every route behind the console's token; the document is the same on the command line and over HTTP.

### R11 Directed

Every transaction gets one answer to two questions: who should act next, and which skill fits.

- **Covered:** a prompt, a command or other tool call with its output, a failed CI run, and an open issue.
- **Takers, cheapest first:** carry on, wait, re-run, one known command, an agent (fast, standard or deep), a person.
- **Rules only.** No model is asked, and the existing CI and issue classifiers are reused.
- **Skills** come from the registered skills' own files.
- **Every decision is recorded and few are spoken.** The record holds no text of a prompt, a command or an output.
- **It never slows or changes work.** The hook stays inside the hub's 50 ms budget, and any error in it is silent.
- **Coverage is stated.** Isolated loop runs, sessions in other repositories and plain terminals are outside it.

**Test:** past sessions replay with no transaction left undecided and no text in a record; the CI rules hold their floor on `test/evals/jevv-direction/`; the hook's own time is under 50 ms; a planted secret reaches no record. The results on unseen cases are in [JEV.md](../JEV.md#how-it-was-tested).

## 6. Public API

A sketch to agree the shape, not library code. What is built is in [`tools/jev/value/`](../../tools/jev/value/evaluate.py) and [`tools/jev/typed/`](../../tools/jev/typed/questions.py), and it is described in [JEV.md](../JEV.md#typed-decisions). Its questions use the names of the System One request (`Noul`, `Choice`, `Score`), and it has no router yet. All three blocks were checked with `mypy --strict` for Python 3.12.

### 6.1 Evaluating and valuing a loop

```python
# tools/jev/value: evaluation in, valuation and advice out (types only)
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Protocol

type Maybe = Decimal | None  # None means unknown, and is never read as zero
type Known = Literal["measured", "replayed", "assumed"]


class Direction(StrEnum):
    DEFINE = "define"
    MEASURE = "measure"
    SWITCH = "switch"
    TRY = "try"
    STOP = "stop"
    SLOW = "slow"
    GROW = "grow"
    KEEP = "keep"


@dataclass(frozen=True, slots=True)
class Range:
    low: Decimal
    high: Decimal


@dataclass(frozen=True, slots=True)
class ValueCard:
    loop: str
    purpose: str
    accepted_outcome: str
    worth_usd: Maybe
    minutes_per_output: Maybe
    upkeep_hours: Maybe
    loss_usd: Maybe
    success_floor: Maybe
    set_by: Literal["maintainer", "agent"]


@dataclass(frozen=True, slots=True)
class Evaluation:
    subject: str
    start: date
    end: date
    filed: int
    accepted: int
    rejected: int
    stale: int
    undecided: int
    bulk_closed: int  # part of undecided
    success: Range | None
    model_usd: Maybe
    spend_measured: Decimal  # share of model_usd, 0 to 1
    known_by: Known


@dataclass(frozen=True, slots=True)
class Alternative:
    name: str
    evaluation: Evaluation
    switching_usd: Maybe


@dataclass(frozen=True, slots=True)
class Valuation:
    subject: str
    unit_cost_usd: Maybe  # also the break-even worth
    net_usd: Range | None
    cash_usd: Maybe
    missing: Sequence[str]
    policy_digest: str


@dataclass(frozen=True, slots=True)
class Advice:
    direction: Direction
    reason: str
    best_alternative: str | None
    payback_months: Maybe
    flips_when: str | None


class LoopValuer(Protocol):
    def value(self, card: ValueCard, evaluation: Evaluation) -> Valuation: ...
    def advise(self, card: ValueCard, current: Evaluation, alternatives: Sequence[Alternative]) -> Advice: ...
```

### 6.2 Asking a typed question

```python
# jev_typed: the public surface (types only)
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Protocol

type Features = Mapping[str, str | int | bool]
type RouteName = Literal["rules", "cache", "local", "larger", "person"]
type Reply[T] = Answered[T] | Abstained


class Other(StrEnum):
    OTHER = "other"


class InvalidAnswer(ValueError): ...


@dataclass(frozen=True, slots=True)
class BoolQuestion[S]:
    id: str
    version: int
    text: str
    encode: Callable[[S], Features]


@dataclass(frozen=True, slots=True)
class ChoiceQuestion[S, C: StrEnum]:
    id: str
    version: int
    text: str
    options: type[C]
    encode: Callable[[S], Features]


@dataclass(frozen=True, slots=True)
class ScoreQuestion[S]:
    id: str
    version: int
    text: str
    levels: Sequence[str]
    encode: Callable[[S], Features]


@dataclass(frozen=True, slots=True)
class Limits:
    deadline: timedelta
    usd: Decimal


@dataclass(frozen=True, slots=True)
class Cost:
    usd: Decimal
    source: Literal["none", "local", "reported", "estimated"]


@dataclass(frozen=True, slots=True)
class Answered[T]:
    value: T
    distribution: Mapping[T, float]
    confidence: float
    route: RouteName
    latency_ms: float
    cost: Cost
    decision_id: str


@dataclass(frozen=True, slots=True)
class Abstained:
    reason: Literal["off", "low_confidence", "other", "over_budget", "timeout", "backend_error"]
    needs_person: bool
    decision_id: str


class Router:
    def ask_bool[S](self, q: BoolQuestion[S], state: S, limits: Limits) -> Reply[bool]: ...
    def ask_choice[S, C: StrEnum](self, q: ChoiceQuestion[S, C], state: S, limits: Limits) -> Reply[C | Other]: ...
    def ask_score[S](self, q: ScoreQuestion[S], state: S, limits: Limits) -> Reply[int]: ...
    def record_result(self, decision_id: str, observed: str | bool | int, source: str) -> None: ...


@dataclass(frozen=True, slots=True)
class Raw:
    weights: Mapping[str, float]
    model: str
    cost: Cost


class Backend(Protocol):
    name: RouteName

    def answer(self, text: str, features: Features, options: Sequence[str], limits: Limits) -> Raw: ...


@dataclass(frozen=True, slots=True)
class Action[A]:
    key: A
    p: float
    risk: Literal["low", "medium"]  # a high-risk action has no spelling here
    benefit_usd: Decimal | None
    money_usd: Decimal | None
    waiting_hours: Decimal | None
    human_hours: Decimal | None
    loss_usd: Decimal | None


@dataclass(frozen=True, slots=True)
class Ranking[A]:
    order: Sequence[tuple[A, Decimal]]
    unranked: Mapping[A, str]
    policy_digest: str


class Valuer(Protocol):
    def rank[A](self, actions: Sequence[Action[A]]) -> Ranking[A]: ...
```

The first use case, in shadow. The rule's tier is what runs, whatever the reply says.

```python
# the hub's side: one question, and shadow advice beside the rule
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from jev_typed import Abstained, Answered, BoolQuestion, Features, Limits, Router


@dataclass(frozen=True, slots=True)
class ConflictShape:
    files: int
    hunks: int
    lines: int
    kinds: frozenset[str]


def features(s: ConflictShape) -> Features:
    return {"files": s.files, "hunks": s.hunks, "lines": s.lines, "kinds": ",".join(sorted(s.kinds))}


TIER1_FINISHES = BoolQuestion[ConflictShape](
    id="conflict.tier1-finishes",
    version=1,
    text="Will tier 1 resolve this conflict and pass the repository's own checks?",
    encode=features,
)


def advise(router: Router, shape: ConflictShape, rule_tier: str) -> tuple[str, str]:
    reply = router.ask_bool(TIER1_FINISHES, shape, Limits(deadline=timedelta(milliseconds=500), usd=Decimal(0)))
    match reply:
        case Answered(value=True):
            return rule_tier, "advice: start at tier 1"
        case Answered():
            return rule_tier, "advice: start above tier 1"
        case Abstained(reason=why):
            return rule_tier, f"no advice: {why}"
```

Passing a plain dictionary as the state, or reading `reply.value` without handling the abstention, fails the type check.

## 7. Data model

**For loops.** Three record types, all built from data the hub already keeps:

| Record | Holds | Where |
| --- | --- | --- |
| Value card | The fields of `ValueCard`, plus the alternatives to compare and a review date | `_data/jevv/cards.d/<loop>.yml`, changed by pull request (§ 35.4) |
| `loop-evaluation/v1` | The fields of `Evaluation`, the five KPIs, and the digest and age of every source | Rebuilt on demand, never edited |
| `loop-valuation/v1` | `Valuation` and `Advice`, the policy digest, every skipped input, and later the actual result | The library's hash-chained ledger (§ 35.9) |

`_data/` is public, so a private repository's figures appear only inside totals. A loop and each of its alternatives is one item in the planned `jevv-items/v1` contract (§ 35.2), so no second contract is needed.

**For typed decisions.** Two append-only record types, one JSON object per line, in `.fleet/typed/` (git-ignored, readable by the owner only).

| `typed-decision/v1` field | Holds |
| --- | --- |
| `decision_id`, `asked_at` | A random id and a UTC time |
| `question`, `question_version`, `question_sha256` | What was asked, exactly |
| `caller`, `run_id`, `repo` | Which loop and run; `repo` is `private` for a private repository |
| `input_sha256`, `features` | Digest of the state, and the allowlisted plain features |
| `options`, `raw`, `calibrated`, `confidence`, `basis` | The options, both distributions, the confidence, and `policy` or `estimate` |
| `routes` | One entry per route tried: name, model and digest, latency, cost and its source, result, threshold |
| `answer` or `abstained` | The reply |
| `fallback`, `mode`, `acted_on` | What the existing rule said, `shadow` or `decide`, and which one the loop used |
| `ranking`, `policy_sha256`, `skipped` | The value advice, the policy it used, and every action left unranked with its reason |

| `typed-result/v1` field | Holds |
| --- | --- |
| `decision_id`, `recorded_at` | The decision it belongs to, and when |
| `observed` | What happened, in the question's own type |
| `source` | `checks`, `merged`, `person` or `expired` |
| `excluded` | A reason when the result says nothing about the decision, such as a failed push credential |

The value step's hash-chained ledger required by § 35.9 is the `jevv` library's own (FREDGAR-031). A decision record refers to it and does not copy it.

**Why the current ledger cannot serve.** `_data/jev_resolutions.yml` keeps one row per pull request, naming the last tier. A tier that failed on the way survives only inside the `reason` text, cut at 400 characters. Calibration needs one row per tier tried.

## 8. Success measures

| Measure | Target | How it is measured | Data | Baseline |
| --- | --- | --- | --- | --- |
| Loop spend that can be valued | 90% or more has a measured cost and a recorded outcome | Spend with both ÷ all spend of the hub's AI loops | `_data/ai_usage.yml` and `dash learn` | 69% (measured, § 3.6) |
| Loops with a purpose and a worth | Every loop above $5 a month | Cards with both ÷ such loops | `_data/jevv/cards.d/` | 0 (measured) |
| Prediction against result | Actual unit cost falls inside the predicted range for 80% or more of loops | Compare each month's advice with the next month's evaluation | The valuation ledger | None: nothing is predicted today |
| Advice worth reading | The maintainer acts on, or gives a reason against, 80% or more of it | The note beside each piece of advice | The valuation ledger | None |
| JEVV's own return | Savings confirmed later exceed its running and reading cost | JEVV's own value card, by the same formula | The valuation ledger | None; § 3.7 gives the ceiling on model savings |
| Latency, rules and cache | p95 under 500 ms, and under 5 ms in practice | Timer around `ask_*`, including the log write | 1,000 or more calls on the node | Tier classifier alone: p50 0.035 ms, p95 0.068 ms (measured, 20,000 synthetic inputs, this node) |
| Latency, local route | p95 under 500 ms with the model loaded; cold starts reported apart | Same timer | 200 or more calls on the node | Mean 1.3 s per merge-judge call at about 108 output tokens, and 0.5 s per intake call at 13 (measured, [EVALS.md](../EVALS.md), 2026-12-08). **No p95 exists yet**, so this target is at risk |
| Cost per decision | 40x or more below asking a frontier model every time | (All routes' cost ÷ decisions) against one single-turn call to the `deep` class model with the same features | The decision log, priced from the hub's own price table | $0.0012 per decision for Opus 5.5 at 241 tokens in and 13 out (measured tokens, list price) |
| Calibration error | 0.05 or less on unseen cases, judged only at 600 or more cases | Expected calibration error, ten equal bins, on held-out cases, with a bootstrap interval; Brier score beside it | Replayed and live cases, split by repository and date | The class's plain success rate as the forecast |
| Decision quality | No worse than the current rules on the same cases | Conflicts finished without a person, and spend per finished conflict; paired comparison with a 95% interval | Replay first, then shadow | The rule's first pick finished 4 of 7 pull requests, and 79% of spend went to the other 3 (measured, this node, 2026-11-30) |
| Results recorded | 90% or more of decisions within 14 days | Decisions with a `typed-result` ÷ all decisions | The decision log | None: today a skipped or deferred conflict leaves no row |

The first five rows measure the evaluator. The rest measure the typed library, and matter only if phase 4 is built.

**Three things the evidence says about the typed library's targets**

1. **40x leaves very little room for a frontier model.** At the same token count, Haiku 5.5 is exactly 40x cheaper than Opus 5.5 by list price ($0.10 and $0.50 against $4 and $20 per million tokens). So sending everything to Haiku only just meets the target. With $0 metered routes doing the rest, at most 2.5% of decisions may reach Opus.
2. **0.05 cannot be judged on a small sample.** In a simulation of a perfectly calibrated forecaster, 200 cases passed the 0.05 test only 37% of the time, 400 cases 81% and 600 cases 96% (measured, 1,500 trials each, ten bins, probabilities between 0.5 and 1 and mostly high). Below 600 cases the report gives the interval and no verdict.
3. **$0 metered is not free.** The local route's energy is reported beside it (§ 30.4). The merge judge used about 0.11 Wh per model call (measured, GPU only).

**What the vendor claims.** TypeSafe's launch post states 70 to 500 ms responses and "40x-200x faster". Its home page states 193.6x faster and 444.6x cheaper on its own workflows, while the demo on the same page works out to about 75x and 171x (vendor claims, [typesafe.ai](https://typesafe.ai) and [launch post](https://typesafe.ai/blog/introducing-system-one-models-and-jev), read 2026-12-24). It publishes no calibration error on the pages read. These set the ambition here and are not evidence for JEVV.

## 9. Is there enough past data?

**To value loops: partly.** Four of the six loops in § 3.6 have both a cost and outcomes. The missing pieces are a person's time per output, the worth of an outcome, and any result for the two review loops. New outcomes will not arrive while the loops are off, so the first valuation looks back.

**To calibrate the typed library on conflict tiers: no.** What exists, all measured on 2026-12-24:

| Source | Holds | Usable for |
| --- | --- | --- |
| `_data/jev_resolutions.yml` (CI) | 2 rows, 1 pull request, both a failed push credential | Nothing: neither says whether the resolution was right |
| This node's local ledger | 9 rows, 7 pull requests, all from 2026-11-30: tier 1 finished 2 of 2, tier 2 finished 2 of 5, the local shadow 0 of 2 | A first baseline, not calibration |
| The maintainer's Mac | Not readable from here. [JEV.md](../JEV.md) reports 0 of 6 conflicts resolved for $2.71, since traced to checks that already failed on `main` | To collect in phase 4b |
| `test/evals/jev-classify/` | 31 cases | The rule's own expected answers, so it cannot show the rule wrong |
| Git history | **561 conflicted merges** among 3,454 two-parent merges in 44 repositories, 406 of them since 2026-10-29 | The conflict and its accepted resolution, but not which tier would have managed it |

The history count comes from re-merging every past merge in memory (`git merge-tree`) and classifying the conflicts with JEV's default rules: 17 tier 0, 289 tier 1, 233 tier 2, 22 tier 3. Another 30 merges could not be re-run. It ignores each repository's own `.gitattributes`, so the split is approximate. 126 of the 561 fall on one day, 2026-11-18, so cases must be split by repository and date or near-copies will leak into the test set.

**How to collect the rest, without metered spend**

1. **Tier 0:** replay all 561. It is a script, so each case gets a real yes or no.
2. **The local tier:** replay the 289 tier-1-sized cases on the pinned model. At the recorded average that is about 11 hours and 3.6 kWh of GPU time (derived from measured). It runs in batches, when the maintainer agrees to the node's time.
3. **Tiers 1 and 2:** collect only from live runs, one record per tier tried. Until 8 results exist for a class, the answer is "not enough evidence", as `learning.min_resolved` already says.
4. **A resolution counts as correct** when it passes `validate()` and either matches the accepted merge or is judged to keep both sides. A sample is checked by hand.

Replaying tiers 1 and 2 on the hosted models would cost roughly $85 at recorded averages and at most $422 at the per-attempt caps, against a $10 monthly budget. This plan does not propose it.

## 10. Repository or incubation

The part that would move is kept standalone either way: the question types and checks import nothing from the hub (a test holds this), and the hub's own questions live outside them.

|  | New repository now | Incubate in `tools/jev/`, split later |
| --- | --- | --- |
| Cap (§ 22) | 37 of 42, but needs a paired consolidation in the same request | Nothing needed |
| § 35.11 | Says `jevv` creates no repository; needs an amendment | Complies |
| How the hub would use it | § 35.3 allows vendoring the fredgar-ai library only, and "does not extend to any other spoke code without its own amendment"; amendments are frozen until 2027-01-31 | A plain import |
| First user | In another repository, so every interface change is two pull requests | Beside it |
| Upkeep | Its own CI, kits, releases and docs, before a second user exists | The hub's |
| Risk | A public interface fixed before it has been used | Hub code leaking in; an import test prevents it |
| Cost to change later | Folding a repository back is a consolidation | Move the directory with its history; the API stays |

**Recommendation: incubate.** The evaluator goes to `tools/jev/value/` with its arithmetic in fredgar-ai's `jevv/`, which is where § 35.2 already puts them. The typed library goes to `tools/jev/typed/`. Split the typed library out only when all of these hold: two loops use it, one of them outside the hub; its API has gone 60 days without a breaking change (_target_); § 35.3 and § 35.11 have been amended; and the maintainer has named the repository to consolidate.

## 11. Names

| Name | What it is |
| --- | --- |
| **JEV** | The hub's agent logic engine, `tools/jev/` ([JEV.md](../JEV.md)). It has no recorded expansion |
| **`jevv`** | The value layer in constitution § 35, and the planned library in fredgar-ai |
| **JEVV** | This proposal: the `jevv` value layer applied to loops, with JEV's typed decisions as one source of cheaper alternatives |
| **TypeSafe Jev** | An unrelated commercial model. ADR 0008 already asks for the full name in documents |
| `judge` | Taken: `tools/jev/judge.py` is the merge-intent judge |
| `decisions` | Taken: the decision index of what waits on the maintainer |

One extra letter separates an engine, a library and a proposal, and a vendor's product shares the first three letters. **Recommendation:** use `jevv` for the evaluator and its library, as § 35 does, and `jev-typed` (`tools/jev/typed/`) for the typed library, so nothing that calls a model is named `jevv`. "Judge, Execute, Verify, Value" is the proposed reading of the letters and changes nothing in § 35.

## 12. Risks

| Risk | Sign | Response |
| --- | --- | --- |
| The worth of an outcome is a guess | Advice flips when the worth moves a little | Report break-even first, show the flip value, and let only the maintainer set a worth |
| Bookkeeping looks like failure | Many outputs closed at once | R8's bulk-close rule; both rates shown |
| A loop learns to look good | Success rises while worth does not, as when a loop files only easy items | Worth is set per purpose, not per item; a person still judges each result (§ 12); no loop sets its own card |
| Savings that are not cash | A saving is quoted while the subscription is flat | The three prices are always shown apart (§ 3.3) |
| No new outcomes while the loops are off | The latest decided outcome is over 30 days old | Value past periods; one loop at a time comes back, if the maintainer turns it on |
| JEVV costs more than it saves | Its own card shows a net loss | Stop after phase 1 (§ 3.7) |
| Too few results to calibrate | Under 600 held-out cases | Report intervals, stay on class success rates, do not promote |
| The local model adds nothing | It does not beat the class success rate on unseen cases | Stop at phase 4c's exit; phase 5 runs on rules and rates |
| The local route misses 500 ms | p95 from phase 4c's first step | A smaller decision model (0.6B to 4B exist), or drop the route |
| The shared request changes or splits | A provider's answer stops parsing | One file knows its shape; an answer that does not parse is no answer |
| Confident and wrong | Calibration error rises, or a wrong answer in the high band | That band returns to shadow |
| Replay flatters the design | Replay and shadow disagree | Shadow decides; the replay only opens the door to it |
| Value inputs are guesses | Rankings flip when an input moves | Report the flip point; unknown stays unknown |
| `jevv` is never built in fredgar-ai | FREDGAR-027 to 029 still planned; the follow-up issues #1206, #1211 and #1215 were closed as not planned on 2026-12-18 | Phase 2 waits; phase 1 does not depend on it and is useful alone |
| Names confuse readers and agents | Wrong module cited | § 11, and one line in [JEV.md](../JEV.md) at phase 1 |
| Hostile text steers an answer | An injected case changes an answer | Features only; hostile cases in the eval set; the answer can only be a listed option |
| Advice becomes noise | It speaks on more than 1% of transactions, or is wrong more often than right | Remove the rule or cue; the replay and the eval set show which one |
| The record reveals a session | A value in it that is not a class, a size, a digest or a time | The replay checks every field; the file is owner-only and never committed |
| It adds work in progress during the flow freeze | Open pull requests near the limit | One phase at a time, each through `tools/flow.py gate` |

## 13. Alternatives considered

| Alternative | For | Against | Verdict |
| --- | --- | --- | --- |
| **Extend `tools/jev/` in place**, adding fields to `classify.py` and `judge.py` | Least code; no new package | Each loop grows its own confidence, log and thresholds, which is today's problem; cannot be split out | Rejected as the design, kept as the location |
| **TypeSafe's API** | Native distributions; low price ($0.042 per million input tokens from 2027-01-01, half that before; vendor claim) | A vendor credential ADR 0017 decision 5 rules out; fleet data leaves the machine; no published calibration error; early access | Not used. Its request format is (R7) |
| **Claude for every question** | Already authenticated | Fails the 40x target by definition; seconds per call through the command line; no native probabilities | Not a route (R7) |
| **The LangChain kit** ([ADR 0024](../adr/0024-langchain-in-the-harness.md)) | Pinned local calls with run records already work | A model adapter, with no confidence, cascade or decision log | Not used: it returns text, not probabilities (ADR 0036) |
| **RouteLLM, FrugalGPT, MAPIE** | Published routing and threshold methods | Built to route between chat models, or needing a training stack the hub does not carry | Borrow the methods, as the brief recommends |
| **Only correct `dash learn`** | The cheapest option: outcomes, ranges and a replay test exist, and it already has a place for cost per landed output | No worth, no alternatives, no payback, no ledger; works per loop and repository, not per decision | **Chosen as phase 1.** Going further needs a reason (§ 3.7) |
| **Budgets and KPI thresholds only** (§ 29) | Already running | A budget says what a loop may spend and a KPI how often it succeeds. Neither says whether the result is worth it, or compares it with anything | Kept as inputs |
| **A spreadsheet, once** | No code | Goes stale, cannot be tested, and leaves no record of what was predicted | Good enough for the first restart review if phase 1 is late |
| **Do nothing** | No work in progress added | Choices stay unmeasured, and failed attempts keep their share of spend | The fallback at every phase exit |

**Build or adopt (§ 10.8):** adopt the published formulas, the brief's patterns and the existing estimate; build the types, the cascade and the log, because they must read the hub's rules and run on the standard library.

## 14. Decisions for the maintainer

The maintainer accepted the recommendations on 2026-12-24 and added a condition: both halves are reached through an API that no provider owns, or that runs on the x870e node (R7, R10). The sixth item had no recommendation and is still open.

1. **Repository or incubation.** Decided: incubate, with the evaluator in `tools/jev/value/` and the typed library in `tools/jev/typed/`.
2. **Whether value may ever drive a decision.** Decided: not now. JEVV advises and the maintainer switches. After phase 5, decide on the conflict tier alone, from the written review.
3. **The name.** Decided: `jevv` for the evaluator, as in § 35, and `jev-typed` for the typed library, with the two readings in § 2.5.
4. **Any paid backend.** Decided: none.
5. **The first use.** Decided: the restart review of the six loops that are off now, ahead of conflict-tier selection.
6. **The numbers only the maintainer can set:** what one accepted outcome of each loop is worth, and how many minutes an output takes to read. **Open.** Until they are set, JEVV reports unit cost and break-even, and gives no net gain.

### Amendments it could need

None is proposed here, and none can be filed before 2027-01-31 (§ 36.4) without the maintainer's exception.

| If the maintainer wants                           | It changes                                  |
| ------------------------------------------------- | ------------------------------------------- |
| Value to drive loops beyond the conflict tier     | § 35.1, § 35.6, FR161                       |
| JEVV to flip a switch or change a schedule itself | § 35.1, § 17                                |
| Everything named JEVV to include model routes     | § 35.7, NFR35                               |
| JEVV in its own repository, used by the hub       | § 35.3, § 35.11, and a § 22.2 consolidation |
