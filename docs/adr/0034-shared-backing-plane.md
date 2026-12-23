# ADR 0034 — One backing plane per node: shared data and model services by default, one metrics stack, every image family in the registry, and each Dockerfile built once

- **Status**: proposed
- **Date**: 2026-12-23
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-23, after the x870e container review: "build a plan to consolidate/harmonize the containers accross the repos/fleet"); the maintainer decides D1–D6 below and accepts this record by merging it
- **Related**: [ADR 0026](0026-one-fleet-launcher.md) (one launcher, `fleet-net`, the core's Postgres and Redis shared by opt-in), [ADR 0032](0032-posthog-self-hosted-on-xe.md) (one PostHog for the fleet), [ADR 0033](0033-hugging-face-model-plane.md) (the model plane), [docs/CONTAINERS.md](../CONTAINERS.md), [docs/OBSERVABILITY.md](../OBSERVABILITY.md#a-nodes-metrics--one-prometheus-one-grafana), [docs/XE-RUNBOOK.md](../XE-RUNBOOK.md) steps 3 and 8, UPS-OPS-17, UPS-OPS-30, UPS-REPO-34 to UPS-REPO-39, roadmap `FF-NEW:fleet-shared-backing-services`

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

ADR 0026 gave the fleet one launcher, one port map and a narrow network, and made the core's Postgres and Redis the shared ones, by opt-in. It left moving each project onto them as "a per-project migration" under a roadmap entry, `fleet-shared-backing-services`. [docs/CONTAINERS.md](../CONTAINERS.md#one-postgres-one-redis) names that entry, but it was never filed. Three weeks later no project has opted in. Measured on x870e on 2026-12-23, over the hub and the 18 checked-out submodules that have a compose file (132 services in 34 compose files across 19 repositories):

- **Data services, one per project.** Postgres runs in 7 repos, at five major versions from two images:
  - 12 and 15: zer0-CMS's parodynews and its PostHog copy.
  - 16: law-ai, pinned on purpose; zer0-CMS content runs `pgvector:pg16`.
  - 18: the hub, README, djangoerp and githubai's ai-seed.
  - 19: fredgar-ai.

  Redis runs in 6 repos, at 6.2.7, 7 and 8. The core already has a database and role for law-ai, fredgar-ai and djangoerp (`database: true`), and none of the three uses it.

- **Vector and model services, also one per project.** Qdrant runs in three places:
  - the core, at v1.18.1, holding the fleet code index;
  - ragio-ai, at `:latest` (v1.20.3 on x870e), with its ports bound to every interface;
  - zer0-CMS's aieo, at `:latest`.

  law-ai ships its own Ollama 0.12.6, and a vLLM in its `gpu` file, beside the node's Ollama and llama.cpp server. Phoenix runs in the core, in bashos (`:latest`) and in law-ai (12.9.0).

- **Five metrics stacks.** The fleet has five:
  - the hub's `metrics` profile;
  - the node's `xe-metrics` (twindash);
  - fleet-observe (Grafana 11.2.0, Prometheus 2.54.1, OTel collector 0.111.0);
  - law-ai's `observability` profile (Grafana 11.5.1, Prometheus 3.1.0);
  - ryuoctl's `monitoring`.

  Two of them run at once on x870e. The hub's Prometheus scrapes one job, `claude-code`. The node's scrapes eight, `claude-code` among them, so that job is scraped twice. The hub's documents disagree on which stack a node keeps:
  - OBSERVABILITY.md and XE-RUNBOOK fold the node into the hub stack through `compose/x870e.yml` (2026-12-11), which is not applied on x870e.
  - `tools/twindash/README.md` (2026-12-21) adopts `xe-metrics`.

- **Two PostHogs.** ADR 0032 runs one PostHog on XE for every public surface. zer0-CMS still carries its own copy (`apps/parodynews/src/posthog`, Postgres 12, Redis 6.2.7).
- **The registry covers six image families.** `_data/fleet.yml` `images:` pins postgres, redis, node, python, ruby and nginx. Eleven more families run with no registry entry, so nothing catches drift in them: qdrant, ollama, neo4j, grafana, prometheus, the OTel collector, phoenix, the Elastic stack, cloudflared, pgadmin and Wiki.js. 13 service images are `:latest` or untagged.
- **One Dockerfile, built once per service.** In 10 repos, several services share one `build:` and name no `image:`, so compose builds and tags the same image once for each service:
  - 7 times: zer0-CMS's content;
  - 5 times: it-journey;
  - 3 times: the hub's devenv/console/tui, fredgar-ai, githubai and law-ai;
  - twice: bashos, djangoerp, gitorio, zer0-CMS's backend and zer0-mistakes.

  godotgo already names its image and reuses it.

- **Gaps the standard already names.** The scan found these against existing rules:
  - 109 of the 132 services have neither UPS-OPS-17's labels nor log rotation in their compose files.
  - 72 have no healthcheck.
  - 7 set `container_name:` (UPS-REPO-35).
  - 5 services in 4 repos publish 10 ports on every interface (UPS-REPO-34): the lifehacker.dev agency hubs, year-of-ai, ai-world-view and ragio-ai's Qdrant.
  - `tools/docker_harmonize.py fleet` has findings in 17 of 21 repos and pending changes in 9 of them, 29 in zer0-CMS alone.

Each project's own copy costs a container, its RAM (ragio-ai's Qdrant alone holds 1.1 GB on x870e), its volume, its backup, and a version that drifts on its own. The node runs at most 8 projects at once (`containers.max_projects`), a cap set after Elasticsearch was OOM-killed, so every duplicate takes room from them.

## Decision

1. **A shared backing service is the default, and the core owns it.**
   - `_data/fleet.yml` `containers.shared` grows from Postgres, Redis and Phoenix to also hold Qdrant (`fleet-qdrant`) and the node's model runtimes.
   - llama-server and speaches are already on `fleet-net` as `fleet-llama-server` and `fleet-speaches`. Ollama joins the same way, as `fleet-ollama`. Its Quadlet (`infra/ollama/ollama.container`) moves from a bare `NetworkAlias=ollama` to aliases scoped to each network (`Network=fleet:alias=ollama`, `Network=fleet-net:alias=fleet-ollama`). A bare alias on `fleet-net` would answer to `ollama` there, the name law-ai's own service uses.
   - `tools/fleet-dev.sh` `SHARED_ATTACH` attaches Qdrant the way it attaches Postgres and Redis.
   - A project reaches each shared service through a URL variable (`DATABASE_URL`, `REDIS_URL`, `QDRANT_URL`, `OLLAMA_BASE_URL`, `PHOENIX_COLLECTOR_ENDPOINT`), as UPS-OPS-30 already requires.
   - A project's own copy moves behind `profiles: [standalone]` (UPS-REPO-36). A clone outside the hub still runs alone with `docker compose --profile standalone up`.
2. **Isolation stays logical: one tenant per project.** Each project gets:
   - its own Postgres database and role (the existing `database: true` provisioning, never the core's superuser);
   - its own Redis logical database (a `redis_db:` number in `_data/projects.yml`, allocated like ports);
   - its own Qdrant collection prefix (`<project>_`);
   - its own Phoenix project.
3. **The core's Postgres image becomes `pgvector/pgvector:pg18`.** It is Postgres 18 plus the vector extension that fredgar-ai and zer0-CMS need. A database that never runs `CREATE EXTENSION vector` is unaffected. `images.postgres` stays `"18"`, and the harmonizer treats `pgvector/pgvector:pgNN` as the postgres family.
4. **Every exception is declared.** A project keeps its own copy of a shared service only with a reason in a new `containers.own:` list, reviewed like `image_overrides:`. The known exceptions:
   - law-ai's Postgres 16, which its compose file pins on purpose;
   - PostHog's whole stack, which upstream manages (ADR 0032);
   - neo4j: the Community edition serves one user database per server, so two projects cannot share one;
   - anything that needs a superuser, or an extension the core lacks.
5. **One metrics stack per node, and projects ship none.** A node runs one Prometheus and one Grafana; D1 settles which. Projects' own stacks move behind `profiles: [standalone]`, or become scrape files and dashboards for the node's stack. This covers law-ai's `observability` profile, fleet-observe's `compose.yml` and ryuoctl's `monitoring`.
6. **Every image family the fleet runs is in the registry.** `images:` gains qdrant, ollama, neo4j, grafana, prometheus, otel-collector, phoenix, elasticsearch, cloudflared, pgadmin and wikijs, and UPS-REPO-37 covers them. `tools/dash docker check` (drift check (n)) refuses `:latest` on a service image. A Quadlet or compose service may pin by digest, as the model plane does.
7. **A Dockerfile is built once.** When several services share a build, one declares `build:` and `image: <repo>-<name>:local`, and the others name only that `image:`. This becomes harmonizer rule B1 and a `docker check` finding.
8. **Labels and log rotation arrive by the kit.** `tools/fanout.sh --kit elk` seeds `compose.labels.yml` (UPS-OPS-17), with the usual fan-out rules: pull requests only, additive, a dry run first. Each repo then adds the one `include:` line the fan-out names to its own compose file.

Nothing in this record changes a running container. Phases P1 and P3 are deploys on the node, and like every node step they wait for the maintainer's go.

## Plan

Each phase is its own set of pull requests, one submodule per pull request. A phase starts when the one before it meets its gate. Sizes: S is an hour, M a day, L more.

**P0 — The contract, hub only (S–M).** Make the hub changes that decisions 1–7 name:

- the new `images:` entries;
- `containers.shared` gaining qdrant and ollama;
- `containers.own` with the known exceptions;
- the `redis_db:` allocations;
- the Ollama Quadlet's scoped aliases;
- harmonizer rule B1, the postgres family accepting pgvector, and the refusal of `:latest`;
- the Qdrant entry in `SHARED_ATTACH`;
- a CONTAINERS.md section, and the UPS-REPO-36 and UPS-REPO-37 rows (UPS-REPO-36 cites law-ai as its example, but no law-ai compose file has a `standalone` profile today).

Gate: `tools/check-drift.sh` is green, and `tools/fleet-dev.sh smoke check` is unchanged.

**P1 — The core's upgrades on the node (M, a deploy).**

- **Postgres to `pgvector/pgvector:pg18`.** The major version stays the same, so the data directory is reused. Every database in the core uses the `C` collation (checked 2026-12-23), so moving from Alpine's musl to Debian's glibc leaves text indexes valid. The Debian image runs as uid 999 where Alpine used 70, and its entrypoint re-owns the data directory when it starts as root. Back up first, then check that every database opens.
- **Qdrant from 1.18.1 to at least 1.20.3, one minor version at a time.** Qdrant supports upgrades only from one minor version to the next, so the path is the latest 1.19.x, then 1.20.x. A snapshot restores only into the same minor version or the next one. So pin ragio-ai at 1.20.3 before this step, and bring the core to 1.20.x or 1.21.x before ragio-ai's data moves in. Snapshot first. The code index (`fleet-dotdirs`, `ws-*`) must answer afterwards.
- **Ollama on `fleet-net`.** Deploy the Quadlet with the new aliases. It takes effect at Ollama's next start.

Gate: the smoke check is unchanged, and the console's code search answers.

**P2 — Projects opt in, easiest first (one pull request per repo).** Each pull request does four things:

1. Point the URL variables at the shared service.
2. Move the project's own copy behind `standalone`.
3. Move its data into its tenant on the core: `pg_dump` and restore (or `tools/fleet-dev.sh db-upgrade` across a major version), or a Qdrant snapshot and restore. Take the dump before the move, and keep the command that restores it in the pull request.
4. Run `smoke record`.

| Repo | Runs its own today | Moves to the core | Keeps (declared) | Size |
| --- | --- | --- | --- | --- |
| djangoerp | Postgres 18, Redis 8 | both; its database already exists in the core | — | S |
| README | Postgres 18, Wiki.js, pgadmin | Postgres; Wiki.js and pgadmin are already in the hub's `docs` and `admin` profiles | — | S |
| bashos | Phoenix (`:latest`) | Phoenix | — | S |
| ragio-ai | Qdrant (`:latest`, every interface) | Qdrant, after P1 | — | S |
| law-ai | Postgres 16, Redis 8, Ollama 0.12.6, vLLM, Phoenix 12.9.0, neo4j, the `observability` stack | Redis and Phoenix; the model runtimes through FF-0081 (D5); metrics go to the node's stack | Postgres 16 (pinned), neo4j | M |
| zer0-CMS | pgvector pg16 and Redis 7 (content); Qdrant and Redis 8 (aieo); Postgres 15 (parodynews); a PostHog copy (Postgres 12, Redis 6.2.7) | content's Postgres (16→18 via `db-upgrade`) and Redis; aieo's Qdrant and Redis; parodynews' Postgres. The PostHog copy is retired in favour of ADR 0032's | — | L |
| fredgar-ai | Postgres 19 (pgvector), Redis 8 | Redis now; Postgres per D3 | Postgres 19 until D3 | S, then M |
| githubai (ai-seed) | Postgres 18, Redis 8, nginx | per D6 (ai-seed is a template copied into new repos) | — | S |

**P3 — One metrics stack per node (M, a deploy).** Apply D1, then retire the other stack: stop its containers but do not remove them, so its volumes stay. `xe-metrics_prometheus` holds 1.8 GB of XE-only history that the hub's Prometheus does not import. Move law-ai's, fleet-observe's and ryuoctl's stacks behind `standalone`, or replace them with scrape files and dashboards. Gate: XE-RUNBOOK step 8's condition, that the surviving stack's node dashboard shows the GPU and host panels filled for a day.

**P4 — Harmonize the rest (M, fan-out).**

- Run `tools/docker_harmonize.py apply` in each repo, against the new registry.
- Fan out the labels kit and rule B1 (build once).
- Fix what the scan lists:
  - `container_name:` in README, githubai and zer0-CMS;
  - ports open on every interface in lifehacker.dev, year-of-ai and ai-world-view;
  - healthchecks that do not probe `127.0.0.1` (UPS-REPO-38).

Gate: `tools/docker_harmonize.py fleet` reports no pending changes, and every count in the Context's last bullet reaches zero, apart from declared exceptions.

**P5 — Node housekeeping (S).** Add a check to the node's existing health loop, `xe-health` on x870e (not a new scheduled job: drift check (w) freezes those until 2027-01-31). It reports, through twindash triage:

- stopped project containers older than 14 days;
- dangling images;
- orphaned anonymous volumes.

With each report go the commands that remove them. The check removes nothing itself. Dangling images are pruned with `podman image prune`, never `-a`: the model plane's Quadlets pin images by digest with no tag (llama.cpp at 23.6 GB, speaches), and `-a` would delete them.

## Decisions for the maintainer

- **D1 — Which metrics stack the node keeps.** Two options:
  - **(a) The hub stack with `compose/x870e.yml`, as OBSERVABILITY.md designs.** Its ports are contract-tested (`test_observe_contract.py`), its `fleet-node` dashboard is generated, and every node is set up alike. twindash keeps its exporter and terminal UI. The `xe-grafana` dashboards that `fleet-node` does not cover move into the hub's Grafana. The Grafana MCP and twindash's queries move from :9091 to :9090.
  - **(b) twindash's `xe-metrics` as the node stack.** The hub's `metrics` profile is then off on nodes. Its `claude-code` scrape moves to `xe-prometheus`, which then needs the protobuf scrape protocol and the `created-timestamp-zero-ingestion` and `promql-extended-range-selectors` features that the cost panels depend on.

  Recommended: (a), because it is the fleet-wide design and the one the contract tests hold.

- **D2 — Should the core's Postgres image become `pgvector/pgvector:pg18`?** Recommended: yes.
- **D3 — fredgar-ai runs Postgres 19; the core runs 18.** The harmonizer never lowers a version. Two options:
  - **(a)** fredgar-ai keeps its own Postgres as a declared exception until the registry moves to 19.
  - **(b)** The registry and the core move to 19 now (`pgvector:pg19`, a major upgrade of the core through `db-upgrade`), and the other projects follow through the harmonizer.

  Recommended: (a) now, and (b) as its own change once a second project needs 19.

- **D4 — Does law-ai keep Postgres 16 and neo4j as its own?** Its compose file pins 16 on purpose. Recommended: confirm.
- **D5 — One model runtime per GPU.** Projects use the node's Ollama and llama.cpp server through `fleet-net`, and none ships its own runtime; that includes law-ai's Ollama and vLLM. Moving each repo onto the plane is already FF-0081's work (ADR 0033 phase H3). This record only makes it the rule and gives Ollama the `fleet-net` name it needs. Recommended: yes. The VRAM the card keeps free for the desktop (model-plane#2) depends on it.
- **D6 — Do templates stay standalone?** githubai's ai-seed is copied into new repositories. Its compose file would keep its own Postgres and Redis, and gain only the `standalone` profile and the URL variables. Recommended: yes.

## Consequences

**Positive**

- A project that opts in drops one to five containers. The eight P2 repos run about fifteen fewer containers between them, plus zer0-CMS's PostHog copy and two metrics stacks. The RAM those held goes to the projects the cap allows.
- The fleet's data has one place to back up, the core's volumes, which the PostHog backup work (#1374) can share. Each image family runs one version, and each Dockerfile builds once.
- The standard's existing rules (UPS-OPS-17, UPS-OPS-30, UPS-REPO-34 to UPS-REPO-37) hold for the whole fleet, not only the hub.

**Negative**

- A wider blast radius: restarting the core's Postgres or Redis stops every project that opted in, and one project's load reaches the others. A project that needs isolation can still use its `standalone` profile.
- The core becomes a dependency of every project that opts in. `tools/dash dev up <project>` already starts the core first.
- Each migration moves data, so each P2 pull request carries a dump taken before the move and the command that restores it.
- Compose files carry two shapes of a service, shared and `standalone`, which the harmonizer and `docker check` must keep consistent.

## Alternatives considered

- **One compose project for everything (`include:`).** Rejected in ADR 0026: compose merges services by name across files.
- **A separate data stack beside the core.** It would add another compose project, network and launcher path for services the core already runs.
- **Harmonize versions only, and keep every copy.** That fixes the spread of versions, but not the extra containers, RAM or backups.
- **One shared server per kind of project (one Postgres for the Django apps, one for the rest).** That keeps most of the duplication and adds a placement rule. For a fleet with one owner, logical tenants in one server isolate just as well.

## Supersedes / Superseded by

- Supersedes: none (it extends ADR 0026 decision 5 from opt-in to the default)
- Superseded by: none
