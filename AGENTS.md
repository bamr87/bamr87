<!-- kit: sdlc v0.1.0 · AGENTS.md is the CANONICAL agent instructions file (decision D4, UPS-AGENT-07/08). -->

# bamr87

> The bamr87 hub's direction is to become the ultimate open home for the fleet: the control plane, the shared standards, and a public window onto every project. See [constitution § 1](docs/constitution.md#1-mission).

## What this repo is

A monorepo of Git submodules under `projects/` that doubles as a self-managing **dash** and a GitHub profile README. Each submodule is a separate repository with its own stack, branch and release cycle; there is no shared build. The root (`tools/`, `.github/`, `_data/`, `templates/`, `docs/`, `pages/`) is the machinery that manages, monitors, documents and standardizes them, and the published site at bamr87.github.io/bamr87 is the Harness Console built static.

A change is done when `tools/check-drift.sh` is green, the focused tests for what you touched pass (`tools/focus.py`, table below), the nearest `README.md` and `SCHEMA.md` say what changed, and any generated projection you affected has been regenerated.

## Stack & commands

Python 3.12 (stdlib + PyYAML, PyGithub), Bash, a FastAPI + Django + React console, GitHub Actions. Toolchain versions live in `_data/fleet.yml` `toolchain:`. The Mac is an edge with no standing containers ([ADR 0023](docs/adr/0023-edge-only-mac.md)): the shared core and the `devenv` container (`/workspace`) run on the x870e workload node and the console runs natively, so on the Mac launch one repo's stack and leave `tools/dash up` to the node. Copy `.env.example` to `.env` before the first start.

```bash
tools/dash dev up <project…>                                   # on the Mac edge: one repo's own stack (--group <name> for a collection)
tools/dash up                                                  # on a workload node: the shared core (devenv, console, one Postgres, one Redis)
docker compose exec devenv bash                                # a shell in the workspace, where the core runs
python3 -m pip install -r .github/scripts/dash-gen/requirements.txt
tools/check-drift.sh                                           # the hub gate (registry parity, generated files, schema, policy)
tools/run-all-tests.sh                                         # root checks + dash-gen + console + checked-out submodule suites
python3 tools/schema_lint.py check .                           # SCHEMA pyramid (warnings fail the gate too)
python3 tools/unwrap-prose.py --check <changed .md files>      # one paragraph per line
python3 tools/docs_index.py --check                            # docs/README.md index is fresh
```

| Scope | Command |
| --- | --- |
| One generator test file | `python3 .github/scripts/dash-gen/test_machine_api.py` (offline fixtures; any `test_*.py` there runs the same way) |
| One unittest case | `python3 .github/scripts/dash-gen/test_machine_api.py MachineApiTests.test_degraded_without_inputs` |
| CV projection | `python3 -m pytest .github/scripts/dash-gen/test_cv_fragment.py -q` (pytest only; no standalone runner) |
| Hub tools | `python3 tools/test_<name>.py` (conformance, docs index, docker, fleet config, …) |
| Public site | `python3 tools/console/test_pages.py`, then `tools/console/build-pages.sh` |
| Shell / workflows | `shellcheck tools/*.sh tools/observability/*.sh` · `actionlint .github/workflows/*.yml` · `tools/dash workflows lint` |
| Specs / catalog | `python3 tools/gen-specs-data.py --check` · `python3 tools/gen-catalog.py --check` (main only — a PR never commits `CATALOG.md`: `python3 -m tools.jev generated guard --base origin/main`) |

`tools/dash` is the command router for everything else; its full reference is generated in [docs/DASH.md](docs/DASH.md#the-dash-cli). `tools/dash-gen` and `tools/check-drift.sh` honour `PYTHON=/path/to/python`. `run-all-tests.sh` skips projects whose dependencies are not installed, so green means only that what ran passed.

## Layout

See [`SCHEMA.md`](SCHEMA.md) and the chain of `SCHEMA.md` files down to where you work, and [`CATALOG.md`](CATALOG.md) for everything the hub provides. In brief:

| Path | What lives there |
| --- | --- |
| `projects/` | The submodules — separate pyramids, terminal to the hub's schema. The list is the registry, not this file. |
| `_data/` | `projects.yml` (the registry), `fleet.yml` (the control plane's settings), `standards.yml`, `specs.yml`, and the committed fleet snapshots the site renders |
| `tools/` | `dash` (CLI), the gates (`check-drift.sh`, `conformance.py`, `schema_lint.py`), generators, `fanout.sh`, the console (`console/`), the TUI (`tui/`) and their shared core (`fleetcore/`) |
| `.github/` | Workflows (the loops), composite actions, the `dash-gen` generator (`scripts/dash-gen/`); `agents\|instructions\|prompts/` are Copilot-format reference templates read in place by hub skills |
| `docs/specs/` | The Universal Project Standard every fleet repo is built to (machine twin `_data/specs.yml`) |
| `templates/` | Kits fanned out into the fleet (CI, agent context, sdlc, schema, feedback, verify, …) |
| `infra/` | Infrastructure as code: OpenTofu root modules for each fleet node's network and data volumes (`tools/dash infra`); Ansible and Salt arrive with their phases ([ADR 0003](docs/adr/0003-fleet-platform-nodes-iac-and-scale-out.md), [docs/PLATFORM.md](docs/PLATFORM.md)) |
| `docs/` | Operator docs, specs and diagrams, indexed in [`docs/README.md`](docs/README.md) |
| `pages/`, `compose/` | Site Markdown, compose overrides |
| `docs/features/`, `test/` | The hub's feature index; its scenarios, evals and evidence ([docs/VERIFICATION.md](docs/VERIFICATION.md)) |
| `.claude/`, `.mcp.json` | The AI layer: skills, commands, agents, hooks, the `fleet` MCP server ([`.claude/README.md`](.claude/README.md)) |

## Conventions

- **Backlog of record:** GitHub Issues with the fleet labels; cross-repo initiatives in `_data/roadmap.yml`. **Definition of Done:** `.github/pull_request_template.md`. **Decisions:** `docs/adr/`.
- **Commits:** Conventional Commits (`feat fix docs style refactor test chore perf ci`). **Branches:** `<type>/…` ([BRANCHING.md](docs/BRANCHING.md)).
- **README-First, README-Last:** read the nearest `README.md` before changing a directory and update it after.
- **SCHEMA protocol:** place files per the nearest `SCHEMA.md` `## Placement`; a new directory is created with its `SCHEMA.md` (from `templates/schema/SCHEMA.template.md`) and a row in its parent; any add, remove or rename updates the local `SCHEMA.md` in the same commit. `python3 tools/schema_lint.py check . --fix` fixes mechanical drift. The kit is vendored from bamr87/SCHEMA: improvements go upstream first, then re-vendor ([docs/SCHEMA-FRAMEWORK.md](docs/SCHEMA-FRAMEWORK.md)).
- **Dependencies are always latest:** no exact pins, no ceilings, no committed lockfiles. Actions ride major tags; pre-commit `rev:` pins and `toolchain:` versions are the exceptions ([docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)).
- **Numbers are assigned at merge ([amendment 0002](docs/amendments/0002-conflict-free-numbering.md)):** a new feature is `docs/features/features.d/<slug>.yml` with `id: HUB-NEW`, a changelog entry is `docs/changelog.d/<slug>.md`, an amendment is `docs/amendments/proposed/<slug>.md` with `**Number:** NEW`, a roadmap entry is `_data/roadmap.d/<slug>.yml` with `id: FF-NEW` (cite it as `FF-NEW:<slug>`); new requirements go in the feature fragment's `prd_new:` and are referenced by slug. `tools/jev/number.py` assigns the id on `main` and compiles the fragments — a PR never picks the next number, and a generated file is regenerated rather than hand-merged ([docs/JEV.md](docs/JEV.md)).
- **Generated, never hand-edited:** the README `AUTO:projects` span (`tools/dash-gen readme`), `projects/SCHEMA.md` (`tools/gen-projects-schema.py`), `_data/specs.yml` (`tools/gen-specs-data.py`), `CATALOG.md` (`tools/gen-catalog.py`), `_data/demo.json` with the tour in `docs/demo/` and every `demo:` span (`tools/dash demo run` and `render`), `_data/cv_portfolio.json` (`tools/dash-gen cv`), the dash CLI reference in `docs/DASH.md` (`tools/gen-dash-cli-doc.py`) and the `docs/README.md` index (`tools/docs_index.py`). `CATALOG.md` and `docs/README.md` are **main-only**: a pull request never edits them (CI fails it); `jev-number.yml` regenerates them, and the generated spans, after every push to `main` (docs/JEV.md). The committed fleet snapshots (`_data/fleet_triage.yml`, `_data/actions_usage.yml`, …) belong to their workflows; read the generator's README before refreshing one. `_data/project_health*.yml`, `_data/ai_activity.yml`, `_site/` and `.fleet/compose/` are ephemeral.
- **Central configuration is `_data/fleet.yml`** — toolchains, schedules, caps, budgets, the token contract and the canonical repo variables; read it with `tools/dash config show [key]`. `bamr87` is a personal account with no org-level secrets or variables, so the contract is declared here and projected onto the fleet (`dash config sync`, `dash secrets sync`). Reusable CI resolves a toolchain version as caller input → the repo's `vars.*` → the built-in default, so a bump here reaches every repo.
- **Secrets:** `_data/` is public site data. Secret values live only in GitHub secrets or `.env`; `fleet.yml` names them, never holds them.
- **Markdown** is one paragraph per line; respect `.prettierignore` (Prettier can desynchronize generated Markdown). Hooks compete through `core.hooksPath` — `bash tools/audit-git-hooks.sh` diagnoses.
- **The editor is a front door (constitution § 20):** every dash subcommand, loop, gate, scenario, site and submodule has its F5 entry in `.vscode/launch.json`; entries call `tools/dash`, a tool's own entry point or `docker compose`, never a second implementation; pickers and ports follow the registries (`python3 tools/test_vscode_launch.py` holds them). A new surface adds its entry and the `.vscode/README.md` line in the same PR.
- **Verify like a user:** a change to what someone sees or does follows [docs/VERIFICATION.md](docs/VERIFICATION.md) — feature index, scenario, evidence bundle under `test/evidence/<slug>/`; a non-visual change gets `skip-evidence` with a reason.
- **Show it (constitution § 39):** the hub has one demo of itself, `docs/demo/demo.yml`, that shows every feature and every foundation. A new feature needs a scenario or a real test to be in it, and a change to what a scene does records that scene again (`tools/dash demo run --only <scene> --write`). Documents quote the recording between `<!-- demo:scene <id> -->` comments; never paste output by hand ([docs/DEMO.md](docs/DEMO.md)).
- **Never:** push to `main`, merge a PR that is not mergeable or is held by the review gate (constitution § 12), commit lockfiles or secrets, suppress type errors, leave empty exception handlers, or edit generated files by hand.

## Submodules

Commit inside the submodule's own repository first (submodules land in detached HEAD — check out the branch `.gitmodules` declares), push there, then record the new pointer in the hub. One submodule per PR; never bundle. The registry (`_data/projects.yml`) and `.gitmodules` must agree on paths, URLs and branches — read them, never assume `main`. The full workflow is [docs/SUBMODULES.md](docs/SUBMODULES.md).

The MkDocs site belongs to `projects/README/`; paths such as `projects/README/docs/scripts/` are aggregated copies of other submodules, so edit the original sources, never those copies.

## Standing rules for workflows and agents

The full rules, each with the incident behind it, are in [docs/STANDING-RULES.md](docs/STANDING-RULES.md); read the one that matches what you are changing. In one line each:

- **Flow first (constitution § 36):** at most 5 open PRs in a spoke, 15 in the hub, 60 fleet-wide (`python3 tools/flow.py gate --repo OWNER/REPO` before an agent opens one); an ungated green PR is merged by an agent (`tools/dash prs plan merge --agent-mergeable`); no new amendment, scheduled workflow or agent until 2027-01-31 (drift check (w)).
- No bare `git push` to a protected branch (use `publish-data`); prefer `needs:` over `workflow_run`; a PR check never reads the whole fleet; every CI failure is explained on its PR by `pr-review.yml`.
- A PR that must run CI is opened with `FLEET_TOKEN`; a fleet-wide secret is written hub-first; no hub cron on the hour, and every hub `schedule:` is in `_data/fleet.yml`.
- AI runs in a local session first; every agent is registered in `_data/agents.yml` and measured (§ 29); a harness follows `harnesses.standard`, and a kit copy is changed in the kit.
- Every scheduled loop has a `vars.<NAME>_ENABLED` switch; Actions cost comes from the billing meter; a spent usage window is capacity, not a defect; Claude auth is OAuth-only with a `--max-budget-usd` cap.
- Work is tracked on Fleet project #14 (§ 10); GitHub write-back goes only through § 11; fan-outs are dry-run, PR-only and additive; agents open PRs and never merge a gated one.

## The loops and surfaces

Every loop and operator surface (the scheduled workflows, the `tools/dash` subcommands, the consoles), with what it does and its doc, is one table in [docs/LOOPS.md](docs/LOOPS.md). Read its row before changing a loop or a surface, and add a row there for a new one. For what waits on Amr across the fleet, call `tools/dash decisions` (MCP `decision_queue`) instead of sweeping repos.

## Gotchas

The full list is in [docs/STANDING-RULES.md](docs/STANDING-RULES.md#gotchas). The ones that bite most: the site is served under `/bamr87/`, so links go through `basename` and `asset()`; the fleet is many compose projects sharing `fleet-net`, never one `include:`; shared surface code lives in `tools/fleetcore/`; local sessions run zsh on macOS (quote globs, no bare `echo ====`, no `timeout`); wait with `run_in_background`, never `sleep`; search the `fleet` MCP index before grepping, and read a fleet document by section with `readme-context-engine` (`search_context`, `get_doc`).

## Fleet context

This is the hub. It owns the fleet's standards (`docs/specs/`, including the documentation framework [DOCS.md](docs/specs/DOCS.md)), the kits that seed them, and the vendored payloads it holds byte-identical across the fleet (`tools/unwrap-prose.py`, `tools/schema_lint.py`, `tools/docs_index.py`, the feedback widget; drift check (i)). The fleet's documentation is reviewed in one place by the README submodule's survey ([`context/reports/docs_review.md`](https://github.com/bamr87/README/blob/main/context/reports/docs_review.md)).

## Standard deviations

Declared in `.github/sdlc.yml` `deviations:` (the hub's SDLC profile, UPS-WORK-01):

- UPS-REPO-21 waived until 2027-04-01: the hub's public interface (reusable workflows + checker) versions by hand-cut major tags (`v1`, `v2`) per `docs/WORKFLOW-VERSIONING.md`, and `CHANGELOG.md` is maintained with those cuts rather than by release-please.

## Agent roles (constitution § 26)

Claude Code executes every software change and console job; Grok bots set direction (constitution, amendments, PRD, features, roadmap) and hand execution off through a Fleet issue; only Amr ratifies, by merging. Each PR body carries `Governed by:`. The full table and the handoff contract are in [docs/STANDING-RULES.md](docs/STANDING-RULES.md#agent-roles-constitution--26).

## Governance

Read [`docs/constitution.md`](docs/constitution.md) before changing anything: it is the highest-precedence rule set here and wins over this file when they disagree. It changes only through a numbered record in [`docs/amendments/`](docs/amendments/), ratified by the maintainer merging the PR; agents propose, never merge. Every user-facing feature has a stable id in [`docs/features/features.yml`](docs/features/features.yml) with `status`, location and the PRD requirement ids it serves; the PRD's "Feature catalog" block is generated from it (`python3 <bamr87/bamr87>/tools/governance_lint.py prd-sync . --write`; check with `… check .`). Never hand-edit that block or `CHANGELOG.md`.
