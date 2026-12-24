# Observability — the three local planes and the one front door

> The local log, metrics and trace planes joined on one `trace.id`: retention, redaction, the console's Observe portal and the code index.

> **`docs/HARNESS-OPS.md` is how the fleet's harnesses are operated; this is how you see what they did.** Phoenix already held traces. This document is the plane that was missing — logs — and the portal that puts all three in one place.

> **This is the fleet's one observability home** (constitution § 36.6). bamr87/fleet-observe, a phase-1 OTel/Prometheus/Grafana skeleton of part of this plane, was retired on 2026-12-18 and absorbed here on 2026-12-23: its smoke test is `tools/dash observe smoke`, its port guard is `tools/check_compose_ports.py` ([CONSOLIDATION.md](CONSOLIDATION.md)).

## The model in one paragraph

Three planes run on the bench and each answers a different question. **Logs** (Elasticsearch, searched in Kibana) answer *what exactly did it say* — the raw text of every line the fleet's CI and this machine's containers produced. **Metrics** (Grafana, over the same indices) answer *how much, over time* — volume, error rate, agent spend, index growth against a budget. **Traces** (Phoenix) answer *what shape did this agent run have* — the tree of workflow → job → step → Claude turns → tool calls, with cost and latency per span. They are one system rather than three because every Actions document carries the **same `trace.id`** the Phoenix exporter stamps on the same run, so one id addresses the same work in all three. The Harness Console's **Observe** tab is the front door: three panes, embedded, with the full apps a click away.

```text
GitHub Actions                             Local Docker containers
  run log zips                               (hub services + submodule stacks)
      │                                            │
      │ fleet_lake.iter_log_entries()              │ filebeat docker autodiscover
      │  ONE download, ONE parser, TWO sinks       │  label-gated: com.bamr87.fleet.*
      ├──────────────► .dash-lake/fleet.sqlite     │
      │                 (capped 2 MB/run — offline review, unchanged)
      │                                            │
      └──► dash observe ship ──┐          ┌────────┘
                               ▼          ▼
                        Logstash :8088(http) :5044(beats)
                               └──► drop verbatim copies → ECS → REDACT → route
                                              │
                                              ▼
                                  Elasticsearch :9200
                                       │          │
                              Kibana :5601    Grafana :3001
                                (search)      (trends)
                                       │          │
                                       └────┬─────┘
                                            ▼
                          Harness Console :4001 — Observe
                          Logs · Metrics · Traces (Phoenix :6006)

trace.id is the SAME sha256 in Elasticsearch and in Phoenix — one id, three planes.
```

**Local-only by construction**, exactly like the lake (`docs/COCKPIT.md` non-negotiable 4): every port binds `127.0.0.1`, every byte lives in a Docker volume, none of it runs in CI, and nothing reaches Pages. That is what lets it hold raw run logs the committed `_data/*.yml` aggregates deliberately leave out — and it is the only reason `xpack.security.enabled: false` and an anonymous Grafana viewer are defensible here. If you ever front the console with a proxy (`DASH_CONSOLE_ALLOWED_HOSTS`), both become real exposure and both need revisiting first.

## Operate — the short card

```bash
tools/dash observe up                     # start the elk profile + install ILM and dashboards
tools/dash observe status                 # every plane's health, dataset sizes vs the disk budget
tools/dash observe smoke                  # prove a metric gets through, in a throwaway stack (--no-up: the running one)
tools/dash lake sync --days 7             # extract the CI plane (needs gh auth, or GH_TOKEN)
tools/dash observe ship --days 7          # replay those runs into Logstash as ECS documents
tools/dash observe ship --dry-run         # build everything, write observe-preview.json, send nothing
tools/dash observe verify                 # re-render ILM + dashboards from fleet.yml and diff
tools/dash observe open                   # the Console's Observe tab — the front door
tools/dash observe down                   # stop the stack, keep the data
tools/dash observe reset                  # destroy the indices and volumes (asks first)
tools/dash observe claude status          # is this machine's Claude Code exporting, and is the collector up
tools/dash observe claude enable --apply  # write the OTel env block into ~/.claude/settings.json
tools/dash observe claude disable --apply # remove exactly the keys enable wrote
tools/dash observe claude env --shell     # the same block as `export` lines, for one headless run
```

**Extract before you analyze.** `ship` replays what `lake sync` already pulled; it is not a second GitHub client. If the lake is empty, so is the index.

## What ships, and from where

### GitHub Actions — a second sink on the existing extractor

`dash lake sync` already downloads every run's log zip. It stores those entries in SQLite under a 2 MB per-run cap, which is right for offline review and wrong for full-text search. So `store_logs()` was split: [`fleet_lake.iter_log_entries()`](../.github/scripts/dash-gen/fleet_lake.py) is now a generator over the zip, and two consumers read it — the capped SQLite upsert it always had, and the uncapped ECS emitter in [`fleet_observe.py`](../.github/scripts/dash-gen/fleet_observe.py).

One download, one zip walk, one timestamp parser, two destinations. A second downloader would be a second set of ordering, decoding and rate-limit bugs to keep in step — and the hub's rule is that nothing here is a second implementation of anything.

The lake also stays the **ledger**: a `shipments` table beside the existing `exports` one, with the same contract. A run already shipped is skipped unless `--force`, so re-running the shipper is free rather than a duplicate index of every log line the fleet has ever produced.

### Local containers — the label is the opt-in

Filebeat autodiscovers containers by the `com.bamr87.fleet.*` labels (UPS-OPS-17) and **ignores everything without them**. A service joins the log plane by labelling itself; nothing central is edited when a submodule stack appears. The hub's own services carry the labels and a rotated `json-file` driver, so they were the first citizens.

The shipper's input is `filestream` with the `container` parser, then `ndjson`. It was the `container` input until 2026-11-10; Filebeat 9 no longer starts that input, so under the pinned 9.5.3 every labelled container failed the autodiscover config check and no container log was shipped (259 errors in Filebeat's own log from 2026-10-17, and no `logs-fleet.container-*` data stream). Nothing downstream noticed, because an empty data stream looks like quiet containers. To check it is shipping: `docker logs fleet-filebeat-1 2>&1 | grep -c 'Container input is deprecated'` prints `0` after a restart, and Kibana lists `logs-fleet.container-default`.

The read-only `/var/run/docker.sock` mount is required rather than convenient: on Docker Desktop for Mac the container log files live inside the VM, so the paths alone are unreachable from the host and autodiscover is the only route to the container→label mapping. It is the broadest grant in the compose file — read-only, loopback stack, local bench only.

### Rootless Podman

A Linux node on rootless Podman has neither Docker path, and before this section `dash observe up` stopped at Filebeat (`mkdir /var/lib/docker/containers: permission denied`), which left the rest of the planes created but not started. Podman keeps the same rotated `json-file` logs, in the CRI line format the `container` parser also reads, one directory deeper: `~/.local/share/containers/storage/overlay-containers/<id>/userdata/ctr.log`. The Filebeat template lists both layouts, and two `.env` values point the mounts at Podman's: `DOCKER_SOCK=/run/user/<uid>/podman/podman.sock` (autodiscover speaks Podman's Docker-compatible API) and `CONTAINER_LOG_ROOT=<home>/.local/share/containers/storage/overlay-containers`. Unset, both are Docker's. Filebeat's `user: root` is your own uid under rootless Podman, which owns those files. Verified on the on-premise node on 2026-11-29: 801 container log lines from four labelled services reached `logs-fleet.container-default` within a minute.

A container started outside compose, such as the node's Ollama Quadlet (`infra/ollama/`), needs both halves itself: the `com.bamr87.fleet.*` labels and `LogDriver=k8s-file`. A Quadlet logs to journald by default, so with the labels alone there is no `ctr.log` for Filebeat to read and the container stays absent from the log plane.

Two of the shipper's failure modes on a Podman node are quiet by construction, and both were found on XE in December 2026. **A missing socket is an empty directory.** Podman creates an absent bind-mount source as a directory, so a `.env` that leaves `DOCKER_SOCK` on Docker's path gives Filebeat `/var/run/docker.sock` as an empty folder: autodiscover starts no input, nothing ships, and the plane looks healthy because nothing errors loudly except the shipper's own log. `tools/dash observe up` now refuses to start the shipper when `DOCKER_SOCK` is not a socket or `CONTAINER_LOG_ROOT` is not a directory, and names the two lines (`systemctl --user enable --now podman.socket` first). **Two clients on one socket.** The payload carried a top-level `add_docker_metadata` processor beside the autodiscover provider; autodiscover already attaches a container's id, name, image and dedotted labels to every event of the inputs it starts (that is where `container.labels.com_bamr87_fleet_repo` comes from), so the processor only opened a second Docker API client, and on Podman that client failed on every retry (the socket-activated API service closes an idle events stream) and wrote the same `add_docker_metadata` error line until the log was nothing else. The processor is gone (elk kit 0.3.0), and `enrich` also reads the legacy `docker.container.labels` shape as a fallback, so attribution does not depend on which Beats field a version fills. To check after a restart: `podman logs --since 2m fleet-filebeat-1 2>&1 | grep -ci add_docker_metadata` prints `0`, and a recent `logs-fleet.container-*` hit still carries `fleet.repo`.

### A node's systemd journal, and its triage

Containers are half of what a fleet node logs. The host itself — kernel, systemd, sshd, sudo, the GPU driver, the desktop session — writes to the systemd journal, which no container label reaches. A node agent posts it to Logstash's `journal-in` (`observability.logs.logstash_journal`, `127.0.0.1:8090`, loopback only) as JSON arrays, one event per element, and `journal-in` routes each document on its `dataset` field before handing it to `enrich` like every other input:

| `dataset` | Data stream | One document per | Fields beyond `message` and `host.name` |
| --- | --- | --- | --- |
| `journal` | `logs-fleet.journal-default` (14 days) | journal line | `journal.priority` (syslog 0–7, mapped to `log.level`), `journal.identifier`, `journal.unit`, `journal.container`, `journal.fingerprint`, `journal.template` |
| `triage` | `logs-fleet.triage-default` (90 days) | rule alert or model verdict about a pattern | `event.kind` (`alert` · `verdict`), `event.severity` (`critical` and `high` become `log.level` `error`, `warn` stays `warn`), `triage.id`, `triage.source`, `triage.rule`, `triage.category`, `triage.fp`, `triage.key`, `triage.title`, `triage.ident`, `triage.template`, `triage.verdict`, `triage.verdict_reason`, `triage.verdict_model`, `triage.confidence`, `triage.explanation`, `triage.action` |

Each document also carries its own time, as `@timestamp` or `ts` (ISO 8601): without one, lines buffered during an outage are stamped when they arrive. `journal.priority` may be a number or the string `journalctl -o json` prints. Any other `dataset` value is filed under `journal` with the tag `_dataset_unknown`.

`journal.template` is the line with its numbers, ids, addresses and times folded, and `journal.fingerprint` hashes it with the identifier, so every occurrence of one problem is a single term query; `triage.fp` is the same hash, which joins a verdict to the lines it is about. Kibana's **Hosts** dashboard (`fleet-hosts`) shows the two together: triage first, then the journal's errors and warnings. They are for people: the console's `logs_search`, which Claude sessions and MCP clients call, leaves both data streams out, because they hold the host's sshd, sudo and kernel lines, text an outsider can write and command lines nobody masked (the maintainer's ruling of 2026-12-10).

The agent on x870e is `twindash triage` ([tools/twindash](../tools/twindash/README.md)), a systemd user unit. It follows the journal from a saved cursor, counts patterns per minute in its own SQLite file, alerts on deterministic rules (hardware and kernel errors, OOM kills, ssh brute force and new login sources, sudo failures, crash and restart loops, dead tunnels, journal floods) and asks a local model on Ollama for a verdict on every new or alerting pattern. It does not depend on this stack: it alerts on its own, and while Logstash is down it buffers what it would ship and drops the oldest beyond its buffer — the journal is what explains an outage of this stack, so it cannot be the only place the journal goes. Shipping is turned on in the node's machine file with `[triage.elk] url = "http://127.0.0.1:8090"`.

### One dataset per source, the repo as a field

| Data stream | What lands in it | Retention |
| --- | --- | --- |
| `logs-fleet.actions-default` | GitHub Actions run logs, replayed from the lake | 90 days |
| `logs-fleet.app-default` | Container lines that parsed as UPS-OPS-10 JSON (they carry `level` **and** `msg`) | 30 days |
| `logs-fleet.container-default` | Everything else a container printed | 14 days |
| `logs-fleet.journal-default` | A fleet node's systemd journal, a pattern fingerprint per line | 14 days |
| `logs-fleet.triage-default` | Rule alerts and model verdicts about those patterns | 90 days |

Forty repos × three sources would be 120 data streams to template, alias and expire. This is one per source, with `fleet.repo` as a keyword field — Kibana filters on it and ILM never has to know it exists. The app/container split is deliberate too: structured and unstructured output get different retention, so the difference stays *visible* instead of being averaged into one index.

## Claude Code's own telemetry — native OpenTelemetry

Claude Code exports its own telemetry over OTLP ([reference](https://code.claude.com/docs/en/monitoring-usage)): **metrics** (cost, tokens, active time, sessions, lines, commits, PRs — counters), **events** as log records (one per prompt, API request, API error, refusal, tool result, permission decision, hook, compaction, subagent, MCP connection…, joined by `prompt.id`), and in beta **traces** (`claude_code.interaction` → `llm_request` / `tool` → `tool.execution`, with `traceparent` carried into Bash subprocesses and accepted from the environment by `claude -p`). It needs no SDK, no wrapper and no LangChain: the instrumentation is inside Claude Code, and any OTLP receiver can take it.

One **otel-collector** (`metrics` profile, `127.0.0.1:4318`, OTLP/HTTP) receives all three and routes each to the plane that already answers that question:

| Signal | Route | Lands as |
| --- | --- | --- |
| metrics | collector `prometheus` exporter → **Prometheus** `:9090` → Grafana | `claude_code_cost_usage_USD_total`, `claude_code_token_usage_tokens_total`, `claude_code_active_time_seconds_total`, `claude_code_session_count_total` (+ lines/commits/PRs when they happen); the live row at the top of `fleet-logs` |
| events | collector → Logstash `otlp-in` (OTLP/JSON, `:8089`, fleet network only) → the shared `enrich` → `logs-fleet.claude-default` | one document per event; every attribute under `claude.*` with dots as underscores; Kibana dashboard `claude-code` |
| traces | collector → `transform/openinference` → **Phoenix** project `claude-code-otel` | AGENT / LLM / TOOL spans with `llm.model_name`, `llm.token_count.*`, `tool.name`, grouped by `session.id` |

Decisions, each held by `test_observe_contract.py`:

- **Events go through Logstash, not the collector's Elasticsearch exporter.** `enrich` is the one redaction point; a collector that wrote Elasticsearch directly would be exactly the third input nobody redacted. `otlp-in` only flattens OTLP's `resourceLogs → scopeLogs → logRecords` envelope into one event per record. Attributes are flattened to `claude.<name_with_underscores>` because Claude Code emits both `prompt` (text) and `prompt.id`, which as dotted Elasticsearch paths are a string and an object at the same name.
- **OpenInference mapping in the collector.** Phoenix reads OpenInference attributes; Claude Code's spans use their own. Unmapped, every span renders as an opaque kind with no model or tokens. Claude Code's `input_tokens` excludes the prompt cache, so the prompt total is `input + cache_read + cache_creation`, as the reference prescribes. The project is `claude-code-otel`, never `claude-code-local` — that one is `dash lake export --local`'s transcript-derived history, and sharing it would double-count every session.
- **A local model's cost never enters the API-equivalent totals** (constitution § 30.4). Claude Code prices every model it talks to, the node's Ollama model included: JEV's local tier booked `qwen3-8b-cc` at $0.79 of "API-equivalent" in half an hour on 2026-11-30, and Grafana, the console's Live and Costs pages and the lake sum these signals as Anthropic spend. Anthropic's ids all start `claude-`, so the collector, the one ingress, drops the `claude_code.cost.usage` datapoints of any other model (`filter/local-cost`), zeroes `cost_usd` and `cost_usd_micros` on its events and tags them `cost_source: local` (`transform/local-cost`), and marks its spans `llm.provider: local` with `cost_usd` 0. Its token counts stay: they are the local model's real work, and `sum by (model)` of `claude_code_token_usage_tokens_total` shows it beside the hosted models (Grafana's "Tokens by model in range (local and hosted)" panel).
- **Cumulative temporality, one series per session.** Without a per-process label, two concurrent sessions' counters share one series and overwrite each other. A series per session is tens a day on a one-person bench, and retention bounds it (`observability.metrics.retention`: 90d / 2 GB).
- **API-equivalent in range is exact, which takes two Prometheus features** (both in the compose command, both asserted by the contract test). `created-timestamp-zero-ingestion` (protobuf scrape) gives each session's counter a zero to start from: its first sample is already non-zero, so without it `increase()` dropped a short session's whole spend — a $0.064 run read **$0**. And every `increase()`/`rate()` in the panels is **`anchored`** (`promql-extended-range-selectors`): plain `increase()` extrapolates past a series' first and last samples, and a session has only a handful, so two $0.065 / $0.078 sessions read **+15% / +68%**, drifting to +93% as time passed. Anchored, both read to the last digit, and the 24 h panel equals the sum of the sessions in it.
- **gRPC is not published.** Phoenix owns `127.0.0.1:4317`; the collector's gRPC listener stays on the fleet network.
- **Phoenix's authentication is stated, not inherited.** Phoenix 21.0.0 (2026-11-02) turns authentication on when `PHOENIX_ENABLE_AUTH` is unset and the server binds beyond loopback, which the image does. Neither the collector nor `dash lake export` sends a key by default, so with the variable unset every trace was answered 401 and dropped: 5,747 failed exports in the collector's log between 2026-11-03 and 2026-11-10. `docker-compose.yml` now sets `PHOENIX_ENABLE_AUTH=${PHOENIX_ENABLE_AUTH:-false}`, which is sound only because Phoenix is published on 127.0.0.1 and otherwise reachable only from the `fleet` network. To run it authenticated, set it to `true` in `.env`, create a system API key in the Phoenix UI, export it as `PHOENIX_API_KEY` for `dash lake export`, and add it as a `headers:` entry on the collector's `otlphttp/phoenix` exporter. To check traces are landing: `docker logs fleet-otel-collector-1 2>&1 | grep -c 'Status Code 401'` stops growing.

### In the console — `/api/claude-telemetry` and the `claude_telemetry` MCP tool

The console reads all of the above, read-only, in one document (`tools/console/claude_telemetry.py`, route `GET /api/claude-telemetry?window=1h|24h|7d&session=<id prefix>&limit=N`, section **Claude Code telemetry (OTel)** on `/live`, MCP tool `claude_telemetry`):

- **metrics** (Prometheus, `anchored` `increase()` over the window): sessions, active time by `type`, tokens by `type` × `model`, lines of code by `type`, commits, PRs, `code_edit_tool.decision` by `tool_name` × `decision`, plus the list of `claude_code_*` series present;
- **events** (Elasticsearch `logs-fleet.claude-*`): counts by `event.action`, per-session `api_request` rollups (requests, models, input/output/cache tokens, cost) and the latest `api_request` / `tool_result` / `api_error` rows.

Cost is Claude Code's own list-price figure and is always labelled **API-equivalent (estimate)** — on a Max subscription it is not a bill; the subscription-vs-API model is `spend_vs_budget`'s job. Session ids are shortened to 8 characters and identity attributes (email, account and organisation ids) are never returned. Env: `PROMETHEUS_URL` and `ES_URL`, the names `docker-compose.yml` sets on the console and devenv (`ELASTICSEARCH_URL` still wins where it is set); unset, both default to `host.docker.internal`, which rootless Podman cannot route to a published port.
- **Client side is USER settings.** Claude Code ignores `OTEL_*` exporter variables in a repository's `.claude/settings.json` — a repo cannot enable telemetry or choose its destination — so `dash observe claude enable --apply` writes `~/.claude/settings.json` `env` from `observability.claude_code` (dry run by default; a one-time `.pre-otel.bak` backup; `disable` removes exactly `CLAUDE_ENV_KEYS`). It applies to sessions started afterwards, in every project and the VS Code extension. With the collector down, sessions are unaffected; their telemetry is dropped.
- **Content gates.** Only `OTEL_LOG_TOOL_DETAILS` is on: without it every hub skill, agent and MCP server is reported as `custom`, so "which skill burned the tokens" has no answer. It adds Bash commands to `tool_result` events, which pass `enrich`'s redaction (`claude.tool_parameters`, `tool_input`, `error`, and the prompt/response fields should those gates ever open). Prompts, responses, tool output and raw API bodies stay off — Kibana is not a second transcript store; the lake already is one.
- **Which fleet caller a session is.** `tools/dash-gen ai-run`, the capped runner behind every local loop step and the console's assistant, sets `OTEL_RESOURCE_ATTRIBUTES` on the session it starts: `fleet.source` (the AI ledger row's `source` in label form, such as `console-assist`), `fleet.call_site`, and `fleet.loop` and `fleet.step` when the caller named them. Claude Code attaches those to every metric datapoint and event it exports, so a capped fleet run can be told from any other local session. A label the environment already carries is kept. The labels are set on the process; whether they arrive in the log plane and Prometheus for a headless session has not been checked against a live run yet.
- **Per-repo attribution** (`OTEL_METRICS_INCLUDE_REPOSITORY`) needs Claude Code ≥ 2.1.269. On older versions the "API-equivalent by repository" panel is empty and events carry no `fleet.repo`; nothing else changes.

**Live vs retroactive.** OTel is forward-only from the moment it is enabled; `dash lake sessions` reads transcripts back to day one. They answer different questions and both stay. Dollar figures from either are Claude Code's own estimates, not an invoice.

### Query surfaces — `prom_query`, `logs_search`, `traces_query`

`/api/claude-telemetry` answers one fixed question. Three read-only routes answer the caller's own, so an agent can audit raw telemetry without opening Grafana, Kibana or Phoenix (`tools/console/telemetry_query.py`, epic bamr87/bamr87#446 phase 1). Each is a console route and an MCP tool of the same name:

| MCP tool | Route | Store | Limits |
| --- | --- | --- | --- |
| `prom_query` | `GET /api/telemetry/prom?query=&start=&end=&step=` | Prometheus `/api/v1/query`, or `/query_range` when `start` is given | every metric selector must name a `claude_code_*` metric: a `__name__` matcher, a bare `{…}` selector, an unknown function and `info()` (it joins `target_info`) are refused before any request; the window and every `[range]` or subquery ≤ 30 days; ≤ 200 series, then `truncated: true`; the step is raised to keep ≤ 500 points a series |
| `logs_search` | `GET /api/telemetry/logs?repo=&run=&trace=&session=&event=&level=&since=&until=&text=&limit=` | Elasticsearch, always `logs-fleet.*` less a node's journal and its triage (the caller never names an index) | filters are `bool` filter clauses on `fleet.repo`/`fleet.project`, `ci.run_id`, `trace.id`, `claude.session_id`/`llm.session_id` (prefix), `event.action` and `log.level`; `text` is a `simple_query_string` over `message` (no fuzzy or slop operators, ≤ 200 characters); the window ≤ 30 days (default 24 h); ≤ 100 hits, newest first |
| `traces_query` | `GET /api/telemetry/traces?session=&trace_id=&slowest=&since=&limit=` | Phoenix REST `/v1/projects/claude-code-otel/spans` or `/traces`; the project is fixed | `trace_id` gives that trace's spans, `session` the session's spans (an attribute filter on `session.id`), neither the window's traces, slowest first with `slowest`; each span carries its kind, model, tokens, latency and status; ≤ 50 rows; the window ≤ 30 days |

All three share the rest. Every request times out after 10 s. A refused query is a `422` that says why, and an unreachable store is a `502` that names it. Identity never comes back. Prometheus' identity labels (`user_email`, `user_id`, `user_account_id`, `user_account_uuid`, `organization_id`, `process_owner` and their dotted forms) cannot be named anywhere in a query: not in a matcher, which could guess a value a prefix at a time; not in a `by`, `without`, `on`, `ignoring`, `group_left` or `group_right` list; and not as a string, with its escapes decoded, so `label_replace`, `label_join` and `sort_by_label` cannot copy or order by one. The labels are also dropped from every series that comes back. A log hit carries only an allowlist of fields (never `user.*`, `claude.user_*` or the tool parameters). Every returned string then passes a redactor for `sk-ant-`, `ghp_`/`gho_`/`ghs_`/`ghu_`/`ghr_`, `github_pat_`, `AIza`, `Bearer …`, JWTs and email addresses, on top of the redaction `enrich` already applied at ingest. The redactor shows at most the first 2,000 characters of a string, masks a value that straddles that cut whole, and reads no more than 4 KiB past it, so a long log line costs no more than a short one. Session ids are returned whole, because they are the join key between the three planes. Cost fields are labelled API-equivalent (estimate). Times are `now`, `now-6h`, `6h`, unix seconds or ISO 8601.

Env: `PROMETHEUS_URL` and `ES_URL` (shared with `claude_telemetry.py`), `PHOENIX_COLLECTOR_ENDPOINT` (shared with the lake), and `PHOENIX_API_KEY`, which is sent as a bearer token only when it is set and is never returned. With Phoenix authentication on and no key, `traces_query` answers `502` and names the variable. Tests: `python3 tools/console/test_telemetry_query.py`, with one case per limit and contract cases over `test_telemetry_query_fixtures.json` in each store's response shape; a socket guard fails any case that opens a connection.

### API-equivalent value vs the Claude subscription

Every Claude dollar figure the fleet measures — `claude_code_cost_usage_USD_total` here, the CLI's `total_cost_usd` in CI (`_data/ai_usage.yml`), the lake's session totals — is Claude Code pricing its own tokens at **API list prices**. It is emitted under subscription (OAuth / Claude Max) logins too, so it is an **API-equivalent value, not money spent**. What is billed is the flat subscription, `harnesses.budget.monthly_ai_usd` ($200/month). `tools/console/subscription.py` sets the two side by side as a discounted rate, and the console's Live and Costs pages and the MCP `spend_vs_budget` tool show the result:

| Field | Meaning |
| --- | --- |
| `api_equiv_usd` | the window's usage at API list prices — "API-equivalent (estimate, not billed)" |
| `subscription_usd` | the flat fee prorated to the same window: `monthly_ai_usd × window_days / days_in_month` (24 h = 200/31 ≈ $6.45 in October) |
| `effective_discount_pct` | `1 − subscription_usd / api_equiv_usd` — how far below list price the subscription priced the usage |
| `rate_multiplier` | `subscription_usd / api_equiv_usd` — what $1 of list-price usage effectively cost |
| `value_multiple` | `api_equiv_usd / subscription_usd` |

Worked example: $92.91 API-equivalent in 24 h against a $6.45 subscription share is a **93.1% effective discount** (rate multiplier 0.069×, value multiple 14.4×). The two numbers are two prices for the same usage and are **never summed**.

**Headroom.** The fee is flat, so there are no "remaining dollars"; what can run out is the plan's usage allowance, and nothing reports it to the fleet. The console shows the month-to-date API-equivalent pace and says *no plan-limit data*; set the optional `harnesses.budget.subscription_reference_api_equiv_usd` (unset by default) to compare the pace against a reference you choose.

**Metered API spend** — runs authenticated with an `ANTHROPIC_API_KEY` (`claude-auth` method `api_key`) — is real per-token billing and is a separate row with its own optional cap, `harnesses.budget.monthly_metered_api_usd` (unset by default). No ledger records the auth method per run yet, so it reads **N/A — not tracked** rather than a guess.

**The two capture paths reconcile.** Validated 2026-10-17 with sessions configured only by `~/.claude/settings.json` (no `OTEL_*` in the environment): Prometheus, the Elasticsearch event sum and Claude Code's own `total_cost_usd` agree to the last digit; Phoenix's LLM token counts equal Prometheus' token counter; each session's events carry the `trace.id` of its trace in Phoenix. The lake's transcript-derived totals equal OTel's `query_source="main"` exactly and are short by the **`auxiliary`** requests (session titles and summaries, ~900 tokens, ~1.5% of a short session's cost), which Claude Code meters but never writes to a transcript. So the lake slightly undercounts; OTel is the complete figure from the day it was enabled.

## Local-model callers, observed — JEV, Kilo, the GenAI conventions

Four things on the node call the local model, and the planes see each differently (bamr87/bamr87#1200 scope 2):

| Caller | What reaches the planes | Through |
| --- | --- | --- |
| **JEV `tier1_local`** (and every Claude Code session) | metrics, events and spans, labelled `fleet.source=jev-conflicts`, `fleet.tier=<tier>`, `fleet.cost_source=local` | Claude Code's native OTel: the exporter settings come from `~/.claude/settings.json` (`dash observe claude enable`), which the tier's from-scratch environment cannot drop; the labels are the one `OTEL_*` variable `local_env` builds itself (`OTEL_RESOURCE_ATTRIBUTES`, `tools/jev/conflicts.py`), the same keys `ai-run` gives the loop runner's sessions |
| **The LangChain agent / LangGraph server** (`fleet-langchain`) | GenAI-convention spans (`gen_ai.*`), rendered as LLM / TOOL / AGENT spans in a Phoenix project named after the emitter | the collector's `transform/openinference` second block maps `gen_ai.operation.name`, the model, the tokens, the tool and the conversation id onto OpenInference (every row `genai-openinference.yml` marks `collector_genai: applied`; `tools/test_activity_contract.py` holds the two equal); `transform/project` files a non-Claude `service.name` under its own project so it never mixes with `claude-code-otel` |
| **Kilo Code** (`kilo.jsonc`: the Opus orchestrator, the local worker) | nothing native yet: Kilo 7.8.x's engine exports no OTLP the hub has seen. What is visible: Ollama's request log (`logs-fleet.container-*`, `fleet.stack: ollama`, through the Quadlet's labels), the GPU and host panels while it runs, and `kilo stats` for its own spend | set the standard OTel environment on the process that starts Kilo so a future build or plugin that exports lands in the right place: `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`, `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`, `OTEL_SERVICE_NAME=kilo`, `OTEL_RESOURCE_ATTRIBUTES=fleet.source=kilo,fleet.call_site=local,fleet.cost_source=local` ([KILO.md](KILO.md#observing-kilo)) |
| **The eval runner** (`tools/evals.py`) | its runs as Phoenix experiments and `_data/eval_runs.yml` rows | unchanged ([Evaluators in Phoenix](#evaluators-in-phoenix)) |

The cost rule holds for all four: a span or datapoint whose model is not a `claude-` id, or whose `gen_ai.provider.name` is `ollama`, is `llm.provider: local` with its estimate zeroed at the collector, never summed with API spend (constitution § 30.4). The labels are names, never values: nothing in `OTEL_RESOURCE_ATTRIBUTES` is a secret, and the exporter endpoint itself is never passed into a tier's environment.

### The pipelines that stalled, and why (2026-11-29 to 2026-12-10)

Three streams went quiet on XE within two weeks of the planes moving there, and none of them errored where anyone looked:

- **`logs-fleet.actions-*` and the console's `/api/lake` (Nov 29).** Both are `lake sync` and `observe ship`, in that order, and nothing on the node ran either: the only scheduled caller was a macOS LaunchAgent (`install-harness-review.sh` refused Linux outright), and the console's `lake-sync` operation needs a GitHub token the node's `.env` did not hold. Nov 29 is the day the planes moved to XE (#1020). Fix: the installer's `--systemd` mode (a user timer, `Persistent=true`), the `observe ship` step added to its job so what the sync pulls is shipped the same run, and the runbook's token step. The ship step is harmless when Logstash is down (it reports and the next step runs).
- **`logs-fleet.app-*` (Dec 3) and the repeated `add_docker_metadata` errors.** The two halves above: Filebeat on Podman paths it did not have, and a second Docker client that failed on every retry. `app` is the dataset of labelled containers' JSON lines, so it stops the moment the shipper starts no input; the console prints such a line on every request, which is why its silence dated the stall.
- **`/api/live` `collector: missing`.** The host-side process lister had only ever been started by hand (`nohup`), on the Mac. `tools/install-live-collector.sh` makes it a service on either machine (a LaunchAgent with `KeepAlive`, or `--systemd` with `Restart=always`), registered in `_data/agents.yml` like every other installer, and `live_collector.py` reads a Linux process's working directory from `/proc` rather than `lsof`.

Each is a step of [docs/XE-RUNBOOK.md](XE-RUNBOOK.md) with the query that proves it came back.

## A node's metrics — one Prometheus, one Grafana

A fleet node is a second kind of producer: a host with a GPU, its own agents and its own listeners, none of which Claude Code's OTel path sees. On 2026-12-10 XE answered that with a second stack beside the hub's (`xe-prometheus` on :9091, `xe-grafana` on :3003, `xe-node-exporter`), unknown to the hub and reachable from no console (bamr87/bamr87#1200). The design here folds a node into the one stack instead:

```text
_data/fleet.yml observability.metrics.node ──render──▶ grafana/dashboards/fleet-node.json   (dash observe verify --write)
tools/observability/prometheus/nodes/<node>/*.yml ──mount──▶ /etc/prometheus/scrape.d        (compose/<node>.yml, over the base file's empty scrape.d)
prometheus.yml scrape_config_files: scrape.d/*.yml ──▶ the node's jobs join the collector's job on the SAME server
_data/ports.yml nodes.<node>.services ◀──held equal──▶ every scrape target's port       (test_observe_contract.py)
```

- **The base file stays the hub's.** `prometheus.yml` gains one line, `scrape_config_files`, pointing at a directory the base compose mounts empty (`prometheus/scrape.d/`, a README and nothing else), so a bench with no node is unchanged and a node's overlay (`compose/x870e.yml`) mounts its own directory at the same target. Compose takes the later mount, so the overlay adds a job set without a second Prometheus, and a second Grafana would only have duplicated the datasource.
- **The GPU is read by node-exporter, not by a custom exporter** (constitution § 10.8; the survey #1200 asked for). Its `drm` collector reads amdgpu's sysfs (`node_drm_memory_vram_used_bytes`, `node_drm_memory_vram_size_bytes`, `node_drm_gpu_busy_percent`), and its default `hwmon` collector the card's temperature and power, joined to the amdgpu chip through `node_hwmon_chip_names`. No ROCm library in the container, no `rocm-smi` on the host, no proxy in Ollama's request path. AMD's device-metrics-exporter is the upgrade if per-process VRAM or clocks are ever wanted; Ollama exposes no `/metrics`, so its request log in Kibana (`fleet.stack: ollama`, through the Quadlet's labels) stays the record of what it served, and tok/s stays with the eval runner.
- **Host processes are scraped as `host.containers.internal`.** `twindash` binds the node's loopback (§ 30.1); a container reaches a host loopback port only where Podman maps that name onto it (pasta does). The scrape file says so, and the runbook says how to check from the scraper's own namespace and what to do when it does not (bind the exporter on the bridge gateway as well, never on the LAN).
- **Every target is a registered listener.** `_data/ports.yml` grew a `nodes:` block (bamr87/bamr87#1205): each port a node holds beside the compose stack, with its owner, its bind (`loopback`, `fleet`, `internal`, `lan`), how it is probed, the scrape job that reads it, and a status (`retire` for the old stack, `personal` for Home Assistant, `unidentified` for `*:8081` with the issue that tracks it). `tools/fleet-compose.py check` (drift check (m)) holds the shape, refuses a LAN bind that is not a recorded exception, and claims every host-bound node port against the fleet allocation; `test_observe_contract.py` holds the scrape files and the block equal in both directions.
- **The dashboard is generated.** `fleet-node` (`fleet_observe_node.py`, rendered by `dash observe verify --write` like `fleet-logs`) shows VRAM used and size, GPU busy, temperature and power, CPU, memory and the model stores' free space, and `up` by job, so a `twindash` target that the container cannot reach is a red tile rather than an empty panel. Its PromQL uses plain `rate()`: a node's series are continuous, and `anchored` buys nothing there.

Operate: `docker compose -f docker-compose.yml -f compose/x870e.yml --profile elk --profile metrics up -d` on the node ([docs/XE-RUNBOOK.md](XE-RUNBOOK.md) step 3), then `curl -s http://127.0.0.1:9090/api/v1/targets` lists every job `up`. Retiring the old pair is the runbook's last step and Amr's call; nothing here stops a container.

## Evaluators in Phoenix

Phoenix holds every Claude Code span, but a span says what happened, not whether it went well, and nothing joined a run to what became of its output ([ADR 0009](adr/0009-agentic-efficacy-model.md)). The evaluators write that judgment back onto Phoenix's own objects as annotations, so its UI can filter, sort and compare by them. All of it is local and $0: no GitHub write and no hosted model. The code is `.github/scripts/dash-gen/phoenix_evals.py`; the settings are `_data/fleet.yml` `observability.traces.evaluators`.

```bash
tools/dash observe evaluate                 # the last 24 h of claude-code-otel (console: "Observe: run the evaluators in Phoenix")
tools/dash observe evaluate --since 7d --dry-run   # read and judge, write nothing
python3 tools/evals.py run jev-tier1-local --judge --phoenix   # an eval run, recorded as a Phoenix experiment
```

| Evaluator | On | Kind | What it says |
| --- | --- | --- | --- |
| `tool_outcome` | each `claude_code.tool.execution` span | CODE | `ok` or `error`, with the error class |
| `llm_call` | each `claude_code.llm_request` span | CODE | `ok`, `retried` (attempt > 1) or `failed` |
| `context_pressure` | each `claude_code.llm_request` span | CODE | prompt tokens (input + cache read + cache write) over the model's window: a local model's pin `context` (32k for `qwen3-8b-cc`), else `context_window` (1M, every allowed hosted model); `ok`, `high` (≥ 0.6) or `overflow` (≥ 0.9) |
| `cache_reuse` | each `claude_code.llm_request` span | CODE | the prompt's share read from the cache |
| `session_health` | each session in the window | CODE | `failing` for autocompact thrash (`thrash_compactions` compactions or more), a request at overflow, or three failed requests; `degraded` for a failed request, high pressure, or a quarter of four or more tool calls in error; else `healthy` |
| `jev_outcome` | the session of each JEV ledger row that recorded one | CODE | what JEV did with that attempt: `resolved`, `failed`, `shadow-pass`, `shadow-fail`, `escalated`, with the row's reason, tier, model and cost |
| `merge_intent` | an experiment run of `jev-tier1-local --judge` | LLM | the local-model judge: did the resolution keep both sides' changes? `merge_intent.shadow` until its eval set passes |

Every annotation carries the same `identifier` (`fleet-evaluators`), so Phoenix upserts it: a re-run replaces the last verdict and never stacks a second. The first run creates each evaluator's annotation config (its labels, scores and direction) and assigns it to the project; a config that already exists is left as it is. A JEV row whose session Phoenix does not have (an attempt from before the OTel export, or from another machine) is counted and skipped.

The outcome join needs the session id. JEV now records the CLI's `session_id` on every model attempt's ledger row (`_data/jev_resolutions.yml` `session`), and that id is the `session.id` the attempt's spans carry in Phoenix ([JEV.md](JEV.md)).

The first run, over 12 hours of this node's spans on 2026-11-30, rated ten sessions `failing`. All ten were the local model's, with 3 to 5 compactions in 7 to 19 requests: the autocompact thrash behind the local tier's real-PR failures, now visible per session instead of only in a ledger reason.

**The merge-intent judge** (`tools/jev/judge.py`) is the one LLM evaluator, a role of the node's pinned local model (constitution § 30.3). A program first computes what it can know for certain: each line either side added, whether the result has it verbatim and if not its closest line, and each line either side removed, whether it is still there and whether the other side changed it too. When every added line is present and every removed line is gone, a rule answers `keeps_both` with no model call. Otherwise the model reads the four versions, the diffs and that evidence, writes its reasoning first and answers one yes/no per side, and the label is derived from the two answers. Asked for a label directly, the model committed to it before it looked: it once wrote that the result was missing an import and still answered `keeps_both`. Its eval set, `test/evals/jev-merge-judge` (18 cases), passed 18 of 18 on 2026-11-30, the same on two runs; until a gated pull request moves `judge.status` to `active`, its verdicts are recorded as `merge_intent.shadow`.

## The field contract

Documents are ECS where ECS has a field and `fleet.*` where it does not.

| Field | Source |
| --- | --- |
| `@timestamp`, `message` | The log line itself — `fleet_lake`'s splitter, so the timestamp is when GitHub recorded it, not when we shipped it |
| `log.level` | Parsed from the line; inferred for unstructured output so "show me errors" works across all three datasets |
| `event.dataset`, `event.module` | Which stream, and which producer (`github.actions`, `claude.agent`) |
| `service.name`, `fleet.repo` / `.project` / `.category` / `.stack` | Attribution, from the registry and the container labels |
| `ci.run_id`, `.workflow`, `.job`, `.step`, `.conclusion`, `.branch`, `.sha` | The run this line came from |
| `llm.model`, `.cost_usd`, `.turns`, `.session_id` | Present on AI runs |
| **`trace.id`** | **`fleet_lake.trace_id_for(run_key)` — byte-identical to the Phoenix trace id** |

`ecs_from_agent_run()` also emits **one summary document per AI run**, tagged `event.module: claude.agent`. The per-line documents carry the same `llm.*` fields, so a cost aggregation must sum the summary and not the lines — otherwise the total is multiplied by the line count. That is why the two carry different `event.module` values, and why a test asserts it.

### Redaction, and the leak that shaped it

GitHub masks secrets in its own logs. Nothing masks a local container's, and nothing masks a `--dry-run` preview written to disk. Redaction is therefore applied in **two** places on purpose: in the shipper as it builds each document, and in the one shared Logstash `enrich` pipeline every input passes through. Redacting per input instead would work right up until someone adds another.

The pipeline **drops the verbatim copies before it redacts**, and that ordering is not cosmetic. Logstash's http input, in ECS-compatibility mode, stores the *whole raw request body* in `event.original`. On the first live document through this stack, the indexed result showed a correctly masked `message` sitting next to an unmasked copy of the same GitHub token — redaction looked like it was working. `event.original`, `log.original` and the http input's transport metadata are now removed first, and a contract test asserts the ordering.

Free-text fields other than `message` are redacted too: a stack trace in `error.message` is exactly where a token ends up, and a journal line's text is repeated in `journal.template` and quoted in the `triage.*` fields. The filter knows token prefixes only, so a password typed into a `sudo` command line is not masked.

## Retention and disk

Retention lives in [`_data/fleet.yml`](../_data/fleet.yml) `observability.logs.retention_days` and is **rendered** into ILM policies by `dash observe verify --write`, never hand-written. That is what stops the two drifting — and a drifted delete phase on a laptop ends as a cluster wedged read-only at Elasticsearch's 95% flood watermark, which fails silently until the next write.

`dash observe status` reports total bytes against `disk_budget_gb` and warns well before that point.

**Memory is the real constraint, not disk.** Elasticsearch takes roughly twice its heap in resident memory. The default is `ES_HEAP=512m` — not the 1 GB that looks natural — because this bench runs around twenty containers from a dozen projects inside a 7.7 GiB Docker VM, and 1 GB took Elasticsearch to an exit-137 OOM kill on its first start. If a container dies with code 137 it was OOM-killed: lower the heap, stop what you are not using, or give Docker Desktop more memory. Kibana is the heaviest of the five and the one to stop first.

Logstash's heap is `LS_HEAP=512m`. It had 256m while nothing but Claude Code's events reached it. On 2026-11-17 Filebeat began shipping container logs again and that heap ran out twice in an hour (`java.lang.OutOfMemoryError: Java heap space`, an exit and a restart): first when Filebeat reconnected with a few thousand buffered lines, then when a MkDocs rebuild printed five thousand lines in a minute. Between the two it collected its old generation 220 times in twenty minutes. At 512m the same MkDocs flood passed without one old-generation collection, for about 250 MiB more resident memory. Every pipeline in `tools/observability/logstash/pipelines.yml` also sets `pipeline.workers` (one for each input, two for `enrich`), because the default is one worker per CPU for each pipeline: 44 on this bench. Setting them halved Logstash's threads and was not enough on its own; the second failure happened with five workers. An out-of-memory error in Logstash's own log, with no exit 137, is the heap and not the kernel: raise `LS_HEAP`. A change to a file that is mounted on its own (`filebeat.yml`, `pipelines.yml`) reaches the container only when it restarts: `docker restart fleet-filebeat-1`. Filebeat ran a retired input for a week after its fix was merged, and no container log reached Elasticsearch in that time.

## The portal

The Console's **Observe** tab ([`tools/console/`](../tools/console/README.md)) embeds the pinned Kibana dashboard and the Grafana panels, with `Open full app ↗` beside each and the Traces pane unchanged. A plane that is not running renders as a **Start** button, never an error — the stack is opt-in behind a profile, so "not running" is the ordinary state. A plane that is running but **stale** is the other quiet failure: both dashboards open on a relative window, so a plane whose newest line is older than that window renders "No data" over every document it holds. The Logs and Metrics pages therefore read each data stream's oldest/newest `@timestamp` (`dataset_stats`), open the embeds on the narrowest window (24h/7d/30d/90d, overridable with `?range=`) that contains the newest line, and say how old it is — with the two steps that refill the plane (extract every run's logs into the lake, then ship) when it is more than two days behind. The ship ledger lives in the lake, so the page also reports `lake_runs`: a ledger of zero beside indexed documents means the lake was rebuilt, not that shipping failed. The Grafana pane follows the console's light/dark theme.

Two things make the embeds work, and both fail the same silent way when wrong — a blank iframe and one line in a browser console nobody has open:

- **Pinned ids.** Kibana dashboard ids and the Grafana dashboard and datasource `uid`s are fixed in the committed saved objects, not minted at import. `dash observe verify` resolves every id the contract references against those files.
- **A `frame-src` allowlist.** The console now sends a deliberately narrow CSP: `frame-src` naming the three plane origins from `observability.portal.frame_src`, plus `frame-ancestors 'none'`. There is no `default-src` — `index.html` is a single file of inline script and style, so a policy with one would have to carry `'unsafe-inline'` to work at all, which is a worse policy than none. The `frame-ancestors` half is a free win: this origin can dispatch workflows with the operator's `FLEET_TOKEN`, and is now not embeddable by anyone. A full nonce-based CSP (UPS-OPS-23) needs `index.html` templated and is a separate change.

Grafana runs with an anonymous **Viewer** so an embed does not have to complete a login across origins, and on port **3001** because the wiki has owned 3000 since before this plane existed.

## The code index

Kilo Code's codebase index is a local store, not a fourth question. Logs, metrics and traces still answer what was said, how much, and what shape a run had. The index answers a different one — *where is the code that means this* — and it is operated from the same front door so a missing submodule or a down vector store is visible next to the other planes instead of as a silent empty search.

`kilo.jsonc` turns indexing on for this worktree. The scanner walks the filesystem and skips a path segment named `.git`, not the tree beside it, so every checked-out submodule under `projects/` is in the same index as the hub. An uninitialized submodule is an empty directory and is not indexed; `dash observe status` lists those paths. Opening a submodule as its own workspace does not inherit this file — that repo's git root is the submodule, and the hub does not write into it.

The same collection is what the harness searches when it needs to harmonize the fleet, not a second copy in Elasticsearch. `tools/dash index status` reports coverage and the scanner's blind spots. `tools/dash index search` is semantic search with hits below `observability.indexing.analysis.min_score` dropped. `tools/dash index harmonize <pattern>` embeds the pattern once and takes the best hit inside each submodule, so a project that does not clear the floor is a gap rather than a victim of some other repo filling the top-k window. The Observe tab's Index pane draws the same three views. A nonsense query scored about 0.55 and real matches sat at 0.72 and above, which is why the floor is 0.66 and not the client's default of 0.4.

The scanner globs with `dot: false` and has no setting for it, so a dot-directory never reaches Kilo's collection, and `.github` is the control plane: about 210 tracked files of workflows, actions and the `dash-gen` generator, of which the index held 0 chunks. The hub indexes those trees itself. `tools/dash index supplement` reads the tracked files under `observability.indexing.supplement.paths`, cuts them into line windows and compares them with a collection of the hub's own beside Kilo's (`fleet-dotdirs`: Kilo clears its collection when it rebuilds, and points written there would go with it). It is a dry run that says what is stale. `--apply` embeds the changed files and drops the removed ones, stops at the chunk cap and the deadline, and writes nowhere else; about 2,900 chunks took 70 seconds on the node. It embeds only with the model the contract names, and only when `ai_models.local` pins that model by tag, manifest digest and weights and the embedder serves exactly those (constitution § 30.3). Nothing refreshes it on a schedule: run it after `.github` changes. `tools/dash index status` says whether it is built and whether it is served.

Built is not served. A search reads the supplement only when `observability.indexing.supplement.serve` is `true`, and then the two collections take turns in the ranking instead of being sorted by score together. Sorted together, the workspace's 443k chunks outranked the control plane's on almost every question about it, because prose in `docs/` and in forty submodules scores above the workflow it describes. The embedder's eval set is [`test/evals/index-supplement`](../test/evals/index-supplement/cases.yml): 20 questions local sessions actually had about `.github`, each with the file their shell search ended in. A case passes when that file is among the first 10 hits at or above the floor, and the set was written to pass at 16. On 2026-11-30 it scored 13. One ranking by score had scored 5. Searched alone, the supplement put the right file in its first five hits for 17, but five of those score between 0.58 and 0.65, which is where an unrelated question's best hit lands too (0.645 at most, over ten of them), so the floor that keeps noise out cuts them as well. The set failed the mark it was written with, and the maintainer chose that day to serve the supplement at the measured baseline: `serve` is `true` and the set's pass mark is 13, a floor a later change must hold rather than a bar that was met. `python3 tools/evals.py run index-supplement` measures it again at $0.

The vector store is Qdrant, started by `tools/dash observe up` with the elk profile, bound to `127.0.0.1:6333`, and labelled so Filebeat ships its logs into `logs-fleet.container-default`. The image is pinned (`observability.indexing.qdrant_version`) because Kilo's client is 1.17.0 and refuses a server more than one minor away — `latest` was 1.19.1 and the scan never started. The embedder is native Ollama on the Mac (`brew services start ollama`, model `nomic-embed-text`), not a container — Docker Ollama is too slow for embeddings, and this bench already OOM-killed Elasticsearch beside a second heavy container. `kilo.jsonc` and `_data/fleet.yml` `observability.indexing` both name that URL and model; `test_observe_contract.py` fails when they do not. From inside the console container the embedder is reached at `host.docker.internal:11434`, because `127.0.0.1` there is the container. Rootless Podman cannot reach a host loopback port that way (the request times out), so a Podman node runs Ollama as a container on the `fleet` network, publishes it to `127.0.0.1:11434` only, and sets `FLEET_OLLAMA_URL=http://ollama:11434` in `.env`; unset, the compose default stays `host.docker.internal`. Qdrant is reached at `qdrant:6333` there for the same reason; both come from `QDRANT_URL` and `OLLAMA_URL`, which `docker-compose.yml` sets on `console` and `devenv` and `fleet_observe.probe_url` prefers over the contract. The collection is NEVER recomputed — Kilo names it after a hash of the workspace root path, and that path is `/Users/bamr87/bamr87` on the host and `/workspace` in a container, so the store is listed instead and the fullest `ws-` collection chosen; `QDRANT_COLLECTION` overrides the choice. The scan itself starts when Kilo opens this workspace, not when the stack comes up.

A session uses the index only when it is told to. On 2026-11-30 the lake held 56 local sessions and 4,347 tool calls: `code_search` and `lake_recall` were never called, any `fleet` MCP tool eight times, all in one session, and 1,864 shell commands contained `grep`, `rg` or `find`. Nothing in the agent context named either tool, and both load on demand, so a session saw only their names. `AGENTS.md` now says to search the index first and `grep` for the exact symbol after. To see whether sessions do, refresh the lake with `tools/dash lake sessions` and run this against `.dash-lake/fleet.sqlite`:

```sql
select name, count(*) as calls, count(distinct key) as sessions
from session_tools
where name like 'mcp__fleet__%'
group by name
order by calls desc;
```

## Per-repo: emit, ship, standalone

The hub runs one stack; every repo is a producer. The [`templates/elk/`](../templates/elk/README.md) kit is that half, fanned out additively like every other:

```bash
tools/fanout.sh --kit elk --target <name>          # DRY RUN — inspect the diff
tools/fanout.sh --kit elk --target <name> --apply  # one PR
```

It seeds the vendored shipper config, the label fragment, a standalone single-node overlay, and the UPS-OPS-10 logging adapter for the detected stack — then **prints the one line a human adds** to `docker-compose.yml`. It never edits a hand-written compose file, for the same reason the feedback kit never edits a hand-written page shell.

`filebeat.fleet.yml` is **vendored, not templated**: byte-identical in every repo, and held there by drift check (i). A drifted copy still ships, into the same shared index, with different fields — which is not a broken repo but a quietly inconsistent dataset, and those are only noticed when a dashboard filter comes back empty for one repo and nobody can say since when.

Standalone mode (`compose.elk.yml`) is deliberately simpler than the hub's — no Logstash, no Grafana. One repo's logs need to be searchable, not normalised across a fleet. It switches Filebeat's output with `-E` flags rather than editing the vendored payload, and the emission-side redaction in the adapters is what protects it, since the hub's central filter is not in its path.

## xe, metered like a cloud

The x870e node writes an hourly report of itself: the host, every container, and the tokens Ollama evaluated. Each resource is named as an AWS, Azure, and GCP product with a list price. The same tokens are priced as electricity and as Anthropic, OpenAI, and xAI list rates. The code is [`tools/xe_meter/`](../tools/xe_meter/meter.py). A user timer runs `python3 tools/xe_meter/meter.py` on the hour and writes the checkout's gitignored `.fleet/xe-meter/`, so the host timer and the console container read the same hour. The console shows the latest report at **Observe → xe** (`GET /api/xe/meter`; `?refresh=1` measures again). The published site does not carry it.

It reads the node's own Prometheus on :9091, the old pair the section above retires, and twindash's live feed, so **Measure now** works only from a console running on the host: from the console container both are out of reach. [`tools/xe_meter/README.md`](../tools/xe_meter/README.md) lists its inputs and limits.

## Where its output shows up

| Surface | What it shows |
| --- | --- |
| Harness Console `:4001` → **Observe** | All three planes, embedded, with the ops as jobs |
| Kibana `:5601` | `fleet-ci` (failing steps + the agent runs behind them), `fleet-local` (container and app logs), `claude-code` (every API request with cost and tokens; every tool call, decision and failure) |
| Grafana `:3001` | `fleet-logs` — live Claude Code spend, burn rate, cache share, tokens, spend by source and repo (Prometheus); then volume and error rate by repo, agent spend by model, CI failures by workflow (Elasticsearch). `fleet-stars` — the open-source radar: the account's GitHub stars by category and language, stars over time, the fastest risers, the repos closest to the fleet and the AI verdicts, pushed to the collector by `tools/dash stars metrics --push` ([STARGAZER.md](STARGAZER.md#grafana-the-radar-over-time)). `fleet-node` — a node's host and GPU (VRAM, busy, temperature, power, CPU, memory, the model stores) and whether its scrape jobs are up ([A node's metrics](#a-nodes-metrics--one-prometheus-one-grafana)) |
| Prometheus `:9090` | Claude Code's raw counters, per session; on a node, its node-exporter and host agents too (`scrape.d`) |
| Phoenix `:6006` | The trace tree for any `trace.id` seen in the other two; project `claude-code-otel` holds live Claude Code spans |
| `tools/dash observe status` | The same numbers without a browser, plus whether Qdrant is up and which submodules are checked out |
| `tools/dash index harmonize` | Which submodules share a pattern, and which do not — the harness gap list |
| Harness Console `:4001` → **Observe** → **Index** | Store health, coverage bars, semantic search, and the harmonize gap list |
| Harness Console `:4001` → **Observe** → **xe** | This machine's hourly cloud-equivalent bill, containers, and local tokens against Anthropic, OpenAI, and xAI |

Nothing appears on the Pages dash. The committed `_data/*.yml` aggregates stay the published surface; raw logs stay here.

## Files

| Path | What |
| --- | --- |
| [`_data/fleet.yml`](../_data/fleet.yml) `observability:` | The contract — retention, datasets, redaction prefixes, portal ids, image versions, the code-index URLs, `claude_code:` (the OTel client settings) and `activity:` (the activity replay store's switch, sources and caps; off, nothing reads it yet — [FLEET-ACTIVITY-REPLAY-DECISIONS.md](prd/FLEET-ACTIVITY-REPLAY-DECISIONS.md)) |
| [`kilo.jsonc`](../kilo.jsonc) | Kilo Code indexing for this worktree. URLs and model must agree with `observability.indexing` |
| [`tools/observability/`](../tools/observability/) | Logstash pipelines, the Filebeat config, the OTel collector + Prometheus configs, the GenAI ↔ OpenInference attribute map (`otel-collector/genai-openinference.yml`), a node's scrape jobs (`prometheus/nodes/<node>/`), and the rendered ES/Kibana/Grafana objects |
| [`compose/x870e.yml`](../compose/x870e.yml) | The node overlay: Prometheus reads the node's scrape jobs, and the node-exporter with the GPU collectors joins the metrics profile ([A node's metrics](#a-nodes-metrics--one-prometheus-one-grafana)) |
| [`.github/scripts/dash-gen/fleet_observe_node.py`](../.github/scripts/dash-gen/fleet_observe_node.py) | The `fleet-node` dashboard's renderer, from `observability.metrics.node` |
| [`_data/ports.yml`](../_data/ports.yml) `nodes:` | Every listener a node holds beside the compose stack: owner, bind, probe, scrape job, status |
| [`.github/scripts/dash-gen/fleet_observe.py`](../.github/scripts/dash-gen/fleet_observe.py) | Shipper, ECS mappers, renderers, status |
| [`.github/scripts/dash-gen/fleet_lake.py`](../.github/scripts/dash-gen/fleet_lake.py) | `iter_log_entries()` and the `shipments` ledger |
| [`templates/elk/`](../templates/elk/README.md) | The per-repo kit |
| [`tools/install-harness-review.sh`](../tools/install-harness-review.sh), [`tools/install-live-collector.sh`](../tools/install-live-collector.sh) | The two local jobs that feed this plane and the console's `/live` page: a LaunchAgent on the Mac, a systemd user unit with `--systemd` on a node ([The pipelines that stalled](#the-pipelines-that-stalled-and-why-2026-11-29-to-2026-12-10)) |
| `docker-compose.yml` profiles `elk` + `metrics` | The log stack, plus `otel-collector` and `prometheus` (Claude Code's native telemetry) |
| [`tools/console/claude_telemetry.py`](../tools/console/claude_telemetry.py), [`tools/console/telemetry_query.py`](../tools/console/telemetry_query.py) | The console's read side: the fixed `/api/claude-telemetry` document, and the `prom_query` / `logs_search` / `traces_query` query surfaces |
| [`tools/xe_meter/`](../tools/xe_meter/meter.py) | The hourly xe report and `GET /api/xe/meter` |

Tests: `test_fleet_observe.py` (the mappers), `test_observe_contract.py` (compose ↔ `fleet.yml` ↔ saved objects, both directions; the node overlay, scrape files and `nodes:` block), `test_fleet_compose.py` (the `nodes:` block's rules), `tools/test_activity_contract.py` (the activity envelope and the attribute map ↔ the collector's transform), `templates/elk/tests/` (the kit), `tools/console/test_claude_telemetry.py` and `tools/console/test_telemetry_query.py` (the console's read side), `tools/xe_meter/test_meter.py` (the xe meter's token window and prices). All offline, all in `tools/run-all-tests.sh`.
