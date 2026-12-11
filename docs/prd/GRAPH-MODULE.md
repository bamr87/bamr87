# The Graph module — the module record

> **Status:** accepted (G1, 2026-12-11) · epic [#1106](https://github.com/bamr87/bamr87/issues/1106) · the pilot of the per-module build-out ([MODULE-BUILDOUT.md](../MODULE-BUILDOUT.md))

The console's Graph page (`/graph`) draws the fleet graph ([FLEET-GRAPH.md](../FLEET-GRAPH.md), [ADR 0010](../adr/0010-fleet-graph-and-outcome-learning.md)): what the control plane manages and how it relates. O1 ([#1098](https://github.com/bamr87/bamr87/issues/1098), PR #1096) gave it lists and tables. This record holds what the build-out decided before it wrote code (G1, constitution § 10.8), the contract each later phase was held to, and what the pilot taught the routine (G6).

## G1 · Needs

Who asks, what they ask, and what answered it before this epic. The graph had 1,987 nodes and 3,040 edges across 22 kinds and 24 relations when this was written (`tools/dash graph`, 2026-12-11).

| Who | Asks | Answered before by | Gap | Phase |
| --- | --- | --- | --- | --- |
| The maintainer | What breaks, or needs regenerating, if I change this file or action? | `impact` as a list (page, CLI, MCP) | no picture of how it spreads; nothing to paste into a PR | G2 tree, G3 report |
| The maintainer | Why does this agent need that secret, variable or file? | `lineage` as a list; `path` on the CLI and MCP only | the page had no path at all | G2 path |
| The maintainer | What is in the graph, and how do the maps join? | counts by kind | no view of which kinds connect to which | G2 overview |
| The maintainer | Where are the parity gaps, and what do I do about each? | the check, grouped by rule | a finding led nowhere: no file, no operation, nothing to file | G3 findings to action |
| The maintainer, a reviewing Grok bot | What does this branch change in the control plane? | nothing | no comparison of two graphs | G3 diff |
| An agent over MCP | The same answers, as data | `fleet_graph` (summary · find · show · impact · lineage · path · check) | no diff, no report | G3, G5 |
| The maintainer | How strict is the check, and what is exempt? | constants in `graph.py` | changed only by editing code | G4 |
| The maintainer | Which console module is next? | nothing | no list of modules and what each lacks | G6 scorecard |

## G1 · Prior art (§ 10.8)

The fleet already surveyed renderers for the activity replay ([FLEET-ACTIVITY-REPLAY.md § 5.4](FLEET-ACTIVITY-REPLAY.md), [the license review](FLEET-ACTIVITY-REPLAY-PLAN.md)), and React Flow with ELK was its leading pick. This survey starts there and asks one more question: does it fit this graph and these needs?

| Candidate | License | Fit here | Verdict |
| --- | --- | --- | --- |
| React Flow (`@xyflow/react` 13) | MIT | Nodes are React components, so a node is a Mantine badge in the theme's colours; pan, zoom, minimap, fit, keyboard focus and ARIA labels built in; about 149 KB of JS, loaded only on `/graph` | **adopt** as the console's one renderer |
| ELK.js | EPL-2.0 or GPL-3.0 | Best layered layout and edge routing, with ports and compound nodes; about 1.3 MB; weak copyleft needs a review | **skip for now**: nothing here needs ports or compound nodes |
| dagre (`@dagrejs/dagre`) | MIT | Small layered layout | **skip**: the walks already know each node's depth and parent, so the layout is a pure function |
| Cytoscape.js | MIT | Canvas, scales to thousands of nodes, many layouts | **skip**: nodes cannot be Mantine components, keyboard access is weaker, and it would be a second renderer beside the replay's |
| Sigma.js + graphology | MIT | WebGL, draws every node at once | **skip**: no need on the list asks to see 1,987 nodes at once; the overview answers at the level of kinds |
| vis-network | Apache-2.0 or MIT | Canvas, physics layout | **skip**: same reasons as Cytoscape |
| d3-force | ISC | A force layout, no renderer | **skip**: a force layout moves on every load; the needs ask for a layout that reads the same twice |
| Mermaid | MIT | Text-to-diagram (starred, the archify radar) | **skip** for the page: static, not explorable; archify stays the static illustration layer |
| Grafana node graph panel | AGPL-3.0 (Grafana) | In the stack already | **skip**: no drill-down into the hub's own records; a linked view at most |
| archify (vendored) | MIT | Static, validated diagrams | **keep** for documentation diagrams, not for exploration |
| O1's lists and tables | the hub's | Already there; keyboard and screen-reader friendly | **keep** as the accessible twin of every drawing |

## G1 · Decision

**Adopt React Flow; build the four layouts in-house; add no layout engine.**

- **One renderer for the console.** React Flow, the replay PRD's pick, so the replay views (#624) and this page draw with the same library. A node is a React component, so it carries the theme, a kind badge and a findings badge like the rest of the console.
- **Layouts are pure functions in `web/src/pages/graphView.ts`, unit-tested.** The page draws four things, and none needs a general layout engine: a node's neighbourhood (what points in on the left, what it points to on the right, grouped by relation), a walk (columns by depth, each node beside the one it was reached from; the API already returns both), a path (one row) and the overview (the 22 kinds in columns by family, joined by the relations between them). A pure layout reads the same on every load and is tested without a browser.
- **The overview is drawn at the level of kinds.** A drawing of all 1,987 nodes answers none of the needs above. The kind map shows what the graph holds and how the maps join, with counts; a click on a kind lists its nodes.
- **ELK waits for a need.** If the replay's compound views need ports or nested layouts, ELK goes in behind the same renderer, after the license review its plan names. The renderer does not change.
- **Colours come from the theme.** Kinds are coloured by family (governance, code, control, agents, surfaces, repos), declared once in `fleetcore/graph.py` so the terminal dash colours them the same way, and mapped to the theme's validated series and ANSI roles in each colour scheme. A kind is always written out too, so colour is never the only cue.

**Budget.** The renderer is loaded by the `/graph` route's own chunk, so the main bundle does not grow. That chunk may grow by at most 200 KB of minified JS and 40 KB of CSS for React Flow and the page's own code, measured by `vite build` (G2 records the number).

**Measured at G2 (2026-12-11, `vite build`, against `origin/main`):** the Graph chunk went from 7.9 KB to 265.6 KB of JS (89.7 KB gzipped), **58 KB over the budget**, and from none to 15.2 KB of CSS. The estimate counted React Flow's own 149 KB file and missed `@xyflow/system`, which brings d3's zoom, drag and selection with it. The main bundle grew by 0.5 KB, all of it the shared query hook (`api/hooks.ts`). Whether to accept the overrun or look for a lighter renderer is the maintainer's call; nothing outside `/graph` pays for it.

**Measured at G3 (2026-12-11):** the workbench, the check's actions, pins and saved views added 11.9 KB, so the chunk is 277.5 KB of JS (92.8 KB gzipped) and 15.5 KB of CSS; the main bundle did not move.

**Measured at G4 and G5 (2026-12-11):** the settings line and its link added 0.55 KB, so the chunk is 278.05 KB of JS (93.0 KB gzipped); the command palette's Graph actions added 0.5 KB to the main bundle.

## G4 · Settings, as built

The `graph:` block of `_data/fleet.yml` is the `Graph` model in `tools/fleetcore/settings/models.py`, and `graph.py` reads it through `fleetcore.settings` into one frozen `Config` that every builder, check and view takes from the graph it is given ([FLEET-GRAPH.md § Settings](../FLEET-GRAPH.md#settings)).

- **On the Config page:** `cache_s`, `depth`, `limit` and `diff_base`. They are ordinary `x-edit: console` fields, so the page lists them under **Fleet graph** with no page code of its own, and every door that is given no depth, limit or base uses them: the CLI, the API, `fleet_graph` (`0` means the setting) and the page, which also says which values it is using and links to the block.
- **In the file only:** `severity`, `route_exempt`, `command_exempt` and `parts`. Raising a severity to error fails `dash graph check` and the hub's graph test, and an exemption hides a finding, so by the guardrail below these change by pull request. The model's default for each exemption list is empty: the lists are this hub's routes and commands, not the framework's, and they live in the file.
- **Deferred to ADR 0021:** the four knobs save through today's `PUT /api/config` path (it splices the one block and never commits) until S4 gives every section one write path with a preview and a `plan_id`. The page's pins and saved views stay in their two browser keys until S3's preference registry gives them a home and a reset. Neither is a graph change; both land for every section at once.
- **One side change:** `by_file` now writes a non-empty default into the schema, which the graph needs for `parts` and `severity`. Three existing fields gain a declared default as well (`issue_pipeline.assisted_types`, `assisted_sizes`, `ai_auth.methods`); their readers read the file, so nothing they do changes.
- **A diff across the change:** `graph diff --base origin/main` from this branch drops 30 notes, because the base has no `graph:` block and so no exemptions. They are the 30 the exemptions silence. Once the block is on `main`, a diff compares like with like, and a pull request that adds an exemption shows the note it silences.

## G5 · Every door, as built

- **Terminal dash:** tab **8 Graph** in `tools/tui/app.py` calls `graph.view()` and draws its rows with `graph.lines()`, the one row function in `fleetcore` for a terminal: the findings first, a node typed after `/`, `s` stepping neighbourhood → impact → lineage, `enter` recentring and `esc` going back. Keys v1 already bound `1`–`9`, so the shared key table did not change.
- **Claude Code, the assistant, the palette, the editor:** `/harness:graph` gained `report` and `diff`; the Graph brief names report, diff and export; the palette has four **Graph:** actions and the `graph:` block; `.vscode/launch.json` has F5 entries for the report and the diff.
- **The public site:** kept "needs a console", for the reasons in [FLEET-GRAPH.md § The public site](../FLEET-GRAPH.md#the-public-site); the scenario `test/verify/scenarios/graph.yml` holds it.
- **Parity:** `graph diff --base origin/main` adds no finding, so the epic brought no surface-parity note. The terminal dash is not one of the four surfaces the graph models, so its new tab is not a node.
- **Records:** the feature fragment `docs/features/features.d/graph-module.yml` (with `FR-NEW:graph-every-door`) and `docs/changelog.d/graph-module.md`; the evidence is `test/evidence/graph/`.

## The module contract

What each later phase delivers, on which doors, and what proves it. A door is a way in: the page, the CLI (`tools/dash graph`), the API (`/api/graph`), MCP (`fleet_graph`), the terminal dash and the editor.

| Phase | Delivers | Doors | Evidence |
| --- | --- | --- | --- |
| G2 · Visuals | the neighbourhood, the impact and lineage trees, a path between two nodes, the kind overview, findings on the drawing, the state in the URL, the lists kept as the twin | the page; the API gains `families`, the kind links and a path's node labels (additive) | `graphView.test.ts`; `test/evidence/graph/` |
| G3 · Tools | the workbench (every action, with its CLI and MCP twins), the change-impact report, graph diff, findings to action, saved views | `report`, `diff` and `export` on the page, CLI, API and MCP in one change | `test_fleetcore_graph.py`; the evidence bundle |
| G4 · Configuration | a `graph:` section of `_data/fleet.yml` declared as an ADR 0021 model; `graph.py` reads it through `fleetcore.settings`; the exemptions move out of code | the Configuration page; `tools/dash config explain graph` | `test_fleetcore_settings.py`, `test_fleetcore_graph.py` |
| G5 · Every door | the terminal dash's Graph view, `/harness:graph`, the assistant's brief, the editor's F5 entries, the docs, the feature entry, the public-site decision | all | `graph check` parity notes do not grow; `test_vscode_launch.py`; the evidence bundle |
| G6 · Retro | this record's retro, the playbook, the issue form, the module scorecard, the next module | `tools/dash graph modules` and the same action on every door | the scorecard covers every console module |

## Guardrails

- The graph stays a read model built from the checkout ([ADR 0010](../adr/0010-fleet-graph-and-outcome-learning.md)): no store, no network, no model. `$0` at run time. Diff reads its base from git objects into a temporary directory and never checks it out over the working tree.
- Every action lands in `fleetcore` first and every door calls that one function (ADR 0010 decision 7).
- No GitHub write: a finding becomes an issue body to copy, not a filed issue.
- Settings change through ADR 0021's one path; a change that would make the drift gate fail is a file edit by a gated PR, never a form field.
