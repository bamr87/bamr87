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
| Sigma.js + graphology | MIT | WebGL, draws every node at once | **skip** at G1: no need on the list asked to see 1,987 nodes at once; **adopted** the same day for the Explore tab, when the maintainer asked for one ([below](#explore--every-node-at-once-drawn-by-sigmajs)) |
| vis-network | Apache-2.0 or MIT | Canvas, physics layout | **skip**: same reasons as Cytoscape |
| d3-force | ISC | A force layout, no renderer | **skip**: a force layout moves on every load; the needs ask for a layout that reads the same twice |
| Mermaid | MIT | Text-to-diagram (starred, the archify radar) | **skip** for the page: static, not explorable; archify stays the static illustration layer |
| Grafana node graph panel | AGPL-3.0 (Grafana) | In the stack already | **skip**: no drill-down into the hub's own records; a linked view at most |
| archify (vendored) | MIT | Static, validated diagrams | **keep** for documentation diagrams, not for exploration |
| O1's lists and tables | the hub's | Already there; keyboard and screen-reader friendly | **keep** as the accessible twin of every drawing |

## G1 · Decision

**Adopt React Flow; build the four layouts in-house; add no layout engine.**

- **One renderer for the console.** React Flow, the replay PRD's pick, so the replay views (#624) and this page draw with the same library. A node is a React component, so it carries the theme, a kind badge and a findings badge like the rest of the console.
- **Layouts are pure functions in `web/src/pages/graphView.ts`, unit-tested.** The page draws four things, and none needs a general layout engine: a node's neighbourhood (what points in on the left, what it points to on the right, grouped by relation), a walk (columns by depth, each node beside the one it was reached from; the API already returns both), a path (one row) and the overview (the 22 kinds in columns by family, joined by the relations between them). A pure layout reads the same on every load and is tested without a browser. The overview's kind map was replaced the same day: see **Overview** below.
- **The overview is drawn at the level of kinds.** A drawing of all 1,987 nodes answers none of the needs above. The kind map shows what the graph holds and how the maps join, with counts; a click on a kind lists its nodes.
- **ELK waits for a need.** If the replay's compound views need ports or nested layouts, ELK goes in behind the same renderer, after the license review its plan names. The renderer does not change.
- **Colours come from the theme.** Kinds are coloured by family (governance, code, control, agents, surfaces, repos), declared once in `fleetcore/graph.py` so the terminal dash colours them the same way, and mapped to theme roles in each colour scheme: the two series roles and, since the overview was rebuilt, four family roles checked with them as one palette (**Overview** below). A kind is always written out too, so colour is never the only cue.

**Budget.** The renderer is loaded by the `/graph` route's own chunk, so the main bundle does not grow. That chunk may grow by at most 200 KB of minified JS and 40 KB of CSS for React Flow and the page's own code, measured by `vite build` (G2 records the number).

**Measured at G2 (2026-12-11, `vite build`, against `origin/main`):** the Graph chunk went from 7.9 KB to 265.6 KB of JS (89.7 KB gzipped), **58 KB over the budget**, and from none to 15.2 KB of CSS. The estimate counted React Flow's own 149 KB file and missed `@xyflow/system`, which brings d3's zoom, drag and selection with it. The main bundle grew by 0.5 KB, all of it the shared query hook (`api/hooks.ts`). Whether to accept the overrun or look for a lighter renderer is the maintainer's call; nothing outside `/graph` pays for it.

**Measured at G3 (2026-12-11):** the workbench, the check's actions, pins and saved views added 11.9 KB, so the chunk is 277.5 KB of JS (92.8 KB gzipped) and 15.5 KB of CSS; the main bundle did not move.

**Measured at G4 and G5 (2026-12-11):** the settings line and its link added 0.55 KB, so the chunk is 278.05 KB of JS (93.0 KB gzipped); the command palette's Graph actions added 0.5 KB to the main bundle.

## Explore · every node at once, drawn by Sigma.js

**The ask (2026-12-11).** With G1 to G6 built, the maintainer paired with the page and asked for graph visuals to explore, then: "use an existing tool/plugin/repo that does this well, and embed it." That is the need G1's list did not have, the one its Sigma.js row was skipped for: see the whole graph, find the hubs and the clusters, and walk from one node to the next by eye.

**Prior art (§ 10.8).** The radar has no renderer: of the 8 starred repos matching `graph` none draws one. The candidates for a whole-graph view:

| Candidate | License | Fit here | Verdict |
| --- | --- | --- | --- |
| Sigma.js 4 + graphology + `graphology-layout-forceatlas2` | MIT | WebGL, built for thousands of nodes; zoom, pan, node drag, hover and click events, and label culling by zoom are its own; ForceAtlas2 is Gephi's layout, with no random part | **adopt** for this one tab |
| Gephi Lite, framed | GPL-3.0 | The whole exploration tool, itself built on Sigma.js | **skip**, not tried: the hosted copy would have to read a loopback console's export from a public origin and would put a third-party page inside a console that can write; a copy of our own means vendoring a GPL-3.0 application build |
| Cytoscape.js | MIT | Canvas, many layouts | **skip**, not tried: G1's reasons stand |
| `react-force-graph`, d3-force | MIT, ISC | Canvas or three.js, a simulation that runs in the page | **skip**, not tried: the drawing moves on every load (G1), and a name is a tooltip unless it is drawn by hand |
| React Flow (the page's renderer) | MIT | DOM nodes | **skip** for this view: 1,987 cards and 3,040 SVG paths is what `DRAW_MAX` exists to avoid |

**Decision.** React Flow stays the renderer of every drawing a layout function lays out (neighbourhood, walk, path, and the replay's views; the overview too, until it was rebuilt, below). Sigma.js draws one thing, the whole graph, in the **Explore** tab. Nothing of the page's own is rebuilt in it: a click picks a node, which is the page's `node`, and the Node and Path tabs take over from there.

**As built.** `web/src/pages/GraphExplore.tsx` (the Sigma renderer, the console's own zoom, fit and full-screen buttons, the family chips, the search, the picked node's card) and `graphExplore.ts` (pure, `graphExplore.test.ts`):

- **The data** is `export`, the document every door already returns: no new route, action or setting. Relations between the same two nodes share one line, written out when the node is lit.
- **The layout reads the same twice**, G1's objection to a force layout: each node starts from a seed that depends only on its family and its place in the export, and ForceAtlas2 runs a fixed 320 iterations (about 3.5 ms an iteration here with Barnes-Hut, measured in Node), so the same graph gives the same drawing, however the iterations are shared out among the frames (below, and a test holds it). The 209 nodes with no edge sit in rows under it. A laid-out graph is kept for the session, so coming back to the tab is immediate.
- **No web worker.** ForceAtlas2's worker is built from a blob, which the console's `script-src 'self'` refuses; the iterations run on the page's own thread instead, a few in each frame.
- **Exploring:** scroll to zoom, drag to pan or to move a node (once the layout has settled), rest the pointer on a node to light it with everything it touches, click to pick it. Names appear for the hubs first and for more nodes with each zoom; a lit node's neighbours and relations are named when there are 28 or fewer. The family chips hide a family (the address's `hide`, shared with the overview), the search centres on a node, and `?tab=explore&node=…` opens on one.
- **Colours** are the families' theme colours, read from the page at creation because WebGL takes no CSS variable; the renderer is made again when the colour scheme changes.
- **The accessible twin** is the Node tab: a WebGL canvas has no keyboard path, and the page says so under the drawing.

**Budget.** Sigma.js 4.1.0, graphology 0.26.0 and ForceAtlas2 0.10.1 are a chunk of their own, loaded when the tab is opened: 465.8 KB of JS (118.5 KB gzipped) and 0.7 KB of CSS (`vite build`, 2026-12-11); 472.0 KB (120.7 KB gzipped) and 1.4 KB of CSS with the movement below. Against the same build of the commit before it, the Graph chunk grew by 0.65 KB (279.50 to 280.15 KB) and the main bundle by 0.04 KB. That is a second renderer and more than twice G1's whole budget for the route, paid only by a visit to this tab; whether it stays is the maintainer's call, as G2's overrun is.

**Not done here.** The check's severity is not drawn on the nodes, an edge's class (depends, produces, contains) is not told apart by its line, and the terminal dash has no such view (a terminal cannot draw it; its Graph tab keeps the lists).

### How the drawing moves

**The ask (2026-12-11).** "Improve the explore tab's graph and interactive tool to be more transitive and smooth with it's visuals/movement." Read here as transitions: every change of state on the tab was a cut. The tab showed a loader for the whole layout and then the finished drawing; a hovered node's neighbours lit in one frame and the rest dropped to a tenth in the same frame; a hidden family vanished; a search hit or the address's node jumped the camera; the card appeared and disappeared; a theme switch threw the view away. If "transitive" meant the graph's reach (a node's neighbours' neighbours lit too), that is the Node tab's **Impact** and **Lineage** today and is not built here.

**Prior art (§ 10.8).** Everything used is Sigma.js 4's own or ForceAtlas2's own: the camera's `animate` with its named easings, function styles that read a graph state, the layout's per-iteration function. One addition was weighed and skipped, not tried: `@sigma/layout-fa2-gpu`, ForceAtlas2 on the GPU, which animates a layout by design. It is another package, and float results on a GPU differ from one machine to the next, so the drawing would no longer read the same twice.

**As built** (`graphExplore.ts` holds each rule as a pure function with its test; `GraphExplore.tsx` applies them):

- **The layout settles in view.** The drawing is shown from its first frame and the nodes move to their places over about 2.4 s (`SETTLE_MS`), with a "Settling the layout" pill and its progress at the top of the stage (its foot is below the fold in most windows). `graphology-layout-forceatlas2`'s `assign()` rebuilds its arrays and forgets each node's last move on every call, so the layout uses the library's own per-iteration function (`iterate`, with `helpers`' `graphToByteArrays`) over arrays built once: the result is the same whether the 320 iterations run one a frame or all at once. `due()` gives each frame the iterations it owes to finish on schedule, 24 at most, so a slow machine settles late instead of freezing. The frame follows the drawing while it settles and is fixed when it stops, so dragging a node afterwards moves that node and nothing else; node drag is off until then.
- **Light fades.** Lighting a node fades the rest back over 220 ms and returns them over the same; moving from one node to the next cross-fades the two sets over 170 ms; a node in both sets does not dip. The pointer has to rest: 45 ms on a first node, 80 ms to change, 150 ms after leaving before the light goes, so crossing the drawing does not flicker it. The opacities and the line's colour and width come from `nodeOpacity`, `edgeOpacity` and `edgeEmphasis`, pushed to Sigma as graph state once a frame.
- **Families fade.** A family chip fades its nodes and their lines over 260 ms and hides them when the fade ends; showing it runs the same in reverse.
- **The camera glides.** A search hit, the address's node and the card's **Centre** glide there with `cubicInOut` over 280 to 760 ms by the distance (`glideMs`), zooming in when the view is wide. A click on a node is followed only when the node is within 16% of the stage's edge or under its own card (`offCentre`): a node already in view stays where the pointer is. The zoom buttons take 260 ms, fit 520 ms, the wheel 300 ms, and a released drag coasts 320 ms.
- **The view is kept.** The renderer is made again when the colour scheme changes (its colours are fixed at creation); the camera's state now carries over, and so does what is lit.
- **The card and the stage** fade in and out (180 ms and 260 ms) instead of appearing.
- **Reduced motion** gets none of it: the layout runs whole behind the loader as before, and every change above is immediate. The preference is read on the first render, not in an effect, so nothing moves before it is known.

**Measured.** In the headless browser this was built in (Chromium, WebGL in software): the settle took 2.5 s in 16 frames, each filled by the layout's arithmetic at about 6 ms an iteration there; Sigma's own share of a frame was 2 to 3 ms to process and 3 to 5 ms to draw. The fades were sampled every 30 to 40 ms and moved as designed (dim 0 → 0.28 → 0.7 → 1; a family 0 → 0.18 → 0.53 → 0.86 → hidden). The production build loads under the console's content security policy with no error.

**Not done here.** A frame rate on a real GPU or the maintainer's own browser was not measured, so "smooth" is shown by the sampled values, not by a number of frames a second. A dragged node does not pull its neighbours: the layout does not run again after it settles, which is what keeps the drawing the same twice. Sigma has no label opacity, so a name appears or goes at the fade's half-way point rather than fading with its node.

## Overview · what it holds, how the kinds connect, where to start

**The ask (2026-12-11).** After Explore, the maintainer asked to "update/replace the overview tab of the graph page", and called its UI/UX terrible. What the tab showed at 1335×954: the kind map in a strip under a third of its canvas's height, its cards too small to read without zooming, its lines crossing under labels that overlapped, and a minimap beside it; then 22 tiles of a kind's name and a count, largest first, saying nothing of what a kind is or which family it belongs to; and no way on from there but the tabs.

**What a first look has to answer.** How big is the graph and is it sound; what does it hold; how do the kinds connect; where do I start.

**Prior art (§ 10.8).** The standing instruction from Explore holds: use what exists. `@mantine/charts` 9.9 (Recharts 3.11) is already the console's chart library (`components/Columns.tsx`).

| Candidate | License | Fit here | Verdict |
| --- | --- | --- | --- |
| `SankeyChart` (`@mantine/charts`, Recharts' `Sankey`) | MIT | Lays the kinds in columns by reach and draws each pair of kinds as a band as wide as its edges, so the crossings are few and wide enough to follow; the layout, the hover events and the tooltip are its own | **adopt** for how the kinds connect |
| `MatrixChart` (`@mantine/charts`), 22 × 22 | MIT | Exact, and nothing crosses | **skip**, not tried: 33 of 484 cells hold a number, the names are rotated, and a chain of kinds cannot be followed across it |
| `Treemap`, `BarsList` (`@mantine/charts`) for what it holds | MIT | Composition at a glance | **skip**, not tried: a treemap's small kinds lose their names, and `BarsList` scales each list to its own largest value, so two families would not compare |
| Sigma.js (the Explore renderer) on a 22-node kind map | MIT | Already on the page | **skip**, not tried: its 466 KB chunk on the tab every visit opens, for 22 nodes |
| React Flow with ELK or dagre | MIT, EPL-2.0 or MIT | Would untangle the old kind map | **skip**, not tried: a layout engine for one drawing, and node-link lines still carry the counts as labels |
| Ranked bars from plain elements, as `components/Charts.tsx` draws them | — | A name, a figure and a bar per kind, every bar on one scale | **adopt** for what it holds and for the most connected nodes |

**Decision.** The overview is a summary of the summary document, not a drawing of nodes: four headline tiles, the nodes by family and kind as ranked bars, the kinds' connections as a Sankey diagram, and a node to start from. React Flow no longer draws it. Explore keeps the whole graph and the Node tab keeps one node.

**As built.** `web/src/pages/GraphOverview.tsx`, `GraphFlow.tsx` (the diagram, a chunk of its own) and `graphOverview.ts` (pure, `graphOverview.test.ts`):

- **The headline** is four tiles: nodes (with the count of kinds and families), edges (with the count of relations), the check (the worst severity it found leads; the tile opens the Check tab) and the inputs read.
- **What it holds** is one thin bar split by family over the six families, each with its kinds as ranked bars, most nodes first. Every bar is drawn against the largest kind, so two families compare. A kind is a button: it lists the kind's nodes in the Node tab, and what the kind is shows on hover and in a table below.
- **Start from a node** has the search, the eight most connected nodes and the pins. The eight are new in the summary document as `hubs` (`Graph.hubs` in `fleetcore/graph.py`: id, kind, label, edges in, out and both), so the API, MCP and `tools/dash graph` (a `hubs` line) return them too.
- **How the kinds connect** is the Sankey diagram: one band for each ordered pair of kinds (30 today), as wide as its edges and coloured by the family it leaves. Pointing at a kind, in the diagram or in the list above it, keeps its links lit and fades the rest; a band's tooltip names its relations with their counts and meanings; a click on a kind lists its nodes. The family chips hide a family (the address's `hide`, shared with Explore).
- **A flow cannot loop**, so the pairs are taken largest first and one that would close a loop is left out, with every kind's edges to itself (three today: repo to repo 43, agent to agent 10, workflow to workflow 6). What is left out is named under the diagram and stays in the table.
- **The twins** are three tables at the foot: every pair of kinds, what each kind is, and the inputs the graph was read from.
- **Around the tab:** the line of counts above the tabs went (the tiles carry it), the saved views sit beside the tab list, and the page's description is two lines where it was three.
- **Colours.** The dataviz palette checker failed the families as they were mapped: agents (magenta) beside surfaces (blue) were ΔE 5.5 apart under protanopia in the light scheme and 3.9 in the dark, and four of the dark ANSI colours, tuned for log text, sat above the dark surface's lightness band. The families now have theme roles of their own (`--family-*` in `theme.ts`, with the two series roles for code and control): surfaces and governance exchanged hues and the dark steps are darker. In family order the worst neighbours are ΔE 16.1 apart in light and 16.0 in dark, and every check passes on both surfaces. Every drawing on the page takes the same roles.

**Budget.** `vite build`, 2026-12-11: the Graph chunk is 288.9 KB (280.2 KB before), the diagram's chunk is 24.9 KB (9.1 KB gzipped), and opening the overview now also loads Recharts, the 331.6 KB chunk (95.8 KB gzipped) the console's column charts already share, with a 2.3 KB tooltip chunk. React Flow is still in the Graph chunk for the Node and Path tabs. So the tab every visit opens costs about 106 KB more over the wire than it did, unless a chart page was opened first.

**Removed.** The `overview()` layout and its tests in `graphView.ts`, the kind tiles, the line weights in `GraphCanvas.tsx`, and the chips half of the legend (now `FamilyChips`, which Explore uses too). `usePrefList` moved to `lib/prefs.ts`, so an edit to `GraphParts.tsx` hot-swaps.

**Not done here.** A relation's class (depends, produces, contains) is not drawn on a band: the tooltip gives its meaning and the Node tab's drawings draw it. The diagram's kinds have no keyboard path of their own: the list above it and the tables are that path. The terminal dash does not show the most connected nodes.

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

## G6 · Retro and the routine

The routine is [docs/MODULE-BUILDOUT.md](../MODULE-BUILDOUT.md), the next epic is filed from [the Module build-out issue form](../../.github/ISSUE_TEMPLATE/module-buildout.yml), and the order comes from the scorecard.

### The scorecard, as built

- **One function, every door.** `tools/fleetcore/modules.py` (`module-scorecard/v1`) scores each module, and `graph.view(action="modules")` serves it, so it is on the CLI (`tools/dash graph modules`), the API, both MCP servers (`aci.py` lists the action), the workbench (action **modules**), the palette (**Graph: modules**), `/harness:graph` and an F5 entry. It reads the checkout and the graph it is handed: no network, no model, no write.
- **A module is a nav item.** The graph has a `page` node for every route, Profile's and the sub-routes included, so the card lists what a person picks in the nav and checks that each one is a `page` node; `ModulesTests` fails if one is not, or has no path or no page file.
- **Config is matched through docs.** A settings section names its doc (`x-docs`), and a module's docs are the ones its brief names plus the ones its features are documented in (the graph's `implemented_in` and `documented_in` edges). Reading the briefs alone found 2 modules with settings; the edges found 7.
- **The terminal dash says which page each tab mirrors.** `TAB_PAGES` in `tools/tui/app.py` is the one new constant there, read by the card as a door.
- **Measured (2026-12-11, `vite build`):** the modules view added 1.45 KB, so the Graph chunk is 279.50 KB of JS (93.4 KB gzipped); the main bundle gained one palette row.

The first card, 2026-12-11: 46 modules. Zeros by dimension: visuals 36, tools 10, config 39, doors 31, evidence 14. The bottom: Toolbox and Terminal at 0; GitHub, Deep dive, Live activity, Logs and Metrics at 1. The top: Graph at 10, Health at 8, Overview at 7.

### Retro

Measured, not estimated. Wall-clock is from `git log --date=iso`: each phase runs from the previous phase's commit, and G1 from the request to implement (2026-12-11 16:40 UTC). Claude use comes from the one Claude Code session that ran the epic: its transcript, each message counted once by id, plus its three context compactions. It is priced with `.github/scripts/dash-gen/ai_activity.py` `PRICING` for `claude-opus-5-5`. The session ran on OAuth, so nothing was billed per token: each figure is an **API-equivalent (estimate)**.

| Phase | Wall-clock | Model calls | Output tokens | API-equivalent (estimate) | Share spent re-reading cached context |
| --- | --- | --- | --- | --- | --- |
| Epic and sub-issues filed (2026-12-03) | 9 min | 29 | 42,561 | $2.50 | 25% |
| G1 · Frame | 7 min | 37 | 38,692 | $4.71 | 38% |
| G2 · Visuals | 11 min | 36 | 74,323 | $4.75 | 42% |
| G3 · Tools | 23 min | 108 | 125,372 | $9.22 | 54% |
| G4 · Configuration | 14 min | 104 | 84,932 | $7.59 | 52% |
| G5 · Every door | 15 min | 85 | 67,593 | $7.16 | 66% |
| G6 · Retro and the routine | 21 min | 114 | 112,403 | $8.96 | 50% |
| **G1–G6** | **1 h 32 min** | **484** | **503,315** | **$42.39** ($44.89 with the filing) |  |

G6 is measured to 18:11 UTC, the last call before its commit. One long session carried every phase, and no subagent ran.

**What slipped.**

- **G2's bundle budget, by 58 KB.** The estimate counted React Flow's own file and missed `@xyflow/system` and the d3 parts it brings. Whether to accept it is still the maintainer's call (§ G1 · Decision).
- **A diff across a new settings block.** Until `graph:` is on `main`, `graph diff --base origin/main` drops the 30 notes the exemptions silence, because the base has none (§ G4).
- **The changelog rule.** The changelog's README says a dash change needs no fragment, but console features have been adding them, so G5 added one. The playbook now says to add one.
- **The editor picker.** The new scenario's id was missing from `verifyScenario` until `tools/focus.py` failed G5; the playbook names the picker.
- **Pre-commit and evidence.** The hooks rewrote trailing whitespace in the terminal captures (SVG) and the end of the runner's report (JSON), which stopped G5's first commit; re-adding them was enough.
- **The browser walks.** The first G5 walk read the Config page before it loaded, picked a node name two nodes share, and typed into the palette before it opened. Each step now waits on a test id, and evidence uses full node ids.
- **G6's own parsers.** The first card gave Desktop an empty path, because its link is a ternary, and an empty path matched every scenario. The hub-wide test (every module has a path, a page file and a page node) now holds that.

**What the routine changes.**

- **Budget the renderer against a measured build**, transitive dependencies included, before choosing it.
- **One session per phase, as an experiment.** Re-reading cached context rose from 38% of G1's cost to 66% of G5's as one session carried the whole epic, and it needed three compactions. The next module runs each phase in a fresh session, handed the record and the phase's issue, and its retro compares the two.
- **Tests go in the module's existing test file**, because a new file that adds a `sys.path` entry grows the architecture ledger, which only shrinks.
- **The playbook carries the rest:** the editor picker with the scenario, the changelog fragment, re-adding what the hooks rewrite.

### The next module, drafted for the maintainer

**Recommendation: Deep dive** (`/deep-dive`, 1 of 10). It is in the card's lowest band, and it is a running loop with its own ledger, doc and MCP tool, so every phase has something real to build on. Toolbox and Terminal score lower, but the dimensions fit them poorly. Toolbox is a catalog whose data is `CATALOG.md`, a main-only generated file, and the Terminal page is itself a door into the terminal dash. GitHub, Live activity, Logs and Metrics are the alternatives at 1. The maintainer picks.

The draft, as the issue form would file it (not filed):

> **epic: the Deep dive module — interactive visuals, tools and configuration in the Harness Console**
>
> **Module:** Harnesses / Deep dive — `/deep-dive`
>
> **Scorecard today (2026-12-11):** total 1 of 10. Visuals 0 (tables and text only); tools 1 (one MCP tool, `deep_dive`, and no console operation); config 0 (no settings section names `docs/DEEP-DIVE.md`); doors 0 (MCP only); evidence 0 (no scenario).
>
> **What the module is today:** one bamr87 repo a day, every repo once per 42-day cycle ([docs/DEEP-DIVE.md](../DEEP-DIVE.md), HUB-029, FR24–FR25). The ledger is `_data/deep-dive.yml` (`deep-dive/v1`), edited only by `tools/deep_dive.py` (`today`, `record`, `refresh`, `rollover`). The page renders its projection `_data/deep_dive.json` as a cycle calendar and a per-repo table, on the console and the public site alike. The `deep-dive.yml` workflow refreshes the tracker daily (`schedule.deep_dive`), and the Quest Log showcase (HUB-066, the `deep-dive-showcase` skill) records each repo's article and posts. There is no `tools/dash` command and no console operation.
>
> **Governed by:** ADR 0021 (settings); constitution § 10.8, § 18, § 20; FR24–FR25.
>
> **Phases:**
>
> 1. Frame: what the maintainer, an agent and a Grok bot ask of the deep dive (today's repo, the cycle's progress and its catch-up days, what each run found and filed, the showcase's state); prior art; the module contract, with the view over the ledger as one `fleetcore` function.
> 2. Visuals: the cycle as a calendar strip (done, missed, catch-up), each repo's score across cycles, and the issues and PRs per run, each with its table twin, published from the committed ledger like today's page.
> 3. Tools: `today`, a `record` preview and `refresh --dry-run` on the page through console operations, each beside its CLI and MCP twins; no new GitHub write.
> 4. Configuration: a `deep_dive:` block for the knobs now in the ledger's header (the owner, the label, the cycle's length) and any constant the Frame record finds in `tools/deep_dive.py`, with the ledger's rows staying data and the workflow's time staying in `schedule:`.
> 5. Every door: `tools/dash deep-dive`, the API, MCP, a terminal dash view, an F5 entry, a slash command, a scenario and its bundle, and the public page kept.
> 6. Retro: measured, with the one-session-per-phase experiment's result, then the next module.
>
> **Guardrails:** the playbook's. The routine's runs and the ledger's writes stay `tools/deep_dive.py`'s, the epic and its phases carry `agent:hold`, and agents never merge.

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
