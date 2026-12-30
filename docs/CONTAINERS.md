# Containers — how ~24 compose files become one runnable fleet

> How some two dozen compose files run as one fleet: the core, the shared services and the narrow network projects reach them by, the one port map, the generated overrides, and `dash up`.

> **`docs/DEVELOPMENT.md` is how you set a machine up; this is how the fleet runs on it.** One shared plane, many independent projects, one launcher, and a port map nobody maintains by hand.

## The model in one paragraph

The fleet is **not one compose project, and cannot be**. Compose's `include:` does not namespace service names: five submodules define a service called `jekyll`, and compose merges them by name — silently keeping one and discarding the rest, with no error and no warning. Postgres appeared eight times across the fleet, Redis five, Phoenix three, and seventeen host ports were claimed by more than one project. So each repo stays its **own** compose project, and three things make them compose: **one of each backing service** (the core's Postgres, Redis and Phoenix), **a narrow shared network** (`fleet-net`, carrying only those services and the project services that use one), and **one port map** (`_data/ports.yml`, applied by a generated override). `tools/fleet-dev.sh` is the one launcher; `tools/dash up` and `tools/dash dev up` both run it.

```text
   _data/ports.yml  (every allocation)        _data/projects.yml  database: true
            │                                            │
   tools/fleet-compose.py sync                tools/dash gen compose (fleet_compose.py)
            │                                            │
            ▼                                            ▼
   compose/overrides/<project>.yml            tools/fleet/db-init/
   (committed, never in the submodule;        (one database + role per project
    drift check (m) refuses collisions)        on the core's Postgres)
            │
            ▼
   tools/fleet-dev.sh up [hub] <project>…     (tools/dash up = up hub …)
     docker compose -p <project> --env-file compose/fleet.env \
       -f projects/<project>/docker-compose.yml -f compose/overrides/<project>.yml up -d

   ┌──────── network: fleet ────────┐     ┌──────── network: fleet-net ─────────┐
   │ the core, compose project fleet│     │ phoenix   (alias phoenix)           │
   │ devenv console db redis        │────▶│ db        (alias fleet-db)          │
   │ phoenix wiki elk… (profiles)   │     │ redis     (alias fleet-redis)       │
   └────────────────────────────────┘     │ + only the project services that    │
                                          │   use one (law-ai backend, bashos)  │
   each project's own network:            └─────────────────────────────────────┘
   <project>_default — its db, redis, web… under the names it intends
```

## Operate — the short card

The core runs on the x870e node. From the Mac, put `tools/dash node run x870e --` in front of a core command and `--node x870e` on a `dash dev` one ([PLATFORM.md](PLATFORM.md#operate--the-short-card)); `tools/dash up` there refuses to start, because the native console and the link hold the core's ports.

```bash
tools/dash up                          # the shared core: devenv, console, db, redis
tools/dash up -- devenv                # the workspace container alone: what the Mac runs, for the frontends
tools/dash up it-journey law-ai        # …plus those projects
tools/dash up --group jekyll           # …plus a group from _data/fleet.yml
tools/dash up --all [--force]          # …every checked-out project, capped by max_projects
tools/dash up --profile traces         # …and an optional hub service (traces|docs|admin|elk|langchain)
tools/dash up law-ai --no-wait         # don't wait for the services to answer (default: up to 300s)
tools/dash ps                          # what is running fleet-wide, and who is on each network
tools/dash down                        # stop the core
tools/dash down --all [-v]             # stop every project too (the core last); -v also drops volumes, every core profile's included (the databases, Prometheus, Elasticsearch)
tools/dash dev up law-ai               # one project without the core (the same launcher)
tools/fleet-compose.py sync            # regenerate the overrides after a _data/ports.yml change
tools/dash gen compose                 # regenerate the per-project databases after a registry change
```

**The core comes up first when it is named.** `tools/dash up <project>` is `tools/fleet-dev.sh up hub <project>`: the core, then the projects, then a wait until each allocated service answers ([FLEET-COMPOSE.md](FLEET-COMPOSE.md)). `tools/dash dev up <project>` leaves the core out and works without it; the project only loses the shared Phoenix.

## What changed, and why

### One launcher (2026-12-03)

Until 2026-12-03 there were two. `tools/dash up <project>` read a `dev_port` from `_data/projects.yml`, wrote an override into `.fleet/compose/` and joined **every** project service to the core's `fleet` network; `tools/dash dev up <project>` read `_data/ports.yml`, used `compose/overrides/` and joined only the services that needed a shared one to `fleet-net`. Their port maps disagreed (law-ai 8110 against 8010, bashos 8116 against 8028), `dash dev up hub` started a second copy of the core as `fleet-hub`, with its own Postgres and Redis behind a `shared-db` profile, and the first path put a project's `db` and the core's `db` on one network under one name. Now `dash up` runs `fleet-dev.sh`, whose `hub` is the core; `dev_port`, `.fleet/compose/` overrides, `fleet-hub` and its `fleet-db` are gone. The decision, and the alternatives it rejected, is [ADR 0026](adr/0026-one-fleet-launcher.md); it settles the seam [amendment 0018](amendments/0018-editor-front-door.md) left open. A `fleet-hub` stack started before then is not stopped by `dash down`, because `hub` now means the core; `dash up` names it when one is running, and `docker compose -p fleet-hub --profile '*' down` stops it.

### Two networks, each with one job

A service joins every network it is on **under its service name**. One broad shared network therefore re-creates the collisions separate projects exist to avoid: when everything was attached, `redis` resolved to three containers and fredgar-ai's web reached djangoerp's Postgres and failed `password authentication failed for user "fredgar"` against a healthy database. So the core runs on `fleet`, and projects never join it. They reach shared services through `fleet-net`, which carries only the core's Phoenix, Postgres and Redis, attached by `fleet-dev.sh` under `phoenix`, `fleet-db` and `fleet-redis` (never `db` or `redis`, which keep meaning a project's own), and the project services that use one — membership is earned in `tools/fleet-compose.py`: a service joins when it talks to a service the shared tier supersedes or the registry opts it in. Recreating a core container drops its `fleet-net` attachment; the next `up` restores it.

### devenv is a workspace again

It used to publish about thirty host ports in ranges (`4010-4020`, `5174-5177`, `8010-8013`…) so that every submodule's dev server could be run **inside** it by `compose exec`. That made it a second, hand-maintained copy of the fleet's port map, and it could only ever run the projects someone had remembered to reserve a range for.

Each project with its own compose file now runs as its own project on its `_data/ports.yml` allocation. devenv keeps the hub's site preview (`tools/dash serve`) on `:4000` and one **workspace block** for projects with no compose file at all, which can only run by `compose exec`. Those ranges are declared in `containers.ports.workspace*`, mirrored as the workspace bands of `_data/ports.yml`, and kept clear of every other band; drift check (m) holds the two apart, because an overlap is not an error at runtime — the loser simply never binds.

A project graduates out of the workspace block by gaining a compose file and a compose allocation in `_data/ports.yml`.

### One Postgres, one Redis

The core runs them; a project asks for a database by declaring `database: true` in `_data/projects.yml` and gets one, with its own role, named after its directory.

Provisioning is generated into `tools/fleet/db-init/` from the registry alone (never from what is checked out, so CI renders the same file) and mounted at `/docker-entrypoint-initdb.d`, **and** re-applied by `dash up` on every start — because Postgres runs that directory exactly once, on an empty data directory, so a volume created before a project was registered would otherwise never see it. Every statement is guarded, so the second run is a no-op rather than an error.

**Switching a project's own Postgres off is a separate, later step.** Using the hub's means the app's connection string points at `fleet-db`, which is a change inside that project, so until someone makes it the project keeps its own database container, on a port that no longer collides. That ordering is deliberate: de-colliding ports fixes "nothing can run together" immediately and safely; consolidating databases is a migration each project takes when someone has actually repointed it (roadmap `FF-NEW:fleet-shared-backing-services`; [ADR 0034](adr/0034-shared-backing-plane.md), proposed, plans it phase by phase and makes the shared service the default).

### The project name is pinned

`docker-compose.yml` sets `name: ${COMPOSE_PROJECT_NAME:-fleet}`. Without it compose derives the project name from the **directory**, so a git worktree and the main checkout get separate sets of volumes — which is how one Postgres becomes two, with the data in neither. Pinning it means every checkout of this repo drives one fleet. `fleet-dev.sh` starts the core with `--project-directory` and the root `.env`, never `--env-file`: that flag would replace `.env`, whose Podman keys keep devenv and console from crash-looping.

## The port map

`_data/ports.yml` is the only port map: bands per role, every project's allocation per service, the shared services, and debug attach points. `tools/fleet-compose.py sync` reads each project's own compose file and rewrites the **host** side of every published port into `compose/overrides/<project>.yml`, leaving container ports untouched — so nothing about the app's own configuration changes. [FLEET-COMPOSE.md](FLEET-COMPOSE.md#the-registry) has the bands and the rules.

Below `4010` is the hub: `4000` dash, `4001` console, `3000` wiki, `5050` pgAdmin, `5432` Postgres, `6379` Redis, `6006`/`4317` Phoenix, `8001` MkDocs, `9200`/`5601`/`3001` the log plane, and `8120` the LangGraph server (profile `langchain`, ADR 0024; registered in `_data/ports.yml` in the `api` band).

Drift check (m) refuses a duplicate, a port outside its band, a devenv-hosted allocation off the workspace block or a compose one on it, and overrides that drifted from the registry. A port collision does not raise at `docker compose up` — the second binder fails and the container restarts, so the symptom is a flapping service and the cause is three layers away.

## The overrides

One file per project in `compose/overrides/`, generated and committed. **Nothing is ever written into a submodule**: a submodule is a separate git repo, and the hub only writes to one through a fan-out PR. The override is applied as a second `-f` after the submodule's own file, so its relative build contexts still resolve against the submodule.

`ports:` carries the `!override` tag, which is load-bearing. Without it compose **merges** the two lists, so the original colliding port comes back alongside the new one and the project still refuses to start — with a conflict on a port the override appears to have changed. `networks:` is additive, so a project keeps its own networks; `fleet-net` is declared `external: true`.

## Adding a project

1. Give it a `docker-compose.yml` in its own repo (if it has none, it lives in the workspace block instead).
2. Add its entry to `_data/ports.yml` (`host: compose`, its compose path, one allocation per published service, inside the right band). Add `database: true` to its `_data/projects.yml` row if it needs Postgres, then `tools/dash gen compose`.
3. `tools/fleet-compose.py sync` — this validates the whole map and fails on a collision.
4. `tools/dash up <name>`.

Optionally add it to a group in `_data/fleet.yml` `containers.groups`; a test asserts every group member is a compose project in `_data/ports.yml`, because a typo there silently drops a project from `--group`.

## Podman

The hub runs on rootless Podman as well as Docker (the Steam Deck node has no Docker). Podman's `podman compose` hands the compose files to the real `docker-compose` binary over the Podman socket, so the files need no Podman dialect, with one exception: user namespaces.

Rootless Podman maps container uid 0 to your uid and container uid 1000 (`vscode`) to a subordinate uid. Under that default `devenv`, `console` and `tui` cannot write the `/workspace` bind mount, and git refuses it as "dubious ownership". Two `.env` keys fix it, and both are no-ops under Docker:

```bash
FLEET_USERNS_MODE=keep-id                          # vscode runs as your own uid
DOCKER_SOCK=/run/user/1000/podman/podman.sock      # the socket tui mounts
```

A named volume is seeded with the uid mapping it was created under, so after changing `FLEET_USERNS_MODE` remove the `fleet_*` volumes once (`podman volume rm …`) and let compose recreate them.

**Outside DNS on every network.** Rootless Podman resolves names through aardvark-dns, one forwarder per network, whose upstream is the host's nameserver. When that is a loopback stub (systemd-resolved's `127.0.0.53`, as on the SteamOS node), a container cannot reach it, so a network created without `--dns` resolves service names and nothing else: on 2026-12-03 it-journey's Jekyll failed `bundle install` because rubygems.org did not resolve, while djangoerp, which needs nothing outside, looked healthy. `tools/fleet_networks.py` fixes it before every `up`, from both `tools/dash up` and `tools/dash dev up`: on rootless Podman with pasta it creates the project's networks itself with `--dns 169.254.1.1` (pasta's forwarder) and the labels compose adopts, re-creates an empty one that lacks it, and names the fix for one that still has containers attached (stop the project, which removes the network, and start it again). On Docker and rootful Podman it does nothing. `FLEET_NETWORK_DNS` overrides the probe with an address, or `off`. `podman network inspect <name> --format '{{json .NetworkDNSServers}}'` shows what a network has.

The host also needs a `docker` command for the repo's `docker compose` tasks, launch entries and `tools/dash`: a two-line `~/.local/bin/docker` that runs `exec podman "$@"` is enough (`compose_warning_logs = false` under `[engine]` in `~/.config/containers/containers.conf` silences the per-call provider banner).

**VS Code as a Flatpak.** Extensions run inside the sandbox, which has no engine and a private `/tmp`. Point the extensions at wrapper scripts that run the host's binaries through `flatpak-spawn --host` (`containers.containerCommand`, `dev.containers.dockerPath`, `dev.containers.dockerComposePath`, and `dev.containers.dockerSocketPath` for the socket), and give the app a `TMPDIR` the host can read, because Dev Containers builds its features context there: `flatpak override --user --env=TMPDIR=$HOME/.var/app/com.visualstudio.code/cache/tmp com.visualstudio.code`. These are machine settings, kept in user settings rather than `.vscode/`.

## What is deliberately not done

- **`--all` is capped.** `containers.max_projects` is 8, and `--all` refuses past it without `--force`. This bench OOM-killed Elasticsearch at a 1 GB heap with five extra containers; law-ai alone pulls neo4j, ollama, vllm and Phoenix.
- **Submodule compose files are untouched.** Everything here is additive and reversible from the hub side. Consolidating each project onto the shared Postgres is a per-project migration.
- **`include:` is not used anywhere**, for the reason at the top. If a future compose version namespaces included services, this design collapses into something much smaller — until then it would silently lose services.

## Files

| Path | What |
| --- | --- |
| `docker-compose.yml` | The core: pinned project name, the `fleet` network, four core services, the rest behind profiles |
| [`_data/ports.yml`](../_data/ports.yml) | The port map: bands, every allocation, the shared services |
| [`_data/fleet.yml`](../_data/fleet.yml) `containers:` | The contract — network, shared services, the workspace block, groups, the cap |
| [`_data/projects.yml`](../_data/projects.yml) | `database: true` per project |
| `tools/fleet-dev.sh` | The one launcher (`dash up`, `dash dev`): targets, the core, the shared attachments, the wait |
| `tools/fleet-compose.py` | The overrides and `compose/fleet.env` from `_data/ports.yml`, and drift check (m) |
| `tools/fleet_networks.py` | Outside DNS for every network on rootless Podman (above) |
| `.github/scripts/dash-gen/fleet_compose.py` | The per-project database script (`dash gen compose`) |
| `tools/fleet/db-init/` | Generated Postgres provisioning (committed — it is mounted at startup) |
| `compose/overrides/` | Generated per-project overrides (committed) |
| `.vscode/launch.json` | F5 entries — `tools/dash up` for the shared core, `tools/dash dev up <project>` for compose-backed projects, `compose exec devenv` on the workspace block for the rest ([.vscode/README.md](../.vscode/README.md)) |

Tests: `.github/scripts/dash-gen/test_fleet_compose.py` (the database script, groups, the workspace block, no second port map) and `tools/test_fleet_dev.py` (the launcher against a stub `docker`), offline, no docker.
