# ADR 0034 — One backing plane per node: shared data and model services by default, one version of each image family, one metrics stack, and each Dockerfile built once

- **Status**: proposed
- **Date**: 2026-12-23
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-23, after the x870e container review: "build a plan to consolidate/harmonize the containers accross the repos/fleet"); the maintainer decided D1–D6 the same day ("yes, for the decisions, i want to use the same version across the fleet. reduce the number of databases"), then confirmed D1 and added D7 ("yes, use the hub metrics stack. replace neo4j with pgvector or qdarnt") and D8 ("yes, move to one postgres"), all recorded under Decisions below, and accepts this record by merging it
- **Related**: [ADR 0026](0026-one-fleet-launcher.md) (one launcher, `fleet-net`, the core's Postgres and Redis shared by opt-in), [ADR 0032](0032-posthog-self-hosted-on-xe.md) (one PostHog for the fleet), [ADR 0033](0033-hugging-face-model-plane.md) (the model plane), [docs/CONTAINERS.md](../CONTAINERS.md), [docs/OBSERVABILITY.md](../OBSERVABILITY.md#a-nodes-metrics--one-prometheus-one-grafana), [docs/XE-RUNBOOK.md](../XE-RUNBOOK.md) steps 3 and 8, UPS-OPS-17, UPS-OPS-30, UPS-REPO-34 to UPS-REPO-39, roadmap `FF-NEW:fleet-shared-backing-services`

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

ADR 0026 gave the fleet one launcher, one port map and a narrow network, and made the core's Postgres and Redis the shared ones, by opt-in. It left moving each project onto them as "a per-project migration" under a roadmap entry, `fleet-shared-backing-services`. [docs/CONTAINERS.md](../CONTAINERS.md#one-postgres-one-redis) names that entry, but it was never filed. Three weeks later no project has opted in. Measured on x870e on 2026-12-23, over the hub and the 18 checked-out submodules that have a compose file (132 services in 34 compose files across 19 repositories):

- **Data services, one per project.** Postgres runs in 7 repos, at five major versions from two images:
  - 12 and 15: zer0-CMS's parodynews and its PostHog copy.
  - 16: law-ai, pinned because its volume was initialized by 16 (BL-20260503-25); zer0-CMS content runs `pgvector:pg16`.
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
   - `_data/fleet.yml` `containers.shared` grows from Postgres, Redis and Phoenix to also hold the node's model runtimes. Vectors live in Postgres, with pgvector (D8).
   - llama-server and speaches are already on `fleet-net` as `fleet-llama-server` and `fleet-speaches`. Ollama joins the same way, as `fleet-ollama`. Its Quadlet (`infra/ollama/ollama.container`) moves from a bare `NetworkAlias=ollama` to aliases scoped to each network (`Network=fleet:alias=ollama`, `Network=fleet-net:alias=fleet-ollama`). A bare alias on `fleet-net` would answer to `ollama` there, the name law-ai's own service uses.
   - A project reaches each shared service through a URL variable (`DATABASE_URL`, `REDIS_URL`, `OLLAMA_BASE_URL`, `PHOENIX_COLLECTOR_ENDPOINT`), as UPS-OPS-30 already requires.
   - A project's own copy moves behind `profiles: [standalone]` (UPS-REPO-36). A clone outside the hub still runs alone with `docker compose --profile standalone up`.
   - In the fleet, Postgres goes from 10 servers in 7 repos to the core's one, Redis from 8 to one, Phoenix from 3 to one, and Qdrant from 3 to none (D8). Only PostHog's stack (ADR 0032) runs beside them (decision 4), and law-ai's neo4j goes too (D7).
2. **Isolation stays logical: one tenant per project.** Each project gets:
   - one Postgres database and role (the existing `database: true` provisioning, never the core's superuser). A project with several apps, such as zer0-CMS's content and parodynews, gives each app a schema in that database instead of a second database;
   - its own Redis logical database (a `redis_db:` number in `_data/projects.yml`, allocated like ports);
   - its vectors in pgvector tables in its own database;
   - its own Phoenix project.
3. **The fleet runs one Postgres version, 19, and the core's image becomes `pgvector/pgvector:pg19`.** `images.postgres` moves from `"18"` to `"19"`, the newest major (19.0, December 2026), which fredgar-ai already runs. The harmonizer never lowers a version, so one version means the newest. The image is Postgres 19 plus the vector extension (pgvector 1.0.0) that fredgar-ai and zer0-CMS need. A database that never runs `CREATE EXTENSION vector` is unaffected. The harmonizer treats `pgvector/pgvector:pgNN` as the postgres family. `tools/pg-major-upgrade.sh` refuses extension images today, and learns that family.
4. **Every exception is declared, and a version is never one.** A project keeps its own copy of a shared service only with a reason in a new `containers.own:` list, reviewed like `image_overrides:`. A project on an older version moves to the fleet's. The only version ceiling left is a library's: law-ai's Python 3.13 in `image_overrides:`, until crewai publishes for 3.14. The known exceptions:
   - PostHog's whole stack, which upstream manages (ADR 0032). Whether its Postgres and Redis can use the core's is a question for that epic (#1368);
   - anything that needs a superuser, or an extension the core lacks.
5. **One metrics stack per node, and projects ship none.** A node runs one Prometheus and one Grafana: the hub's (D1). Projects' own stacks move behind `profiles: [standalone]`, or become scrape files and dashboards for the node's stack. This covers law-ai's `observability` profile and ryuoctl's `monitoring`. fleet-observe's `compose.yml` needs no change: constitution § 36.6 already retires that repository and makes the hub's plane observability's one home. The repository itself was still unarchived on 2026-12-23, and archiving it is the maintainer's call.
6. **Every image family the fleet runs is in the registry, at one version.** `images:` gains ollama, grafana, prometheus, otel-collector, phoenix, elasticsearch, cloudflared, pgadmin and wikijs, and UPS-REPO-37 covers them. neo4j and qdrant get no entry, because D7 and D8 retire them. `tools/dash docker check` (drift check (n)) refuses `:latest` on a service image. A Quadlet or compose service may pin by digest, as the model plane does.
7. **A Dockerfile is built once.** When several services share a build, one declares `build:` and `image: <repo>-<name>:local`, and the others name only that `image:`. This becomes harmonizer rule B1 and a `docker check` finding.
8. **Labels and log rotation arrive by the kit.** `tools/fanout.sh --kit elk` seeds `compose.labels.yml` (UPS-OPS-17), with the usual fan-out rules: pull requests only, additive, a dry run first. Each repo then adds the one `include:` line the fan-out names to its own compose file.

Nothing in this record changes a running container. Phases P1 and P3 are deploys on the node, and like every node step they wait for the maintainer's go.

## Plan

Each phase is its own set of pull requests, one submodule per pull request. A phase starts when the one before it meets its gate. Sizes: S is an hour, M a day, L more.

**P0 — The contract, hub only (S–M).** Make the hub changes that decisions 1–7 name:

- the new `images:` entries, and `images.postgres` moving to `"19"`;
- `containers.shared` gaining ollama;
- `containers.own` with the known exceptions;
- the `redis_db:` allocations;
- the Ollama Quadlet's scoped aliases;
- harmonizer rule B1, the postgres family accepting pgvector, and the refusal of `:latest`;
- `tools/pg-major-upgrade.sh` accepting the pgvector family: its throwaway old server runs the old pgvector image, so the dump carries the extension;
- a CONTAINERS.md section, and the UPS-REPO-36 and UPS-REPO-37 rows (UPS-REPO-36 cites law-ai as its example, but no law-ai compose file has a `standalone` profile today).

Gate: `tools/check-drift.sh` is green, and `tools/fleet-dev.sh smoke check` is unchanged.

**P1 — The core's upgrades on the node (M, a deploy).**

- **Postgres from `postgres:18-alpine` to `pgvector/pgvector:pg19`.** This is a major upgrade, done by `tools/fleet-dev.sh db-upgrade hub` once P0 has taught it pgvector. It keeps a raw copy of the volume as the undo, dumps, recreates the volume on the new image and restores. The restore is logical, so moving from Alpine's musl to Debian's glibc carries no collation risk (every database in the core uses `C` anyway, checked 2026-12-23). Then check that every database opens.
- **Qdrant stays at 1.18.1.** It is not upgraded. Kilo's client accepts no server more than one minor version from it, and D8 retires Qdrant once the code index has moved (P2). It stops then, with its volume kept.
- **Ollama on `fleet-net`.** Deploy the Quadlet with the new aliases. It takes effect at Ollama's next start.

Gate: the smoke check is unchanged, and the console's code search answers.

**P2 — Projects opt in, easiest first (one pull request per repo).** Each pull request does four things:

1. Point the URL variables at the shared service.
2. Move the project's own copy behind `standalone`.
3. Move its data into its tenant on the core: `pg_dump` from the project's own server, run with the core's newer client, then restore into the project's database on the core (a dump from an older major restores into 19). A project on Qdrant re-indexes into pgvector instead (D8). Take the dump before the move, and keep the command that restores it in the pull request.
4. Run `smoke record`.

| Repo | Runs its own today | Moves to the core | Keeps (declared) | Size |
| --- | --- | --- | --- | --- |
| djangoerp | Postgres 18, Redis 8 | both; its database already exists in the core | — | S |
| README | Postgres 18, Wiki.js, pgadmin | Postgres; Wiki.js and pgadmin are already in the hub's `docs` and `admin` profiles | — | S |
| bashos | Phoenix (`:latest`) | Phoenix | — | S |
| ragio-ai | Qdrant (`:latest`, every interface), dense and BM25 vectors through LlamaIndex | its vectors into pgvector in its database, through LlamaIndex's Postgres store with hybrid search; its evals must hold (D8) | — | M |
| law-ai | Postgres 16, Redis 8, Ollama 0.12.6, vLLM, Phoenix 12.9.0, neo4j, the `observability` stack | Postgres (16→19 by dump and restore; the pin's comment goes), Redis and Phoenix; the model runtimes through FF-0081 (D5); metrics go to the node's stack. Then, in its own pull request, neo4j's graph into Postgres with pgvector (D7) | — | M, then L |
| zer0-CMS | pgvector pg16 and Redis 7 (content); Qdrant and Redis 8 (aieo); Postgres 15 (parodynews); a PostHog copy (Postgres 12, Redis 6.2.7) | content's Postgres (16→19) and Redis; parodynews' Postgres, as its own schema in zer0-CMS's database; aieo's Redis; aieo's Qdrant, which it never queries, is removed (D8). The PostHog copy is retired in favour of ADR 0032's | — | L |
| fredgar-ai | Postgres 19 (pgvector), Redis 8 | both, once the core runs 19 (P1) | — | S |
| githubai (ai-seed) | Postgres 18, Redis 8, nginx | Postgres and Redis, in the fleet; its copies stay behind `standalone` for the repositories made from it (D6) | — | S |
| hub (code index) | Qdrant: Kilo Code's `ws-*` collections (about 475,000 chunks) and `fleet-dotdirs` (2,914) | the index into pgvector in the hub's database, written by the hub's own indexer; Kilo back on its built-in LanceDB; then the core's Qdrant stops, its volume kept (D8) | — | L |

**P3 — One metrics stack per node (M, a deploy).** Apply `compose/x870e.yml` (D1, XE-RUNBOOK step 3), then retire `xe-metrics`: stop `xe-prometheus`, `xe-grafana` and `xe-node-exporter` but do not remove them, so their volumes stay. `xe-metrics_prometheus` holds 1.8 GB of XE-only history that the hub's Prometheus does not import. Move law-ai's and ryuoctl's stacks behind `standalone`, or replace them with scrape files and dashboards. Gate: XE-RUNBOOK step 8's condition, that the surviving stack's node dashboard shows the GPU and host panels filled for a day.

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

## Decisions (the maintainer, 2026-12-23)

The maintainer answered with two rules: **one version of each image family across the fleet**, and **as few database servers as possible**. The decisions follow from them. The maintainer then confirmed D1 and decided D7 and D8.

- **D1 — The node keeps the hub stack, with `compose/x870e.yml`, as OBSERVABILITY.md designs** ("yes, use the hub metrics stack"). Its ports are contract-tested (`test_observe_contract.py`), its `fleet-node` dashboard is generated, its versions come from the registry, and every node is set up alike. twindash keeps its exporter and terminal UI. The `xe-grafana` dashboards that `fleet-node` does not cover move into the hub's Grafana. The Grafana MCP and twindash's queries move from :9091 to :9090. Not chosen: `xe-metrics` as the node stack. It would have needed the hub's `claude-code` scrape moved into `xe-prometheus`, along with the protobuf scrape protocol and the `created-timestamp-zero-ingestion` and `promql-extended-range-selectors` features the cost panels depend on.
- **D2 — The core's Postgres image becomes pgvector, at the fleet's version: `pgvector/pgvector:pg19`.**
- **D3 — The fleet moves to Postgres 19 now.** `images.postgres` becomes `"19"` and the core upgrades in P1. fredgar-ai, already on 19, needs no exception. Every other project reaches 19 by moving into the core.
- **D4 — law-ai's Postgres moves into the core.** Its 16 pin protected an on-disk cluster (BL-20260503-25), and a dump and restore replaces that cluster. Its neo4j is replaced as well (D7).
- **D5 — One model runtime per GPU.** Projects use the node's Ollama and llama.cpp server through `fleet-net`, and none ships its own runtime; that includes law-ai's Ollama and vLLM. Moving each repo onto the plane is FF-0081's work (ADR 0033 phase H3). This record makes it the rule, and gives Ollama its `fleet-net` name. The VRAM the card keeps free for the desktop (model-plane#2) depends on it.
- **D6 — Templates use the shared services in the fleet.** githubai's ai-seed points its URL variables at the core like any project. Its own Postgres and Redis stay only behind `standalone`, for the repositories made from it.
- **D7 — law-ai's neo4j is replaced by Postgres with pgvector, in law-ai's database on the core.** law-ai keeps its whole legal corpus in neo4j (517 MB on x870e, with no Django model for it), and uses it in three ways:

  - **A citation graph.** It has `Case`, `StatuteSection`, `Citation`, `Ordinance`, `Jurisdiction` and related nodes, and `CITES`, `HAS_CITATION`, `CITES_STATUTE`, `PART_OF`, `IN_JURISDICTION` and `RESOLVES_TO` edges. `shortestPath` searches up to 6 hops.
  - **Lucene full-text indexes** over case, statute and ordinance text.
  - **768-dimension cosine vector indexes**, queried with `db.index.vector.queryNodes`.

  Postgres covers all three in the one server the fleet already runs:

  - Node and edge tables carry the graph. `shortestPath` becomes a bidirectional breadth-first search, one indexed query per hop with at most six hops, which is how Neo4j runs it.
  - `tsvector` with GIN indexes replaces the full-text indexes.
  - pgvector's HNSW cosine indexes replace the vector indexes.

  Qdrant would replace only the vector part. The graph and the full text would still need Postgres, which would split one corpus across two stores, so it was not chosen. Apache AGE, which runs Cypher on Postgres, was not chosen either: it needs another extension image, against decision 6's one image per family.

  The work is law-ai's. 18 modules run Cypher, and 8 Cypher migrations build the schema. law-ai's constitution names Neo4j in four places: its stack, the provenance fields every node and edge carries, schema migrations, and integration tests. Its AGENTS.md also prefers Cypher traversals. So the change starts with a law-ai amendment, and § 36.4's freeze holds new amendments until 2027-01-31.

  The provenance rule carries over to rows unchanged (`source`, `source_url`, `ingest_timestamp`, `agent_version`, `confidence`). Full-text ranking changes from Lucene's to Postgres's, so the switch must pass law-ai's LegalBench gate without a regression. The data moves by an export from neo4j into the new tables, and neo4j's volume is kept until that gate passes.

- **D8 — pgvector replaces Qdrant across the fleet** ("yes, move to one postgres"). The fleet's three Qdrant users move as follows:

  - **zer0-CMS's aieo** creates a Qdrant client but never queries it, so its Qdrant service and dependency are removed.
  - **ragio-ai** (22,693 segments, 768-dimension vectors plus BM25 sparse vectors, through LlamaIndex) moves to LlamaIndex's Postgres store with hybrid search, which uses Postgres full text in place of BM25. Its ranking changes, so its evals must hold.
  - **The hub's code index** is the hard one. Kilo Code writes most of it: two `ws-*` collections of about 475,000 chunks. Kilo supports only Qdrant or its built-in LanceDB, which needs no server and is its default (Kilo-Org/kilocode#11082). The hub's tools read Kilo's collection directly (`tools/dash index`, the console's Index pane, MCP `code_search`), beside the hub's own `fleet-dotdirs` (2,914 chunks). So the hub indexes the workspace itself into pgvector, by widening `tools/dash index supplement` from `.github` to the workspace. It points its tools at pgvector, and sets `kilo.jsonc` back to LanceDB for search inside the editor. That re-embeds about 475,000 chunks once with `nomic-embed-text`, and the eval set `test/evals/index-supplement` must hold its pass mark (13).

  This also removes the Qdrant upgrade an earlier draft put in P1. Kilo's client refuses a server more than one minor version from it (docs/OBSERVABILITY.md), which is why the core sits at 1.18.1, so that upgrade could have stopped Kilo's indexing. Not chosen: one shared Qdrant for all three, which keeps a second database server.

## Consequences

**Positive**

- In the fleet, Postgres goes from 10 servers to one, Redis from 8 to one, Phoenix from 3 to one, Qdrant from 3 to none, neo4j from one to none, and five metrics stacks to one per node. The eight P2 repos run about twenty fewer containers between them, plus zer0-CMS's PostHog copy. The RAM those held goes to the projects the cap allows.
- The fleet's data has one place to back up, the core's volumes, which the PostHog backup work (#1374) can share. Each image family runs one version, and each Dockerfile builds once.
- The standard's existing rules (UPS-OPS-17, UPS-OPS-30, UPS-REPO-34 to UPS-REPO-37) hold for the whole fleet, not only the hub.

**Negative**

- A wider blast radius: restarting the core's Postgres or Redis stops every project that opted in, and one project's load reaches the others. A project that needs isolation can still use its `standalone` profile.
- The core becomes a dependency of every project that opts in. `tools/dash dev up <project>` already starts the core first.
- Each migration moves data, so each P2 pull request carries a dump taken before the move and the command that restores it.
- Compose files carry two shapes of a service, shared and `standalone`, which the harmonizer and `docker check` must keep consistent.
- Replacing neo4j is the largest single change in this plan. It rewrites law-ai's retrieval in 18 modules, and changes full-text ranking, which law-ai's LegalBench gate must hold. It also waits for a law-ai amendment, so it lands after 2027-01-31.
- Postgres 19.0 and pgvector 1.0.0 are both from December 2026. If 19.0 misbehaves, the raw copy of the volume that `db-upgrade` keeps is the way back.
- The code index adds about 1.4 GB of vectors to the shared Postgres (about 0.7 GB at half precision, `halfvec`). Rebuilding its HNSW index loads the server every project uses, so rebuilds run at quiet times. Kilo's index inside the editor becomes a second copy of the same code, in LanceDB.

## Alternatives considered

- **One compose project for everything (`include:`).** Rejected in ADR 0026: compose merges services by name across files.
- **A separate data stack beside the core.** It would add another compose project, network and launcher path for services the core already runs.
- **Keep each project's Postgres version (16, 18, 19) as a declared exception.** Rejected by the maintainer: one version across the fleet.
- **Keep neo4j as law-ai's own server.** Rejected by the maintainer (D7). It was the fleet's only graph database, and Postgres covers its three uses.
- **Keep one shared Qdrant for vectors.** Rejected by the maintainer (D8): it is a second database server, and pgvector covers the fleet's uses at their size.
- **Harmonize versions only, and keep every copy.** That fixes the spread of versions, but not the extra containers, RAM or backups.
- **One shared server per kind of project (one Postgres for the Django apps, one for the rest).** That keeps most of the duplication and adds a placement rule. For a fleet with one owner, logical tenants in one server isolate just as well.

## Supersedes / Superseded by

- Supersedes: none (it extends ADR 0026 decision 5 from opt-in to the default)
- Superseded by: none
