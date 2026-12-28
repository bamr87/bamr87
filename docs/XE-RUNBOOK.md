# XE runbook — deploy and apply the observation platform on the workload node

> The ordered deploy steps for XE (hostname `steamdeck`, node `x870e`, RX 9070 XT, SteamOS, rootless Podman): the fleet MCP token and its tunnel, the checked-in compose and Quadlet changes, the Filebeat and lake fixes, the live collector, the console restart, and the queries that prove each step. Every step is Amr's to run (constitution § 10.5, § 30.1); nothing here runs itself.

skip-visuals: terminal-only runbook; the proof of every step is the command output quoted beside it, and no screen renders differently.

## Rules of the road

- **Each numbered step is one deploy.** Run it, run its check, and stop if the check fails; the rollback line undoes exactly that step. Nothing below merges a pull request, changes a repository setting, variable or secret, or touches Amr's Mac.
- **Placeholders, never values.** Every `<…>` is a value you create or already hold. No token, hostname or key is written here, in a commit, or in a job log. `.env` on XE is mode `600`, gitignored, and never printed whole; read one name with `grep -c '^NAME=' .env` (a count, not a value).
- **The checkout first.** XE's `~/bamr87` was 238 commits behind `origin/main` on 2026-12-10 with local edits (bamr87/bamr87#1197). Bringing it current is its own approved deploy under that issue; every step below assumes the files it names are in the checkout, so run `git -C ~/bamr87 log -1 --format=%h` and check the file is there before the step that needs it.
- **Which pull request carries what.** The MCP token block, the tunnel Quadlet and this runbook: this PR (`infra/cloudflared/`). The node overlay, the scrape jobs and the node dashboard: bamr87/bamr87#1217 (`compose/x870e.yml`, `tools/observability/prometheus/nodes/x870e/`). The Filebeat fix, the Podman preflight, the `--systemd` installers and the OTel labels: bamr87/bamr87#1218 (`tools/install-live-collector.sh`, `tools/install-harness-review.sh --systemd`). A step that needs a file from one of them says so; until that PR is merged and the checkout carries it, skip the step.
- **Commands run on XE** in `~/bamr87` as your own user unless a line says otherwise. `docker` is the two-line wrapper over `podman` ([docs/CONTAINERS.md](CONTAINERS.md#podman)); `podman compose` and `docker compose` are the same call.

## 0. Read-only baseline (no change)

```bash
cd ~/bamr87 && git status --short | head -20 && git log -1 --format='%h %ad' --date=short
podman ps --format '{{.Names}}\t{{.Status}}\t{{.Ports}}' | sort
ss -tlnp | awk 'NR==1 || /LISTEN/' | sort -k4
curl -s -o /dev/null -w 'console %{http_code}\n' http://127.0.0.1:4001/api/health
curl -s -o /dev/null -w 'mcp %{http_code}\n'     http://127.0.0.1:4002/mcp
curl -s http://127.0.0.1:9200/_cat/indices/logs-fleet.*?h=index,docs.count,store.size\&s=index
```

Expected on 2026-12-10: console `200`; `mcp` `401` (the server is up and refusing, which is correct) or connection refused (the sidecar exited for want of a token, step 1 fixes it); `logs-fleet.actions-*` and `logs-fleet.app-*` present but not growing (steps 4 and 5 fix those).

## 1. HARNESS_MCP_TOKEN into fleet-mcp

The `mcp` sidecar reads its bearer from the `.env` the repository mounts read-only (`HARNESS_MCP_DOTENV`, default `<repo>/.env`); nothing passes it through the environment, so `podman inspect` never shows it. It is a separate secret from the console token and is never reused.

```bash
cd ~/bamr87
grep -c '^HARNESS_MCP_TOKEN=' .env || true                  # 0 means unset, the fault found on 2026-12-10
umask 077; printf 'HARNESS_MCP_TOKEN=%s\n' "$(openssl rand -hex 32)" >> .env
grep -q '^HARNESS_MCP_PORT=' .env || printf 'HARNESS_MCP_PORT=4002\nHARNESS_MCP_TUNNEL_METRICS_PORT=4003\n' >> .env
podman compose --profile mcp up -d --no-deps mcp             # recreates the sidecar only; console untouched
```

Check: without the header the server answers `401`; with it the MCP handshake lists tools.

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:4002/mcp     # 401
HARNESS_MCP_TOKEN="$(grep '^HARNESS_MCP_TOKEN=' .env | cut -d= -f2-)" \
  .venv-mcp/bin/python tools/console/smoke_mcp_layer.py --url http://127.0.0.1:4002/mcp console_overview
podman logs --since 5m fleet-mcp-1 2>&1 | grep -c 'Created new transport with session ID'   # ≥ 1 after the smoke
```

`smoke_mcp_layer.py` reads the token in-process and prints tool names only. If `.venv-mcp` is absent, `tools/console/mcp.sh --list-tools` creates it first.

Rollback: remove the `HARNESS_MCP_TOKEN=` line from `.env` and recreate the sidecar the same way; it goes back to refusing to serve.

## 2. Tunnel start

The gate is step 1's token; the tunnel is only the door. Two forms, one at a time, never both.

**2a. Compose quick tunnel** (the Mac's pattern: profile `mcp-tunnel`, the probe counts `401` as healthy):

```bash
podman compose --profile mcp --profile mcp-tunnel up -d mcp mcp-tunnel
tools/dash mcp --tunnel-url            # https://<random>.trycloudflare.com/mcp, written to .dash-live/mcp-tunnel-url
podman compose --profile mcp --profile mcp-tunnel ps mcp mcp-tunnel     # both (healthy)
```

**2b. Quadlet** (keeps the tunnel across a compose restart; the SteamOS ordering fix is in the unit):

```bash
cp infra/cloudflared/fleet-mcp-tunnel.container ~/.config/containers/systemd/
systemctl --user daemon-reload && systemctl --user start fleet-mcp-tunnel
systemctl --user --no-pager status fleet-mcp-tunnel | head -5
tools/dash mcp --tunnel-url
```

For a stable hostname, switch the unit's `Exec=` to the named form, create the Podman secret from stdin (`printf '%s' "<TUNNEL_TOKEN>" | podman secret create fleet-mcp-tunnel-token -`), add `HARNESS_MCP_ALLOW_HOSTS=<hostname>` to `.env`, and recreate the `mcp` sidecar as in step 1 so its Host allowlist admits the name.

Check, from any machine that is not XE: the connector handshake, not an HTTP 200.

```bash
HARNESS_MCP_TOKEN="<the step-1 token>" python3 tools/console/smoke_mcp_layer.py --url "https://<hostname>/mcp" console_overview
```

Then register the Grok connector as **streamable HTTP** at `https://<hostname>/mcp` with the header `Authorization: Bearer <token>` (a stdio helper that forwards to the tunnel is not this interface and fails while looking connected, [mcp-layer.md](../tools/console/docs/mcp-layer.md#a-remote-client-that-says-connected-but-lists-zero-tools)). Validate it through Grok Bot calling `console_overview` end to end; no GraphQL (Amr's rule).

Rollback: `podman compose --profile mcp-tunnel stop mcp-tunnel`, or `systemctl --user stop fleet-mcp-tunnel`. The hostname dies with the tunnel.

## 3. Quadlet and compose apply (the checked-in configuration)

Once the checkout carries the metrics PR, the node runs the hub's one Prometheus and Grafana with XE's scrape jobs and dashboard layered on by an overlay. The overlay only adds a `node-exporter` and swaps Prometheus's `scrape.d` mount; the base file is unchanged.

```bash
cd ~/bamr87
docker compose -f docker-compose.yml -f compose/x870e.yml config --quiet && echo 'overlay ok'
docker compose -f docker-compose.yml -f compose/x870e.yml --profile elk --profile metrics up -d --no-deps prometheus node-exporter grafana
tools/dash observe verify                # the committed dashboards equal the contract's render
```

Grafana provisions dashboards from the mounted directory on its own schedule (30 s), so the node dashboard appears without a bootstrap run; `tools/observability/bootstrap.sh` is still the right call after an Elasticsearch or Kibana change.

Check:

```bash
curl -s http://127.0.0.1:9090/api/v1/targets | python3 -c 'import json,sys; [print(t["labels"]["job"], t["health"], t["scrapeUrl"]) for t in json.load(sys.stdin)["data"]["activeTargets"]]'
curl -s 'http://127.0.0.1:9090/api/v1/query?query=node_drm_memory_vram_used_bytes' | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["result"][:1])'
curl -s http://127.0.0.1:3001/api/dashboards/uid/fleet-node | python3 -c 'import json,sys; print(json.load(sys.stdin)["dashboard"]["title"])'
```

Every job reads `up`; a `twindash-*` target that reads `down` with a connection error means the container cannot reach the host process at `host.containers.internal` — see "If a host target is unreachable" below. The GPU series exist only when node-exporter's `drm` collector sees `/sys/class/drm/card*/device` (amdgpu does), and the temperature and power series come from its `hwmon` collector.

The Ollama Quadlet is bamr87/bamr87#1197's deploy, not this one; the repository's file and XE's still differ on the network wait and boot start until that issue closes.

Rollback: `docker compose -f docker-compose.yml -f compose/x870e.yml --profile metrics stop node-exporter`, then `docker compose --profile metrics up -d --no-deps prometheus` (the base file alone restores the single scrape job).

### If a host target is unreachable

`twindash` listens on the host's loopback (`127.0.0.1:9105`, `:9107`), and a container on the Podman bridge reaches a host loopback port only where Podman maps `host.containers.internal` onto it (pasta does; slirp4netns and some bridge setups do not). Test from the scraper's own network namespace, and read the gateway if it fails:

```bash
podman exec fleet-prometheus-1 wget -qO- --timeout=3 http://host.containers.internal:9105/metrics | head -2
podman network inspect fleet --format '{{range .Subnets}}{{.Gateway}}{{end}}'
```

If the first command times out, the honest fix is on twindash's side: bind its exporters on the bridge gateway address as well as loopback (still not the LAN, § 30.1 holds), then point the two scrape jobs at that address in `tools/observability/prometheus/nodes/x870e/node.yml` by a hub pull request. Do not publish the exporters on `0.0.0.0`.

## 4. Filebeat on rootless Podman

Filebeat autodiscovers containers over the Podman socket and reads their `ctr.log` files; both paths come from `.env`. A missing socket path becomes an empty directory under Podman, and the shipper then logs the same connection error on every retry and ships nothing — the repeated `add_docker_metadata` errors. The pipelines PR removes that redundant processor (autodiscover already attaches the container metadata) and makes `tools/dash observe up` refuse to start the shipper when the two values do not name a live socket and a directory.

```bash
cd ~/bamr87
systemctl --user enable --now podman.socket && ls -l "/run/user/$(id -u)/podman/podman.sock"
grep -E '^(DOCKER_SOCK|CONTAINER_LOG_ROOT)=' .env     # expected:
#   DOCKER_SOCK=/run/user/<uid>/podman/podman.sock
#   CONTAINER_LOG_ROOT=/home/<you>/.local/share/containers/storage/overlay-containers
podman compose --profile elk up -d --no-deps --force-recreate filebeat
```

Check, after two minutes:

```bash
podman logs --since 2m fleet-filebeat-1 2>&1 | grep -ci 'docker\|add_docker_metadata' || true   # 0
curl -s 'http://127.0.0.1:9200/logs-fleet.container-*/_count?q=@timestamp:>now-5m'              # count > 0
curl -s 'http://127.0.0.1:9200/logs-fleet.container-*/_search?size=1&q=fleet.repo:*&sort=@timestamp:desc' | python3 -c 'import json,sys; h=json.load(sys.stdin)["hits"]["hits"]; print(h[0]["_source"]["fleet"] if h else "NO ATTRIBUTED LINE")'
```

The third command proves attribution survived the processor's removal: a recent line with `fleet.repo` set. `logs-fleet.app-*` grows again as soon as a labelled container prints a JSON line with `level` and `msg` (the console does on every request).

Rollback: `git checkout -- tools/observability/filebeat/filebeat.yml` on the node and recreate Filebeat the same way.

## 5. The lake sync and the shipped Actions logs (the Nov 29 stall)

`logs-fleet.actions-*` is `observe ship` replaying what `lake sync` pulled, and nothing on XE ran either: the only scheduled caller was a macOS LaunchAgent, and the console's `lake-sync` operation needs a GitHub token the node's `.env` did not hold. The pipelines PR gives the installer a `--systemd` form and adds the ship step to its job.

```bash
cd ~/bamr87
gh auth status || gh auth login            # the user's own login; the timer reads `gh auth token`
tools/install-harness-review.sh --root "$PWD" --systemd --print-job | head -30     # read it first
tools/install-harness-review.sh --root "$PWD" --systemd                            # the timer, 06:23 local
systemctl --user start bamr87-harness-review.service                               # one run now
journalctl --user -u bamr87-harness-review.service --since -30m --no-pager | tail -20
```

For the console's own `lake-sync` and `observe-ship` operations (the Jobs page, the MCP `console_run`), add `FLEET_TOKEN=<token>` to `.env` and restart the console (step 7); the console passes it through by name.

Check:

```bash
curl -s http://127.0.0.1:4001/api/lake | python3 -c 'import json,sys; d=json.load(sys.stdin); print({k: d.get(k) for k in ("synced_at","runs","shipped","phoenix")})'
curl -s 'http://127.0.0.1:9200/logs-fleet.actions-*/_search?size=0' -H 'content-type: application/json' -d '{"aggs":{"newest":{"max":{"field":"@timestamp"}}}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["aggregations"]["newest"]["value_as_string"])'
```

The newest `@timestamp` moves past 2026-11-29 after the first run.

Rollback: `tools/install-harness-review.sh --systemd --uninstall`.

## 6. The live collector (`/api/live`)

The console runs in a container and cannot see host processes; `tools/console/live_collector.py` runs on the host and writes `.dash-live/sessions.json` through the bind mount. Nothing ran it on XE, so `/api/live` reported `collector: missing`.

```bash
cd ~/bamr87
tools/install-live-collector.sh --root "$PWD" --systemd         # a user service, restart=always
systemctl --user --no-pager status bamr87-live-collector | head -5
python3 -c 'import json; d=json.load(open(".dash-live/sessions.json")); print(d["generated_at"], len(d["sessions"]), "session(s)")'
curl -s http://127.0.0.1:4001/api/live | python3 -c 'import json,sys; s=json.load(sys.stdin)["sessions"]; print(s.get("collector"), s.get("age_s"))'   # ok <30
```

Rollback: `tools/install-live-collector.sh --systemd --uninstall`.

## 7. Console restart

Needed after any `.env` change the console reads (`FLEET_TOKEN`, `DASH_CONSOLE_TOKEN`, `FLEET_OLLAMA_URL`) and after the checkout moves, because the container serves the mounted tree but keeps its process.

```bash
cd ~/bamr87
podman compose up -d --no-deps console
podman compose ps console                                        # (healthy) within 90 s
curl -s http://127.0.0.1:4001/api/health
curl -s http://127.0.0.1:4001/api/state | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("code_state") or d.get("version") or "ok")'
```

`--no-deps` keeps Postgres, Redis and the MCP sidecar as they are. The Grok connector's tunnel is untouched by this restart; only step 2's commands touch it.

## 8. Retire the second metrics stack (Amr's call)

`xe-prometheus` (`:9091`), `xe-grafana` (`:3003`) and `xe-node-exporter` duplicate what step 3 gives the hub stack. Stop them only after the `fleet-node` dashboard shows the GPU and host panels filled for a day; their volumes hold XE-only history that the hub's Prometheus does not import.

```bash
podman ps -a --format '{{.Names}}\t{{.Status}}' | grep '^xe-'
podman stop xe-grafana xe-prometheus xe-node-exporter            # stop, do not rm; the volumes stay
```

Rollback: `podman start xe-prometheus xe-grafana xe-node-exporter`.

## 9. Readable names in agents-observe

agents-observe files a session under the name of its folder, so a worktree, `/tmp` and the home folder each become a project, and it calls the session `main:1a2b3c4d:claude`. Most subagents have no name. [`tools/observe_enrich.py`](../tools/observe_enrich.py) works the right names out from what the store already holds and writes them back over loopback. It needs no change to the hooks, the container or the unit.

Run it in a terminal of XE itself. A terminal inside a Flatpak app (VS Code) has its own state folder, so a run made there cannot be undone from outside.

```bash
cd ~/bamr87
tools/observe_enrich.py --window all --full                      # what would change; writes nothing
python3 - <<'PY'                                                 # the way back for everything: a copy of the database
import os, sqlite3, time
home = os.path.expanduser("~/.local/share/agents-observe")
dst = f"{home}/observe-before-enrich-{time.strftime('%Y%m%d')}.db"
with sqlite3.connect(f"file:{home}/data/observe.db?mode=ro", uri=True) as a, sqlite3.connect(dst) as b:
    a.backup(b)
os.chmod(dst, 0o600); print(dst, os.path.getsize(dst) >> 20, "MB")
PY
tools/observe_enrich.py --window all --apply                     # prints the run's id
tools/observe_enrich.py --runs                                   # every run that wrote, newest first
```

Run it again whenever the names have fallen behind: `tools/observe_enrich.py --apply --changed --window 7d` reads only the sessions with activity since the last such run. Nothing schedules it: a timer would be a net new agent, which waits for the end of the freeze ([FLOW.md](FLOW.md#the-freeze--364)) or for Amr to allow it.

Sessions that have no project at all are a separate choice, because agents-observe has no way to take a project away again: `tools/observe_enrich.py --window all --parts unassigned`, then the same with `--apply`. The projects this leaves empty (`deck`, `tmp`, `work`) are yours to delete in agents-observe's own settings; the tool never deletes one.

Rollback: `tools/observe_enrich.py --undo <run> --apply`. It leaves alone what changed since, and says so. A session that had no name keeps the start of its id, which is what the dashboard shows for no name. The database copy restores the rest.

What this step does not do, and why (checked on 2026-12-25 on a copy of the store):

- **No mount for Grok's transcripts.** With `~/.grok/agent-host` mapped, agents-observe v0.9.12 opens those files and reads 0 calls and 0 tokens. They hold roles, text and tool calls, but no usage, model or time, so there is nothing to count.
- **No sync of the Mac's transcripts.** The store holds 19 sessions from the Mac, the newest from 2026-12-16. XE's lake has none of them: each machine's lake reads its own `~/.claude/projects`. The place to look for their cost is the Mac itself (`tools/dash lake sessions`, then `tools/dash lake review`, run there). Copying transcripts between machines is worth deciding again if the Mac sends sessions once more.

## Verification queries, all in one place

| What | Command | Healthy reads |
| --- | --- | --- |
| Every data stream's newest line | `for d in actions app container claude journal triage; do printf '%s ' $d; curl -s "http://127.0.0.1:9200/logs-fleet.$d-*/_search?size=0" -H 'content-type: application/json' -d '{"aggs":{"n":{"max":{"field":"@timestamp"}}}}' \| python3 -c 'import json,sys; print(json.load(sys.stdin)["aggregations"]["n"].get("value_as_string"))'; done` | each within its producer's cadence; `actions` after the timer's first run |
| Shipper health | `podman logs --since 10m fleet-filebeat-1 2>&1 \| grep -ci error` | `0` |
| Scrape targets | `curl -s http://127.0.0.1:9090/api/v1/targets \| python3 -c 'import json,sys; print({t["labels"]["job"]: t["health"] for t in json.load(sys.stdin)["data"]["activeTargets"]})'` | every job `up` |
| GPU | `curl -s 'http://127.0.0.1:9090/api/v1/query?query=node_drm_gpu_busy_percent'` | one series |
| Node dashboard | `curl -s http://127.0.0.1:3001/api/dashboards/uid/fleet-node -o /dev/null -w '%{http_code}\n'` | `200` |
| Claude Code telemetry | `curl -s 'http://127.0.0.1:9090/api/v1/query?query=count(claude_code_session_count_total)'` | ≥ 1 after a session |
| Lake | `curl -s http://127.0.0.1:4001/api/lake` | `synced_at` today |
| Live | `curl -s http://127.0.0.1:4001/api/live \| python3 -c 'import json,sys; print(json.load(sys.stdin)["sessions"]["collector"])'` | `ok` |
| MCP | `curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:4002/mcp` | `401` |
| Tunnel | `tools/dash mcp --tunnel-url` | a URL; `530` from Cloudflare means the tunnel restarted and the connector holds a dead hostname |
| Planes, one call | `tools/dash observe status` | every plane reachable, sizes under the disk budget |

## What this runbook does not do

It does not sync the checkout, redeploy the Ollama Quadlet, name the owner of `*:8081` or enrol the node (`nodes.hosts.x870e.enabled`): those are bamr87/bamr87#1197 and #1205, each with its own approval. It does not enable a scheduled model workload (#1047 stands), bind any class of work to the local executor (§ 30.6), or touch the Mac.
