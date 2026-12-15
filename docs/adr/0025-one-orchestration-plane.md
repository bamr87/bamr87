# ADR 0025 — One orchestration plane: every loop in one record, one write path for its settings, and learning that advises before it steers

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1094 (merged 2026-12-08 by @bamr87)
- **Date**: 2026-12-03
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-02: "focus on consolidating, organizing, centralizing, and refactoring how all of the schedules, loops, harnesses, graphs, tools, etc, in this platform. the goal is to have through the console, all the tools and configurations that can be set for AI agent orchestration and reinforced learning"), with four choices the maintainer made the same day: the plane lives in the hub's console, settings are joined where they are before any moves, learning advises now and steers later, and the read-only pages are built before this record is accepted
- **Related**: constitution § 10.8 (prior art first), § 11 (write-back), § 12.3 (gated changes), § 17 (switches), § 22 (repository cap), § 29 (efficacy contract); [ADR 0002](0002-agent-step-specs-and-local-runner.md) (step specs), [ADR 0005](0005-console-as-fleet-portal.md) (the console is the portal), [ADR 0007](0007-workflow-studio.md) (Workflow Studio, S4 #724), [ADR 0009](0009-agentic-efficacy-model.md) (epic #773, E4 #778, E5 #779), [ADR 0010](0010-fleet-graph-and-outcome-learning.md) (graph and learning, decision 6), [ADR 0021](0021-one-settings-framework.md) (one settings framework); epic #632 (one agent-loop contract); [docs/prd/AGENTIC-LOOPS-DASHBOARD.md](../prd/AGENTIC-LOOPS-DASHBOARD.md); [docs/COCKPIT.md](../COCKPIT.md); the plan [docs/ORCHESTRATION.md](../ORCHESTRATION.md)
- **Tracking**: #1105

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

An inventory of the hub on 2026-12-02 found the settings that govern its agents spread across files with no single record, and six plans that each describe part of one place to see and tune them.

- **A setting has no single home.** A loop's model, turn cap, dollar cap, tool allowlist and cron can each sit in `_data/fleet.yml`, a workflow literal, a step spec and a Python `DEFAULTS` dict; about ten tests hold some copies equal. Issue-pipeline's model and turn caps exist only as workflow literals. Seven per-run dollar caps live outside `budget:`, whose header says one edit there reaches every cap.
- **A loop has no single name.** The scout is `repo_scout`, `hub/repo-scout`, `repo-scout`, `ci:bamr87:repo-scout`, `loop:repo-scout/scout`, `repo-scout.yml:scout` and `scout:`, depending on the file.
- **The console shows more than it can change.** A loop's kill switch appears on eight pages from four sources. The Config page edits 92 fields in 10 blocks; budget, efficacy, sources, learning, models, the assistant, JEV, the scout, PM and PR review have no edit path. The console has four write flows, and the one for configuration writes before it shows the diff.
- **Engines with no page.** Outcome learning and the fleet graph have an API and an MCP tool each, and no page; learning accepts only `shadow`.
- **Plans overlap and none is built.** ADR 0021 (one settings framework, S1–S6), epic #632 (one agent-loop contract), E5 #779 (one console view of every agent), ADR 0010's next phase (the Learning and Graph pages), ADR 0007's S4 #724 (run control and settings from the Studio) and the agentic-loops dashboard PRD each cover part of it.
- **The front door was once meant to be elsewhere.** [docs/COCKPIT.md](../COCKPIT.md) (2026-09-18) made gitorio the cockpit and the console a bridge to be absorbed. ADRs 0005, 0007 and 0021 since put the portal, the Workflow Studio and Settings in the console, and gitorio is a static app with no server that cannot read the local lake, run an operation or reach the node's model. A new repository would put the account further over § 22's cap (44 against 42) and split the settings from the page that edits them.

Phase O1 of [docs/ORCHESTRATION.md](../ORCHESTRATION.md) is already built under accepted decisions (ADR 0009's E5, ADR 0010's pages): the loop index, the read model and the Agents, Learning and Graph pages, read-only. This record decides what O1 did not need to decide.

## Decision

1. **The hub's console is the one place to see and change how the hub's agents are orchestrated.** The `orchestration/v1` document, `tools/fleetcore/orchestration.py` and the console's Agents section are the plane. `docs/COCKPIT.md`'s direction is superseded: gitorio stays the blueprint designer and compiler for leaf repositories and reads the hub's published `orchestration/v1` document, as it reads `harness_registry.yml` today. No new repository is created for the plane.

2. **One loop, one id.** A loop's id is its workflow's file stem, or the job's own name when it runs on a machine. `_data/fleet.yml` `orchestration.loops` is the index, and it is complete or it fails: every hub switch, `schedule:` key, hub agent, `learning.loops` key and `budget.call_sites` entry belongs to exactly one loop. The other registries keep their keys until they are renamed toward the loop id, one registry per pull request, each rename deleting an alias.

3. **Join first, move later.** No setting changes home to be shown. The read model records the path every value lives at and reports where two copies disagree; a copy is deleted only by the change that makes one source generate or validate the other. The modules that keep a private copy of a loop's settings are listed in a ledger that only shrinks, as ADR 0016 and ADR 0021 do for loaders.

4. **One write path for every loop setting.** The settings of every block a loop names are modelled on ADR 0021's framework first (its S1, ordered by the index rather than by the Config page's ten sections), and every change the agent page makes — a setting, a cap, a switch flip — goes through ADR 0021 decision 5's preview, `plan_id`, confirm, re-plan, splice, audit and activity record. A setting's model marks whether the console may edit it; a model id, a turn cap and a dollar cap stay `x-edit: file` until the change that moves them names its review. The same operations are MCP tools behind § 11. The Config page's direct `PUT` is retired when the agent page covers its fields.

5. **An agent step is declared once.** A CI agent step's model, turn cap, tool allowlist, dollar cap and prompt come from its step spec (ADR 0002), and the workflow's literals are generated from it and held equal by `steps check`, as the scout, the doctor and evolution already are. Epic #632 P3 carries the remaining steps (the issue pipeline's tiers, PR review, the weekly workflows); fleet-verify, which runs a pull request's own untrusted app (CI or a container only), the mention handler `claude.yml`, whose local equivalent is an interactive session, and `ai-lane` / `claude-run`, whose prompts their consumers own, stay out, as ADR 0002 records.

6. **Learning advises before it steers, one loop at a time, on ADR 0010 decision 6's ladder, unchanged.** Each step is one loop's pull request, labelled `needs-amr` and merged by the maintainer, that shows `learn replay` skill above zero on at least `min_resolved` scored outputs. *Advise* prints the loop's plan in its run summary beside what the loop took, and on its page; never in its brief or prompt. *Steer* (`learning.loops.<key>.steer: true`) orders the loop's candidates by the plan inside its existing caps, with an exploration floor and a kill switch `vars.LEARNING_STEER_ENABLED` that a dispatch bypasses. *Propose*, the engine drafting a cap or share change as a pull request a person merges, is the third rung. ADR 0010's limits hold on every rung: no step raises a cap, edits a step spec's hard half or changes the engine's own thresholds, and a pin in `_data/work_queue.yml` always wins. The reward is an output that landed, and a rejection or a stale output counts against it; its cost is shown beside it (API-equivalent, an estimate).

7. **The console is organised around the record.** The Harnesses section leads with Agents; a loop's detail page carries its schedule, switches, agents, budget, settings, learning and lineage; the Loops page folds into it (`/loops/:id` redirects to `/agents/:id`); Schedules and Switches stay as views across loops; Learning and Graph sit beside them. The agentic-loops dashboard (live and in-flight work) links each row to its loop's record.

8. **One program, not six.** This record is the umbrella for the overlapping plans: E5 #779 is O1 and O4; ADR 0021's S1 and S4 are sequenced by O3 and O4; ADR 0010's pages are O1 and its steering is O6; ADR 0007's S4 #724 is O4 for a workflow's settings; epic #632 stays the runtime contract (tasks, sessions, events, interrupts) and its P3 is O5. A tracking epic with one sub-issue per phase is opened when this record is accepted (§ 10.2).

### Phases

| Phase | Delivers | Needs |
| --- | --- | --- |
| O1 (built, not gated) | the index, the read model, the Agents, Learning and Graph pages; the Loops page read from the index | ADR 0009, ADR 0010 |
| O2 | the truth pass: the findings the read model and the inventory raise, fixed at their source | — |
| O3 | the blocks the index names modelled on ADR 0021 (S1 by index order); the private copies' ledger | ADR 0021 S1 |
| O4 | the one write path from the agent page and its MCP tools; the Config `PUT` retired | O3, ADR 0021 S4 |
| O5 | every CI agent step ADR 0002 does not exclude on a step spec; workflow literals generated | epic #632 P3 |
| O6 | *advise*, then *steer*, per loop; each a `needs-amr` pull request the maintainer merges after `learn replay` shows skill | O1, replay skill |
| O7 | the console regrouped, `/loops` folded into `/agents`, COCKPIT.md marked superseded, `orchestration/v1` published for gitorio | O1 |

## Consequences

**Positive**

- One name and one page per loop: anyone can see what a loop is set to, where each value lives, and where two copies disagree, from the console or the static site.
- A loop that lands without belonging to the index fails its pull request, so the record cannot drift from the fleet.
- Every agent setting reaches the console through one previewed, confirmed and audited path, and an agent can make the same change through MCP behind the same gate.
- Learning becomes useful before it becomes autonomous: a person sees the plan beside the loop, a loop advises or steers only on replay evidence and the maintainer's merge, and it steers only behind a switch.
- Six plans become one ordered program with one epic.

**Negative**

- The index is one more registry to keep; its completeness test is the price of naming every loop once.
- Until O3–O5 land, the read model shows duplicates it cannot yet remove, and the agent page edits only what the Config page already edits.
- Renaming registry keys toward the loop id touches files many tools read; each rename is its own pull request with its own risk.

## Alternatives considered

- **A dedicated control-plane repository** — puts the account further over § 22's cap and needs the hub's files, lake, MCP server and operations anyway.
- **Gitorio as the front door, per COCKPIT.md** — a static app with no server cannot read the local lake or reach the node's model, and COCKPIT.md's own non-negotiables forbid a second settings store there.
- **One block per loop in `fleet.yml` now** — the cleanest end state, but every reader of the old blocks moves at once; joining first lets each move land alone.
- **A workflow engine or agent framework as the plane (Temporal, LangGraph Platform, Airflow)** — each brings its own scheduler and store; the hub's loops are GitHub Actions and local jobs, and the plane is their settings and outcomes, not their runtime.
- **Steering from learning at once** — ADR 0010 decision 6 asks for replay evidence first, and steering an agent's choice of work is a change in what it does without a person.

## Supersedes / Superseded by

- Supersedes: [docs/COCKPIT.md](../COCKPIT.md)'s direction that gitorio is the harness cockpit and the console a bridge to be absorbed (a decision record outside docs/adr/)
- Superseded by: none

## Correction (2026-12-10)

A second read after this record was accepted (constitution § 12.8) found two decisions that contradicted the records they cite. The maintainer chose to restore those records:

- **Decision 6** had put a loop's plan into its brief, required replay skill only for *steer*, and scored the reward per dollar, while saying ADR 0010 decision 6 was met. ADR 0010 asks for replay skill and the maintainer's merge before each step, *advise* included, and prints the plan in the run summary. Decision 6 now restates that ladder unchanged; the consequence about briefs went with it.
- **Decision 5** had brought fleet-verify and the mention workflow onto step specs. ADR 0002 keeps both out: fleet-verify runs a pull request's own untrusted app (CI or a container only), and `claude.yml` is the interactive mention handler, whose local equivalent is an interactive session. Decision 5 and O5 now say so, and decision 5 also names ADR 0002's third exclusion, `ai-lane` / `claude-run`. The O6 row and the plan in `docs/ORCHESTRATION.md` were brought in line with decision 6.
