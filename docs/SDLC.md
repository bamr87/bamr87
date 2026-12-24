# SDLC

> The manual page for how a change moves through the fleet from an idea to running software: the lifecycle and its gates, the definitions, the policy with the rule behind each line, the same process on GitHub and in the Harness Console, and a runbook for every routine task.

This page covers the hub (`bamr87/bamr87`) and every repository in the registry ([`_data/projects.yml`](../_data/projects.yml)). It adds no rule. Each statement names the document that owns it, and where this page and that document disagree, the document wins and this page is fixed in the same pull request. A repository's own `AGENTS.md` and constitution are more specific than the hub's and win inside that repository; what a repository does differently is declared in its `.github/sdlc.yml`.

Reviewed against `main` at `fe0d3d5c` on 2026-12-12. The screenshots were taken that day: GitHub pages signed out, console pages from a read-only review copy of the console started from a worktree at that commit (GitHub writes switched off, which the banners in them say).

## Synopsis

```text
direct → capture → triage → build → verify → propose → check → review → merge → land → release → deploy → operate
```

```bash
tools/dash status                                   # submodules, registry and drift at a glance
tools/dash issues --print                           # the issue queues the pipeline will take next
python3 tools/focus.py --run                        # every check this change owes, run together
tools/check-drift.sh                                # the hub gate CI runs (bash 4 or newer)
gh pr create --draft                                # propose; fill in the repository's pull-request template
tools/dash prs ready --pr owner/repo#123            # what is left before this pull request merges
tools/dash decisions                                # what waits on the maintainer, fleet-wide, in one call
tools/dash prs --who amr                            # the pull requests that wait on the maintainer
tools/dash conflicts sweep                          # resolve merge conflicts up the tiers; never merges
tools/dash switches list                            # every loop's kill switch against its live variable
tools/dash loop list                                # the loops whose agent step can run locally
tools/dash weekly close                             # Friday's close-out (prepare on Saturday, plan on Sunday)
tools/dash console                                  # the Harness Console on http://127.0.0.1:4001
```

## How to read this page

When two documents disagree, the higher one wins ([constitution § 3](constitution.md)):

1. [`docs/constitution.md`](constitution.md) and its ratified amendments in [`docs/amendments/`](amendments/README.md).
2. [`AGENTS.md`](../AGENTS.md): how to work here.
3. [`PRD.md`](../PRD.md): what the product must do (`FRn`, `NFRn`).
4. [`docs/features/features.yml`](features/features.yml): what it does today (`HUB-NNN`).
5. ADRs in [`docs/adr/`](adr/README.md) and the specs in [`docs/specs/`](specs/README.md).
6. Code, tests and generated files.

This page sits below all of them. In the specs, MUST means the conformance gate fails without it, SHOULD warns and needs a recorded deviation, and MAY is a recommended pattern ([specs/README.md](specs/README.md)). "The maintainer" is Amr. "An agent" is any AI session or loop step. Dollar figures for AI work anywhere in the fleet are API-equivalent (estimate) unless they are metered spend (constitution § 10.7).

## The lifecycle

| # | Stage | What happens | The record it leaves | The gate |
| --- | --- | --- | --- | --- |
| 1 | Direct | A rule, a requirement or a hard-to-reverse decision is proposed | An amendment, a PRD requirement, a roadmap entry or an ADR | Only the maintainer's merge ratifies an amendment (§ 8); an ADR is accepted by its merge, after a second read if an agent merges it (§ 12.8) |
| 2 | Capture | Work becomes an issue; multi-phase work becomes an `epic` with ordered sub-issues | A GitHub issue with one type label, on the Fleet project | The issue form (UPS-WORK-09) |
| 3 | Triage | Priority, size and state are set; a person may pin the order | Labels, project fields, `_data/work_queue.yml` | The handoff contract: checkbox acceptance criteria, an owner repo, a size |
| 4 | Build | A short-lived branch carries the change, its tests, its docs and its fragments | Conventional Commits on `<type>/<slug>` | README-first, the SCHEMA protocol, no number picked in a pull request |
| 5 | Verify | The author runs the checks the change owes and, for a visible change, uses the product | Passing checks, an evidence bundle under `test/evidence/<slug>/` | `tools/focus.py`, `tools/check-drift.sh`, the scenarios |
| 6 | Propose | A pull request, a draft until it is finished | The pull-request template: the Definition of Done in a fleet repository; the governance trace and evidence sections in the hub | A Conventional title; `Governed by:` (§ 28.4, warn-only) |
| 7 | Check | CI runs; one sticky comment explains every failure and what is left | Check runs, the `fleet:pr-review` comment | The required checks; an eval regression fails (§ 13.2) |
| 8 | Review | The review gate, the second read and the completeness review are applied | `needs-amr`, review threads, a recorded second read | § 12.3, § 12.8, § 15.5 |
| 9 | Merge | A merge commit lands the change on `main` | The merge commit | Mergeable under § 12.1; an agent merges only what is not gated |
| 10 | Land | `main` assigns ids, compiles fragments, regenerates main-only files and records ratifications | `chore(jev): …` commits, numbered records | `jev-number.yml`, serialized on `main` |
| 11 | Release | release-please turns commits into a version, a changelog and a release pull request | `vX.Y.Z` tag, GitHub Release, `CHANGELOG.md`, a published package | The release pull request is the maintainer's merge |
| 12 | Deploy | The site publishes; images are promoted by digest; infrastructure is planned, then applied | Pages deployment, an image digest per environment | The site publishes from `main` on its own; an infrastructure apply, a setting, a secret and any change to the maintainer's machines wait for the maintainer (§ 4, § 10.5, § 32) |
| 13 | Operate | Scheduled loops read the fleet, file work and measure themselves | Committed snapshots in `_data/`, issues, draft pull requests | Every scheduled or AI-calling loop must have a kill switch (§ 17.1) and every agent a registry entry with its cap (§ 29.1); the loops still without a switch are recorded in `_data/fleet.yml` `switches:` |

The loop closes at stage 13: the scout, the doctor, the PM review and the weekly routine file what they find as issues, which enter at stage 2.

Where each stage is done:

| Stage | On GitHub | In the console | From a terminal |
| --- | --- | --- | --- |
| Direct | A pull request adding `docs/amendments/proposed/<slug>.md`, `docs/adr/NNNN-slug.md` or `_data/roadmap.d/<slug>.yml` | Fleet → Roadmap (`/roadmap`) | `python3 -m tools.jev number plan`; `/future-features <idea>` in Claude Code |
| Capture, triage | Issues, labels, the Fleet project | Fleet → Inbox (`/inbox`), Harnesses → Work board (`/work`), Fleet → GitHub Projects (`/gh-projects`, read-only) | `tools/dash issues --print`, `tools/dash projects inventory` |
| Build, verify | A branch and its commits | Fleet → Projects (`/projects/<name>`), Fleet → Features (`/features`) | `python3 tools/focus.py --run`, `tools/dash verify` |
| Propose, check | The pull request, its Checks tab and its sticky comment | Fleet → PR queue (`/prs`), one pull request in the drawer | `tools/dash prs ready --pr owner/repo#n` |
| Review, merge | Labels, review threads, the merge button | PR queue → Decide; Overview → Waiting on you | `tools/dash decisions`, `tools/dash prs --who amr`, `gh pr merge … --merge` |
| Land, release | Actions → `jev-number.yml`; the release pull request | Harnesses → Workflows (`/workflows`), Operate → Jobs (`/jobs`) | `python3 -m tools.jev number plan`, `tools/fanout.sh --kit sdlc` |
| Deploy | Actions → `build-dash.yml`; Environments | Operate → Operations (`/ops`) | `tools/dash infra plan`, `tools/dash cloud status` |
| Operate | Actions schedules, repository variables | Harnesses → Loops, Switches, Schedules, Agents, Health | `tools/dash switches`, `tools/dash loop`, `tools/dash weekly` |

## Definitions

### Ready, done, mergeable

**Ready (an issue an agent may implement).** The issue carries `agent:ready`, and its handoff passes: at least one checkbox acceptance criterion (the checkboxes under an `Acceptance criteria`, `Definition of done` or `Done when` heading, or every checkbox when there is no such heading), an owner repository, a size label, and no gap only a person can close; a readiness score below `issue_pipeline.readiness.min_score` keeps it at intake ([ISSUE-PIPELINE.md](ISSUE-PIPELINE.md#contracts-between-tiers)). Check one with `tools/dash issues handoff check --repo R --issue N`.

**Done (a change).** The fleet Definition of Done is the block the community kit's pull-request template carries between `<!-- fleet-dod:start v1 -->` and `<!-- fleet-dod:end -->`, which a fleet repository carries itself or inherits from its owner's `.github` repository: a Conventional title, CI green, tests, docs and features updated, `AGENTS.md` updated, an ADR if the change is hard to reverse, the backlog of record updated, and a clean diff with no secrets (UPS-WORK-03, [specs/WORK.md](specs/WORK.md)). The hub's own template is not the kit's and has no such block (see _Known differences_). In the hub a change is done when `tools/check-drift.sh` is green, the focused tests for what was touched pass, the nearest `README.md` and `SCHEMA.md` say what changed, and every generated projection the change affected has been regenerated ([`AGENTS.md`](../AGENTS.md)).

**Done (a pipeline issue).** Tier 3 posts one verdict per acceptance criterion, each `met` with evidence (a test id, a run URL or a line anchor), and `tools/dash issues verdict check` passes; only then is the pull request marked ready and the issue moved to `agent:done`.

**Mergeable (a pull request).** All five hold, rechecked against live GitHub state immediately before the merge: every required check is green, every required review is satisfied, there is no conflict with the base, the review gate has passed wherever it applies, and the second read is done wherever § 12.8 asks for one (constitution § 12.1).

### Glossary

| Term | Meaning | Owner |
| --- | --- | --- |
| ADR | A record of one hard-to-reverse decision, `docs/adr/NNNN-slug.md`; its merge accepts it, after a second read if an agent merges it | [adr/README.md](adr/README.md), constitution § 12.8 |
| Amendment | A numbered, append-only record of a change to the constitution; ratified only by the maintainer merging it | constitution § 8 |
| Backlog of record | The one place a repository's work items live: GitHub Issues with the fleet labels, unless `.github/sdlc.yml` declares a linted file | UPS-WORK-02 |
| Brake | A label that stops automation: `agent:hold` (nothing touches the issue) and `human-review` (the pull request is left a draft for a person) | [ISSUE-PIPELINE.md](ISSUE-PIPELINE.md#the-two-human-brakes) |
| Conformance | Whether a repository meets the Universal Project Standard; `tools/dash spec check <path>` | [specs/CONFORMANCE.md](specs/CONFORMANCE.md) |
| Deviation | A waived SHOULD row, recorded in `.github/sdlc.yml` `deviations:` and under `## Standard deviations` in `AGENTS.md`; a MUST row cannot be waived | [specs/WORK.md](specs/WORK.md) |
| Drift | A registry, a generated file or a standard that no longer matches its source; `tools/check-drift.sh` is the gate | [DASH.md](DASH.md) |
| Epic | An issue labelled `epic` with one linked sub-issue per phase, each with scope, acceptance criteria and guardrails | constitution § 10.2 |
| Evidence bundle | Screenshots at two or more viewports, `report.json` and a README under `test/evidence/<slug>/` | [VERIFICATION.md](VERIFICATION.md) |
| Fan-out | A kit pushed from the hub into fleet repositories as pull requests: a dry run by default, PR-only and additive | [STANDARDS.md](STANDARDS.md) |
| Feature index | `features/features.yml`: every user-facing capability with a stable id, status, location and the requirement ids it serves | UPS-QA-50, UPS-WORK-15 |
| Fragment | A one-file entry a pull request writes in place of a numbered row (`HUB-NEW`, `FF-NEW`, `**Number:** NEW`); numbered on `main` | [JEV.md](JEV.md) |
| Gate (review gate) | The rule that a pull request waits for the maintainer; shown as the `needs-amr` label and the project status _Needs Amr_ | constitution § 12.3–12.4 |
| Governance trace | The `Governed by:` line in a pull-request body that names the amendment or requirement the change serves | constitution § 28.4 |
| Harness | Everything around a model that makes an agent: guides, sensors, the loop, memory, permissions and budgets, observability | [HARNESS.md](HARNESS.md) |
| Hub, spoke | The hub is `bamr87/bamr87`; a spoke is a registry repository, a submodule under `projects/` | [SUBMODULES.md](SUBMODULES.md) |
| JEV | The hub's harness-level agent logic engine: numbering at merge, conflict tiers, loop step specs, harness refinement | [JEV.md](JEV.md) |
| Kill switch | What a loop checks before working, usually a `vars.<NAME>_ENABLED` repository variable (a few loops read a `_data/fleet.yml` key instead); its state of record is `_data/fleet.yml` `switches:` | constitution § 17 |
| Kit | A versioned set of files under `templates/` that seeds a standard into a repository | [`templates/`](../templates/README.md) |
| Loop | A scheduled or dispatched workflow (or local job) that reads the fleet and files work | [ORCHESTRATION.md](ORCHESTRATION.md) |
| Main-only file | A fully generated file (`CATALOG.md`, `docs/README.md`) regenerated only on `main`; CI fails a pull request that edits it | [JEV.md](JEV.md#main-only-generated-files) |
| Plan, apply | The shape of a console write to GitHub Projects, issues and pull requests: a preview with a `plan_id`, then an apply that needs `confirm=true` and refuses if the target moved. The console's other GitHub writes take the OPS remote-write path: a dry run first, then only the reviewed bytes, behind a confirm | constitution § 11.4, § 11.8 |
| Ratification | The maintainer's merge of an amendment or a PRD change; recorded afterwards by the `ratify` job, which also records an ADR's acceptance | constitution § 4, § 8 |
| Registry | `_data/projects.yml`, the list of fleet projects; `.gitmodules` must agree with it | constitution § 2 |
| Release pull request | The pull request release-please keeps open with the next version and changelog; merging it tags and publishes | [RELEASES.md](RELEASES.md) |
| Risk tier | Low runs alone, medium runs with an audit record, high waits for the maintainer; irreversible, external and money actions start high | constitution § 13.6 |
| Scenario | A replayable user path (`verify/scenarios/*.yml`) a runner and an agent both execute | [VERIFICATION.md](VERIFICATION.md) |
| Second read | A read of the whole diff by someone who wrote none of it, recorded on the pull request, required before an agent merges certain changes | constitution § 12.8 |
| SDLC profile | `.github/sdlc.yml`: a repository's type, tier, backlog mode, modules, ADR path, release type and deviations | UPS-WORK-01 |
| Standing approval | An agent applying a reversible pull-request action without a confirm on that plan; built, and switched off | [PR-QUEUE.md](PR-QUEUE.md#standing-approval) |
| Tier | A rung of cost and autonomy: the issue pipeline's intake, implement and complete; JEV's script, small model, larger model, human | [ISSUE-PIPELINE.md](ISSUE-PIPELINE.md), [JEV.md](JEV.md) |
| UPS | The Universal Project Standard: the requirement rows (`UPS-<AREA>-NN`) every fleet repository is built to | [specs/README.md](specs/README.md) |

### Labels

| Group | Labels | Meaning |
| --- | --- | --- |
| State | `agent:queued`, `agent:ready`, `agent:blocked`, `agent:in-pr`, `agent:done` | Where an issue is in the pipeline; the stage is derived from these on every run |
| Brake | `agent:hold`, `human-review` | Excluded from every tier; or finished and left a draft for a person |
| Type | `bug`, `feature`, `docs`, `chore`, `ci`, `refactor`, `test`, `security`, `question` | Exactly one, applied by the issue form |
| Priority, size | `P0`–`P3`; `size:xs`, `size:s`, `size:m`, `size:l`, `size:xl` | Set at triage; `security` and `size:xl` force assisted autonomy |
| Gate | `needs-amr`; `agent:hold`, `blocked` | The pull request or issue waits for the maintainer |
| Structure | `epic` | Multi-phase work with ordered sub-issues |
| Evidence | `verify`, `skip-evidence` | Ask for the agent verification pass; waive visual evidence with a reason in the body |
| Review | `review`, `major` | Ask for the AI review; treat the pull request as a major change |
| Trace | `direction-setting`, `executor:claude-code`, `trace-exempt` | A Grok bot's direction pull request; a handoff to Claude Code; a maintainer's waiver of the trace |
| Automation | `jev:needs-human`, `jev-ratify`, `ai-scout`, `autorelease: pending` | A conflict JEV could not resolve; a ratification-record pull request; a scout proposal; an open release pull request |

The state, type, priority and size labels are defined in `_data/fleet.yml` `issue_pipeline.labels`; `tools/dash issues --sync-labels` previews creating each of them in every repository, and `--apply` creates them. The gate labels are in `decisions.labels`, the evidence labels in `verification.labels`, and the rest where the loop or the constitution section that uses them defines them.

### Project fields

The Fleet project is [user project #14](https://github.com/users/bamr87/projects/14). Every item carries Status, Priority, Area and Repo, plus Feature ID and PRD req when it changes a feature or a requirement. Status moves Inbox → Triaged → Ready → In progress → In review → Done, with Blocked and Won't do, and a gated item goes to _Needs Amr_ where the project has that option, else to Blocked (§ 12.4). Labels mirror the fields, and the project wins on a conflict (constitution § 9, [PROJECTS-FRAMEWORK.md](PROJECTS-FRAMEWORK.md)).

## Policy

Each row is a rule that is already ratified; the last column is where it is written and changed. Many fleet-wide checks roll out warn-only, per repository, until that repository's fan-out pull request lands (for example § 15.7, § 17.6, § 24.8, § 28.4, § 32.7 and the UPS rows marked `rollout: warn`), so a rule can be ratified and not yet gate a given repository.

### Authority

| Rule | Source |
| --- | --- |
| The maintainer ratifies amendments, PRD changes and releases by merging; only the maintainer changes settings, secrets and branch protection | constitution § 4, § 8 |
| Claude Code executes every software change and every console job; Grok bots set direction (constitution, amendments, PRD, features, roadmap, research) and hand work off as a Fleet issue with a goal, acceptance criteria and constraints | constitution § 26, § 28 |
| An agent never merges a gated pull request, pushes to a default branch, force-pushes, changes settings or prints a secret; an unknown is written **TBD**, never invented | constitution § 4 |
| If Claude Code is unavailable or out of budget, the work stops until the maintainer approves another path | constitution § 28.6 |
| Automation comments as `github-actions[bot]` or the fleet app, never under the maintainer's account, and an automated review never approves | constitution § 19.5 |

### Work

| Rule | Source |
| --- | --- |
| Every feature, fix, audit and plan is an issue or pull request on the Fleet project, with Status and Priority set | constitution § 9, § 10.1, § 10.4 |
| Each repository has exactly one backlog of record; other planning files hold no item lists and link to it | UPS-WORK-02, UPS-WORK-11 |
| Multi-phase work is an `epic` with one sub-issue per phase; order phases with `Blocked by #n` on the sub-issues | constitution § 10.2, [ISSUE-PIPELINE.md](ISSUE-PIPELINE.md) |
| Cross-repository initiatives live in `_data/roadmap.yml` (`FF-NNNN`), never in a per-repository planning file | UPS-WORK-11 |
| A new harness, loop or console surface records a needs assessment, a prior-art survey and a build-or-adopt decision before it is built | constitution § 10.8 |

### Change

| Rule | Source |
| --- | --- |
| `main` is the only long-lived branch; every other branch is short-lived and its prefix says what made it | [BRANCHING.md](BRANCHING.md), UPS-QA-35 |
| Nothing is pushed to `main`; every change arrives by pull request. The sanctioned exceptions go through `publish-data`: the data snapshots the loops publish, the daily submodule pointer bumps, and JEV's numbering and compile commits | [BRANCHING.md](BRANCHING.md) |
| Commits and pull-request titles are Conventional Commits (`feat fix docs style refactor test chore perf ci`) | [`AGENTS.md`](../AGENTS.md), UPS-WORK-03 |
| A pull request never assigns a sequential id; it writes a fragment and `main` assigns the number | constitution § 2, amendment 0002 |
| A generated file is regenerated, never hand-edited or hand-merged; main-only files are not edited in a pull request | constitution § 2, amendment 0004 |
| A change inside a submodule is committed and pushed in its own repository first, then the hub records the pointer; one submodule per pull request | [SUBMODULES.md](SUBMODULES.md) |
| A file added, removed or renamed updates the nearest `SCHEMA.md` in the same change; read the nearest `README.md` before a change and update it after | constitution § 2, [`AGENTS.md`](../AGENTS.md) Conventions |
| Dependencies are always latest: no exact pins, no ceilings, no committed lockfiles; Actions ride major tags | [DEPENDENCIES.md](DEPENDENCIES.md), UPS-QA-40 |
| Reusable workflows and composite actions are referenced at `@vMAJOR`, `@vX.Y.Z` or a full SHA, never `@main` | UPS-WORK-10 |
| Secrets are never printed, logged or committed; `_data/` is public and names secrets without holding them | constitution § 2 |
| Markdown is one paragraph per line | UPS-DOC-07 |

What a change owes in the same pull request (constitution § 6):

| The change | Also in that pull request |
| --- | --- |
| A typo, a docs fix, a refactor nobody can see | A Conventional Commit title |
| A new or changed user-facing feature | `docs/features/features.d/<slug>.yml` with `id: HUB-NEW` |
| A new or changed requirement | That fragment's `prd_new:` with a slug key |
| A hard-to-reverse technical decision | An ADR in `docs/adr/` |
| A change to the constitution | `docs/amendments/proposed/<slug>.md` with `**Number:** NEW`, and the edit it describes |
| A new `tools/dash` subcommand, loop, gate, scenario, site or submodule | Its `.vscode/launch.json` entry and its `.vscode/README.md` line (§ 20) |
| A new scheduled or AI-calling workflow, or another new agent | Its kill switch (§ 17); its `_data/agents.yml` entry if it is an agent (§ 29.1); its row in `_data/fleet.yml` `schedule:` if it is a hub workflow with a `schedule:` ([`AGENTS.md`](../AGENTS.md)) |
| A change to a user interface a guide shows | The guide's screenshots, re-captured (§ 24.6) |

### Quality

| Rule | Source |
| --- | --- |
| Every pull request passes the checks the repository's guide names; in the hub those are the nine gates of constitution § 7 | constitution § 7 |
| A fleet repository's `ci.yml` is a thin caller of the hub's `standard-ci.yml` at a pinned ref | UPS-QA-20 |
| Tests and docs are part of the change, not a follow-up | [ISSUE-PIPELINE.md](ISSUE-PIPELINE.md), UPS-WORK-03 |
| A major pull request lists its tests and links the green run of its head commit; a frontend pull request carries before and after screenshots at two or more viewports, or `skip-evidence` with a reason | constitution § 15 |
| A guide that tells a reader to click, navigate or configure ships screenshots with alt text and no secrets | constitution § 24 |
| Every failed CI run on a pull request is explained in one sticky comment: the job, the reason from its log, whether the pull request caused it, and what to do next | constitution § 19.10–19.11 |
| A prompt, tool or model change reruns the affected eval set, and a regression makes the pull request not mergeable | constitution § 13.2, [EVALS.md](EVALS.md) |
| The issue pipeline drives a pull request green by fixing the root cause of a red check, never with `continue-on-error` | [ISSUE-PIPELINE.md](ISSUE-PIPELINE.md) |

### Review and merge

| Rule | Source |
| --- | --- |
| A pull request is merged with a merge commit: never a squash, a rebase, `--admin` or a force-push | constitution § 12.2 |
| A pull request is gated, and waits for the maintainer, when it changes a constitution or an amendment record, carries `agent:hold`, `blocked` or `needs-amr`, or another rule gives its merge to the maintainer | constitution § 12.3 |
| A gated pull request carries `needs-amr` and its project item is _Needs Amr_; the gate passes only when the maintainer approves or merges | constitution § 12.4 |
| An ungated pull request needs a second read before an agent merges it when it touches a fleet standard, an ADR, secrets or budgets, settings or permissions, security-sensitive code, deploys, a non-trivial conflict resolution or destructive changes | constitution § 12.8 |
| A branch that falls behind has its base merged in, never rebased | [BRANCHING.md](BRANCHING.md) |
| A conflict on a trusted author's pull request is resolved by JEV: by script where the files allow, otherwise by a capped model in a local session, whose resolution needs the second read | constitution § 12.7 |
| The console's merge and close actions stay disabled until a new ratified amendment enables them; the maintainer merges on GitHub | constitution § 11.2, [amendment 0040](amendments/0040-pr-queue-actions-stay-disabled.md) |
| Every software change traces to a ratified amendment or a PRD requirement in a `Governed by:` line; warn-only until adoption | constitution § 28.4 |

What the tools hold for the maintainer today is wider than § 12.3. The PR queue and the weekly close-out share one verdict (`closeout.gate_verdict` in [`tools/weekly/closeout.py`](../tools/weekly/closeout.py)), and it holds a pull request that carries a gate or hold label, changes a ratification path, comes from a `release-please--` branch, comes from an untrusted author, is a major or unversioned Dependabot bump, could not have all its files read, or touches a gated path:

| Gated paths | Why |
| --- | --- |
| `.github/`, `templates/`, `specs/` | Everything GitHub runs, and what fans out to the fleet |
| `docs/constitution.md`, `docs/amendments/`, `docs/adr/`, `AGENTS.md`, `CLAUDE.md`, `CONSTITUTION.md`, `SECURITY.md`, `CODEOWNERS` | The governing documents |
| `_data/fleet.yml`, `agents.yml`, `standards.yml`, `agent_roles.yml`, `specs.yml`, `mcp_servers.yml` | Budgets, switches, models, roles and standards |
| `.claude/settings*.json`, `.claude/hooks/`, `.mcp.json`, `.env*`, `.pre-commit-config.yaml`, `.vscode/`, `.devcontainer/`, `.gitmodules`, `.gitattributes` | Credentials, permissions and what runs on a machine |
| `.program/` | A repository's rules as data ([Git with the Program](https://github.com/bamr87/gitorio/tree/main/packages/git-with-the-program)): every change is judged against them, so only a person ratifies one |
| `infra/`, `compose/`, compose files, Dockerfiles | What deploys |
| `tools/dash`, `tools/dash-gen`, `tools/*.sh`, `tools/weekly/`, `tools/jev/`, `tools/fleetcore/`, `tools/console/*.py`, `tools/pm_review.py`, `tools/projects_backfill.py`, `tools/check_rollup.py`, a Python module at a repository's root | Code that runs unattended on the maintainer's machine, and the rule the gate's own check reads |

A repository adds its own paths under `_data/fleet.yml` `weekly.closeout.repo_gate_paths`; the list only grows.

### Release

| Rule | Source |
| --- | --- |
| Every fleet repository has a `CHANGELOG.md` written by release-please through the hub's reusable workflow, and nobody edits it by hand; the hub records an exception (two rows down). UPS-REPO-21 is still `rollout: warn` | UPS-REPO-21, UPS-QA-32, UPS-QA-33 |
| The release type follows the repository type: `node`, `python` or `ruby` for a package, `simple` for sites, docs, demos and the control plane | [specs/WORK.md](specs/WORK.md) |
| The hub versions its public interface (reusable workflows and the checker) by hand-cut tags, an immutable `vX.Y.Z` and a floating `vX`. Its `CHANGELOG.md` tracks that interface only and is not release-please's: entries arrive as `docs/changelog.d/` fragments folded into `[Unreleased]` at merge, and a version heading is cut by hand with each tag. This is the hub's recorded deviation from UPS-REPO-21, until 2027-04-01 | [WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md), [`.github/sdlc.yml`](../.github/sdlc.yml), [changelog.d/](changelog.d/README.md) |
| A production image is built once per release commit and promoted through `dev`, `staging` and `prod` by digest; a published version tag is never moved; no image holds a secret | constitution § 21 |

### Deploy and operate

| Rule | Source |
| --- | --- |
| Nothing running on the maintainer's Mac changes before a deploy step the maintainer approves | constitution § 10.5 |
| Infrastructure is declared as OpenTofu-compatible Terraform; CI plans and never applies; apply is a human-gated step the maintainer runs. Existing Azure Bicep may stay, some repositories are exempt, and the check is follow-up work | constitution § 32 |
| Every scheduled or AI-calling workflow has a kill switch whose state is managed in `_data/fleet.yml` `switches:`; a flip is previewed, confirmed and audited | constitution § 17 |
| No hub cron fires on the hour, and every hub schedule is declared in `_data/fleet.yml` `schedule:` | [`AGENTS.md`](../AGENTS.md) |
| AI work runs in a local session when one can do the job; a CI agent step is the fallback | constitution § 10.9 |
| Models are pinned to exact versions from `_data/fleet.yml` `ai_models.allowed` (§ 13.3); every headless call is capped by `--max-budget-usd` ([`AGENTS.md`](../AGENTS.md)); every agent is registered with its owner, trigger, switch, cap and model (§ 29.1) and declares KPIs, whose gaps warn until enforcement starts (§ 29.3, § 29.7) | constitution § 13.3, § 29 |
| The console writes to GitHub Projects, issues and pull requests only through the Projects editing service: an allowlist, off by default, a plan that is confirmed, at most 50 operations a plan and 200 an hour, and audited. Every other GitHub write goes through the OPS remote-write path: marked remote, a dry run first, only the reviewed bytes, behind a confirm, one job at a time | constitution § 11 |
| A fan-out is a dry run by default, PR-only and additive; agents open pull requests and never merge them | [`AGENTS.md`](../AGENTS.md) |
| A workflow never ends in a bare `git push` to a protected branch; it publishes through `publish-data`, which falls back to a pull request | [DAILY-ANALYSIS.md](DAILY-ANALYSIS.md) |

## The process on GitHub

### 1. An issue

Open an issue from a form in the repository that owns the work. The form applies one type label. Triage (tier 1 of the issue pipeline, or a person) rewrites the body into the house template (context, reproduction, expected and actual, scope, checkbox acceptance criteria), adds priority and size, and decides `agent:ready` or `agent:blocked` with one question. An epic links its phases as sub-issues.

![A hub issue on GitHub: its P1, agent:ready, ci and size:m labels in the sidebar, the house template's Context and Reproduction sections in the body, and its parent epic under the title](assets/guides/SDLC/github-issue--desktop.png)

To stop automation on an issue, add `agent:hold`. To let it finish and leave the result for a person, add `human-review`. To re-queue a blocked issue, fix it and put `agent:ready` back. No tooling or commit is needed: the pipeline reads state from labels on every run.

### 2. The project

Add the issue or pull request to the Fleet project and set Status and Priority. Agents read and move items only through the console's MCP layer or the sync workflow (constitution § 9), and a write-back is a plan the maintainer confirms (§ 11). There is no screenshot of the board here: it is not public, so a capture needs the maintainer's own signed-in browser.

### 3. A branch and a pull request

Branch from `main` as `<type>/<slug>` and open a pull request, as a draft until it is finished. The pull-request list shows what each one carries at a glance: its labels, how many template tasks are ticked and its check count.

![The hub's open pull requests on GitHub, each with its labels (feature, skip-evidence, needs-amr, governance), its ticked-task count and its passing check count](assets/guides/SDLC/github-pr-list--desktop.png)

Fill every section of [the template](../.github/pull_request_template.md):

| Section | What goes in it |
| --- | --- |
| Description | What changed and why |
| Governance Trace | `Governed by:` an amendment or a requirement id, and the handoff issue if there is one |
| Related Issues | `Fixes #n`: the pipeline reads the issue as in a pull request while that pull request is open, and GitHub closes the issue at merge |
| Type Of Change | Tick one |
| Verification | The checks you ran; an unticked box that is real work counts as open in the PR queue |
| Test Evidence | For a major or frontend change: the tests added, and the green run of the head commit |
| Visual Evidence | Before and after screenshots, or `skip-evidence: <reason>` and the label |
| Feature index (a line under Visual Evidence) | The `HUB-NNN` id, the fragment, or `n/a` with a reason |
| Notes For Reviewers | Risks, tradeoffs and follow-up work |

A gated pull request shows the gate where everyone can see it: the `needs-amr` label.

![A hub pull request that proposes an ADR: the docs, needs-amr and skip-evidence labels in the sidebar mark it as gated and waiting for the maintainer](assets/guides/SDLC/github-pr-gated--desktop.png)

### 4. Checks

The hub runs these on a pull request. Some are filtered by path (Prettier, the console page, the site build, the scenarios, conformance), so they run only when the pull request touches their files; the others run on every pull request:

| Workflow | What it proves |
| --- | --- |
| `drift-check.yml` | The hard gate, `tools/check-drift.sh`: registry parity, generated files, the SCHEMA pyramid, the always-latest policy, vendored payloads |
| `python-tests.yml` | Every Python fixture suite, including the eval-regression check; skipped for a pull request whose files are all under `docs/`, except `docs/specs/`, `docs/diagrams/`, `docs/features/features.yml` and three named docs |
| `markdown-oneline.yml` | One paragraph per line; on a same-repository pull request it pushes the fix to the branch itself |
| `prettier.yml` | Formatting of changed files, reported as inline findings |
| `console-web.yml`, `build-dash.yml` | The console page type-checks, builds and passes its unit tests; the public site builds |
| `verify.yml` | The hub's user scenarios against the running console; the `verify` label adds the agent pass |
| `conformance.yml` | A change to a spec, the checker or a kit is exercised before it reaches the fleet (advisory) |
| `qa-lead.yml` | The completeness review of a major or frontend pull request (§ 15.5) |
| `pr-review.yml` (after every run) | The one sticky comment: failures, the AI analysis of each failed run, and what is left before the merge |
| `pr-ai-review.yml` | The AI review, when a pull request is opened ready, marked ready or labelled `review`; off unless `vars.PR_AI_REVIEW_ENABLED` is `true` |

A fleet repository runs the hub's `standard-ci.yml` through its own `ci.yml`, plus `verify.yml` and `pr-review.yml` stubs where the kits are adopted.

When a run fails, read the comment before the log. It names the workflow, says why it failed in words, and adds an AI analysis with the likely root cause, whether the pull request caused it, and the smallest fix.

![The automated CI comment on a pull request: a CI failed heading with the commit, the failed workflow and the reason no job ran, then an AI analysis giving the root cause, whether the pull request caused it, a confidence and a numbered suggested fix](assets/guides/SDLC/github-pr-ci-comment--desktop.png)

When nothing has failed, the same comment says what is left and who moves each item.

![The merge-readiness comment on a pull request: Not ready to merge, 2 things left, a table of what is held, what is to do and who moves it (the maintainer, an agent, the author), and a collapsed list of the five items already done](assets/guides/SDLC/github-pr-readiness--desktop.png)

### 5. Review and merge

An automated review never approves. The maintainer reviews gated pull requests; an agent may merge an ungated one that is mergeable, after the second read where § 12.8 asks for it. Either way the merge is a merge commit. Every case, step by step, is in _Pull requests in depth_ below.

```bash
gh pr merge 123 --repo owner/repo --merge --match-head-commit <sha>
```

### 6. After the merge

On every push to `main`, `jev-number.yml` assigns ids to the fragments the merge brought and compiles them (features and requirements into `features.yml` and `PRD.md`, changelog fragments into the `[Unreleased]` section of the hub's `CHANGELOG.md`, amendments into the numbered log, roadmap entries into `_data/roadmap.yml`), regenerates the main-only files, and then records what the maintainer's merge ratified, accepted or completed in a status-only pull request of its own.

![The JEV assign numbers at merge workflow on GitHub Actions: one run on main for each merged pull request, most green, each a few seconds to a few minutes long](assets/guides/SDLC/github-actions-post-merge--desktop.png)

A submodule's new commit reaches the hub within a day: `update-submodules.yml` commits pointer bumps daily. The public site is rebuilt by `build-dash.yml` on a push to `main` that touches site paths, and once a day after the morning's last data push.

### 7. A release

In a repository that has adopted the release pipeline, release-please keeps one release pull request open with the next version and the changelog it computed from the commits since the last tag (`fix:` is a patch, `feat:` a minor, `feat!:` or a `BREAKING CHANGE:` footer a major, or a minor while the version is below 1.0.0, as every kit config sets `bump-minor-pre-major`). Merging it tags `vX.Y.Z`, creates the GitHub Release and publishes the package where a registry credential exists.

![A release pull request opened by release-please in a fleet repository: the title chore(main): release 0.5.2, the generated changelog for that version in the body, and the autorelease: pending label](assets/guides/SDLC/github-release-pr--desktop.png)

A release pull request's merge is the maintainer's: its branch prefix, `release-please--`, is held by the gate.

### 8. The schedule

| Cadence | Loop | What it does | Switch |
| --- | --- | --- | --- |
| On every push to `main` | `jev-number.yml` | Assigns ids, compiles fragments, records ratifications | `JEV_RATIFY_ENABLED` (the ratify job; on unless `false`) |
| Daily | `update-submodules.yml` | Records new submodule pointers on `main` | none |
| Daily | `drift-check.yml` | The fleet-wide drift checks | none |
| Daily | `repo-scout.yml` | Proposes issues in a rotating sample of repositories | `REPO_SCOUT_ENABLED` (off unless `true`) |
| Daily | `fleet-pulse.yml` | Gathers every fleet signal; the doctor opens fix pull requests | `FLEET_PULSE_ENABLED` (on unless `false`) |
| Daily | `fleet-pm.yml` | Reviews issues, pull requests, the project and the roadmap; read-only | `FLEET_PM_ENABLED` (off unless `true`) |
| Daily, after the pulse | `issue-pipeline.yml` | Intake, implement, complete; draft pull requests only | `ISSUE_PIPELINE_ENABLED` (on unless `false`) |
| Daily, after the pipeline | `build-dash.yml` | Republishes the public site | none |
| Several times a day | `jev-conflicts.yml` | Resolves conflicts by script; a model's tier runs locally | `JEV_CONFLICTS_ENABLED` (off unless `true`) |
| Weekly | `token-rotation.yml` | Propagates, audits and re-mints credentials | `rotation.enabled` in `_data/fleet.yml` |
| Weekly | `repo-evolution.yml` | A draft improvement pull request in each opted-in repository | `REPO_EVOLUTION_ENABLED` (on unless `false`) |
| Friday, Saturday, Sunday | `tools/dash weekly` (a LaunchAgent) | Close the week, check next week can run, plan it | `weekly.enabled` in `_data/fleet.yml` |

The daily rows are in the order the data flows: the pulse publishes the triage snapshot, the issue pipeline reads it, and the site is republished once after the morning's last data push. The clock times are deliberately not copied here. They live in `_data/fleet.yml` `schedule:`, which `.github/scripts/dash-gen/test_schedule.py` holds equal to the workflows' own `schedule:` lines; read them with `tools/dash config show schedule` or on the console's Harnesses → Schedules page (`/schedules`). A manual dispatch bypasses a switch.

## Pull requests in depth

This section follows one pull request from the moment it opens to the moment it merges, at the level of the code that decides each step. The rules come from constitution § 12 and § 19; the verdicts come from three modules: the review gate in [`tools/weekly/closeout.py`](../tools/weekly/closeout.py), merge readiness and who moves a pull request next in [`tools/fleetcore/prqueue.py`](../tools/fleetcore/prqueue.py) and [`tools/fleetcore/prdecide.py`](../tools/fleetcore/prdecide.py), and the collapse of superseded check runs in [`tools/check_rollup.py`](../tools/check_rollup.py). The live settings were read from GitHub on 2026-12-12.

### What GitHub enforces

Almost nothing. On 2026-12-12 the fleet owned 41 repositories that are not archived (40 in the registry, plus the hub). None had a ruleset on its default branch, and one, bashcrawl, had classic branch protection: three required checks (`Lint`, `Contracts + Tests`, `macOS bash 3.2 smoke`), the branch up to date before a merge, and every conversation resolved, with no approval required. The hub has one ruleset, `strict`, and it is disabled. The `fleet-default-branch` ruleset that [BRANCHING.md](BRANCHING.md#the-fleet-ruleset) designs (merge commits only, the CI gate required, no approvals) is applied nowhere yet; only the maintainer applies it (`tools/dash protect <repo> --checks 'ci / ci' --apply`).

Everywhere but bashcrawl, that has three consequences:

1. **No check is required.** GitHub's merge button works for anyone with write access, whatever the checks say. A red pull request can be merged by hand.
2. **GitHub's own auto-merge has nothing to wait for.** The `gh pr merge --auto` command merges at once when nothing is required, checks still running (the ratify job's and it-journey's own notes say so); the raw GraphQL request that enables auto-merge instead fails, and zer0-mistakes' lane treats that as "leave it for a person". Native auto-merge is switched on in six repositories: the hub, zer0-mistakes, it-journey, gitorio, lifehacker.dev and fredgar-ai.
3. **Every condition below is held by people and code, not by GitHub**: by the constitution, by the verdicts the tools compute, and by what each agent and workflow checks before it merges. An agent that skips the check is stopped by nothing but its rules.

Merge commits are allowed in every fleet repository except zer0-mistakes, which allows squash only. The hub deletes a branch when its pull request merges.

### The path of a pull request

1. **Open.** The author opens it as a draft or ready for review. `pr-events.yml` records each event (opened, reopened, ready, converted to draft, pushed, labelled, unlabelled, edited) so the comment is brought up to date even when no check runs.
2. **Checks.** The workflows the files touch run (the next tables).
3. **Comment.** After every run, `pr-review.yml` rewrites the one sticky comment: each failure with its reason and an AI analysis, then what is left before the merge.
4. **Reviews.** When the pull request is opened ready, marked ready or labelled `review`, the AI review reads the diff once for that head commit. QA Lead grades a major or frontend pull request where it is switched on (it is off in the hub).
5. **Readiness.** When nothing is failing and nothing is left, the comment is deleted and a _Ready to merge_ review is posted once for that head commit, naming who merges: the maintainer or an agent.
6. **Gate.** Whether the maintainer must merge it is the review gate's verdict, computed from labels, branch, author, files and repository settings.
7. **Merge.** The maintainer on GitHub; an agent with a merge commit after a live recheck; or one of the automated lanes listed under _Automated merges_.
8. **After.** On `main`, JEV numbers the fragments and records ratifications; the issue the pull request fixed closes.

### Branches and authors

The head branch and the author change the verdict before any file is read:

| Head branch or author | What follows |
| --- | --- |
| A work branch (`feat/`, `fix/`, `docs/`, …, `feature/`) or a session branch (`claude/`) | Judged on its files, labels and checks like any change |
| `agent/issue-<n>` | The issue pipeline's draft; tier 3 marks it ready only after the verdict check passes, and never merges it |
| `ai-evolution/` (or the `ai-evolution` label) | The evolution loop's draft; readiness holds it for a person (`REVIEWED_LOOPS`), so the maintainer merges |
| `release-please--` | A release pull request: the gate holds it, because merging it tags and publishes the release |
| `chore/jev-ratify` | The post-merge job's ratification records; the job merges it itself under its guard (_Automated merges_) |
| `chore/jev-` (other) | JEV's own automation branch |
| `dependabot/` | Judged by the size of the bump (the gate's rule 10) |
| `wip/mac/` | A mirror of local work saved by the weekly close-out; not a pull request to merge |

A pull request whose author is not trusted is held for the maintainer. The trusted list is `_data/fleet.yml` `jev.allowed_authors` plus `decisions.dependabot.authors`: the people `bamr87` and `bamr87-bot`, and the bots `github-actions`, `claude` and `dependabot`. A login spelled as a bot is checked against the bots and a bare login against the people, so `bamr87-bot` is trusted as an account and not as a bot. Agents open pull requests with the maintainer's token, so GitHub shows the maintainer as author, and as the one who merged, whether a person or an agent pressed merge; the run log or the PR queue's audit record says which.

### Labels on a pull request

| Label | Put on by | Effect |
| --- | --- | --- |
| `needs-amr` | The maintainer; the PR queue's label action; JEV after a model resolves a conflict; the ratify job when its guard refuses | Gated: only the maintainer merges. The gate passes only when the maintainer approves or merges it and the maintainer removes the label (§ 12.4) |
| `agent:hold` | A person | Gated and held: no agent merges it, JEV leaves its conflicts alone, the issue pipeline skips it |
| `blocked` | A person | Gated and held: no agent merges it |
| `needs-human`, `human-review`, `do-not-merge` | A person; lifehacker.dev's sweep sets `needs-human` when it declines | Readiness holds it for a person. With `human-review` the issue pipeline leaves its pull request a draft, and JEV leaves its conflicts alone |
| `jev:needs-human` | JEV, past its automatic tiers | JEV stops; a person resolves the conflict |
| `review` | Anyone with triage rights | Asks for the AI review, even of a draft or a bot's pull request (never of a fork's: the maintainer runs `tools/dash prs review` for one); also asks QA Lead for its model read |
| `ai-analysis` | The maintainer | Lets an outside contributor's failed runs get the AI analysis |
| `verify` | Anyone | Runs the agent verification pass, which posts its own report comment |
| `major` | The maintainer | QA Lead treats the pull request as a major change |
| `skip-evidence` | The author | Waives QA Lead's visual-evidence line, with a reason in the body; nothing else reads it |
| `jev-ratify`, `governance` | The ratify job | Mark a ratification-record pull request; nothing decides on them |
| `autorelease: pending` | release-please | Marks the open release pull request; the gate keys on its branch, not this label |
| `ai-evolution` | The evolution loop | Held for a person |
| `executor:claude-code`, `direction-setting` | Grok bots and people | Mark a hand-off to Claude Code and a Grok bot's direction pull request (§ 26); no merge rule reads them |

`trace-exempt` is a word in the pull-request body, not a label: it turns the governance-trace item to done. Fleet repositories add labels of their own for their automated lanes; they are listed under _Automated merges_.

### The checks on a hub pull request

None of these is required to merge. "Can fail" means the check can go red, which the gate and the readiness checklist then count.

| Check as it appears | Workflow | Runs on | Can fail | Notes |
| --- | --- | --- | --- | --- |
| `🚧 Drift Check / drift` | `drift-check.yml` | Every pull request | Yes | The hard gate; fails a pull request that edits a main-only generated file; runs actionlint |
| `🐍 Python Tests / changes`, `tests (console)`, `tests (jev-loop)`, `tests (rest)`, `python-tests` | `python-tests.yml` | Every pull request; the shards skip when every file is under `docs/` outside the few paths that still need them | Yes | `python-tests` is the one result; it carries the eval-regression check |
| `markdown-oneline / oneline` | `markdown-oneline.yml` | Every pull request | Only on a fork | On a same-repository pull request it pushes a `style:` commit with the unwrap and passes |
| `prettier / report` | `prettier.yml` | JavaScript, TypeScript, JSON, Markdown, YAML | Never | Its findings go inline on the lines the pull request adds |
| `Console page / build` | `console-web.yml` | The console page's paths | Yes | Type-check, build and unit tests |
| `🛰️ Build & Deploy Dash / build` | `build-dash.yml` | The site's paths | Yes | The deploy jobs are skipped on a pull request |
| `Verify / verify / Scenarios + evidence` | `verify.yml` | The console, features and pages paths; the `verify` label | When the app does not build or start | Otherwise advisory (`gate: false`) |
| `Conformance / conformance / UPS conformance` | `conformance.yml` | Spec, checker and kit paths | No | Advisory |
| `QA Lead / QA Lead` | `qa-lead.yml` | Opened, pushed, ready, labelled, unlabelled, edited | No | Off in the hub (`vars.QA_LEAD_ENABLED` unset); where on, it posts a review, never an approval |
| `PR events / Signal pr-review` | `pr-events.yml` | Eight pull-request events | No | Has no permissions; it only wakes `pr-review.yml` |
| `AI review / Plan the review`, `Review the pull request` | `pr-ai-review.yml` | Opened ready, marked ready, labelled; never a push | When a review it attempted fails | On in the hub (`vars.PR_AI_REVIEW_ENABLED` is `true`) |
| `Analyze (actions)`, `Analyze (javascript-typescript)`, `Analyze (python)`, `Analyze (ruby)`, `CodeQL` | GitHub's default code scanning | Every pull request | Yes | No workflow file in the repository |
| `infra / validate`, `Assist browser / browser`, `runner contract`, `langchain kit`, `engines contract`, the site-quality self-test | Their own workflows | Their own paths | Yes | Seen only when those files change |

`pr-review.yml` reports no check of its own: it runs after each workflow finishes, on the default branch's copy. `@claude` mentions (`claude.yml`) answer an owner, member or collaborator and report no check either. No workflow runs the governance-trace lint; the trace shows only as a readiness note. There is no dependency-review workflow.

In a fleet repository the gate is the repository's own `ci.yml` (a caller of the hub's `standard-ci.yml`, reporting `ci / ci`) plus the `verify.yml` and `pr-review.yml` stubs its kits seeded.

### What automation writes on a pull request

| What | Marker | When | Model and cap |
| --- | --- | --- | --- |
| The sticky comment | `<!-- fleet:pr-review -->` | After any run while something fails or is left. Its title is _CI failed on `<sha>`_ with one block per failed job (why, the failed step, whether the pull request caused it, what next, a log excerpt), or _Not ready to merge on `<sha>`_ with the readiness table. Deleted when nothing fails and nothing is left | — |
| AI analysis of a failed run | `<!-- fleet:ai-analysis … -->` inside the sticky comment | Once per failed run attempt, for an owner, member or collaborator, a trusted bot (`dependabot`, `github-actions`, `renovate`, `claude`, `bamr87-bot`) or a pull request labelled `ai-analysis`; at most 4 runs a call and 2 tries a run | `claude-sonnet-5-5`, no tools, one turn, $1; `vars.PR_AI_ANALYSIS_ENABLED` (on unless `false`) |
| Inline findings | `<!-- fleet:finding key=… -->` | Each pass, as one comment-only review, on lines the pull request adds: `Error`, `Warning` or `Note` with the rule. At most 5 open per check and 10 per pull request, errors first; the rest are counted in the run's summary. Content and docs findings are dropped on Dependabot and release pull requests | — |
| _Ready to merge_ review | `<!-- fleet:pr-ready sha=… -->` | Once per head commit, when nothing is failing and nothing is left; a comment, never an approval; its _Merge:_ line names the maintainer or an agent | `vars.PR_READINESS_ENABLED` (`true` in the hub) |
| AI review | `<!-- fleet:ai-review sha=… -->` | Once per head commit, at most 30 a day: a summary review and inline findings. Dependabot, release and bot pull requests only with the `review` label; a fork, or a pull request that changes `pr-ai-review.yml`, gets one line saying why it was not reviewed | `claude-sonnet-5-5`, read-only tools, 25 turns, $4; `vars.PR_AI_REVIEW_ENABLED` |
| QA Lead review | `<!-- fleet:qa-lead sha=… -->` | Where switched on: a major or frontend pull request is graded on tests, a green CI link, visual evidence and the template; any gap is _changes requested_, never an approval | Model read $1, advisory |
| Verification report | `<!-- fleet-verify agent-report -->` | When the `verify` label asks for the agent pass | Its own cap |

Every automated comment ends with `<!-- fleet:source=<check> trigger=<event> run=<url> -->` (§ 19.4). None of these approves a pull request or counts as a required review (§ 19.5). A pull request with _Ready to merge_ has passed the fleet's automated checks; no person has read it.

### The review gate, step by step

`closeout.gate_verdict` asks the same questions in the same order every time; the first that holds is the answer. _amr_ means the maintainer merges.

| # | The question | If it holds |
| --- | --- | --- |
| 1 | Is it merged or closed? | Nothing to do |
| 2 | Could its state be read? | If not: wait |
| 3 | Could its labels, draft state and head branch be read? | If not: amr |
| 4 | Is it a draft? | Carry it; not a merge question yet |
| 5 | Does it carry `needs-amr`, `agent:hold` or `blocked`, or a configured gate or hold label? | amr: "labelled …" |
| 6 | Is the repository in `weekly.closeout.never_merge` (lifehacker.dev)? | amr: the repository keeps every merge with the maintainer |
| 7 | Does the head start with a release prefix (`release-please--`)? | amr: merging it tags and publishes a release |
| 8 | Before an agent merge only: is the repository private, does it forbid merge commits, or does the pull request target something other than the default branch? | amr |
| 9 | Is the author outside the trusted list? | amr |
| 10 | Is it a Dependabot update that states no versions, or a major bump (a new major version; under 1.0, a new minor)? | amr |
| 11 | Could its changed files be read? | If not: amr |
| 12 | Does it change 100 files or more? | amr: past what one read returns |
| 13 | Could it be told how each file changed? | If not: amr |
| 14 | Does it rename or copy a file? | amr: the path it came from cannot be checked |
| 15 | Do the gated-path patterns compile? | If not: amr |
| 16 | Does a changed file match a gated path (the table under _Policy → Review and merge_) or the repository's own `repo_gate_paths`? | amr: "it changes P, which the review gate holds (§ 12.3)" |
| 17 | Were changes requested? | Fix |
| 18 | Does it conflict with its base? | Resolve (JEV) |
| 19 | Is GitHub's merge state other than mergeable and `CLEAN` (or `HAS_HOOKS`)? | Wait |
| 20 | Are the checks green once superseded runs are set aside? | If not: amr when no check ran or every check was skipped, fix when a check run concluded in failure, otherwise wait (a failed commit status, too, reads as wait) |

When all twenty pass, the pull request is not gated, and an agent may merge it under § 12.2, subject to the second read of § 12.8. The PR queue asks this question twice: once for `gate` as if the pull request were green, mergeable and ready (so the gate column shows only what a person must decide), and once for `agent_merge` with the repository's settings and the live state.

### When the checks count as green

GitHub's own rollup counts every run, so a run that was cancelled because a newer run of the same check started turns the commit red although the newer run passed. The fleet sets that run aside, by one rule in [`tools/check_rollup.py`](../tools/check_rollup.py):

- A **cancelled** run is set aside when a later run of the same workflow and check exists: one that started later, or has not started yet (a still-running run counts only when it started in the same second).
- Nothing else is set aside: not a failure followed by a success, not a timed-out run, not a status context, not the latest run of a check, and not a check with no workflow. A failure stays a failure even when the next run passes.
- After that, the checks are green when every remaining run completed with success, skipped or neutral, and at least one succeeded. A pull request on which no check ran, or every check was skipped, is not green: nothing proves it.

The PR queue's own collapse is slightly looser: it also sets aside an earlier stale, passing or skipped run. Both are stricter than nothing and looser than GitHub's red.

### Merge readiness

Every pull request in the queue, and the comment on it, carries a readiness checklist ([ADR 0012](adr/0012-merge-readiness.md)). Each item is _done_, _todo_ (someone must act), _wait_ (something is running), _held_ (the maintainer decides) or a _note_:

| Item | Done when | Otherwise |
| --- | --- | --- |
| `ci` | Every check passed or was skipped, superseded runs aside | Wait while one runs; todo for a failure (an agent), a cancelled run nothing replaced (a re-run), a run waiting for approval or no run at all (the maintainer) |
| `base` | It merges without a conflict | Todo for a conflict (JEV); wait until GitHub has computed it |
| `state` | It is ready for review | Todo for a draft (the author marks it ready) |
| `gate` | No gate holds it | Held |
| `label` | Not gated, or gated and labelled `needs-amr` | Todo: an agent adds the label |
| `hold` | — | Held by `needs-human`, `human-review` or `do-not-merge` |
| `loop` | — | Held for an evolution-loop pull request |
| `method` | — | Held when the repository allows squash or rebase only |
| `trace` | The body has a `Governed by:` line or `trace-exempt` | A note (warn-only); not asked of bot, Dependabot or release pull requests |
| `tasks` | Every checkbox in the body is ticked, template options aside; an unticked "CI is green" claim counts as done while the checks pass | Todo for the author |
| `threads` | — | Todo for the author while a review thread is unresolved |
| `review` | Approved | Todo for changes requested; wait for a required review; a note when there is none |
| `decision` | Answered | Todo for the maintainer while an agent's question is open |

The verdict is _not-ready_ when any item is todo, _waiting_ when any is wait, and _ready_ otherwise. A ready pull request names who merges: the maintainer when the gate, a hold label, an evolution loop or a squash-only repository holds it, an agent otherwise. Check one live with `tools/dash prs ready --pr owner/repo#n`.

Readiness does not know whether a § 12.8 second read is owed or has been done. That stays the merging agent's to check.

### Who moves it next

The queue gives each pull request one next step, by the first rule that holds:

| The pull request | Who | The step |
| --- | --- | --- |
| Not read yet | A loop | Read it |
| An agent's question is open | The maintainer | Answer it |
| A draft idle 14 days or more | The maintainer | Close it or carry it |
| A draft with failing checks | An agent | Fix them |
| A green draft whose title or task list says it is unfinished | The author | Finish it |
| Any other green, conflict-free draft | An agent | Mark it ready |
| Any other draft | The author | Finish it |
| Conflicting | A loop | JEV resolves it |
| Failing checks | An agent | One capped session per failing cause |
| A run waiting for approval | The maintainer | Approve the run |
| Cancelled checks nothing replaced | An agent | Re-run them |
| A `github-actions` pull request on which CI never ran | The maintainer | Push with `FLEET_TOKEN`, or close and reopen it |
| Behind its base | An agent | Update the branch (merge the base in) |
| Changes requested | An agent | Address them |
| Checks still running | A loop | Wait |
| Gated | The maintainer | Review and merge it |
| Blocked by branch protection | The maintainer | Review it |
| Any other merge state GitHub has not settled | A loop | Wait |
| No check ran, or every check was skipped | The maintainer | Decide |
| Mergeable by an agent under § 12.2 | An agent | Merge it |
| Anything else | The maintainer | Merge it |

An agent's merge then stands only when merge readiness also says _ready_ with merge _agent_. Otherwise the first item still to do decides who moves it (often the author), a held item gives it to the maintainer, and an item still running leaves it with a loop.

The queue then groups the rows by that step (_Questions for you_, _Ready for your decision_, _Green drafts to mark ready_, _An agent may merge these_, _Failing checks_, _Cancelled checks to re-run_, _Behind their base_, _Conflicts_, _Waiting on a machine_, _With their author_, _Needs a look_), which is the console's _Decide_ view.

### Merge scenarios

Each row is one situation, what the tools say, and who merges and how. "An agent merges" always means after a live recheck immediately before, with a merge commit pinned to the head that was read, and after the § 12.8 second read where it applies.

| # | Situation | The tools say | Who merges, and how |
| --- | --- | --- | --- |
| 1 | Ready for review, green, no conflict, no open thread, task or question, trusted author, no gated path, a repository that allows merge commits | Not gated; readiness ready, merge: agent | An agent may merge (§ 12.2); the maintainer may too |
| 2 | As 1, but it touches a § 12.8 area the gated paths miss (security-sensitive code, a destructive change, a fleet standard outside `specs/`) | Not gated; readiness ready | An agent merges only after a second read by a session that wrote none of it, recorded on the pull request |
| 3 | It changes a gated path (`.github/`, `templates/`, `tools/jev/`, `_data/fleet.yml`, …) | Gated: "it changes P" | The maintainer, on GitHub |
| 4 | It changes the constitution or an amendment | Gated, by rule (§ 12.3) and by path | Only the maintainer; the merge ratifies it, and the post-merge job records it |
| 5 | It adds or changes an ADR | Gated by path (`docs/adr/`) | Today the maintainer, because the tools hold it; the constitution since amendment 0043 lets an agent merge it after a second read |
| 6 | Labelled `needs-amr`, `agent:hold` or `blocked` | Gated: "labelled …" | The maintainer; removing the label is the maintainer's |
| 7 | Labelled `needs-human`, `human-review` or `do-not-merge` | Not gated, readiness held | The maintainer |
| 8 | A draft | Carried; not a merge question | Nobody yet. Green and finished: an agent marks it ready. Unfinished: its author. Idle 14 days: the maintainer closes or carries it |
| 9 | A check failed | Fix | An agent fixes the cause on the branch; it merges only after the checks pass |
| 10 | GitHub shows red only because a cancelled run was superseded | Readiness ready; the gate reads GitHub's `UNSTABLE` state as wait | The maintainer, in practice: the queue does not offer it to an agent until GitHub's own state is clean (see _Known differences_) |
| 11 | A cancelled run that nothing replaced | Todo: re-run | An agent re-runs it, then as 1 |
| 12 | No check ran, or every check was skipped | amr: nothing proves it green | The maintainer decides |
| 13 | A bot's pull request opened with `GITHUB_TOKEN`, so CI never started | amr | The maintainer pushes to it with `FLEET_TOKEN`, or closes and reopens it, then as 1 |
| 14 | A run waits for approval (an outside contributor's workflow) | amr | The maintainer approves the run, reviews the workflow changes, then merges |
| 15 | It conflicts with its base | Resolve | JEV merges the base in: by script it needs nothing more; by a model it gets `needs-amr` and the second read, so the maintainer merges |
| 16 | It is behind its base and not conflicting | Update branch | Outside bashcrawl nothing requires an up-to-date branch; an agent may merge the base in first (never a rebase) |
| 17 | Changes requested, or a review thread open | Fix, or todo for the author | Whoever addresses them; then as 1 |
| 18 | A release pull request (`release-please--`) | Gated: a release | The maintainer; nothing in the fleet merges one automatically |
| 19 | A Dependabot patch or minor bump that states its versions | Not gated by the bump rule | As 1, unless its files are gated: in the hub every Dependabot update changes `.github/`, so the maintainer merges it |
| 20 | A Dependabot major bump, or a grouped update that states no versions | amr | The maintainer. In gitorio the queue's merge action would add `dep:merge-approved` for its lane, but both the action and the lane are off |
| 21 | An outside contributor's pull request (from a fork) | amr: untrusted author | The maintainer, after reading the whole diff; the AI analysis needs the `ai-analysis` label, and CI never reviews a fork's pull request with AI (the maintainer can run `tools/dash prs review`) |
| 22 | The repository forbids merge commits (zer0-mistakes) | amr before an agent merge; readiness held by method | The maintainer, by squash |
| 23 | The repository is private, or the pull request targets another branch | amr | The maintainer |
| 24 | It changes 100 files or more, or renames or copies a file | amr | The maintainer |
| 25 | lifehacker.dev | amr: `never_merge` | The maintainer, except the bot pull requests its own lane merges (_Automated merges_) |
| 26 | it-journey quest pages or quest and navigation data | Gated by the repository's own `repo_gate_paths` | The maintainer, except what its own lanes merge |
| 27 | An evolution-loop pull request (`ai-evolution/`) | Readiness held | The maintainer |
| 28 | An issue-pipeline pull request | Tier 3 marks it ready after the verdict check; `human-review` keeps it a draft | Then as 1; the pipeline never merges |
| 29 | A ratification-record pull request (`chore/jev-ratify`) | Gated by path in the review gate and the queue (it edits `docs/amendments/` or `docs/adr/`); § 12.3 exempts it, and its own guard decides | The post-merge job, automatically |
| 30 | An expedite sprint's change | The sprint's merge gate (§ 27.2) | The maintainer, through the review gate |
| 31 | A data snapshot or a submodule pointer bump | No pull request: `publish-data` pushes to `main` | Nobody; a fallback pull request appears only when a push is rejected |

### Automated merges

No agent merges on its own today. The console's merge action is off (`pr_queue.merge.enabled: false`, amendment 0040), standing approval can never apply a merge, and the issue pipeline, JEV's conflict tiers, the weekly close-out, the fleet-pulse doctor and the evolution loop never merge. These are the paths that do merge without a person at that moment, as read from each workflow and its live switch on 2026-12-12:

| Lane | Where | Merges | Conditions | Method | Switch | Working? |
| --- | --- | --- | --- | --- | --- | --- |
| Ratification records | Hub, `jev-number.yml` `ratify` job | Its own `chore/jev-ratify` pull request | `python3 -m tools.jev ratify guard` says go twice in a row, 30 seconds apart: the pull request is the job's own, its head is one commit on the tip of `main` and unchanged, it carries no hold label, every check passed or was skipped, and the diff is exactly the planned records. It polls up to 30 minutes and re-cuts up to three times; a refusal labels it `needs-amr` | Merge commit, pinned to the head, branch deleted; under `FLEET_TOKEN`, so GitHub shows the maintainer | `JEV_RATIFY_ENABLED` (on unless `false`) | Yes |
| Data fallback | Hub action `publish-data`, used by eleven workflows | Its own stable-branch data pull request | Only when a direct push to the default branch is rejected; it then asks GitHub's auto-merge, unless the caller passes `auto-merge: 'false'` (`deep-dive`, `fleet-snapshots`, `scorecard-sweep` do) | Squash, by native auto-merge | The caller's input | Not reached in the hub: nothing rejects the push |
| Content and data | lifehacker.dev `auto-merge.yml` | Non-draft pull requests labelled `auto:content`, `source/triage-bot` or `source/ai-usage-bot`, without `needs-human` (by label: no author check) | Every changed file classifies as content or data (triage and AI-usage pull requests as data only), else it labels `needs-human` and comments; every check green (`gh pr checks`); still not a draft and mergeable; § 23.6 | Merge commit, pinned to the head | `AUTO_MERGE_ENABLED` (`true`) | Yes |
| Mechanical content | it-journey `cms-daily-loop.yml` | The pull request its daily loop just opened | Opened with `FLEET_TOKEN` so checks run; waits for every check to pass | Squash | `CMS_MECHANICAL_AUTOMERGE` (`true`) | Yes |
| Pages sync | it-journey `sync-gh-pages.yml` | A `main` → `gh-pages` pull request it opens | `main` is ahead and its latest commit is green | Merge commit | Its schedule | Yes |
| Label-routed content | it-journey `content-auto-merge.yml` | `auto:content`, same-repository `auto:issue`, and quest-report pull requests | Diff inside each label's allowed paths; checks green by polling | Squash | `CONTENT_AUTOMERGE_ENABLED`, `ISSUE_AUTOMERGE_ENABLED`, `QUEST_REPORT_AUTOMERGE_ENABLED` (all `true`) | No: it triggers on `pull_request_target`, which GitHub refuses on public repositories since 2026-12-02 |
| Dependabot | it-journey `dependabot-auto-merge.yml` | Dependabot pull requests | Checks green; a workflow-file bump without a token that may push workflows is labelled `manual-merge-required` | Squash | — | No: `pull_request_target` refused |
| Dependabot and labelled | zer0-mistakes `dependabot-auto-merge.yml`, `auto-merge.yml` | Non-major Dependabot updates (labelled `auto-merge`), and pull requests labelled `auto-merge` | No release, CI, plugin or script file; then GitHub's auto-merge is enabled | Squash (the repository allows nothing else) | — | No: `pull_request_target` refused |
| Issue fixes | zer0-mistakes `issue-pr-auto-merge.yml` | `auto:issue` pull requests without `autopilot:needs-human` | Docs and pages paths only | Squash | `ISSUE_AUTOMERGE_ENABLED` (unset: off) | No: off, and `pull_request_target` refused |
| Approved Dependabot | gitorio `factory--gitorio-factory-4.yml` | A Dependabot pull request a person labels `dep:merge-approved` | The label was added by a person, not a bot | Squash, by native auto-merge | `DEPENDENCY_MERGE_ENABLED` (unset: off) | No: off |
| Claude verdict | githubai `claude-auto-merge.yml` | A pull request labelled `claude:auto-merge`, or a Dependabot or Renovate one | Claude reads the diff with read-only tools and returns a verdict; a script approves and asks GitHub's auto-merge, and if that fails it does not merge directly | Squash, merge or rebase, by native auto-merge | `CLAUDE_AUTO_MERGE_ENABLED` (unset: on), plus its config and credential | No: the repository has native auto-merge off; its recent runs were skipped |

![A lifehacker.dev pull request merged by the github-actions bot after 11 checks passed, its branch deleted right after: the repository's content lane at work](assets/guides/SDLC/github-auto-merged-pr--desktop.png)

![A ratification-record pull request from the chore/jev-ratify branch, labelled governance and jev-ratify, whose body lists the ADR the maintainer's earlier merge accepted; the post-merge job opened and merged it](assets/guides/SDLC/github-ratification-pr--desktop.png)

Two cautions follow from _What GitHub enforces_. A lane that asks GitHub's native auto-merge with `gh pr merge --auto` (the data fallback, gitorio) merges at once in a repository that requires no check, before the checks finish; the lanes that poll the checks themselves (lifehacker.dev, it-journey) do not have that gap, and zer0-mistakes' GraphQL request simply fails and leaves the pull request to a person. And most fleet lanes squash, while the fleet's model is a merge commit (see _Known differences_).

### The merge itself

```bash
tools/dash prs ready --pr owner/repo#123       # read live: is it ready, and who merges?
gh pr merge 123 --repo owner/repo --merge --match-head-commit <sha>
```

- `--merge` makes a merge commit (§ 12.2). Never `--squash` or `--rebase` where the repository allows a merge commit, never `--admin`, and never `--auto` from an agent: with nothing required, `--auto` merges at once.
- `--match-head-commit` makes GitHub refuse the merge if anything was pushed after the head that was read.
- Recheck immediately before: `ready`, merge `agent` (or the maintainer merging), the second read recorded where § 12.8 asks for it.
- After the merge the branch is deleted (the hub's setting), JEV numbers the fragments on `main`, the ratify job records any ratification, and an issue named by `Fixes #n` closes.

## The process in the console

### Start it

```bash
tools/dash console
```

The Harness Console is the local control plane on `http://127.0.0.1:4001`. The public site at [bamr87.github.io/bamr87](https://bamr87.github.io/bamr87/) is the same page built static from a snapshot: it shows the Work board, the loops and the features read-only, and never the PR queue, the switches or anything that needs a credential ([CONSOLE-PAGES.md](CONSOLE-PAGES.md)). A second, read-only console for a review runs beside the first:

```bash
CONSOLE_PORT=4012 DASH_CONSOLE_GITHUB_WRITES=off DASH_CONSOLE_AUTH=off DASH_CONSOLE_JOBS="$(mktemp -d)" tools/console/run.sh
```

It reads GitHub through the `gh` login, refuses every apply and every credential edit, and keeps its jobs apart from the first console's.

### The Work board (capture and triage)

Harnesses → **Work board** (`/work`) shows every open issue, pull request, roadmap spec, spec package and backlog item on six lanes (Triage, Ready, In flight, Review, Blocked, On hold), in the order the loops will take them, with the next run's cut line on each lane.

![The Work board in the Harness Console: tiles for open work, next run, waiting for you and blocked, then the Triage, Ready, In flight and Review lanes with cards that show each item's repository, priority, readiness and whether the next run takes it](assets/guides/SDLC/console-work-board--desktop.png)

1. Drag a card within a lane to pin its order, across lanes to change an issue's `agent:` state or a roadmap spec's status, or across the priority columns on the Priorities tab to reprioritise. Nothing is written yet: the board redraws the plan.
2. Press **Apply** and confirm once. Label changes go to GitHub immediately; the order, priorities and notes are written to `_data/work_queue.yml` in the working tree.
3. Commit that file in a pull request. The commit is the approval of record, and the issue pipeline and the evolution loop read the file on their next run.

The board never merges, closes, pushes or commits, and it refuses to move an item whose state another system owns ([WORK-BOARD.md](WORK-BOARD.md)).

### The PR queue (check, review, merge)

Fleet → **PR queue** (`/prs`) lists every open pull request of the hub and the registry repositories as decisions. The _Decide_ view has one card per group, in the order a maintainer works them.

![The PR queue in the Harness Console: chips for Ready for your decision, Green drafts to mark ready, An agent may merge these, Failing checks, Behind their base, Conflicts and With their author, then the Ready for your decision group split into Releases and Ratifications with each row's check state and a link to GitHub](assets/guides/SDLC/console-pr-queue--desktop.png)

| Group | Who moves it | The action |
| --- | --- | --- |
| Questions | The maintainer | Answers a question an agent asked, on the page or by ticking one box in the comment |
| Ready for your decision | The maintainer | Reviews and merges on GitHub |
| Green drafts to mark ready | An agent | `ready` |
| An agent may merge these | An agent | A merge commit after a live recheck, outside the console |
| Failing checks | An agent | The `agent` action, planned per cause: one capped local session for each pull request |
| Behind their base, cancelled checks | An agent | `update-branch`, `rerun` |
| Conflicts, checks still running | A loop | Nothing to do here; JEV and CI move them |
| With their author | The author | Finish the draft |

Click a row to open one pull request: who moves it next, the exact merge command, and the readiness checklist that the comment on GitHub also carries.

![One pull request open in the PR queue's drawer: the next step (the maintainer reviews and merges, with the gh pr merge command to copy), the Before it merges checklist with passed, held and to-do items and who moves each, and the AI review's summary and findings](assets/guides/SDLC/console-pr-detail--desktop.png)

To act on several pull requests, select the rows, choose an action and press **Plan**; the plan shows each pull request's exact operation or why it is skipped. **Apply** runs it as a job behind a confirm, plans again from live GitHub, and refuses a plan whose pull requests moved. Merge and close are switched off and stay off until a new amendment says otherwise; standing approval is built and switched off ([PR-QUEUE.md](PR-QUEUE.md)).

### Loops, switches and operations (operate)

Harnesses → **Loops** (`/loops`) has one card per loop with its schedule, its outputs and how old they are. A card opens the loop: its switches, agents, caps, a CI dispatch and, where a step spec exists, **Run locally**.

![The Loops page in the Harness Console: one card per loop (fleet pulse, issue pipeline, merge conflicts, PM review, token rotation, repo evolution, repo scout, the weekly loops, registry reconciliation) with its workflow file, its schedule in UTC and the age of its outputs](assets/guides/SDLC/console-loops--desktop.png)

Harnesses → **Switches** (`/switches`) shows every loop's kill switch: the live repository variable, the effective state, the state in `_data/fleet.yml`, and drift between them.

![The Switches page in the Harness Console: counts of loops on and off, a banner saying GitHub writes are off in this copy, the switch levels, and a table per repository with each loop's toggle, effective state, live value, variable name, opt-in or opt-out semantics and workflow](assets/guides/SDLC/console-switches--desktop.png)

1. Flip a toggle, or use **All on** or **All off** for a repository.
2. Give a reason and press **Preview**: the dialog shows each variable's current and new value and the exact `_data/fleet.yml` diff.
3. Press **Apply** and confirm. The job sets the variables, reads them back, edits `_data/fleet.yml` in the working tree and records the flip. Commit that edit in a pull request the same day.

Operate → **Operations** (`/ops`) is the allowlist of everything the console can run. Parameters are validated by the server, an operation that writes to GitHub asks for a confirm, and one such job runs at a time. Operate → **Jobs** (`/jobs`) has every job's log.

![The Operations page in the Harness Console: the allowlist under Observe, with cards such as Refresh harness inventory, Fleet open-state triage snapshot, Actions usage analytics and Standardization conformance matrix, each with its operation name and whether it needs GitHub auth](assets/guides/SDLC/console-operations--desktop.png)

### How the console writes

| Step | What happens |
| --- | --- |
| Plan | The server reads the target as it is now and returns the exact change and a `plan_id` (for the OPS remote-write path: the exact bytes it would write) |
| Preview | The page shows before and after; nothing is written |
| Confirm | A person says yes to that plan; an operation without `confirm=true` is refused |
| Apply | The job plans again and refuses if the target moved; then it writes. A Projects plan holds at most 50 operations (§ 11.5), a PR-queue plan at most 50 pull requests |
| Audit | One append-only record per operation, with token values redacted |

`DASH_CONSOLE_GITHUB_WRITES=off` refuses every write to GitHub; a Work board plan that changes only `_data/work_queue.yml` still writes that file. Project write-back also needs `HARNESS_PROJECTS_WRITES=1`, and MCP write tools need `HARNESS_MCP_ALLOW_WRITES=1` or a granted scope. Files are written to the working tree and never committed: the commit, in a pull request, is the approval of record.

### The same surface elsewhere

| Surface | How | Example |
| --- | --- | --- |
| Terminal | `tools/dash ops` runs the same allowlist with the same validation; a gated call without `--confirm` exits 3 | `tools/dash ops run loop-run loop=repo-scout target=kvlite rehearse=true` |
| Claude Code | `/harness:` observes and gates, `/loops:` runs one stage of a loop, `/console:` runs an operation | `/loops:scout rehearse kvlite` |
| An agent over MCP | The `fleet` server: `decision_queue`, `pr_queue`, `pr_detail`, `work_board`, `switches_list` read; `pr_queue_plan`, `work_preview`, `switch_preview` plan and write nothing | `pr_queue(limit=0)` for the groups, then one group's rows |
| Editor | Every surface has an F5 entry in `.vscode/launch.json` that calls `tools/dash`, a tool's own entry point or `docker compose` | [`.vscode/README.md`](../.vscode/README.md) |

## Runbook

### Start a change in the hub

1. Find or file the issue, and read the nearest `README.md` and `SCHEMA.md` for the directory you will change.
2. Branch from `main`. Here the branch gets a worktree of its own, which keeps parallel sessions out of each other's way:

   ```bash
   git fetch origin && git worktree add ../bamr87-my-change -b fix/my-change origin/main
   ```

3. Make the change with its tests, its docs and its fragments (the next procedure).
4. List the checks the change owes, then run them:

   ```bash
   python3 tools/focus.py
   python3 tools/focus.py --run --keep-going
   ```

5. Commit with a Conventional Commit message, push, and open a draft pull request.

### Change a submodule

1. In `projects/<name>`, check out the branch `.gitmodules` declares (a submodule lands in detached HEAD), then branch from it.
2. Commit, push and open the pull request in the submodule's own repository.
3. After it merges, the hub records the pointer on its next daily run. To record it sooner, commit `projects/<name>` in a hub pull request of its own: `chore: bump <name> submodule`.

One submodule per pull request, and never edit `projects/README/docs/`, which holds aggregated copies ([SUBMODULES.md](SUBMODULES.md)).

### Add something that gets a number

| Adding | Write | Placeholder | Refer to it as |
| --- | --- | --- | --- |
| A feature | `docs/features/features.d/<slug>.yml` | `id: HUB-NEW` | `HUB-NEW:<slug>` |
| A requirement | `prd_new:` in that fragment, with `kind: FR` or `NFR` and a `key:` | none | `FR-NEW:<key>`, `NFR-NEW:<key>` |
| A changelog entry (the hub's versioned interface only) | `docs/changelog.d/<slug>.md` | none | — |
| An amendment | `docs/amendments/proposed/<slug>.md` | `**Number:** NEW` | `AMEND-NEW:<slug>` |
| A roadmap entry | `_data/roadmap.d/<slug>.yml` | `id: FF-NEW` | `FF-NEW:<slug>` |

```bash
python3 -m tools.jev number plan            # what the pending fragments would be assigned
python3 -m tools.jev number lint --base origin/main
```

An ADR is the exception: it is a numbered file, `docs/adr/NNNN-slug.md`, added with its index row in the pull request that proposes it.

### Run the gates

| What changed | Run |
| --- | --- |
| Anything | `python3 tools/focus.py --run` |
| The registry, `.gitmodules`, a `SCHEMA.md`, a workflow | `tools/check-drift.sh` |
| A directory's contents | `python3 tools/schema_lint.py check .` (`--fix` registers strays) |
| Markdown | `python3 tools/unwrap-prose.py --check <files>` (`--write` fixes) |
| A workflow | `actionlint .github/workflows/*.yml` and `tools/dash workflows lint` |
| Shell | `shellcheck tools/*.sh tools/observability/*.sh` |
| The console | `python3 tools/console/test_console.py && python3 tools/console/test_pages.py`; `cd tools/console/web && npm run build && npm test` |
| The site or a page | `tools/console/build-pages.sh`, then `tools/dash verify` |
| A generator | `python3 .github/scripts/dash-gen/test_<module>.py` |
| A spec or a kit | `python3 tools/gen-specs-data.py --check`; `tools/dash spec check .` |
| Everything | `tools/run-all-tests.sh` (it skips what lacks dependencies, so green means only that what ran passed) |

### Prove a visible change

1. Name the feature ids the change touches; an unindexed capability gets a fragment first.
2. Run what exists: `tools/dash verify --feature <ID>` in the hub, `node verify/runner.mjs --feature <ID>` in a fleet repository.
3. Use the product in a real browser at desktop and mobile widths, and turn the path into a scenario.
4. Write the bundle's README: what the images prove and what is not covered.
5. Link `scenarios:` and `evidence:` on the feature entry and report PASS, FAIL or NOT VERIFIED.

A change nobody can see gets the `skip-evidence` label and a `skip-evidence: <reason>` line in the body ([VERIFICATION.md](VERIFICATION.md)).

### A check is red

1. Read the sticky comment on the pull request: the failed job, the reason, and whether the pull request caused it.
2. Ask what is left in one call: `tools/dash prs ready --pr owner/repo#n`.
3. Fix the root cause on the branch. If the failure is on `main` and not yours, merge `main` into the branch after the fix lands there.
4. If the only red is a cancelled run that a later run replaced, nothing is wrong: the queue sets superseded runs aside (`tools/check_rollup.py`). Re-run a cancelled check that nothing replaced.

### A pull request conflicts

Do not rebase and do not force-push. For a branch that is only behind, merge the base in (the PR queue's `update-branch` does this). For a real conflict:

```bash
tools/dash conflicts sweep
```

The sweep takes each conflicting pull request up the tiers: a script first, then a capped small model, then a larger one, then the `jev:needs-human` label. A model's resolution gets `needs-amr` and the second read. A conflict in a generated file is resolved by regenerating it; a pull request that edited a main-only file takes `main`'s copy back with `git checkout origin/main -- <file>` ([JEV.md](JEV.md)).

### See what waits on the maintainer

```bash
tools/dash decisions
tools/dash prs --who amr --limit 200
tools/dash prs plans
```

In the console: Overview → _Waiting on you_, then Fleet → PR queue → _Decide_. A question an agent asked is answered on the page or by ticking exactly one box in its comment on GitHub; only the maintainer answers.

### Merge

The maintainer merges a gated pull request on GitHub; the PR queue's drawer gives the command. An agent merges only when all of this holds:

1. `tools/dash prs ready --pr owner/repo#n` says `ready` with `merge: agent`, read live, immediately before.
2. The second read is recorded on the pull request where § 12.8 asks for one, by a session that wrote none of it.
3. The merge is a merge commit pinned to the head that was read: `gh pr merge <n> --repo owner/repo --merge --match-head-commit <sha>`.

If any item fails, the agent waits and says what is left.

### Cut a release

In a fleet repository, write Conventional Commits and let release-please keep the release pull request current; the maintainer reviews the version and changelog and merges it. To adopt the pipeline, seed the sdlc kit, whose release caller calls the hub's `release-please.yml@v2` (a dry run without `--apply`):

```bash
tools/fanout.sh --kit sdlc --target <name>
```

`tools/adopt-release.sh <repo>` seeds the older release-pipeline kit instead. Its caller of `bamr87/.github`'s `release-please.yml` is a legacy caller that UPS-REPO-21 reports, and it stops when the repository already has a `release.yml` ([specs/WORK.md](specs/WORK.md#rollout)).

The hub's own releases are cut by hand after the changelog pull request merges ([WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md#cutting-a-release)):

```bash
git fetch origin && git checkout <merge-sha>
git tag -a vX.Y.Z -m "vX.Y.Z — reusable workflow interface"
git push origin vX.Y.Z
gh release create vX.Y.Z --verify-tag --title "vX.Y.Z" --notes "See CHANGELOG.md"
git tag -fa vX -m "vX → vX.Y.Z" vX.Y.Z^{}      # a minor or patch release moves the floating major
git push --force origin refs/tags/vX
python3 tools/test_template_pins.py
```

A major release creates the new `vX` instead and leaves the previous major where it is.

A release is the maintainer's to ratify (constitution § 4).

### Roll back

| What went wrong | Roll back by |
| --- | --- |
| A merged change | A revert in a new pull request; the trunk blocks force-pushes and deletions |
| A reusable-workflow release | Pointing the floating `vX` back at the previous `vX.Y.Z`, then fixing forward in a new patch; an immutable tag is never moved |
| A deployed image | Promoting the previous known-good digest (§ 21.2) |
| A loop that misbehaves | Turning its switch off, then fixing it by pull request |
| A wrong console write | A new plan that sets it back; the audit record holds the before and after of every operation (§ 11.6) |

### Pause or resume a loop

```bash
tools/dash switches list
```

Flip it on the console's Switches page (preview, confirm, apply), then commit the `_data/fleet.yml` edit in a pull request the same day. A switch added to a running loop defaults on (`!= 'false'`); a new loop ships off until its variable is `true`, as `repo-scout.yml`, `fleet-pm.yml` and `link-check.yml` did.

### Run a loop's agent step locally

```bash
tools/dash loop list
tools/dash loop plan repo-scout --target SCHEMA
tools/dash loop run repo-scout --target SCHEMA --rehearse
tools/dash loop show --latest
tools/dash loop budget
```

A rehearsal spends nothing. A live run is capped by `_data/fleet.yml` `budget.loops` and leaves its record under `.fleet/runs/<run_id>/`. Filing what a run produced (`loop publish <run_id> --apply`) is a GitHub write: the maintainer types `--apply`, and it files only bytes identical to the reviewed preview (constitution § 11.8).

### The weekly routine

| Day | Command | What it does |
| --- | --- | --- |
| Friday | `tools/dash weekly close` | Saves local work, reports what to tidy, gives every open pull request and issue one disposition |
| Saturday | `tools/dash weekly prepare` | Checks next week's schedule can run: switches, credentials, budget, data freshness |
| Sunday | `tools/dash weekly plan` | Ranks the week into Decide, Finish, Unblock and Do, and writes the Monday brief |
| Any | `tools/dash weekly confirm --apply` | The maintainer's one yes: mirrors local-only branches to `wip/mac/`, applies the project plan, opens the weekly pull request |

No stage merges or closes anything ([WEEKLY.md](WEEKLY.md)).

### Bring a repository onto the standard

1. Audit it: `tools/dash audit <name>` and `tools/dash spec check projects/<name>`.
2. Seed the SDLC kit, a dry run until `--apply`: `tools/fanout.sh --kit sdlc --target <name>`. It adds what the repository lacks of `.github/sdlc.yml`, `AGENTS.md`, the `CLAUDE.md` pointer, `CHANGELOG.md`, `docs/adr/` and the release caller of the hub's `release-please.yml@v2` with its config, and never overwrites a file ([`templates/sdlc/`](../templates/sdlc/README.md)). Validate the profile with `python3 templates/sdlc/test_sdlc_kit.py --target <repo>`.
3. Fan out the other kits it lacks the same way (`tools/fanout.sh --kit <kit>`: `community`, `governance`, `agent-context`, `pr-review`, `schema`, `standardize` and more); the AI harness baseline goes out with `tools/dash harnesses deploy --target <name>`.
4. Adopt verification: `tools/dash verify deploy --target <name>`.
5. Plan branch protection: `tools/dash protect <owner/repo> --checks 'ci / ci'`. The plan is anyone's to read; `--apply` is the maintainer's.

Each step is its own pull request in that repository.

### Propose a rule or record a decision

A rule: add `docs/amendments/proposed/<slug>.md` from [`0000-template.md`](amendments/0000-template.md) with `**Number:** NEW`, and the constitution edit it describes, in one pull request. It is gated; the maintainer's merge ratifies it and the post-merge job numbers and records it. A decision: add `docs/adr/NNNN-slug.md` from the ADR template with its index row; its merge accepts it, after a second read if an agent merges it (the tools still hold ADR pull requests for the maintainer; see _Known differences_). A waived SHOULD row: add it to `.github/sdlc.yml` `deviations:` with a reason and an `until` date, and to `## Standard deviations` in `AGENTS.md`.

### An expedite sprint

One top-priority, time-boxed sprint may be active fleet-wide. All three gates are the maintainer's: declaring the item in `_data/work_queue.yml` with its appetite, approving the spec, and the merge. It skips no check, eval, gate or switch, and stops at its cap ([EXPEDITE-SPRINTS.md](EXPEDITE-SPRINTS.md), constitution § 27).

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| A pull request has no checks at all | It was opened with `GITHUB_TOKEN`, and GitHub fires no workflow events for refs that token pushes | Open automation pull requests with `FLEET_TOKEN`; the maintainer closes and reopens one that is stuck |
| GitHub shows a pull request red, the PR queue shows it green | A cancelled run was superseded by a later run of the same check (`false_red`) | Nothing; the queue's state is the gate's rule |
| The drift check fails on `CATALOG.md` or `docs/README.md` | A pull request edited a main-only generated file | `git checkout origin/main -- <file>` |
| `tools/check-drift.sh` fails locally and passes in CI | macOS ships bash 3.2 | `brew install bash`; the gate needs bash 4 or newer |
| Two pull requests conflict on `features.yml` or `CHANGELOG.md` | One of them wrote a numbered row | Move the entry to a fragment |
| `python-tests` did not run | Every file the pull request touches is under `docs/` and outside the few paths that still run it | By design |
| A commit appeared on my branch | `markdown-oneline.yml` unwrapped prose on a same-repository pull request | `git pull` before the next push |
| No release pull request appears | No commit since the last tag is of a type the repository's release-please config releases (`chore:` never does; `docs:` does only in the `simple` config); or the release credential cannot open a pull request | Land a `fix:` or `feat:`; read the _Find the release credential_ step ([RELEASES.md](RELEASES.md#when-the-release-pr-cannot-be-opened)) |
| An `agent:ready` issue is never implemented | An open `Blocked by` issue, the per-run caps, or a failed handoff (criteria written as plain bullets) | `tools/dash issues handoff check --repo R --issue N` |
| A pipeline pull request stays a draft | `human-review`, a `security` type or `size:xl`, or the verdict check failing | `tools/dash issues verdict check --repo R --pr N` |
| A scheduled loop did not run | Its switch is off, or a held level above it is | `tools/dash switches list` |
| A scheduled agent step ended with a warning and did nothing | The Claude usage window was spent; a 429 is capacity, not a defect | Wait for the window, or dispatch it later |
| The console refuses an apply | The target moved since the preview, GitHub writes are off, or the action is disabled (merge, close) | Plan again; check `DASH_CONSOLE_GITHUB_WRITES` |
| `tools/dash protect --apply` printed a plan and exited 3 | It was run by an agent, in CI or without a terminal | The maintainer runs it and types the repository's name |
| A red pull request was merged, or GitHub's auto-merge merged before the checks finished | No fleet repository but bashcrawl requires a check on its default branch, so GitHub enforces nothing (_What GitHub enforces_) | Merge only after `tools/dash prs ready`; never `--auto` |
| A gated pull request shows the `unlabelled` flag | It has no `needs-amr` label, or the repository has no such label | The queue's `needs-amr` action, after the label exists there |

## Files

| File | What it holds | Written by |
| --- | --- | --- |
| [`docs/constitution.md`](constitution.md), [`docs/amendments/`](amendments/README.md) | The rules, and how they changed | An amendment pull request the maintainer merges |
| [`AGENTS.md`](../AGENTS.md), `CLAUDE.md` | How to work in the repository; `CLAUDE.md` imports it | A gated pull request |
| [`PRD.md`](../PRD.md), [`docs/features/features.yml`](features/features.yml) | Requirements and features, with stable ids | `PRD.md` by a pull request the maintainer merges; on `main`, new features and requirements are compiled from `features.d/` fragments and the PRD's _Feature catalog_ block is regenerated |
| [`docs/adr/`](adr/README.md) | Hard-to-reverse decisions | A gated pull request; status lines by the `ratify` job |
| [`CHANGELOG.md`](../CHANGELOG.md) | What shipped | release-please in a fleet repository. In the hub: `[Unreleased]` is compiled from `docs/changelog.d/` at merge and version headings are cut by hand with the tags (the UPS-REPO-21 deviation) |
| [`.github/sdlc.yml`](../.github/sdlc.yml) | The repository's SDLC profile and deviations | A gated pull request |
| [`.github/pull_request_template.md`](../.github/pull_request_template.md), `.github/ISSUE_TEMPLATE/` | The pull-request template and the issue forms | In the hub, its own files, changed by a gated pull request; in a fleet repository, the community kit |
| [`_data/projects.yml`](../_data/projects.yml), `.gitmodules` | The registry and the submodule definitions | A pull request (gated for `.gitmodules`); reconciled daily |
| [`_data/fleet.yml`](../_data/fleet.yml) | Toolchains, schedules, caps, budgets, switches, models, the token contract | A gated pull request |
| `_data/roadmap.yml`, [`_data/work_queue.yml`](../_data/work_queue.yml) | Cross-repository initiatives; the human's order for the loops | Fragments on `main`; the Work board, then a commit |
| `_data/issue_pipeline.yml`, `_data/fleet_triage.yml`, `_data/agents.yml`, `_data/conformance.yml`, `_data/features_index.yml` | Committed snapshots the loops publish | Their workflows, through `publish-data` |
| [`_data/checks.yml`](../_data/checks.yml) | Which check each path owes | A pull request; read by `tools/focus.py` |
| [`docs/specs/`](specs/README.md), `_data/specs.yml` | The Universal Project Standard and its generated twin | A gated pull request; `_data/specs.yml` is regenerated by `tools/gen-specs-data.py` |
| [`templates/`](../templates/README.md) | The kits that seed the standards | A gated pull request; snapshot to `archive/` and bump `VERSION` first |
| `test/verify/scenarios/`, `test/evidence/` | User scenarios and the proof they left | The author; the runner |
| `.fleet/` (gitignored) | Local state: loop runs, the PR queue's cache, plans and audit records, the decision index | The local tools |

## Known differences between sources

These are places where two documents this page cites say different things. Each is the owning document's to fix.

- **Squash or merge commit.** [RELEASES.md](RELEASES.md) and the community kit's [`CONTRIBUTING.md`](../templates/community/CONTRIBUTING.md) still describe the pull-request title as the squash subject, while constitution § 12.2 and [BRANCHING.md](BRANCHING.md) require a merge commit. BRANCHING.md records the kit wording as ADR 0015's second phase. Until then, write both the branch's commits and the pull-request title as Conventional Commits, so the history release-please reads is right whichever way a repository merges.
- **Where the release workflow lives.** [RELEASES.md](RELEASES.md) opens by placing the shared release workflows in `bamr87/.github`, and its pipeline listing still names them there; decision D3 in [specs/WORK.md](specs/WORK.md) and the sdlc kit call the hub's own `release-please.yml@v2`, and specs/WORK.md calls a caller of the `bamr87/.github` one a UPS-REPO-21 failure that only warns during the rollout.
- **The review gate's reach.** Constitution § 12.3 gates constitution and amendment changes, labelled pull requests, and any change another rule of the constitution or of the repository's own calls gated; the tools hold a longer list of paths, and no single rule names that list (see _Review and merge_ above).
- **Who accepts an ADR.** Constitution § 12.3 and § 12.8, as amendment 0043 left them, let an agent merge an ADR after a second read. [adr/README.md](adr/README.md#lifecycle) and [JEV.md](JEV.md) still call an ADR pull request gated, and `tools/weekly/closeout.py` still holds `docs/adr/`; amendment 0043 names updating them as follow-up work, and until then the tools are stricter than the rule.
- **Pushes to `main`.** [BRANCHING.md](BRANCHING.md) names two sanctioned exceptions to "nothing is pushed to `main`" in its model and a third, JEV's numbering commits, in its limits.
- **The fleet ruleset.** [BRANCHING.md](BRANCHING.md) describes the default branch carrying the `fleet-default-branch` ruleset, and `_data/fleet.yml` `branches.protection` declares it; on 2026-12-12 no fleet-owned repository had it, and only bashcrawl protected its default branch at all, with the older classic protection.
- **Squash in the automated lanes.** § 12.2 and BRANCHING.md make the merge commit the fleet's method. The `publish-data` fallback and the it-journey, zer0-mistakes and gitorio lanes squash (zer0-mistakes allows nothing else), and githubai's may.
- **Readiness and the gate on a false red.** Readiness and the _Ready to merge_ review set a superseded cancelled run aside and can say an agent may merge; the gate verdict reads GitHub's `UNSTABLE` merge state as wait, so the queue hands that pull request to the maintainer. Neither one checks the § 12.8 second read.
- **`skip-evidence`.** [VERIFICATION.md](VERIFICATION.md) calls it the fleet's waiver of visual evidence; in the hub only QA Lead reads it, and QA Lead is off.
- **The governance trace.** [`AGENTS.md`](../AGENTS.md) says to check the `Governed by:` line with `tools/governance_trace_lint.py`; no workflow runs it, so it shows only as a readiness note.
- **[PR-QUEUE.md](PR-QUEUE.md) and the code.** It describes the queue's check collapse as `check_rollup.py`'s rule, though the queue also sets aside stale, passing and skipped runs; it says `checks_green` does not use `check_rollup.py` yet, though it does; and its merge-plan skips leave out the merge-state and settings ones.
- **The hub's pull-request template.** UPS-WORK-03 asks every repository except a fork for the `fleet-dod` block; the hub's own template is a different one and has none.
- **The evolution loop's cron.** `_data/fleet.yml` `schedule.repo_evolution` and the header of [EVOLUTION.md](EVOLUTION.md) agree; that document's configuration section still lists `0 9 * * 1` as the default.

## Proposed, not in force

| Proposal | Where | What it would change here |
| --- | --- | --- |
| Staged promotion (`devl`, `staging`, a release the maintainer merges) | [bamr87/bamr87#1224](https://github.com/bamr87/bamr87/pull/1224) | The branch model and stages 9 to 11 |
| One pipeline contract for fleet CI/CD | epic [bamr87/bamr87#1178](https://github.com/bamr87/bamr87/issues/1178) | Stage 7 and the release rows |
| SDLC cadences and attention budgets | epic [bamr87/bamr87#1228](https://github.com/bamr87/bamr87/issues/1228) | The schedule and the weekly routine |
| The `fleet-default-branch` ruleset on each default branch | [BRANCHING.md](BRANCHING.md#the-fleet-ruleset), `tools/dash protect` | GitHub would enforce merge commits and the CI gate, and native auto-merge would wait for that gate |
| Standing approval for reversible pull-request actions | [PR-QUEUE.md](PR-QUEUE.md#standing-approval) | Who applies `ready`, `update-branch` and `rerun` |

## Keeping this page current

A pull request that changes a rule, a gate, a label, a schedule or a console page this manual describes updates this page in the same pull request (README-last), and re-captures any screenshot that no longer matches (constitution § 24.6). The images and what each shows are listed in [`assets/guides/SDLC/README.md`](assets/guides/SDLC/README.md).

## See also

- Rules: [constitution.md](constitution.md), [amendments/](amendments/README.md), [`AGENTS.md`](../AGENTS.md), [specs/WORK.md](specs/WORK.md), [specs/QUALITY.md](specs/QUALITY.md), [specs/DOCS.md](specs/DOCS.md)
- Plan: [PROJECTS-FRAMEWORK.md](PROJECTS-FRAMEWORK.md), [WORK-BOARD.md](WORK-BOARD.md), [ISSUE-PIPELINE.md](ISSUE-PIPELINE.md), [SCOUT.md](SCOUT.md), [PM.md](PM.md), [SPEC-DRIVEN.md](SPEC-DRIVEN.md)
- Build and verify: [DEVELOPMENT.md](DEVELOPMENT.md), [BRANCHING.md](BRANCHING.md), [SUBMODULES.md](SUBMODULES.md), [ARCHITECTURE.md](ARCHITECTURE.md), [VERIFICATION.md](VERIFICATION.md), [VISUAL-EVIDENCE.md](VISUAL-EVIDENCE.md), [DEPENDENCIES.md](DEPENDENCIES.md)
- Review and merge: [PR-QUEUE.md](PR-QUEUE.md), [DECISION-INDEX.md](DECISION-INDEX.md), [JEV.md](JEV.md), [`templates/pr-review/`](../templates/pr-review/README.md)
- Release and deploy: [RELEASES.md](RELEASES.md), [WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md), [DOCKER.md](DOCKER.md), [PLATFORM.md](PLATFORM.md), [CLOUDS.md](CLOUDS.md), [CONSOLE-PAGES.md](CONSOLE-PAGES.md)
- Operate: [ORCHESTRATION.md](ORCHESTRATION.md), [HARNESS-OPS.md](HARNESS-OPS.md), [HARNESS.md](HARNESS.md), [DAILY-ANALYSIS.md](DAILY-ANALYSIS.md), [WEEKLY.md](WEEKLY.md), [EVALS.md](EVALS.md), [AGENT-EFFICACY.md](AGENT-EFFICACY.md), [WORKFLOW-ATLAS.md](WORKFLOW-ATLAS.md)
- The console: [`tools/console/README.md`](../tools/console/README.md), [DASH.md](DASH.md#the-dash-cli)
