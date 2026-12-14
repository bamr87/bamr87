# ADR 0026 — One fleet launcher: one port map, the core as the only hub stack, and a narrow network for the shared services

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1115 (merged 2026-12-12 by @bamr87)
- **Date**: 2026-12-03
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-03: "explore the possibility to launch/deploy every repo in this workspace using containers … identify areas to consolidate/harmonize so that we can use shared images/builds/containers with logical separation"; then "yes to all" to starting the launcher work in a branch)
- **Related**: [amendment 0018](../amendments/0018-editor-front-door.md) (its "known seam": two dev-stack systems, reconciling them left to an ADR); [ADR 0023](0023-edge-only-mac.md) (dev stacks run on x870e); [docs/CONTAINERS.md](../CONTAINERS.md); [docs/FLEET-COMPOSE.md](../FLEET-COMPOSE.md); roadmap `FF-NEW:one-fleet-launcher`

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

Two launchers started fleet projects, and amendment 0018 recorded the seam without deciding it: `tools/dash up` (network `fleet`, a `dev_port` per project in `_data/projects.yml`, overrides generated into `.fleet/compose/`) and `tools/dash dev` (network `fleet-net`, `_data/ports.yml`, overrides committed in `compose/overrides/`). Running the fleet on the x870e node under rootless Podman on 2026-12-03 showed what that cost:

- **Two port maps that disagree.** law-ai's API was 8110 in `_data/ports.yml` and 8010 as its `dev_port`; bashos was 8116 and 8028. The same project published on different ports depending on the command.
- **Two copies of the hub.** `dash dev up hub` started the core a second time as compose project `fleet-hub`, which collides with the running core on 4000/4001, and it carried its own Postgres and Redis (`fleet-db`, `fleet-redis`, behind a `shared-db` profile, on 5439/6389) while the core's `db` already held a database per `database: true` project that nothing used.
- **A name collision on the `dash up` path.** Its overrides joined every project service to the core's `fleet` network (`networks: !override`). A service answers to its name on every network it joins, so a project's `db` and the core's `db` became one name on one network: the failure `tools/fleet-compose.py` records from an earlier attempt (`redis` resolved to three containers; fredgar-ai's web reached djangoerp's Postgres and failed authentication against a healthy database).

## Decision

1. **One launcher.** `tools/fleet-dev.sh` is the only implementation that starts, stops and lists fleet containers. `tools/dash up` is `fleet-dev.sh up hub …`, `tools/dash down` is `fleet-dev.sh down hub …`; `--group`, `--all` and the `containers.max_projects` cap live in it.
2. **The core is the only hub stack.** `hub` in `fleet-dev.sh` is the root `docker-compose.yml` under its pinned project name (`fleet`), with the root `.env` (never `--env-file`, which would replace it). `compose/fleet.yml`, `compose/overrides/hub.yml` and `compose/shared.yml` are deleted. Starting the core refuses on a Postgres volume behind its image and re-applies the per-project databases, as `dash up` did.
3. **One port map: `_data/ports.yml`.** `dev_port` is removed from `_data/projects.yml`, the per-kind ranges from `_data/fleet.yml` `containers.ports` (only the workspace block stays, mirrored as the registry's workspace bands), and override generation and `--resolve` from `.github/scripts/dash-gen/fleet_compose.py`, which keeps only the per-project database script, rendered from the registry alone.
4. **Two networks, each with one job.** The core runs on `fleet`, which projects never join. Projects reach shared services through `fleet-net`, which carries only the core's Phoenix, Postgres and Redis, attached by `fleet-dev.sh` under `phoenix`/`fleet-phoenix`, `fleet-db` and `fleet-redis` (never `db` or `redis`), and the project services that use one, as `tools/fleet-compose.py` already decides.
5. **One shared Postgres and Redis: the core's.** A project opts in by pointing its connection at `fleet-db` / `fleet-redis`; until then it keeps its own, on its allocated port.

## Consequences

**Positive**

- A project starts on the same ports, with the same isolation, whichever command starts it, and the editor entries, the console's dev-stack operations and the smoke test all read one map.
- The collision the `dash up` path re-created is gone; verified on x870e: from a container on `fleet-net`, `fleet-db`, `fleet-redis` and `phoenix` resolve and `db`/`redis` do not, and djangoerp's web still resolves `db` to its own Postgres.
- One copy of the hub, one Postgres for the hub and the projects that opt in, and no shared-tier server holding nothing.

**Negative**

- `fleet-dev.sh` is now the one place this can break; its launcher tests run against a stub `docker` and need no checkout, but nothing in CI starts real containers.
- A core container that compose recreates loses its `fleet-net` attachment until the next `up`, as Phoenix already did.
- Someone used to `dev_port` or `dash dev up hub` meaning a separate stack has to read the docs once; `docs/constitution.md` § 2 still names `.fleet/compose/` as where overrides live and needs an amendment to say `compose/overrides/`.

## Alternatives considered

- **One network for everything** (`fleet` for the core and every project service) — re-creates the service-name collisions separate projects exist to avoid; it is the bug this removes from the `dash up` path.
- **Keep `dash up`'s generator and retire `dash dev`** — `dash dev` has what the fleet uses (debug layers, per-project profiles, the smoke test and its wait, the console's operations, launch entries, drift check (m)); `dash up`'s path had none of them and the collision.
- **Keep `fleet-hub` as a separate stack** — two hub stacks cannot run at once (both publish 4000/4001), and a second Postgres beside the core's, holding nothing, is the duplication the shared tier was meant to end.

## Supersedes / Superseded by

- Supersedes: none (decides the seam amendment 0018 left open)
- Superseded by: none
