# Platform — local first, placed across nodes, portable to any cluster

> How the fleet's development platform spreads its workloads across the Mac and the X870E workload node, which layer owns what, and how the same definitions scale out to any cloud or on-premise cluster.

The decision record is [ADR 0003](adr/0003-fleet-platform-nodes-iac-and-scale-out.md). It was written for forge, an i7-3820 box, and it made placement data. On 2026-11-28 the X870E desktop took forge's place as the workload node, named `x870e`: a change to that data, so the ADR stands as written and forge is no longer a node. The work is epic #594 on the [Fleet project](https://github.com/users/bamr87/projects/14), and roadmap `FF-0035`; both still say forge. What else the X870E is planned to do, local models and Claude Code sessions, is proposed in [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md). The legacy whole-hub path that still targets forge is [FORGE-HOST.md](FORGE-HOST.md). Where a repo's own deliverable runs when it is not on a node (GitHub Pages, Azure, AWS, Google Cloud) is a separate model: [CLOUDS.md](CLOUDS.md).

## The model in one paragraph

The **Mac is the edge**: the editor, Claude Code, the browser, the working tree, and every service that bind-mounts it. **x870e is the workload node**: the X870E desktop, with 16 cores and 32 threads, 64 GB and a 2 TB SSD for bashOS, which carries the planes and the batch work the Mac's 7.7 GiB Docker VM cannot afford. It also boots SteamOS from another disk, so it is the node only while it runs bashOS. Where each service runs is **data**, in `_data/fleet.yml` `nodes:`. One implementation, `tools/fleetcore/nodes.py`, resolves it against `docker-compose.yml` and refuses a placement that would break something. **The link** keeps every address the same, wherever the service runs: one SSH connection with a forward per port, so `127.0.0.1:9200` on the Mac and `elasticsearch:9200` on the `fleet` network still answer. **OpenTofu** owns what must outlive a container, a node's network and its data volumes. **Ansible** bootstraps a node and runs every ordered deploy step on it; **Salt** then holds its configuration steady and reports its events. **Compose** owns the containers. Nothing moves while a node is `enabled: false`, and flipping that flag is the deploy step.

```text
                         _data/fleet.yml  nodes:  (placement, nodes, link, infra)
                                       │
                     tools/fleetcore/nodes.py  ── resolve · validate · plan · gen
                    ┌──────────────────┴───────────────────┐
                    ▼                                      ▼
   ┌──────── Mac · EDGE (compose) ────────┐   ┌──────── x870e · WORKLOAD (compose) ───────┐
   │ editor · Claude Code · browser        │   │ elasticsearch · logstash · kibana         │
   │ devenv · console · tui · mcp          │   │ grafana · prometheus · otel-collector     │
   │ db · redis · wiki (until phase 9)     │   │ phoenix · qdrant · mkdocs                 │
   │ filebeat (agent)                      │   │ filebeat (agent)                          │
   │ node-link ════ SSH, forwarding-only ══╪═══╪══▶ 127.0.0.1:<port> on x870e              │
   │   127.0.0.1:9200 … · aliases on fleet │   │ network + volumes ◀── OpenTofu (infra/)   │
   └───────────────────────────────────────┘   │ host OS ◀── bashOS on Amrchy (its ISO)    │
                                               └───────────────────────────────────────────┘
          scale out (phase 10):  the same compose ──▶ generated manifests ──▶ k3s / any cluster
```

## Who owns what

| Layer | Owner | Where | Changes by |
| --- | --- | --- | --- |
| Host bootstrap and deploy steps | Ansible | phase 1 (playbooks); inventory from `tools/dash node gen` | `ansible-playbook --check --diff` (the plan), then the approved run |
| Host steady state and events | Salt | phase 5 (master on x870e, a minion per workload node) | `state.apply test=True` (the preview), then highstate on a schedule behind a § 17 switch |
| x870e's operating system and interactive layer | bashOS, on Amrchy | `projects/bashos/os/` | the bashOS ISO, installed by the maintainer ([bashOS docs/OS.md](../projects/bashos/docs/OS.md#the-x870e-step-by-step)); `bashos os update` after that |
| Infrastructure | OpenTofu | [`infra/`](../infra/README.md) | `tools/dash infra plan` → `apply --yes` |
| Placement | `nodes:` in `_data/fleet.yml` | [`tools/fleetcore/nodes.py`](../tools/fleetcore/nodes.py) | a reviewed PR; `enabled: true` is the deploy step |
| Containers | Compose | `docker-compose.yml` and the overlays in `.fleet/nodes/` | `dash up` on the edge; `docker compose` on the node, from its own checkout |
| Images | buildx and GHCR | phase 6 | — |
| Scale-out | Kubernetes, manifests generated from compose | phase 10 | — |

## Nodes and placement

Placement as committed. While x870e is disabled every row runs on the Mac. `tools/dash node plan --assume-enabled` prints the move.

**What actually runs, since 2026-12-01.** The Mac runs no standing containers: the core's were stopped by hand, the console runs natively, and a hand-written SSH link carries its ports to x870e, which runs the whole core under rootless podman on SteamOS. Since 2026-12-29 the Mac's Docker is for the frontends: the workspace container (`tools/dash up -- devenv`), it-journey and gitorio. Every backend stack runs on x870e, `tools/dash dev up <project> --node x870e`, and the Mac's VM sleeps between uses. The committed placement above has not caught up. [ADR 0023](adr/0023-edge-only-mac.md) (accepted) turns that state into the model: a native edge that launches repos, every store on x870e, a generated and restricted link, a buffering edge agent, and a one-time backfill of the Mac's monitoring history.

| Service | Placed on | Why |
| --- | --- | --- |
| `elasticsearch`, `logstash`, `kibana`, `grafana`, `prometheus`, `otel-collector`, `phoenix`, `qdrant` | x870e | the planes: about 3.2 GiB and about 4 cores on the Mac at the 2026-11-02 measurement, and they call only each other |
| `mkdocs` | x870e | reads `projects/README` from x870e's own checkout |
| `filebeat` | `every` | a node agent: it reads the Docker socket of the host it runs on, so each node ships its own containers |
| `devenv`, `console`, `tui`, `mcp`, `mcp-tunnel` | Mac | edge-bound: they bind-mount the working tree or `~/.claude` and `~/.ssh` |
| `db`, `redis`, `wiki`, `pgadmin` | Mac | durable data: they move in phase 9, once x870e has an off-box backup and a restore drill |

The resolver refuses four things, so they fail in review rather than at runtime:

1. **An edge-bound service off the edge.** A bind of `.` or of a host path outside the repo pins a service to the Mac. A bind of the Docker socket makes it a node agent instead.
2. **A call back to the edge.** A workload service may only depend on services on its own node. Dependencies are read from `depends_on`, from `name:port` in the environment and command, and from the repo config files the service mounts. The Mac sleeps and travels; the workload node must not need it.
3. **Durable data without a backup.** A service that mounts a volume in `nodes.durable_volumes` may only be placed on a node whose `backup:` names an off-box target.
4. **A link port collision.** A forwarded port must not be one the edge already publishes.

## Operate — the short card

```bash
tools/dash node status                    # reachability, capacity, and drift between placement and what runs
tools/dash node plan [--assume-enabled]   # what runs where, what would move, the link's ports, what OpenTofu holds
tools/dash node gen [--assume-enabled]    # write .fleet/nodes/: <node>.yml, <node>.tfvars.json, inventory.yml (gitignored)
tools/dash node key                       # the forwarding-only authorized_keys line for the link key
tools/dash node run x870e -- up           # any dash command in the node's own checkout, over SSH
tools/dash dev up law-ai --node x870e     # one project's stack there (DASH_DEV_NODE sets the default)
tools/dash dev logs law-ai --node x870e   # follow it, holding its ports on this loopback until you stop
tools/dash infra plan x870e               # OpenTofu: the network and volumes x870e needs, saved as a plan
tools/dash infra apply x870e --yes        # apply that plan (deploy step, § 10.5)
```

`status`, `plan` and `key` only read. `plan` lists the running containers on every node's Docker endpoint, a node that is off included, so it dials `ssh://x870e`; `plan --offline` skips that read. `gen` writes only `.fleet/nodes/`. Of the `dash node` verbs only `run` can start, stop or delete a container, and only by running the `dash` command you typed on the node you named ([`tools/fleetcore/noderun.py`](../tools/fleetcore/noderun.py)); the others change nothing on a node. `run` uses your own SSH key, forwards nothing but the stack's allocated ports, leaves out a port this machine already holds, and passes no environment except `DEBUGPY_ENABLE`. The node's checkout is what runs: push and pull there first.

## Surfaces

Every surface reads one document, `status_doc()` in `tools/fleetcore/nodes.py` (schema `fleet-nodes/v1`). For each node it carries the role, the on/off state, the reachability, the capacity and the hub services placed on it and running on it. It also carries the placement rows, the drift between placement and what runs, and the model's problems. A test holds the surfaces' keys equal.

| Surface | Where | What it shows |
| --- | --- | --- |
| CLI | `tools/dash node status [--json]` | the document, or one line per node and the drift |
| Console | `GET /api/nodes`, the **Nodes** page (Fleet → Nodes) | a card per node, the drift and the placement table, plus a placement-drift line on the **Overview** |
| MCP | `fleet_nodes` | the console's `/api/nodes`; with no console running, the same function in the MCP process |
| TUI | the **Docker** tab's Node column | the node each Docker host is, from the model; it probes nothing |

How the document is read:

- **A node that is off is never probed.** A node with `enabled: false` shows as `off`: no `ssh`, no `docker -H`. Only `tools/dash node status --assume-enabled` asks for that probe.
- **A node that does not answer is `unknown`.** It is `unknown` within the probe's time limit, never an error, and no probe follows the failed one. The console probes with a 5 s limit and shares one answer between polls for 15 s.
- **Capacity is measured where it can be.** On a workload node it comes from the SSH probe: CPUs, free memory and free disk. On the edge it comes from `docker info`: the Docker engine's CPUs and memory, which on the Mac is the Docker VM's ceiling. What `fleet.yml` declares is shown beside it.
- **Drift covers the nodes that were read.** A hub service counts as drift when it runs somewhere other than where it is placed. `drift_read` names the nodes whose containers were listed. When it names none, `drift` is `null` and every surface says drift is **not read**, never a zero. That is the default compose console's case: it has no Docker socket, so it reaches the edge but cannot list its containers.
- **The published page probes nothing.** The Pages build shows the committed model: every node as `off` or `not probed`, the declared capacity and the placement. It says that a console reads the rest.

## The link

The edge reaches every service placed elsewhere through **one SSH connection** that carries a local forward per published port. In phase 2 it becomes the `node-link` service on the `fleet` network, holding the moved services' names as network aliases and publishing their ports on the Mac's loopback. Consumers keep their addresses: the console's `ES_URL=http://elasticsearch:9200`, Claude Code's OTel export to `127.0.0.1:4318`, Kibana and Grafana in the browser. On x870e the placed services bind **loopback only**, so the link is the only way in, and nothing new appears on the LAN. That is what keeps Elasticsearch's `xpack.security.enabled: false` defensible, exactly as on the Mac today.

The key can do nothing but forward. `tools/dash node key` prints its line for x870e's `~/.ssh/authorized_keys`: `restrict` (no shell, pty, agent or X11), `port-forwarding` back on, `command="/bin/false"`, and one `permitopen="127.0.0.1:<port>"` per forwarded port. It refuses to print a line with no ports, because `port-forwarding` without `permitopen` would forward anywhere. Reinstall the line whenever placement changes the ports.

## Infrastructure as code (OpenTofu)

`infra/node` creates, on the node's Docker engine over `ssh://x870e`, the `fleet` network and one named volume per volume its placed services mount. Durable volumes carry `prevent_destroy`, so a plan that would delete one fails. The node's overlay (`.fleet/nodes/x870e.yml`) takes all of them as `external`, so compose can never delete them. Inputs are generated, state lives in `~/.local/state/bamr87-infra`, and CI (`infra.yml`) validates without ever reaching a node. Details, and how to adopt resources a node already holds: [infra/README.md](../infra/README.md).

[OpenTofu](https://opentofu.org) was chosen over Terraform because Terraform has been BUSL since 1.6 (August 2023) and is no longer open source. OpenTofu is the MPL-2.0 fork, runs the same HCL and providers, and adds client-side state encryption for when state ever holds a secret. The same tool provisions clusters in phase 10: k3s on-premise, a managed service in any cloud.

## Configuration management — Ansible and Salt

Ansible and Salt have different jobs, and **every managed resource has exactly one owner**, so they never take turns rewriting the same file.

**Ansible, day 0 and day 1.** It is agentless and pushes over SSH through the same `x870e` alias, so SSH stays the only API. A playbook bootstraps a node:

- packages, the Docker engine, users and SSH hardening;
- `vm.max_map_count=262144` for Elasticsearch, and the firewall;
- the forwarding-only link key line from `tools/dash node key`;
- the hub's git checkout, at the node's `checkout:` in `_data/fleet.yml` (`~/bamr87` on x870e);
- the off-box backup;
- bashOS's installer, as one task (on x870e bashOS is the operating system already, installed from its ISO, so this is a re-run that changes nothing);
- the Salt minion, installed and enrolled.

Ansible also runs every ordered deploy step. `--check --diff` is the plan; the run without `--check` is the approved apply. Its inventory is `.fleet/nodes/inventory.yml`, generated from `nodes:` by `tools/dash node gen`. It lists the workload nodes only, never the Mac.

**Salt, day 2.** A master on x870e and a minion on each workload node. Highstate holds the baseline, with `state.apply test=True` as the preview:

- sysctl, the firewall rules and the Docker daemon's log rotation;
- the node agents.

Beacons watch disk use, services and OOM kills. The reactor answers them, and the event bus ships into ELK next to the container logs, so the console sees a node's configuration events and its containers' output in one place. The scheduled highstate is a loop, so it has a central kill switch (§ 17).

**Where the line falls.** Ansible never re-manages a path a Salt state declares; the Salt phase adds a check for overlap. Neither creates the Docker networks or volumes that OpenTofu owns. Nothing manages the Mac until the maintainer opts it in (§ 10.5).

## Logs — capture, stream, analyse

**Today**, Filebeat autodiscovers the containers labelled `com.bamr87.fleet.*`. Logstash drops verbatim copies, maps to ECS and redacts. Elasticsearch keeps three datasets with retention managed by ILM. Kibana searches them, Grafana trends them, and the console embeds both ([OBSERVABILITY.md](OBSERVABILITY.md)).

**Phase 3** moves the planes to x870e. Filebeat runs as a node agent on each node and ships to the one Logstash, so logs from both machines land in one place, and Elasticsearch can take a larger heap and longer retention than the Mac allowed.

**Phase 4** builds the analysis on top:

- **A live tail in the console.** An SSE stream like `/api/live/stream` follows Elasticsearch: central across nodes, already redacted, filterable by `fleet.repo`, `service.name` and `log.level`. The fallback, for a container that is not shipped, is a raw `docker logs -f` through `fleetcore.host` on the container's own node, redacted with the same `observability.logs.redact` list, capped in lines per second and closed after a time limit.
- **Error signatures.** A fingerprint of the normalised message, so "new since yesterday" and "top five errors per repo" are aggregations rather than reading.
- **Docker events.** A dataset of die, OOM and restart events with exit codes, so an exit 137 is recorded rather than inferred.
- **Per-container CPU and memory.** The OTel collector's `docker_stats` receiver, run as an agent per node, feeds Prometheus and Grafana. It is also how the offload is measured.
- **Deep links and an agent tool.** Kibana Discover links pre-filtered on `trace.id`, `fleet.repo` and `service.name`. A read-only `logs_query` MCP tool, capped and redacted, never sends anything outward (§ 13.8).

## Images, MCP and Kubernetes — the direction

- **Images (phase 6).**
  - One buildx builder with a native node per platform, the Mac for arm64 and x870e for amd64, so no QEMU emulation.
  - A `docker-bake.hcl` build graph.
  - GHCR as the registry of record, deployed by digest, with a pull-through cache on x870e.
  - SBOM and provenance on every build, Trivy and Docker Scout scans, and cosign signatures. These are the mechanics behind #590 and #591.
- **MCP (phase 7).**
  - The Docker MCP Gateway runs as a container on each node, isolating every server in its own container, with tool allowlists and secrets read from a file.
  - Playwright's Chromium and other heavy servers run on x870e.
  - The fleet MCP server ships as an image, and `.mcp.json` reaches the gateway through the link.
- **Kubernetes (phase 10).**
  - Compose stays the one definition; manifests are generated from it (Compose Bridge or Kompose, settled by a spike).
  - They are validated with kubeconform, smoke-deployed to kind or k3d in CI, and piloted on k3s on x870e.
  - OpenTofu provisions clusters, and GitOps (Flux or Argo CD) delivers images by digest.
  - A node gains `runtime: kubernetes`, the same placement map targets it, and `every` becomes a DaemonSet.

## When something is down

| Situation | What happens | What to do |
| --- | --- | --- |
| x870e off, asleep, or booted into SteamOS | The link is down, the planes do not answer, and the console shows them as not running. Agents buffer (phase 4). | `tools/dash node status`; start it, or pick bashOS in its boot menu (F8). No Wake-on-LAN address is recorded for it. Editing is unaffected |
| The Mac is off the LAN | The SSH link cannot connect until the overlay-network decision (phase 2) | Work without the planes, or start a local copy by hand. Its data is separate |
| A placement edit changes the forwarded ports | The link key no longer permits the new port | Reinstall the line from `tools/dash node key` |
| `dash infra apply` refuses | No saved plan, or the inputs changed since it was made | `tools/dash infra plan x870e`, read it, apply again |
| `dash host rebuild` refuses | It is the legacy path and still targets forge, where it would delete every container and volume | Use `dash node` / `dash infra`; `--wipe-all` only on purpose |

## Security

- **SSH is the only API to a workload node.** The OpenTofu provider refuses a TCP Docker socket.
- **Placed services bind x870e's loopback.** The link key is limited to forwarding the placed ports.
- **CI holds no key to any node.** It validates the HCL and never plans or applies.
- **Secrets stay where they are.** Their values live in `.env` on each node (mode 0600) and in GitHub secrets, never in `_data/` or in OpenTofu state. State encryption is available if that ever changes.
- **The Salt master listens on x870e's loopback or the overlay network, never the internet.** Exposed masters were exploited at scale in 2020 (CVE-2020-11651/11652). Minion keys are accepted by hand, never automatically, and Salt is patched promptly. Configuration secrets go in Salt pillar or Ansible Vault, never in `_data/`.
- **Every step that changes a machine is a deploy** (§ 10.5, § 13.6): `enabled: true`, `infra apply --yes`, a playbook run without `--check`, a highstate outside `test=True`, and installing the link key. None runs unattended until its phase adds a kill switch.

## Files

| File | Role |
| --- | --- |
| `_data/fleet.yml` `nodes:` | The model: nodes, placement, durable volumes, the link and infrastructure settings |
| `tools/fleetcore/nodes.py` | Resolve, validate, plan, generate; `dash node` and `dash infra` |
| `tools/fleetcore/nodes.py` `status_doc()` | The one status document behind `dash node status --json`, `GET /api/nodes`, the Nodes page and MCP `fleet_nodes` |
| `tools/fleetcore/noderun.py` | `dash node run` and `dash dev … --node`: a `dash` command in a node's checkout, with a followed stack's ports on this loopback |
| `tools/test_fleetcore_nodes.py`, `tools/test_fleetcore_noderun.py` | Fixture tests, the committed model included |
| `infra/node/*.tf` | OpenTofu: a node's network and volumes |
| `.github/workflows/infra.yml` | `fmt` and `validate` for every root module |
| `.fleet/nodes/` | Generated overlays, OpenTofu inputs and the Ansible inventory (gitignored) |
| `compose/x870e.yml` | The hand-written half of x870e's overlay: the node's Prometheus scrape jobs and its node-exporter with the GPU collectors ([OBSERVABILITY.md](OBSERVABILITY.md#a-nodes-metrics--one-prometheus-one-grafana)); the generated half above carries placement |
| [ADR 0003](adr/0003-fleet-platform-nodes-iac-and-scale-out.md) | The decision, the prior art and the phases |
