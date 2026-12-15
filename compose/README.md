# compose/ — the hub's half of the fleet dev stack

Launch and debug **any submodule from the hub**, with its real database, cache and queue, on a port nobody else claims — without a commit in that submodule's own repo.

```bash
tools/dash dev list            # every project and how it is hosted
tools/dash dev up law-ai       # one project's whole stack
tools/dash dev up law-ai --debug
tools/dash dev up --all
tools/dash dev ps --all
```

Full guide: **[`docs/FLEET-COMPOSE.md`](../docs/FLEET-COMPOSE.md)**.

## What is here

| Path | What it is |
| --- | --- |
| `fleet.env` | **Generated** from [`_data/ports.yml`](../_data/ports.yml): one namespaced variable per allocation, passed to each project as `--env-file` by `tools/fleet-dev.sh`. |
| `overrides/*.yml` | **Generated** from [`_data/ports.yml`](../_data/ports.yml) by `tools/fleet-compose.py sync`. One per compose-hosted project. Never hand-edit — drift check (m) fails on divergence. |
| `forge.yml` | Overlay that retargets the hub stack at the `forge` LAN Docker host (`dash host rebuild`). |
| `x870e.yml` | Hand-written node overlay for a checkout that runs the stack on XE: Prometheus reads `tools/observability/prometheus/nodes/x870e/` and a node-exporter with the GPU collectors joins the metrics profile. Layered by the node's own `docker compose -f docker-compose.yml -f compose/x870e.yml …`, never by `dash up` ([docs/OBSERVABILITY.md](../docs/OBSERVABILITY.md#a-nodes-metrics--one-prometheus-one-grafana)). |

The hub's half is the root `docker-compose.yml` itself (the core); until 2026-12-03 a second copy, `fleet-hub`, was assembled here from `fleet.yml`, `shared.yml`, `overrides/hub.yml` and `initdb/`. The shared services are now the core's, attached to `fleet-net` by `tools/fleet-dev.sh`, and the per-project databases are `tools/fleet/db-init/`.

## The two things worth knowing

**Each submodule is its own compose project, not one merged file.** Compose `include:` collapses everything into a single namespace, and the fleet's service names collide hard — `jekyll` is claimed by 5 repos, `redis` by 4, and `worker`/`frontend`/`web` by 3 each. They reach the hub's shared services over the external `fleet-net` instead, which only the services that use one join.

**An override may only change where a service is published, never what it is.** `docker compose -f base.yml -f override.yml` resolves relative paths against the *first* file's directory, so a submodule's `build.context: ./backend` keeps working while the hub owns its `ports`, `container_name` and `networks` (and the `depends_on`/`env_file` edges those force).

Every override file shrinks to nothing as its repo adopts the parameterized port form upstream (UPS-REPO-34/35) — at which point it is deleted.
