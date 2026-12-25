### Added

- The console's Agent sessions page (`/activity/live`): a live, read-only map and table of the sessions agents-observe records, with a card for each session and subagent on hover and on keyboard focus.
- `agent_observe_sessions` and `agent_observe_session` rows also carry `runtime`, `worktree`, `time_in_state_s`, `denials`, `files_edited`, `commits`, `input_tokens`, `output_tokens`, `cache_hit_rate` and `models`. `url` opens the session's own console page. `agent_class` agrees with `runtime`: a Grok agent-host session, which the store files as `claude-code`, is `grok-agent-host`. `doing` is a short action, never a tool's input as JSON.
- `agent_observe_session` subagent rows carry `started_at`, `ended_at`, `failures` and a redacted `last_message`, read from the subagent's own hook events.
