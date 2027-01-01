# The Dash Architecture

> The dash architecture — the registry as the source of truth, the surfaces, monitoring, the drift gates and the self-evolution loop. Start here for the machinery.

This repo is a central **dash** that manages, showcases, monitors, and evolves a portfolio of projects. Everything radiates from one machine-readable registry.

## The registry is the single source of truth

[`_data/projects.yml`](../_data/projects.yml) declares every project once. Every surface reads from it:

```
                       _data/projects.yml   ← single source of truth (committed)
                                 │
   ┌──────────────┬─────────────┼──────────────┬──────────────┬──────────────────┐
   ▼              ▼             ▼              ▼              ▼                  ▼
Portfolio     Overview      Projects       Toolbox       README.md          tools/check-drift.sh
(/portfolio)  (/overview)   (/projects)    (/toolbox)    AUTO:projects      (registry ↔ .gitmodules)
                                 ▲
                  _data/project_health.yml  ← gh API: stars · CI · issues · PRs ·
                                 │                activity · security → attention (red/amber/green)
                  generated EPHEMERALLY at deploy by .github/scripts/dash-gen
```

To add or change a project, edit **only** `_data/projects.yml`. The portfolio, dashboard, monitor, the profile `README.md` project list, and the drift gate all follow.

## Components

| Layer | What | Where |
| --- | --- | --- |
| Registry | Single source of truth | `_data/projects.yml` |
| Submodules | All projects, flat under one container | `projects/<name>/` (see [`projects/README.md`](../projects/README.md)) |
| Dash site | The Harness Console's page (`tools/console/web`, React + Mantine) built static: the profile and portfolio plus every console view, reading a snapshot of the console's API rendered by `tools/console/snapshot.py`; a visitor can connect GitHub or a running console to act on it ([CONSOLE-PAGES.md](CONSOLE-PAGES.md)) | `tools/console/build-pages.sh` → `build-dash.yml` → `bamr87.github.io/bamr87/` |
| Terminal dash | Textual twin of the site's Projects, Inbox and Harness health pages — same YAML, local TTY; live Docker from local + `ssh://forge`; a Jobs tab on the console's runtime; a Graph tab over the fleet graph. Shares `tools/fleetcore/` (views, keys v1, the bashOS palette) with the Harness Console | `tools/tui/` (`tools/dash tui [--docker]`) |
| Container host | Forge LAN box runs app compose; Mac never bind-mounts into the remote daemon | [`docs/FORGE-HOST.md`](FORGE-HOST.md) |
| Monitoring | Live GitHub signals + attention scoring | `.github/scripts/dash-gen` → `_data/project_health.yml` |
| AI activity | Shadow-priced Claude Code usage per repo (local-only) | `.github/scripts/dash-gen/ai_activity.py` → `_data/ai_activity.yml` + `~/.claude/ai-activity-ledger.json` |
| Actions usage | GitHub Actions cost/effectiveness analytics (via PyGithub, daily-committed) | `.github/scripts/dash-gen/actions_analytics.py` → `_data/actions_usage.yml` → `/actions/`; refreshed by `fleet-pulse.yml` |
| AI usage ledger | Fleet-wide Claude Code transparency: CI runs (cost/turns from logs), Claude commits + PRs, opt-in local publishes | `.github/scripts/dash-gen/ai_usage_collector.py` → `_data/ai_usage.yml` → `/ai-usage/`; refreshed by `fleet-pulse.yml` (see [AI-INTEGRATION.md](AI-INTEGRATION.md#usage-dashboard-transparency--audit)) |
| Daily analysis | Prior-day fleet digest, plus the ranked fix queue and the Opus agent that works it | `daily_report.py` → `_reports/daily/<date>.md` and `remediation.py` → the queue, both driven by `fleet-pulse.yml` (see [DAILY-ANALYSIS.md](DAILY-ANALYSIS.md)) |
| Fleet triage | Daily-committed open-state inventory: every open issue, PR (with CI state), failing workflow; prioritized inbox | `fleet_triage.py` → `_data/fleet_triage.yml` → `/inbox`; refreshed by `fleet-pulse.yml` |
| Engagements | Every project a client: deterministic estimates (AI/broker/platform decomposition), evidence-accrued actuals, variance + leverage | `engagements.py` (`dash estimate`/`dash ledger`) + `_data/engagement_rates.yml` → `_data/engagements.yml` → `/engagements/`; actuals settle daily via `fleet-pulse.yml` (see [ESTIMATION.md](ESTIMATION.md)) |
| Generator | Health gathering + README AUTO regen + AI usage | `.github/scripts/dash-gen/dash_gen.py` (`tools/dash-gen`) |
| CLI | One entrypoint for dash ops | `tools/dash` (`bamr87-dash`) |
| Drift gates | Hard CI checks | `tools/check-drift.sh` + `.github/workflows/drift-check.yml` |
| Standards | Per-tier baseline + conformance audit | `_data/standards.yml`, `tools/audit-standards.sh` (`dash audit`), [`docs/STANDARDS.md`](STANDARDS.md) |
| Schema | Per-directory `SCHEMA.md` structural contracts + linter | `tools/schema_lint.py`, `tools/gen-projects-schema.py`, [`docs/SCHEMA-FRAMEWORK.md`](SCHEMA-FRAMEWORK.md) |
| Propagation | Kit PRs _into_ submodules | `tools/fanout.sh` via `.github/workflows/fanout.yml` (one dispatch, `kit` = standardize / harness / schema / verify / feedback / deps-latest / docker); `standard-ci.yml` (`workflow_call`) |
| Auto-fix bots | Scheduled PRs / pushes | `update-submodules.yml`, `reconcile-registry.yml`, `schema-vendor.yml`, `dependabot.yml` |
| AI layer | Skills, commands, MCP | `.claude/`, `.mcp.json` |
| Future-Features | Capture feature ideas → roadmap | `_data/roadmap.yml`, `/future-features`, `feature-scout` agent + session hooks (`.claude/`) |
| Self-evolution | Local `/evolve` loop on the monorepo; per-submodule CI pass (`tools/dash evolve --repo`) | `.claude/commands/evolve.md`, `.github/workflows/repo-evolution.yml` |
| Repo evolution | Weekly signal-led AI improvement pass in each opted-in submodule's own repo (draft PRs, never merges) | `.github/workflows/repo-evolution.yml` (`plan` = `dash-gen targets` → matrix `evolve`), briefs from `.github/evolution/`, caps in `_data/fleet.yml` ([`docs/EVOLUTION.md`](EVOLUTION.md)) |

## The dash CLI

> Every `tools/dash` command, generated from `tools/dash help` — the CLI's own definition — so the list cannot fall behind it.

<!-- AUTO:dash-cli:start -->
<!-- GENERATED by tools/gen-dash-cli-doc.py from `tools/dash help` — do not edit by hand -->

| Command | What it does |
| --- | --- |
| `tools/dash status` | submodule + registry + drift summary |
| `tools/dash audit [name]` | standardization conformance matrix (--gate to fail on gaps) |
| `tools/dash monitor` | refresh health and print repos needing attention |
| `tools/dash actions [--days N]` | GitHub Actions usage analytics (cost/effectiveness by workflow) |
| `tools/dash daily` | prior-day fleet activity digest (the fix queue is: dash remediate) |
| `tools/dash triage` | fleet-wide open issues/PRs/CI snapshot → _data/fleet_triage.yml (/triage/ portal) |
| `tools/dash reconcile` | registry + .gitmodules vs GitHub reality (renames/deletions/urls); --apply fixes safe ones |
| `tools/dash vendor` | vendored Pyramid Schema kit vs upstream bamr87/SCHEMA; --apply re-vendors the strict-parity files |
| `tools/dash remediate` | merge failing + expensive workflow signals into one ranked fix queue (feeds fleet-pulse) |
| `tools/dash spec [check\|fleet\|kinds]` | Universal Project Standard checker (docs/specs/): `check [path] [--kinds a,b] [--gate]` one repo; `fleet --write` every submodule → _data/conformance.yml (feeds the repo-evolution brief) |
| `tools/dash workflows [list\|show\|lint\|health\|new\|sync]` | the WORKFLOW ATLAS — the hub's workflows + composite actions as one model; `lint [--strict]` holds them to the README standards; `health [--days N]` classifies why runs failed (from the lake); `new --kind loop\|agent-loop\|gate\|reusable\|dispatch --id ID [--write]` scaffolds one inside the standards; `sync` reads every fleet repo's workflow files and its checks' latest runs into the lake with the operator's token (refused in CI and on pull requests; never GITHUB_TOKEN); `--fleet [list\|show\|lint]` renders that fleet model (fleet-workflows/v1): each repo's read time or why it was not read, its findings, and its checks as verified · passed-empty · never-ran · quota · real-failure · cancelled (docs/WORKFLOW-ATLAS.md) |
| `tools/dash harness` | six-layer harness scorecard + trip wires → _data/harness_health.yml (docs/HARNESS.md) |
| `tools/dash harnesses [gaps\|deploy]` | fleet AI-harness + schedule inventory → _data/harness_registry.yml (/harnesses/ portal); `gaps` prints fan-out-deployable gap repos; `deploy [--gaps\|--target N] [--artifacts csv] [--upgrade] [--apply]` opens kit PRs via fanout.sh (dry-run default; docs/HARNESS-OPS.md) |
| `tools/dash agents [--check] [--verbose]` | the agent inventory under the efficacy contract (constitution § 29) → _data/agents.yml: every CI agent step, JEV loop step, conflict tier and LaunchAgent with its owner, trigger, switch, cap, model, KPIs, sources and contract gaps; `--check` is drift check (p) (offline; docs/AGENT-EFFICACY.md) |
| `tools/dash graph [summary\|find\|show\|impact\|lineage\|path\|check\|report\|diff\|export]` | the FLEET GRAPH — repos, workflows, actions, loops, switches, agents, the sources they read, features, requirements, decisions and the four operator surfaces as ONE model, read from the checkout; `impact <node>` is what depends on a file, action or source, `lineage <node>` what it needs, `path <a> <b>` how two things relate, `check` the findings (a source nobody writes, a scheduled workflow with no switch entry, an API route no MCP tool reaches, a command no console operation runs), `report <node\|file>` the change-impact report as Markdown for a PR body, `diff [--base REF]` what this checkout adds to or drops from a branch (read from git objects, never checked out); offline, $0, writes nothing (docs/FLEET-GRAPH.md) |
| `tools/dash learn [status\|plan\|replay] [--loop L]` | OUTCOME LEARNING, shadow only — what happened to each loop's output (landed · rejected · stale · working · young) from the local lake, one estimate per loop and per repo of how likely the next output is to land, `plan` the share of the next slots each repo would get (Thompson sampling, seeded by the date), `replay` whether that estimate predicts better than the loop's average; steers nothing and changes no cap; $0, no model, writes nothing (docs/LEARNING.md) |
| `tools/dash capacity < scenario.json` | preview demand against shared resources (fleet-capacity/v1, JSON stdin and stdout, no dispatch) |
| `tools/dash space [repo] [--path FOLDER] [--rule RULE] [--json]` | the SPACE MAP (constitution § 41; docs/SPACE-MAP.md) — what every repository commits, by size, type and folder, read from git at each checkout's HEAD, offline: the fleet largest first with each git history and what is worth a review, and the files several repositories each keep; with a repo, what is inside it (or one folder) and each finding with the files behind it: large files, heavy images, files nothing names, copies, build output, crowded folders, long source files |
| `tools/dash features [check\|coverage] [path]` | validate / grade one repo's feature index (features/features.yml); `fleet [--write\|--check]` aggregates every submodule → _data/features_index.yml (/features/ portal; docs/VERIFICATION.md) |
| `tools/dash verify [runner flags]` | run the hub's own user scenarios through Playwright (test/verify/runner.mjs → test/evidence/); `deploy [--gaps\|--target N] [--upgrade] [--apply]` fans the verify kit out via fanout.sh (dry-run default) |
| `tools/dash demo [check\|plan\|run\|render\|init] [path]` | THE DEMO — one story per repo, run end to end in a sandbox (a container with no network and no credential), that shows every implemented feature and every architectural foundation; the tour, the site's /demo page and quoted output in other documents are generated from the recording; `run [--only ids] --write` records, `run --worktree` tries a scene, `init` drafts a manifest (constitution § 39; docs/DEMO.md) |
| `tools/dash ux [setup\|serve\|audit\|walk\|hmr\|history\|dev\|eval]` | the UX HARNESS (tools/console/ux/README.md): `audit [--base URL] [--only /a,/b] [--viewport assistant\|mobile\|all] [--shots]` walks every nav page headless (`all`: at the desktop's width, beside the docked assistant and on a phone; `--shots`: each page whole, in one gallery.html), navigating only and never clicking, and judges navigation, organization and UI against docs/specs/FRONTEND.contract.yml (norms + user stories, with the history of what got better or worse); `walk [--base URL] [--apps] [--headed] [--slow MS]` USES every nav page (and with --apps every repo's /apps page): selects each tab, opens and closes each disclosure, types into one filter, never a button that acts, with every request that is not a read blocked and reported, and says per page whether it loaded, threw, showed an error or failed a request, headless or headed on the desktop (repeatable: walk-history.jsonl); `serve [--port N]` runs the console page from this checkout on a dev server that hot-swaps edits, for a person and a paired agent session to watch live; `hmr` lists the page modules whose edit reloads the tab (and ends a pairing); `history [N]` the runs; `dev [--port N]` the dev server's recent hot-swaps and reloads; `eval` scores the audit's own rules against labelled pages (precision and recall per check); `setup` installs the harness's Playwright into the user cache; the fleet MCP tools ux_audit / ux_hmr / ux_history / ux_dev are the same harness for an agent |
| `tools/dash issues` | three-tier issue pipeline queues → _data/issue_pipeline.yml + per-tier work orders (feeds issue-pipeline) |
| `tools/dash evidence <repo> <n>` | build one issue's evidence bundle in an isolated virtual environment |
| `tools/dash keys [status\|verify\|rotate]` | Anthropic Console API keys per workspace (api_keys:) — `status` = each workspace's key, expiry and repos; `verify` = one cheap call per key; `rotate --apply` = new keys pasted into .env → hub-first to their repos, old key disabled (the Admin API cannot create keys; the Console does) |
| `tools/dash secrets [sync\|push\|rotate\|plan]` | per-repo matrix of declared secrets/variables vs GitHub; `sync --apply` provisions the token contract (values from env); `push --apply` reads the contract's names from .env and writes them hub-first, then fans the fleet-scoped ones out; `rotate --apply` runs the weekly credential loop (audit ages, mint where possible, propagate hub-first); `plan` shows the ages read-only |
| `tools/dash config [show\|validate\|schema\|explain\|audit\|sync\|auth]` | read _data/fleet.yml (`show [dotted.key]`); `validate` names every invalid value by its field path, `explain <dotted.key>` says what a setting is, where its value came from and what it accepts, `schema [--check\|--write]` is the JSON Schema generated from tools/fleetcore/settings/ (ADR 0021); `audit` = `dash secrets`; `sync --apply` projects canonical variables onto the fleet; `auth [sync --apply]` resolves the per-repo AI auth order (ai_auth:) and projects CLAUDE_AUTH_ORDER |
| `tools/dash identity [show\|get <key>\|owned <repo>\|json\|literals]` | WHO this instance is, read once from _data/fleet.yml `hub:` (tools/fleetcore/identity.py; ADR 0011) — the hub's repository, the owners whose repos ARE the fleet, the shared repo, the default branch, the bot and the site: `show` every key as key=value, `get <key>` one value for a script (exit 1 when it has none), `owned <repo-or-url>` exits 0 when a repo slug or a GitHub address is the fleet's, `json` the document (fleet-identity/v1), `--instance DIR` another control plane (default: FLEET_HOME, else this checkout); when the settings name no repository it falls back to GITHUB_REPOSITORY and says so, and never invents an owner; `literals [report\|check\|baseline]` counts the owners the framework's code still writes out, against `_data/literal_owners.yml` (tools/literal_owners.py; report only, nothing fails); read-only, no network |
| `tools/dash instance [show\|check\|json]` | WHICH instance the surfaces show and how it has drifted from the framework it pins (tools/fleetcore/instance.py; ADR 0011): `show` the instance root, identity and kit; `check` settings the framework does not know, registry rows that are malformed or disagree with the framework's row for the same repository, an identity that names no owner, a skeleton older than the framework's instance kit (`--strict` fails on warnings too); `json` the document (fleet-instance-check/v1); `--instance DIR` (default: FLEET_HOME, else this checkout); read-only |
| `tools/dash init --owner <owner> [--repo owner/name] [--name …] [--site URL] [--ref v2] [--out DIR] [--write]` | write a fleet instance for an owner (ADR 0011 decision 6; tools/instance_kit.py): its registry from this registry's rows for that owner, the settings overlay with the framework pin, the identity, the organization profile README and the kit's managed files (templates/instance/); DRY RUN unless --write; never overwrites a file and never touches GitHub (default --out .fleet/instances/<owner>) |
| `tools/dash upgrade [--instance DIR] [--ref vN] [--write]` | move an instance to the instance kit this framework ships: replace each managed file it has not edited, name each one it has, regenerate its profile README's project list, record the kit (and --ref) in framework:; DRY RUN unless --write |
| `tools/dash estimate` | draft client-engagement estimates from open issues → _data/engagements.yml |
| `tools/dash projects [inventory\|plan\|apply]` | the issue-triage + Fleet-board backfill pass (constitution § 10/§ 11): `inventory` counts open work per repo; `plan [--board]` compiles _data/projects_backfill.yml into § 11 ops and previews before → after with plan ids (GraphQL for the board, skipped where unreachable; `--repos registry` targets every registry repo, `--closed-since`/`--closed-before` add closed items as Done); `apply FILE --confirm` writes through the service, only with HARNESS_PROJECTS_WRITES=1 (docs/PROJECTS-FRAMEWORK.md § 3b) |
| `tools/dash pm [review\|plan\|roadmap\|releases\|status]` | the routine PM review (docs/PM.md), read-only: `review` reads every open issue and PR of the registry repos, their pull-request state, recent comments, releases and the Fleet project, and reports what is out of line with the project, the roadmap and each release train; `plan` prints the Fleet project ops as before → after (applied by `dash projects apply`, § 11); `roadmap [--write]` the status edits for _data/roadmap.yml (working tree only); `releases` the release train; `status` the committed snapshot's headline |
| `tools/dash decisions [queue\|refresh\|status] [--kind K] [--repo R] [--json]` | the DECISION QUEUE in one call — what waits on Amr across the fleet: `needs-amr` items, amendment / constitution pull requests awaiting ratification, failing or major Dependabot pull requests and ready-to-merge pull requests, from a local index (.fleet/decisions/, served until its TTL) read with a handful of GraphQL queries instead of a sweep of each repo; a hard time budget returns a partial answer that says so; `refresh` reads GitHub now, `status` shows the index without a call; read-only, $0, no model (docs/DECISION-INDEX.md) |
| `tools/dash uplift [scan\|show <key>\|brief\|file <key>\|verify\|status] [--days N] [--repo R]` | FLEET UPLIFT, the inbound arc — what one repo improved that the others still lack, from the local submodule checkouts and a byte comparison of file contents: `scan` lists candidates (a repo changed a file other repos still hold in an earlier version, with the route: the kit that seeded it, or the same patch in each repo), rollouts in flight (a kit or hub change that has not reached everyone) and the features each repo declared or shipped; `show <key>` is one of them with its diff; `brief` the work order a session reads; `file <key>` previews a hub issue for the issue pipeline and `--apply`, typed, files exactly the previewed bytes; `verify` re-derives who is behind a second way and fails if the scan disagrees; reads no GitHub and calls no model (docs/UPLIFT.md) |
| `tools/dash links [scan\|url\|targets] [--repo R] [--no-sites] [--json F] [--markdown F]` | the FLEET LINK CHECK — every link the fleet publishes, checked once: each owned repo's tracked Markdown/HTML (code blocks skipped; relative links resolved against tracked files, case-sensitively), the profile's data files (registry + portfolio) and every live site crawled from its sitemap; github.com links through the GraphQL API (repo, file at a ref, issue/PR, commit, release, workflow badge), everything else over HTTP; lists broken · error · moved links grouped by the repo or site that publishes them, with file:line; `url URL…` checks single links, `targets` lists what a scan reads; read-only, exit 1 on a broken link (docs/LINK-CHECK.md) |
| `tools/dash prs [queue\|refresh\|plan\|apply\|actions\|ready\|order\|review] [--who W] [--kind K] [--repo R] [--priority P0..P3] [--json]` | the PR QUEUE — every open pull request of the hub and the registry repos, its checks collapsed per check (a cancelled run followed by a success is green), the review gate (§ 12.3), the repo's merge method, who moves it next, its priority (P0–P3, with the reasons) and its ties to other open pull requests; `order` prints the dependency chains in the order to merge them, the pull requests that change the same files and the hot paths; `plan <action> --pr owner/repo#n …` reads GitHub live and writes only a plan file (.fleet/prqueue/); `apply --plan-id X [--apply]` re-plans, refuses a plan that moved and, with --apply, runs it: ready, update-branch, rerun, comment, needs-amr, agent (a capped local Claude Code session), close and merge (both off until pr_queue.close / pr_queue.merge are enabled); `plan merge … --script` is a merge batch: the pull requests in dependency order as a shell script you run yourself, each merge pinned to its head commit (the console never merges, § 11.2); `review --pr owner/repo#n` is the AI review a pull request gets when it is marked ready (§ 19.7), run in a capped local session with read-only tools: it prints the review and posts nothing (docs/PR-QUEUE.md, templates/pr-review/README.md) |
| `tools/dash switches [list\|plan\|apply] [--repo R] [--json]` | the LOOP SWITCHES (constitution § 17) — every _data/fleet.yml `switches.loops` record against its live repo variable (one list call per repo; unreadable is never off): the effective state, the map's state, drift and any hold; `plan --loop K\|--repo R\|--group G\|--all --to on\|off --reason TEXT` previews a flip (each variable's current → new and the exact fleet.yml diff) and writes only .fleet/switches/plans/; `apply --plan-id X [--apply]` plans again, refuses a plan that moved and, with --apply, sets each variable on a hub-owned repo, reads it back, records the map (commit it yourself), the activity log and the audit; reads no secret (docs/AI-INTEGRATION.md) |
| `tools/dash releases [list\|show\|review] [--repo R] [--refresh auto\|never\|force] [--json]` | the RELEASE NOTES — every pending release (an open release-please pull request) compiled change by change: its version and the bump its changes call for, each change by kind with the commit and the pull request behind it, and flags (a bump too small, a breaking change, a repeated entry, a change without a pull request); `show --pr owner/repo#n [--markdown]` is one release, or its notes ready to paste; `review [--pr …] [--limit N] [--yes]` is the reviewer `local:release-notes`: one capped, tool-less Claude session a release writes a summary, the highlights (each cites its changes), the risks and a verdict (ship · check · hold), kept until the release changes; a plan until --yes; read-only on GitHub, $0 except review --yes (docs/RELEASE-NOTES.md) |
| `tools/dash stars [summary\|refresh\|starred\|trending\|incorporate\|similar\|show\|feed\|gaining\|brief\|hook\|review\|metrics\|grafana] [--json]` | the OPEN-SOURCE RADAR — the account's GitHub stars sorted and categorised, the repos rising this week, this month and in the fleet's topics, and the repos most like each fleet project, with star velocity, suspect (star-farmed) flags and what a fleet project should review; `refresh` reads GitHub (public data only) and writes `_data/stars.json` + `_data/stars_history.json`; `brief` is the text every local Claude Code session starts with; `hook --install --yes` adds that brief to sessions outside the hub (~/.claude/settings.json); `review [--yes]` is the AI pass (a summary, a verdict adopt · borrow · watch · skip, the fleet project served and ideas per repo, themes over the stars; capped tool-less sessions, a plan until --yes); `metrics --push` sends the radar to the OTel collector for the Grafana dashboard fleet-stars, `grafana --write` renders it; read-only on GitHub, $0 except review --yes (docs/STARGAZER.md) |
| `tools/dash weekly [close\|prepare\|plan\|confirm\|status\|inventory\|brief\|auto]` | the weekly routine (docs/WEEKLY.md), one stage a day: `close` (Friday) saves everything local, tidies, and gives every open pull request and issue one disposition; `prepare` (Saturday) checks that next week's scheduled activities can run; `plan` (Sunday) builds the week's plan, agenda and Monday brief; `confirm --apply` is the only external write (wip/ pushes, Fleet project ops, the weekly PR) and never merges or closes; `tidy [--apply]` accounts for the folders beside the hub (~/bamr87-*) and removes the worktrees among them proven safe; `brief <stage>` prints the Grok bot's half; `auto --scheduled` is the LaunchAgent's entry (tools/install-weekly.sh) |
| `tools/dash ops [list\|show\|run\|jobs]` | the Harness Console's operation ALLOWLIST from a terminal — `list [--group G]`, `show <op>`, `run <op> [key=value…] [--confirm] [--explain] [--here\|--console]` (same validation and confirm gate as the console; joins the running console's job list when it serves this checkout), `jobs [id]`; what the /harness:*, /loops:* and /console:* slash commands run (.claude/README.md) |
| `tools/dash conflicts [scan\|triage\|resolve\|sweep\|budget]` | resolve merge conflicts in a local session: `sweep` runs every conflicting PR up the tiers, script first, then a capped model; never merges (docs/JEV.md) |
| `tools/dash ledger` | accrue engagement actuals + variance from usage evidence (/engagements/ portal) |
| `tools/dash lake [sync\|sessions\|assist\|review\|recall\|status\|export]` | the local data lake — `sync` extracts GitHub runs/jobs/steps/logs/issues/workflows/.factory into .dash-lake/fleet.sqlite; `sessions` extracts this machine's Claude Code transcripts; `assist` reads the console assistant's page audit and AI-ledger rows in and reports them with the sessions that drove a page, docked or paired; `review` analyzes BOTH planes offline; `recall --query WORDS [--days N] [--repo R] [--limit N] [--json]` searches the stored sessions by keyword (read-only, redacted excerpts); `status` reports it; `export [--local] [--dry-run]` ships OpenInference traces to Phoenix (:6006; docs/HARNESS-OPS.md) |
| `tools/dash content [sync\|report\|plan\|brief\|file\|trace\|writing]` | the CONTENT ATLAS — `sync` extracts the fleet.yml `content.sites` (lifehacker.dev, it-journey, …) into the lake; `report` shows topics/activity/aging/hygiene/pillar coverage + suggestions; `plan` approves/rejects directives in _data/editorial.yml; `brief` renders a site's brief; `file [--apply]` opens approved directives as issues in the site's repo; `trace [--apply]` reads back the pull request that answers each filed directive; `writing [--verify]` writes the writing index behind the console's Writing page, a featured article and a sample from every publication linked where it lives (_data/writing.yml) (docs/CONTENT-ATLAS.md) |
| `tools/dash dev <cmd> [project...]` | the fleet DEV STACK — launch/debug any submodule from the hub up\|down\|ps\|logs\|exec\|build\|config\|ports\|list\|groups; --all for everything, --group G for a collection (containers.groups), --debug to layer a repo's own debugpy compose (docs/FLEET-COMPOSE.md); --node N (or DASH_DEV_NODE) runs it in that node's checkout, and `logs` holds the stack's ports on this loopback while it follows (docs/PLATFORM.md) |
| `tools/dash docker <cmd>` | the fleet Docker standard — audit\|apply\|check\|tags\|fleet; image versions live in _data/fleet.yml `images:`, fan-out via fanout.yml (kit: docker; docs/DOCKER.md). `view [--write]` builds the consolidated /docker/ dashboard (_data/docker.yml) |
| `tools/dash serve` | build the public site (the console, static) and serve it on :4000; CONSOLE_SITE=<key> builds one of the other sites `_data/profile.yml` declares (docs/CONSOLE-PAGES.md) |
| `tools/dash tui [--docker]` | terminal command center — registry, health, triage inbox, harness wires + live Docker (DASH_DOCKER_HOST, default local,ssh://forge) |
| `tools/dash host [setup\|ps\|up\|rebuild --wipe-all]` | forge Docker host — up a submodule, or the legacy whole-hub rebuild (deletes every container and volume on forge, so it needs --wipe-all) |
| `tools/dash node [status\|plan\|gen\|key\|run]` | where hub workloads run — the Mac edge and the x870e workload node, from _data/fleet.yml `nodes:` (docs/PLATFORM.md); read-only except gen, which writes .fleet/nodes/, and `run <node> -- <args>`, which runs `dash <args>` in that node's own checkout over SSH |
| `tools/dash infra [plan\|apply] [node]` | the IaC layer — OpenTofu plans a workload node's network and volumes (infra/); apply needs --yes and a saved plan of the current inputs |
| `tools/dash cloud [status\|map\|check\|json]` | where each repo's deliverable runs when it is not on a fleet node — every deployment read from the repos' own workflows and infrastructure files, by provider (_data/fleet.yml `clouds:`; docs/CLOUDS.md): `map [--provider P] [--repo R]` the deployments, `check [--strict]` the findings (a stored credential where the rule is a federated login, a credential the token contract does not name, resources no file declares), `--instance DIR` another control plane's repos; read-only, no network, calls no provider |
| `tools/dash apps [list\|url\|open\|check\|plan\|assist\|json]` | the app portal's launcher — every fleet frontend with its live address and its local dev stack's (registry `frontend:` ⨝ _data/ports.yml; docs/FRONTEND-PLATFORM.md); `open <app> [--target local]` opens it in the console, `check` asks each address whether it answers and can be framed, `plan` lists every repo's frontend component and what it is owed, `assist` the assistant baseline each repo's platform gets (the page bridge and its adapter, or the agent context; ADR 0014), `assist activity [--days N] [--json]` what the console's assistant did (its messages from the AI ledger and its page audit; tools/fleetcore/assistlog.py); read-only |
| `tools/dash console [--docker]` | the Harness Console — local control plane UI on :4001 (native venv, or the compose service; docs/HARNESS-OPS.md) |
| `tools/dash mcp [--http\|--tunnel]` | the Harness Console as an MCP server for AI agents — stdio, streamable HTTP on 127.0.0.1:4002 with bearer auth, or a temporary cloudflared tunnel (tools/console/docs/mcp-layer.md) |
| `tools/dash sync` | update submodules + regenerate dash data |
| `tools/dash foreach <cmd...>` | run a shell command in every checked-out submodule |
| `tools/dash run <tool> [args]` | run a scripts/ submodule tool (forkme, stashme, ...) |
| `tools/dash new <name> [args]` | scaffold a new project and register it |
| `tools/dash adopt-release <repo>` | scaffold the release-please pipeline (--all for active repos) |
| `tools/dash protect <repo>` | plan the fleet ruleset on a repo's default branch: merge commits only, the CI gate (--apply writes it after the maintainer types the repo's owner/name; under CI, an agent or a non-terminal stdin it exits 3 and writes nothing; --check audits; --all; docs/BRANCHING.md) |
| `tools/dash evolve` | how to evolve the monorepo itself (the local /loops:evolution hub loop; the CI pass was retired) |
| `tools/dash evolve --repo <name>` | run the repo-evolution loop on one opted-in submodule now (draft PR in its own repo) |
| `tools/dash evolve --all` | run the weekly repo-evolution loop on every auto_evolve submodule now |
| `tools/dash scout [plan\|--repo <name>\|--all]` | the daily repo-scout loop — `plan` shows today's sample and briefs locally; `--repo`/`--all` dispatch repo-scout.yml (issues in the repos' own trackers; -f dry_run=true to rehearse) |
| `tools/dash loop <list\|doctor\|plan\|run\|publish\|show\|budget>` | run a loop's agent step locally with headless Claude Code — isolated, sandboxed, no network, no GitHub credential, held to budget.loops; `plan` and `run --rehearse` cost nothing; `run <loop>` is a capped attempt plus a dry-run preview of the exact issue bodies, and `--apply` (typed by the maintainer) files them; `publish <run> --apply` files a reviewed dry run; `doctor` is the no-spend host check, `doctor --live` the one-time ≤ $0.10 canary (docs/JEV.md) |
| `tools/dash refine <surface\|plan\|evidence\|missions\|library\|reflect>` | recursive harness refinement (Harness²), $0 but `reflect` — `surface check [root]` validates a repo's harness surface (context files, skills, agents, hooks, MCP), `plan <loop>` prints one Propose–Probe–Compose step's schedule and ceiling, `evidence <loop> --item KEY` builds the redacted evidence tree a proposer would read from real local runs, `library` manages the experience library in _data/harness_library, `reflect [--rehearse]` turns the week's agent incidents into candidate lessons from ONE capped session (previews; `reflect publish <stamp> --apply` files a draft PR) (docs/HARNESS-REFINEMENT.md) |
| `tools/dash ai` | shadow-priced Claude Code usage per repo (local) |
| `tools/dash ai check` | reconcile that ledger against ccusage (pricing/alias/dedupe audit) |
| `tools/dash ai run -- <args>` | run `claude -p` under the fleet.yml dollar cap, recording what it cost |
| `tools/dash ai models\|bindings\|switch` | which model each kind of AI work runs on and what a switch would take (_data/fleet.yml `ai_models.classes`; docs/AI-MODELS.md): `models` the classes with every place that also names their model (a switch should be ONE line), `bindings [--model M] [--class C]` those places with file and line, `switch <class> --to <model>` the plan: the edits it still owes and whether each agent it moves is proven on the target by a recorded eval run (`tools/evals.py run <role> --model M --record`); read-only, no model call |
| `tools/dash hf [status\|plan\|pull\|verify\|resolve\|env\|preset\|check\|profile\|load\|eval\|account]` | the Hugging Face model plane, run from its own repository projects/model-plane (ADR 0033; docs/HUGGINGFACE.md): `status` each pinned model in the store and served, each runtime answering, each repo's state; `plan --set core` what a pull fetches and the commands; `pull … --apply` downloads at the pinned revisions with every digest checked (a deploy step); `verify [--deep]` the store against the catalog; `resolve` the catalog against the Hub; `env <repo> [--from fleet]` the variables a repo sets; `preset --write` llama.cpp's router preset; `profile <repo>` a repo's models by role with their eval stack; `load <repo>` and `eval <repo>` plan its set and its evals (`--apply` and `--run` act); `account whoami\|collections` the Hugging Face account and its private collection per specialization |
| `tools/dash observe [up\|down\|ship\|status\|smoke\|verify\|evaluate\|open\|reset\|claude]` | the local LOG plane — `up` starts the elk + metrics profiles (Elasticsearch/Logstash/Kibana/Filebeat + Grafana + Qdrant + the OTel collector and Prometheus) and installs ILM + dashboards; `claude enable --apply` points this machine's Claude Code native OpenTelemetry at the collector; `ship` replays the lake's Actions logs in as ECS documents; `status` reports the three planes and the Kilo code index; `smoke` proves a metric travels collector → Prometheus, in a throwaway stack (`--no-up`: in the running one); `verify` re-renders ILM/templates from _data/fleet.yml; `evaluate` runs the evaluators in Phoenix (span, session and JEV-outcome annotations, $0); `open` is the Console's Observe tab (docs/OBSERVABILITY.md) |
| `tools/dash index [status\|coverage\|search\|harmonize\|supplement]` | analyse the code index — `coverage` is chunks per submodule; `search` is semantic search above the contract floor; `harmonize` lists which projects share a pattern and which do not; `supplement` indexes the dot-directories the scanner skips (.github), a dry run until `--apply` (docs/OBSERVABILITY.md) |
| `tools/dash up [names…\|--group G\|--all] [--wait S\|--no-wait]` | start the shared container plane (workspace, console, one Postgres, one Redis on the `fleet` network), then each named submodule as its OWN compose project on its _data/ports.yml allocation, and wait until each answers — the same launcher as `dash dev up`, which this is with the core added (docs/CONTAINERS.md) |
| `tools/dash down [--all] [-v]` | stop the core, or every project too (the core last); `-v` also drops volumes |
| `tools/dash ps` | what is running fleet-wide, and who is on the shared network |
| `tools/dash doctor` | environment checks (setup.sh --dry-run) |
| `tools/dash test` | run the aggregate test suite |
| `tools/dash gen <health\|readme\|ai\|ai-check\|ai-run\|ai-usage\|actions\|daily\|triage\|harness\|harnesses\|agents\|lake\|content\|observe\|remediate\|issues\|reconcile\|vendor\|estimate\|ledger\|targets\|workflows\|all>` | run the registry generator |
| `tools/dash help` | this help |
<!-- AUTO:dash-cli:end -->

## Monitoring & "needs attention"

`dash-gen health` aggregates, per repo: stars, CI build stats (pass-rate, last conclusion, failing workflows), open issues (bugs / good-first-issue / stale), open PRs, commit activity (7/30d, last-commit age), latest release age, and security alerts. It computes an **attention level**:

- 🔴 **red** — CI failing, or an `active` repo with no commits past the stale threshold, or open security alerts.
- 🟠 **amber** — too many open bugs, stale issues, flaky CI, or security alerts.
- 🟢 **green** — healthy.

Thresholds live in [`_data/health_thresholds.yml`](../_data/health_thresholds.yml). The board surfaces on the `/projects` page (and the "Need attention" tile on Home), in `tools/dash monitor`, in `tools/dash tui`, and as the input signal for the self-evolution loop.

## AI activity (shadow-priced usage)

`tools/dash ai` tracks Claude Code activity across **every repo touched from this machine** — including repos outside the monorepo. Claude Code writes a JSONL transcript per session to `~/.claude/projects/` with the model and full token breakdown for every assistant turn; on a subscription plan there's no invoice, so the generator answers _"what would this cost at API list prices?"_:

- **Scan** all session files, dedupe streamed records, attribute each turn to a repo via its `cwd` (worktrees and submodule gitdirs fold back to their repo).
- **Persist** daily `(machine, day, repo, model)` aggregates in `~/.claude/ai-activity-ledger.json` (max-merge), so history outlives Claude Code's ~30-day transcript cleanup.
- **Report** to the gitignored `_data/ai_activity.yml`, rendered at `/ai-activity/` (repo/model/day tables, cache-read ratio — the highest-leverage cost signal).

Costs are **estimates** (tokens × list prices; unknown models are flagged, not guessed). Local-only by design: it never runs in CI, and the published dash shows a "run `tools/dash ai` locally" notice instead of your spend.

### Reconciliation (`tools/dash ai check`)

Those three inputs — the `PRICING` table, `MODEL_ALIASES`, and the dedupe — are all hand-maintained, and they write a **gitignored** file nobody diffs. There is no CI gate that could catch drift, because the data does not exist on a runner. So the audit is the only mechanism available, and without it the table quietly lost `claude-opus-5` for two months and reported the most expensive model in the lineup as **free** ([#130](https://github.com/bamr87/bamr87/issues/130)).

`tools/dash ai check` ([`ai_reconcile.py`](../.github/scripts/dash-gen/ai_reconcile.py)) re-reads the same `~/.claude` transcripts through **ccusage** — an independent third-party reader — and compares per `(day, model)`:

- **tokens** (input / output / cache-write / cache-read). Same source, so they must agree. This half is the point: a **dedupe regression** changes token counts while leaving the model set and the price identical, so a cost-only comparison cannot see it at all.
- **cost** — ours at list prices, ccusage's from its own price source. A gap here means the pricing table or an alias has drifted.

ccusage is a cross-check, never the source of truth: the ledger stays authoritative, and the check never writes to it or edits `PRICING`.

Deltas are split into **explainable** (itemized, exit 0) and **unexplained** (exit 1 past tolerance):

| reason | what it means |
| --- | --- |
| `unpriced-model` | no `PRICING` row, so we bill $0 while ccusage reports real cost. **Cost only** — a token gap on an unpriced model is still drift. |
| `intro-pricing` | `ai_activity.INTRO_PRICING_UNTIL` names a model and the last day on which we deliberately use list price where ccusage billed an intro rate. Cost only, and it expires. The table is empty today and is kept for the next intro rate: `claude-sonnet-5` was in it through 2026-08-31 (the week of the run below), but the $3/$15 that was to follow never came, so $2/$10 is its list price and its `PRICING` row. |
| `day-boundary` | an adjacent day carries an opposing delta that cancels this one — a timezone/bucketing difference, not a lost record. |

Two scoping rules keep it from crying wolf: **today is excluded** (`--include-today` opts back in), because the ledger is a snapshot and ccusage is read seconds later, so a day still being written can never reconcile; and the window is clamped to the range ccusage observed, since Claude Code prunes transcripts after ~30 days while the ledger keeps that history.

**Cadence:** on demand, and after touching `PRICING`, `MODEL_ALIASES`, or the scan's dedupe. Never in CI. **Offline-safe:** ccusage absent, offline, or emitting a changed schema prints a `SKIP` with the reason and exits **zero** — a skip is never reported as a clean bill of health. The ccusage version is **pinned** in [`_data/fleet.yml`](../_data/fleet.yml) → `ai_reconcile:` (with the tolerances) so a schema change fails loudly instead of skewing the comparison.

```console
$ tools/dash ai && tools/dash ai check
ai check — ledger vs ccusage@20.0.20
  machine <host> · 2026-08-24 … 2026-08-30 (7d) · 9 (day, model) pair(s)
...
EXPLAINABLE (1)
  2026-08-30 claude-sonnet-5  cost  $12.4000  $8.2700  -$4.1300  intro-pricing
UNEXPLAINED (0)
OK — reconciled within tolerance (cost 2.0% / $0.01, tokens 1.0%).
```

### Burn-rate self-awareness (opt-in MCP)

The same data can be exposed to an agent **mid-session**, so "what has this run cost so far" is answerable and cost economizing can become an in-loop instruction (switch model, compact, stop early) rather than a post-hoc review.

This is **opt-in and inert by default** — an always-on MCP server costs session startup and context on every run, for a question most runs never ask. To enable it, add the entry below to `mcpServers` in `.mcp.json` **in your own checkout**, and don't commit that:

```json
"ccusage": {
  "command": "npx",
  "args": ["-y", "@ccusage/mcp@18.0.11"]
}
```

> **`.mcp.json` does not yet carry this entry.** The intended shape is a sibling
> `_optionalServers` key holding the block above — Claude Code reads only
> `mcpServers`, so it stays inert and a fresh clone starts nothing extra. Neither
> the tier-2 nor the tier-3 agent could write it: `.mcp.json` is permission-gated
> in this agent harness and the edit was refused both times, and working around a
> permission decision is not something an agent should do. It is a hand-apply for
> a human with write access — see [#130](https://github.com/bamr87/bamr87/issues/130).

**Caveat, verified 2026-08-31:** upstream deprecated `@ccusage/mcp` in favour of `npx ccusage`, but `ccusage@20` has no MCP surface at all (`ccusage mcp` → `Unknown command 'mcp'`), so `18.0.11` is the last version that exposes one. It responds to an MCP `initialize` over stdio and works, but treat it as a convenience: **`dash ai check` is the maintained audit path**, and it pins ccusage separately in `_data/fleet.yml`.

## Actions optimization loop (analytics → ranked queue → fixes)

The Actions layer doesn't just _report_ waste — it closes the loop, and it does so inside the ONE daily workflow, `fleet-pulse.yml`:

1. **Measure** — the `pulse` job runs `actions_analytics.py` across the fleet and commits `_data/actions_usage.yml`, flagging each workflow as `failing` / `flaky` / `slow` / `high-cost-low-value` / `cancel-heavy` and ranking by a `priority` score (wasted minutes + ineffective minutes). Rendered at `/actions/`.
2. **Triage** — the same job runs `dash-gen remediate`, which merges the **cost** signal above with the **failing** signal from `_data/fleet_triage.yml` into one queue keyed on `owner/repo:workflow-path`. A workflow that is both red and expensive is therefore ONE candidate carrying both signals — the failure mode of the two split loops this replaced, which filed competing tickets for the same workflow. Candidates are classified hub-fixable or cross-repo, ranked, deduped against open issues **and** PRs in both the hub and the target repo, and capped per `_data/fleet.yml`.
3. **Fix** — the `doctor` job (`needs: pulse`) runs an **Opus Claude Code agent** that reads each candidate's logs and opens a draft **PR with the fix** — in the hub, or in the submodule that owns the workflow — falling back to a hub issue when it can't. Gated on Claude auth (`CLAUDE_CODE_OAUTH_TOKEN` preferred, `ANTHROPIC_API_KEY` fallback — see [AI-INTEGRATION.md](AI-INTEGRATION.md)); self-skips when absent.

Run the triage locally with `tools/dash remediate`; the analytics itself is `tools/dash actions`.

Two standing rules came out of the incident that killed the previous four-workflow version of this loop (a `main` ruleset made each one's closing `git push` fail, silently, for three weeks): **never end a workflow in a bare `git push` to a protected branch** — use `.github/actions/utilities/publish-data`, which falls back to a PR — and **prefer `needs:` over `workflow_run`**, which is skipped as collateral when an upstream workflow fails.

## Anti-drift: gates + auto-fix PRs

**Hard gates** ([`tools/check-drift.sh`](../tools/check-drift.sh), run by `drift-check.yml` — a fast offline+API check, no site build) fail CI on: registry ↔ `.gitmodules` mismatch, stray/unregistered project dirs, a stale README AUTO span, missing top-level READMEs, SCHEMA.md pyramid errors or a stale generated `projects/SCHEMA.md` (check (h), `tools/schema_lint.py`), and workflow expressions written as prose inside a composite action's `description:` (check (l) — a manifest is a template, so such an expression is evaluated for real and the action fails to load for every caller), and a live expedite-sprint record that breaks the standard (check (r), `tools/sprint_record.py lint` over `_data/sprints/`: a second active sprint, a gate out of order or passed by anyone but the maintainer, a secret-looking value, an unlabelled USD figure, an active sprint at its cap), and a `.agents/skills` mirror that differs from `.claude/skills` (check (v): the copy for agent hosts that do not read `.claude/` is copied from the one skills root, never edited). Advisory (non-gating): GitHub-reality drift (renames/deletions/branch) and standardization. The internal-link check is local-only (`tools/check-drift.sh --links`, needs a built `_site`).

**Pyramid Schema**: every directory carries a lintable `SCHEMA.md` contract of what lives where ([SCHEMA-FRAMEWORK.md](SCHEMA-FRAMEWORK.md)). `projects/SCHEMA.md` is generated by `tools/gen-projects-schema.py`; submodules adopt their own pyramids via the seed kit (`tools/seed-schema.sh`) or `fanout.yml` (kit `schema`).

**Auto-fix bots**: submodule pointer bumps land directly with `[skip ci]` (`update-submodules.yml`, via `publish-data`, which falls back to a PR when a ruleset refuses the push); registry reconciliation (`reconcile-registry.yml`, which also regenerates the README `AUTO:projects` span in the same PR), the weekly schema re-vendor (`schema-vendor.yml`) and dependency updates (`dependabot.yml`) open PRs.

Live monitoring data (`project_health.yml`) is network-derived, **ephemeral**, and gitignored — generated on each deploy so it never flaps the gate.

## Self-evolution loop

`triage-attention` reads the Monitor signals → `sync-project-docs` updates the registry → `evolve-project` makes a focused improvement → `refresh-portfolio` regenerates → PR to `main` → gates verify → human merges → dash republishes. The hub has no CI twin for this loop (`unified-evolution.yml` was retired on 2026-10-27, unrun since July); filed hub issues go through the issue pipeline instead. So "which repos need attention" both shows on the frontend and steers what the AI works on next.

Beyond the monorepo, the weekly **repo-evolution loop** carries the same idea to the individual upstream repos: `repo-evolution.yml`'s deterministic `plan` job (`dash-gen targets`) selects every owned, non-archived submodule with `auto_evolve: true`, skips any whose previous pass is still open, and writes each a brief from the registry and the triage snapshot; its matrix `evolve` job runs one Opus agent per repo and opens a **draft PR in that repo**. The brief material lives in `.github/evolution/`, the caps in `_data/fleet.yml`. Full details in [`docs/EVOLUTION.md`](EVOLUTION.md).

## One-time setup

1. Repo **Settings → Pages → Source = "GitHub Actions"** (the dash deploys via `build-dash.yml`, the sole Pages surface; the old MkDocs `build-docs.yml` has been removed).
2. Provision Claude auth for the AI workflows (`claude.yml`, `fleet-pulse.yml` `doctor`, `issue-pipeline.yml`, `fanout.yml` (kit `schema`) `agent_fill`): `claude setup-token` → `gh secret set CLAUDE_CODE_OAUTH_TOKEN -R bamr87/bamr87` (preferred; `ANTHROPIC_API_KEY` is the fallback). Full secrets matrix: [AI-INTEGRATION.md](AI-INTEGRATION.md). `repo-evolution.yml` uses the same Claude auth plus `FLEET_TOKEN` (probed, not presence-checked) to check out and open draft PRs in the target repos — see [EVOLUTION.md](EVOLUTION.md).
3. `pip install -r .github/scripts/dash-gen/requirements.txt` and `gh auth login` for local `tools/dash-gen health`.
