# Standing rules and gotchas

> The hub's standing rules for workflows and agents, and the local-session gotchas, moved out of AGENTS.md so the file every session loads stays inside its UPS-DOC-08 budget.

AGENTS.md keeps a one-line summary of each and links here. Each rule came from an incident; the linked doc tells it. The constitution wins where they disagree.

## Standing rules for workflows and agents

Each of these came from an incident; the linked doc tells it.

- **Never end a workflow in a bare `git push` to a protected branch** — publish through `.github/actions/utilities/publish-data`, which falls back to a PR ([docs/DAILY-ANALYSIS.md](docs/DAILY-ANALYSIS.md)).
- **Prefer `needs:` over `workflow_run`** — a skipped upstream silently skips the follower.
- **A PR or push check never reads the whole fleet** — every run in a repo shares one `GITHUB_TOKEN` quota, so a fleet-wide scan on each PR spent it and failed unrelated workflows; fleet reads run on a schedule ([docs/WORKFLOW-OPTIMIZATION.md](docs/WORKFLOW-OPTIMIZATION.md#2026-11-05--a-status-you-can-trust)).
- **Every CI failure is explained on its PR** — `pr-review.yml` keeps one sticky comment per PR saying why each check failed and whether the PR caused it, adds an AI analysis of each failed run (root cause, cause, fix: one tool-less, one-turn, capped Claude call per failed run attempt, `vars.PR_AI_ANALYSIS_ENABLED`), and deletes it when nothing is failing (constitution § 19.10–19.11, [templates/pr-review/](templates/pr-review/README.md)).
- **A PR that must run CI is opened with `FLEET_TOKEN`, never `GITHUB_TOKEN`** (GitHub fires no workflow events for refs it pushes), and the token is probed with `gh api user`, not presence-checked ([docs/ISSUE-PIPELINE.md](docs/ISSUE-PIPELINE.md)).
- **A fleet-wide secret is written hub-first**, and the fan-out aborts if the hub refuses. Every fleet-scoped secret is named in `token-rotation.yml`'s `env:` (a workflow cannot enumerate `secrets.*`; drift check (l) gates the list) ([docs/TOKEN-ROTATION.md](docs/TOKEN-ROTATION.md)).
- **No hub cron fires on the hour** (`:07` housekeeping, `:37` the daily agent chain, fleet AI crons at 11:00 UTC or later); every hub `schedule:` is declared in `_data/fleet.yml` `schedule:` (`test_schedule.py`).
- **AI runs in a local session when one can do the job** — an interactive Claude Code session, or `claude -p` through `tools/dash loop` and `tools/dash conflicts`, with JEV's tiers, caps and ledger; a CI agent step is the fallback for work that must react inside GitHub or when no local host is up, and new AI work ships with a local entry point first (constitution § 10.9).
- **Every agent is registered and measured** — a new AI workflow, JEV loop step, conflict tier or LaunchAgent lands with its `_data/agents.yml` entry (`tools/dash agents`; drift check (p) fails the PR otherwise), and its KPIs, sources and exemptions live in `_data/fleet.yml` `harness.efficacy` / `sources` / `agents`, never in the agent's own prompt. The 2026-11-07 review found agents failing silently on numbers nobody checked, with inputs nobody refreshed (constitution § 29, [AGENT-EFFICACY.md](docs/AGENT-EFFICACY.md)).
- **A harness is built to the standard, and a kit copy stays the kit's** — every workflow that reaches a model, by any route, is graded against `_data/fleet.yml` `harnesses.standard` (`tools/dash harnesses`, `/harnesses`), and a new one lands on a fleet route (`ai-lane.yml`, `claude-run`, the kit's `claude.yml`) with an exact model, its caps and its switch. Change a kit-seeded workflow in the kit, never in the copy: an edited copy is skipped by every later upgrade. On 2026-11-11 the inventory knew one route and had missed 56 of 117 AI workflows, and the hub's own `claude.yml` had been hand-edited away from the kit whose stamp it carried ([HARNESS-OPS.md](docs/HARNESS-OPS.md#the-harness-standard)).
- **Merge conflicts resolve themselves** — JEV resolves them by script, then with a capped model in a local session; CI runs only the script tier, and a model's resolution needs a second read (constitution § 12.7–12.8, [docs/JEV.md](docs/JEV.md)).
- **Every scheduled agent loop has a `vars.<NAME>_ENABLED` kill switch** that a manual dispatch bypasses; one added to a running loop defaults on (`!= 'false'`).
- **Actions cost is read from GitHub's billing meter**, never from run wall-clock; external mirrors never enter fleet totals ([docs/WORKFLOW-OPTIMIZATION.md](docs/WORKFLOW-OPTIMIZATION.md)).
- **A spent Claude usage window is capacity, not a defect**: every scheduled agent step is `continue-on-error` and its `claude-cost` step runs with `usage-limit: skip`, so a 429 is a warning while every other failure still fails the job (`test_ai_budget.py` pairs them) ([AI-INTEGRATION.md](docs/AI-INTEGRATION.md#spend-guardrails)).
- **Claude auth follows each repo's `CLAUDE_AUTH_ORDER`** (default `oauth` — OAuth only for now: `ANTHROPIC_API_KEY` is disabled since 2026-11-15 and no call site passes it — set in `_data/fleet.yml` `ai_auth:`), and every headless call is capped by `--max-budget-usd` from `fleet.yml` `budget:` (`test_ai_budget.py`); a budget hit fails the cost step ([docs/AI-INTEGRATION.md](docs/AI-INTEGRATION.md)).
- **No expression in a composite action's `description:`** — the manifest is a template and the action fails before any step runs (drift check (l)).
- **Work by the DevOps methodology (constitution § 10)**: every task is an issue/PR on the [Fleet project #14](https://github.com/users/bamr87/projects/14) with Status and Priority set; multi-phase work is an `epic` (`#6E40C9`) with ordered sub-issues carrying scope, acceptance criteria and guardrails; nothing on Amr's Mac changes before an explicitly approved deploy step; new tools are read-only with allowlists, caps, time limits and redaction; AI cost is labelled "API-equivalent (estimate)". Without the `project` scope (`gh auth refresh -s project`), say so — never change auth yourself.
- **GitHub write-back only through § 11** (amendment 0006 `projects-write-back`): change projects, items, issues or PRs from the harness only via `tools/console/gh_projects_write.py` — plan first, show the diff, apply only after the user confirms (`confirm=true`, same `plan_id`, `HARNESS_PROJECTS_WRITES=1`); never merge, delete or change settings; never print `PROJECTS_TOKEN`.
- **Fan-outs are dry-run by default, PR-only and additive** (`tools/fanout.sh`); agents open PRs and never merge.

## Gotchas

- **The site:** `tools/dash serve` builds it at `/` on :4000; Pages serves it under `/bamr87/`, so every in-app link goes through React Router's `basename` and every file URL through `asset()` (`web/src/api/backend.ts`) — never a bare `/path`. A new route needs a row in `snapshot.STATIC_ROUTES` (`test_pages.py` holds them equal). Production builds `tools/console/build-pages.sh` into `_site`, then `tools/dash-gen machine-api --out _site` ([docs/MACHINE-API.md](docs/MACHINE-API.md)).
- **The fleet is many compose projects, not one:** `include:` would silently keep one of five services called `jekyll`. Each repo is its own project; they share the core's Postgres, Redis and Phoenix over the narrow `fleet-net` and one port map (`_data/ports.yml`; overrides in `compose/overrides/`, never in a submodule). The project name is pinned to `fleet` so worktrees share volumes ([docs/CONTAINERS.md](docs/CONTAINERS.md)).
- **Images:** versions come from `_data/fleet.yml` `images:` (Ruby is 3.4, not 4.0: `github-pages` caps it). A Postgres major bump orphans local volumes; migrate with `tools/dash dev db-upgrade <project> --yes` — for the hub core's `db`, `tools/pg-major-upgrade.sh --service db --yes -- --project-directory .`, which `dash up` names when it refuses ([docs/DOCKER.md](docs/DOCKER.md)).
- **Shared surface code lives in `tools/fleetcore/`:** a view, key binding, colour or job-API call the console and the TUI both use goes there, never into one of them. The `fleet` MCP server (`.mcp.json`) is built on the same core.
- **Consumed interfaces:** `_data/harness_registry.yml` (`schema: harness-registry/v1`) is read by GitFactory's Fleet Studio — additive changes are free, renames bump the marker ([docs/HARNESS-OPS.md](docs/HARNESS-OPS.md)).
- **Local sessions run zsh on macOS:** the Bash tool's shell is zsh with BSD tools and no `timeout`, and its traps were over a quarter of the failed tool calls in the week to 2026-11-07. An unquoted `echo ====` separator is a `=command` lookup that aborts everything after it (`(eval):1: ==== not found`): write `echo '== x =='`. An unmatched glob fails in the shell before the command runs, so `2>/dev/null` cannot hide it (`no matches found`): quote a glob the program expands itself (`--include='*.py'`, `find -name '*.yml'`). `set -- $var` does not split. A multi-line script runs as `bash <<'EOF' … EOF`, which is bash 5. `python3 -I` also drops the `PYTHONPATH` that `tools/devtools-env.sh` puts PyYAML on: keep `-I` for scripts that read untrusted downloads and run hub tools as plain `python3`.
- **To wait**, use `run_in_background` and its notification, or Monitor; `sleep N; <check>` is refused.
- **Search the index before grepping:** `code_search` on the `fleet` MCP server (`tools/dash index search`) finds a concept across hub and submodules in one call, `lake_recall` (`tools/dash lake recall`) how a past session handled it; `grep` the exact symbol after ([OBSERVABILITY.md](docs/OBSERVABILITY.md#the-code-index)).

## Agent roles (constitution § 26)

Amr's split (amendment 0032 `claude-code-executes`):

| Actor | Does | Does not |
| --- | --- | --- |
| **Claude Code** (local CLI or console-/workflow-dispatched) | Execute software changes and Harness Console–bound apply/jobs; open implementation PRs | Merge gated PRs; change settings; print secrets |
| **Grok bots** (Grok Bot primary, Platform Architect, Fleet Ops, Tools, Sites, Content & Comms, Researcher, Bashcrawl & Games, Law AI Lead, and their subagents) | Propose **direction-setting** amendment PRs (constitution + `docs/amendments/proposed/` + `docs/changelog.d/`); file/comment issues; hand off execution | Open software/console implementation PRs; apply console execution write-back; merge |

**Handoff:** a Grok bot that needs software or console work files a Fleet issue (and/or console job) with goal, acceptance criteria and constraints for Claude Code to execute.

**Fallback:** if Claude Code is unavailable or out of budget, stop and wait for Amr's explicit OK — do not silently implement as a Grok bot.

Details: [`docs/constitution.md`](docs/constitution.md) § 26; [`docs/amendments/0032-claude-code-executes.md`](docs/amendments/0032-claude-code-executes.md).

## Grok ↔ Claude Code governance (constitution § 28, amendment 0031)

- **Grok bots (direction):** constitution, amendments, PRD, features, roadmap, research, assessments. They hand off software/console work by opening a Fleet issue or console job stating the requirement, acceptance criteria and a link to the **ratified** governing amendment or FR.
- **Claude Code (execution):** every software change and console job, against that spec; the PR body carries `Governed by:` (amendment and/or `FRn`/`NFRn`/`FR-NEW:<key>`). Check with `python3 tools/governance_trace_lint.py check --body-file BODY.md` (warn-only).
- **Before merge:** a Grok bot reviews the result for alignment with direction, not the code.
- **Escalation:** if Claude Code is unavailable or out of budget, work stops until Amr approves an alternative path.
- No orphan changes. Only Amr ratifies, by merging.
