# Harness Console MCP layer

The Harness Console's HTTP API as a Model Context Protocol server, so Claude Code, Cursor, Grok Bots or any other MCP client can read the fleet's control plane — and, only when the operator turns it on, act on it. Feature HUB-031, PRD FR26 / NFR9.

It lives in `tools/console/mcp_layer/` (`server.py`, `client.py`), is built on the official MCP Python SDK (`mcp` v2, `MCPServer`), and is started by `tools/console/mcp.sh` or `tools/dash mcp`.

## How it fits

```
MCP client ──stdio──▶ mcp_layer.server ──HTTP + Bearer DASH_CONSOLE_TOKEN──▶ console :4001 (fleet-console-1)
remote agent ──streamable HTTP :4002/mcp + Bearer HARNESS_MCP_TOKEN──┘
```

The layer is a thin client of the console: every tool is one or two GET calls to existing `/api/*` routes, so the console's Host allowlist, token guard, operation allowlist and confirm-before-GitHub-write gate stay the only enforcement. It runs on the host next to the console rather than inside it: the console container is untouched, the layer can be restarted on its own, and stdio clients need a local process anyway.

It absorbed the older `fleet` server (`tools/fleetcore/mcp_server.py`, stdlib, stdio only). Its read tools (`fleet_overview`, `fleet_apps`, `fleet_inbox`, `fleet_work`, `fleet_workflows`, `workflow_lint`, `fleet_graph`, `fleet_learning`, and `fleet_nodes`, `model_plane` and `fleet_space`, which ask the console first) are now tools of this layer and still read the committed signals and the checkout directly, so they work without a console. The old server's `TOOLS` table is the list: `test_mcp_layer.py` fails when a tool in it is not served here (the workflow atlas's two were missing from the merge until 2026-11-10). Its action tools survive as aliases (`console_ops`, `console_jobs`, `console_job_log`, and `console_run` / `console_cancel` with `--fleet-compat` or writes on). `.mcp.json` keeps the server name `fleet`, now launching `tools/console/mcp.sh --fleet-compat`, so existing `mcp__fleet__*` permissions keep working. `python3 tools/fleetcore/mcp_server.py` delegates to this layer; `FLEET_MCP_STDLIB=1` runs the old stdlib loop.

## Run it

```bash
tools/dash mcp                  # stdio (what an MCP host launches)
tools/dash mcp --http           # streamable HTTP on http://127.0.0.1:4002/mcp, bearer auth
tools/dash mcp --http --port 4010 --allow-host my-tunnel.example
tools/dash mcp --tunnel-url     # current URL of the persistent compose mcp-tunnel service
tools/dash mcp --tunnel         # TEMPORARY public URL via a cloudflared quick tunnel (Ctrl-C stops it)
tools/dash mcp --fleet-compat   # also register the legacy fleet action tools (what .mcp.json uses)
tools/dash mcp --list-tools     # print the catalog (read / WRITE) and exit
```

`mcp.sh` creates `.venv-mcp` at the repo root (gitignored) on first run, installs `requirements-mcp.txt` at latest when it changes, unsets `PYTHONPATH` so the shell's site-packages cannot shadow the venv, and keeps stdout clean for the stdio channel.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DASH_CONSOLE_URL` | `http://127.0.0.1:4001` | the console to wrap |
| `DASH_CONSOLE_TOKEN` | `.env` line | the console's bearer token; parsed from `.env`, never sourced or printed |
| `HARNESS_MCP_TOKEN` | `.env` line | bearer token HTTP clients must send; `--http` refuses to start without one and never falls back to `DASH_CONSOLE_TOKEN` |
| `HARNESS_MCP_DOTENV` | `<repo>/.env` | which `.env` to parse for the tokens |
| `DASH_CONSOLE_HOST_HEADER` | unset | Host header sent to the console (the sidecar uses `127.0.0.1:4001` to pass its loopback allowlist) |
| `HARNESS_MCP_FLEET_COMPAT` | off | `1` = `--fleet-compat` |
| `HARNESS_MCP_HOST` / `HARNESS_MCP_PORT` | `127.0.0.1` / `4002` | HTTP bind; a non-loopback host prints a warning |
| `HARNESS_MCP_ALLOW_WRITES` | off | `1` registers the broad write tools (and every scope) |
| `HARNESS_MCP_SCOPES` | empty | comma list of narrow write scopes: `jobs` (`job_dispatch`, `job_cancel`), `work` (`work_apply`), `page` (`page_navigate`, `page_click`, `page_fill`, `page_press` on a paired console page; stdio only), `prs` (`pr_queue_apply`: a reversible PR-queue action under standing approval); unknown names grant nothing ([Scoped write access](#scoped-write-access-harness_mcp_scopes)) |
| `HARNESS_MCP_PAGE_SESSION` | unset | set by the console for the one server process it starts for a docked-assistant message: the page-bridge session that process may reach. Never set by hand; a paired session uses `page_attach` |
| `HARNESS_MCP_AUDIT` | `<repo>/.fleet/mcp/audit.jsonl` | the scoped-write audit file (gitignored); the sidecar writes `/audit/audit.jsonl`, which is `.fleet/mcp/` on the host |
| `HARNESS_MCP_MAX_CHARS` | `60000` | larger results come back as `{truncated, total_chars, json_prefix, how_to_narrow}` |
| `QDRANT_URL` / `OLLAMA_URL` | the `_data/fleet.yml` URLs | where the code index is reached from THIS process (the contract's are the browser's) |
| `QDRANT_COLLECTION` | the fullest `ws-` collection | the code index's collection name, when the store's listing should not decide |

HTTP security: bearer token compared in constant time on every request (401 otherwise), DNS-rebinding protection with a loopback Host/Origin allowlist (421 otherwise), loopback bind by default. `HARNESS_MCP_TOKEN` is separate from the console token, so the console token never leaves the machine; the console token is rejected by the MCP endpoint.

## Client setup

Claude Code — the repo's `.mcp.json` already registers it as `fleet`; or add it by hand:

```bash
claude mcp add harness-console -- /Users/bamr87/bamr87/tools/console/mcp.sh
# remote / HTTP:
claude mcp add --transport http harness-console http://127.0.0.1:4002/mcp --header "Authorization: Bearer $HARNESS_MCP_TOKEN"
```

Cursor — `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (global):

```json
{
  "mcpServers": {
    "harness-console": { "command": "/Users/bamr87/bamr87/tools/console/mcp.sh", "args": [] },
    "harness-console-http": {
      "url": "http://127.0.0.1:4002/mcp",
      "headers": { "Authorization": "Bearer ${env:HARNESS_MCP_TOKEN}" }
    }
  }
}
```

Generic HTTP clients (Grok Bots, other remote agents): MCP streamable HTTP at `POST /mcp` with `Authorization: Bearer <HARNESS_MCP_TOKEN>` and `Accept: application/json, text/event-stream`. A remote agent off this machine needs a tunnel to the HTTP server; pass the tunnel's hostname with `--allow-host`.

### A remote client that says "connected" but lists zero tools

A remote agent such as Grok Bot runs off this machine, so it cannot launch `mcp.sh` over stdio here. Its supported connector is **streamable HTTP**: the tunnel's `https://<host>/mcp` URL (from `tools/dash mcp --tunnel-url`) with the header `Authorization: Bearer <HARNESS_MCP_TOKEN>`. A connector registered as **stdio** that runs a helper script to forward to the tunnel is not this interface, and it fails in a way that looks healthy: the client sees the helper process start and reports "connected", while the helper's own requests never get a tool list through. The server answers each of a bridge's usual mistakes with an error the helper may swallow:

| What the helper does | What the server answers |
| --- | --- |
| no or wrong bearer token | `401 unauthorized` (never logged by the server) |
| `Accept: application/json` only | `406 Not Acceptable` — it must also accept `text/event-stream` |
| `tools/list` without the `Mcp-Session-Id` header from `initialize` | `400 Bad Request: Missing session ID` |
| an old session after 30 idle minutes | `404` — the client must send `initialize` again |
| the legacy HTTP+SSE transport (`GET /sse`) | `404` — only streamable HTTP is served |
| a tunnel hostname from before the tunnel restarted | Cloudflare `530`, or no answer |

Check the server side with the handshake a connector must complete. It reads the token in-process, prints tool names only, and exits non-zero on zero tools:

```bash
.venv-mcp/bin/python tools/console/smoke_mcp_layer.py --url "$(tools/dash mcp --tunnel-url)" console_overview
```

If that lists the tools and the remote client still shows none, the fault is in the client's connector configuration: replace the stdio helper with a streamable-HTTP connector to the current URL and header, then reconnect it. A successful `console_overview` call made by the remote client itself is the proof; an HTTP 200 on `initialize`, or a tool list fetched from this Mac, is not. Each successful `initialize` logs `Created new transport with session ID` in `docker logs fleet-mcp-1`, so a connector that never logs one never reached the server with a valid token.

## Always-on sidecar (compose profile `mcp`)

```bash
docker compose --profile mcp up -d mcp     # 127.0.0.1:4002/mcp, healthy when /mcp answers 401
docker compose --profile mcp stop mcp
```

Opt-in, never started by a plain `docker compose up`. `python:3.14-slim`, repo mounted read-only, venv in the `venv-mcp` volume, token read from the mounted `.env`, talks to `http://console:4001` with `Host: 127.0.0.1:4001`. It does not restart or depend on `console`. Writes stay off unless `HARNESS_MCP_ALLOW_WRITES=1`; `HARNESS_MCP_SCOPES=jobs,work` in the environment or `.env` grants only the scoped tools. Its one writable mount is `.fleet/mcp/` → `/audit`, where the scoped-write audit lands. It runs the main checkout's code, so a change to `mcp_layer/` reaches it only after the checkout has it and the sidecar is recreated (`docker compose --profile mcp up -d --no-deps mcp`); that does not restart the tunnel, so the tunnel's URL stays the same.

## Remote access (persistent quick tunnel — compose `mcp-tunnel`)

```bash
docker compose --profile mcp --profile mcp-tunnel up -d mcp mcp-tunnel
tools/dash mcp --tunnel-url     # prints https://<random>.trycloudflare.com/mcp, writes .dash-live/mcp-tunnel-url
```

An opt-in cloudflared quick tunnel to the `mcp` service, `restart: unless-stopped`. It rewrites Host to `127.0.0.1:4002` so the server's loopback Host check passes; the bearer `HARNESS_MCP_TOKEN` is the gate and writes stay off. Its metrics port (`127.0.0.1:${HARNESS_MCP_TUNNEL_METRICS_PORT:-4003}`) serves `/quicktunnel`, which `--tunnel-url` reads. **The hostname is not stable**: it changes whenever the container restarts, so a connector pointing at it must be updated.

### Stable hostname (needs a one-time interactive sign-in)

Named Cloudflare Tunnel (requires a domain on Cloudflare):

```bash
docker run -it --rm -v ~/.cloudflared:/home/nonroot/.cloudflared cloudflare/cloudflared:latest tunnel login
docker run --rm -v ~/.cloudflared:/home/nonroot/.cloudflared cloudflare/cloudflared:latest tunnel create harness-mcp
docker run --rm -v ~/.cloudflared:/home/nonroot/.cloudflared cloudflare/cloudflared:latest tunnel route dns harness-mcp mcp.<your-domain>
```

Then run `tunnel run harness-mcp` with an ingress to `http://mcp:4002` and set `HARNESS_MCP_ALLOW_HOSTS=mcp.<your-domain>` in `.env` (compose passes it to the `mcp` service; comma-separated; added to `--allow-host`). Alternatives: Tailscale Funnel or an ngrok static domain.

### On a rootless Podman node (XE): the Quadlet twin

A node that runs the stack under rootless Podman keeps its tunnel as a systemd user unit rather than a compose service, so it outlives a compose restart and comes back after a reboot if the node wants it to: [`infra/cloudflared/fleet-mcp-tunnel.container`](../../../infra/cloudflared/README.md) is the same command line as `mcp-tunnel`, on the `fleet` network, with the SteamOS ordering fix and the log-plane labels. The gate is unchanged: the `mcp` sidecar reads `HARNESS_MCP_TOKEN` from the node's `.env`, and a node whose `.env` lacks it serves nothing a remote client can use (the state XE was found in on 2026-12-10). The ordered deploy, its verification and its rollback are [docs/XE-RUNBOOK.md](../../../docs/XE-RUNBOOK.md).

## Remote access (temporary tunnel)

```bash
tools/dash mcp --tunnel [--port 4012]
```

Starts a cloudflared quick tunnel (native `cloudflared`, else the `cloudflare/cloudflared` image via `host.docker.internal`), waits for its `*.trycloudflare.com` hostname, prints the TEMPORARY public endpoint, and runs the HTTP server in the foreground with `--allow-host <that host>`. Ctrl-C (or any exit) stops the tunnel container. The URL changes every run and is public, so the bearer token is the only gate: use it for a session, not as a standing service. For a permanent endpoint use a named Cloudflare Tunnel or Tailscale to `127.0.0.1:4002` and `--allow-host <hostname>`.

```bash
curl -s -X POST http://127.0.0.1:4002/mcp \
  -H "Authorization: Bearer $HARNESS_MCP_TOKEN" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'
```

```python
import httpx2, anyio   # mcp v2's HTTP client package
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

async def main():
    http = httpx2.AsyncClient(headers={"Authorization": "Bearer <HARNESS_MCP_TOKEN>"})
    async with Client(streamable_http_client("http://127.0.0.1:4002/mcp", http_client=http)) as c:
        print([t.name for t in (await c.list_tools()).tools])
        print(await c.call_tool("console_overview", {}))

anyio.run(main)
```

## agents-observe (read-only)

Grok bots see the live hook stream by calling the seven `agent_observe_*` tools. The MCP layer GETs the console; the console GETs an allowlist of agents-observe routes. agents-observe stays on loopback `:4981` and is never a remote door. Write, delete and patch routes on that API are refused before any HTTP call.

A native console uses `AGENTS_OBSERVE_URL` default `http://127.0.0.1:4981/api`. The compose console cannot use that URL: `127.0.0.1` inside the container is the container. The compose default is `http://host.docker.internal:4981/api`, the same pattern as Ollama. Rootless Podman does not route `host.docker.internal` to a host loopback port, so on XE attach the agents-observe container to the `fleet` network as `agents-observe` and set `AGENTS_OBSERVE_URL=http://agents-observe:4981/api`, without publishing the service beyond `127.0.0.1:4981`. That attach is a Phase 2 deploy step for Amr; this change does not run it.

`GET /sessions/:id/events` on agents-observe v0.9.12 lazily corrects stored session status from the returned event slice, and there is no query flag to skip it. A slice that leaves out the newest event (a hook filter, a search, or the first page of a long session) makes it reopen an ended session and lose its stop time. So the console only asks for every event since a time, and filters, searches and pages the answer itself. That is also why row counts cover the whole session.

**Where names come from.** agents-observe files a session under its folder's name and calls it `<branch>:<id>:claude`. `tools/observe_enrich.py`, which runs beside the store and not through the console, corrects that in the store itself: the project becomes the repo, the name becomes `<first prompt> · <repo>@<branch>`, a subagent gets its task, type and model, and the `harness` key of the metadata says what the work belongs to ([docs/XE-RUNBOOK.md](../../../docs/XE-RUNBOOK.md#9-readable-names-in-agents-observe), step 9). A subagent named `side call · …` is one of Claude Code's own (a suggestion, a compaction summary, a progress line); the agent tree keeps those behind its button. With `AGENTS_OBSERVE_TEXT=0` a row's `slug` is empty unless the hook made it, because a name can now quote a prompt.

**What a row says.** `branch` is `metadata.git.branch`, then the older `gitBranch` and `branch`. `repo` is read from the session's directory: a worktree counts as its parent and `projects/<name>` as that submodule; a home or temp directory has none. `title` is the first prompt, redacted and without the open file an editor put in front of it, or `repo@branch` when there is none or text is off. `duration_s` runs from the start to the last activity. `subagent_count` counts the agents other than the main one. `agent_class` and `runtime` name the same program, as a class and as a person reads it: `claude-code` (Claude Code), `grok-agent-host` (Grok agent-host) or `grok-bot` (Grok Bot). Grok's agent host loads the Claude Code hooks, so the store files its sessions as `claude-code`; a transcript path under `~/.grok/` is what tells them apart, and `agent_classes` keeps the store's own list. `doing` is the current or last action in one short line: a shell call's own description when it has one (an open permission request always shows the command), else a tool and its key argument (a command, a path, a pattern; for a todo list, how many items are done and the one in progress), never the tool's input as JSON, and an event with at most 120 characters of what it said, redacted. `worktree` is the name of the git worktree in the session's directory. `time_in_state_s` runs from the open ask, the end, or the start of the last unbroken run of that state. `files_edited` counts the distinct files the edit tools changed, and `commits` lists the last 10 short hashes `git commit` printed; both are null when no payload names one, since a shell can edit and a quiet commit prints nothing.

**Prompt counts.** `prompts` counts the `UserPromptSubmit` hooks agents-observe stored, and `include=prompts` lists the same ones (the newest 200). `transcript_prompts` is the transcript's own count. They differ: a hook also fires for text the harness submits, such as a finished background task, and a session that began before the hooks were installed has fewer of them.

**Tokens and cost.** They come from `transcript-stats`: `summary.inputTotal`, `outputTotal`, `costTotalCents` and `durationMs`, and one `byModel[]` row per model. Input includes cache reads and writes, as agents-observe counts it. Cost is API-equivalent (an estimate), not a bill. When the transcript cannot be read, a row says `usage_available: false` with `usage_reason`, and its tokens and cost are null, never 0. In a summary they cover the whole transcript of each session active in the window, not only the part inside it, and `transcripts_read` and `transcripts_missing` say how many sessions that is, in total and per group. A cost agents-observe itself cannot work out (a model it has no price for, or a subagent transcript it cannot read) is null too; a summary leaves it out of the sum and says so in `coverage`.

**Cost per prompt.** `include=usage` also returns `prompts`, one row per prompt in the transcript, oldest first: `prompt_id`, `time`, the redacted text cut to 80 characters, input, output, cache read and cache write tokens, `cost_usd`, `duration_s`, `tool_calls` and `models`. A prompt's tokens and cost include the subagents it started, so do not add subagent costs to them; its `tool_calls` do not. The rows can add up to less than the session's total, because a call or a subagent that agents-observe cannot trace to a prompt counts only in the total. A cost of 0 with no `models` is a prompt that started no model call. The newest 100 are returned, and `prompts_omitted` counts the older ones. `prompt_id` is the transcript's id, not the event `id` that `include=prompts` lists. Without a transcript, `prompts` is null.

**Subagents.** `include=subagents` lists the agents the store has for the session, each joined by id to its `transcript-stats` `subagents[]` row for `model`, `cost_usd`, tokens, `duration_s` and `tool_calls`. `name` is null when the store has none, as it is for most Claude subagents; the console does not make one up. `description` (redacted) and `agent_type` are the store's, or else the transcript's. `usage_available: false` with nulls means the transcript has no usage under that id, which is always so for the session's own agent (`main: true`). A subagent only the transcript knows, from before the hooks were installed, has `stored: false`. `started_at`, `ended_at`, `failures` and `last_message` come from the subagent's own hook events: its first event, its `SubagentStop`, its `PostToolUseFailure` count and the redacted, clipped `last_assistant_message` of that stop. They are null when the store has no event under its id, and `tool_calls` and `duration_s` fall back to those events when the transcript has no row. `delegation` is what the transcript's subagents cost together and their share of the session's cost. The transcript's `originPromptId` is not returned: it is a raw id that no `prompt_id` matches.

**Compactions.** `include=compactions` lists each context compaction from the stored `PreCompact` and `PostCompact` hooks: `trigger`, `started_at` and `finished_at`. A row's `compactions` counts the finished ones. `finished_at` is null when no `PostCompact` was stored. The time between the two is not how long the compaction took: `PreCompact` can fire hours before the result is used. The compaction summary text is not returned, and the hooks carry no token counts.

**Groups.** Each session goes to one group, so every column adds up to the total. Two groupings differ. `tool` counts each tool's own calls, failures and denials, the same calls as `tool_calls_by_tool`, and gives no cost, because a transcript does not split cost by tool; its `sessions` column counts a session once for each tool it used. `model` puts a session under the model that cost the most, and gives each model the tokens and cost it spent, so a model used only on the side shows a cost and 0 sessions.

Each group also has `working`, the sessions working now, and `median_duration_s`, from start to last activity (`tool` has neither).

**Causes.** `agent_observe_summary` returns `causes`: what tool calls failed on or were refused for, the 12 most frequent first, each with its `tool`, `kind` (`failure` or `denial`), `count`, `sessions`, and the last session it happened in. A shell's error is its command's whole output, so only its first and last three lines are read, and only for causes worded the same way every time (a command or a Python module that is not there, a missing file, a timeout, a refused permission). Any other shell failure is `command failed, cause not recognised`; the output itself is never returned as a cause. Another tool's cause is the first line it said, redacted. `failures_by_tool` and `denials_by_tool` count them all. `include=failures` on `agent_observe_session` gives each failure its `action`, what the call set out to do, and its `cause`, empty when it was not recognised: `result` has what the tool said.

**Lanes.** `timeline=true` on `agent_observe_sessions` and `agent_observe_summary` adds when things ran. `timeline` describes the cells: `start`, `bucket_s` (2 minutes for 1h, 30 minutes for 24h, 4 hours for 7d, a day for 30d) and `buckets`. They start on the clock in Mountain Time, so the first and last cell are usually part of one. A session's `lane.steps` counts its prompts and tool calls per cell, and `lane.asked` lists the cells in which an ask was open. A group's `steps` adds its sessions up. It is off by default, because it multiplies the size of the answer.

**What counts as waiting.** `needs_you` means an open ask: a permission request, a question or an elicitation. An ask ends when its own tool answers or its own agent goes on. "Waiting for your next prompt", "Claude is waiting for your input" (`idle_prompt`), connection notices such as "local-exec connected" and finished background tasks ask for nothing. They are not `needs_you`, and they do not count as activity. A notice the console does not recognize still counts as an ask, so a new kind is seen rather than hidden. An ask nobody answered for 12 hours moves to `stale_pending`, together with sessions that only carry an old pending flag.

**Flow.** `agent_observe_flow` splits session time into working, waiting on a person and idle, from the time between events. Sessions that ran side by side add up. An ended session, or one quiet for over 12 hours, stops at its last event. A tool call whose turn ended with no outcome, or whose session has been quiet for an hour, is `orphaned`: it is counted in `orphaned_tool_calls`, it adds no working time, and it is never shown as running. Slow tools are ranked by the p95 of `duration_ms`, as the hooks report it, and `total_s` is all the time a tool took. Each row of `by_session` has the same `title` as in the sessions list.

**Who started whom.** `include=subagents` lists the main agent first, then every subagent under the one that started it. `parent` comes from the `Agent` call that launched it and is null when the store has no such call; `depth` is its level. `with_children` adds up an agent and everything under it, and is null where any part is unknown. The store has no numbers for the main agent, so its cost is the session's less what its subagents spent, and its tool calls are the session's less theirs. Claude Code also runs agents of its own that leave only a stop event: they are listed, and not counted in `with_children.subagents`.

**What a session belongs to.** `include=links` returns three things, each from an exact match and never from a branch name, a time or a number in a prompt. `refs` lists pull requests and issues, each with everything the session `did` to it and `how`, the strongest of those: `opened` (the address `gh` or the GitHub server returned), `merged`, `changed` or `read`. A call that names a number without its repo is left out, and so is `gh pr merge --auto`, which only asks for a merge. `run` is the harness run that started the session (`source`, `loop`, `step`, `item`, `outcome`), from this node's `~/.claude/ai-activity-ledger.json` (`DASH_AI_LEDGER`), which records the session id it chose. `traces` is how many traces Phoenix holds under the session's id, with a link when there are any.

**Cost per day.** `agent_observe_summary` returns `days`: what the prompts asked on each Mountain Time day cost, their subagents included, split by the same `group_by` (by model when grouping by tool or model; a prompt that ran on several models is `several models`). Days count only prompts asked inside the window, while `cost_usd` covers each session's whole transcript, so the days can add up to less. `unpriced_prompts` counts the ones without a price. `delegation` is how many subagents the window's sessions started, their cost, its share, and the sessions that spent most on them.

**Links to the console.** `url` is `/activity/live/<session>`, a path on the console that answered: the Agent sessions page draws the same rows as a map, a timeline, a table and a card per session, and the Agent fleet page (`/activity/fleet`) draws the summary and the flow. Set `AGENTS_OBSERVE_DASHBOARD` to the base your browser reaches agents-observe at, and each row of `agent_observe_sessions` and `agent_observe_session` also carries `observe_url`. It is unset by default, because no one address works from every machine.

Prompt, command, result and notification text is passed through the lake Scrubber and clipped to 300 characters. `AGENTS_OBSERVE_TEXT=0` returns metadata only. Windows are at most 30 days, events at most 200, sessions at most 100, and each upstream GET times out at 10 s. A result past `HARNESS_MCP_MAX_CHARS` comes back as `{truncated, how_to_narrow}`. Every answer carries `as_of` (MT) and the newest event time. The public site snapshot does not publish these routes.

## The tool interface (`mcp_layer/aci.py`)

A tool whose use is not obvious from its description and its parameters is not obvious to a model either, so what a model is told about each tool is kept in one module and checked ([bamr87/bamr87#1048](https://github.com/bamr87/bamr87/issues/1048)):

- **Every parameter is described in the schema** (`aci.PARAMS`): its format, an example value and its bounds. An integer that is clamped says so, and a value outside its bounds becomes the nearest bound (`limit=0` returns one row, where the checkout tools used to read it as the default); one the console refuses outside its range says that instead.
- **A closed set is an enum** (`aci.ENUMS`): a lane, a sort, a kind, a job status, a graph action, a key. A value outside the set is refused with the valid ones listed. It used to match nothing: `work_board(lane="building")` returned zero rows and no error. The sets are literals in `aci.py`, and `test_mcp_aci.py` holds each one equal to the constant its owner keeps (`fleetcore.fleet.SORTS`, `work_board.LANES`, `page_bridge.KEYS`, …) and to the stdlib fallback server's schema. A string that names a set and stays open is listed in `aci.OPEN` with its reason.
- **A repository is named either way.** Every tool that takes one accepts its registry name (`zer0-mistakes`) and `owner/name` (`bamr87/zer0-mistakes`) and finds the same rows (`aci.same_repo`, `aci.short`). An owner is never ignored. A tool that filters rows compares it, so `other/zer0-mistakes` matches nothing of `bamr87/zer0-mistakes`. A read keyed by the registry name alone (`project_detail`, `harness_scorecard`, `fleet_inbox`, `fleet_work`, `lake_recall`) refuses an owner that is not the registry's for that name and says which one is (`aci.registry_name`); the registry is read only when an owner is given. `agent_activity` is the exception the data forces: a local session records its checkout's folder name and no owner, so its session half matches on the name.
- **Similar tools say which to use** (`aci.NOTES`): `work_board` and `fleet_work`, `fleet_status` and `fleet_apps`, `run_op` and `job_dispatch`, the legacy aliases.
- **An error says what to do next.** An unknown harness entry lists the entries. With no console running, the error names the tools that still answer from the checkout. A reply that is not JSON is reported as that. No error carries an internal function name.
- **A cut answer says how to ask for less.** `how_to_narrow` names the tool's own filter and paging parameters, or, for a tool with none, what to read instead (`aci.NARROW`).
- **An id is one segment of the address.** A job id or project name a caller gives is percent-encoded, so it cannot name another route.

`aci.Server` is the `MCPServer` the layer builds: its `tool()` applies the tables as each tool is registered, so `server.py` and `pr_tools.py` keep plain signatures. A new tool adds its parameters to `aci.PARAMS` (and `aci.ENUMS` for a closed set); the lint fails otherwise.

```bash
cd tools/console && ../../.venv-mcp/bin/python -m mcp_layer.aci    # the lint, over the fullest server this checkout builds
```

## Tool catalog

Read tools are annotated `readOnlyHint: true`. Lists come back as `{count, items}`.

| Tool | Console route | What it answers |
| --- | --- | --- |
| `console_overview` | `/api/health`, `/api/state` | Is the console up, is it serving the code that is on disk (`console.code.stale`, below), git head, signal freshness, tripped wires, harness totals, whether writes are on (`mcp_writes_enabled`) and which scopes are granted (`mcp_scopes`) |
| `fleet_status` | `/api/fleet` | Every registry project: health, triage, CI, docker (`q`, `sort`, `limit`) |
| `fleet_docker` | `/api/fleet/docker` | Containers on every Docker host, with a reason per unreachable host; errors when none answers (the console's container holds no Docker socket by design) |
| `fleet_nodes` | `/api/nodes` | Where hub workloads run (`fleetcore.nodes.status_doc`, [docs/PLATFORM.md](../../../docs/PLATFORM.md#surfaces)): each node's role, on/off state, reachability (`up` · `unknown` · `off`), capacity and hub services, the placement rows and the drift (`null` when no node's containers could be read, which is not the same as no drift; `drift_read` names the nodes it covers). A node that is off is never probed. With no console, or one without the route, the same function answers in this process; a refusal (401) stays an error |
| `model_plane` | `/api/model-plane`, `/api/model-plane/profile/{repo}` | The Hugging Face model plane (`fleetcore.modelplane`, [docs/HUGGINGFACE.md](../../../docs/HUGGINGFACE.md#the-console-page)): each pinned model with its runtime, size, fit, disk and served state; the runtimes; each repo's profile state and next step; the findings; `unloadable`, what a runtime advertises but the store does not hold; the collections without their items. `repo` reads one repo's profile; a name that is not a repo is refused before the console is asked. With no console, or one without the route, the same reader answers in process |
| `fleet_space` | `/api/space`, `/api/space/{repo}` (`view=brief`) | The space map (`fleetcore.space`, [docs/SPACE-MAP.md](../../../docs/SPACE-MAP.md)): every repository's committed size, main type, git history and findings, and the files several of them share; with `repo`, that repository or one folder (`path`): totals by type, what is directly inside, the largest files, and each finding (`rule` for one) with its files. With no console, the same reader in process |
| `project_detail` | `/api/project/{name}` | One project's drill-down |
| `harness_health` | `/api/state` `health` | Six-layer scorecard and trip wires, tripped first |
| `harness_scorecard` | `/api/state` `harnesses` | Per-repo AI harness inventory, trends, attention; `repo` for one entry |
| `live_snapshot` | `/api/live` | Sessions, Claude live usage, jobs, spend, health, deep dive (needs bamr87/bamr87#432) |
| `sessions` | `/api/live` `sessions` | Active and idle local agent sessions (needs #432) |
| `agent_activity` | `/api/lake/review` | Local sessions + CI agent runs, analysed (`days`, `repo`, `limit`) |
| `agent_observe_status` | `/api/agents/observe/status` | agents-observe health and version, newest event time and age, project and session counts, which sources answered, and `stale` when the newest event is old. `available: false` with the URL tried and the reason when the store is down |
| `agent_observe_sessions` | `/api/agents/observe/sessions` | Sessions in the window (`window`, `project`, `host`, `agent_class`, `state`, `limit`), needs_you first: title, slug, repo, branch, host, model, state, duration, prompts, tool calls, failures, subagents, tokens, API-equivalent cost, doing now. `usage_available: false` when the transcript could not be read |
| `agent_observe_session` | `/api/agents/observe/session` | One session by id or prefix (`include`: summary, prompts, tools, failures, subagents, usage, compactions, links). Prompt and tool text is redacted and clipped. `usage` is the transcript's tokens and cost, in total, per model and per prompt; `subagents` is the tree of agents with type, description, model and cost, and their share in `delegation`; `links` is the pull requests and issues it touched, the harness run that started it and its traces; a missing transcript answers `usage_available: false` with null totals |
| `agent_observe_events` | `/api/agents/observe/events` | Folded timeline for one session (`since`, `hook`, `search`, `limit` at most 200, `offset`), with `matched` and `how_to_narrow`. A tool call that lost its outcome is `orphaned`, not running |
| `agent_observe_waiting` | `/api/agents/observe/waiting` | Sessions with an open ask and how long it has waited; idle notices, old pending flags and asks older than 12 hours are `stale_pending`, not waiting now |
| `agent_observe_summary` | `/api/agents/observe/summary` | Window totals and one split (`group_by`: project, host, agent_class, runtime, tool, model, repo, branch, state): sessions, prompts, tools, failures, denials, tokens and API-equivalent cost, with how many transcripts were read and missing; the cost per day, and what subagents took of it |
| `agent_observe_flow` | `/api/agents/observe/flow` | Working, waiting and idle time, how long waits last, who needs Amr now with the age of each ask, and the slowest tools by p50 and p95 `duration_ms` |
| `lake_recall` | `/api/lake/recall` | Past local Claude Code sessions by keyword (`query` cut to 300 characters, `days` up to 3650, `repo`, `limit` up to 50): every word must match the redacted text of the session's first prompt or one assistant turn, one result per session, best match first, each with a redacted excerpt of at most 300 characters; the lake is opened read-only ([docs/HARNESS-OPS.md](../../../docs/HARNESS-OPS.md#the-local-stack)) |
| `ops_list` | `/api/ops` | The allowlisted operations and their params |
| `jobs_list` | `/api/jobs` | Recent jobs, each with its derived `state`, `age_s`, `idle_s`, `stall_s` and `diagnostics` (`status` filters the raw status, `state` the derived one: queued, running, stalled, done, failed; `limit`) |
| `job_status` | `/api/jobs/{id}/status` | What one job is doing now, without its log: `state` (a running job whose log has not grown for `stall_s` is `stalled`), `age_s`, `idle_s` and `diagnostics` (`queue_wait`, `collector_lag`, `long_step`, `no_heartbeat`) — [job-status.md](job-status.md) |
| `job_log` | `/api/jobs/{id}` | A job's status and log tail (`offset`, `tail_chars`) |
| `spend_vs_budget` | `/api/state` `usage` + `contract` | Claude spend and Actions minutes vs the `_data/fleet.yml` budgets |
| `lake_status` | `/api/lake` | The data lake (traces plane) |
| `lake_runs` | `/api/lake/runs` | Recent runs / traces (`limit`) |
| `workflow_lines` | `/api/lake/lines` | Every workflow with provenance and kill switch (`filter`: all, failing, noswitch, ai) |
| `observability` | `/api/observability` | Log and metrics planes (Elasticsearch/Kibana, Prometheus/Grafana, Phoenix) |
| `prom_query` | `/api/telemetry/prom` | PromQL over `claude_code_*` metrics only (`query`; `start`, `end`, `step` for a range): every selector must name a `claude_code_*` metric, so a `__name__` matcher, a bare `{…}` selector and `info()` are refused; window and every `[range]` ≤ 30 days, ≤ 200 series (`truncated: true`), ≤ 500 points a series, 10 s; an identity label (`user_email`, `user_account_uuid`, `organization_id` …) may not be named anywhere in the query, so it cannot be matched, grouped on or copied by `label_replace` / `label_join`, and it is dropped from every series; cost is API-equivalent (estimate) |
| `logs_search` | `/api/telemetry/logs` | Log hits from Elasticsearch, always `logs-fleet.*` less a node's journal and its triage, newest first (`repo`, `run`, `trace`, `session`, `event`, `level`, `since`, `until`, `text`, `limit`): window ≤ 30 days, ≤ 100 hits, 10 s; allowlisted fields only, secret-shaped values and emails redacted |
| `traces_query` | `/api/telemetry/traces` | Phoenix project `claude-code-otel` only: one trace's spans (`trace_id`), a session's spans (`session`), or the window's traces, slowest first with `slowest` — span kind, model, tokens, latency, status; ≤ 50 rows, window ≤ 30 days, 10 s; sends `PHOENIX_API_KEY` when set |
| `code_search` | `/api/index/search`, `/api/index/harmonize` | Semantic search over the worktrees (`mode`: search, harmonize) |
| `index_coverage` | `/api/index/coverage` | What the code index covers, which collection it read and where it asked |
| `deep_dive` | `/api/data/deep_dive` | Deep-dive cycle progress and per-repo status |
| `work_board` | `/api/work` | One page of the Work board (`lane`, `repo`, `kind`, `stage`, `priority`, `q`, `limit`, `offset`, `summary`) |
| `work_item` | `/api/work/item` | One item's drill-down: its board row and source record (`key`) |
| `work_preview` | `/api/work`, `POST /api/work/preview` | What a prioritising plan would change — writes nothing: the console's change lines, each item before → after, the files an apply would edit, `undo_plan` and the `plan_id` that `work_apply` needs |
| `loops` | `/api/state` `loops` | The control-plane loops |
| `refine_status` | `/api/refine` | Harness refinement (docs/HARNESS-REFINEMENT.md): the hub's surface check, the fleet sweep's totals, one Propose–Probe–Compose plan per agent step with its ceiling, the library's count, the evidence trees and the review queue; `section` returns one key in full (surface, fleet_surface, plans, library, evidence, reviews, config) |
| `refine_library` | `/api/refine` `library` | The experience library's lessons (cue, lesson, evidence, confidence, verdicts), newest first (`loop`, `domain`, `limit`) — data to re-verify, never a rule |
| `refine_reviews` | `/api/refine` `reviews` | Every local loop-run attempt whose dry-run preview has not been filed, with whether its step can file (`can_apply`) |
| `assist_activity` | `/api/assist/activity` | How the console's assistant is observed ([the console README](../README.md#how-the-assistant-is-observed)): its messages from the AI ledger (outcome, cost, turns, model), what its sessions did to pages from the page bridge's audit (the dock's session or a paired one, the console's page or a fleet page and its origin, action, target, mode, outcome), the fleet pages sharing themselves now, and its entry in the agent inventory (`days`, 0 for all time; `limit`). No session id, no typed text |
| `decision_queue` | `/api/decisions` (or, with no console, `tools/console/decision_index.py` in the MCP process) | What waits on Amr across the whole fleet, in one call ([docs/DECISION-INDEX.md](../../../docs/DECISION-INDEX.md)): `needs_amr`, `ratification`, `dependabot` (failing or major) and `ready_to_merge` items, each with its `why`, the `counts` of the whole queue and the per-repo inventory (`kind`, `repo`, `limit`, `refresh`: auto, never, force; `budget_s`, at most 15). Served from the local index; `status` is fresh · partial · stale · expired · unavailable, and `warnings`, `errors` and `hint` say which part is old and why |
| `pr_queue` | `/api/prs?view=compact` | Every open pull request of the hub and the registry repos, read as decisions ([docs/PR-QUEUE.md](../../../docs/PR-QUEUE.md)). `groups` is the queue by the decision each group takes (questions, decide, mark-ready, agent-merge, fix-checks parted by cause, …) and `hygiene` the label and comment work an agent can close: start with `limit=0`, then read one `group`. A row is compact (a few hundred characters: key, title, checks, why it is gated, who moves it next and the action that does, what is left before it merges, its questions). The rows are cut at a budget and `more` says where the next page starts (`offset`), so the answer is never a truncated string |
| `pr_detail` | `/api/prs/detail` | One pull request in full, read live: the readiness checklist with who moves each item, the description, the changed files with the gated ones marked, the open review threads, the reviews (the AI review marked, with whether it reviewed the head commit), the CI summary comment and the questions on it. The per-check list is left out and long lists are cut until it fits |
| `pr_plans` | `/api/prs/plans` | The plans waiting for a confirm (who proposed each and why, and whether an agent may apply it), the applied ones with who applied them, and the tail of the audit record |
| `release_notes` | `/api/releases` | Every pending release, compact: its version and bump, its changes by kind, the flags and the reviewer's verdict and summary; with `pr`, one release in full with every change, the highlights and risks with the changes each cites, and the Markdown notes (cut to fit by leaving out the pull requests' descriptions) ([docs/RELEASE-NOTES.md](../../../docs/RELEASE-NOTES.md)) |
| `pr_queue_plan` | `POST /api/prs/plan` | Plan one bulk action over pull requests from live GitHub (each one's exact op or why it is skipped, under a deterministic `plan_id`), or `ask` the maintainer a question with two to six options. It writes nothing to GitHub; the plan waits on the console with who proposed it (`actor`, default the client's name) and `why`. `decide` is not offered: only the maintainer answers a question |
| `gh_projects` | `/api/gh-projects` (or, with no console, `tools/console/gh_projects.py` in the MCP process) | GitHub Projects (v2) of every fleet owner in one call ([docs/PROJECTS-FRAMEWORK.md § 3a](../../../docs/PROJECTS-FRAMEWORK.md#3a-console-surface-and-write-back-epic-468)): each owner `ok` with its project count or `scope_missing` / `error` / `skipped` with the reason, every project with its `id`, field names and Status options (`owner`, `include_closed`, `summary`, `refresh`); `status` is fresh · partial · scope_missing · unavailable, with a `hint` |
| `gh_project_items` | `/api/gh-projects/{project_id}/items` (or the module in the MCP process) | One project's items, paged: kind, repo, number, title, state, field values, FEAT/FR refs and the issues a PR closes (`status`, `kind`, `q`, `limit` up to 200 summarised or 50 with commits, `offset`, `summary`, `refresh`); `counts` cover the whole project, the read stops at 500 items and says so (`capped`); the project id is checked before it reaches a URL |
| `ux_audit` | runs `../ux/audit.mjs` (no console route) | The UX harness's audit ([../ux/README.md](../ux/README.md)): every nav page (or `routes`) in headless Chromium, judged against `docs/specs/FRONTEND.contract.yml`; returns the findings worst first (navigation, organization, ui, dev), one line per page, every norm's and story's verdict and the `trend` since the last run of the same audit. Navigates only; never opens the Terminal page; writes its report and history under `$HOME/.cache/fleet-ux` |
| `ux_hmr` | runs `../ux/hmr.mjs` | The console page modules whose edit reloads the whole tab (and ends a paired session) instead of hot-swapping: a `.tsx` file exporting anything but components; `filter` keeps the paths that hold it |
| `ux_history` | reads `$HOME/.cache/fleet-ux/history.jsonl` | The audit's runs, oldest first: counts, norm and story verdicts, and the findings new or fixed since the run before with the same key; `base` keeps one page's runs |
| `ux_dev` | the dev server and its log | Whether the `tools/dash ux serve` dev server answers, and its recent events: `hot-swap` (an edit landed), `reload` (the tab reloaded: pair again), `warning` (why a module could not be hot-swapped) |
| `switches_list` | `/api/switches` | Every loop's kill switch (constitution § 17): each `_data/fleet.yml` `switches.loops` record with its live variable (an unreadable one is never reported as off), effective state, the map's state, drift, hold and whether the console could flip it (`repo` owner/name, `drift_only`, `refresh` to read GitHub instead of the 30 s cache); no secret is read |
| `switch_preview` | `POST /api/switches/preview` | What a flip would write — and nothing is written: `scope` loop · repo · group · all, `key`, `target` on · off and a required `reason`; per loop the variable's current → new value or why it is skipped, the exact `_data/fleet.yml` diff and the `plan_id` the console's `switches-apply` (or `switch_apply`) needs |
| `fleet_overview` / `fleet_apps` / `fleet_inbox` / `fleet_work` | committed signals (`tools/fleetcore`) | The merged `fleet` server's views; no console needed |
| `fleet_workflows` | the checkout's `.github/` (dash-gen `workflow_atlas`); with `fleet`, the local lake read-only (`tools/fleetcore/workflows.py`) | The workflow atlas: every hub workflow and composite action with its triggers, crons, Claude call sites, kill switch and findings; `workflow` returns one in full, `health` adds run health and failure causes from the local lake over `days`. `fleet=true` returns the fleet model instead (`fleet-workflows/v1`, filled by `tools/dash workflows sync`): every registry repository with when it was read or why not, its findings and its checks' states; `repo` narrows to one repository's workflows, `repo` + `workflow` to one in full ([docs/WORKFLOW-ATLAS.md](../../../docs/WORKFLOW-ATLAS.md)); no console needed |
| `workflow_lint` | dash-gen `workflow_atlas.lint_text` | A draft workflow's findings against the hub's standards and `_data/fleet.yml` (`text`, `id`); nothing is written |
| `fleet_graph` | the checkout (`tools/fleetcore/graph.py`) | The fleet graph ([docs/FLEET-GRAPH.md](../../../docs/FLEET-GRAPH.md)): `action` = summary · find (`text`, `kind`) · show (`node`) · impact (`node`, `depth`: what depends on it) · lineage (what it needs) · path (`node`, `to`) · check (findings, with the surface-parity notes); no console needed |
| `fleet_learning` | the local lake, read-only (`tools/fleetcore/learn.py`) | Outcome learning in shadow ([docs/LEARNING.md](../../../docs/LEARNING.md)): per loop the outcomes, the landing estimate, the plan for the next `slots`, the replay test and the backlog advice (`loop`, `slots`, `limit`); `available: false` with the reason when there is no lake; steers nothing |
| `console_ops` / `console_jobs` / `console_job_log` | as `ops_list` / `jobs_list` / `job_log` | Legacy `fleet` names |

Write tools — registered only with `HARNESS_MCP_ALLOW_WRITES=1`, annotated `destructiveHint: true`, and each refuses unless called with `confirm=true` (the agent's host must ask the human first):

| Tool | Console route | Effect |
| --- | --- | --- |
| `run_op` | `POST /api/jobs` | Start an allowlisted operation (`op`, `params`) |
| `run_op` with `op: loop-run` | `POST /api/jobs` | The JEV loop runner as a job: `params: {loop, step, target, rehearse}` — a dry run that files nothing; `rehearse: true` is $0, a live attempt spends and needs the console's confirm; `apply: true` files the reviewed preview through the engine's publish gate (constitution § 11.8, the OPS remote-write path) and needs `confirm=true` like every GitHub write — refused up front for a step whose `agent_steps` entry says `can_apply: false` (its filer cannot file yet, #488); `run_id` publishes an earlier reviewed preview, with `item` naming it by the preview's key (`owner/repo`, or `owner/repo:path` for the doctor) when the run has several |
| `cancel_job` | `POST /api/jobs/{id}/cancel` | Cancel a running job |
| `console_run` / `console_cancel` | as `run_op` / `cancel_job` | Legacy `fleet` names (also with `--fleet-compat`; the console's confirm gate still applies) |
| `workflow_kill_switch` | `POST /api/github/repos/{owner}/{repo}/actions` | `workflow.enable` / `workflow.disable` by `workflow_id` (needs the console's GitHub writes on) |
| `switch_apply` | `POST /api/jobs` (`switches-apply`) | Apply a loop-switch flip the user approved in `switch_preview`, by its `plan_id`: planned again and refused if anything moved, then each variable set and read back on a repo the hub owns and the map recorded in the working tree (needs the console's GitHub writes on; never commits) |

Page tools — a page a person has open, through the console's page bridge ([ADR 0013](../../../docs/adr/0013-console-page-assistant.md), [the assistant](../README.md#the-assistant)): a console page, or a page of any fleet site or app that carries the assistant kit's payload ([ADR 0014](../../../docs/adr/0014-fleet-assistant-baseline.md), [`templates/assistant/`](../../../templates/assistant/README.md)), which is reached by pairing only. Registered on the **stdio** transport only (an HTTP server is one process shared by every client, and a page binding is per process). A session reaches a page in one of two ways: the console starts the server for a docked-assistant message with `HARNESS_MCP_PAGE_SESSION`, or the person switches pairing on in the assistant dock and gives the session the code for `page_attach`.

| Tool | Console route | What it does |
| --- | --- | --- |
| `page_attach(code)` | `POST /api/assist/page-attach` | Pair this session with the page whose dock or panel shows that code (eight characters, single use, ten minutes; wrong codes lock pairing). Absent from a docked session, which is already bound. Returns the mode, the ceiling and what kind of page it is; for a fleet page also its origin and what it says it is (`repo`, `source`, `route`). The session id never leaves the server process |
| `page_snapshot(max_chars)` | `POST /api/assist/page-command` | The route, title, an outline of the page with a ref per control, open dialogs, page errors, loading and failed documents, the console's pages by path, and the mode the person chose. Refs are valid until the next snapshot |
| `page_read(ref, max_chars)` | same | The full text of one region |
| `page_data(key, max_chars)` | same | A document the page loaded from the console API, or the list of them |
| `page_highlight(ref, note)` | same | Scroll an element into view and ring it |
| `page_navigate(path)` · `page_click(ref)` · `page_fill(ref, text, submit)` · `page_press(key, ref)` | same | Use the page. Registered only with the `page` scope. Refused in the dock's _Look_ mode; in _Ask first_ each click, fill and key press waits up to 90 s for the person; never inside a modal dialog, never on a secret field, never a link that leaves the console |

A refusal, a decline and a timeout come back as tool errors that carry the reason (`refused: …`, `declined: …`, `timeout: …`, `page: …`). They are the person's or the page's answer, not something to retry or route around.

Resources: `harness://overview`, `harness://health`, `harness://ops`, `harness://deep-dive`, `harness://live`.

## Scoped write access (`HARNESS_MCP_SCOPES`)

`HARNESS_MCP_ALLOW_WRITES=1` is all or nothing. `run_op` passes the console's own confirm, so one flag the agent sets reaches every allowlisted operation: `secrets-push`, `keys-rotate`, `config-sync`, the deploys, CI `dispatch`, `observe-reset` and live `loop-run`. Over a public tunnel that is too much. `HARNESS_MCP_SCOPES` grants narrow slices instead, and leaves the broad tools unregistered:

| Scope | Tools | What they can do |
| --- | --- | --- |
| `jobs` | `job_dispatch(op, params, confirm, wait_s)`, `job_cancel(job_id, confirm)` | Start one op from a fixed allowlist of local, $0 reports and checks: `config-show`, `status`, `audit`, `drift`, `schema-lint`, `workflows-lint`, `observe-status`, `observe-verify`, `lake-status` and `refine-surface`. None of them writes to GitHub, reads or writes a secret, or starts or destroys a container. `job_cancel` stops only a job of one of those ops. |
| `work` | `work_apply(plan, plan_id, confirm)` | Apply a prioritising Work-board plan that `work_preview` returned: `priority`, `pins`, `unpin` and `notes`. It writes `_data/work_queue.yml` (and, for a `roadmap:FF-…` key's priority, `_data/roadmap.yml`) in the console's working tree and commits nothing. Committing the file is the approval the loops read ([docs/WORK-BOARD.md](../../../docs/WORK-BOARD.md)). |
| `page` | `page_navigate(path)`, `page_click(ref)`, `page_fill(ref, text, submit)`, `page_press(key, ref)` | Use the console page this server is attached to, as far as the page bridge allows: the `assistant.page_access` ceiling in `_data/fleet.yml`, the mode the person picked in the dock, and their yes on each click, fill and key press in _Ask first_. Stdio only. The gate here is the dock, not a `confirm` argument: a click can only do what that person could do on that page, and the console's own confirm, always a modal dialog, is out of a session's reach. Audited by the console (`assist/page-audit.jsonl` under its job directory), not in the MCP audit file |
| `prs` | `pr_queue_apply(plan_id, actor, wait_s)` | Apply a plan from `pr_queue_plan` without the maintainer's confirm on it: standing approval ([docs/PR-QUEUE.md](../../../docs/PR-QUEUE.md#standing-approval)). Only a reversible action (`ready`, `update-branch`, `rerun`, `comment`, `needs-amr`, `ask`) that `_data/fleet.yml` `pr_queue.standing.actions` lists, and only while `pr_queue.standing.enabled` is true; it is `false` until an amendment says otherwise, so today every call is refused with that reason. A merge, a close, the agent dispatch and an answer to a question are always refused. It starts the console's `prs-act` job with the standing flag and the actor's label; the engine plans again from live GitHub, refuses a plan that moved, caps the ops per hour and writes one audit line per op |

These guards apply to every scoped call, and the console's own gates still apply behind them:

- **Approval.** Every call needs `confirm=true`, which the agent's host sets only after asking the person. `work_apply` also needs the `plan_id` from a `work_preview` of the same plan. An id that no longer matches the plan, or the board, is refused: the preview has to be shown again.
- **Allowlists and validation.** An op off the list, a parameter the op does not declare, a parameter value that is not a short plain token (`[A-Za-z0-9._/-]`, at most 64 characters), a plan field outside the four, more than 25 items in a plan, or a note longer than 500 characters is refused before the console is asked. `stage` moves change GitHub labels and roadmap status edits change a roadmap entry's lifecycle, so they stay on the console's Work board.
- **Defence in depth.** `job_dispatch` re-reads the op's card from `/api/ops` and refuses it if the console marks it `remote_write`, spending or unavailable. It always sends the console `confirm=false`, so the console's own gate refuses anything remote even if the list here were wrong. `work_apply` sends `confirm=false` too, and the console needs `confirm` only for a label move.
- **Bounded execution.** Each op has a wall clock: `config-show` gets 120 s, the others 300–900 s. A daemon thread cancels a dispatched job that passes its limit. At most 2 dispatched jobs run at once and 20 start per hour, and `work_apply` is limited to 30 per hour. `wait_s` (up to 120) waits for the job and returns the end of its log; `job_log` reads it later. The limits live in this process, so a restarted server forgets the deadlines of jobs it had started. Each allowlisted op still ends on its own.
- **Audit.** Every scoped call is written as one JSON line, whether it ran, was refused or failed: time, tool, scope, op or plan, `plan_id`, job id, the outcome and the reason, the transport and the client's self-reported name. For `work_apply` the line also holds the per-change results and the diff. It goes to `HARNESS_MCP_AUDIT` (default `.fleet/mcp/audit.jsonl`, gitignored) and to stderr as `harness-mcp audit {…}`, which is the record wherever the file cannot be written. Token-shaped strings are scrubbed first. The client name is a label, not an identity: the bearer token is the gate.
- **Undo.** `work_preview` and `work_apply` return `undo_plan`, the plan that puts every named item back as it was: its override or computed priority, its note and its lane's pin order. Preview it and apply it like any other plan, or restore the file from git.
- **Annotations.** Like every write tool, the scoped ones are marked `destructiveHint: true` (NFR9), so a host asks before each call. They are also marked `openWorldHint: false`, because they change only local state.

The `jobs` and `work` scopes do not write to GitHub, so neither is a write-back path under constitution § 11; under § 13.6 their actions are reversible, local and $0. The `page` scope has no write of its own either: what a click reaches is whatever that page offers the person, and a page action that would write to GitHub or spend opens the console's confirm, which stays theirs. The person's `confirm` comes before each one, and each is audited. A scope can only narrow what the console allows. Turning a scope on for the sidecar is a runtime change on the Mac: set `HARNESS_MCP_SCOPES` in `.env` or the environment, then recreate the `mcp` service.

The `prs` scope is the one that does write to GitHub, which is why it has two gates of its own beyond the scope: the layer refuses a plan whose `standing.ok` the console did not set, and the engine behind the job (`tools/dash prs apply --standing --actor`) checks the switch and the action again and refuses before any write. It sends the console `confirm=true`, as `console_run` does, because the console's job API refuses a GitHub-writing job without it (§ 11.8); here that confirm stands for the standing approval, and nothing else can ride on it, because `prs-act` with the standing flag can only apply a reversible action. At most 30 calls an hour, each audited like the other scoped calls.

## A route the console does not have

A tool whose route answers `404: no such API route` is talking to a console that runs other code than this server expects, almost always older: the console started before the checkout it shows was pulled, and Python reads a module once. The tool error then carries the console's own account from `/api/health` `code` ([`code_state.py`](../code_state.py)): how many loaded modules were written on disk since it started, the head it started on, the head now, and the fix, which is a restart (`docker compose restart console`, or stop and start `tools/dash console`). A console too old to report `code` gets the plain version of the same advice. `console_overview` shows `console.code` at any time, so a session can check before it concludes a feature is missing.

## Result size

Every JSON answer is one line (`aci.compact`). The SDK indents a dict it is handed, and over 173 answers of this server recorded in local sessions that whitespace was 23% of the text (33% of `pr_queue` and `decision_queue`, 47% of `fleet_learning`). The published schemas drop the `title` pydantic derives from every parameter name (`aci.untitled`), and `test_mcp_aci.py` keeps the whole tool list under 90,000 characters. `fleet_learning` lists each repo once per loop (`learn.brief`), where `/api/learn` keeps the two lists the console draws as two tables.

`HARNESS_MCP_MAX_CHARS` (60,000) is the last line of defence: a result over it becomes `{truncated, total_chars, json_prefix, how_to_narrow}`. The prefix alone is read as nothing useful, so `how_to_narrow` names the parameters of that tool that make the answer smaller. So a tool whose route answers with the whole of something pages instead of relying on the clip. `work_board` is the one that needs it — `/api/work` is ~390,000 characters over ~400 items, a quarter of it each item's `detail` record — so it defaults to `summary=true` and 40 items (~25,000 characters) and reports `matched`, `matched_by_lane` and `next_offset` so the rest can be walked. `summary=false` returns full items and caps `limit` at 25; one item's whole record is `work_item` / `fleet_work`. `fleet_status`, `jobs_list`, `lake_runs`, `workflow_lines` and `job_log` take the same shape of limit.

## Reaching the planes from a container

The MCP sidecar and the console run in containers, and the `_data/fleet.yml` URLs are the **browser's** (loopback — they are also the links the console renders). Every server-side probe therefore goes through `fleet_observe.probe_url`, which prefers `ES_URL`, `KIBANA_URL`, `GRAFANA_URL`, `QDRANT_URL`, `OLLAMA_URL`, `PROMETHEUS_URL` — set on `console` and `devenv` in `docker-compose.yml` to the service-DNS form. The code index missed this and asked the container's own `127.0.0.1:6333`, so `index_coverage` and `code_search` reported "Qdrant has no collection" against a store holding 17,341 points. Kilo's collection name is a hash of the workspace **root path**, which differs between the host (`/Users/bamr87/bamr87`) and a container (`/workspace`), so it is never recomputed: the store is listed and a `ws-` collection chosen (the fullest, when there are several). `QDRANT_COLLECTION` overrides that choice and wins even when the store cannot be listed. `index_coverage` returns `qdrant`, `collection`, `collections` and `collection_source` so a wrong pick is visible rather than looking like an index that covers nothing.

## MCP Registry manifest (`server.json`)

[`../server.json`](../server.json) describes this server in the MCP Registry's `server.json` format (schema `2025-12-11`), as constitution § 16.4 asks of every fleet MCP server. It is a description only: nothing publishes it, and publishing to the public registry, with the namespace sign-in that needs, is the maintainer's decision.

- **name** `io.github.bamr87/fleet`: the registry's GitHub namespace for the owner, then `fleet`, the server's stable id under § 25.4 and in `_data/mcp_servers.yml`. The repository name (`bamr87`) would name the hub, not this server, and the hub registers more than one.
- **version** equals `VERSION` in `mcp_layer/server.py` (0.4.0). Bump both together: `tools/mcp_servers_lint.py` and `tools/test_mcp_servers_lint.py` fail when they differ.
- **repository** points at `tools/console` in `bamr87/bamr87`.
- **No `packages` or `remotes`.** The schema requires a package to name a registry (npm, PyPI, OCI, NuGet or MCPB), and this server is not published to any of them; a checkout runs it. A remote needs a URL, and the only HTTP endpoints are loopback or a quick tunnel whose hostname changes, which § 25.6 keeps out of git. How a checkout starts it is therefore recorded under `_meta` → `io.modelcontextprotocol.registry/publisher-provided`: transport `stdio`, the launch `tools/console/mcp.sh --fleet-compat` (what `.mcp.json` runs) from the repository root, and the environment variables it reads, by name only.

`python3 tools/mcp_servers_lint.py check .` lints every committed `server.json` in the hub: the shape, the name, a specific version, a transport, no secret literal and no machine-local endpoint. It does not check the full JSON Schema, because `jsonschema` is not a hub dependency. To validate against the official schema, use a scratch virtualenv:

```bash
python3 -m venv /tmp/mcp-schema && /tmp/mcp-schema/bin/pip install -q jsonschema
curl -fsS -o /tmp/mcp-schema/server.schema.json https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json
/tmp/mcp-schema/bin/python -c 'import json,sys,jsonschema; jsonschema.validate(json.load(open(sys.argv[2])), json.load(open(sys.argv[1]))); print("valid")' \
  /tmp/mcp-schema/server.schema.json tools/console/server.json
```

## Tests

```bash
tools/console/mcp.sh --list-tools >/dev/null   # bootstrap .venv-mcp once
.venv-mcp/bin/python tools/console/test_mcp_layer.py      # unit: mocked HTTP, the protocol, HTTP auth, scopes
.venv-mcp/bin/python tools/console/test_mcp_aci.py        # the tool interface: the lint, the closed sets, the refusals
.venv-mcp/bin/python tools/console/smoke_mcp_layer.py     # live: stdio against the running console
.venv-mcp/bin/python tools/console/smoke_mcp_layer.py --url http://127.0.0.1:4002/mcp   # live: the HTTP sidecar
python3 tools/test_mcp_servers_lint.py                    # server.json: the lint, and its version equal to VERSION
```

Where `mcp` is not installed, `test_mcp_layer.py` and `test_mcp_aci.py` skip on a workstation and fail in CI (`CI` set), so a missing package is never a green run. `test_mcp_layer.py` covers the scoped tools too: which tools each scope registers, the refusals (no confirm, an op off the allowlist, an undeclared parameter, a stale `plan_id`, a `stage` move), the running and hourly caps, the watchdog's cancel, the round trip of a plan and its `undo_plan`, and the audit's scrubbing. The smoke test lists tools and resources and calls a few read tools, printing sizes and top-level keys only. With `--url` it runs the remote handshake against a running HTTP server, reading the bearer token in-process, and fails when no tools are listed. The page tools are covered too: which server carries them (never the HTTP one), that the docked session cannot re-pair, the action and arguments each tool sends and how long it waits, and that a refusal, a decline and a timeout arrive as tool errors with their reason; `test_page_bridge.py` covers the console's side.

## Not yet

- No `/mcp` route on the console itself (the sidecar covers always-on).
- `live_snapshot` and `sessions` need `/api/live` from bamr87/bamr87#432; on a console without it they return a tool error naming the PR.
- No SSE streaming of `/api/live/stream` as MCP notifications yet.
