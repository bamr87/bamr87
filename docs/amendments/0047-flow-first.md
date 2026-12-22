<!-- kit: governance v0.1.0 -->

# 0047 — Flow first: WIP limits, merge on green, a freeze, right-sized spokes and one home per concern

- **Status:** ratified
- **Number:** 0047
- **Date:** 2026-12-18
- **Proposed by:** Claude Code, at Amr's request on 2026-12-18 ("yes to all … make any decisions on my behalf … clean up the model, process, and establish a consistent and smoother flow of development and progress; reduce and remove anything necessary, and implement best/modern practices where possible"), after the monorepo and factory design review of the same day
- **Ratified by:** https://github.com/bamr87/bamr87/pull/1389 (merged 2026-12-19 by @bamr87)
- **Affects:** constitution § 11.2 (one sentence), § 12 and § 13 (order only: § 12 now precedes § 13), § 23 (items 1–5 retired), § 27 (retired), new § 36; every section's provenance note shortened to a link to its numbered record (no rule text changes); `_data/fleet.yml` `flow:` (new), `pr_queue.merge`, `pr_queue.standing`, `harness.efficacy.run_record.stores.lake`; `_data/projects.yml` (fleet-observe archived); `tools/flow.py` (new), drift check (w) (new), `tools/fanout.sh` (experiment-tier refusal), `tools/fleetcore/prqueue.py` and `tools/console/pr_queue.py` (merge on green), `.github/scripts/dash-gen/fleet_lake.py` (run-record fields); `AGENTS.md` (trimmed under the UPS-DOC-08 budget, detail moved to `docs/STANDING-RULES.md`); PRD and feature ids: none
- **Supersedes:** [0040](../0040-pr-queue-actions-stay-disabled.md) `pr-queue-actions-stay-disabled` (merge only; close stays off), and with it the open questions of [0035](../0035-pr-queue-maintainer-actions.md); retires [0025](../0025-expedite-sprints.md) `expedite-sprints` and items 1–5 of [0021](../0021-writing-chronicle.md) `writing-chronicle`
- **Related:** the design review (https://claude.ai/artifact/JEp9nyE1inDZuTsrYk8dX8); bamr87/fleet-mobile and bamr87/fleet-observe companion pull requests; [docs/FLOW.md](../../FLOW.md)

## Context

The 2026-12-18 review of the hub found a factory that produces governance faster than anyone can ratify it:

- **One ratifier, an outrunning queue.** 131 open pull requests across the fleet, 75 items labelled `needs-amr` and 193 `agent:hold`, against one `agent:ready`. Amendment 0043 already narrowed the gate to constitution and amendment changes, but nothing merged the rest: the PR queue's merge stayed off (0040), standing approval stayed off, and routine green pull requests waited for the maintainer anyway.
- **Governance mass.** 35 constitution sections and 46 amendments in about three months, 84 KB of constitution text much of it stale "numbered at merge, renumber if #NNN lands first" notes, and an `AGENTS.md` at 3,189 words against its own 2,000-word budget (UPS-DOC-08).
- **Rules nobody carries out.** § 27 (expedite sprints) has never been declared once; § 23's daily chronicle has never produced an entry.
- **Over-kitted spokes.** fleet-mobile carried 41 tracked files, most of them governance, SDLC, conformance and evolve kit, around a 37-line Kotlin module. Thirteen registry repos sit at the `experiment` tier and get the same kits as an app with users.
- **Two homes for one concern.** Observability lives in the hub's running plane (`tools/observability/`, `dash observe`, the XE pipelines) and again in bamr87/fleet-observe, a phase-1 skeleton of a subset of it.
- **Agents that look silent.** 136 of 145 registered agents showed a run-record gap. Most of it was the lake store not recording two contract fields (`cost_source`, `tool_errors`), not agents that leave no record.

Modern delivery practice answers these the same way: limit work in progress, merge small green changes continuously, stop adding process while paying it down, size the process to the product, and give each concern one owner.

## Amendment

1. **New § 36, "Flow: finish before starting"**, with seven items: WIP limits (5 per spoke, 15 hub, 60 fleet, checked by `tools/flow.py gate`); merge on green (an agent merges every pull request that is mergeable under § 12.1, ungated under § 12.3 and needs no second read under § 12.8, through the PR queue under standing approval; gated, release and ratification pull requests are skipped); held items expire (one answerable question each; after 14 days into the weekly decision batch, then closed as not planned with a reopen note); a freeze until 2027-01-31 on new amendment proposals, scheduled workflows and net new agents, enforced by drift check (w); right-sized spokes (the experiment tier carries the lite kit, and the fleet-wide mandates of §§ 14, 16, 18, 20.5–20.8, 21, 24, 32 and 33 apply from the active tier); one home per concern (observability's is the hub's plane; fleet-observe is retired); agents earn their place (an R1 gap at the end of the freeze, or a scheduled agent with no accepted outcome in 30 days, is switched off with a reason). The full text is § 36 in `docs/constitution.md`.
2. **§ 11.2** gains: "The one merge the console makes is the PR queue's merge on green (§ 36.2), which carries out an agent merge under § 12.2 and nothing more."
3. **0040 is superseded** for merge: `pr_queue.merge.enabled` and `merge.on_green` are `true`, and `pr_queue.standing.enabled` is `true`. Close stays off. 0035's two questions are answered in § 36.2: a confirm in the queue never satisfies § 12.4 for a gated pull request, and a queue comment is automation under § 19.5.
4. **§ 27 is retired** and keeps its number. **§ 23 items 1–5 are retired**; items 6 and 7 (lifehacker.dev's lines and the voice model) keep their numbers and text.
5. **Editorial, no rule change:** every "_(amendment `slug`, numbered at merge — see the amendment log; follows § X … renumber if …)_" note becomes a link to its numbered record, and § 12 is moved above § 13 so the sections read in order. Rule text is unchanged except where items 1–4 say.

## Consequences

- **Routine work merges without Amr.** An agent runs `tools/dash prs plan merge --agent-mergeable --by NAME`, then `tools/dash prs apply --plan-id X --apply --standing --actor NAME`. Every merge is a merge commit matched to the head commit, audited in `.fleet/prqueue/audit.jsonl`, and capped at 200 ops an hour (§ 11.5). Amr still merges every constitution change, amendment, release and anything labelled `needs-amr`.
- **Loops stop piling up pull requests.** A loop that opens pull requests calls `python3 tools/flow.py gate --repo OWNER/REPO` first; wiring it into each filer (repo-evolution, the issue pipeline's implement tier, fan-out, the fleet doctor) is follow-up work, allowed during the freeze because it adds no loop.
- **The freeze is mechanical.** Drift check (w) fails a pull request that adds a proposal under `docs/amendments/proposed/`, a workflow with `schedule:`, or a net new agent in `_data/agents.yml`, until 2027-01-31. Retirements and fixes pass.
- **Spokes get lighter.** `tools/fanout.sh` skips the governance, sdlc, pr-review, community, spec-driven, verify, site-quality, elk, feedback and assist kits for an experiment-tier target unless `FANOUT_ALLOW_EXPERIMENT=1`. fleet-mobile drops to the lite kit in its companion pull request (41 files to 18). The other twelve experiment-tier repos may follow the same way.
- **Observability has one home.** `_data/projects.yml` marks fleet-observe `archived`; its companion pull request points readers to the hub. **Amr archives the repository** on GitHub (a setting, § 4). Its port guard and smoke test are worth porting to the hub as issues.
- **The run-record contract is measured honestly.** The lake now records `cost_source` (`cli`, `unread` or `none`) and `tool_errors` (counted when the log shows tool calls), so the 135 `R2:missing` gaps close and the inventory reads 93 agents with gaps, not 136. What remains is real: 74 agents with no local entry point and 47 with no exact model.
- **AGENTS.md is back under budget** (1,994 words); the standing rules, gotchas and agent-role table moved verbatim to `docs/STANDING-RULES.md`, with a one-line summary each left behind.
- **No PRD, feature or requirement change.** The PR queue's merge and the flow tool are operating rules on existing features.
- Merging this pull request ratifies the amendment. An agent never merges it (§ 8, § 12.5).
