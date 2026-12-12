# The Graph module: the fleet graph drawn, its tools and its settings, on every door — evidence

> **Feature:** `HUB-NEW:graph-module` (epic #1106; builds on `HUB-096`) · **Scenario:** `test/verify/scenarios/graph.yml` · **Result:** **PASS** (2/2 viewports on the public build) plus a scripted pass on a worktree console and the terminal dash · **Captured:** 2026-12-11.

Nothing was written anywhere. The graph is read from the checkout; no issue was filed, no setting was saved, no job was run.

## The public build (the scenario)

The public site was built at the root into a scratch directory with the steps of `tools/console/build-pages.sh` (`CONSOLE_BASE=/`): the `vite build` half on the host, where npm is, and `snapshot.py` in the session, where PyYAML is. It was served statically on `127.0.0.1:4021`, and `test/verify/runner.mjs --only graph` replayed the scenario, with `@playwright/test` 1.65.2 installed in a scratch directory and nothing installed in the checkout. At both viewports `/graph` answered 200, the page header read **Graph**, the **Runs on a console** banner was shown, nothing was drawn (`.react-flow` 0), no workbench was rendered, and the page did not scroll sideways. That is the behaviour docs/FLEET-GRAPH.md "The public site" records.

| Image | Viewport | What to look at |
| --- | --- | --- |
| `desktop-graph-public.png` | 1280×800 | the page under Harnesses → Graph, its description, and the banner saying the graph is read from the checkout on the operator's machine |
| `mobile-graph-public.png` | 390×844 | the same at phone width |

Raw data: [`report.json`](report.json).

## A running console

`tools/console/run.sh` from this worktree on `127.0.0.1:4011`, with its state in a scratch directory and the page built by `vite build`, driven by a Playwright script that is not committed (playwright-core with Chromium, headless). The graph then held 1,987 nodes and 3,040 edges from 17 inputs; the check had 0 errors, 2 warnings and 48 notes. No console error was logged in any capture, and no capture scrolled sideways (`scrollWidth − innerWidth` was 0 for all 15). Two of the 15, the overview at each width, are not kept: the overview was rebuilt afterwards and has its own captures below. The five drawings of a node (`console-node--*`, `console-impact--desktop.png`, `console-node-dark--desktop.png`, `console-path--desktop.png`) were taken again after it, on the dev server described below, because two family colours changed with it (surfaces and governance exchanged hues); the path between the same two nodes was four hops in the first capture and is two now. The check, workbench, Config and palette captures are the first ones. Desktop captures are the 1280×800 viewport; phone captures (390×844) are the whole page, and at that width the attribute and edge tables scroll sideways inside their own cards (a table scroll container 350 wide holding a 420 and a 640 wide table) while the page does not.

| Image | What it shows |
| --- | --- |
| `console-node--desktop.png`, `console-node--mobile.png` | `loop:hub/fleet-pulse` drawn with its neighbourhood: its repo, its switch variable and group, the workflow it runs, the agent that is part of it; the mode switch, the pin and **Change-impact report** |
| `console-impact--desktop.png` | `claude-cost` (a tail of `action:bamr87/bamr87:claude-cost`) as an impact tree two steps deep: the workflows that use it and what depends on them |
| `console-node-dark--desktop.png` | the same loop's lineage in the dark theme |
| `console-path--desktop.png` | the path from `var:FLEET_PULSE_ENABLED` to `source:actions-usage`, two steps through the Fleet Pulse agent, each relation named |
| `console-check--desktop.png`, `console-check-dark--mobile.png` | the check: the tally, each rule with its fix and the file to make it in, and 50 findings each with **Copy as an issue** (nothing is filed); **Run the check as a job** |
| `console-wb-report--desktop.png`, `console-wb-report--mobile.png`, `console-wb-report-dark--desktop.png` | the workbench's change-impact report for `.github/workflows/fleet-pulse.yml` (and, dark, for `claude-cost`), with its terminal twin `tools/dash graph report .github/workflows/fleet-pulse.yml --json` and MCP twin `fleet_graph({"action":"report","node":".github/workflows/fleet-pulse.yml"})`, and the line naming the settings it uses with the link to the `graph` block |
| `console-wb-diff--desktop.png`, `console-wb-diff-dark--mobile.png` | `diff` with the base left empty, so `graph.diff_base` (`origin/main`, `cba4c0ae8`): 1,987 → 1,987 nodes, 3,040 → 3,040 edges, findings +0 −30. The 30 notes dropped are the surface-parity exemptions G4 moved from code into `_data/fleet.yml` `graph:`, which `origin/main` does not have yet (docs/prd/GRAPH-MODULE.md, G4); no finding is added |
| `console-wb-export--desktop.png` | `export` of one kind (`loop`) with its download |
| `console-config-graph--desktop.png` | the link's landing: Config → **Fleet graph** (`/config/graph`), the block's description and its four console fields, `cache_s` 30, `depth` 3, `limit` 40, `diff_base` origin/main; severity, exemptions and builders are not fields (the file only) |
| `console-palette--desktop.png` | the command palette with `Graph:` typed: **Graph: report**, **diff**, **check** and **export**, the `graph-check` operation and the `graph:` config block; picking **Graph: diff** opened `/graph?tab=workbench&act=diff` |

## The overview, rebuilt

Captured 2026-12-11 after the Explore tab, on the page's dev server (`tools/dash ux serve`, 127.0.0.1:5173) over a worktree console on 127.0.0.1:4018, driven through the Playwright MCP server (Chromium, headless). The summary then held 1,987 nodes in 22 kinds and 6 families, 3,040 edges in 24 relations, 0 errors, 2 warnings and 48 notes from the check, and 17 inputs, all read. No console error was logged in a capture, and `scrollWidth − innerWidth` was 0 at 1280, 935 and 390 wide. `tools/dash ux audit --only /graph --viewport all` found nothing on the page in its three layouts (desktop, beside the assistant, phone).

| Image | What it shows |
| --- | --- |
| `console-overview--desktop.png` | `/graph` at 1280×800: the four tiles (1,987 nodes, 3,040 edges, 2 check warnings, 17 inputs read), the families as one thin bar over their kinds as ranked bars on one scale, and **Start from a node** with the search and the eight most connected nodes (`bamr87/bamr87` first, 221 edges) |
| `console-overview-flow--desktop.png` | the same page scrolled to **How the kinds connect**, the pointer on `workflow`: its 9 bands stay lit, the other 21 fade, and the tooltip reads 225 nodes, 843 edges drawn; under the diagram, the three pairs a flow cannot carry |
| `console-overview-dark--desktop.png` | the whole page in the dark theme with the governance family hidden (`?hide=governance`): 15 kinds drawn where 22 were, and `page` named as having no link left |
| `console-overview--mobile.png` | 390×844, the whole page: tiles two across, families two across, the start list, and the diagram scrolling sideways inside its own card while the page does not |

Also walked, without a capture: a click on the `loop` row opened the Node tab with the search set to that kind; the second most connected row opened `?node=source%3Agithub-live`; the check tile opened `?tab=check`; `lifehacker` in the search listed ids and the first opened as the node; a click on `source` in the diagram opened the Node tab on that kind; pointing at the `agent` row lit 6 bands and faded 24; the band from `feature` to `file` named its four relations in the tooltip (601 edges: `tested_by` 273, `documented_in` 161, `implemented_in` 127, `verified_by` 40). The unit tests (`graphOverview.test.ts`, 18) hold the families and kinds, the loop-free flow, the tiles and the colour roles. The six family colours were run through the dataviz palette checker in family order on each surface (`#ffffff`, `#151a20`): every check passes, the worst neighbours ΔE 16.1 apart in light and 16.0 in dark under colour-vision deficiency.

Not checked: a real GPU or the maintainer's own browser, a screen reader, and the production build of this tab under the console's content security policy (the Explore tab's build was; this tab adds no worker and no inline script).

## The Explore tab (Sigma.js)

Captured 2026-12-11 after G6, again the same day after the family colours changed with the overview, and a third time after the tab's movement was built (below), on the page's dev server (`tools/dash ux serve`, 127.0.0.1:5173) over a worktree console on 127.0.0.1:4018, driven through the Playwright MCP server (Chromium, headless, WebGL in software). The tab drew 1,987 nodes and 2,995 lines (3,040 edges, the relations between the same two nodes sharing one) with 209 edgeless nodes in rows under them. No console error was logged, and `scrollWidth − innerWidth` was 0 in the captures at both widths.

| Image | What it shows |
| --- | --- |
| `console-explore-settling--desktop.png` | `/graph?tab=explore` 120 ms after the canvas appears: the drawing is on screen while the layout is still moving it, with the "Settling the layout" pill and its progress at the top of the stage |
| `console-explore--desktop.png` | the same address once settled, at 1280×800: the whole graph coloured by family, the largest hubs named (`bamr87/bamr87`, `bamr87/it-journey`, `github-live`), the family chips with their counts, the search, and the zoom, fit and full-screen buttons |
| `console-explore-picked--desktop.png` | `?tab=explore&node=workflow:bamr87/bamr87:fleet-pulse`: the drawing opens centred on Fleet Pulse with what its 26 lines reach lit and each relation written on its line, the rest faded, and the card (3 in, 23 out) with **Neighbourhood**, **Impact**, **Lineage**, **Path from here** and **Centre** |
| `console-explore-dark--desktop.png` | the dark theme with the governance family hidden (`&hide=governance`): the renderer is made again with the theme's colours and the hidden family's nodes and edges are gone |
| `console-explore--mobile.png` | 390×844, the whole page: chips and search wrap above the drawing, which does not scroll the page sideways |

Also walked, without a capture: hovering `repo:bamr87/bamr87` lit its 221 lines and faded the rest; a click on it put `node=repo%3Abamr87%2Fbamr87` in the address and showed its card (56 in, 165 out); dragging it moved it with its lines and picked nothing; **Impact** on Fleet Pulse's card opened the Node tab at `?node=…&mode=impact` with 21 nodes drawn, and Back returned to the Explore tab; typing `lifehacker` in the search listed matching ids and picking one centred the drawing on it. The unit tests (`graphExplore.test.ts`, 26) hold the merge, the sizes, the names, that two layouts of the same graph are equal however their iterations are shared among frames, and the rules of the movement. The built page (`vite build`) was then opened from the worktree console itself, under its `script-src 'self'` policy, at `/graph?tab=explore&node=repo:bamr87/bamr87`: the Explore chunk was fetched only then, the card showed, and no error or policy refusal was logged.

### How the drawing moves

Walked 2026-12-11 on the same servers at 1335×954, reading the renderer's state while the page was driven (a temporary handle on the renderer, removed before the checks below). Nothing here is a frame rate: the browser was headless with WebGL in software, so what is shown is that each value moves through its range instead of jumping.

| Step | What happened |
| --- | --- |
| Open the tab, nothing cached | The drawing was on screen from the first frame with the "Settling the layout" pill; the layout finished 2.5 s later in 16 frames, the pill went, node drag came on and the frame was fixed (`autoRescale` `true` → `once`) |
| Rest the pointer on `source:github-live` | The rest faded over the samples 0 → 0.01 → 0.28 → 0.7 → 0.99 (30 ms apart); 138 nodes and 137 lines lit; the node stayed at opacity 1, an unrelated node went to 0.1 |
| Move to `repo:bamr87/it-journey` | The sets cross-faded (0.02 → 0.43 → 0.92 → 1) with the old set of 138 kept until the fade ended, then 57 lit |
| Leave the drawing | The light held for the leave delay, then returned 0.94 → 0.6 → 0.19 → 0, and every lit flag was let go |
| Hide and show the governance family | Faded 0.18 → 0.53 → 0.86 and was hidden only when the fade ended; `hide=governance` entered and left the address; showing it ran in reverse |
| Open at `?node=workflow:bamr87/bamr87:fleet-pulse` | After the settle the camera glided to it (ratio 1 → 0.92 → 0.45 → 0.22) and the node sat at the stage's centre (0.5, 0.5) with its 27 nodes lit |
| Click a neighbour at 89% of the stage's width | The camera followed over about 400 ms and the node ended at the centre; clicking the same node again, now in the middle, moved nothing |
| Zoom out, then fit | Eased both ways (fit: 0.38 → 0.68 → 0.96 → 1) |
| Switch the theme with the camera moved | The renderer was made again in the dark colours and the camera state was identical before and after; the picked node stayed lit |
| Drag `repo:bamr87/it-journey` 330 px | It moved; `source:github-live` stayed at the same pixel, and the address did not change |
| Close the card | It was at opacity 0.85 80 ms later and gone after the fade |
| Leave for the Overview tab and come back | No pill: the kept layout was drawn at once, and the camera returned to the address's node |
| Reduced motion (`prefers-reduced-motion: reduce`) | The loader ("Laying out 1,987 nodes"), then the finished drawing with no pill; the camera was already on the address's node, the zoom duration was 0, and a family hid within one sample |
| 390 px wide | No sideways scroll; the stage was 350 px |
| The production build, from the worktree console | `/graph?tab=explore&node=…` under `script-src 'self'`: the pill, the settle, the card, a family hidden and shown, fit; no error or policy refusal |

Three defects were found and fixed on the way: the pill sat at the foot of the stage, below the fold at 1280×800 and 1335×954, and is now at its top; the camera glided to where the node had been a frame before the layout stopped (far off the drawing), because the renderer's last frame was read instead of the graph; and under reduced motion the camera did not go to the address's node, because the preference was learned an effect late, after the glide had been spent on a renderer that was then replaced.

Not checked: a real GPU or the maintainer's own browser, so no frame rate; touch (pinch and drag) on a phone; full screen after the change.

## The module scorecard (G6)

Captured the same day on the same worktree console, after G5's commit.

| Image | What it shows |
| --- | --- |
| `console-wb-modules--desktop.png`, `console-wb-modules-dark--desktop.png` | the workbench's `modules` action: 46 modules, the lowest first, each with its total and its five scores (red 0, yellow 1, green 2), the zeros per dimension above the table, and the terminal and MCP twins `tools/dash graph modules --json` and `fleet_graph({"action":"modules"})` |
| `console-wb-modules--mobile.png` | the same at phone width, full page; the total sits beside the module's name and the five scores scroll inside the table, the page itself does not |

The walk read 46 rows, Toolbox first at 0 and Graph last at 10; the first row's tools score carries its reason for assistive technology (`tools 0: 0 MCP tool(s), 0 operation(s)`); the Toolbox link opened `/toolbox`; and **Graph: modules** in the command palette opened `/graph?tab=workbench&act=modules`. No console error, and no sideways scroll at either width. `GET /api/graph?action=modules` returned the same `module-scorecard/v1` document as `tools/dash graph modules --json`.

A save of the Config page's write path was checked on a scratch copy of `_data/fleet.yml`: `graph.depth` 4 and `graph.diff_base` `origin/develop` changed those two lines and kept their comments, and `graph.severity` was refused as not editable from the console.

## The terminal dash

`tools/tui/app.py` run headless by Textual's pilot against this checkout at 160×44, saved as SVG by Textual's own screenshot (open one in a browser).

| Image | What it shows |
| --- | --- |
| `tui-graph-findings.svg` | tab **8 Graph** on first opening: the counts, the check's tally, the 50 findings with the warnings first, and the defaults line (depth 3, 40 rows, `_data/fleet.yml graph:`) |
| `tui-graph-node.svg` | `loop:hub/fleet-pulse` typed after `/`: its edges out (`—gated_by→`, `—in_group→`, `—runs→`) and in (`←owns—`, `←part_of—`) |
| `tui-graph-impact.svg` | `s` once: the impact of the same loop, the agent that is part of it |

## Every door

- **CLI, API, MCP:** `report`, `diff` and `export` return the same document from `graph.view()` (`tools/test_fleetcore_graph.py`, `tools/console/test_console.py`, `tools/console/test_mcp_aci.py`).
- **Terminal dash:** the Graph tab above (`tools/tui/test_app.py` `t_graph_tab`).
- **Claude Code:** `/harness:graph` takes `report` and `diff` (`.claude/commands/harness/graph.md`).
- **Assistant:** the Graph brief names report, diff and export (`tools/console/test_assist_briefs.py`).
- **Editor:** F5 entries for the report and the diff beside summary-and-check and impact (`tools/test_vscode_launch.py`).
- **The scorecard (G6):** `modules` on the CLI, API, MCP (both servers and `aci.py`), the workbench, the palette, `/harness:graph` and an F5 entry (`tools/test_fleetcore_graph.py` `ModulesTests`).
- **Parity:** the diff against `origin/main` adds no finding, so no surface-parity note came with the epic.
