### Added

- `agent_observe_flow` (MCP) and `GET /api/agents/observe/flow`: working, waiting and idle time, the sessions that need a person with the age of each ask, and the slowest tools by p50 and p95. `agent_observe_summary` also groups by `model`, `repo`, `branch` and `state`, with cost and transcript coverage.
- `agent_observe_session` returns the tokens and cost of each prompt (`include=usage`), the type, description, model and cost of each subagent with their share of the session (`include=subagents`), and the context compactions the hooks recorded (`include=compactions`).

### Fixed

- The `agent_observe_*` tools return the session and event counts, branch, tokens and API-equivalent cost that agents-observe v0.9.12 stores. `group_by=tool` counts each tool alone. Idle and connection notices are no longer `needs_you`. Session links open the console instead of `localhost:14981`.
