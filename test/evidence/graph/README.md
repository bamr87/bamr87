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

`tools/console/run.sh` from this worktree on `127.0.0.1:4011`, with its state in a scratch directory and the page built by `vite build`, driven by a Playwright script that is not committed (playwright-core with Chromium, headless). The graph then held 1,987 nodes and 3,040 edges from 17 inputs; the check had 0 errors, 2 warnings and 48 notes. No console error was logged in any capture, and no capture scrolled sideways (`scrollWidth − innerWidth` was 0 for all 15). Desktop captures are the 1280×800 viewport; phone captures (390×844) are the whole page, and at that width the attribute and edge tables scroll sideways inside their own cards (a table scroll container 350 wide holding a 420 and a 640 wide table) while the page does not.

| Image | What it shows |
| --- | --- |
| `console-overview--desktop.png`, `console-overview--mobile.png` | the overview: every kind as a box coloured by family, every relation between two kinds with its count, and the table twin under it |
| `console-node--desktop.png`, `console-node--mobile.png` | `loop:hub/fleet-pulse` drawn with its neighbourhood: its repo, its switch variable and group, the workflow it runs, the agent that is part of it; the mode switch, the pin and **Change-impact report** |
| `console-impact--desktop.png` | `claude-cost` (a tail of `action:bamr87/bamr87:claude-cost`) as an impact tree two steps deep: the workflows that use it and what depends on them |
| `console-node-dark--desktop.png` | the same loop's lineage in the dark theme |
| `console-path--desktop.png` | the path from `var:FLEET_PULSE_ENABLED` to `source:actions-usage`, four hops, each relation named |
| `console-check--desktop.png`, `console-check-dark--mobile.png` | the check: the tally, each rule with its fix and the file to make it in, and 50 findings each with **Copy as an issue** (nothing is filed); **Run the check as a job** |
| `console-wb-report--desktop.png`, `console-wb-report--mobile.png`, `console-wb-report-dark--desktop.png` | the workbench's change-impact report for `.github/workflows/fleet-pulse.yml` (and, dark, for `claude-cost`), with its terminal twin `tools/dash graph report .github/workflows/fleet-pulse.yml --json` and MCP twin `fleet_graph({"action":"report","node":".github/workflows/fleet-pulse.yml"})`, and the line naming the settings it uses with the link to the `graph` block |
| `console-wb-diff--desktop.png`, `console-wb-diff-dark--mobile.png` | `diff` with the base left empty, so `graph.diff_base` (`origin/main`, `cba4c0ae8`): 1,987 → 1,987 nodes, 3,040 → 3,040 edges, findings +0 −30. The 30 notes dropped are the surface-parity exemptions G4 moved from code into `_data/fleet.yml` `graph:`, which `origin/main` does not have yet (docs/prd/GRAPH-MODULE.md, G4); no finding is added |
| `console-wb-export--desktop.png` | `export` of one kind (`loop`) with its download |
| `console-config-graph--desktop.png` | the link's landing: Config → **Fleet graph** (`/config/graph`), the block's description and its four console fields, `cache_s` 30, `depth` 3, `limit` 40, `diff_base` origin/main; severity, exemptions and builders are not fields (the file only) |
| `console-palette--desktop.png` | the command palette with `Graph:` typed: **Graph: report**, **diff**, **check** and **export**, the `graph-check` operation and the `graph:` config block; picking **Graph: diff** opened `/graph?tab=workbench&act=diff` |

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
