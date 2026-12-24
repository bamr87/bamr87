# PRD — JEVV: a typed decision library the agent loops ask for direction

> Proposal for JEVV: a typed decision library that agent loops ask for direction, with confidence, a cheapest-first cascade, a decision log and advisory value ranking. Design only.

- **Status:** Draft / proposed. Nothing here is implemented, and no live loop changes. Merging this file approves no phase: the scope is settled in phase 0.
- **Plan:** [JEVV-PLAN.md](JEVV-PLAN.md), phases 0 to 6. Requirements are called R1 to R7 here. They get ids, a feature entry and a roadmap entry only after the maintainer approves the scope.
- **Governing rules:** [constitution](../constitution.md) § 35 (value is advisory), § 22 (repository cap), § 36 (flow and freeze), § 13 (evals and risk tiers) and § 30.3 (local models); [ADR 0017](../adr/0017-withdraw-typed-decision-gates.md) decision 5 (the terms for a new typed-decision design).
- **Existing requirements it would serve:** FR86, FR87 and NFR17 (typed decisions); FR161, FR162 and NFR35 (the value layer).

**How numbers are marked.** _Measured_ means taken from this repository's files or from a command run on 2026-12-24, with the source named. _Vendor claim_ means published by TypeSafe AI and not reproduced here. _Target_ means proposed and not yet achieved. A figure worked out from others carries the marks of its inputs, and an input made up to show the arithmetic is marked _example_. Settings, such as a budget cap, cite their file. All model costs are API-equivalent (estimate).

## 1. Summary

An agent loop makes many small choices: which tier should try this conflict, is this failure flaky, is this issue ready. Today each choice is a fixed rule or is buried inside a long model session. No loop can say how sure it is, and only a few can say later whether the choice was right.

JEVV is a small typed library a loop calls with a question and a state. It returns an answer with a probability distribution and a confidence, or it abstains and the loop keeps its existing rule. It tries the cheapest route first, logs every decision, and joins each one to what happened afterwards. A separate value step ranks the allowed actions by what they are worth and what they cost.

**Recommendation:** build it inside `tools/jev/`, split-ready, with conflict-tier selection as the first use case, in shadow. Do not create a repository now. Keep value advisory until shadow results exist.

**What to expect from it.** The first use case will not save decision money, because the rule that picks a conflict tier today already costs $0 and takes well under a millisecond (measured, § 8). The saving to look for is in failed attempts and handoffs. On this node's ledger, $1.42 of the $1.80 spent on conflicts went to attempts that ended with a person anyway (measured, n = 7 pull requests).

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
| Money for human time and CI minutes | The rate card | [`_data/engagement_rates.yml`](../../_data/engagement_rates.yml) |
| Valuation math | **Planned, not built.** Amendment 0042 points to a `jevv/` library in fredgar-ai, and that repository holds only its amendment record and planned features FREDGAR-027 to FREDGAR-031. What exists there is `finance_formulas.py` (present value, NPV, payback) inside the Django app, which § 35.2 does not let the hub import | [fredgar-ai](https://github.com/bamr87/fredgar-ai) |

### 2.4 The repository count

The account holds **37 of 42** repositories (measured 2026-12-24 from the maintainer's GitHub login: 36 public, 1 private, 1 of them archived). There is room under the cap, but room is not enough: § 22.2 asks every new repository to be paired with a consolidation in the same request, and § 35.11 says `jevv` creates no repository.

### 2.5 One conflict to settle: what the word `jevv` covers

The repository already defines the name, more narrowly than this proposal uses it. In § 35, `jevv` is the **value layer** for JEV: a pure valuation library plus the hub code around it. It is not written as an acronym anywhere, so "Judge, Execute, Verify, Value" is new.

The difference matters because § 35.7 and NFR35 say the `jevv` path "makes no model call, runs no eval". R2 and R3 need both. This PRD follows the existing definition:

- **JEV** asks, routes, calibrates and logs. Model routes live here, under § 13 and § 30.3.
- **`jevv`** (lower case) stays exactly what § 35 says: the value step. It receives probabilities as plain numbers and calls no model. A test enforces that (R4).
- **JEVV** (upper case) is the name for the two together.

If the maintainer reads § 35.7 as covering everything called JEVV, then phase 3 needs an amendment first, and phases 1, 2 and 4 can still proceed.

## 3. Users and use cases

| User | Asks | Gets |
| --- | --- | --- |
| The conflict engine (first) | Will tier 0, tier 1 or tier 2 finish this conflict? | A probability per tier, and the cheapest expected way to finish |
| The issue pipeline (later) | Is this issue ready to implement? | Yes, no or `other`, with a confidence |
| The fleet doctor (later) | Is this failure flaky, real or an outage? | One of a closed list, or `other` |
| The maintainer | Which decisions were wrong, and what did they cost? | A calibration and cost report from the log |
| A loop author | How do I add a question? | A typed declaration, an encoder and an eval set |

**The first question is a set of yes/no questions, not one four-way choice.** An attempt shows whether _that_ tier finished. It never shows whether another tier would have. So each attempt can label "will tier _t_ finish this?" and cannot label "which tier is best?". The value step then turns the per-tier probabilities into a ranking.

## 4. Goals and non-goals

**Goals:** typed questions and answers; confidence that means something; the cheapest sufficient route; a record of every decision and its result; advice ranked by value; one package that any loop can call and that can move to its own repository later.

**Non-goals**

- Not a reproduction of TypeSafe's Jev model, and not a model at all. The savings come from calls that are not made.
- Not an executor. "Execute" in the name is the loop acting on an allowed action; the library only returns an answer.
- Not a gate on CI, tests or merges. No test is skipped and no check is lowered by an answer.
- Not a replacement for `classify.py`, the review gate (§ 12) or the maintainer's order in `_data/work_queue.yml`.
- Not a ranking of content, people or market positions (§ 35.8, § 35.12).

## 5. Requirements

### R1 Typed

A question is `bool`, `choice` or `score`, declared once with an id and a version. Input is a typed state; output is a typed reply.

- A `choice` always carries an `other` member that the library adds. `other` is never acted on; it goes to the next route or to a person.
- An answer outside the declared options, a distribution that does not sum to 1 within 0.001, or a missing option raises `InvalidAnswer`. It is never coerced to the nearest option. At the loop's edge the exception becomes "keep the existing rule", with the error logged.
- An abstention is a different type from an answer, so code that forgets to handle it does not type-check.

**Test:** the package passes `mypy --strict` with no ignores; a negative file (wrong state type, unhandled abstention) must fail to type-check; property tests feed malformed distributions and expect `InvalidAnswer` every time. The hub configures no Python type checker today (measured: the only mentions are in reference templates), so phase 1 adds one.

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

The value step ranks the actions the caller allows. For action _a_ with calibrated probability _p_:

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

**Test:** golden examples, including this one; an unknown input is never ranked; the same inputs and policy give byte-identical output; an import check fails if the value step can reach a route, a network client or a model.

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
- **Off switch.** Each question has a mode in `_data/fleet.yml` `jev.typed`: `off`, `shadow` or `decide`. The default is `off`, which makes no call and reads no model. The fleet switches in § 17 win over it, and moving a question to `decide` is a gated change (phase 6).
- **Untrusted text.** Pull-request text can be written by anyone. A question's encoder passes features, not free text, unless its eval set includes hostile inputs.

**Test:** for each failure above, the loop's result equals its result without JEVV; a high-risk action cannot be constructed; `off` performs no network call.

### R7 Pluggable

A route is anything that implements one small `Backend` interface.

| Backend | Status in this plan | Source of probabilities |
| --- | --- | --- |
| Rules | Phase 1 | Policy, or the class's recorded success rate |
| Local pinned model (`qwen3-8b-cc`) | Phase 3, node only | Token probabilities over the listed options if the node's server returns them, otherwise the share of repeated answers. To confirm in phase 3 |
| Claude (exact ids in `ai_models.allowed`) | Interface only; off | The command line returns no token probabilities, so stated confidence or repeated answers, then calibration |
| TypeSafe Jev | Interface only; not built | Native distribution (vendor claim) |

Backends are interchangeable in code, not in trust: each needs its own calibration and shadow period (R2). No paid backend is required by any phase. Enabling TypeSafe's would need a maintainer decision, an entry in `ai_models.allowed` (§ 13.3), a credential that ADR 0017 decision 5 currently rules out, and a review of what fleet data leaves the machine (§ 13.8).

**Test:** one contract suite runs against every backend, using a fake server; the suite passes with no paid backend installed.

## 6. Public API

A sketch to agree the shape, not library code. Both blocks were checked with `mypy --strict` for Python 3.12.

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

Two append-only record types, one JSON object per line, in `.fleet/typed/` (git-ignored, readable by the owner only).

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
| Latency, rules and cache | p95 under 500 ms, and under 5 ms in practice | Timer around `ask_*`, including the log write | 1,000 or more calls on the node | Tier classifier alone: p50 0.035 ms, p95 0.068 ms (measured, 20,000 synthetic inputs, this node) |
| Latency, local route | p95 under 500 ms with the model loaded; cold starts reported apart | Same timer | 200 or more calls on the node | Mean 1.3 s per merge-judge call at about 108 output tokens, and 0.5 s per intake call at 13 (measured, [EVALS.md](../EVALS.md), 2026-12-08). **No p95 exists yet**, so this target is at risk |
| Cost per decision | 40x or more below asking a frontier model every time | (All routes' cost ÷ decisions) against one single-turn call to the `deep` class model with the same features | The decision log, priced from the hub's own price table | $0.0012 per decision for Opus 5.5 at 241 tokens in and 13 out (measured tokens, list price) |
| Calibration error | 0.05 or less on unseen cases, judged only at 600 or more cases | Expected calibration error, ten equal bins, on held-out cases, with a bootstrap interval; Brier score beside it | Replayed and live cases, split by repository and date | The class's plain success rate as the forecast |
| Decision quality | No worse than the current rules on the same cases | Conflicts finished without a person, and spend per finished conflict; paired comparison with a 95% interval | Replay first, then shadow | The rule's first pick finished 4 of 7 pull requests, and 79% of spend went to the other 3 (measured, this node, 2026-11-30) |
| Results recorded | 90% or more of decisions within 14 days | Decisions with a `typed-result` ÷ all decisions | The decision log | None: today a skipped or deferred conflict leaves no row |

**Three things the evidence says about these targets**

1. **40x leaves very little room for a frontier model.** At the same token count, Haiku 5.5 is exactly 40x cheaper than Opus 5.5 by list price ($0.10 and $0.50 against $4 and $20 per million tokens). So sending everything to Haiku only just meets the target. With $0 metered routes doing the rest, at most 2.5% of decisions may reach Opus.
2. **0.05 cannot be judged on a small sample.** In a simulation of a perfectly calibrated forecaster, 200 cases passed the 0.05 test only 37% of the time, 400 cases 81% and 600 cases 96% (measured, 1,500 trials each, ten bins, probabilities between 0.5 and 1 and mostly high). Below 600 cases the report gives the interval and no verdict.
3. **$0 metered is not free.** The local route's energy is reported beside it (§ 30.4). The merge judge used about 0.11 Wh per model call (measured, GPU only).

**What the vendor claims.** TypeSafe's launch post states 70 to 500 ms responses and "40x-200x faster". Its home page states 193.6x faster and 444.6x cheaper on its own workflows, while the demo on the same page works out to about 75x and 171x (vendor claims, [typesafe.ai](https://typesafe.ai) and [launch post](https://typesafe.ai/blog/introducing-system-one-models-and-jev), read 2026-12-24). It publishes no calibration error on the pages read. These set the ambition here and are not evidence for JEVV.

## 9. Is there enough past data?

**No, not to calibrate on.** What exists, all measured on 2026-12-24:

| Source | Holds | Usable for |
| --- | --- | --- |
| `_data/jev_resolutions.yml` (CI) | 2 rows, 1 pull request, both a failed push credential | Nothing: neither says whether the resolution was right |
| This node's local ledger | 9 rows, 7 pull requests, all from 2026-11-30: tier 1 finished 2 of 2, tier 2 finished 2 of 5, the local shadow 0 of 2 | A first baseline, not calibration |
| The maintainer's Mac | Not readable from here. [JEV.md](../JEV.md) reports 0 of 6 conflicts resolved for $2.71, since traced to checks that already failed on `main` | To collect in phase 2 |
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

JEVV is designed as a standalone package either way: it imports nothing from the hub, and the hub's own questions live outside it.

|  | New repository now | Incubate in `tools/jev/`, split later |
| --- | --- | --- |
| Cap (§ 22) | 37 of 42, but needs a paired consolidation in the same request | Nothing needed |
| § 35.11 | Says `jevv` creates no repository; needs an amendment | Complies |
| How the hub would use it | § 35.3 allows vendoring the fredgar-ai library only, and "does not extend to any other spoke code without its own amendment"; amendments are frozen until 2027-01-31 | A plain import |
| First user | In another repository, so every interface change is two pull requests | Beside it |
| Upkeep | Its own CI, kits, releases and docs, before a second user exists | The hub's |
| Risk | A public interface fixed before it has been used | Hub code leaking in; an import test prevents it |
| Cost to change later | Folding a repository back is a consolidation | Move the directory with its history; the API stays |

**Recommendation: incubate**, at `tools/jev/typed/`. Split it out only when all of these hold: two loops use it, one of them outside the hub; its API has gone 60 days without a breaking change (_target_); § 35.3 and § 35.11 have been amended; and the maintainer has named the repository to consolidate.

## 11. Names

| Name | What it is |
| --- | --- |
| **JEV** | The hub's agent logic engine, `tools/jev/` ([JEV.md](../JEV.md)). It has no recorded expansion |
| **`jevv`** | The value layer in constitution § 35, and the planned library in fredgar-ai |
| **JEVV** | This proposal: JEV's typed decisions plus `jevv`'s value step |
| **TypeSafe Jev** | An unrelated commercial model. ADR 0008 already asks for the full name in documents |
| `judge` | Taken: `tools/jev/judge.py` is the merge-intent judge |
| `decisions` | Taken: the decision index of what waits on the maintainer |

One extra letter separates an engine, a library and a proposal, and a vendor's product shares the first three letters. **Recommendation:** keep JEVV as the project's name, and name the code `tools/jev/typed/` (package `jev-typed`), so no import, setting or command is called `jevv` except the value library. "Judge, Execute, Verify, Value" is the proposed reading of the letters and changes nothing in § 35.

## 12. Risks

| Risk | Sign | Response |
| --- | --- | --- |
| Too few results to calibrate | Under 600 held-out cases | Report intervals, stay on class success rates, do not promote |
| The local model adds nothing | It does not beat the class success rate on unseen cases | Stop at phase 3's exit; phases 4 and 5 run on rules and rates |
| The local route misses 500 ms | p95 from phase 3's first step | One-token answers, a smaller pinned model, or drop the route |
| Confident and wrong | Calibration error rises, or a wrong answer in the high band | That band returns to shadow |
| Replay flatters the design | Replay and shadow disagree | Shadow decides; the replay only opens the door to it |
| Value inputs are guesses | Rankings flip when an input moves | Report the flip point; unknown stays unknown |
| `jevv` is never built in fredgar-ai | FREDGAR-027 to 029 still planned; the follow-up issues #1206, #1211 and #1215 were closed as not planned on 2026-12-18 | Phase 4 waits; phases 1 to 3 do not depend on it |
| Names confuse readers and agents | Wrong module cited | § 11, and one line in [JEV.md](../JEV.md) at phase 1 |
| Hostile text steers an answer | An injected case changes an answer | Features only; hostile cases in the eval set; the answer can only be a listed option |
| It adds work in progress during the flow freeze | Open pull requests near the limit | One phase at a time, each through `tools/flow.py gate` |

## 13. Alternatives considered

| Alternative | For | Against | Verdict |
| --- | --- | --- | --- |
| **Extend `tools/jev/` in place**, adding fields to `classify.py` and `judge.py` | Least code; no new package | Each loop grows its own confidence, log and thresholds, which is today's problem; cannot be split out | Rejected as the design, kept as the location |
| **TypeSafe's API** | Native distributions; low price ($0.042 per million input tokens from 2027-01-01, half that before; vendor claim) | A vendor credential ADR 0017 decision 5 rules out; fleet data leaves the machine; no published calibration error; early access | Interface only |
| **Claude for every question** | Already authenticated | Fails the 40x target by definition; seconds per call through the command line; no native probabilities | One route, off by default |
| **The LangChain kit** ([ADR 0024](../adr/0024-langchain-in-the-harness.md)) | Pinned local calls with run records already work | A model adapter, with no confidence, cascade or decision log | Reuse behind `Backend` if phase 3 finds it fast enough |
| **RouteLLM, FrugalGPT, MAPIE** | Published routing and threshold methods | Built to route between chat models, or needing a training stack the hub does not carry | Borrow the methods, as the brief recommends |
| **Extend `fleetcore/learn.py`** | Outcome estimates and a replay test exist | Works per repository and per loop, not per decision | Reuse its estimate and replay |
| **Do nothing** | No work in progress added | Choices stay unmeasured, and failed attempts keep their share of spend | The fallback at every phase exit |

**Build or adopt (§ 10.8):** adopt the published formulas, the brief's patterns and the existing estimate; build the types, the cascade and the log, because they must read the hub's rules and run on the standard library.

## 14. Decisions for the maintainer

1. **Repository or incubation.** Recommended: incubate in `tools/jev/typed/`.
2. **Whether value may ever drive a decision.** Recommended: not now. Keep it advisory through phase 5, then decide on the conflict tier alone, from the written review.
3. **The name.** Recommended: JEVV for the project, `jev-typed` for the code, and `jevv` left to the value library. This includes confirming the reading of § 35.7 in § 2.5.
4. **Any paid backend.** Recommended: none.

### Amendments it could need

None is proposed here, and none can be filed before 2027-01-31 (§ 36.4) without the maintainer's exception.

| If the maintainer wants                       | It changes                                  |
| --------------------------------------------- | ------------------------------------------- |
| Value to drive loops beyond the conflict tier | § 35.1, § 35.6, FR161                       |
| Everything named JEVV to include model routes | § 35.7, NFR35                               |
| JEVV in its own repository, used by the hub   | § 35.3, § 35.11, and a § 22.2 consolidation |
