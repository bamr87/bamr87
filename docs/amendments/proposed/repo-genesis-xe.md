<!-- kit: governance v0.1.0 -->
# NEW — Repo genesis: every new repository gets a foundation run on XE

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-16
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-16 (t716u): "for new repos like this, there should be a harness/job that gets kicked off to deploy Agents to review/analyze the foundation, and/or continue to build the foundation with all templates, schemas, issues, project plans, etc. this should be the main process going forward, and it should purely be done by xe's local platform with Anthropic API's to orchestrate and validate."
- **Ratified by:** (blank until merged)
- **Affects:** constitution § 38 (new); extends § 10.8, § 10.9, § 11, § 13, § 16, § 17, § 22, § 26, § 29, § 30 and § 31; feature `HUB-NEW:repo-genesis`; requirement `FR-NEW:repo-genesis-run`
- **Supersedes:** none
- **Related:** epic [#1349](https://github.com/bamr87/bamr87/issues/1349) (N1 [#1350](https://github.com/bamr87/bamr87/issues/1350)); Claude Code work order [#1363](https://github.com/bamr87/bamr87/issues/1363); XE local AI epic [#1196](https://github.com/bamr87/bamr87/issues/1196); rebuild sandbox epic [#1292](https://github.com/bamr87/bamr87/issues/1292) (shares the sandbox, mini-SWE-agent and Inspect AI); fleet CI/CD epic [#1178](https://github.com/bamr87/bamr87/issues/1178); pilot repository [bamr87/pandoc-forge](https://github.com/bamr87/pandoc-forge) (epic [#1333](https://github.com/bamr87/bamr87/issues/1333)); hub #1047 (the hold on new scheduled cloud spend); amendment [0008](../0008-harness-prior-art-research.md) (prior art); [0016](../0016-fleet-design-consistency.md) (warn-then-fail); [0033](../0033-onprem-compute.md) (on-premise compute); ADR [0025](../../adr/0025-one-orchestration-plane.md) (one orchestration plane)

## Context

A new fleet repository starts empty or half-scaffolded and reaches the fleet's standards only when someone remembers to fan out each kit, write the PRD and feature catalog, file the first issues and add it to Project 14. bamr87/pandoc-forge, created on 2026-12-16, is the latest example: its foundation is being built by hand in one Claude Code session. The hub already has the pieces that judge a foundation (`tools/conformance.py`, the governance and schema lints, AIEO), the pieces that deliver one (the kits and `tools/fanout.sh`), and an on-premise node that can run local models and sandboxes (§ 30, epic #1196). Nothing connects them, and nothing starts when a repository is created.

Amr asked on 2026-12-16 for that connection to be the main process going forward, run only on XE's local platform, with the Anthropic API orchestrating and validating.

### Needs assessment

- **Trigger:** know within minutes that a repository was created under bamr87 or a listed organization, with no public endpoint required on XE.
- **Audit:** a deterministic, $0 gap list against the standards the fleet already enforces, so no model invents the standard.
- **Build-out:** generate the missing files and plans, mostly with local models, in a sandbox that holds no credential.
- **Validation:** a stronger model than the writer checks every diff before anything is filed.
- **Control:** dollar ceilings Amr sets, a kill switch, run records, traces, and nothing filed except draft PRs and held issues.

### Build-vs-adopt (surveyed 2026-12-16)

| Need | Option | Decision |
| --- | --- | --- |
| Trigger | GitHub `repository` webhook, `created` action | Not available on a personal account: GitHub delivers it to organizations, businesses and GitHub Apps only. **Later option** for the organizations, or through a GitHub App installed on all repositories (`installation_repositories`), behind the existing tunnel. |
| Trigger | Polling the REST API from XE (`GET /user/repos?sort=created`, `GET /orgs/{org}/repos`) on a console schedule | **Adopt for phase 1**: works for the personal account and the organizations, needs no inbound endpoint, and is idempotent with a seen-list. |
| Trigger | `create` event | Rejected: it fires for branches and tags inside an existing repository, not for new repositories. |
| Foundation audit | `tools/conformance.py`, governance, schema, projects and feature-index lints, AIEO | **Adopt** (already the fleet's standard). Genesis adds only a gap-list output schema. |
| Templates | Hub kits under `templates/` with `tools/fanout.sh` and `tools/instance_kit.py` | **Adopt**: versioned, stamped and PR-only already. |
| Templates | Copier | Not now. It can update an existing project from a template, which the kits already do with VERSION stamps. Moving the kits to Copier would be its own standard change. |
| Templates | Cookiecutter; GitHub template repositories | Rejected as the main mechanism: both are one-shot at creation and cannot audit or finish a repository that already exists. |
| Templates | Backstage software templates | Rejected: a separate Node portal that duplicates the harness console (ADR 0005, ADR 0025). |
| Orchestration and validation | Claude Agent SDK (Python) on the Anthropic API | **Adopt**: subagents, hooks, tool allowlists, `max_turns` and a per-session `max_budget_usd`, which map directly onto § 29 and the caps here. |
| Local generation | mini-SWE-agent on a local model | **Adopt**: small, shell-only, already chosen for the rebuild sandbox (#1292), and bounded by the container per § 30.6 (b). |
| Evals | Inspect AI | **Adopt**: already the eval runner chosen in #1292; one eval task per stage output. |
| Agent platforms | OpenHands | Rejected: a heavy runtime that expects a Docker socket and its own server, which conflicts with the rootless-Podman, no-credential sandbox. |
| Agent platforms | Aider | Not adopted: built for interactive pair programming; mini-SWE-agent covers the batch case. |
| Local serving | Ollama with ROCm | **Adopt**: already running on XE (qwen3-8b-cc and others). |
| Local serving | llama.cpp server | **Fallback**, for grammar-constrained JSON output and GGUF models Ollama does not serve well. |
| Local serving | vLLM on ROCm | Not now: consumer RDNA4 (gfx1201) support is still settling and 16 GB leaves little headroom; revisit under #1196. |
| Observability | OpenTelemetry collector and Phoenix (OpenInference instrumentation) | **Adopt**: the existing stack. |

**Build:** a thin genesis orchestrator in the hub (`tools/genesis/`): the detector, the stage runner, the gap-list and plan schemas, the run record, the console operation, the switch and budget entries, and the filer glue. Everything else is adopted.

## Amendment

Add to `docs/constitution.md`:

> ## 38. Repo genesis: every new repository gets a foundation run on XE
>
> _(amendment `repo-genesis-xe`, numbered at merge — see the [amendment log](amendments/README.md); follows § 35 on `main`, proposed § 36 (PR [#1288](https://github.com/bamr87/bamr87/pull/1288)) and proposed § 37 (PR [#1348](https://github.com/bamr87/bamr87/pull/1348)), so this is § 38 and may be renumbered if merge order changes; extends § 10.8, § 10.9, § 11, § 13, § 16, § 17, § 22, § 26, § 29, § 30 and § 31; feature `HUB-NEW:repo-genesis`; requirement `FR-NEW:repo-genesis-run`; epic linked in the pull request)_
>
> 1. **The standard process** — every repository created under `bamr87` or an organization the hub lists in `hub.owners` gets a **genesis run**: a harness job that audits the repository's foundation against the hub's standards and kits and then builds out what is missing (agent docs, PRD, feature catalog, constitution and amendments log, the kits under `templates/`, schemas, the § 31 about section, the § 16 AI-ready layer, a first set of issues and a Project 14 plan). Forks, archived repositories, external upstreams and a repository that opts out (topic `no-genesis` or `genesis: skip` in `_data/projects.yml`, with a reason) are exempt. An existing repository may get a genesis run on request, in audit mode by default.
> 2. **Where it runs** — the run executes on the XE node (`x870e`, § 30) and nowhere else: no hosted runner, no Mac. It is registered, scheduled and stopped through the harness console (ADR 0025), like every other loop. While XE is offline the run waits; it does not fall back to another host.
> 3. **Who does what** — local models on XE do the bulk work: generating files, first-pass review and the eval runs. The Anthropic API, through the fleet's own Anthropic keys, does the three things a local model is not yet trusted to do (§ 30.3): it **plans** the run from the gap list, **orchestrates** the stages and escalations, and gives the **final validation** of every diff and issue set before anything is filed. A model never validates its own output (§ 30.6 (d)).
> 4. **Stages** — (a) detect the new repository; (b) take a read-only snapshot; (c) audit it with the hub's deterministic checks (`tools/conformance.py`, governance, schema and feature-index lints, the AIEO `ai-ready` check), producing a machine-readable gap list; (d) plan; (e) generate, in the sandbox; (f) validate, deterministic checks first, then evals, then the Anthropic validator; (g) file; (h) record and report. Each stage writes its output to the run record, so a run can be inspected and resumed.
> 5. **Pull requests and issues only** — a genesis run changes a repository only through pull requests opened as drafts, and records further work only as issues labelled `agent:hold`. It never merges, approves, releases, closes, force-pushes, pushes to a default branch, or changes settings, branch protection, variables or secrets. It never adds `agent:ready`. A separate filer holds the GitHub credential and opens what the run proposes (§ 11.8); each pull request says which models and runner wrote and validated it and carries a `Governed by: § 38` line.
> 6. **Sandbox** — generation and evals run in rootless Podman on XE as an unprivileged user, with no credential of any kind and no network beyond the local model server (§ 30.6 (c)). Only the orchestrator container holds an Anthropic key, and only the filer holds a GitHub token. No key, token or secret appears in a prompt, a log, a trace or a run record.
> 7. **Budgets the maintainer sets** — every run has a per-run Anthropic spend ceiling, and genesis has a monthly ceiling, both in `_data/fleet.yml` `budget:`, plus turn, wall-clock, pull-request and issue caps per run. Until the maintainer sets the two dollar values, the genesis switch stays off. At a ceiling the run stops, files what it has validated as drafts, and records the stop; it is never extended automatically. Anthropic spend is real metered spend and is reported as such; local-model work reports $0 metered spend and its energy (§ 10.7, § 30.4). This section is the maintainer's decision, for genesis only, on the hold on new scheduled cloud spend (hub #1047); it does not lift that hold for anything else.
> 8. **Kill switch and registration** — genesis has a § 17 switch (global and per repository), is a registered agent with run records (§ 29) and has a local entry point (`tools/dash genesis`). One console action stops every running genesis job.
> 9. **Observability** — every stage emits OpenTelemetry traces and metrics to the fleet's collector, with model calls traced in Phoenix; the run record links the trace. Grok bots observe runs and relay to the maintainer what needs him; they do not execute the run's software changes (§ 26).
> 10. **Ownership** — **Fleet Ops** operates genesis: the schedule, the runs, triage of what a run files, and relaying results. **Platform Architect** owns the standard: what a complete foundation is, the gap-list schema, the mapping from checks to kits, and changes to this section. Claude Code implements the harness and its changes (§ 26). The maintainer sets the caps, releases holds and merges.
> 11. **Prior art and phases** — the build-vs-adopt record and phase plan live in `docs/GENESIS.md` (§ 10.8). Phase 1 runs on new repositories only; an audit-mode sweep of existing repositories is a later phase the maintainer starts. Every check genesis adds to conformance is warn-only per repository until that repository's genesis pull request lands, then a hard failure (amendment 0016).
> 12. **The repository cap still holds** — genesis never creates a repository. It runs on repositories that already exist and counts nothing new against § 22.
>

## Consequences

- New repositories get their foundation from one governed run instead of by hand. The first is bamr87/pandoc-forge, in audit mode first, since its scaffold is still being built.
- Claude Code implements phase 1 from the work order once Amr releases the hold (§ 26). Deploying it to XE is an approved deploy step (§ 10.5) and waits for XE to be online.
- Two dollar values must be set by Amr before the switch can be turned on: the per-run Anthropic ceiling and the monthly genesis ceiling. The work order proposes defaults; it does not set them.
- Fleet Ops adds genesis to its operating duties, and Platform Architect owns the standard, the gap-list schema and future amendments to § 38.
- Follow-ups in the same epic: `docs/GENESIS.md`, the feature-catalog entry and PRD requirement (numbered at merge), the `_data/agents.yml` registration, conformance checks for genesis coverage (warn-only first), and a later audit-mode sweep of existing repositories.
