# FLEET-COMPOSE — launching and debugging any submodule from the hub

> Launching and debugging any submodule from the hub with its real services, on a port nobody else claims, without a commit in the submodule.

> One command brings up any project (or all of them) with its real database,
> cache and queue, on a port nobody else claims, reaching the hub's shared
> services over one narrow network — without a commit in the submodule's own repo.

```bash
tools/dash dev list                     # every project and how it is hosted
tools/dash up                           # the hub's core (devenv, console, db, redis) — `dash dev up hub` is the same
tools/dash dev up law-ai                # one project, its whole stack
tools/dash dev up law-ai --debug        # ...with the repo's own debugpy layer
tools/dash dev up law-ai --node x870e   # ...on that node, in its checkout; `dev logs … --node` holds its ports here (PLATFORM.md)
tools/dash dev up zer0-cms --profile imagegen   # ...plus a compose profile the project keeps opt-in
tools/dash dev up law-ai --wait 600     # ...waiting up to 600s for it to answer (default 300)
tools/dash dev up law-ai --no-wait      # ...returning once the containers exist
tools/dash dev up --all                 # the core and every checked-out project (capped; --force past it)
tools/dash dev up --group ai            # a collection: _data/fleet.yml containers.groups (a member not checked out is skipped)
tools/dash dev groups                   # the collections and their projects
tools/dash dev ps --all                 # what is running, with URLs
tools/dash dev ports                    # the allocation table
tools/dash dev down --all               # every project, then the core
```

`tools/dash up` and `tools/dash dev` are one launcher, `tools/fleet-dev.sh` ([CONTAINERS.md](CONTAINERS.md#one-launcher-2026-12-03)): `dash up <p>` is `dash dev up hub <p>`.

In VS Code: the **0-fleet** launch group wraps all of the above, and **7-projects** has real `debugpy` attach configurations ([.vscode/README.md](../.vscode/README.md)).

**`up` waits until the project answers.** `docker compose up -d` returns when the containers exist, not when they serve, so on 2026-12-03 `dash dev up it-journey` exited 0 and printed its URL while Jekyll was failing inside. Now `up` starts every named project first, then runs `tools/fleet_smoke.py wait` on each against one shared deadline, `--wait` seconds (default 300, or `FLEET_UP_WAIT`): every allocated service in `_data/ports.yml` that this start selected (not the `exclude:`d ones, not those a person starts inside devenv, not one behind a profile nobody activated, whose old stopped container is not this start failing, and, after `up law-ai -- backend`, only `backend` and what it depends on) must answer on its port, over HTTP for the web bands and TCP for the rest, with its healthcheck no longer `starting`. A container that exits and stays down fails within seconds with its last log lines, one that restarts again 30 seconds or more after its first restart fails the same way (however long it ran in between; Podman shows no `restarting` state, so the restart count is read too), and one still silent at the deadline fails with the `logs` command to read; any of these makes `up` exit 1. `--debug` skips the wait unless `--wait` is given, because a debug stack such as fredgar-ai's (`debugpy --wait-for-client`) serves only after the debugger attaches, which VS Code does after `up` returns. Before each `up`, the project's networks get outside DNS where rootless Podman needs it ([CONTAINERS.md](CONTAINERS.md#podman)).

---

## The problem this solves

The fleet is ~40 independent repos, 27 of which ship a compose file. Every one of them obeyed the old UPS-REPO-30, which mandated a single port map for every repo (4000 Jekyll, 5000 app, 5173 HMR, 8000 API, 5432 Postgres, 6379 Redis). The result was total conformance and total gridlock:

| Port | Repos publishing it |
| --- | --- |
| 5432 | 6 |
| 3000 | 6 |
| 8000, 8080 | 5 each |
| 6379, 4000, 5173, 5678 | 4 each |
| 6006 / 4317 | 3 — three separate Phoenix trace stores |

Plus a hard one: the hub and `projects/README` both set `container_name: bamr87-wiki`. Container names are global to the Docker daemon, so whichever started second failed outright.

Meanwhile `.vscode/launch.json` routed all ~50 configurations through the single `devenv` container. `devenv` carries toolchains, not dependencies, so `🐍 Django: law-ai runserver` started Django in a container where the hostnames its settings resolve — `postgres`, `neo4j`, `redis` — do not exist.

## Why this is NOT one compose file

The obvious design is `include:` in one `compose/fleet.yml`. It fails, and the reason is worth writing down so nobody re-attempts it:

**`include:` merges every included file into a single project namespace, and the fleet's service names collide.**

```
jekyll     x5  barodybroject, it-journey, zer0-mistakes, bashconsultants, zer0-pages-remote
redis      x4  law-ai, djangoerp, fredgar-ai, aieo
worker     x3  law-ai, djangoerp, fredgar-ai
frontend   x3  law-ai, fredgar-ai, ai-seed
web        x3  djangoerp, fredgar-ai, zer0-image-generator
postgres   x2  law-ai, aieo
db         x2  djangoerp, fredgar-ai
```

Merging would silently fuse law-ai's frontend with ai-seed's. So each submodule runs as **its own compose project** (`-p <name>`), and they reach the hub's shared services over the external network `fleet-net`, which carries only those services and the project services that use one ([CONTAINERS.md](CONTAINERS.md#two-networks-each-with-one-job) says why it must stay narrow). That is the standard multi-repo pattern: per-project namespacing, `down` on one leaves the rest alone, containers auto-named `<project>-<service>-1`, and it scales past 40 repos. `tools/fleet-dev.sh` is the single command that drives them all — that is the "one structure", not one file.

## How the hub overrides a repo it cannot commit to

Submodules are separate repos. The hub fixes their ports anyway, using the fact that `docker compose -f base.yml -f override.yml` **resolves relative paths against the FIRST file's directory**:

```
docker compose -p law-ai \
  -f projects/law-ai/docker-compose.yml \   # submodule: authoritative for WHAT it builds
  -f compose/overrides/law-ai.yml           # hub: authoritative for WHERE it is published
```

`build.context: ./backend` still resolves to `projects/law-ai/backend`. The override only ever touches publication concerns, using the `!override` tag to *replace* a list rather than append to it:

```yaml
services:
  backend:
    ports: !override
      - "127.0.0.1:${LAW_AI_API_PORT:-8110}:8000"
      - "127.0.0.1:${LAW_AI_DEBUG_PORT:-5713}:5678"
    networks:
      - fleet-net        # additive: the project keeps its own networks
```

The submodule's file is never modified and still runs standalone. Additive needs a list to add to: a service that names no networks sits on the implicit `default`, so its override lists `default` beside `fleet-net`, or the override would replace it (law-ai's backend lost `postgres` that way in a stress run on 2026-12-03). A service that needs a shared service gets its block even when nothing else about it changes.

## The registry

[`_data/ports.yml`](../_data/ports.yml) is the single source of truth — the same role `projects.yml` plays for repos. It defines **bands** (4010–4039 Jekyll, 5020–5199 frontends, 8100–8149 APIs, 5700–5749 debuggers, 35730–35759 livereload, 5430–5469 per-project databases, 6380–6399 per-project caches, and the **workspace** block for `host: devenv` projects: 4040–4069 Jekyll, 35760–35789 their livereload, 5000–5019 Vite, which is `_data/fleet.yml` `containers.ports.workspace*` and what devenv publishes), the **shared** services, and every project's allocation. A devenv-hosted project also carries `start:`, the command its `.vscode/launch.json` entry runs, and the app portal offers its workspace port as its local address (`tools/dash apps`).

```bash
tools/fleet-compose.py show            # the table
tools/fleet-compose.py check --audit   # gate + what is still hardcoded upstream
tools/fleet-compose.py sync            # regenerate compose/fleet.env + overrides
```

`sync` writes `compose/fleet.env` (committed; `fleet-dev.sh` passes it to each project as `--env-file`) and `compose/overrides/*.yml`. Until 2026-12-03 it also wrote `compose/fleet.yml` and `compose/overrides/hub.yml` for a second copy of the hub, `fleet-hub`; the hub is now the core itself. **Drift check (m)** fails the build if the allocation has a collision, is out of band, puts a devenv-hosted project off the workspace bands or anything else on them, has two bands that overlap, or the generated files have drifted from it.

Variables are namespaced (`DJANGOERP_DB_PORT`, not `POSTGRES_PORT`) because the submodules' own names collide: djangoerp and barodybroject both read `POSTGRES_PORT`; zer0-cms and zer0-image-generator both read `PORT`.

### Profiles

A project's `profiles:` in the registry are the compose profiles `dash dev` activates for it on every command. zer0-cms needs one to start at all: each of its services is behind a profile, so a bare `up` selected nothing and answered "no service selected". Its entry activates `content` (the database, Redis, the API and its workers) and leaves `imagegen`, which builds a second image, opt-in: `tools/dash dev up zer0-cms --profile imagegen`. `--profile` can be given more than once and is passed to compose as the global flag it is, ahead of the subcommand, so `up`, `ps`, `logs` and `down` all see the same services. The smoke test reads the same key: a service behind an activated profile is expected, and one behind any other profile is optional. `tools/test_fleet_dev.py` fails when a compose-hosted project would start nothing.

## What is actually shared

| Service | Shared by default | Why |
| --- | --- | --- |
| **Phoenix** (`fleet-phoenix`) | **Yes** | A trace sink with no schema coupling, and the hub already designates one Phoenix as the local stack's trace store that `dash lake export` feeds. law-ai and bashos each ran a third copy on the same 6006/4317. Their own is profiled out and the shared one carries the network alias `phoenix`, so their `PHOENIX_COLLECTOR_ENDPOINT=http://phoenix:6006` keeps working untouched. It is the core's: every `up` attaches it to `fleet-net` under `phoenix` and `fleet-phoenix`. Until 2026-11-17 nothing attached it, and a project started beside the core resolved no `phoenix` host and ran without traces. Recreating the core's Phoenix drops the attachment; the next `up` restores it. |
| **Postgres** (`fleet-db`) | No — a project opts in by pointing its connection at `fleet-db` | The core's own `db`, attached to `fleet-net` as `fleet-db` (never as `db`, which keeps meaning a project's own) and holding a database per `database: true` project. One server, one database per app is correct for plain-Postgres consumers, but it changes the behaviour of a working stack, and two consumers cannot join at all: aieo runs `timescale/timescaledb`, and law-ai pins its major version with a documented dump/restore step. Those keep their own, on a deconflicted port. Until 2026-12-03 this was a second server behind a `shared-db` profile of `fleet-hub`, on 5439. |
| **Redis** (`fleet-redis`) | No — opt in by pointing at `fleet-redis` | The core's own `redis`, attached like `fleet-db`. Safe in principle (a logical DB index per app); default-off until each consumer is moved deliberately. |

Profiling a service out forces two edits the generator makes automatically: any `depends_on` pointing at it must drop that edge (Compose rejects the whole project otherwise), and a missing `env_file` must become `required: false`.

## On the Mac edge

The Mac is an edge ([ADR 0023](adr/0023-edge-only-mac.md)): it runs none of the fleet's standing services. The core that `tools/dash up` starts (devenv, Postgres, Redis, the planes) runs on x870e, and the console runs natively. `dash dev` needs none of it, because every compose-hosted project brings its own database, cache and queue. So `tools/dash dev up <project…>` or `--group <name>` starts the stack in the Mac's Docker Desktop on its allocated ports, and those never collide with the link's forwards (5432, 6379, 9200 and the rest are x870e's). On 2026-12-02 gitorio answered 4 s after `up`; zer0-CMS and gitorio together (10 containers) answered within 21 s and used 3.3 GB of the VM. Neither the console nor the link was disturbed.

`tools/dash dev down` stops a stack. Once nothing runs, Docker Desktop's Resource Saver shuts its VM down (on 2026-12-02, six minutes after the last container stopped, from 1.4 GB to nothing), so the engine costs memory only while a repo is up. The container lists and the Nodes page do not wake it: when `docker` points at Docker Desktop, `fleetcore.host` asks `docker desktop status` first and runs neither `docker ps` nor `docker info` against an engine that is asleep. Two other callers still ask the engine and can start the VM: the console's check of which operations can run (`docker ps` behind `/api/ops`, at most once a minute) and the weekly routine (`docker ps`, `docker info`). A stack too heavy to sit beside the console (law-ai brings Neo4j and an Ollama of its own) is what x870e is for.

## Debugging

`--debug` layers the repo's **own** `docker-compose.debug.yml` — the file that actually starts `debugpy` and bind-mounts the source. Without it an attach config connects to nothing.

| Project | Attach port | Container port | Needs |
| --- | --- | --- | --- |
| djangoerp `web` / `worker` | 5710 / 5711 | 5678 | `DEBUGPY_ENABLE=1` (its main compose is already debug-capable; it ships no debug file) |
| law-ai `backend` / `worker` | 5713 / 5714 | 5678 / **5679** | `--debug` |
| fredgar-ai `web` | 5712 | 5678 | `--debug` |

barodybroject deliberately has **no** attach target: its `web-prod` runs no debugpy and bind-mounts no source. The 5678 in that repo belongs to its `.devcontainer` stack, which the hub does not drive.

## Adding a project

1. Add a `projects:` entry to `_data/ports.yml` (`host: compose` or `devenv`), picking ports inside the right bands. A `devenv` project takes a workspace band, a port `docker-compose.yml`'s devenv service publishes, and a `start:` equal to its `.vscode/launch.json` entry's command (`tools/test_vscode_launch.py` holds both).
2. `tools/fleet-compose.py sync`
3. Commit the registry **and** the generated files. Drift check (m) gates both.

## Known gaps

- **Submodule services that still hardcode a published port or set a
`container_name`** (converge via `fanout.yml` (kit `docker`)). The hub override neutralizes that inside the fleet stack, but two repos run *standalone* still collide. `tools/fleet-compose.py check --audit` lists them; UPS-REPO-34/35 are the requirements, and a fan-out (same machinery as `fanout.yml` (kit `standardize`)) is the fix. Every override file shrinks to nothing as its repo adopts the parameterized form upstream.
- **`projects/README` duplicates the hub's Wiki.js stack**, including the
`bamr87-wiki` container name and ports 3000/5050. It is excluded from the fleet stack rather than deconflicted, because the hub's copy supersedes it.
- **No shared Phoenix on the Mac edge.** law-ai's and bashos's own Phoenix is profiled out in favour of the shared one, and on the edge the shared one is x870e's, which `fleet-net` cannot reach, so a stack launched on the Mac runs without traces. A relay on `fleet-net` to the link's 6006 and 4317 would close the gap.
- **Base images / version drift is solved differently than first planned.** Instead of
hub-published GHCR base images (a runtime dependency on a private registry, for layer sharing only), versions come from one registry and a fan-out converges every repo — see [DOCKER.md](DOCKER.md).

## See also

- [`_data/ports.yml`](../_data/ports.yml) — the allocation
- [`compose/SCHEMA.md`](../compose/SCHEMA.md) — what lives in `compose/`
- [`docs/specs/REPOSITORY.md`](specs/REPOSITORY.md) — UPS-REPO-30/34/35/36
- [`SUBMODULES.md`](SUBMODULES.md) — committing inside a submodule
