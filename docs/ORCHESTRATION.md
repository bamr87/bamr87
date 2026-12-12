# Orchestration — every loop in one record, and the console as the one place to see it

> One index of the hub's loops, one read model that joins every setting each loop has, and one console section that shows it. Phase O1 of the consolidation the maintainer asked for on 2026-12-02: "consolidating, organizing, centralizing, and refactoring how all of the schedules, loops, harnesses, graphs, tools … the goal is to have through the console, all the tools and configurations that can be set for AI agent orchestration and reinforced learning."

| | |
| --- | --- |
| **Index** | `_data/fleet.yml` `orchestration.loops` (`orchestration/v1`) |
| **Module** | [`tools/fleetcore/orchestration.py`](../tools/fleetcore/orchestration.py) — `build`, `view`, `check`, `console_loops` |
| **API** | `GET /api/orchestration` · `GET /api/orchestration/{loop}` ([`tools/console/orchestration_api.py`](../tools/console/orchestration_api.py)) |
| **Pages** | Harnesses → **Agents** (`/agents`, `/agents/:id`), **Learning** (`/learning`), **Graph** (`/graph`) |
| **CLI** | `python3 -m fleetcore.orchestration [loop] [--json] [--check]` (from `tools/`) |
| **Tests** | `python3 tools/test_fleetcore_orchestration.py` · `python3 tools/console/test_orchestration_api.py` |
| **Governed by** | [ADR 0009](adr/0009-agentic-efficacy-model.md) (the agent inventory; epic #773, E5 #779 "one console view of every agent") · [ADR 0010](adr/0010-fleet-graph-and-outcome-learning.md) (the Learning and Graph pages it left as the next phase) · [ADR 0021](adr/0021-one-settings-framework.md) (one settings framework, whose write path the later phases use) |

## Why

A loop's settings live in many files, and nothing held them together.

- **One loop, seven names.** The scout is `repo_scout` on the Loops page and in `schedule:`, `hub/repo-scout` in `switches:`, `repo-scout` in `learning.loops`, `ci:bamr87:repo-scout` and `loop:repo-scout/scout` in `_data/agents.yml`, `repo-scout.yml:scout` in `budget.call_sites`, and `scout:` for its own knobs.
- **One value, several copies.** A cron is in `schedule:`, in the workflow file and again in the switch record. A model, a turn cap or a dollar cap can sit in `fleet.yml`, in a workflow literal, in a step spec and in a Python `DEFAULTS` dict, with a test holding some of them equal and none holding others.
- **Many pages, no record.** A loop's kill switch appears on eight console pages from four sources. Its model and caps appear on three. Of the 23 settings `repo-scout` has, the console can edit one.
- **Engines with no page.** Outcome learning and the fleet graph each have an API and an MCP tool, and no page.

## The index

`orchestration.loops` names every loop once, by **one id**: the workflow's file stem (`repo-scout` runs `.github/workflows/repo-scout.yml`), or the job's own name when it runs on a machine (`kind: local`). An entry records only what no other file does:

| Field | Meaning |
| --- | --- |
| `title`, `kind` | what it is; `scheduled`, `event`, `mention`, `dispatch` or `local` |
| `blocks` | the blocks of `fleet.yml` that configure it (`scout`, `remediation`, …) |
| `learning` | its `learning.loops` keys |
| `agents` | agents its workflow does not name: JEV tiers, LaunchAgents, console jobs |
| `schedule`, `switches` | only when the derived ones are wrong (`token-rotation` runs on `rotate_tokens`; a local job names its switch) |
| `entry`, `doc` | a local job's script; the loop's doc |
| `console` | the Loops page's card: its route id, the outputs it refreshes, the operations that act on it |

Everything else is derived from the file that owns it: the `schedule:` key (the id with `_`), the switches (`switches.loops` records whose `workflow` is the loop's), the agents (`_data/agents.yml`, by workflow and by the `loop:<id>/` prefix), the dollar caps (`budget.call_sites` keys that start `<id>.yml:`).

**Complete or it fails.** Every hub switch, `schedule:` key, hub agent, `learning.loops` key and `budget.call_sites` entry belongs to exactly one loop; a block, doc, entry, agent or learning key the index names must exist. `tools/test_fleetcore_orchestration.py` holds the committed index to that, so a new loop that lands without an index entry fails its pull request.

**The Loops page reads it.** `core.LOOPS`, a list written by hand in `tools/console/core.py` until this change, is now the projection of the entries with a `console:` block (`orchestration.console_loops`). There is one list, not two.

## The read model

`fleetcore.orchestration.build(root)` returns `orchestration/v1`: one record per loop with its schedule (the contract, the workflow file's crons), its switches (gate, semantics, default, recorded state, the value `variables:` projects), its agents (model, $/run, trigger, run record, local entry, KPIs, reads, contract gaps), its dollar caps, its learning keys and mode, its graph node, and its findings; the fleet's other agents by repo; and totals. `view(root, loop)` adds every setting the loop has, flattened to the dotted path it lives at, with the block it came from. The console adds a cron in words and whether each setting is one of the Config page's fields today.

It is read-only and free: committed files only, no network, no lake, no model, no write. It is rebuilt only when one of the files it reads changes (`yamlio.cached`). A `fleet.yml` or `agents.yml` that does not parse is an error with the file, the line and the reason: the CLI prints it, the console logs it, and the Agents and Loops pages and `tools/dash ops loops` say the index did not load instead of showing no loops. The API reads the instance shown (`FLEET_HOME`, as `/api/graph` and `/api/learn` do); the public snapshot reads the checkout.

### Findings

| Rule | Severity | Meaning |
| --- | --- | --- |
| `*-unclaimed`, `*-claimed-twice` | error | a switch, schedule key, hub agent, learning loop or call site belongs to no loop, or to two |
| `block-unknown`, `doc-missing`, `entry-missing`, `agent-unknown`, `learning-unknown`, `schedule-unknown`, `switch-unknown`, `workflow-missing` | error | the index names something that does not exist |
| `workflow-unreadable` | error | the loop's workflow file is there but does not parse as a workflow |
| `cron-drift` | warn | `schedule:` says one cron, the workflow file runs another |
| `cron-missing` | warn | a scheduled loop whose workflow has no `on: schedule:` cron, so nothing starts it |
| `switch-cron-drift` | warn | the switch record restates a different cron |
| `switch-two-states` | warn | the switch record's recorded state and the value `variables:` projects onto the hub (its `variable_overrides:` entry first) disagree (two records of one switch) |
| `schedule-undeclared` | warn | a scheduled loop whose cadence is declared only in its workflow |
| `switch-projected` | info | the switch's variable is canonical (`variables:`, projected fleet-wide by `tools/dash config sync`), and the value declared for the hub turns the loop away from the gate's default once it is synced: the switches tool does not record that state in the map, and the live variable decides |
| `block-off` | info | the loop's block holds it off while its switch defaults on |
| `agent-gaps` | info | its agents miss § 29 contract rules (from `_data/agents.yml`) |

On 2026-12-03 the hub's index had 36 loops (20 with agents, 29 agents, 32 switches), no error, and no warning. Two notes say that `hub/pr-ai-review` and `hub/pr-readiness` are on because `variables:` projects `"true"` for both against their opt-in default; a first version of the rule called that a disagreement, until the switches tool showed that a canonical variable is its own record.

## The pages

- **Agents** (`/agents`) lists every loop with its kind, schedule, switches, agents and models, $/run cap (API-equivalent, an estimate), learning keys and findings, filterable by kind, AI only and findings; the findings across the index; and the fleet's other agents by repo. It works on GitHub Pages: the static build carries `snapshot/orchestration.json` and one document per loop.
- **One loop** (`/agents/:id`) has five tabs: Overview (the schedule beside the workflow's crons and each switch's restated cron, the switches, the budget, the findings), Agents, Settings (every setting, its path and source, and whether the Config page edits it), Learning (the loop's outcomes, estimate and plan from `/api/learn`) and Lineage (impact and lineage from `/api/graph`). The last two read the local lake and checkout, so they answer on a running console only.
- **Learning** (`/learning`) is ADR 0010's page: each loop's outcomes, landing estimate, backlog and advice, and for one loop its arms, its plan for the next slots and the replay test. Shadow only: it advises nothing and steers nothing.
- **Graph** (`/graph`) is ADR 0010's other page: the summary, a search, one node with its edges, impact and lineage, and the check with its surface-parity notes.

## Phases

The maintainer chose, on 2026-12-02: the control plane lives in the hub's console (not a new repository — the account is over constitution § 22's cap — and not gitorio, a static app with no server that reads the hub's published files); settings are joined where they are first and moved later; learning advises now and steers only after a later gated decision; the read-only pages come first, beside a proposed ADR for the decisions that are new.

| Phase | Delivers | Governed by | Status |
| --- | --- | --- | --- |
| **O1** | the index, the read model, the Agents, Learning and Graph pages, the Loops page read from the index | ADR 0009 (E5 #779), ADR 0010 | this change |
| O2 | the truth pass: the contradictions the 2026-12-02 inventory found (a model and turn caps that exist only as workflow literals, a block no code reads, stale doc lines, an on-the-hour cron outside `schedule:`) | the existing rules (§ 17, `test_schedule.py`) | next |
| O3 | the settings of every block a loop names modelled on ADR 0021's framework (S1), so each has a type, a default and a description, and the private `DEFAULTS` copies go | ADR 0021; ADR 0025 decision 3–4 | proposed |
| O4 | one write path from the agent page: every setting marked editable, a switch flip and a cap change, each previewed, confirmed and audited (ADR 0021 S4), and the same as MCP tools | ADR 0021, § 11; ADR 0025 decision 4 | proposed |
| O5 | CI agent steps on step specs, so a model, a turn cap, a tool allowlist and a dollar cap are declared once and the workflow literals are generated and held equal; fleet-verify, `claude.yml` and `ai-lane` / `claude-run` stay out | ADR 0002, epic #632 (P3); ADR 0025 decision 5 | proposed |
| O6 | learning that advises, then steers, one loop at a time: *advise* prints the loop's plan in its run summary and on its page, never in its brief; *steer* orders its candidates within its caps, behind a kill switch; each step one loop's `needs-amr` pull request | ADR 0010 decision 6; ADR 0025 decision 6, after `learn replay` shows skill | proposed |
| O7 | the console's sections regrouped around the record, the Loops page folded into Agents, `docs/COCKPIT.md` superseded, and gitorio reading the published `orchestration/v1` document | ADR 0025 decisions 1 and 7 | proposed |

O3 to O7 change what the hub decides, so they rest on ADR 0025, which the maintainer accepted by merging [#1094](https://github.com/bamr87/bamr87/pull/1094) on 2026-12-08 and which was corrected after a second read (its decisions 5 and 6); O1 and O2 apply decisions accepted before it.

## Adding a loop

1. Land the workflow (or the local job) with its `schedule:` key, its switch record and its `_data/agents.yml` entry, as today.
2. Add its entry to `orchestration.loops`: title, kind, the blocks that configure it, its learning keys, any agent its workflow does not name, its doc.
3. `python3 tools/test_fleetcore_orchestration.py` fails until every one of those belongs to it.
