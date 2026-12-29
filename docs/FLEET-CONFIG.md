# fleet.yml field guide

> The prose behind each section of `_data/fleet.yml`: what the section is for, who reads it and why its values are what they are. The file keeps one pointer line per section and its inline comments, so the configuration every agent loads stays short.

Each section below is the banner that used to sit above its key in `_data/fleet.yml`, moved here verbatim on 2026-12-19. Edit the text here; edit the values there. A new section adds its prose here and a one-line pointer above its key.

## images

Images — the container image versions every Dockerfile and compose file in the fleet tracks. The Docker-side twin of `toolchain:` above, and the ONLY place a version is bumped: tools/docker_harmonize.py rewrites each repo to match, and drift check (n) flags the ones that have fallen behind.

Only the VERSION lives here. A file keeps its own tag variant (-alpine, -slim), because the variant is a per-image decision; `bookworm` is rewritten to `trixie` (Debian 13, current stable). Floating tags (`latest`, bare `alpine`) are already "latest" and are left alone, matching the dependencies policy.

DELIBERATE PINS WIN. A comment on or directly above an image line containing "pinned", "bump deliberately", "do not bump" or "fleet-pin" freezes that image's whole family in that repo — law-ai pins Postgres 16 (dump/restore note) and keeps its own Ollama/Phoenix versions for reproducible eval runs.

Third-party service images (neo4j, qdrant, ollama, grafana, …) are NOT managed here: they version independently and a repo owns its own choice.

This block governs CONTAINER images only. `toolchain:` above and `variables:` below govern the CI RUNNERS (standard-ci.yml falls back to Node 20) and are deliberately separate: moving every repo's CI runtime is its own fleet-wide, outward-facing change (`dash config sync`), not a side effect of a Dockerfile.

```text
node "24"   Active LTS. Node 26 is "Current" and becomes LTS in Oct 2026 — one
            line to bump then.
ruby "3.4"  NOT 4.0. The github-pages gem declares `Ruby >= 2.6, < 4.0`, so 4.0
            cannot resolve for any Jekyll site in the fleet (verified 2026-09-21).
nginx "1"   Mainline major: `nginx:1-alpine` floats to the newest 1.x.
```

WARNING — a Postgres MAJOR bump orphans existing local volumes: the new server refuses data written by an older major. Dev data is disposable (`docker compose down -v`) or `pg_dumpall` first. Postgres 18 also moved its data directory, so the harmonizer rewrites the volume mount for you.

## dependencies

Dependencies — the fleet-wide version policy: ALWAYS LATEST.

Decision (2026-08): every repo installs whatever is newest at build time. No exact pins, no version ceilings, no committed lockfiles. Breakage is expected to surface in standard CI and flow through the daily fleet-pulse loop (triage → doctor draft PR) instead of being prevented by pinning. Accepted tradeoffs, on the record: builds are not reproducible, and a bad (or malicious) upstream release reaches CI the day it ships — the fleet trades both for zero update maintenance.

Applied by: tools/unpin-deps.sh (one repo), the deps-latest kit in tools/fanout.sh + fanout.yml (kit `deps-latest`, fleet-wide PRs), and the hub's own tree. Full policy: docs/DEPENDENCIES.md

## branches

Branches — the fleet's branch model, declared once (docs/BRANCHING.md, ADR 0015, UPS-QA-35/36).

One long-lived branch per repo; every other branch is short-lived and lands by pull request with a MERGE COMMIT (constitution § 12.2: never squash or rebase). tools/branch_policy.py reads this block to classify a branch name (`classify`), and to plan, apply or audit the default branch's protection as ONE named ruleset per repo (`dash protect`: a dry run unless --apply; `--check` audits). test_branch_policy.py holds every branch name the hub's own tools create to a prefix declared here, and jev ratify's automation prefixes to the `automation` list.

A prefix is matched literally against the start of the name; the most specific (longest) declared prefix wins, so `chore/jev-ratify` is automation although `chore/` is a work prefix. A loop that reuses one stable branch under a work prefix (`chore/standardize-baseline`, `ci/pr-review`, …) names it in its own code; jev ratify reads those from the workflows' `branch:`.

## schedule

Loop cadence (UTC) — the hub's SCHEDULE MAP. Every hub workflow that carries a `schedule:` is declared here with the SAME cron; test_schedule.py fails on any divergence in either direction (update_submodules once said weekly here and ran daily for months).

```text
Two placement rules, both asserted by that test:
  * never on the hour. GitHub delays and drops :00 schedules under load,
    and 06:00 was where four AI crons collided (2026-09 review). Hub
    housekeeping fires at :07, the daily agent chain at :37.
  * the hub owns 02:00–10:59. Fleet repos should place their own AI crons
    from 11:00 UTC onward, off the hour — harnesses.throughput caps AI crons
    per UTC hour at 3, and the hub's chain already takes one slot in each
    of 05, 07 and (Mondays) 10.
```

The daily chain is ordered by data flow: pulse publishes the triage snapshot (05:37) → issue-pipeline reads it (07:37) → build-dash republishes the site once, after the morning's last data push (08:37).

## remediation

Remediation — the auto-fix loop's guardrails.

These are deliberately conservative. The loop opens DRAFT PRs and the caps bound blast radius: an agent that misreads a signal can waste a review, not a weekend.

## ai_reconcile

AI-activity reconciliation — the audit behind `dash ai check`.

ai_activity.py shadow-prices local Claude Code usage from a HAND-MAINTAINED pricing table, hand-written aliases, and its own dedupe, and writes a gitignored file nobody diffs. There is no CI signal that could catch drift there, which is why an audit is the only mechanism available: the table silently lost `claude-opus-5` for two months and reported the most expensive model in the lineup as free (bamr87/bamr87#130).

`ai_reconcile.py` re-reads the same ~/.claude transcripts through ccusage and compares per (day, model). Local-only, on demand — the data does not exist on a runner, so this never runs in CI.

Consumed by: .github/scripts/dash-gen/ai_reconcile.py

## issue_pipeline

Issue pipeline — the three-tier loop that turns an open issue into a merge-ready pull request. Counterpart to `remediation:` above: that one fixes broken WORKFLOWS, this one resolves ISSUES.

```text
  T1 intake     enrich, gather evidence in an isolated virtual environment,
                label, prioritize, assign an owner  → `agent:ready`
  T2 implement  branch, implement, open a DRAFT PR  → `agent:in-pr`
  T3 complete   drive CI green, tests + docs, mark ready for review
```

Stage lives in LABELS, not in a database: a human re-queues, skips, or stops any issue by editing one label, and a lost run resumes from current state instead of dying with the event that would have chained it.

```text
Consumed by:
  - .github/scripts/dash-gen/issue_pipeline.py  — queues, caps, taxonomy
  - .github/workflows/issue-pipeline.yml        — the three agent tiers
  - tools/issue-evidence.sh                     — evidence timeout
Full doc: docs/ISSUE-PIPELINE.md
```

## evolution

Repo evolution — the weekly PROACTIVE loop's guardrails.

Fourth sibling of `remediation:` (broken workflows), `issue_pipeline:` (filed issues), and `rotation:` (credentials). Those three REACT to a signal; this one improves what nobody filed a ticket for — documentation accuracy, onboarding, clarity, small correctness gaps — in each opted-in submodule's own upstream repo, as a DRAFT pull request there. Driven by .github/workflows/repo-evolution.yml (`schedule.repo_evolution`), planned by `dash-gen targets` (.github/scripts/dash-gen/evolution.py), runnable by hand as `dash evolve --repo <name>` / `--all`.

WHY A SCHEDULED AI LOOP IS ACCEPTABLE HERE

## weekly

The weekly routine (docs/WEEKLY.md, tools/weekly/, `tools/dash weekly`).

Three stages, one a day. Friday CLOSES the week: everything that exists only on this Mac is saved, the checkouts return to main, and every open pull request and issue in the fleet gets one disposition. Saturday PREPARES: can each activity scheduled for next week run. Sunday PLANS: the ranked plan, the week day by day and the Monday brief. ONE LaunchAgent runs them (tools/install-weekly.sh), not a workflow: the work Friday saves exists only on this Mac, so `schedule` is LOCAL time (launchd weekdays: 0 and 7 are Sunday) and is not in `schedule:` above. A scheduled stage makes no GitHub write; `tools/dash weekly confirm --apply` is the maintainer's yes for all three (wip/ pushes, Fleet project ops, the weekly PR). It never merges or closes: what is ready or stale is a list for a person.

The work is split by constitution § 26. Claude Code executes: the stages, and `agent`, ONE capped read-only session over Friday's stale items, inside budget.loops, whose proposals nothing applies but the maintainer. Grok bots direct: `grok` names the issue they write the week's direction on and the label on what they hand off; their briefs are tools/weekly/briefs/grok-*.md.

## pm

PM — the routine PM review (docs/PM.md, fleet-pm.yml, `tools/dash pm`).

Every day it reads the open issues and pull requests of the registry repos, their pull-request state, recent comments, releases and the Fleet project, and reports what is out of line with three records: the Fleet project (constitution § 9, § 10), the roadmap (`_data/roadmap.yml`) and each repo's release train (docs/RELEASES.md). It is read-only. What it plans for the project is applied through the § 11 service after a person has read it (`tools/dash projects apply`); roadmap edits land in the working tree. Status / Priority / Area rules are the reviewed ones in `_data/projects_backfill.yml` `board:`, not a second copy here.

## uplift

Uplift — the hub's INBOUND arc (docs/UPLIFT.md, `tools/dash uplift`).

The hub pushes out (kits, the backlog fan-out) and works inside one repo (the scout, the evolution loop). Uplift carries an improvement one repo made back up: it reads every fleet repo's default branch from the local submodule checkouts and compares file contents. A repo that changed a file other repos still hold in an earlier version, byte for byte, is a CANDIDATE: they never changed it on their own, so they can take the new content as it is. Content that is the hub's own, that came in on a fan-out branch, that carries a newer kit stamp or that `rollout_min` repos already hold is a ROLLOUT in flight, never one repo's improvement. No GitHub read, no model, no schedule. `uplift file <key>` previews a hub issue for the issue pipeline and `--apply`, typed by a person, files exactly the previewed bytes, inside the caps below. tools/uplift.py carries the same values as its fallback; test_uplift.py holds the two equal.

## decisions

Decisions — the decision index (docs/DECISION-INDEX.md, `tools/dash decisions`, /api/decisions, the MCP's decision_queue).

"What does Amr need to decide?" answered in one call: every open pull request and gate-labelled issue under `hub.owners`, read with a handful of GraphQL queries instead of a sweep of each repo, kept in a local index (.fleet/decisions/index.json, gitignored) and served from it until `ttl_s`. Read-only; no schedule and no model. tools/console/decision_index.py carries the same values as its fallback, and test_decision_index.py holds the two equal.

## qa_lead

QA Lead — the completeness review of every major or frontend pull request (constitution § 15.5; amendments 0010, 0012; docs/qa-lead-prior-art.md).

.github/workflows/qa-lead.yml gates each pull request with no model: major (the label or the § 15.1 interim heuristics below) or frontend (the § 15.3 globs plus a repo's verify/verify.yml `frontend_paths:`). It grades four lines — tests listed, a green CI link for the head commit, visual evidence at two or more viewports, the template's docs and feature index — and pr-review.yml posts one review: REQUEST_CHANGES on a gap, COMMENT otherwise, never APPROVE. A capped model may add advisory notes that never change the verdict. Its eval set is evals/qa-lead (deterministic, run in CI by tools/test_evals.py).

Consumed by .github/scripts/dash-gen/qa_lead.py. `model` and `usd` are ALSO literals in the workflow; test_qa_lead.py holds them equal, and test_ai_budget.py holds usd to budget.call_sites `qa-lead.yml:review`. Kill switch: switches.loops hub/qa-lead (vars.QA_LEAD_ENABLED, opt-in). Changing a rule here changes what every major or frontend pull request must carry: a gated change (§ 12.3).

## pr_ai_review

PR AI review — the review a pull request gets when it is marked ready (constitution § 19.7; ADR 0012, stage B; templates/pr-review/README.md "AI review").

.github/workflows/pr-ai-review.yml runs once when a pull request is opened ready, marked ready or given the `label` below, never on a push. A capped model reads the diff with read-only tools and no GitHub credential, and leaves its findings and its next actions as artifacts that pr-review.yml posts: the findings inline (§ 19.3) and one review per head commit that comments and never approves (§ 19.5). Its findings are advisory: nothing here fails a build or blocks a merge until the harness has its § 13.1 eval set.

Consumed by .github/scripts/dash-gen/pr_ai_review.py. The model, max_turns and usd are ALSO literals in the workflow (a `with:` block cannot read YAML); test_pr_ai_review.py holds the two equal, and test_ai_budget.py holds usd to budget.call_sites `pr-ai-review.yml:review`. Kill switch: switches.loops hub/pr-ai-review (vars.PR_AI_REVIEW_ENABLED, opt-in). Changing the model, the caps or the budget is a gated change (§ 12.3).

## flow

Flow — the factory's flow rules (constitution § 36, amendment flow-first; tools/flow.py, docs/FLOW.md). Finish before starting.

`wip` caps open pull requests: a loop asks `python3 tools/flow.py gate --repo OWNER/REPO` before it opens one, and at the limit (exit 3) it files nothing. `freeze` stops the factory growing while it is cleaned up: no new amendment proposal, scheduled workflow or registered agent until `until` (drift check (w)); `allow` names the slugs and paths the cleanup itself adds. `labels` is how long an item may wait on `agent:hold` or `needs-amr` before it is decided or released (`python3 tools/flow.py labels`, the weekly close-out).

## pr_queue

PR queue — every open pull request of the hub and the registry repos, who moves each one next, and bulk actions an agent carries out once the maintainer confirms (docs/PR-QUEUE.md, the console's /prs, `tools/dash prs`, the MCP's pr_queue). Built on the decision index above plus one batched detail read per pull request (.fleet/prqueue/, gitignored). Every action is planned from live GitHub first and applied only with the same plan_id after the confirm.

```text
`merge` is on, for merge on green (constitution § 36.2, amendment flow-first,
which supersedes 0040): an agent merges a pull request that is mergeable under
§ 12.1, ungated under § 12.3 and needs no second read (§ 12.8), with the
repo's allowed method matched to the head commit:
  tools/dash prs plan merge --agent-mergeable --by NAME
  tools/dash prs apply --plan-id X --apply --standing --actor NAME
Under standing approval a gated, release or ratification pull request is
skipped, never merged: those stay the maintainer's merge on GitHub. `close`
stays off (§ 11.1 lists no pull-request close).
```

`standing` is standing approval: an agent applying a REVERSIBLE action (mark ready, update branch, re-run, the needs-amr label, the next-action comment, a question), and merge on green, without the maintainer's confirm on that plan (`tools/dash prs apply --standing --actor NAME`, the MCP's pr_queue_apply under the `prs` scope). On since amendment flow-first (§ 36.2); every op is audited and capped at `per_hour`. A close, the agent dispatch and an answer to a question are never part of it, whatever this list says.

## release_notes

Release notes — every pending release compiled change by change and reviewed by an agent (tools/console/release_notes.py, `tools/dash releases`, the console's /releases, the MCP's release_notes; the model in tools/fleetcore/releasenotes.py; docs/RELEASE-NOTES.md).

The PR queue's release pull requests (release-please's), each changelog read and, for each entry, the commit and the pull request behind it; cached in .fleet/releases/ (gitignored, owner-only) until the pull request changes or `ttl_s` passes. `review` is the reviewer local:release-notes: one tool-less session per release, on demand (`tools/dash releases review --yes`, the console's releases-review op behind the spend confirm), kept until the release changes. It never writes to GitHub. Every key is optional: the defaults are tools/fleetcore/releasenotes.py DEFAULTS.

## pr_review

PR review — the fleet's one PR comment (constitution § 19, .github/workflows/pr-review.yml, templates/pr-review/README.md).

`ai_analysis` is § 19.11: every failed CI run on a pull request also gets an AI analysis in the same sticky comment (.github/scripts/dash-gen/pr_ai_analysis.py). The model, its one-turn cap and its dollar cap are literals in the workflow (the harness scan reads them there; budget.call_sites pr-review.yml:ai-analysis holds the cap); these are the pass's own knobs. A fleet repo runs the hub's checkout of this file, so the hub's values are the fleet's. Switch: vars.PR_AI_ANALYSIS_ENABLED = 'false' (switches: hub/pr-ai-analysis).

## links

Links — the fleet link check (tools/link_check.py, `tools/dash links`, .github/workflows/link-check.yml; docs/LINK-CHECK.md).

Every tracked Markdown/HTML file of the hub and of each checked-out submodule owned by `hub.owners`, the URL values of `data_files` (what the profile README is generated from), and every live site of the registry and the portfolio, crawled from its sitemap. Each unique URL is checked once; github.com links through the GraphQL API in batches.

`exclude_paths` are globs against a repo-relative path, `repo:glob` for one repo. What is excluded is a RECORD, not a surface: dated reports and evidence captured on a day, crawled context, and README's aggregated copies of other repos' docs (their originals are scanned, and the rendered copies are reached by crawling bamr87.github.io/README/). `exclude_urls` are regexes.

## stars

Stars — the open-source radar (tools/stargazer.py, `tools/dash stars`, .github/workflows/stargazer.yml, the model in tools/fleetcore/stars.py; docs/STARGAZER.md).

The account's public GitHub stars, the repos rising in the fleet's topics and the repos most like each fleet project, written to _data/stars.json and rendered on the console's /stars page; every local Claude Code session starts with a brief of it (.claude/hooks/stars_session_start.py). Every key is optional: the defaults are tools/fleetcore/stars.py DEFAULTS, and a `categories:` list here REPLACES the built-in taxonomy.

## jev

JEV — the harness-level agent logic engine (docs/JEV.md).

JEV is the fleet's planned agent logic layer (bamr87/it-journey PRD.md, Roadmap 2027 Q1). Its FIRST capability lives here: a tiered pull-request CONFLICT triage and resolution engine (tools/jev/, .github/workflows/ jev-conflicts.yml), plus the conflict-free numbering scheme that removes the largest class of conflicts at the source (amendment 0002).

The cheapest tier that can finish the job is the one that runs. Tier 0 costs nothing and handles everything a generator or a union can settle; tiers 1 and 2 buy a model only for conflicts that need judgement; tier 3 is a human. The dollar ceilings are in `budget.jev` above — this block holds the SHAPE of each tier, and the safety envelope JEV never leaves.

JEV never merges a pull request, never force-pushes, never uses `--admin` and never touches repository settings. It pushes MERGE COMMITS to same-repo pull-request branches whose authors are listed below, and it comments.

## harness

Harness — the six-layer harness health scorecard + trip wires.

The control plane's self-observation contract (docs/HARNESS.md). The four loops above REACT (doctor), RESOLVE (issues), ROTATE (credentials), and IMPROVE (evolution); this block watches the AGGREGATE: is the whole harness still healthy, and would we know within a day if a signal stopped flowing? Computed offline by `dash-gen harness` (.github/scripts/dash-gen/harness.py) from the committed fleet signals, published daily by fleet-pulse.yml's pulse job into _data/harness_health.yml. A tripped wire is an ATTENTION item — the loops above own the fixes; this is the alarm panel.

## harness_refinement

Harness refinement — JEV capability three: recursive harness refinement after Harness² (google-research/harness2; docs/HARNESS-REFINEMENT.md, ADR 0004).

The $0 half (`tools/dash refine`: the surface check, the Propose–Probe–Compose plan, the evidence tree, the experience library) reads its caps here. The model-backed stages (P1) run only while `enabled: true`, only through the loop runner's executor, capped per improvement session by `stage_usd` inside budget.loops; a filing needs a person's --apply. `k_max` bounds the task-level recursion budget (4k rollouts + 3k sessions per step). `enabled` was turned on 2026-11-07 (the maintainer's yes) for the one model-backed stage that exists: the incident reflector (`refine reflect`, `reflect:` below), weekly from the local harness-review LaunchAgent (tools/install-harness-review.sh). A scheduled run previews and never files.

## assistant

Assistant — the Harness Console's in-page AI assistant (`assist` op; tools/console/README.md "The assistant"). A read-only headless Claude Code session with the `fleet` MCP server attached, run from the console as a job behind its confirm gate, capped per answer by `budget_usd` and recorded in the AI ledger like every other local run (budget.local_usd stays the cap of a plain `dash ai run`). `enabled: false` hides the op from every surface.

```text
The docked assistant (the sparkle button on every console page) sends each
message as one such session and can attach the page the person has open
(tools/console/page_bridge.py). `page_access` is the ceiling on what any
session may do to an open page, whatever mode the person picks in the dock:
  "off"   no page is ever attached, and no Claude Code session can pair
  "look"  a session may read the page (snapshot, read, data, highlight)
  "act"   it may also navigate, click, type and press keys — in the dock's
          Ask mode each of those waits for the person's yes; nothing is
          ever clicked inside a confirming dialog or typed in a secret field
Quoted: a bare off is a YAML boolean.
```

## langchain

LangChain in the harness (ADR 0024; templates/langchain, tools/console/assist_local.py).

The console's `assist-local` operation: a LangGraph agent on the node's pinned local model (ai_models.local, served by the node's Ollama, digest checked before use) with the fleet MCP layer's read tools, narrowed to `tools`. The assistant's $0 sibling where there is no `claude` CLI, as in the console container. It reads only: no write tool, no job, no network beyond the node. One AI-ledger row per message, cost_source local (§ 30.4).

OFF until its eval set passes on the pinned model (constitution § 30.3): turning it on is a gated change (§ 12.3). `max_turns` counts model calls; `timeout_s` is enforced by the runner (the job runner only marks a job stalled); `tool_output_chars` cuts each tool result, because the model's 32k context is what every result spends. Unknown keys are refused (assist_local.config).

## orchestration

Orchestration — the one index of the hub's loops (docs/ORCHESTRATION.md; tools/fleetcore/orchestration.py; the console's Agents page).

One id per loop: its workflow's file stem (`repo-scout` runs .github/workflows/repo-scout.yml), or the job's own name when it runs on a machine (`kind: local`). An entry says only what no other file records: the title, the blocks of this file that configure the loop, its `learning.loops` keys, the agents its workflow does not name, its doc, and what the console's Loops page shows (`console`). The rest is derived from the file that owns it: the `schedule:` key (the id with `_`, or `schedule:`), the switches (`switches.loops` records whose `workflow` is the loop's, or `switches:`), the agents (`_data/agents.yml` by workflow and by the `loop:<id>/` prefix) and the dollar caps (`budget.call_sites` keys that start `<id>.yml:`).

Complete or it fails: every hub switch, `schedule:` key, hub agent, `learning.loops` key and `budget.call_sites` entry belongs to exactly one loop (tools/test_fleetcore_orchestration.py). Read-only: nothing here changes what a loop does, and no loop reads this block.

## graph

The fleet graph — what the control plane manages and how it relates, as one model (ADR 0010; docs/FLEET-GRAPH.md; `tools/dash graph`, tools/fleetcore/graph.py, the model in tools/fleetcore/settings/models.py).

Read from the checkout, offline, $0. No switch lives here (constitution § 17.2): the graph runs no loop. The console edits the four knobs at the top; a rule's severity, the parity exemptions and the builders change only here, by pull request: an error fails `dash graph check` and the hub's graph test, and an exemption hides a parity gap for good.

## space

Space budgets — what a repository may commit, and what the space map points out (constitution § 41; docs/SPACE-MAP.md; `tools/dash space`, tools/fleetcore/space.py, the model in tools/fleetcore/settings/models.py).

`defaults` holds § 41's limits for every repository: `committed_file` and `image` in KB, and `unused_files.keep`, the shell patterns of files that stay although no text names them. Each has a `level` of `off`, `warn` or `error`. Today the levels only label a finding on the map: the pre-commit hook of the lint kit is what stops a large file. The other options § 41 names are added with the checks that read them.

`review` holds the sizes at which the map points something out for a person to judge: copies, crowded folders, deep paths, long source files, and a history far larger than the files. Nothing fails on them.

`overrides` gives one repository its own values, by its registry name. The most specific value wins, option by option. An override carries a `reason`, one that loosens a limit carries `until`, and after that date the default applies again (§ 41.2).

## learning

Learning — what happened to each loop's output, and where its next slots would pay (ADR 0010; docs/LEARNING.md; `tools/dash learn`, tools/fleetcore/learn.py).

Read from the local lake's `issues` table: every issue and pull request a loop filed is sorted into landed (merged, or closed as completed), rejected (closed unmerged, not planned, duplicate), stale (open past `horizon_days` with nobody working it), working, young or unread. Each loop and each arm (the repo it acted on) keeps one estimate of how likely its next output is to land, and the plan shares the next slots out by Thompson sampling.

SHADOW ONLY. `mode` accepts nothing else: the plan is printed, steers no loop and changes no cap. Letting one loop read it is a gated pull request of its own, after `tools/dash learn replay` shows the estimate predicts better than the loop's average (ADR 0010 decision 6). No model call, no GitHub read, $0.

## harnesses

Harnesses — the fleet-wide AI-HARNESS DEPLOYMENT contract.

`harness:` above watches the hub's own six layers; THIS block governs the harnesses deployed ACROSS the fleet: which repos must carry the agent-context kit, how much SCHEDULED agent work the fleet may commit itself to, and what the projected spend may grow to before somebody is told. Observed reality is gathered daily by `dash-gen harnesses` (harness_registry.py) into `_data/harness_registry.yml` — the read-only inventory the /harnesses/ dash page renders and the fanout.yml harness kit's `gaps` target deploys from. Full doc: docs/HARNESS-OPS.md

## observability

Observability — the THREE LOCAL PLANES and the one front door onto them.

The hub already had traces (the lake -> OpenInference -> Phoenix) and daily aggregates (the committed _data/*.yml the Pages dash renders). It had no LOG plane: Actions logs were downloaded by `dash lake sync` and then TRUNCATED at 2 MB/run for offline review, container logs were read one `docker logs` at a time, and docs/specs/OPERATIONS.md UPS-OPS-10 had been mandating a structured JSON log line fleet-wide with nothing anywhere that read one. This block is the contract for closing that: Elastic owns logs, Grafana draws trends over them, Phoenix keeps traces, and the Harness Console's Observe tab embeds all three.

LOCAL-ONLY BY CONSTRUCTION, exactly like the lake (docs/COCKPIT.md's non-negotiable 4): every port binds 127.0.0.1, every byte lives in a docker volume, none of it runs in CI, and nothing here is ever published to Pages. That is what lets it hold raw run logs the committed aggregates deliberately leave out — and it is why `xpack.security.enabled: false` and an anonymous Grafana viewer are acceptable here and nowhere else.

```text
Consumed by:
  - .github/scripts/dash-gen/fleet_observe.py  — shipper, ILM/template render, status
  - tools/observability/bootstrap.sh           — installs what the render produces
  - tools/console/core.py, app.py              — capability probe, ops, CSP frame-src
  - docker-compose.yml                         — the `elk` profile (asserted by test_observe_contract.py)
Full doc: docs/OBSERVABILITY.md
```

## content

Content — the CONTENT ATLAS: observability + editorial direction for the fleet's content sites (docs/CONTENT-ATLAS.md).

The other planes watch the machinery (runs, cost, logs, traces). This block names the sites whose CONTENT is watched: what they publish, about what, how fresh it is, and whether the mix still matches the narrative a human set in `_data/editorial.yml`. `dash content sync` reads each site from a local checkout when one exists (sibling dirs under search_roots, the submodule), else a blob-less clone cached in the gitignored lake — so the atlas works on a laptop with none of the submodules checked out.

A site entry names a registry project (repo/live_url/branch come from `_data/projects.yml`) or, for a site outside the registry, carries `repo:`. `roots:` overrides the scan root (default: the Jekyll collections_dir); `exclude:` skips paths that are structure rather than content (a directory prefix, or a glob matched against the repo-relative path); `quality:` overrides the hygiene rules for a site whose schema differs; `dates: git` dates publication by first commit, for knowledge bases whose front-matter `date` is the subject's date rather than the publish date.

```text
Consumed by:
  - .github/scripts/dash-gen/content_atlas.py — sync/report/plan/brief/file
  - tools/console (Content tab, /api/content*) — the review + approval surface
```

## containers

Containers — how ~24 compose files become ONE runnable fleet.

The fleet is not one compose project and cannot be. Compose's `include:` does not namespace service names: five submodules define a service called `jekyll`, and compose merges them by name — silently keeping one and DISCARDING the rest, with no error and no warning (verified, 2026-09-22). Postgres appears 8 times, Redis 5, Phoenix 3, and 17 host ports are claimed by more than one project.

So each repo stays its own compose project, and they are made to compose by three things instead:

```text
  1. TWO NETWORKS, each with one job. The core runs on `fleet`. Projects
     reach the services they share through `fleet-net`, which is narrow on
     purpose: only the core's Phoenix, Postgres and Redis are attached to it,
     as `phoenix`, `fleet-db` and `fleet-redis`, and only the project services
     that need one join it. A service answers to its name on every network it
     joins, so one broad network had `redis` resolve to three containers and a
     project reach another's database.
  2. ONE OF EACH BACKING SERVICE. The hub runs the Postgres, the Redis and
     the Phoenix. A project asks for a database by declaring
     `database: true` in _data/projects.yml and gets one, plus a role.
  3. ONE PORT MAP: _data/ports.yml. tools/fleet-compose.py rewrites the HOST
     side of each published port from it into compose/overrides/, leaving
     container ports untouched. (`dev_port` in projects.yml was a second map
     until 2026-12-03, and it disagreed with this one.)
```

The overrides are generated into the HUB's own tree, never into a submodule — a submodule is a separate repo and the hub does not write to it outside a fan-out PR. tools/fleet-dev.sh is the one launcher (`dash up`, `dash dev`).

```text
Consumed by:
  - tools/fleet-dev.sh                         — groups, max_projects
  - .github/scripts/dash-gen/fleet_compose.py  — the per-project database script
  - tools/fleetcore/nodes.py                   — project, network
  - docker-compose.yml                         — the shared half
Full doc: docs/CONTAINERS.md
```

## nodes

Nodes — WHERE the fleet's workloads run (ADR 0003, docs/PLATFORM.md)

The Mac is the EDGE: the editor, Claude Code, the browser, the working tree and every service that bind-mounts it. x870e is the WORKLOAD node: the planes and the batch work the Mac's 7.7 GiB Docker VM should not carry. It is the X870E desktop, bashOS's machine, and it took forge's place here on 2026-11-28 (docs/ONPREM-COMPUTE.md is the plan for it); forge is no longer a node. Placement is declared once, here. `tools/dash node plan` resolves and validates it against docker-compose.yml, `dash node gen` writes each node's compose overlay, OpenTofu inputs and the Ansible inventory (.fleet/nodes/, gitignored), and `dash infra plan` shows what OpenTofu would create on the node (infra/). Ansible bootstraps a node, Salt holds its steady state.

Nothing moves while a workload node is `enabled: false`: every service placed on it resolves to the edge. Flipping that flag is the deploy step (constitution § 10.5), taken per phase of the epic with Amr's explicit yes.

## clouds

Clouds — WHERE a repo's deliverable runs when it is not on a fleet node (ADR 0018, docs/CLOUDS.md).

A provider is a platform the fleet deploys to and does not operate: GitHub itself, Azure, AWS, Google Cloud, Cloudflare. What is declared here is the PROVIDER: how a deployment to it is recognised in a repo's own files, how the fleet is expected to sign in to it, and whether the hub may read it. WHICH repo deploys WHERE is never declared. `tools/dash cloud` reads that from each repo's workflows and infrastructure files (tools/fleetcore/clouds.py), so the map cannot disagree with what the repos do.

Adding a provider or a service is an entry here and no code: the reader names no vendor (tools/test_fleetcore_clouds.py holds that).

```text
  enabled   the READ switch. false: nothing calls the provider's API. Its
            deployments are mapped all the same, because that needs only the
            repos. Turning one on is a deploy step (constitution § 10.5) and
            arrives with the phase that reads the provider (ADR 0018, P3).
  identity  how a deployment is expected to sign in. `oidc`: GitHub's own
            token exchanged for a short-lived one, so no credential is
            stored. `platform`: the platform's own token. `secret`: a stored
            credential, which then belongs in `tokens:`. A deployment that
            signs in another way is a finding.
  login     the steps that sign a job in, and the inputs that tell a
            federated login (`oidc`) from a stored credential (`secret`).
  services  what can run there (`kind`: static, container, function, stack
            or cluster) and how each is recognised: `uses` (an action),
            `run` (text in a step's script), `hosts` (the registry's
            live_url, when no workflow deploys it) and `files` (a file at
            the repo root). `oidc` and `secret` name inputs, as under login.
  iac       the files that declare its resources as code: a file name and,
            optionally, text the file must contain.
```

No value lives here. An id or a credential is a repo variable or secret; this block only describes how a workflow is recognised.

## tokens

Token contract — WHICH secret does WHAT, and where it must exist.

`scope: hub` secrets live on bamr87/bamr87 only. `scope: fleet` secrets are expected on every non-external registry repo (audited by `dash secrets`). Values are never stored here.

Each entry may carry a `rotation:` policy read by `dash secrets rotate` and the weekly `token-rotation.yml` workflow — see the `rotation:` block below for what the knobs mean and what the loop can and cannot do unattended.

## ai_auth

AI auth order — which Claude credential each repo tries first.

Every Claude call site in the fleet takes its credential in the order its repo's `CLAUDE_AUTH_ORDER` variable names (`oauth,api_key` = subscription first, metered key as fallback; `api_key,oauth` = the reverse; a single method = that one only). This block decides that order PER REPO, and the same decision drives which credentials the fleet receives:

```text
  runtime   `CLAUDE_AUTH_ORDER` is projected onto every repo as a repository
            variable (`dash config auth sync --apply`, and the weekly
            `token-rotation.yml` variable pass). The call sites read it:
            .github/actions/claude-auth (every claude-code-action step) and
            claude-run (every ai-lane), which also moves to the next method
            when the first one is REJECTED, not only when it is absent.
  secrets   a repo whose order leaves a method out is not sent that method's
            secret by `dash secrets push|sync|rotate` — the hub always keeps
            every fleet secret, since it is the copy the fleet is written from.
```

Precedence: `repos:` beats `groups:` beats `default:`. A repo matched by two groups with DIFFERENT orders is a config error (`dash config auth` names it) rather than a silent first-wins. Keys are registry names or owner/repo; the hub is `bamr87`. Order values are comma lists of the `methods:` below.

Inspect with `dash config auth` (the resolved order per repo, where it came from, what the repo holds); project with `dash config auth sync --apply`.

## api_keys

Anthropic API keys — one Console key per workspace, each to the repos that workspace pays for.

The Admin API can list keys (with `expires_at`) and disable them, but it CANNOT create a key: keys and their expiry are minted in the Claude Console (Settings → API keys → Create key). So rotation is assisted, not autonomous:

```text
  1. a human creates each workspace's key in the Console — scoped to that
     workspace, expiry `lifetime_days` — and pastes it into the hub's .env
     under any ANTHROPIC_API_KEY* name (the tool sorts them by workspace);
  2. `dash keys rotate --apply` (or the console's Auth tab) proves each key
     with one cheap Messages call, writes it hub-first to every repo its
     workspace serves, records the ledger, and disables the key it replaced;
  3. `api-keys.yml` checks expiry daily and files ONE issue when a key is
     within `renew_before_days` of expiring (or already has).
```

The keyless alternative — GitHub OIDC → a federation rule per workspace → tokens that live minutes — is stage 2 (docs/AI-INTEGRATION.md, "Keyless").

`workspaces:` keys are Console WORKSPACE names. A workspace claims repos by registry name, by owner/repo (which may be outside the registry), or by GitHub owner; every fleet repo nobody claims gets the Default Workspace's key. Claim a registry repo by its name, never its owner/repo: the registry follows a transfer and a pasted slug does not (test_fleet_config.py holds this). A repo whose ai_auth order leaves api_key out is never sent one.

## rotation

Rotation — the weekly credential loop's guardrails.

Counterpart to `remediation:` (broken workflows) and `issue_pipeline:` (open issues): this one keeps the fleet's CREDENTIALS current. Driven by .github/workflows/token-rotation.yml (weekly, `schedule.rotate_tokens`) and runnable by hand as `dash secrets rotate`.

WHAT THE LOOP CAN AND CANNOT DO

## variables

Canonical repository VARIABLES (not secrets).

This block declares WHICH variables are canonical fleet-wide and carries a fallback value for each. The authoritative value lives on the hub (bamr87/bamr87's own repository variables) — the same split the token contract above uses, where the contract is in version control and the values are in the hub. `token-rotation.yml` reads the hub's live values weekly and propagates them. `dash config sync --apply` writes the values declared HERE, on demand. A name declared here but absent from the hub falls back to the value below, and the run says so.

```text
CHANGING A VALUE HERE CHANGES NOTHING until the hub's variable holds it. Where
the hub already holds the name, its value wins, and the weekly pass carries it
to the fleet. PR #971 declared the PR switches below "true" on 2026-11-23, and
five days later pr-ai-review.yml was still skipped on the hub's variable. In the
PR that changes a value, preview, then after merge set the hub:
  tools/dash config sync --repo bamr87/bamr87           # dry run: what the hub holds, what it lacks
  tools/dash config sync --repo bamr87/bamr87 --apply   # the maintainer sets the hub
Both commands, and the weekly run (its log, its summary, the ledger's
`hub_disagrees_with_declared`, the tracking issue), name every variable the hub
holds at another value (docs/TOKEN-ROTATION.md#changing-a-declared-variable).
```

This is what makes a per-repo workflow able to say `${{ vars.NODE_VERSION }}` instead of hardcoding a version that then drifts across 40 repos.

## switches

```text
Loop switches — constitution § 17 (amendment 0014, feature HUB-057, FR54).
THE map of every loop's kill switch: global → groups → loops → repos; the
most restrictive level wins. Live `*_ENABLED` repo variables are PROJECTIONS
of this map. The projection is the console's Switches page and `tools/dash
switches` (tools/console/switches.py, dry-run first, § 17.3): preview a flip
with a reason, then apply it behind the confirm, which sets each variable,
reads it back and records state/reason/set_by/set_at here — commit that edit
in a PR the same day. It writes only repos the hub owns; for any other (the
bash-365 org) a flip is still the entry's `flip` command, recorded here by
hand. The page and `tools/dash switches` show drift live; the drift check in
tools/check-drift.sh (§ 17.5) is not built yet.
  gate.kind      repo_variable | env (hard-coded job env) | fleet_config | none | planned
  gate.semantics opt_in  = runs only when the variable is 'true' (unset = off)
                 opt_out = runs unless the variable is 'false' (unset = on)
  state          on | off | unverified (live variable not read when this
                 was written; `gh variable get <NAME> -R <repo>` checks it)
  dispatch_bypasses  a manual workflow_dispatch runs even when off
Validated by tools/test_loop_switches.py (every hub scheduled or switched
workflow must have an entry here).
```

## ai_models

AI models — the allowed, pinned model ids (constitution § 13.3, amendment `eval-baseline-risk-tiers`). Exact versions only, never aliases. A step may move to a cheaper model only if its eval set still passes on it. Changing this list is a gated change (constitution § 12.3).
