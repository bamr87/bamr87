# The module build-out

> The routine every Harness Console module goes through, one module at a time: six phases that leave it drawn, operable from the page, configured in one place, reachable from every door and verified like a user, and a scorecard that says which module is next.

The maintainer asked for it on 2026-12-03: "build out the Graph module/node in the harness console. the goal is to have interactive visuals, tools, and configurations. this will be a routine exercise across all the modules/nodes." The Graph module was the pilot (epic #1106, phases G1–G6), and its record, [docs/prd/GRAPH-MODULE.md](prd/GRAPH-MODULE.md), holds the decisions, the measurements and the retro this playbook was written from.

|  |  |
| --- | --- |
| **Scorecard** | `tools/dash graph modules` (`--json` for the document) · `fleet_graph(action="modules")` · `/api/graph?action=modules` · the Graph page's workbench, action **modules** · module [`tools/fleetcore/modules.py`](../tools/fleetcore/modules.py) (`module-scorecard/v1`) |
| **Issue form** | [`.github/ISSUE_TEMPLATE/module-buildout.yml`](../.github/ISSUE_TEMPLATE/module-buildout.yml): the epic, with the six phases to file as its sub-issues |
| **Pilot** | epic #1106 and [docs/prd/GRAPH-MODULE.md](prd/GRAPH-MODULE.md) |
| **Tests** | `python3 tools/test_fleetcore_graph.py ModulesTests` (the parsers on a fixture console, and the hub's own card) |

## What a module is

A module is an item of the console's nav (`tools/console/web/src/nav.ts`) outside the Profile section, whose pages are the public site's own. There were 46 on 2026-12-11. Every one is a `page` node of the [fleet graph](FLEET-GRAPH.md), so the list of modules is read, never kept by hand.

## The scorecard

Each module scores 0, 1 or 2 on five dimensions, read from the checkout at $0 (no network, no model). The card is refreshed by running it, never by editing it.

| Dimension | 1 | 2 | Read from |
| --- | --- | --- | --- |
| **visuals** | a chart | an interactive drawing (React Flow) | the page's component in the route table (`web/src/main.tsx`) and the local files it imports, two levels down |
| **tools** | MCP tools or console operations | both | the page's brief in `tools/console/assist_briefs.py` |
| **config** | a settings section edited in the file | a section with fields on the Config page | a section of `schemas/settings/fleet.schema.json` whose `x-docs` is a doc of the module: one its brief names, or one a feature implemented on its page is documented in (the graph's `implemented_in` and `documented_in` edges) |
| **doors** | two or three ways in beside the page | four or more | an MCP tool, an operation, the `tools/dash` command an operation runs, a slash command that names one of the operations, an F5 entry that runs the command, a tab of the terminal dash (`TAB_PAGES` in `tools/tui/app.py`) |
| **evidence** | a scenario under `test/verify/scenarios/` that goes to the page | a scenario with its bundle under `test/evidence/` | the scenarios' `goto` steps |

The lowest total comes first, and ties keep the nav's order; that is the order of the next epics. Every score carries its reason (`why`), so a low score says what is missing. On 2026-12-11 the Graph module scored 10 and Health 8; Toolbox and Terminal scored 0, and GitHub, Deep dive, Live activity, Logs and Metrics 1. Config is the widest gap: 39 of 46 modules have no settings section, because ADR 0021 has typed 13 sections of `_data/fleet.yml` so far.

The card counts what exists, not whether it is any good: whether a chart answers the module's question is the Frame phase's to decide. A module can also score low because the dimensions fit it poorly. The Terminal page is itself a door into the terminal dash, and Toolbox is a catalog over a generated file. So the order is where the maintainer starts, and the maintainer picks the module.

## The six phases

Each phase is one sub-issue of the module's epic and one commit (or PR) of its branch, in this order.

| Phase | The question | Delivers | Done when |
| --- | --- | --- | --- |
| 1 · Frame | What do the maintainer, an agent over MCP and a reviewing Grok bot need from this module? What exists already (§ 10.8)? Build or adopt? | `docs/prd/<MODULE>-MODULE.md`: the needs, the prior art, the decision with its bundle budget, and the module contract (what each later phase delivers, on which doors, with what evidence) | the record is in the branch and linked from the epic |
| 2 · Visuals | Can someone see the module's data, not only read it? | interactive views, each with its list or table twin, in both themes, on desktop and phone, with the state in the URL | screenshots at both viewports; the route chunk measured against the budget |
| 3 · Tools | Can someone do the module's jobs from the page? | every action the CLI has, on the page, each beside its CLI command and MCP call | the module's `fleetcore` tests and the page's unit tests pass |
| 4 · Configuration | Is every knob declared once and changed through the one write path? | an ADR 0021 model for the module's block, the schema regenerated, the knobs a person tunes marked `x-edit: console`, no constant left in code | `tools/dash config explain <block>` names each knob; the Config page shows them |
| 5 · Every door | Do the CLI, API, MCP, terminal dash and editor reach what the page added? | the doors below, the docs, the feature and changelog fragments, the public-site decision | a scenario and its evidence bundle; the graph's parity notes do not grow |
| 6 · Retro | What did this module teach the routine, and which module is next? | the retro in the record, this playbook updated, the scorecard rerun, the next epic drafted | the maintainer has the draft to file or change |

### 1 · Frame

Write the record first, from three readers' needs: the maintainer at the page, an agent calling the MCP tool, and a Grok bot reviewing the result for direction. Search before building: the starred-repo radar, `code_search` across the fleet, and the module's own open issues. Decide build or adopt for anything new (a renderer, a chart library) and give it a budget in KB, measured against the current `vite build` of the route's own chunk, never the main bundle.

### 2 · Visuals

Draw with what the console already has: React Flow for anything with nodes and edges (the Graph pilot's decision, laid out by the page's own code; ELK goes in behind it only when a view needs ports or nested layouts, after its license review), and `components/Charts` for numbers over time or across categories. Every drawing keeps a list or table twin, because a list is what a screen reader, a phone and a test read. Put the state in the URL, so a link opens the same view. Load anything heavy in the route's own chunk.

### 3 · Tools

Each action lands in `tools/fleetcore/` first, as one function every door calls. The page shows the command a terminal runs and the MCP call an agent makes for the same document, so the page teaches the other doors. A write the module needs goes through the console's existing gates (an operation with its confirm, or § 11's plan and `plan_id`); a module build-out adds no new GitHub write.

### 4 · Configuration

Declare the module's block as a model in `tools/fleetcore/settings/models.py`, regenerate the schema (`tools/dash config schema --write`) and read the values through `fleetcore.settings`, never a path to `_data/fleet.yml` (the architecture ledger only shrinks). A knob a person tunes is `x-edit: console`; a severity, an exemption or anything that can fail a gate changes by pull request. A caller that leaves a value out gets the setting, on every door.

### 5 · Every door

| Door | Where it goes |
| --- | --- |
| CLI | `tools/dash <module>` or a subcommand of the module's tool, with `--json` |
| API | a route in `tools/console/app.py` that calls the `fleetcore` function |
| MCP | both servers (`tools/fleetcore/mcp_server.py` and `tools/console/mcp_layer/server.py`) and the argument rules in `aci.py` |
| Terminal dash | a tab or view in `tools/tui/app.py` through the same function, and its row in `TAB_PAGES` |
| Editor | an F5 entry in `.vscode/launch.json` that runs the CLI, and its line in `.vscode/README.md` |
| Claude Code | the module's slash command under `.claude/commands/`, with the operations it runs in `metadata.ops` |
| Console | the assistant's brief (`assist_briefs.py`), the command palette, the nav hint |
| Records | the doc, `docs/features/features.d/<slug>.yml`, `docs/changelog.d/<slug>.md`; never `docs/README.md` or `CATALOG.md` (main only) |
| Public site | a decision: published from committed files, or kept "needs a console", with the reason in the module's doc |

Verify like a user ([VERIFICATION.md](VERIFICATION.md)): a scenario under `test/verify/scenarios/`, its id added to the `verifyScenario` picker in `.vscode/launch.json`, and an evidence bundle under `test/evidence/<slug>/`.

### 6 · Retro

Measure, do not estimate. Time per phase comes from the commit timestamps. Claude use comes from the session's transcript, priced with `.github/scripts/dash-gen/ai_activity.py` `PRICING` and labelled "API-equivalent (estimate)". Say what slipped and what the routine changes, update this playbook, rerun the scorecard, and draft the next module's epic from the issue form. Do not file it: the maintainer picks the module.

## The rules

- **One implementation.** Every action is one `fleetcore` function, and every door calls it (ADR 0010 decision 7). Shared surface code lives in `tools/fleetcore/`, never in the console or the TUI alone.
- **One renderer.** React Flow for node-and-edge drawings, `components/Charts` for charts, unless the Frame record says why not.
- **One write path.** Settings change through ADR 0021 (today `PUT /api/config`, which splices one block and never commits). No new GitHub write capability; a finding becomes text to copy, not a filed issue.
- **$0 at run time.** A module's views read the checkout and the committed data, with no network or model call, unless the module's job is the call.
- **Every door, or a reason.** A door left out is named in the module's doc with why.
- **Tests go in the module's existing test file.** A new test file that adds a `sys.path` entry grows the architecture ledger, which only shrinks.
- **The epic and its phases carry `agent:hold`.** Claude Code runs them in a local session (§ 26). Agents open pull requests and never merge.
- **A playbook, not a loop.** If the routine is ever automated, it lands as a registered agent in `_data/agents.yml` with its kill switch (§ 17, § 29).

## Running the next one

1. Run `tools/dash graph modules` and pick a module from the bottom of the card (the maintainer's choice).
2. File its epic with the **Module build-out** issue form, then file the six phases as sub-issues with the checklist the form leaves in the epic. Put them on the Fleet project with Status and Priority set (§ 10).
3. Work in one worktree on one branch, with one commit per phase, each with `Refs #<phase> (epic #<epic>)`.
4. Before each commit, run `tools/focus.py --run`, and on a host with npm, the web's `typecheck` and `test`. Pre-commit rewrites trailing whitespace in SVG captures and end-of-file in JSON reports, so re-add them and commit again.
5. In phase 6, rerun the scorecard: the module's total should be at or near 10, and the next epic is drafted from the lowest rows.

## What the pilot taught

From the Graph module's retro ([GRAPH-MODULE.md § G6](prd/GRAPH-MODULE.md#g6--retro-and-the-routine)):

- **Budget against the measured build, transitive dependencies included.** G2's renderer estimate counted React Flow's own file and missed `@xyflow/system` and the d3 parts it brings, and the chunk landed 58 KB over its 200 KB budget.
- **A new settings block shifts the base of a diff.** Until the block is on `main`, `graph diff --base origin/main` compares against a base with no exemptions, so it drops the notes they silence (30 for the graph). Say so in the PR rather than tuning it away.
- **The editor picker is part of the scenario.** A new scenario's id goes in the `verifyScenario` picker in the same commit; `test_vscode_launch.py` fails without it.
- **A changelog fragment for a console module.** The changelog's README says a dash change needs none, but console features have been adding them; the routine adds one, so the release notes name the module.
