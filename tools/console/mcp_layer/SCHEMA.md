---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/console/mcp_layer

> The Harness Console's HTTP API as an MCP server for any AI agent — ../docs/mcp-layer.md.

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `__init__.py` | file | Package marker | required |
| `server.py` | file | The MCP server (`MCPServer`): read tools and resources, write tools only with `HARNESS_MCP_ALLOW_WRITES=1` (destructive, `confirm=true`), the scoped `job_dispatch` / `job_cancel` / `work_apply` only with `HARNESS_MCP_SCOPES` (allowlisted, capped, time-limited, audited to `.fleet/mcp/audit.jsonl`), stdio and streamable HTTP with bearer auth and a loopback Host allowlist | required |
| `pr_tools.py` | file | The PR queue's MCP tools, registered by `server.py` (`register`): `pr_queue` (the queue by decision, compact rows that always fit and say where the next page starts), `pr_detail`, `pr_plans`, `pr_queue_plan` (a bulk action, or a question for the maintainer) and, only with the `prs` scope, `pr_queue_apply` (a reversible action under standing approval, checked again by the console's engine) — docs/PR-QUEUE.md | required |
| `ux_tools.py` | file | The UX harness's MCP tools, registered by `server.py` (`register`), all read-only: `ux_audit` (the audit of every nav page against `docs/specs/FRONTEND.contract.yml`, compact: findings, norm and story verdicts, the trend), `ux_hmr` (page modules an edit reloads), `ux_history` (the runs and what changed), `ux_dev` (the live loop's hot-swaps and reloads); Node runs on PATH, from `FLEET_UX_NODE`, or on the host through `flatpak-spawn` — ../ux/README.md | required |
| `observe_tools.py` | file | The agents-observe MCP tools, registered by `server.py` (`register`), all read-only: `agent_observe_status`, `agent_observe_sessions`, `agent_observe_session`, `agent_observe_events`, `agent_observe_waiting`, `agent_observe_summary`, `agent_observe_flow` — each one GET of `/api/agents/observe/*` | required |
| `plane_tools.py` | file | The Hugging Face model plane's MCP tool, registered by `server.py` (`register`), read-only: `model_plane` (the plane, or one repo's profile with `repo`) over `/api/model-plane`, falling back to the legacy `t_model_plane` in process with no console; a name that is not a repo is refused before the console is asked | required |
| `space_tools.py` | file | The space map's MCP tool, registered by `server.py` (`register`), read-only: `fleet_space` (every repository, or one repository or folder with its findings) over `/api/space`, falling back to the legacy `t_space` in process with no console; `path` and `rule` without a `repo` are refused | required |
| `aci.py` | file | The agent-computer interface: what a model is told about each tool. `PARAMS` (one description per parameter: format, example, bounds), `ENUMS` (the closed sets, declared as `Literal` so a wrong value is refused with the valid ones listed), `OPEN` (a string that names a set and stays open, with its reason), `NOTES` / `TWINS` (which of two similar tools to use), `NARROW` and `narrow_hint` (how to ask for less when an answer is cut), `short` / `same_repo` / `registry_name` (a repository is named either way, and an owner is never ignored), `seg` (an id is one path segment), `Server` (the `MCPServer` whose `tool()` applies the tables at registration) and `lint` (the check `../test_mcp_aci.py` runs; `python3 -m mcp_layer.aci` from `tools/console`) | required |
| `client.py` | file | Stdlib HTTP client for the console; reads `DASH_CONSOLE_TOKEN` from env or parses `.env`, never prints it | required |

## Placement

- A new read tool → a function in `server.py` over an existing console route, annotated read-only, with a test in `../test_mcp_layer.py` and a row in the docs catalog. A family that would push `server.py` past its size → its own `*_tools.py` with `register`, called once from `build_server`.
- A new tool's parameters → one description each in `aci.py` `PARAMS`, and a closed set in `ENUMS` with its owner's constant compared in `../test_mcp_aci.py`. A tool that resembles another names it in `NOTES`. Never a value list written out in a docstring: it goes stale.
- A new UX harness tool → `ux_tools.py` (read-only, registered through `register`), with a test in `../test_ux_harness.py`.
- A new PR-queue tool → `pr_tools.py` (it is registered through `register`, with what it needs from `server.py` passed in), with a test in `../test_mcp_layer.py`.
- A new agents-observe tool → `observe_tools.py` (read-only, registered through `register`), with a test in `../test_mcp_layer.py`.
- A new model-plane tool → `plane_tools.py` (read-only, registered through `register`), with a test in `../test_mcp_layer.py`.
- A new space-map tool → `space_tools.py` (read-only, registered through `register`), with a test in `../test_mcp_layer.py`.
- A new write tool → only inside the `allow_writes` block, annotated destructive, refusing without `confirm=true`, calling a console route that keeps its own allowlist or confirm gate. Never a free-form command, merge, push or settings change.
