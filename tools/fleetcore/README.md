# tools/fleetcore — one core, three surfaces

The Harness Console (browser, `tools/console/`) and the terminal dash (TTY, `tools/tui/`) used to load the same YAML twice, through two loaders with two ideas of "stale", and to draw the same red dot in two different reds. This package is what they now share.

| Module | Browser console | Terminal dash |
| --- | --- | --- |
| `fleet.py` + `views.py` | `/api/fleet`, `/api/fleet/docker`, `/api/project/:name` → **Projects**, **Inbox**, **Containers** and each project's page | Apps, Inbox, Attention, Monitor, Harness, Docker tabs |
| `yamlio.py` | every committed signal the console reads (`core.load_yaml`, `site_docs`, the frame policy): parsed once per version of the file, not once per request | the same reads through `fleet.py` |
| `identity.py` | the instance's identity behind the fleet graph, the learning view, the cloud map, the workflow model and the radar, which all ask `from_settings()` for the hub's slug and the owners; a Console page reads it through those (no route of its own yet) | the same views; in a terminal, `tools/dash identity` (`show`, `get <key>`, `owned <repo>`, `json`, `--instance DIR`), which is also what a shell script calls. Tests: `python3 tools/test_fleetcore_identity.py` |
| `instance.py` | `INSTANCE`/`DATA`/`load_settings()` in `core.py`: whose fleet the console shows (`FLEET_HOME`, ADR 0011) — the registry, snapshots, identity, pages and the GitHub write set come from the instance, `fleet.yml` is the defaults plus its overlay; `/api/instance`; operations whose tool reads this checkout are refused (403) under another instance | the root the TUI shows (`ROOT`) and its title; the health refresh is refused under another instance |
| `settings/` | the Config page's sections and fields (`CONFIG_SECTIONS` in `core_config.py`, from the schema its models generate) and the values it shows; `/api/settings` is ADR 0021 S4 | — ; in a terminal, `tools/dash config validate`, `schema` and `explain <key>` ([docs/SETTINGS.md](../../docs/SETTINGS.md)) |
| `apps.py` | `/api/apps` → **Desktop** (an icon per app, each in a window; the Fleet window from `repos`), **Apps** (every fleet frontend, framed at its live or local address) and the origins in the console's Content-Security-Policy | — (planned: the Apps tab opens and checks a frontend); today `tools/dash apps` |
| `keys.py` (keys v1) | `/api/keys` → the page's key handler and `?` sheet | its Bindings, footer and `?` panel |
| `theme.py` (bashOS palette) | `/theme.css` (Mantine's variables point at it) and `/api/theme` (the Terminal page's xterm colours) | the `bashos-dark` Textual theme |
| `client.py` | — (the console *is* the runtime) | the **Jobs** tab and the `:` palette submit jobs to the console |
| `loopjob.py` | `/api/jobs/:id` → `loop` on a `loop-run` job (the Job page's run summary) | the Jobs tab's summary under a finished loop-run |
| `nodes.py` | `/api/nodes` → **Nodes** (a card per node, the drift and the placement table) and the **Overview**'s placement-drift line; MCP `fleet_nodes`; all from `status_doc()`, which `tools/dash node status --json` prints ([docs/PLATFORM.md](../../docs/PLATFORM.md#surfaces)) | the Docker tab's Node column (`host_nodes()`: a Docker host → its node, read from the model, never probed); `tools/dash node` and `tools/dash infra` |
| `noderun.py` | — (`tools/dash node run` and `dash dev … --node`; it can start and stop containers, so no console page or MCP tool calls it) | — |
| `modelplane.py` | `/api/model-plane` → **Models** (the store, the servers, each repo's profile state, what a runtime advertises but cannot load, the account's collections) and `/api/model-plane/profile/{repo}`; MCP `model_plane`; all from the plane's own `json`, `profile` and `account collections` commands, run in `projects/model-plane` ([docs/HUGGINGFACE.md](../../docs/HUGGINGFACE.md#the-console-page)) | `tools/dash hf`, which runs the same plane |
| `clouds.py` | — (planned: `/api/clouds`, a Clouds page and MCP `fleet_clouds`, ADR 0018 P1); today `tools/dash cloud`, all from `status_doc()` ([docs/CLOUDS.md](../../docs/CLOUDS.md#the-document)) | — (planned) |
| `aimodels.py` | — (planned: an AI models page and an MCP tool, ADR 0019); today `tools/dash ai models`, `bindings` and `switch`, from `status_doc()` and `switch_plan()` ([docs/AI-MODELS.md](../../docs/AI-MODELS.md#the-document)) | — (planned) |
| `graph.py` (and `graph_base.py`, a diff's base read from git objects; `modules.py`, the console's module scorecard; its defaults, severities and exemptions are `_data/fleet.yml` `graph:`) | `/api/graph` (one question per request: summary, find, show, impact, lineage, path, check, report, diff, export, modules) and the `graph-check` operation → **Graph** (`/graph`: its tabs and the workbench) and each loop's Lineage tab on **Agents**; the four knobs on **Config** (`/config/graph`) | the **Graph** tab (8): the findings, or a node's neighbourhood, impact or lineage, through `view()` and `lines()`; and `tools/dash graph` |
| `learn.py` | `/api/learn` (each loop's outcomes, estimate, plan and replay, shadow only) and the `learn-status` / `learn-plan` operations → **Learning** (`/learning`) and each loop's Learning tab on **Agents** | — (planned); today `tools/dash learn` |
| `space.py` (its limits are `_data/fleet.yml` `space:`) | `/api/space` and `/api/space/{repo}` → **Space map** (`/space`, and `/space/<repo>` with its Map, Review and Files tabs); MCP `fleet_space` ([docs/SPACE-MAP.md](../../docs/SPACE-MAP.md)) | — ; `tools/dash space` prints the same |
| `orchestration.py` | `/api/orchestration` (`tools/console/orchestration_api.py`) → **Agents** (`/agents`, `/agents/:id`): every loop of `_data/fleet.yml` `orchestration.loops` with its schedule, switches, agents, caps, learning keys, every setting and the findings where two copies disagree; `core.LOOPS` (the **Loops** page) is its projection ([docs/ORCHESTRATION.md](../../docs/ORCHESTRATION.md)) | — (planned); today `python3 -m fleetcore.orchestration` |
| `workflows.py` | — (planned: the Studio's read views, ADR 0007 S2); today the MCP's `fleet_workflows` with `fleet=true` | — (planned); today `tools/dash workflows --fleet` |
| `prqueue.py` | `/api/prs` → **PR queue** (`/prs`): every open pull request with its checks collapsed, the gate, the merge method and who moves it next; the plan and apply around it are `tools/console/pr_queue.py`, and the MCP's `pr_queue` | — (planned); today `tools/dash prs` |
| `releasenotes.py` | `/api/releases` → **Releases** (`/releases`): every pending release compiled change by change with the reviewer's verdict laid over it; the reads and the reviewer are `tools/console/release_notes.py`, and the MCP's `release_notes` | `tools/dash releases` |
| `prdecide.py` | the same document's `groups`, `hygiene` and each row's `decisions` (a question for the maintainer, kept as one marked comment), and the compact row behind `/api/prs?view=compact` and the MCP's `pr_queue` | — (planned); today `tools/dash prs` |
| `prdeps.py` | the same document's `clusters`, `shared` and `hot_paths`, and each row's `deps` and `priority`: what to merge first, what changes the same files, what deserves attention first; the merge batch's order and script for `tools/console/pr_queue.py` (the page's **Ties** view) | — (planned); today `tools/dash prs order` |
| `stars.py`, `stars_ai.py`, `stars_grafana.py` | `/api/stars` → **Stars** (`/stars`): the open-source radar, the committed `_data/stars.json` the model builds, with the AI pass laid over it (`stars_ai`); the MCP's `fleet_stars` reads `query()` slices; the SessionStart hook reads `brief()`; the `fleet-stars` Grafana dashboard is `stars_grafana`'s render | `tools/dash stars` (the same model, `tools/stargazer.py`) |
| `assistlog.py` | `/api/assist/activity` → **Assist** (*How it is observed*: the assistant's messages from the AI ledger and its page activity from the page bridge's audit) | — (a terminal reads it with `tools/dash apps assist activity`; MCP `assist_activity`; the lake with `lake assist`) |
| `mcp_server.py` | — | — (the third surface: AI agents, below) |

## One runtime

The console process owns the operation allowlist and the job manager. The browser page is one client of its API and the TUI is another, so a job started in either one shows up in both, and every gate (allowlist, parameter validation, confirm before a GitHub write) runs server-side.

| How it runs | `DASH_CONSOLE_URL` the TUI uses |
| --- | --- |
| native `tools/dash console` + `tools/dash tui` | `http://127.0.0.1:4001` (the default) |
| `tools/dash tui --docker` | `unix:///home/vscode/.dash-run/console.sock`. The `console` service also listens on a Unix socket in the `console-run` volume, which only the `tui` service mounts. Reaching that file is the authorization, so no hostname joins the console's DNS-rebinding allowlist and no secret has to be shared. |
| no console | empty: the Jobs tab says how to start one, and the TUI stays read-only |

`DASH_CONSOLE_TOKEN`, when the console requires it, is sent as a bearer token, as the page does.

## For agents: the `fleet` MCP server

`mcp_server.py` made the console AI-native; it is now merged into the Harness Console MCP layer ([`tools/console/docs/mcp-layer.md`](../console/docs/mcp-layer.md)), which reuses its tools and keeps the name. It's registered in the repo's [`.mcp.json`](../../.mcp.json) as `fleet`, so Claude Code in this repo (or any MCP host) gets what a person gets in the browser or the terminal, and no more.

| Tool | Does | Needs the console |
| --- | --- | --- |
| `fleet_overview` | KPIs, signal freshness, tripped harness wires, the red repos | no |
| `fleet_apps` | the Apps view: filter by text and level, sort like the dashboards | no |
| `fleet_inbox` | the flagged inbox, or every open item of one repo; a `merge` item (a green, clean fix PR) carries `clears` | no |
| `fleet_docker` | containers on every `DASH_DOCKER_HOST`, attributed to projects | no |
| `fleet_nodes` | where hub workloads run: each node's role, on/off state, reachability (`up` · `unknown` · `off`), capacity and hub services, the placement rows and the drift; a node that is off is never probed ([docs/PLATFORM.md](../../docs/PLATFORM.md#surfaces)) | no |
| `model_plane` | the Hugging Face model plane: each pinned model with its runtime, size, fit, disk and served state; the runtimes; each repo's profile state and next step; the findings; what a runtime advertises but cannot load; the collections, counts only. With `repo`, that repo's profile with its roles, candidates and scores ([docs/HUGGINGFACE.md](../../docs/HUGGINGFACE.md#the-console-page)) | no |
| `fleet_space` | what each repository commits by size and type, its git history, what is worth cleaning up, and the files several repositories share. With `repo`, that repository or one folder of it, with the files behind each finding ([docs/SPACE-MAP.md](../../docs/SPACE-MAP.md)) | no |
| `fleet_work` | the Work board in the loops' order: lanes, each loop's cap and next run, the human's pins and overrides first ([docs/WORK-BOARD.md](../../docs/WORK-BOARD.md)) | no |
| `fleet_workflows` | the hub's workflows and composite actions as one model with every lint finding; one in full with `workflow`; run health and failure causes from the lake with `health`; with `fleet=true` the fleet model (`fleet-workflows/v1`, `workflows.py`): every repository's read time or why it was not read, its findings and its checks' states ([docs/WORKFLOW-ATLAS.md](../../docs/WORKFLOW-ATLAS.md#the-fleet-model)) | no |
| `workflow_lint` | a draft workflow's findings against the hub's standards and `_data/fleet.yml` — nothing is written | no |
| `fleet_graph` | the fleet graph: what the control plane manages and how it relates; `action` is summary, find, show, impact (what depends on a node), lineage (what it needs), path, check, report (the change-impact report, with Markdown for a PR), diff (against `base`, a ref read from git objects), export or modules (the console's module scorecard) ([docs/FLEET-GRAPH.md](../../docs/FLEET-GRAPH.md)) | no |
| `fleet_learning` | outcome learning in shadow: what happened to each loop's output, the landing estimate per loop and per repo, the plan for the next slots, the replay test and the backlog advice ([docs/LEARNING.md](../../docs/LEARNING.md)); `available: false` when this machine has no lake | no |
| `console_ops` | the console's allowlisted operations and which can write to GitHub | yes |
| `console_run` | run one as a job, the same job the browser and the TUI list. A writing operation is refused unless `confirm=true` | yes |
| `console_jobs` · `console_job_log` · `console_cancel` | list jobs, follow a log by offset, cancel | yes |

Notes:

- **Transport:** MCP over stdio, standard library only, no SDK.
- **Gates:** the actions go through `client.py`, so the console's allowlist, parameter validation and confirm gate apply to an agent exactly as to a person. Tool annotations mark the read tools `readOnlyHint` and `console_run` / `console_cancel` `destructiveHint`, so a host can ask before calling them.
- **Token:** when `DASH_CONSOLE_TOKEN` isn't in the environment, the server reads that one line from the repo's `.env`. It parses the file and never sources it.

To try it by hand: `FLEET_MCP_STDLIB=1 python3 tools/fleetcore/mcp_server.py` (without the variable it delegates to the merged layer), then send newline-delimited JSON-RPC (`initialize`, `tools/list`, `tools/call`).

## Tests

`python3 tools/test_fleetcore_assistlog.py` (the assistant's two records read back, and the activity document), `python3 tools/test_fleetcore_modelplane.py` (the model plane's document over a stand-in command: composition, `--offline`, the collections' links, no plane, a failing plane, a profile and a name that is not a repo), `python3 tools/test_fleetcore_space.py` (the space map over temporary repositories: types, limits and overrides, every finding, the documents, the CLI), `python3 tools/test_fleetcore_prdecide.py` (a question written, read back and answered in its comment, the queue's groups, the compact row, standing approval), `python3 tools/test_fleetcore_clouds.py` (the cloud map: recognition from data alone, how a deployment signs in, the findings, the document, and that the reader names no provider), `python3 tools/test_fleetcore_aimodels.py` (model classes, every place a model is named, recorded eval runs, the switch plan, and that the reader names no provider and no model), `python3 tools/test_fleetcore_graph.py` (the graph: model, builders, checks, its settings, report and diff, a base read from git objects, the hub's own graph, and the module scorecard), `python3 tools/test_fleetcore_orchestration.py` (the loop index complete, each finding rule, every setting with its path), `python3 tools/test_fleetcore_learn.py` (outcomes, the estimate, the plan, the replay, the lake reader), `python3 tools/test_fleetcore_prqueue.py` (the PR queue: the check collapse, the gate, who moves next, batches, the triage hint, plan identity), `python3 tools/test_fleetcore_prdeps.py` (ties, clusters, hot paths, priority, the merge order and its script), `python3 tools/test_fleetcore_releasenotes.py` (the release notes: the changelog parse, the bump check, the flags, the reviewer's prompt and the hold on its answer, the Markdown notes), `python3 tools/test_fleetcore_workflows.py` (the fleet workflow model and the sync that fills it, over a fake GitHub), `python3 tools/test_tui_fleet.py` (data layer), `python3 tools/test_fleetcore_apps.py` (the launcher: targets, the ports join, embed rules, address resolution), `python3 tools/test_fleetcore_yamlio.py` (the reader: what `yaml.safe_load` builds, one parse per version of a file, never a stale one), `python3 tools/test_fleetcore.py` (keys, theme, client, the MCP protocol, and the inbox priorities and merge items held equal to `fleet_triage`) and `python3 tools/test_fleetcore_nodes.py` (placement, overlays, the link key, the infra gate, and the committed model), all on PyYAML alone. `tools/console/test_console.py` asserts the console serves exactly these objects and reaches the job API over the socket. `tools/tui/test_app.py` drives the keys and the Jobs tab against a fake console.

## Resource planning

Use `fleetcore.capacity.plan(scenario)` for a deterministic preview of one period. Pass the same JSON object to `POST /api/capacity/preview` or as the `scenario` argument to MCP `fleet_capacity`. From the repository root run

```sh
tools/dash capacity <<'JSON'
{"schema":"fleet-capacity/v1","period":"week",
 "resources":[{"resource":"GPU","unit":"min","supply":100},
              {"resource":"CI","unit":"min","supply":30}],
 "orders":[{"id":"A","quantity":8,"accepted":2,"cancelled":1,"receipts":1,
            "requirements":{"GPU":20,"CI":5}},
           {"id":"B","quantity":5,"requirements":{"GPU":10,"CI":5}}]}
JSON
```

A needs four jobs after subtracting accepted, cancelled and covered receipt quantities. Use mutually exclusive credits. A takes 80 GPU and 20 CI minutes. B can fit two jobs before both pools run out. The three deferred jobs require 30 more GPU and 15 more CI minutes. Input order sets priority. The planner does no reordering or cross-period carryover.

- Give each independent pool a unique ID and a single whole unit, such as cents, output tokens, runner minutes or node slots. Keep overlapping supply in one pool. Never add unlike units or treat estimated cost as spendable cash.
- Balance is gross supply less unavailable, used and outstanding committed amounts. Exclude work already covered by commitments from new demand. Use explicit `null` supply for unknown capacity. An unknown required pool leaves the order unallocated pending evidence. Zero is measured and can bind.
- Every order needs a positive rate for at least one binding pool. The smallest whole-job capacity limits allocation. Advisory pools such as review minutes record load and can go negative without blocking jobs. Shortfall measures full open demand less balance, floored at zero. Remaining supply deducts only feasible allocations.
- For one batch replace orders with top-level `quantity` and add `perJob` to each pool. Use up to 128 pools and 500 orders. Counts and totals must fit JavaScript safe integers.

All inputs come from the caller. Results are advisory and carry no reservation, dispatch authority or spending permission. Replaying a scenario reads no live meters and persists nothing. Run `python tools/console/test_capacity.py` with Console dependencies to verify the example and interface parity.

### Resource master and transaction ledger

`fleetcore.resources.readings(actions, registry, ai, nodes)` normalizes the existing source documents. `record(path, rows)` atomically journals the resulting snapshots in SQLite. The versioned master stores resource identity, owner, source, unit and basis. A changed definition requires a new revision. Each entry pins that definition, period, source time, evidence quality, quantity and any matched ceiling. The ledger records measurements at the source's granularity. It cannot attribute aggregate cost to individual jobs.

| Resource | Accounting rule |
| --- | --- |
| Actions billed minutes | Use account billing with matching fetch date and month. Attach the registry ceiling only for a same-day billing observation with the same total. Subtract the cumulative reading once. Show signed changes only within a month and revision. |
| Actions job time | Convert reported job-minutes to seconds. Flag incomplete coverage. Keep separate from billing. |
| CI tokens | Sum each reported counter across distinct repositories. Missing counts stay unknown. Input, output and both caches remain separate. |
| CI cost | Separate measured and estimated API-equivalent USD cents. Neither establishes a cash charge or an entitlement. |
| Node memory and disk | Record free bytes from an enabled, successfully probed, reachable node. Free capacity is already net. Never pool hosts or convert these gauges to hours. |

The Console journals locally on request. Repeated resource and observation times are idempotent. Conflicting or older values are withheld. A later corrected billing counter creates a new entry with a signed change. Gauges and rolling totals replace earlier snapshots in planning. Never sum those readings. Missing observations stay unavailable, including when older history exists.

`replay(path, {"entry": 1, "quantity": 5, "perJob": 10})` reads a pinned entry and invokes the capacity engine. Units are those of the selected meter. Only an unbounded usage counter accepts an optional hypothetical total `allowance`. Without one its capacity is unknown. Replay is single-resource analysis. Historical observations remain replayable, with a stale flag after 36 hours, a billing month boundary or 120 seconds for a node gauge. Partial evidence can understate usage. Neither observed headroom nor a successful simulation authorizes work.

Run `python tools/console/test_resources.py` with Console dependencies. The tests use temporary databases and fixtures.
