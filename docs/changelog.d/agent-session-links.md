### Added

- An agent session's page lists what it worked on: the pull requests and issues it opened, merged, changed or only read, the harness run or loop that started it, and its traces in Phoenix.
- A session's agents are one tree with each agent's own cost, its share of the session, and the cost of everything it started. It replaces the cards and the table that showed the same subagents twice.
- The Agent fleet page shows the cost of each day and how much was handed to subagents. The Costs page shows 30 days of agent sessions beside the CI ledger, where a console runs.
- `agent_observe_session` takes `include=links` and gives each agent its `parent`, `depth` and `with_children`. `agent_observe_summary` returns `days` and `delegation`.

### Fixed

- A session's subagent count leaves out the agents that left only a stop event, so the map, the card and the page agree.
- A prompt in a session's table is what the person wrote, not the open file an editor put in front of it.
- The console's column charts cut their labels in half and drew their grid lines the wrong way.
