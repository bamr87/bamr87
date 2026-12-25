### Added

- The console's Agent fleet page (`/activity/fleet`): all agent sessions of a window together. Activity lanes and totals by repo, state, host, runtime, model or branch, with how many transcripts each cost covers; who waits on you and for how long; working against waiting time; what tool calls failed on; and every tool's calls, failures, total time, median and p95.
- The Agent sessions page has a timeline of when each session ran and when an ask was open, and names the sessions that need you at the top. A session's page shows what each prompt cost, the tools it used, and why its calls failed.
- `agent_observe_summary` returns `causes`, `failures_by_tool`, `denials_by_tool`, and `working` and `median_duration_s` per group, and groups by `runtime`. `agent_observe_flow` rows carry `title` and `total_s`. `timeline=true` adds activity lanes to `agent_observe_sessions` and `agent_observe_summary`.

### Changed

- The Agent sessions map keeps sessions in play as cards and shows the last three quiet ones of each group as lines; older and never-used sessions fold behind a button that says how many there are.
- `doing` prefers a shell call's own description to its command. An open permission request still shows the command.
