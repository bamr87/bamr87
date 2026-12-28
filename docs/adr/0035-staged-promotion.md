# ADR 0035 — Staged promotion: work lands on an integration branch, moves to a verification branch in batches a reviewer can read whole, and is released to the default branch by the maintainer's merge

- **Status**: proposed
- **Date**: 2026-12-11
- **Deciders**: proposed by Claude Code at the maintainer's request (2026-12-11: "review the branching philosophy and SDLC, and implement/improve/align it accordingly. maybe we need a devl branch is where everything merges into with version tags, a test branch were more indepth tests and checks are performed, and then periodically, if everything passes, and every approved, it is released to main")
- **Related**: constitution § 4 (who releases, who changes branch protection), § 12 (merge authority; item 9 is added by amendment `staged-promotion` in this pull request), § 13.6–13.7, § 17, § 19.7, § 21.2; [ADR 0015](0015-branch-model-and-fleet-ruleset.md) (the branch model this extends); [ADR 0012](0012-merge-readiness.md); amendment [0002](../amendments/0002-conflict-free-numbering.md); [docs/BRANCHING.md](../BRANCHING.md#stages); [docs/WORKFLOW-VERSIONING.md](../WORKFLOW-VERSIONING.md)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

[ADR 0015](0015-branch-model-and-fleet-ruleset.md) gave every repo one long-lived branch: short-lived branches land on `main` by pull request with a merge commit, and "there is no `develop` and no `release/*`". That model is sound for a repo with one writer at a time. Measured on the hub on 2026-12-11, it is carrying more than it was written for:

- **`main` is the integration branch, the release and the loops' data store at once.** In the 14 days to 2026-12-11 it took 142 pull-request merges (77 of them on 2026-12-07) and about 110 commits pushed by automation (45 `chore(data)`, 35 `chore(jev)`, 15 `chore(deep-dive)`, 14 `chore(submodule)`). Scheduled workflows, the published site and every fleet repo's reusable-workflow call read that same branch as it moves.
- **Nothing is reviewed as a whole.** Since amendment 0043 an agent merges any pull request that is not a constitution change, after a second read where § 12.8 asks for one. Each pull request is read alone. Nobody reads what 77 merges in a day add up to, and the maintainer's only view of a day is the commit log.
- **A release is whatever `main` happens to hold.** The hub's public interface (the reusable workflows and the checker) is versioned by hand-cut tags (`v1`, `v2`, `v2.1.0`; [WORKFLOW-VERSIONING.md](../WORKFLOW-VERSIONING.md), deviation UPS-REPO-21). Between cuts there is no named state, and no point at which someone says "this set is released".
- **Checks race the merges.** Of the last 200 push runs on `main` (2026-12-08 to 2026-12-11), 151 passed, 46 were cancelled by a later push and 2 failed: a quarter of the runs that should say whether `main` is healthy never finish.
- **The declared protection is not applied.** The hub has no active ruleset (one named `strict`, disabled), and its settings still allow squash and rebase merges. ADR 0015's P3 (the hub's own ruleset) covers that and is not changed here; turning the stages on applies it together with the two stage rulesets.

The maintainer asked for three things: an integration branch where merging is least restrictive and versions are tagged, a branch where deeper checks run and promotions are grouped, documented, referenced, reviewed and linted automatically, and a periodic release to `main` when everything passes and is approved.

Two facts about the hub shaped the answer:

- **A branch named `test` cannot exist.** Git stores a ref as a path, so `test` and `test/x` cannot both exist, `test/` is a declared work prefix (ADR 0015), and `refs/heads/test/prose-selfheal-hub-canary` is on the remote. The verification branch is therefore named `staging`, which is also the name § 21.2 gives the environment between dev and prod. The policy loader refuses a stage name that is the parent path of a declared prefix.
- **`main` must stay the default branch.** GitHub runs `schedule`, `workflow_dispatch`, issue and `pull_request_target` events from the default branch, and every loop the hub runs is one of those. So the release branch is the default branch, and the loops keep running released code.

### Prior art (§ 10.8)

| Pattern | What it gives | Why not as it is |
| --- | --- | --- |
| GitFlow (`develop`, `release/*`, `hotfix/*`) | An integration branch and a release branch | Release branches are cut and merged back by hand; two long-lived histories diverge. The merge down here is the one idea kept from it |
| GitLab flow (environment branches, upstream first) | `main` → `pre-production` → `production`, a change always enters at the top and flows one way | The closest fit: this decision is that flow with the hub's names, plus batching |
| bors / a `staging` batch branch | Tests the merged batch, not each pull request alone | Its batch is transient and unreviewed; here the batch is a pull request people and agents read |
| GitHub merge queue | Serialises merges and tests each on the tip | Not available to a personal account, which `bamr87` is |
| release-please with a prerelease branch | Versions and changelog from Conventional Commits | Adopted for other fleet repos; the hub's is a deviation until 2027-04-01 (UPS-REPO-21). The version rule below is the same convention, so a later move to release-please changes the tool, not the tags |
| Trunk with release tags only | The current model plus a tag | Names a state but adds no batch review, no soak and no place for deeper checks |

**Build or adopt:** the branch flow is adopted (GitLab flow, upstream first). The batch, its description and its guard are built, because the constraints are the hub's own: § 12's merge rules, the AI review's size cap, fragments numbered at merge, and loops that publish to the default branch.

## Decision

A repo **may** declare stage branches. A repo that declares none keeps ADR 0015's single trunk, which stays the fleet default. The hub declares them and ships them off.

### The chain

Declared in `_data/fleet.yml` `branches.stages`, read by `tools/branch_policy.py`:

| Branch | Role | Who merges into it | Tag when it moves | Soak |
| --- | --- | --- | --- | --- |
| `devl` | integrate | an agent, under § 12 | `vX.Y.Z-dev.N` | none |
| `staging` | verify | an agent, after the stage gate and the batch review | `vX.Y.Z-rc.N` | none |
| `main` | release | the maintainer (§ 4) | `vX.Y.Z` | 24 h on `staging` |

A two-stage chain (`devl`, then the default branch) is also valid. The release stage is always the default branch, and its `merges` is always `maintainer`; the loader refuses anything else.

### How a change moves

1. **Work targets `devl`.** A pull request from a work, session or agent branch is opened against `devl` and merged there under § 12.1–12.3 as today. The second read § 12.8 asks for may be given on the promotion that carries the change instead of on the pull request, which is what makes `devl` the least restrictive stage: nothing a scheduled loop, the site or another repo reads comes from `devl`.
2. **A promotion is a pull request.** `tools/promote.py open` cuts a branch `promote/<to>/<version>-<sha>` at a commit the stage above already holds and opens a pull request into the next stage. The head is frozen: later merges into `devl` do not change a batch under review. One promotion per stage is open at a time.
3. **The batch is one a reviewer can read whole.** It ends at `max_prs` (25) pull requests or `max_diff_bytes` (240,000, equal to `pr_ai_review.max_diff_bytes`), whichever comes first, so the AI review of § 19.7 reads all of it. One oversize pull request still goes alone, and says so.
4. **The description is generated.** It lists every pull request in the batch grouped by Conventional Commit type, the issues each closes and its `Governed by:` line, the records the batch carries (amendments, decisions, features, changelog and roadmap fragments), the paths where a second read is owed with the pull requests that touched them, the findings, and a checklist. A hidden marker names the cut and the pull requests, and the stage gate fails a description that is not for the batch its head carries.
5. **The stage gate** (`stage-gate.yml`) holds a promotion to: a head that is a cut of the stage above and nothing else, a clean merge with the target, the soak, and a batch in which everything was a pull request. `promote.py guard --online` adds that every check on the head has passed and that no hold label is on it.
6. **Into `staging`** an agent merges, after the gate and after a reader who wrote none of the batch has read it whole and recorded what it found. That read is the second read for everything in the batch § 12.8 names.
7. **Into `main`** the promotion is a release: titled `chore(release): vX.Y.Z`, labelled `needs-amr`, merged by the maintainer once it has been on `staging` for the soak. `promote.yml` then tags the release merge. The floating major (`v2`) stays the maintainer's to move, as [WORKFLOW-VERSIONING.md](../WORKFLOW-VERSIONING.md) says; the tool prints the command.

### What still goes straight to `main`

| Lane | What | Why |
| --- | --- | --- |
| records | A loop's own data and state: pull requests from a declared automation prefix or a workflow's own `branch:`, and the loops' pushes | The loops run from the default branch and publish to it; routing 110 data commits a fortnight through two promotions would bury the work |
| direction | A pull request that changes the constitution or an amendment record and, besides, only its changelog, feature and roadmap fragments and `AGENTS.md` (§ 26.2) | The review gate already gives its merge to the maintainer (§ 12.3), and a rule should be in force when it is ratified |
| hotfix | A fix carrying the `hotfix` label, which only the maintainer gives | A broken release cannot wait for a batch |

`tools/branch_policy.py lane` names the lane of any pull request and, for a wrong base, the one command that fixes it. It warns until `stages.enforce` is true. A fork's head branch name proves nothing, so a fork is judged by its paths and labels only.

### The merge down

Everything `main` holds is merged into `staging`, and `staging` into `devl`, with a merge commit carrying a `Promote-Sync:` trailer, daily and before each cut. The workflow pushes it and falls back to a pull request from `promote/sync/<branch>` when the push is refused or the merge conflicts; an agent session only opens the pull request. A stage is therefore never an ancestor of the one above it, which is why the gate asks for a clean merge and not for a fast-forward.

### Versions

The next version is counted from the last `vX.Y.Z` tag on `main` over every pull request since: a breaking change (`!`) that touches a declared `interface_paths` entry is a major, a `feat` or a breaking change elsewhere is a minor, anything else is a patch. `N` is the count of first-parent commits on the stage since that tag. A tag is created once and never moved.

### What does not change

- Ids are assigned on `main` (amendment 0002). A fragment keeps its slug through the stages and is numbered at the release that carries it; `jev-number.yml` is not changed.
- Merge commits only (§ 12.2), on every stage. Each stage gets its own ruleset by name (`dash protect <repo> --stage <branch>`); only the maintainer applies one (§ 4).
- The review gate (§ 12.3): a pull request that changes the constitution is gated on whichever branch it targets.
- The AI review: a promotion opened ready is reviewed by the existing `pr-ai-review.yml` loop. No new model call site is added, so nothing is added to `_data/agents.yml`.

### Phases

| Phase | What | Who | State |
| --- | --- | --- | --- |
| P0 | The policy (`branches.stages`, off), `tools/branch_policy.py` (`stages`, `lane`, `protect --stage`), `tools/promote.py`, `promote.yml` and `stage-gate.yml` (off behind `vars.PROMOTE_ENABLED`), `tools/dash promote`, the docs, constitution § 12.9 | this pull request | proposed |
| P1 | What must know about the chain before it is on, each listed by `tools/dash promote ready`: `tools/jev/ratify.py` credits a record to its own pull request, and judges who merged that one, never the release that carries it; the tools that open pull requests (`fleet-pulse.yml`'s doctor, the issue pipeline, the incident reflector) read their base from the policy (`tools/branch_policy.py base`), and so do `tools/focus.py` and the `jev generated guard` default; the PR queue and the decision index show a promotion as one row; Dependabot's `target-branch` | Claude Code | done with this record, except the PR queue's row (cosmetic, after the first promotion) and Dependabot's `target-branch` (P2, once `devl` exists) |
| P2 | Turn it on for the hub: create `devl` and `staging` from `main`, apply the three rulesets, set `stages.enabled` and `PROMOTE_ENABLED`, retarget the open work pull requests (30 on 2026-12-11) | the maintainer | not started |
| P3 | Offer it to the fleet: an `sdlc.yml` field and a UPS row for a repo that opts in; most repos should not | Claude Code, after a month of P2 | not started |
| P4 | Make `devl` cheaper and `staging` deeper: thin the checks a pull request into `devl` runs, and move the long suites (browser scenarios, container smoke, the link check) to the promotion. Then `stages.enforce`, and § 13.7's earned autonomy for an agent-merged release of a patch | Claude Code, on measured results | not started |

## Consequences

**Positive**

- `main` moves when a release is merged or a loop records something, not 77 times in a day. What the loops, the site and other repos read is a state someone released.
- Every change is read twice: alone on its way into `devl`, and as part of a batch on its way to `staging`. The maintainer's review is one release pull request with a generated description, not a commit log.
- Every state has a name. A pre-release tag on `devl` and `staging` can be pinned by a fleet repo that wants to try a change before it is released.
- The soak is a declared number, and so is the size of a batch.
- Off by default twice (the variable and `stages.enabled`), and reversible: with both off, the two workflows start nothing and every write is refused.

**Negative**

- A change takes longer to reach `main`: at least one promotion and the soak. A fix that cannot wait needs the maintainer's `hotfix` label.
- Three long-lived branches must be kept in step. The merge down is automatic, but a conflict in it is a pull request someone has to resolve.
- **The verify stage adds little test depth today.** The hub's pull-request checks already run every Python suite on every pull request, on any base. What `staging` adds now is the batch, its review, the checks run on the batch as one tree, and the soak. Deeper suites are P4.
- A number is assigned later than before: a feature merged into `devl` is cited by slug until its release.
- A pull request that mixes an amendment with its implementation targets `devl` and stays gated there: the maintainer's merge ratifies it, and it is numbered when the release reaches `main`. The handoff § 28 describes, a direction pull request first and the implementation after, avoids the wait.
- Secrets are readable by a workflow on any branch of the repo, as they are today. The stages do not change who can push a branch, so they add no exposure and remove none.
- P1's tools read the policy, so they behave as before until `branches.stages.enabled` is true. `promote ready` lists exactly what is missing.

## Alternatives considered

- **Name the verification branch `test`**, as the request said. Git cannot hold `test` beside `test/…`. It would need the `test/` work prefix retired and the existing branch deleted; if the maintainer prefers that, it is one line in `branches.stages.chain` and one in `branches.work`.
- **Make `devl` the default branch.** Work would target it with no retargeting, but every scheduled loop would then run unreleased code, which is the problem this decision starts from.
- **Two stages only (`devl`, `main`).** Supported by the policy. The hub declares three because the request asked for a separate branch for deeper checks, and because a batch needs somewhere to soak that is not still moving.
- **Send the loops' data through the stages too.** It would keep `main` strictly linear from `staging`, at the cost of delaying every snapshot the site shows by a day or more. Moving that state out of the promoted tree is the better fix and belongs to the root-normalization work.
- **Promote by fast-forward or rebase.** § 12.2 requires a merge commit, and the records lane means a stage is never an ancestor of the one above.
- **Keep one trunk and add only release tags.** It names a state but reviews nothing as a whole and gives deeper checks no home.
- **Let an agent merge a release when every check is green.** § 4 gives releases to the maintainer. § 13.7 is the route to change that for a class of release, on evidence, and is P4.

## Supersedes / Superseded by

- Supersedes: none. It extends [ADR 0015](0015-branch-model-and-fleet-ruleset.md): its sentence "there is no `develop` and no `release/*`" holds for every repo that declares no stages.
- Superseded by: none
