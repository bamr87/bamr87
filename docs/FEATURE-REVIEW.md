# The feature review

> Once a week, every repo's feature index and PRD read against its files and against its siblings: a validator and a matcher at $0, three capped agents that critique, suggest, find libraries and harmonize, and one console page where the maintainer approves, modifies, holds or dismisses the week's findings in bulk.

The fleet writes down what each repository does (`features/features.yml`, schema `features/v1`) and what it must do (`PRD.md`, requirements `FRn` and `NFRn`). The feature review reads those records every week and asks what nobody asked on a schedule before: are the claims true, are the features worth keeping, what is missing, does a library already do it, and is the fleet building the same capability twice? It is the loop that keeps the fleet's features improving, expanding, harmonizing and consolidating. The decision is [ADR 0030](adr/0030-feature-review-harness.md).

|  |  |
| --- | --- |
| **Package** | [`tools/feature_review/`](../tools/feature_review/README.md) (`python3 -m tools.feature_review`) |
| **CLI** | `tools/dash features review [status \| scan \| run \| digest \| list \| show \| decide \| apply]` |
| **Console** | **Fleet → Feature review** (`/features/review`; `GET /api/features/review`, `POST …/decide`, `POST …/apply`); Operations → _feature-review-run_ (the $0 scan, then the agents, behind the spend confirm; the scan alone is `tools/dash features review scan`) |
| **Schedule** | One LaunchAgent, `com.bamr87.feature-review` ([`tools/install-feature-review.sh`](../tools/install-feature-review.sh)): daily 08:47 local, the week's work once an ISO week on or after `feature_review.weekday` (Saturday) |
| **Config** | [`_data/fleet.yml`](../_data/fleet.yml) `feature_review:` (defaults: `tools/feature_review/config.py`) |
| **Switch** | `feature_review.enabled` (`hub/feature-review` in `switches:`); `feature_review.ai.enabled` turns the agents alone off |
| **Data** | [`_data/feature_review.yml`](../_data/feature_review.yml) (`feature-review/v1`, written by the pass) and [`_data/feature_decisions.yml`](../_data/feature_decisions.yml) (`feature-decisions/v1`, written by the console and `decide`); `.fleet/feature-review/<week>/` (prompts, answers, `report.md`; git-ignored) |
| **Agent** | `local:feature-review` in [`_data/agents.yml`](../_data/agents.yml) (`harness.agents`) |
| **AI cost** | $0 when nothing changed; at most `run_usd` ($6) a week and `monthly_usd` ($20) a month, inside `budget.loops`. Every figure is API-equivalent (estimate) |
| **Tests** | `python3 tools/test_feature_review.py` (offline: real git repos in a temp dir, a stubbed model; the console routes when FastAPI is installed) |

## Run it

```bash
tools/dash features review                  # the latest week's headline
tools/dash features review scan             # $0: validator + matcher over the whole fleet, ~5 s; plans the agents
tools/dash features review run              # the same, printing the agent sessions it would start and their caps
tools/dash features review run --yes        # … and run them (tool-less, capped, recorded in the AI ledger)
tools/dash features review run --repo ocrmd --force --yes   # one repo, reviewed whether it changed or not
tools/dash features review digest           # the week's report (Markdown)
tools/dash features review list --kind suggest --repo bashos
tools/dash features review show fr-1a2b3c4d5e
tools/dash features review decide --hold --where kind=validate,repo=gamma --note "after the release"
tools/dash features review decide --dismiss fr-1a2b3c4d5e fr-6f7a8b9c0d --note "not this repo's job"
tools/dash features review decide --modify fr-1a2b3c4d5e --set priority=P1 --set repo=zer0-cms
tools/dash features review apply            # what approval would write
tools/dash features review apply --write    # write it to the working tree (never commits)
```

## The pass

```text
 registry ─┐     ┌──────────── $0, ~5 s ─────────────┐   ┌──── capped, tool-less, only what changed ────┐
 checkouts ├──▶  │ gather   each repo at origin/<branch>│──▶│ critic      one session per changed repo     │
 radar ────┘     │ validator  claims vs files, PRD    │   │ librarian   feature × library pairs, batched │──▶ ledger ──▶ /features/review
 roadmap ───────▶│ matcher    clusters, capabilities, │   │ harmonizer  the cross-repo clusters, once    │    (_data/feature_review.yml)
                 │            library candidates      │   └──────────────────────────────────────────────┘          │
                 └────────────────────────────────────┘                                     decide (bulk) ──▶ _data/feature_decisions.yml
                                                                                             apply ──▶ _data/roadmap.d/, docs/features/features.d/
```

### Gather

The hub and every registry repository a fleet owner holds (`hub.owners`), whose status is in `feature_review.statuses` and which has a checkout, are read at `origin/<branch>` as of the last fetch (HEAD when there is no remote branch). A linked worktree reads the main checkout's submodules, as uplift does; `--projects DIR` or `FEATURE_REVIEW_PROJECTS` names another folder. Per repository: the feature index, the PRD's requirements, its overview and goals and its generated catalog block, the README's first paragraph, the declared dependencies (`package.json`, `requirements*.txt`, `pyproject.toml`, `Gemfile`, `go.mod`, `Cargo.toml`, as `<ecosystem>:<name>`), the file tree, and a fingerprint of the four. The radar's matches per project come from `_data/stars.json`, and the titles the roadmap already holds per project from `_data/roadmap.yml` and `_data/roadmap.d/`.

### The validator

Deterministic, one finding per repository and rule (the first `max_items` items listed in full), so a rule that fires forty times is one decision:

| Rule | Kind | Fires when |
| --- | --- | --- |
| `no-index` / `no-prd` | validate / spec | the repo has no feature index / no PRD |
| `index-error` | validate | the index does not parse |
| `duplicate-id`, `invalid-status` | validate | an id used twice; a status outside shipped, partial, planned, deprecated, tbd |
| `dangling-path` | validate | a `link`, `docs`, `tests` or `scenarios` path is not in the tree (URLs and site routes are not paths) |
| `status-contradiction` | validate | shipped or partial with `implemented: false`; planned with `implemented: true` |
| `no-proof` | validate | shipped with neither a test nor a scenario, and no `{na: reason}` waiver |
| `untraced` | spec | shipped with no requirement in `prd:` |
| `unknown-requirement` | spec | `prd:` cites an id the PRD does not have |
| `orphan-requirement` | spec | a functional requirement (`FRn`) no feature cites; an NFR is a quality bar, never an orphan |
| `stale-plan` | critique | planned with a `date` older than `stale_planned_days` |
| `catalog-missing` / `catalog-drift` | spec | the PRD has no generated catalog block / it lists other ids than the index |

A validator finding of a repository that was read and no longer fires resolves itself.

### The matcher

- **Clusters.** Every feature in the fleet is a tf-idf vector over its title, description and tags (generic words such as "feature" and "page" are dropped). Two features of different repositories at `match.min_similarity` or more are a pair; the pairs' connected components are clusters, and a component larger than `match.max_size` is split again at a higher threshold so a cluster stays one capability. A cluster whose members nearly all carry one title is a hub kit already seeded everywhere (`kit`); it is shown, not sent to the harmonizer.
- **Capabilities.** `feature_review.capabilities` maps the libraries that do one job (Markdown, YAML, HTTP clients, web frameworks, test runners, CLI parsing, LLM SDKs, ORMs, UI kits, search, PDF, OCR, diagrams). Where one ecosystem in the fleet uses two or more of them for the same job, the matcher raises a `harmonize` finding with the spread, pointing at [docs/specs/STACKS.md](specs/STACKS.md) for the choice.
- **Library candidates.** For each repository, the radar's starred and discovered repositories (never a suspect or archived one, never one the radar's AI judged `skip`) are lined up against each feature; a pair sharing `match.library_min_overlap` distinctive terms, the project's own generic terms excluded, is a candidate for the librarian.

With `feature_review.ai.enabled: false` the matcher raises its own low-severity findings instead: clusters across three or more repositories, and radar `adopt` verdicts that line up with a feature.

### The agents

Each is one `claude -p` through `tools/dash-gen ai-run`, the radar's posture: the prompt on stdin, an empty working directory, no MCP server, every tool denied, the role's dollar cap, the usage-limit skip, and a row in the AI ledger tagged `loop=feature-review` (so it counts toward `budget.loops`). Repository and library text sits inside a `<data>` block the prompt calls data. The answer is held to a schema; a finding naming a feature, requirement, library, cluster or repository the session was not given is dropped, every string is cleaned and clipped, and one carrying a credential-shaped string is withheld. Each role names a model class (`ai_models.classes`, ADR 0019), never a model.

| Agent | Class | Sees | Returns |
| --- | --- | --- | --- |
| **critic** | `fast` | one repo: README summary, PRD goals and requirements, every feature with its status, trace and proof, the validator's findings, its features' nearest features elsewhere, what the roadmap already holds | critiques of existing features (with an exact field edit where one fits), new features grounded in the PRD and the siblings, requirement changes (add, reword, retire, trace) |
| **librarian** | `fast` | up to `batch` feature–library pairs | per pair: covers fully, partly or not; adopt, borrow or skip; why; the effort |
| **harmonizer** | `standard` | the non-kit clusters and the capability spread | per cluster: consolidate (one owner), harmonize (one library, contract or kit), share-kit, or leave |

**Only what changed is sent.** The critic sees a repo when its fingerprint changed since its last review or the review is `max_age_days` old, at most `critic.max_repos` a week, changed repos first (the fleet's 39 repos take about four weeks at the defaults); the librarian sees pairs it has not judged (`library_memo`); the harmonizer runs when the clusters changed. A run plans its sessions, then drops the lowest priority until the sum of their caps fits `run_usd`; a scheduled run also stops at the month's headroom (`monthly_usd`, and `budget.loops`' scheduled stop), and does not spend at all when the AI ledger cannot be read.

## The ledger

`_data/feature_review.yml` holds the open findings, the resolved and expired ones for `resolved_keep_weeks`, each repo's last fingerprint and review, the librarian's memo, the cross-repo clusters, the capability table, the last 26 runs (sessions, cost, counts) and the summary. Each finding has a stable key (`fr-` and ten hex digits): from its rule and subject for the validator and matcher, from its kind, repo and normalised title for an agent. An agent finding whose words overlap an earlier one of the same kind and repo at `dedupe_jaccard` (0.6) is that finding seen again; one that overlaps a dismissed finding is suppressed. An agent finding nobody decided in `expire_weeks` is set aside as expired.

The pass never writes the decisions, and the console never writes the findings.

## Deciding the week

The console's **Feature review** page shows the week: pending (new this week, carried, held), approved and waiting to apply, applied, dismissed, the last run's cost; then every finding, grouped by kind or by repo, filtered by status, kind, repo, role and text from the address bar. Select rows one by one, a whole group from its header, or everything shown, and use the bulk bar:

| Action | Recorded as | Then |
| --- | --- | --- |
| **Approve** | `approve` | waits for apply |
| **Modify…** | `modify` with the edits: on one finding its title and proposal too, on many the priority, effort or target repo | waits for apply, with the edits |
| **Hold** | `hold` | comes back next week under _held_ |
| **Dismiss** | `dismiss`, with the note as the reason | gone for good, and the same finding in other words with it |

A finding's drawer shows everything it carries: the detail, the proposal, an exact field edit or requirement text, the items, the acceptance criteria, the evidence and the decision's history. `tools/dash features review decide` does the same from a terminal, by key or by `--where kind=…,repo=…,role=…,status=…`. Every decision lands in `_data/feature_decisions.yml` in the working tree, with what the finding said, so the record survives the finding.

**The roles' acceptance** is read from these decisions (constitution § 29, ADR 0009): per role, approved and modified against dismissed, and the cost. A role whose findings are mostly dismissed shows it within a few weeks.

## Apply

**Apply approved…** on the page (a preview of every file, then _Write_) or `tools/dash features review apply --write` turns each approved or modified decision not yet applied into:

- `_data/roadmap.d/<slug>.yml`: a roadmap entry (`id: FF-NEW`, status `approved`, `source: feature-review:<key>`) for the finding's repository, its problem, proposal (with the exact field edit or requirement text, and the items) and acceptance criteria, numbered at merge ([amendment 0002](amendments/0002-conflict-free-numbering.md));
- for a new feature in the hub itself, also `docs/features/features.d/<slug>.yml`: a planned feature (`id: HUB-NEW`) with its requirement under `prd_new:`, so the hub's index and PRD gain both at merge.

The decision is marked applied with the files it wrote. Nothing is committed, pushed or filed: commit the week's files in one pull request (the weekly routine's `confirm` can carry it), and the roadmap, the PM review, the Work board, the backlog fan-out and the issue pipeline take it from there, with Claude Code executing it (constitution § 26).

## The report

Each run writes `.fleet/feature-review/<week>/report.md`: the headline, the pending findings by kind, the roles' table, the planned sessions when it did not spend, the notes (what was skipped and why), the cross-repo capabilities and the repos it could not read. `tools/dash features review digest` prints it from the committed ledger.

## Turning it on

The loop runs on this Mac, so installing it is the maintainer's deploy step (constitution § 10.5):

```bash
tools/dash features review scan               # once, to see the first week ($0)
tools/install-feature-review.sh --print-job   # what the LaunchAgent will run
tools/install-feature-review.sh               # install it (daily 08:47 local; the week's work once)
tools/install-feature-review.sh --uninstall   # remove it
```

The first week lists every standing gap in every index at once (about a hundred grouped findings on 2026-12-12); hold or dismiss by group, and later weeks carry only what changed.

## Settings

`_data/fleet.yml` `feature_review:`; every key is optional.

| Key | Default | What it does |
| --- | --- | --- |
| `enabled` / `ai.enabled` | true / true | the pass / the agents |
| `weekday` | 6 | a scheduled run works once an ISO week, on or after this day (1 Monday … 7 Sunday) |
| `max_age_days` | 28 | a repo's critic review is redone after this even when nothing changed |
| `run_usd` / `monthly_usd` | 6 / 20 | the caps of one run's sessions / a scheduled run's month |
| `critic.class` / `usd` / `max_turns` / `max_repos` | fast / 0.3 / 2 / 12 | the critic; `max_critiques` 5, `max_suggestions` 3, `max_spec` 3 per repo |
| `librarian.class` / `usd` / `batch` / `max_batches` | fast / 0.3 / 20 / 3 | the librarian |
| `harmonizer.class` / `usd` | standard / 0.75 | the harmonizer |
| `dedupe_jaccard` / `expire_weeks` / `resolved_keep_weeks` | 0.6 / 6 / 4 | the ledger |
| `max_items` / `stale_planned_days` | 12 / 120 | the validator |
| `match.min_similarity` / `max_size` / `max_clusters` / `library_min_overlap` / `library_per_repo` | 0.34 / 14 / 25 / 3 / 6 | the matcher |
| `capabilities` | Markdown, YAML, HTTP, … (13) | `{capability: [library, …]}`; replaces the built-in map |
| `statuses` | active, maintenance, experiment, incubating | registry statuses that are read |
| `files` | the fleet layout | where the index, the PRD and the README are looked for |

## Safety

- The pass reads local git and files; it writes `_data/feature_review.yml` and `.fleet/feature-review/`. The console writes `_data/feature_decisions.yml` and, on apply, the fragments. Nothing here commits, pushes, opens or files anything on GitHub.
- The agents hold no tool, no MCP server and no credential beyond the model's; their input is the gathered text, fenced as data.
- A dismissal is permanent for that finding and anything saying the same; to see it again, edit or remove its entry in `_data/feature_decisions.yml` in a reviewed pull request.
