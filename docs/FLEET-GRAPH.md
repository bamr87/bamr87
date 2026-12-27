# The fleet graph

> Everything the control plane manages and how it relates, as one model you can ask: what depends on this, what does this need, how are these two connected, and what is missing.

The hub keeps a dozen maps, each correct about its own subject: the registry, the workflow atlas, the switches map, the agent inventory, the feature index, the roadmap, the decision logs and four operator surfaces. A question that crosses two of them had no answer short of reading both. The graph joins them, from the committed files and the checkout, in under a second, with no network, no model and no write ([ADR 0010](adr/0010-fleet-graph-and-outcome-learning.md)).

| | |
| --- | --- |
| **Module** | [`tools/fleetcore/graph.py`](../tools/fleetcore/graph.py) (`fleet-graph/v1`) |
| **CLI** | `tools/dash graph [summary \| find \| show \| impact \| lineage \| path \| check \| report \| diff \| export \| modules]`, each with `--json` |
| **MCP** | `fleet_graph` (`action`, `node`, `to`, `text`, `kind`, `depth`, `limit`, `base`); no console needed |
| **API** | `GET /api/graph?action=…&node=…&base=…` · operation `graph-check` |
| **Page** | Harnesses → **Graph** (`/graph`): the drawings, the check and the workbench ([below](#use-the-page)); each loop's own page shows its impact and lineage in its Lineage tab ([ORCHESTRATION.md](ORCHESTRATION.md)). On a running console only: the public site says the page needs one ([below](#the-public-site)) |
| **Terminal** | `tools/dash tui`, tab **8 Graph**: the findings, or a node's neighbourhood, impact or lineage, through the same `view()` ([tools/tui/README.md](../tools/tui/README.md)) |
| **Elsewhere** | `/harness:graph` in Claude Code; the console assistant's Graph brief; the command palette's **Graph** actions; five F5 entries in `.vscode/launch.json` (summary and check, impact of a node, report, diff, the module scorecard) |
| **Settings** | `_data/fleet.yml` `graph:` ([below](#settings)): the console's Config page edits the cache, the default depth and row limit and the diff base; severities, exemptions and builders change by pull request |
| **Tests** | `python3 tools/test_fleetcore_graph.py` (the model, the builders on a fixture checkout, the settings, report and diff, a base read from git objects, the hub's own graph) · `python3 tools/test_fleetcore_mcp.py` · `python3 tools/console/test_console.py` |

## Ask it

```bash
tools/dash graph                                   # counts by kind and relation, and every input read
tools/dash graph find pulse --kind workflow        # nodes by text
tools/dash graph show loop:hub/fleet-pulse         # one node and every edge in and out
tools/dash graph impact claude-cost --depth 2      # what depends on the claude-cost action
tools/dash graph impact _data/actions_usage.yml    # what reads a data file, through the source that names it
tools/dash graph lineage agent:ci:bamr87:fleet-pulse   # what an agent needs: sources, files, actions, secrets by name
tools/dash graph path var:FLEET_PULSE_ENABLED source:actions-usage
tools/dash graph check                             # the findings; exit 1 on an error, or on a warning with --strict
tools/dash graph report .github/workflows/fleet-pulse.yml   # the change-impact report, as Markdown for a PR body
tools/dash graph modules                           # every console module scored, the lowest first (MODULE-BUILDOUT.md)
tools/dash graph diff --base origin/main           # what this checkout adds to or drops from a branch
tools/dash graph export --out /tmp/graph.json      # the whole graph (--kind loop for one kind), when another tool wants it
tools/dash graph diff --base-file /tmp/graph.json  # ...and later, what changed since that export
```

A node is named `<kind>:<key>`, and any unique tail of an id is accepted: `claude-cost` finds `action:bamr87/bamr87:claude-cost`. An ambiguous tail lists what it matched.

<!-- demo:scene what-it-reaches -->

```console
$ tools/dash graph summary
fleet graph · 2138 nodes · 3224 edges · hub bamr87/bamr87
  nodes  action 8 · adr 34 · agent 137 · amendment 50 · cmd 76 · ext 18 · feature 187 · file 480 · group 8 · issue 28 · loop 82 · op 89 · page 63 · repo 48 · req 214 · roadmap 82 · route 112 · secret 13 · source 24 · tool 76 · var 90 · workflow 219
  edges  affects 75 · calls 77 · defined_in 137 · documented_in 187 · gated_by 230 · implemented_in 180 · in_group 82 · manages 45 · owns 435 · part_of 39 · publishes 26 · reads 313 · reads_secret 56 · reads_var 52 · runs 154 · serves 372 · stored_at 19 · targets 82 · tested_by 347 · tracked_by 30 · twin_of 10 · uses 210 · verified_by 53 · writes 13
  hubs   repo:bamr87/bamr87 246 · source:github-live 127 · source:fleet-config 101 · repo:bamr87/it-journey 56 · repo:bamr87/lifehacker.dev 49 · ext:actions/checkout 46 · repo:bash-365/bash-365.com 30 · workflow:bamr87/bamr87:fleet-pulse 27
… 17 more lines
```

```console
$ tools/dash graph impact _data/fleet.yml
102 node(s) depend on file:_data/fleet.yml within 3 step(s): agent 100 · source 2
  source:fleet-config                                                depth 1 via stored_at
  agent:ci:README:aggregate-docs                                     depth 2 via reads
  agent:ci:ai-world-view.github.io:ai-content-review                 depth 2 via reads
  agent:ci:ai-world-view.github.io:framework-pr-reviewer             depth 2 via reads
  agent:ci:ai-world-view.github.io:grow-lineage                      depth 2 via reads
  agent:ci:ai-world-view.github.io:plant-lineage                     depth 2 via reads
  agent:ci:ai-world-view.github.io:secret-expiry-watch               depth 2 via reads
  agent:ci:amrchy:upstream-sync                                      depth 2 via reads
  agent:ci:bamr87:ai-lane                                            depth 2 via reads
  agent:ci:bamr87:fanout                                             depth 2 via reads
  agent:ci:bamr87:fleet-pulse                                        depth 2 via reads
… 91 more lines
```

From the demo: [Ask what a file reaches before changing it](demo/README.md#what-it-reaches).

<!-- /demo -->

## Before a change: report and diff

`report` takes a node or a path in the hub (`.github/workflows/fleet-pulse.yml`, `_data/agents.yml`). A path names its own `file:` node and every hub node defined in it; another repo's file of the same name is not included. The report walks `impact` from each, keeps the shortest route to every node it reaches, and groups them by kind. It lists what would need regenerating or refreshing: a file a workflow publishes, with the workflow, and a source, with its declared writer (or none). It adds the open findings on anything it touched. `markdown` is the same, ready to paste into a pull request body, with each kind folded in a `<details>` block.

`diff` compares this checkout's graph with another and lists the nodes, edges and findings it adds or drops, plus the nodes whose attributes changed, with both values. A finding is identified by its rule and node, so a reworded message is not a change. The base is either a commit or a saved export:

- **A branch, tag or commit** (`--base`, default `graph.diff_base`, which is `origin/main`): `fleetcore/graph_base.py` names the commit with `git rev-parse` and streams `git archive` into a temporary directory, which the graph is built from and which is then removed. Nothing is checked out, the working tree, index and HEAD never change, and nothing is fetched: a ref this checkout does not have is an error. A ref that looks like an option or a range is refused before git sees it. A base is built once per commit and kept in memory, about two seconds the first time. Against `HEAD` on a clean tree the diff is empty.
- **A saved export** (`--base-file`, the terminal only): what `export --out` wrote earlier, rebuilt by `Graph.from_doc` with the settings it was built with, so its findings are the ones it had. The API and MCP take refs only, so neither reads a file path it is given.

An input one side read and the other did not (a file added between the two, or one that is uncommitted or ignored here) is listed under `inputs`, because part of the difference may come from it.

## Use the page

Harnesses → **Graph** on a running console (`tools/dash console`). Everything it shows comes from `/api/graph`, so each view is the document `tools/dash graph … --json` prints. The tab, the node, the mode, the depth and the workbench's fields are in the address: a view can be linked, saved by name, or pinned, and the saved views and pins stay in this browser.

- **Overview:** the headline figures (nodes, edges, the check, the inputs read); what the graph holds, by family and kind, as ranked bars; a node to start from (the search, the eight most connected nodes, the pins); and how the kinds connect, as a Sankey diagram with a band for each pair of kinds, as wide as its edges. Pick a kind to list its nodes, point at one to follow its links, hide a family with its chip. The tables at the foot have every pair of kinds, what each kind is and the inputs.
- **Explore:** every node and edge at once, drawn by [Sigma.js](https://www.sigmajs.org) and laid out by force, so a repo, a source or a shared action shows as a hub with what it touches around it. The layout settles in view over about two seconds, the same drawing every time. Scroll to zoom, drag to pan or to move a node, rest the pointer on a node to light everything it touches, click it to pick it: the card then opens its neighbourhood, impact, lineage or a path from it. The family chips hide a family, the search glides to a node, and names appear for more nodes with each zoom. Each of these changes is eased, not cut, and none of it moves for a reader who asked for reduced motion. The nodes with no edge sit in rows under the drawing. A canvas has no keyboard path, so the Node tab is this drawing's twin.
- **Node:** search, then draw one node. **Neighbourhood** shows its edges in and out; **impact** and **lineage** show the tree of what depends on it and what it needs, to the depth chosen. Click a node to recentre on it, or + to open it in place. A node with a finding carries its severity's colour. The lists under the drawing hold every row, including those the drawing leaves out.
- **Path:** the shortest chain of relations between two nodes, each hop named.
- **Check:** the findings by rule, each with the file its fix is made in, a button to copy one as an issue body (nothing is filed), and the check run as a console job.
- **Workbench:** every action, with the terminal command and the MCP call that return the same document, ready to copy. `report` renders the change-impact report with its Markdown to copy into a pull request; `diff` compares this checkout with a branch, tag or commit; `modules` is the console's module scorecard ([MODULE-BUILDOUT.md](MODULE-BUILDOUT.md#the-scorecard)); `export` downloads the JSON. It says which depth, row limit and diff base it uses when a field is left empty, and links to the `graph` block on the Config page.

## The public site

Pages serves the page as "needs a console" (`LocalOnly`), and that is the decision, recorded in G5 of epic #1106. Every question the page answers is `view()` run over a checkout, and a diff reads git objects, which a static site has neither of. Publishing one would mean either a TypeScript copy of `view()` over an export (733 KB, 69 KB gzipped, on 2026-12-11), which would be a second implementation of the module (ADR 0010 decision 7), or a document computed ahead for every node, mode and depth. The overview alone would fit in a small snapshot, but it answers what exists, not what depends on what, and no public page needs it yet. When one does, `build-pages.sh` writes that snapshot from the committed files, as ADR 0010 allows, and this section changes.

## The model

A node has a kind, a label and attributes. An edge has a relation. Both vocabularies are closed: a builder that needs a new kind or relation adds it to `KINDS` or `RELS` in the module.

| Kind | Is | Read from |
| --- | --- | --- |
| `repo` | the hub or a registry project | `_data/projects.yml`, `_data/fleet.yml` `hub` |
| `workflow`, `action`, `ext` | a workflow file, a hub composite action, an action from elsewhere | the workflow atlas for the hub; `_data/harness_registry.yml` for other repos' AI workflows and crons |
| `loop`, `group`, `var` | a switched loop, its switch group, the repository variable that gates it | `_data/fleet.yml` `switches` |
| `secret` | a secret a workflow reads, by name only | the workflow atlas |
| `agent`, `source` | an AI agent, a data source it reads | `_data/agents.yml` |
| `file` | a file in the hub checkout, with whether it exists | every builder that names one |
| `feature`, `req` | a feature and the PRD requirement it serves | `docs/features/features.yml` |
| `roadmap`, `adr`, `amendment`, `issue` | a roadmap entry, a decision, an amendment, an issue one of them names | `_data/roadmap.yml`, `docs/adr/`, `docs/amendments/` |
| `cmd`, `op`, `route`, `tool`, `page` | a dash command, a console operation, an API route, an MCP tool, a console page | `tools/dash`, `tools/console/core.py`, `app.py`, `mcp_layer/server.py`, `snapshot.py` |

Each relation says which end depends on the other, and that is what `impact` and `lineage` follow.

| The source depends on the target | The target depends on the source | No dependency |
| --- | --- | --- |
| `uses`, `runs`, `gated_by`, `in_group`, `reads`, `reads_var`, `reads_secret`, `stored_at`, `defined_in`, `part_of`, `implemented_in`, `calls` | `publishes`, `writes`, `serves`, `affects` | `owns`, `manages`, `twin_of`, `documented_in`, `tested_by`, `verified_by`, `targets`, `tracked_by` |

Containment carries no dependency on purpose. Every workflow is owned by a repo, so a walk that followed `owns` would reach everything. `path` uses containment only when nothing else connects two nodes, and says so.

## The checks

`tools/dash graph check` prints findings in three severities. Only an error fails it; `--strict` fails on a warning too. Each rule's severity is `graph.severity` in `_data/fleet.yml`; the table gives the default.

| Rule | Default | Means |
| --- | --- | --- |
| `dangling-edge` | error | an edge names a node no builder declared: a builder bug |
| `source-without-writer` | warning | an agent reads a source nothing is declared to write (constitution § 29.4) |
| `loop-without-workflow` | warning | a switched hub loop names a workflow file the hub does not have |
| `scheduled-without-loop` | warning | a hub workflow runs on a cron with no entry in the switches map (§ 17.1) |
| `uses-missing` | warning | a workflow or action calls a hub action or workflow that does not exist |
| `feature-file-missing` | warning | a feature names code, a doc, a test or a scenario that is not in the checkout |
| `route-without-tool` | note | an API route that returns data has no MCP tool that calls it |
| `command-without-operation` | note | a dash command no console operation runs |

Each finding names the file its fix is made in (`RULE_FILES`; a `uses-missing` finding names the workflow that makes the call), so the page links it and an issue copied from it says where to work.

The two notes are the surface-parity audit: what a person can do at a terminal or see on a page that an agent over MCP cannot. An exemption is one line in `graph.route_exempt` or `graph.command_exempt` with its reason (credentials stay out of an agent's reach, a command that starts a surface is not an operation). A test fails when an exemption names something that no longer exists.

How a tool is matched to a route: the layer's source is parsed, and each tool is credited with every `/api/…` path its body names, through helpers and through other tools it calls. A read tool reaches a route's `GET`; a write tool reaches its other methods too. A path the tool builds (`/api/index/{mode}`) reaches every route of that shape. A tool that reads the checkout instead of calling the console reaches no route, which is why the routes it replaces are exempt by name.

## Settings

The `graph:` block of `_data/fleet.yml` holds what the graph does by default; its model is `Graph` in [`tools/fleetcore/settings/models.py`](../tools/fleetcore/settings/models.py) ([SETTINGS.md](SETTINGS.md)). A value left out, or of the wrong type, is the model's default, and a count outside its range is clamped.

| Key | Default | Edited on | What it does |
| --- | --- | --- | --- |
| `cache_s` | 30 | Config page | seconds the console and MCP keep a built graph before reading the checkout again; 0 rebuilds every time |
| `depth` | 3 | Config page | how far `impact`, `lineage` and `report` walk when the caller gives no depth (1–6) |
| `limit` | 40 | Config page | rows a view returns when the caller gives no limit (1–500) |
| `diff_base` | `origin/main` | Config page | what `diff` compares this checkout with when no base is given |
| `severity` | the table above | the file | each rule's severity, merged over the default; an unknown level is ignored |
| `route_exempt`, `command_exempt` | the hub's lists | the file | the surface-parity exemptions, each with its reason; a route key ending in `*` is a prefix |
| `parts` | every builder | the file | the builders that run, in order; one left out leaves its nodes and its checks out, and an unknown name is listed among the graph's problems |

The four knobs are on the console's Config page (**Fleet graph**, `/config/graph`), and the graph page's workbench says which values it is using and links there. The rest change only by pull request, because a severity raised to error fails `dash graph check` and the hub's graph test, and an exemption hides a finding. A caller that gives no depth or limit gets the setting: the CLI's `--depth` and `--limit`, the API's query parameters, and `fleet_graph`'s `depth=0` and `limit=0`. `summary` returns the values in use under `config`, and `export` carries them so a saved export diffs with its own. `summary` also names the eight most connected nodes under `hubs`, each with its edges in, out and both; the CLI prints them as a `hubs` line.

## Limits

- **Declared facts only.** The graph knows that an agent reads a source because the inventory says so. It does not parse Python to find a function that opens a file, so `impact` of a data file lists its declared readers, not every script that touches it.
- **Other repositories are shallow.** For a repo that is not the hub the graph holds what the committed scans hold: its AI workflows, their crons and switches. A workflow there that calls the hub's `claude-run` or `ai-lane` without `claude-code-action` is not in the scan yet, so it is not in the graph.
- **Built, not stored.** Nothing commits the graph and the public site does not serve it. The console caches a build for `graph.cache_s` seconds (30), and a diff's base for as long as it runs (the last four commits asked for).
- **A diff sees committed files.** `git archive` carries what the commit holds, without submodule contents or ignored files. No input the graph reads is either. A few `file:` nodes are ignored paths (the lake, run records): whether one exists here is this machine's state, so a diff against a commit leaves it out and lists the node under `local`.
- **Source-shaped inputs.** The surface builders read `OPS`, `STATIC_ROUTES` and the layer's `@mcp.tool` functions from source. If one of those is restructured, its builder reads nothing and the hub's own test fails on the empty input.

## Adding to it

- **A new registry or surface:** write a `build_<part>` function that adds nodes and edges, register it in `BUILDERS`, add its name to `parts` in the `Graph` model and in `_data/fleet.yml`, and add a fixture case to `tools/test_fleetcore_graph.py`. Parse through the owner's parser when one exists.
- **A new check:** a rule in `RULES` with its fix, its file in `RULE_FILES`, its severity in the `Graph` model's `severity` default and in `_data/fleet.yml` `graph.severity`, the test in `check()`, and a case in `CheckTests`. A check that should fail a pull request is a gated change (ADR 0010 decision 3).
- **A new exemption:** one line under `graph.route_exempt` or `graph.command_exempt` in `_data/fleet.yml`, with the reason. The test that every exemption names something real will hold it.

Last modified: 2026-12-11
