# twindash

One machine definition, two dashboards that show the same thing: a **terminal UI** (tmux, braille charts, live tables, plus the native tools you'd run anyway: btop, amdgpu_top, nethogs) and a **web UI** (Grafana). Both render the same boards from the same queries, so every number in one is in the other.

```
machines/<name>.toml ──► collectors ──► exporter :9105 ──┬─► /metrics ──► Prometheus ──┬─► Grafana (web)
   (what the machine is,   host, gpu,    (systemd user    │                             │
    what to watch,         containers,    service)        └─► /api/live/<feed> ─────────┼─► Infinity tables
    thresholds, apps)      apps, net,                                                    │
                           journal, steam                    boards.py ──► spec ──┬──────┘
                                                                                  └──► tui.py (terminal)
```

- **boards.py** defines the boards once (overview, machine, storage, gpu, containers, network, agents, llm), shaped by the machine file: GPU rows only with GPUs, the llm board only with an `ollama` app, a row per application kind that has probes, the uplink by name, mounts and disks from `[host]`.
- **grafana.py** turns each board into a Grafana dashboard; **tui.py** draws the same board in a terminal by running the same PromQL against Prometheus (`query_range` for charts and sparklines, instant for the rest) and reading the exporter's live JSON for the tables Prometheus can't hold (health verdicts with text, containers with their app summaries, listeners vs the firewall, connections, journal lines). Grafana reads those through the Infinity datasource.
- Panels: `Stat` (a number + sparkline, threshold colours), `Series` (time series; stacked, mirrored in/out, right axis, per-day bars), `Bars` (share of a capacity: memory, VRAM, each filesystem), `Table` (PromQL labels as columns), `Live` (exporter feed: table, verdicts or log).

Everything on the machine side is Python standard library (3.11+) and runs as the login user: no sudo, no pip. Prometheus, Grafana and node_exporter run as containers (docker or rootless podman) on the host network, bound to loopback; the workstation reaches them through an ssh tunnel at port + `tunnel_offset`.

## Use

```sh
ln -s ~/bamr87/tools/twindash/bin/twindash ~/.local/bin/twindash

twindash check x870e              # validate machines/x870e.toml, count boards and panels
twindash deploy x870e             # rsync package + machine file, then `twindash up` on the machine
twindash tui x870e                # attach the terminal UI (tmux on the machine)
twindash tui x870e --rebuild      # … rebuilt (after a deploy, or a big terminal resize)
twindash tui x870e --local        # the boards drawn here, through the tunnel (no tmux, no native tools)
twindash web x870e [board]        # open Grafana here, through the tunnel
twindash tunnel x870e status
```

Terminal keys: `1-9` / Tab / ← → boards · `j k` scroll · space/`b` page · `[ ]` time range (5m … 30d) · `r` refresh · `q` quit. In the tmux session F1-F8 are the boards and F9+ the native tools.

On the machine: `twindash up|down|status|logs [svc|exporter]|purge`, `twindash health` (verdicts, exit status = the worst), `twindash exporter --feed containers` (one feed as JSON), `twindash board network --once --width 160`.

## A new machine

Copy `machines/example.toml` to `machines/<name>.toml`. Everything not in it comes from `DEFAULTS` in `twindash/config.py`. The parts that usually differ:

| section | what |
| --- | --- |
| `[machine]` | `prefix` (metric names and Grafana uids), `ssh`, `python`, `root`, `tunnel_offset` |
| `[prometheus]` `[grafana]` `[node_exporter]` | ports, images, retention, `scrape` (= the terminal's resolution), `extra` scrape targets; `deploy = false` to use one that's already there |
| `[stack]` | compose `project` and `container_prefix` (name the existing ones to adopt a stack and keep its volumes), `runtime` docker/podman, `compose` binary |
| `[host]` | uplink `nic`, hwmon chips, CPU/disk temperature sensors and thresholds, `mounts` with thresholds and notes, disk device regex |
| `[gpu]` | PCI id → name, thresholds; DRM cards are read from sysfs, processes from `/proc/*/fdinfo` |
| `[[apps]]` | application probes: `kind` (postgres, redis, elasticsearch, kibana, logstash, prometheus, grafana, qdrant, phoenix, langgraph, ollama, http) matched by `container` / `service` / `image` globs; `port` is the container port (its published host port is looked up) or the host port for host-network containers; `url` overrides; `name` prefixes the metrics |
| `[storage]` | `scan` roots for the "what uses the space" tree (du at idle I/O priority, `scan_every`), thresholds for unlisted filesystems, drive temperature and wear limits; SMART comes from udisks2 over D-Bus, no root |
| `[checks]` | `apps = [...]`: apps that get their own line in the verdicts |
| `[net]` | ICMP targets, lookup name, firewall (firewalld or none), port names |
| `[journal]` | priority, identifiers / regex to leave out |
| `[steam]` | for gaming machines: the client and running games |
| `[agents]` | the agents board: agent `processes` by name, the [Agents Observe](https://github.com/simple10/agents-observe) API (`observe`) for Claude Code's hook events, `ollama`, triage judgments, `otel` = chart `claude_code_*` (federate them into this Prometheus), `dashboard` / `phoenix` = link targets as the viewer's browser reaches them, `hosts` = path prefix → host for sessions other machines send |
| `[terminal]` | default range, refresh, btop config and loader, `[[terminal.native]]` windows (`@btop`, `@btop-gpu`, `@btop-net` or any command; `requires` a path) |
| `boards` | which boards, in which order, in both UIs |

## Journal triage

`twindash triage` (`twindash/triage/`, its own systemd user unit `twindash-triage.service`) reads the whole journal continuously, folds every line into a **pattern** (numbers, ids, addresses and times replaced; a fingerprint per program + pattern) and counts patterns per minute in SQLite (`~/.local/share/twindash/triage/triage.db`). Two judges:

- **rules** (`triage/rules.py`) — the alert parameters: hardware and kernel errors, OOM kills, ssh brute force and new login sources (critical from a public address), sudo failures, account and sudo-run firewall/ssh changes, crash, restart and container crash loops, dead ssh tunnels, journal floods. Each has `levels` (count → severity) within a `window`; override or add rules in `[triage.rules.<name>]`.
- **a local LLM** (`triage/llm.py`, Ollama, default `qwen2.5:14b`) — a verdict (noise · benign · degraded · suspicious · critical) with the likely cause and one next step for every new warning-or-worse pattern, every rule hit and every flood; the backlog gets at most half the hourly budget. `[triage.llm].ollama` says whose Ollama it is: `on-demand` (the default) starts it for work and stops it after 30 idle minutes, for a machine where triage is its only user; `running` uses it while it is up and never starts or stops it, for one that others share; while a Steam game runs nothing is sent (the rules still alert). With `[triage.trace].url` set (Phoenix: `http://127.0.0.1:6006/v1/traces`) every judgment is an OpenInference trace — the pattern in, the verdict out, the Ollama call with its messages, tokens and timings — sent by `otlp.py` (stdlib OTLP/protobuf); the agents board links each verdict to it.

High and critical alerts go out at once (desktop notification, `~/.local/share/twindash/events.jsonl`, and the Mac's `xe-alerts` poller from bashos `chui/`); warnings arrive as a digest every 6 h. With `[triage.elk].url` set, the journal and the verdicts are also shipped to the fleet's Logstash `journal-in` (bamr87 hub, `docs/OBSERVABILITY.md`).

```sh
twindash triage top --since 2h      # the journal grouped into patterns, with verdicts (works without the daemon)
twindash triage status | alerts | patterns | show FP | judge FP | mute FP [--days N] REASON | selftest [--llm]
twindash triage install             # (re)write and restart the unit; `twindash deploy MACHINE --sync-only` first
```

## The local LLM board

`xe-llm` on x870e shows everything Ollama does, whichever program asked: each request with its client, model, tokens, speed and how long it waited, the models loaded, and requests and tokens over time by client and by model. `collectors/llm.py` reads it from Ollama's own request log, `/api/ps` and the host's sockets, so no client changes and nothing sits between it and Ollama. It never reads a prompt or an answer (Phoenix has those, for clients that send traces).

| column | how it is known |
| --- | --- |
| model | the one the log says loaded for it, else the one whose `expires_at` moved when it ended. `several` = two models finished between two looks; `none` = refused before it reached a model |
| client | the process whose socket to Ollama last sent when the request began, named after its container, its systemd service or its script. `unknown` = it connected and left between two looks (half a second) |
| waited | from the request to the first slot line: loading the model, or another request first |

Counts start when the exporter does; Prometheus keeps the history. Requests to other servers (llama.cpp's own, for one) are not in it.

## The pilot: x870e

`machines/x870e.toml` adopts the stack that ran there before (compose project `xe-metrics`, its volumes and ports, the `xe_*` metric names), so the history from before twindash carries on, and `replaces` the old `xe-exporter.service`. Its terminal session runs on its own tmux socket (`twindash`), so the older `xe-dash` session is untouched. To go back: `systemctl --user disable --now twindash-exporter`, then `bash ~/.local/share/xe-dash/metrics/metrics.sh up` on the box.

## Not yet exercised

The docker runtime path, NVIDIA GPUs (only amdgpu sysfs is read) and firewalls other than firewalld have no machine to test on yet; they degrade to "no data" rather than failing.
