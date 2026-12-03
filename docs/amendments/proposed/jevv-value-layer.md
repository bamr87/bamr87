<!-- kit: governance v0.1.0 -->
# NEW — Value enters JEV as advisory input: time value, value vectors and velocity, with the valuation library vendored from its spoke

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-03
- **Proposed by:** Grok Bot (agent), at Amr's request on 2026-12-03: a new `jevv` repository idea building "a foundational factor of value into the decision making harness", then his picks 1 to 4 the same day
- **Ratified by:**
- **Affects:** constitution § 35 (new; extends § 10.8, § 10.9, § 12.3, § 13.6 to § 13.9, § 17, § 22, § 26 and § 29); requirements `FR-NEW:jevv-advisory-only`, `FR-NEW:jevv-vendored-parity`, `NFR-NEW:jevv-zero-spend`; features `HUB-NEW:jevv-vendored-core`, `HUB-NEW:jevv-advisor`, `HUB-NEW:jevv-adapters`
- **Supersedes:** none
- **Related:** [docs/JEV.md](../../JEV.md), [docs/ESTIMATION.md](../../ESTIMATION.md), [docs/ISSUE-PIPELINE.md](../../ISSUE-PIPELINE.md), [docs/PM.md](../../PM.md), [docs/WORK-BOARD.md](../../WORK-BOARD.md), [ADR 0009](../../adr/0009-agentic-efficacy-model.md), [ADR 0010](../../adr/0010-fleet-graph-and-outcome-learning.md); the proposed ADR `jevv-value-model` (docs/adr, numbered when filed); the fredgar-ai amendment `0004-jevv-valuation-toolkit` (a separate pull request in bamr87/fredgar-ai, ratified by its own merge); the draft Django amendment (§ 34 in its draft), which this one reads with (item 12); issue [#1047](https://github.com/bamr87/bamr87/issues/1047) (no new scheduled model spend)

## Context

JEV decides how to do work cheaply: its tiers send each conflict to the cheapest tier that can finish (`docs/JEV.md`). Nothing in the harness decides whether a piece of work is worth doing now, later or never, and nothing gives a docs fix, a security patch and a new feature one unit to compare. Four existing scorers each carry part of the answer and none carries time: the issue pipeline's priority score (`docs/ISSUE-PIPELINE.md`), the engagement estimator's cost model (`docs/ESTIMATION.md`), the PM review's priority checks (`docs/PM.md`) and the human's order in `_data/work_queue.yml`.

`jevv` adds the missing factor. Each work item gets a value vector (cash, cost, risk, option value, strategic fit, time-criticality); money-like parts are discounted for time; velocity (throughput, cycle time, value landed per week, burn against the weekly capacity) closes the loop between what was predicted and what happened. The models are standard (NPV, XNPV, IRR, discounted payback, profitability index, cost of delay, CD3, WSJF, expected value and value of information), applied in exact decimal arithmetic, with an append-only audit ledger and reconciliation.

Amr decided on 2026-12-03 that the pure library lives in `bamr87/fredgar-ai` as a Django-free subproject (`jevv/`) and that the fleet-specific glue lives in the hub at `tools/jev/value/`. The hub is the fleet's control plane and fredgar-ai is a spoke, so the hub must reach the library without calling into a spoke at run time. This amendment states how, and keeps the whole layer advisory.

## Amendment

Add constitution § 35:

> ## 35. Value is advisory input to JEV
>
> 1. **Advisory only** — `jevv` produces ranked, explained recommendations and nothing else. It never writes the Fleet project, a label, `_data/work_queue.yml`, a budget, a kill switch or a Fleet field; it never merges, releases, approves, spends, trades or opens a pull request. The human's order and the Fleet project win over any `jevv` rank (§ 9), and a `jevv` rank is not Amr's approval of anything.
> 2. **Two parts, one seam** — the **library** is a pure, standard-library Python package, `jevv`, hosted in `bamr87/fredgar-ai` under `jevv/`; it imports no Django, no hub path, no network client and no model. The **glue** lives in the hub at `tools/jev/value/`: adapters from hub data to the library's versioned file contract (`jevv-items/v1`), the policy and value cards in `_data/jevv/`, ledger files, JEV tier advice and every read-only surface. The valuation math is written once, in the library; the glue never re-implements it.
> 3. **The hub embeds a vendored, pinned snapshot, never a live link** — the hub consumes the library only as a copy of its source committed under `tools/jev/value/_vendor/jevv/`, with a `VENDOR.json` that records the source repository, the commit and a tree hash, and a parity check that fails a pull request when the copy and the record disagree. The hub never imports the library from a `projects/` submodule checkout, never installs it from git or an index at run time, and never needs a submodule updated or synced for `jevv` to run. A new snapshot arrives only by a pull request that updates the copy, the record and the contract tests together. The dependency runs hub to spoke (hub code depends on a snapshot of a spoke's library) and the content flows spoke to hub by pull request; this is the one sanctioned use of that direction and it does not extend to any other spoke code without its own amendment.
> 4. **Git holds the governed inputs** — the discount rate and method, the vector weights, the size-to-duration table, the presets and the value cards are git files in the hub (`_data/jevv/policy.yml`, `_data/jevv/cards.d/`), changed by pull request, never by a database or an admin form (§ 2, § 17). An unknown input is reported as unknown and never treated as zero. A card an agent wrote is labelled as agent-authored and calibrated against outcomes.
> 5. **Honest cost** — every dollar figure `jevv` shows is labelled "API-equivalent (estimate)" unless it is metered spend (§ 10.7). It reads the engagement estimator's rate card and actuals for the cost side and the harness budget for capacity; it keeps no second rate card and no second budget.
> 6. **Shadow-only JEV integration** — `jevv` may offer JEV a tier advice (the expected cost to finish at each tier, the observed success rate for that triage class, and a reason). JEV's `classify.py` stays authoritative and deterministic. JEV logs the advice next to its own decision; it does not act on it. Promoting any advice to a decision is a gated change under § 12.3 that Amr merges, after a written review of the shadow results; an agent never changes its own tier (§ 13.9).
> 7. **No spend** — the `jevv` path makes no model call, runs no eval and calls no paid API. It adds no scheduled workflow before its read surfaces exist; after that, any schedule is created and run through the harness console with a § 17 switch. Money-tier actions stay high risk (§ 13.6, § 13.7).
> 8. **No trading, no market data** — `jevv` is not investment advice and shares no code or data with fredgar-ai's market or trading work. Its library is held to the same line by fredgar-ai's own amendment.
> 9. **Deterministic and auditable** — the same inputs, policy and model versions give byte-identical output; the output names the input digest, the policy digest, each model's version and every input it had to skip. Every recommendation is appended to a hash-chained ledger; a closed period is never restated; a correction is a new record. The ledger carries no secret.
> 10. **Prior art first** — the library adopts the standard-library `decimal` module and the published CD3, WSJF and DORA definitions, uses numpy-financial, pyxirr and paretoset only as test oracles, and builds the rest; the record is the ADR `jevv-value-model` (§ 10.8).
> 11. **No new repository** — `jevv` creates no repository (§ 22). The library's home is an existing repository, and moving it to its own repository later needs a paired consolidation under § 22.
> 12. **Where it does not apply** — the layer reads Fleet work items, JEV triage and cost data. It does not rank content, people or market positions. The Django platform layer, if ratified, may show a read-only copy of a `jevv` report; it never edits the policy.
> 13. **Executor and rollout** — Claude Code implements (§ 26). The vendoring parity check and the library's import lint are warn-only until the first snapshot lands in the hub, then a hard failure. Any new agent or loop that uses `jevv` registers under § 29.

## Applicable repositories

| Repo | Role | How it is bound |
| --- | --- | --- |
| `bamr87/bamr87` (hub) | Glue, policy, cards, ledger, JEV integration, surfaces, vendored snapshot | This amendment |
| `bamr87/fredgar-ai` | Library home (`jevv/`, Django-free) | Its own amendment `0004-jevv-valuation-toolkit` (a separate pull request; this one does not bind it) |
| Any other repo | None | Out of scope; consuming the library elsewhere needs the same vendoring rule and its own record |

## Proposed ids

All provisional; JEV assigns the numbers when the pull request lands (amendment 0002).

| Placeholder | What it names |
| --- | --- |
| `HUB-NEW:jevv-vendored-core` | The vendored library snapshot and its parity check |
| `HUB-NEW:jevv-advisor` | The advisory value layer: ranking, report, ledger, shadow tier advice |
| `HUB-NEW:jevv-adapters` | Adapters from hub data to `jevv-items/v1` with freshness SLOs |
| `FR-NEW:jevv-advisory-only` | `jevv` has no write path and its output is advisory |
| `FR-NEW:jevv-vendored-parity` | The vendored copy matches its recorded commit and tree hash |
| `NFR-NEW:jevv-zero-spend` | No model call, eval run or paid API in the `jevv` path |

## Consequences

- JEV gains a value input without gaining an actuator. Nothing in § 11 write-back, § 12 merge authority or § 13 risk tiers changes.
- The hub gains one vendored directory and a parity check. It does not gain a runtime dependency on a spoke, a submodule sync, a new lockfile or a network step.
- fredgar-ai gains a Django-free subproject by its own amendment; that repo's missions and its trading exclusion are untouched.
- The follow-up work is Claude Code's, after ratification (§ 26): the library, the vendoring, the adapters, the policy files, the console surfaces and the shadow advice, as an epic with held sub-issues. This pull request adds none of it.
- `docs/amendments/README.md` gets its row, `docs/constitution.md` gets § 35, and the features and PRD get their fragments compiled, all through the merge-time numbering. A roadmap entry `FF-NEW:jevv` is deliberately not in this pull request: `_data/roadmap.d/` is not on the direction-setting path list in `_data/agent_roles.yml`, so it is added by Claude Code with the epic.

## Needs Amr's ratification beyond the merge

- **The policy values are his, not this amendment's:** the discount rate and method, the vector weights, the size-to-duration table, the sensitivity thresholds and the shadow-promotion bar are set by him in the policy file by pull request. Merging this amendment does not set them.
- **The fredgar-ai amendment is a separate merge** in another repository. This amendment does not depend on it for text, but the library cannot be built until both are ratified.
- **A Fleet project field** for value or cost of delay (a change to `templates/projects/framework.yml` and the project's settings) is not part of this amendment and needs his OK on its own.
- **Promotion of any `jevv` advice into a JEV decision** is a later gated change; no promotion is authorised here.
- **The vendoring direction** (item 3) is a new rule shape: please confirm that a spoke-hosted library may be embedded this way, and only this way.
- **Section number:** § 35 follows § 33 (on `main`), § 32 (PR [#1009](https://github.com/bamr87/bamr87/pull/1009), open) and § 34 (the draft Django amendment). Renumber to the next free section if merge order differs.

## Resolved by Amr

Decided by Amr on 2026-12-03 (2:16 PM MT) on the jevv plan.

| Decision | Choice | Where it is written |
| --- | --- | --- |
| 1. Placement | Both: the pure library in fredgar-ai, the fleet glue in the hub | § 35 items 2 and 3 |
| 2. How the hub consumes the library | A vendored, pinned snapshot with a parity check | § 35 item 3 |
| 3. What goes in fredgar-ai | The whole pure library, including the vector scorer and the velocity math | § 35 item 2 |
| 4. Amendment order | A separate amendment in each repo; fredgar-ai's amendment 0002 record is cleared first | fredgar-ai amendment `0004-jevv-valuation-toolkit` and its clearing PR |

All other open decisions keep the plan's stated defaults until he says otherwise.

## Alternatives considered

- **Everything in the hub** (`tools/jev/value/` only). Lowest friction and one governance surface; kept as the fallback. Not chosen because Amr put the pure library in the financial toolkit's repository; the code boundary is identical either way, so the choice is cheap to reverse.
- **Everything in fredgar-ai, with the hub calling it.** Rejected: it inverts the hub and spoke model and makes JEV depend on a finance application's release train.
- **Import from the submodule checkout.** Rejected: submodules are optional checkouts, a sync is needed on the Mac and the console, and it loads a spoke's moving `main` into hub run time.
- **A pinned pip or git dependency.** Rejected: it adds a network step to hub jobs, and whether a pinned VCS requirement counts as a lockfile under § 2 is unclear.
- **A published wheel.** Rejected: fredgar-ai's PyPI publishing is broken today (fredgar-ai #133) and publishes its root package; a second distribution is overkill for a small library.
- **A new repository `bamr87/jevv`.** Rejected: § 22 (the account is at or over the cap of 42) and no need for one.
- **Let `jevv` set the Fleet project's Priority or a value field.** Rejected: it turns an advisory input into an actuator and takes a decision from the human order (§ 9, § 12).
