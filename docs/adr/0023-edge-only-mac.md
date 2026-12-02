# ADR 0023 — The edge-only Mac: the Mac runs no containers, x870e holds every store, and one outbound link carries everything between them

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1075 (merged 2026-12-02 by @bamr87)
- **Date**: 2026-12-01
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-01: "relieve all of the fleet containers and have only the console running locally (non-dockered) but connected to x870e's containers", then "improve/refactor/redesign the architecture for this integration … how do we send local mac monitoring history to the xe server? goal is to be lightweight on the mac"), and answered its open choices the same day: the edge agent is the OpenTelemetry Collector, no off-box copy for now, run the backfill and move local models to x870e now; the maintainer accepts or rejects it by merging the PR that adds it
- **Related**: [ADR 0003](0003-fleet-platform-nodes-iac-and-scale-out.md) (nodes, placement, the link), [docs/PLATFORM.md](../PLATFORM.md), [docs/OBSERVABILITY.md](../OBSERVABILITY.md), [docs/CONTAINERS.md](../CONTAINERS.md), ADR 0020 (#1008, the platform on Google Cloud), ADR 0022 (#1028, local models on x870e), epic #594

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

**What was done by hand on 2026-12-01.** The Mac's Docker VM (7.7 GiB) was saturated: the live collector's `ps` and `dash node status`'s `docker ps` were timing out. x870e was already running the whole fleet core under rootless podman: Postgres, Redis, the Elastic stack, Prometheus, Grafana, Phoenix, Qdrant, the OTel collector, a console and a devenv, all on its loopback, started by VS Code's devcontainer CLI from `~/bamr87`. So the Mac's 25 containers were stopped (not removed, volumes intact), and two LaunchAgents replaced them: one `ssh -N` carrying 13 loopback forwards plus the podman API socket, and the console run natively (`tools/console/run.sh`) with its job history and Django state copied out of its volume. The console reported all five planes reachable and read x870e's containers. The edge's whole footprint is now about 100 MB (console 82 MB, link 4 MB, live collector 14 MB, measured as `phys_footprint`).

**Where the running system and ADR 0003 disagree.**

1. x870e runs SteamOS, not bashOS. Its engine is rootless podman 6 with no `docker` CLI, so `nodes.hosts.x870e.docker: ssh://x870e` cannot work: Docker's SSH transport runs `docker system dial-stdio` on the far side, and so does OpenTofu's Docker provider. The checkout there is `~/bamr87`, not `~/dev/bamr87`, and it lagged `main` by 47 commits with local edits on 2026-11-30, so the planes run configuration the Mac's tree no longer describes.
2. ADR 0003's link is a container (`node-link`, phase 2) on the edge. A Mac that runs no containers cannot host it.
3. ADR 0003 keeps Postgres and Redis on the Mac until phase 9. The Mac's Postgres held five empty databases of about 7.5 MB each, the same five x870e holds, so nothing argues for keeping them on the Mac except the backup prerequisite, which still stands.
4. The hand-built link forwards the podman API socket. That socket is the `deck` account's whole container engine: whoever can write to it can start a container that mounts `deck`'s home. The forwarding-only key PLATFORM.md designs cannot narrow it, because `permitopen` limits TCP forwards only; a key allowed to forward at all may open any Unix socket its user can.
5. Telemetry now crosses the link raw: Claude Code exports to `127.0.0.1:4318`, which is x870e's collector. When x870e sleeps, reboots or is off the LAN, the exporter retries briefly and drops. PLATFORM.md promised buffering in phase 4.
6. The Mac's monitoring history is stranded in stopped volumes: `es-data` 1.29 GB, `phoenix-data` 593 MB (one SQLite file), `qdrant-data` 458 MB, `logstash-data` 67 MB (a persisted queue, up to 1 GB, that may hold events never indexed), `prometheus-data` 55 MB (14 blocks and a WAL), `grafana-data` 51 MB. None of it is on x870e. Even `fleet.actions`, which x870e also ships from its own lake, does not overlap: the Mac's 6.6 M documents run from 2026-09-20 to 10-30 and x870e's 1.05 M from 11-23 to 11-29.

**Forces.** The Mac stays light: that is why this exists. Placement has one source, `_data/fleet.yml` `nodes:`, never a hand-kept port list. The link grants the least it can. Nothing is lost while x870e is off. Every change to a machine is a deploy step (§ 10.5), and nothing new listens on the LAN.

## Decision

1. **The Mac is an edge with a native runtime.** `nodes.hosts.mac.runtime: native`, a value beside `compose`, means the Mac runs no containers. What runs there is a short declared list of native processes, each a LaunchAgent the hub generates: the link (decision 2), the console, the edge agent (decision 4), and the agents that already exist (weekly, harness review, live collector, workspace sync). `nodes.services` gains a `default:` node, x870e, and names only the exceptions. On a native edge `tools/dash up` installs or checks those agents and never starts a container; `--local` stays for an emergency, by hand. Docker Desktop is not needed day to day and stays stopped once the backfill (decision 6) is verified.

2. **The link is generated, native and restricted.** `tools/dash node link install|status|remove` renders the forwards `tools/fleetcore/nodes.py` already computes (`Resolution.forwards`) into a LaunchAgent running one `ssh -N` with `ExitOnForwardFailure`, `ServerAliveInterval` and no control master, restarted by launchd when it drops. `status` probes every forward end to end. It uses the forwarding-only key (`~/.ssh/fleet_node_link`, with `dash node key`'s `authorized_keys` line, one `permitopen` per port), never the interactive `deck` key, and a placement change regenerates the agent and the key line together. It forwards only what the edge consumes: the planes' UIs and APIs (9200, 5601, 3001, 9090, 6006, 6333), the lake shipper's Logstash input (8088), the edge agent's upstream (decision 4), Postgres and Redis (5432, 6379) for native tools, and the engine view (decision 3). It forwards no Unix socket.

3. **The engine is read through a proxy and changed through the node's own CLI.** x870e runs a read-only Docker-API proxy on its loopback in front of the podman socket: GET on containers, info, version and events, every other method refused. The link forwards it as one TCP port, and `nodes.hosts.x870e.docker` names it (`tcp://127.0.0.1:<port>`), so `fleetcore.host`, the console's container views and `dash node status` read x870e through it. Every change to x870e's containers runs on x870e: `tools/dash node run x870e -- <args>` is `ssh x870e 'cd <checkout> && tools/dash <args>'`, so a compose file and its bind mounts are always resolved on the machine that owns them. `DOCKER_HOST` is never set on the edge. OpenTofu for x870e runs the same way, on x870e against its local socket, because its Docker provider needs a write endpoint and the only one is local to the node.

4. **Telemetry is push-only, through one buffering edge agent.** One native agent on the Mac listens where clients already send (`127.0.0.1:4318` and `4317`, OTLP: Claude Code, the console, the stars radar), tails the edge's own logs (`~/Library/Logs/{fleet-console,x870e-link,live-collector,…}` and the console's job logs), samples host metrics (CPU, memory, load, disk, network), and adds `host.name` and `fleet.node=mac` as resource attributes. It exports OTLP to x870e's collector through the link with a disk-backed queue (bounded, default 1 GiB or 7 days). It does no other processing: every transform, redaction and routing rule stays in x870e's collector and Logstash, the one place they are written (`tools/observability/`). x870e's side gains the routes: OTLP logs that are not Claude Code's go to the `fleet.app` dataset instead of the Claude-specific pipeline, and host metrics reach Prometheus with the node as a label. The agent is the OpenTelemetry Collector's contrib build (the maintainer's choice, 2026-12-01), the same software and configuration language as x870e's collector, installed natively from its release under the always-latest rule, with a footprint budget of 100 MB. Fluent Bit is the fallback if the measured footprint exceeds it (see alternatives). Nothing on the edge listens beyond loopback, and nothing on x870e ever connects to the Mac.

5. **x870e holds every store; the Mac keeps only what a native process needs locally.** On the Mac: the lake (`.dash-lake/`, SQLite, which the console reads), the console's state and job history (`~/.dash-run/`) and the edge agent's queue. On x870e: Postgres, Redis, Elasticsearch, Prometheus, Phoenix, Qdrant, Grafana, Kibana and every dev stack's data. One node, x870e, ships the GitHub-sourced datasets (`fleet.actions`) from its own lake; the edge sends only what exists nowhere else, through the agent.

6. **History moves once: exported on the Mac, transformed on x870e.** The Mac's whole part is a byte stream: `tools/dash node migrate export --from mac --to x870e` tars each named volume read-only and streams it, zstd-compressed, over SSH into an archive on x870e's HDD (`/var/mnt/llm/archive/<node>-<date>/`). Every conversion then runs on x870e against those files, on scratch ports, never through the link; the table below gives the method per store. Each import is idempotent (original document ids with `create` semantics, block ULIDs, snapshot names) and reversible (a delete by `labels.origin_node`, the copied block directories, the recovered collections). The Mac's volumes are deleted only after `migrate verify` reports matching counts, an off-box copy exists (decision 8) and the maintainer says so; the archive stays.

7. **The node runs the checkout it says it runs.** `nodes.hosts.x870e.checkout` records `~/bamr87`, the checkout that owns the `fleet` compose project there. The devcontainer and the planes share that project, so a second checkout would fight it. `dash node status` reports how far the checkout is behind `origin/main` and whether it is dirty; `dash node sync x870e` fast-forwards it when clean and recreates only the services whose configuration changed, and when it is dirty it reports and changes nothing.

8. **Durable data is backed up before the Mac's copy goes.** A nightly job on x870e writes `pg_dumpall`, a copy of Redis's RDB, an Elasticsearch snapshot (an `fs` repository), Qdrant snapshots and a Prometheus snapshot to the HDD and keeps 14 days, and a restore drill proves one of each. Its node's durable volumes are adopted into OpenTofu ([infra/README.md](../../infra/README.md)) so `prevent_destroy` guards them. A copy off the box (the bucket of ADR 0020, or a weekly pull to the Mac) is the maintainer's choice, and it is what ADR 0003 phase 9 still requires before the Mac's durable volumes (Postgres, zer0-CMS's data) are deleted. On 2026-12-01 the maintainer chose none for now, so until one is chosen the Mac's stopped volumes are that copy and none of them is deleted, the monitoring volumes of decision 6 included.

9. **Heavy local work follows the stores.** Dev stacks (`tools/dash dev up <project>`) run on x870e from its checkout, and while a stack runs a second forwarding process carries its `dev_port` to the Mac's loopback, stopped with the stack; editing happens over VS Code Remote-SSH or on x870e itself. Local models are x870e's Ollama (its GPU, ADR 0022): every consumer's `OLLAMA_URL` points at a forwarded x870e port, and the Mac's own Ollama is stopped.

### The backfill, store by store

| Store | Method on x870e, against the archived copy | What moves |
| --- | --- | --- |
| Elasticsearch | A temporary ES 9.5.3 on the archived data, with ILM held; scroll, then bulk `create` with the original `_id` and no ingest pipeline into the live data streams, each document labelled `labels.origin_node: mac` | `fleet.claude`, `fleet.app`, `fleet.container` and `fleet.actions` (its time range does not overlap x870e's); the live streams' ILM then ages them out with their write index |
| Logstash queue | A temporary Logstash on the archived data dir, on x870e's `fleet` network, runs the `enrich` pipeline alone, adds the same label and drains the persisted queue into the live Elasticsearch | any events the Mac never indexed |
| Prometheus | `promtool tsdb dump-openmetrics` of the archived TSDB, head included; every series gains `origin_node="mac"`, because the Mac's `up`, `scrape_*` and `job` labels are the same as x870e's and copied blocks would merge them into one series; staleness markers are dropped, because the dump prints them as NaN and an imported NaN is an ordinary value that turns `increase()` and `sum()` into NaN; `promtool tsdb create-blocks-from openmetrics` rebuilds the blocks one UTC day per input file (it loads its whole input and re-parses it once per block window), and they are moved into the live TSDB, where Prometheus loads them on its next reload | every series, `claude_code_*` included, from the oldest block |
| Phoenix | Not merged: there is no import of one Phoenix database into another, and replaying 566 MB of spans through the client re-runs every transform and depends on the version. A copy of the archived `phoenix.db` is served on demand as `phoenix-archive` on x870e's loopback (`127.0.0.1:16006`; a newer image migrates the copy, never the archive) | browsable, not merged |
| Qdrant | A temporary Qdrant on the archived data; each collection x870e lacks is snapshotted and recovered into the live Qdrant; a collection both have keeps x870e's, since it is a rebuildable index | the collections x870e lacks |
| Grafana and Kibana | Dashboards, searches and data views come from the repo's provisioning; any that are not provisioned are exported from the archive and imported by API | hand-made objects, if any |

### The shape

```
   Mac · EDGE (runtime: native, no containers)          x870e · WORKLOAD (podman, rootless, loopback only)
   ┌──────────────────────────────────────────┐        ┌───────────────────────────────────────────────┐
   │ console (native)  ──reads──┐             │        │ db · redis · elasticsearch · logstash · kibana │
   │ Claude Code ──OTLP──┐      │             │        │ prometheus · grafana · phoenix · qdrant        │
   │ edge agent ◀────────┘      │             │        │ otel-collector · engine proxy (read-only)      │
   │  (queue on disk, tails     │             │        │ dev stacks · ollama (GPU)                      │
   │   ~/Library/Logs, host     ▼             │        │                                                │
   │   metrics) ──▶ link: one ssh -N, forwarding-only key, permitopen per port ══▶ 127.0.0.1:<port>   │
   │ lake (SQLite) · ~/.dash-run (state, jobs)│        │ archive + nightly backups on the 8 TB HDD      │
   └──────────────────────────────────────────┘        └───────────────────────────────────────────────┘
        changes to x870e: tools/dash node run x870e -- <args>  (ssh, resolved in x870e's checkout)
```

## Consequences

- **The Mac carries about 100 MB of native processes**, plus the edge agent's budgeted 100 MB, in place of 25 containers in a 7.7 GiB VM. Docker Desktop can stay off.
- **One port list and one key line**, both from placement. A placement edit cannot leave a forward the key refuses or a port the link forgets.
- **The forward is least-privilege.** The link can reach only the listed TCP ports. Changing containers needs the interactive key and runs in the node's checkout, where it is logged in the shell's history and the node's journal.
- **Telemetry survives x870e being off** for as long as the queue's bound, and the Mac's own logs and host load are observed for the first time.
- **One timeline.** Mac-only history lands in the stores the dashboards already read, labelled by origin; `fleet.actions` is not duplicated.
- **x870e is now a hard dependency.** While it is off, asleep or out of reach, the planes, Postgres, Redis and dev stacks are unavailable from the Mac, and the console says so. `tools/dash up --local` is the only fallback.
- **Off the LAN the link cannot connect** until the overlay-network decision PLATFORM.md leaves open is taken.
- **x870e is a gaming machine on SteamOS.** Its OS updates are Valve's (an A/B root), so podman, lingering and `podman-restart` must survive them, and `dash node status` checks each.
- **New moving parts:** a native binary with its own update path on the Mac, and the engine proxy on x870e.

## Alternatives considered

- **ADR 0003 as written: planes to x870e, Postgres and Redis and the link on the Mac.** The Mac's VM was saturated with the planes alone, and the link as a container needs Docker on the edge.
- **Forward the podman socket**, as was done by hand on 2026-12-01. It hands the edge full control of x870e's containers through a forward the restricted key cannot narrow.
- **`docker -H ssh://x870e`.** It needs a `docker` CLI on SteamOS's read-only root, and it points the Mac's compose files and bind mounts at a remote engine.
- **Tailscale or WireGuard instead of SSH.** It solves working off the LAN, but adds a daemon on both sides and a third-party control plane, where the link's design keeps SSH as the only API. It is revisited with the overlay-network decision.
- **No edge agent**, with clients exporting straight through the link. It is the lightest option, but it loses everything sent while x870e is off and leaves the Mac's own logs and host metrics unobserved.
- **Fluent Bit as the edge agent.** It is in Homebrew and uses about a tenth of the memory, but it carries OTLP metrics and traces through its own data model, and its macOS host metrics are partial. It is the fallback if the collector's measured footprint exceeds the budget.
- **Filebeat on the Mac** (today's placement `filebeat: every`). No containers are left on the Mac for it to read, and the remaining sources either speak OTLP or are files the agent tails.
- **Snapshot and restore for the Elasticsearch backfill.** It needs `path.repo` and a restart on both nodes and restores whole backing indices beside the live data streams. The scroll-and-bulk copy is a standard-library script that lands documents in the streams the dashboards already read.
- **Merging Phoenix's SQLite into x870e's.** No supported path merges two databases, so the archive is served instead.

## Phases

Each phase is its own pull request, or deploy step, after this ADR is accepted.

- **P0 — done by hand on 2026-12-01.** The Mac's containers were stopped, the link and the console run as hand-written LaunchAgents (`~/.dash-run/bin/`), and the console's state was copied out. P1 replaces them. The same day, at the maintainer's word, two later phases were done by hand as well: P2's backfill and P5's move of local models.
- **P1 — the link and the edge, as code.** `runtime: native`, `services.default`, `dash node link`, `dash node run`, `dash up` on a native edge, and `dash node status` with checkout drift, together with the two deploy steps: installing the link key's line on x870e and starting the engine proxy there. The hand-written agents are removed.
- **P2 — the backfill.** `dash node migrate export|import|verify`, run once for the monitoring volumes; the maintainer's yes, after an off-box copy exists, then deletes those volumes on the Mac. Run by hand on 2026-12-01, so the command is written from that run: the archive is `x870e:/var/mnt/llm/archive/mac-2026-12-01/` (1.9 GB, with a README giving each result and its undo); every count matched (Elasticsearch 7,314,859 documents plus 17 drained from the queue, Prometheus 21,392,632 samples, Qdrant 17,341 points); Phoenix is served on demand; the Mac's volumes are kept.
- **P3 — the edge agent.** The native collector and its LaunchAgent, x870e's routes for `fleet.app` and host metrics, and the footprint measured against the budget.
- **P4 — backups and the restore drill.** After them, the Mac's durable volumes are retired.
- **P5 — dev stacks and local models on x870e.** `dash dev --node`, per-stack forwards, `OLLAMA_URL` to x870e, and the Mac's Ollama stopped. The local-model half was done by hand on 2026-12-01: the Mac's Homebrew Ollama is stopped and no longer starts at login, the link forwards 11434 to x870e's Ollama, and the one model the Mac held (`nomic-embed-text`) is on x870e with the same digest.

## Supersedes / Superseded by

Amends [ADR 0003](0003-fleet-platform-nodes-iac-and-scale-out.md) for the edge: its `node-link` container (phase 2), its Mac-side placement of Postgres and Redis, and its plan to reach x870e's engine and run OpenTofu over `ssh://x870e` are replaced by decisions 1 to 3; its phase 9 prerequisite, backups before durable data leaves the Mac, is kept by decision 8. ADR 0003 stays accepted for everything else.
