# ADR 0030 — The feature review: one weekly pass over every repo's features, a validator and three capped agents that critique, suggest, find libraries and harmonize, and one console page where the maintainer decides the week's findings in bulk

- **Status**: proposed
- **Date**: 2026-12-12
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-12: "design/build a feature focused harness and agent fleet that reviews repos, validates features, critiques existing features, suggests new features, identifies existing libraries that cover features, updates the PRD/specs/feature list, and documents everything … cheap, fast, and on a routine cadence … a summary each week of all the feature findings in the console to approve, modify, hold, or dismiss in mass"); the maintainer accepts or rejects it in this PR's review
- **Related**: [docs/FEATURE-REVIEW.md](../FEATURE-REVIEW.md) (the operator doc), [ADR 0009](0009-agentic-efficacy-model.md) (every agent registered and measured), [ADR 0019](0019-ai-providers-switchable-without-regression.md) (agents name a model class, not a model), [docs/VERIFICATION.md](../VERIFICATION.md) (the feature index, `features/v1`), [docs/STARGAZER.md](../STARGAZER.md) (the open-source radar this reads), [docs/UPLIFT.md](../UPLIFT.md), [docs/SCOUT.md](../SCOUT.md), [docs/PM.md](../PM.md), [docs/WEEKLY.md](../WEEKLY.md); constitution § 2, § 10.5, § 10.9, § 11.8, § 13, § 26, § 29

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

### What exists

The fleet already writes down what each repository does. 41 of the 42 checked-out repositories carry a feature index (`features/features.yml`, schema `features/v1`), about 700 features in all, and 38 carry a `PRD.md` whose requirements (`FRn`, `NFRn`) the features trace to with `prd:`. `tools/governance_lint.py` keeps the PRD's feature catalog block in step with the index, `tools/features_index.py` grades each feature's proof from files on disk, and the open-source radar (`_data/stars.json`, `_data/stars_ai.json`) already matches starred and discovered repositories to each fleet project with a verdict (adopt, borrow, watch, skip).

What nobody does is read those records against each other, on a schedule:

- **Validate.** A feature says `shipped` and names a file that is not there; a PRD requirement no feature serves; a feature that cites `FR9` in a PRD that stops at `FR6`; a catalog block that no longer lists the index. `governance_lint` finds some of this one repository at a time, when someone runs it.
- **Critique.** Nobody asks whether a feature is worth keeping, whether its description is true, or whether two features in one repo are one.
- **Suggest.** The repo scout files issues from a sample of two repos a day; it reads code, not the feature index and the PRD's goals, and it never compares a repo with its siblings.
- **Libraries.** The radar knows which libraries resemble each project. Nothing asks, feature by feature, whether one of them already does the job the repo built by hand.
- **Harmonize and consolidate.** Three repos render Markdown with three libraries; two repos built the same capability twice. Uplift finds a file one repo improved; it does not see a capability several repos duplicate under different files.
- **Decide.** Every loop that proposes lands its output in a different place (issues, PRs, a report), one at a time. There is no weekly list a person can rule on in one sitting.

### Constraints

- **Cheap.** Most of this is comparison, not judgment: it should cost nothing. The model is asked only what a comparison cannot answer, about what changed, on the smallest model that answers it, inside the loops budget (`budget.loops.monthly_usd`).
- **Fast.** The whole fleet in seconds for the $0 part; a handful of short sessions for the rest.
- **Local first** (constitution § 10.9). The checkouts, the console and the maintainer are on the Mac; a CI agent step is the fallback, not the default.
- **Propose, never act.** The harness writes nothing outside its own files without the maintainer's decision, and nothing to GitHub at all. Approved work enters the backlog the fleet already executes (the roadmap, the hub's feature fragments), where Claude Code implements it (§ 26) and the maintainer merges it (§ 12).
- **No sequential id in a pull request** (§ 2). Anything the harness adds to a numbered series is a fragment (`FF-NEW`, `HUB-NEW`) numbered at merge.
- **Third-party and repository text is data** (§ 13). Feature descriptions, READMEs and library descriptions reach a model only inside a fenced block the prompt calls data, and the model holds no tool.

### If nothing is decided

The indexes drift from the code a little more each week, duplicated capabilities multiply as the fleet grows, and the radar's knowledge of existing libraries stays unused at the moment a repo decides to build something.

## Decision

### 1. One weekly pass, five roles, one ledger

`tools/feature_review/` (`tools/dash features review`) runs one pass over the hub and every registry repository with a checkout. It reads each repository at the tip of its declared branch as of the last fetch (`origin/<branch>`, the same rule as uplift), never the working tree, so a session's uncommitted edits never become findings. The pass has five roles. Two are code and cost nothing; three are agents.

| Role | Kind | What it does | Model | Cost |
| --- | --- | --- | --- | --- |
| **Validator** | deterministic | Checks every claim in each index and PRD against the repository's files and against each other: dangling paths, status contradictions, untraced or unknown requirements, requirements no feature serves, shipped features with no proof, stale plans, a catalog block out of step, a repository with no index or PRD. One finding per repository and rule, listing every item, so a rule that fires forty times is one decision | none | $0 |
| **Matcher** | deterministic | Clusters features across repositories by text similarity (tf-idf cosine over title, description and tags), maps each repository's declared dependencies onto capabilities (`feature_review.capabilities`: which libraries do Markdown, HTTP, YAML, testing, …) to find where the fleet uses several libraries for one job, and lines up each feature with the radar's starred and discovered repositories for the same project | none | $0 |
| **Critic** | agent, per repository | Reads one repository's features, requirements, README summary, the validator's findings for it and its nearest features elsewhere in the fleet, and returns critiques of existing features (with an exact field edit where one fits), new features grounded in the PRD's goals and the siblings' features, and requirement changes | class `fast` | capped |
| **Librarian** | agent, batched | Judges each feature–library pair the matcher lined up: does the library cover the feature fully, partly or not, and should the repository adopt it, borrow from it or skip it | class `fast` | capped |
| **Harmonizer** | agent, fleet-wide | Reads the matcher's cross-repository clusters and the capability table and proposes, per cluster, to consolidate (one owner, the rest adopt it), harmonize (one library or kit for one job), share a kit, or leave it | class `standard` | capped |

Every agent session is one `claude -p` through `dash-gen ai-run`, exactly as the radar's AI pass runs ([docs/STARGAZER.md](../STARGAZER.md#the-ai-pass-reviews-and-themes)): the prompt on stdin, an empty working directory, no MCP server, every tool denied, a dollar cap, the usage-limit skip, and a row in the AI ledger. The answer is held to a schema; anything naming a repository, feature or library it was not given is dropped, every string is cleaned and clipped, and a proposal carrying a credential-shaped string is withheld. Agents name a model class (`ai_models.classes`), never a model (ADR 0019).

**Only what changed is sent.** Each repository has a fingerprint (its index, PRD, README and dependency manifests). The critic sees a repository only when its fingerprint changed since its last review, or the review is older than `feature_review.max_age_days`, at most `feature_review.critic.max_repos` a week, oldest first. The librarian sees only pairs it has not judged. The harmonizer runs when the clusters changed. A quiet week costs nothing.

### 2. Findings, keys and a ledger that remembers

Every finding has a kind (`validate`, `critique`, `suggest`, `library`, `harmonize`, `spec`), a repository, the features, requirements and libraries it is about, a title, the evidence, a proposal, a priority and an effort, and the role that raised it. Its key is stable: a deterministic finding's key comes from its rule and subject; an agent's from its kind, repository and normalised title, and a new agent finding that says what an earlier one said (word-overlap Jaccard at `feature_review.dedupe_jaccard`, 0.6) takes the earlier key. So a finding is raised once, however many weeks the agent repeats it.

The pass writes `_data/feature_review.yml` (`feature-review/v1`, public site data): the open findings with their first and last week, the findings resolved since (a validator rule that stopped firing resolves itself), the run history with what each role cost, and the week's summary. It is the only file the pass writes in the tree. Its working files (prompts, raw answers, the report) go to `.fleet/feature-review/<week>/`, which git ignores.

### 3. The maintainer decides the week in bulk, on one page

The console's **Fleet → Feature review** page (`/features/review`) is the week's summary: what is new, what was held, what waits to be applied, by kind, by repository and by role, with the cost. Rows are selected one by one, by group or by filter, and one action applies to all of them:

| Action | What it records | What happens next |
| --- | --- | --- |
| **Approve** | the finding is accepted as written | applied (below) |
| **Modify** | accepted with edits: title, proposal, priority, effort, the target repository, a note; bulk-modify sets priority, target or a note on every selected row | applied with the edits |
| **Hold** | not now | the finding comes back next week under _Held_, with the week it was held |
| **Dismiss** | not wanted, with a reason | the key and any finding that says the same thing again are suppressed for good; the dismissal counts against the role that raised it |

Decisions are written to `_data/feature_decisions.yml` (`feature-decisions/v1`) in the working tree, by the console behind its token (the same posture as the editorial plan's approve and reject) or by `tools/dash features review decide`. The pass never writes that file and the console never writes the findings, so a scheduled pass and a person deciding cannot overwrite each other. The published site shows the same page, read-only.

### 4. Approval enters the backlog the fleet already runs

`tools/dash features review apply` (and the page's **Apply approved**, which shows the files first) turns every approved or modified decision not yet applied into the record that already drives work:

- a **roadmap fragment** `_data/roadmap.d/<title-slug>-<six hex digits of the key>.yml` (`id: FF-NEW`, status `approved`, `source: feature-review:<key>`, the problem, proposal and acceptance criteria, with an exact field edit or requirement text where the finding carries one) for every kind, targeting the finding's repository; the PM review, the Work board, the backlog fan-out and the issue pipeline take it from there, and Claude Code executes it (§ 26);
- for a new feature in the hub itself, a **feature fragment** `docs/features/features.d/` under the same name (`id: HUB-NEW`, status `planned`, its requirement under `prd_new:`), so the hub's index and PRD gain both at merge (amendment 0002).

`apply` writes the working tree and marks the decisions applied; it never commits, pushes or opens anything. The maintainer commits the week (one PR, which the weekly routine's `confirm` can carry), and the merge numbers what it holds.

### 5. Cadence, switch, budget and measurement

- **Cadence.** One LaunchAgent, `com.bamr87.feature-review` (`tools/install-feature-review.sh`), runs `tools/dash features review run --scheduled` daily at 08:47 local; the run does its work once an ISO week, on or after `feature_review.weekday` (Saturday by default, before the weekly routine's Saturday and Sunday stages read the week), so a Mac asleep on Saturday catches up on Sunday. Installing it is the maintainer's deploy step (§ 10.5).
- **Switch.** `feature_review.enabled` (the pass) and `feature_review.ai.enabled` (the agents only: off, the pass is the $0 validator and matcher), and `hub/feature-review` in `switches:`. A run started by hand bypasses the weekday, not the switch.
- **Budget.** Each role has a per-session cap; a run plans its sessions and drops the lowest-priority ones until the sum of their caps fits `feature_review.run_usd`; a scheduled run also stops when the month's recorded spend plus the run's caps would pass `feature_review.monthly_usd`, which sits inside `budget.loops.monthly_usd`. Every dollar is API-equivalent (estimate).
- **Measurement** (§ 29, ADR 0009). The harness is registered as `local:feature-review` in `harness.agents`. Its acceptance is read from the decisions: per role, approved and modified per dollar, and the dismissed share as its false-signal rate. The summary carries both, so a role whose findings are mostly dismissed shows it within a few weeks.

### 6. Documentation

The pass documents what it found, not only the maintainer: `_data/feature_review.yml` is public site data (the published `/features/review` renders it), `.fleet/feature-review/<week>/report.md` is the week's report in Markdown, and the docs are [docs/FEATURE-REVIEW.md](../FEATURE-REVIEW.md) and the package README. The README submodule's context engine already collects these docs with the rest of the hub's Markdown; its own pull request adds the other half, every repo's feature index as a catalog its MCP server searches (`find_features`), so the fleet knowledge base can answer "which repositories already do X". The week's findings themselves are read through the hub (the page, the CLI, the committed ledger); an MCP read of the ledger is a follow-up.

## Consequences

**Positive**

- Every repository's features and requirements are read against its code and against its siblings every week, for $0 when nothing changed and a few dollars (API-equivalent, estimate) when much did.
- One page, one sitting: the maintainer rules on the week's findings in groups, and a dismissal is remembered.
- Approval feeds the existing backlog and executors; no new write path to GitHub, no new executor.
- Duplicated capabilities and diverging libraries become visible as data (`capabilities`), which is what consolidation needs before anyone merges repositories.
- Each role's usefulness is measured from the maintainer's own decisions.

**Negative**

- Findings are only as good as the indexes. A repository whose `features.yml` is thin gets thin findings; the validator says so (one finding per repository with no index or no PRD) rather than guessing.
- Text similarity misses features described in different words and pairs some that only share vocabulary; the harmonizer is told to leave a cluster when it is not one, and a dismissal suppresses it.
- Two more files in `_data/` and one more LaunchAgent.
- A modified roadmap fragment is still text an executor must interpret; an exact field edit is carried where the finding has one, but the edit is applied by the executor, not by this harness.

## Alternatives considered

- **Extend the repo scout.** It reads code in a sandbox per repository and files issues one at a time. It never compares repositories, costs a Sonnet session with tools per repo, and its output is decided issue by issue. The feature review reads indexes and costs a fraction; the two stay separate lanes (the critic is told not to propose what an open issue already covers, and the scout's issues are in the roadmap's lane only once approved there).
- **A GitHub Actions workflow.** It would need every submodule checked out and a credential in CI, and its findings would land in a commit that races the maintainer's decisions. Local first (§ 10.9) with a committed snapshot gives the same published page; a CI fallback can be added later on the same engine.
- **One session per repository with tools** (read the code, not the index). Far more expensive and slower; the index is the contract the fleet already maintains, and the validator checks it against the files at $0.
- **Write the approved edits straight into each repository.** That is a fleet-wide write from a review tool, past the executor and the review gate; the roadmap fragment keeps execution with Claude Code and the merge with the maintainer.
- **Decide on GitHub (an issue per finding).** It spreads the week over dozens of threads and makes a dismissal a closed issue; the bulk page was the request.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
