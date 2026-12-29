<!-- kit: governance v0.1.0 -->

# NEW — Fleet demand–supply flow: one demand ledger, WIP accounting across every owner on the board, and time and tokens tied to the work

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-28
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-28: "review gitorio, law-ai, bamr87, and other repos that are organized with backlogs, roadmaps, features, etc., and summarize the design, conformance, flow, etc., and identify improvements. the goal is to have a system of inputs/requirements/demands and the outputs/solutions/supply that can be measured, monitored, managed, throttled, directed, etc. systematically, agentically, and consistently. time and tokens are the main resources to balance." Amr answered the review's five decisions the same day: "yes to all. no caps yet. grant freeze exception".
- **Ratified by:**
- **Affects:** constitution § 9 (Work tracking) and § 36 (Flow: finish before starting, new items 8 to 12); PRD and feature ids: none
- **Supersedes:** none (updates the § 9 status lifecycle to the live Fleet Project #14 options; extends § 10.1, § 29 and § 35; leaves § 36.1 to § 36.7 as they are, including § 36.3)
- **Related:** execution epic [#1475](https://github.com/bamr87/bamr87/issues/1475) (phased backlog FLW-01 to FLW-20); session evaluation epic [#1465](https://github.com/bamr87/bamr87/issues/1465); observe-ai epic [#1473](https://github.com/bamr87/bamr87/issues/1473); release magazine epic [#1470](https://github.com/bamr87/bamr87/issues/1470) and amendment PR [#1471](https://github.com/bamr87/bamr87/pull/1471); epic progression loop [#1435](https://github.com/bamr87/bamr87/issues/1435); amendments [0003](../0003-github-projects-work-tracking.md) and [`flow-first`](../0047-flow-first.md); [PROJECTS-FRAMEWORK.md](../../PROJECTS-FRAMEWORK.md); [FLOW.md](../../FLOW.md); constitution § 8, § 10.8, § 26, § 36.4

## Context

The fleet already has most of a demand–supply control plane, but it is not closed, and demand is kept in several places:

- § 9 makes GitHub Projects the system of record, and § 10.1 puts every item on Fleet Project #14. § 36 limits open pull requests (5 in a spoke, 15 in the hub, 60 across the fleet) and asks every agent or loop to call `python3 tools/flow.py gate` before it opens one.
- Demand is also kept in `BACKLOG.md` files (`gitorio`: 91 open `BL-*` items; `law-ai`: 134 open; both declare `mirror_to_issues: false`), in the hub roadmap (`_data/roadmap.yml`: 85 `FF-*` entries, 25 of the 27 active ones with no issue), in `_data/backlog.yml` queues (`zer0-mistakes`: 4 open tasks with no linked issue; lifehacker.dev: 196 todo content items) and in prose `ROADMAP.md` files. `law-ai`'s PRD has no `FRn` ids.
- The constraint is the maintainer's review, not agent supply. On Dec 28, 2026 Project #14 had 434 open items, 207 of them in `Inbox` and 140 in `Triage`; 77 open issues waited on the maintainer. No workflow or loop calls `flow.py gate`, and `flow.wip.owners` is `[bamr87]`, so open pull requests in `bash-365` are not counted.
- § 9 names the statuses `Triaged` and `Blocked`. The live Status options on Project #14 are `Inbox`, `Triage`, `Ready`, `Needs Amr`, `In progress`, `In review`, `Hold` and `Done`.
- Time and tokens are only partly metered. The usage snapshot is stale, every engagement is still an estimate with no actuals, `Last human touch` is empty on every open item, and no run's tokens, cost or time is linked to the issue, pull request, epic or feature it served.

A fresh read-only `pm_review` dry run on Dec 28, 2026 (11:09 PM MT) planned 763 Fleet project operations: 671 field sets (Status 403, Priority 230, CI 19, Merge state 19) and 92 additions of existing issues and pull requests to the project. None closes, deletes, archives or relabels an issue or pull request. It was not applied.

## Build, align, and reuse review (§ 10.8)

Internal reuse comes first. Nothing here needs a new repository, a new scheduled workflow or a new registered agent.

| Candidate | Decision | Why |
| --- | --- | --- |
| Fleet Project #14, `tools/projects_lint.py`, `tools/projects_backfill.py`, `tools/pm_review.py` | Reuse | The board is the ledger. `pm_review` plans board fixes as a dry run; the § 11 service applies them only after a person confirms. |
| `tools/flow.py` (`wip`, `gate`, `labels`) and `_data/fleet.yml` `flow.wip` | Reuse / extend | The WIP gate exists; loops must call it, and `flow.wip.owners` widens to every owner on the board. Review-queue measurement is a small addition, measurement only. |
| Work board (`tools/work_board.py`, `docs/WORK-BOARD.md`) | Reuse | Already joins issues, pull requests, `BACKLOG.md` items, specs and roadmap entries into lanes. |
| `tools/backlog_lint.py`, `next_backlog_id.py`, `pick_backlog_item.py`, `.github/sdlc.yml` `mirror_to_issues` | Reuse | The file-backlog format and its mirror switch already exist. |
| `tools/governance_lint.py` (`prd-ids`, `prd-sync`) | Reuse | Gives `law-ai` stable requirement ids and keeps the PRD feature block in sync. |
| `budget.*` in `_data/fleet.yml`, `tools/jev/ledger.py`, `_data/ai_usage.yml`, `_data/engagements.yml` | Reuse / extend | Existing caps and ledgers; extend attribution to issue, pull request, epic and feature ids. |
| `jevv` (§ 35) | Align | Advisory value ranking only; the human's order wins. |
| `session-eval/v1` ([#1465](https://github.com/bamr87/bamr87/issues/1465)), `observe-ai` ([#1473](https://github.com/bamr87/bamr87/issues/1473)) | Reuse / align | Session efficiency and the telemetry plane feed later ranking. |
| Epic progression ([#1435](https://github.com/bamr87/bamr87/issues/1435)); release magazine ([#1470](https://github.com/bamr87/bamr87/issues/1470)) | Reuse | Progression and supply reporting. |
| Kanban WIP limits and Little's Law, DORA metrics, WSJF | Align | Concepts only; no new dependency. |
| A new planning tool, board or repository | Build: rejected | § 36.6, one home per concern. |

## Amendment

In constitution § 9, replace the status lifecycle bullet:

> - Status lifecycle: Inbox → Triaged → Ready → In progress → In review → Done, with Blocked and Won't do. Labels mirror fields; the project wins on conflict.

with:

> - Status lifecycle on the live Fleet project (#14): Inbox → Triage → Ready → In progress → In review → Done, with Needs Amr and Hold for items that wait on the maintainer or are paused. Labels mirror fields; the project wins on conflict. [templates/projects/framework.yml](../templates/projects/framework.yml) is aligned to these live options by the rollout. _(amendment `fleet-demand-supply-flow`)_

and add to § 9:

> - **One demand ledger** — GitHub Issues together with Fleet Project #14 are the fleet's single demand ledger. A `BACKLOG.md`, a roadmap file (`_data/roadmap.yml`, `ROADMAP.md`), a `_data/backlog.yml` task or content queue, or another planning file is a generated or mirrored view of that ledger, never a second place where demand is kept by hand. A file-backlog item that is not yet on the ledger is mirrored to an issue (`mirror_to_issues`) and linked to it. A content queue stays its own demand class, but it is counted. _(amendment `fleet-demand-supply-flow`)_

Add to constitution § 36, after item 7:

> 8. **Every owner on the board counts** — WIP accounting (`flow.wip.owners`) and the issue pipeline cover every owner whose repositories are tracked on Fleet Project #14, including `bash-365`, `year-of-ai` and `ai-world-view`, not `bamr87` alone. A third-party upstream that is only mirrored is not a fleet owner. _(amendment `fleet-demand-supply-flow`)_
> 9. **Dispatch calls the gate** — every workflow, loop or agent that opens a pull request calls `python3 tools/flow.py gate --repo OWNER/REPO` as a deterministic step before it opens one or spends on one (item 1). A rule that only a document states is not enforced. _(amendment `fleet-demand-supply-flow`)_
> 10. **Review queues are measured, not capped yet** — the depth and age of items waiting on the maintainer (Status `Needs Amr`, or labelled `needs-amr` or `human-review`), of open release pull requests, and of held items past `flow.labels.max_age_days`, and the lead times of those queues, are measured and surfaced. No hard cap is set on these queues until the maintainer sets one, and measuring them pauses no dispatch. Item 3 is unchanged. _(amendment `fleet-demand-supply-flow`)_
> 11. **Time and tokens are tied to the work** — time and tokens are the resources the flow balances. A run's tokens, cost, turns and wall-clock time, and the maintainer's review touches (`Last human touch`), are recorded against the issue, pull request, epic or feature they served, so cost per merged feature and review time can be read from the ledger. Budgets per epic or priority tier sit inside the existing caps and never raise one. Any ranking by value per token or per maintainer minute is advisory (§ 35). _(amendment `fleet-demand-supply-flow`)_
> 12. **Rollout** — Claude Code implements items 8 to 11 and the § 9 demand ledger after ratification (§ 26), following the execution epic [#1475](https://github.com/bamr87/bamr87/issues/1475). The reviewed `pm_review` board cleanup is applied only after the maintainer gives a go-ahead on the live operation list, and it only sets Fleet project fields and adds existing items to the project. This amendment's pull request changes no tool, workflow, board field or `flow.wip.owners`. Nothing on the maintainer's machines or on XE changes until he approves that deploy (§ 10.5).

## Section number

This proposal adds no section. It updates § 9 and § 36, so it claims no number and does not collide with open amendment PR [#1471](https://github.com/bamr87/bamr87/pull/1471), which proposes § 42. § 41 (space budgets, #1469) is merged.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. Amr granted the exception on 2026-12-28 ("grant freeze exception"). This pull request adds the slug `fleet-demand-supply-flow` to `_data/fleet.yml` `flow.freeze.allow`, following the `space-budgets` (#1469) precedent. It leaves `flow.wip.owners` unchanged; widening it is rollout work for Claude Code.

## Consequences

- Issues and Fleet Project #14 are the one demand ledger. `BACKLOG.md`, roadmaps and backlog queues become generated or mirrored views, and `gitorio` and `law-ai` turn on `mirror_to_issues`.
- § 9 names the statuses the live board actually uses.
- WIP and pipeline accounting covers `bash-365` and the other owners on the board, and dispatch loops call the WIP gate in code.
- The review queue, open release pull requests and held-item age are measured and shown. No cap is imposed on them.
- Tokens, cost, turns, wall-clock time and review touches are tied to the work they served.
- The `pm_review` board cleanup waits for the maintainer's go-ahead on the live operation list.
- Follow-up, after ratification and executed by Claude Code (§ 26): epic #1475, phases 0 to 3. This pull request changes no software, workflow, job, label or board field.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
