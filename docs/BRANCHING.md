# Branching

> The fleet's branch model in one place: `main` is the only long-lived branch unless a repo declares [stages](#stages), every other branch is short-lived and named for what made it, every change lands by pull request with a merge commit, and the default branch carries one ruleset that enforces exactly that.

| | |
| --- | --- |
| **Policy** | `_data/fleet.yml` `branches:` (the prefixes, the merge method, the protection's shape, and `stages:`, the stage chain) |
| **Tool** | [`tools/branch_policy.py`](../tools/branch_policy.py) (`classify`, `protect`, `check`, `stages`, `lane`), wrapped by [`tools/protect-branch.sh`](../tools/protect-branch.sh) and `tools/dash protect`; [`tools/promote.py`](../tools/promote.py), wrapped by `tools/dash promote` |
| **Standard** | [UPS-QA-35](specs/QUALITY.md) (names), [UPS-QA-36](specs/QUALITY.md) (the ruleset), [UPS-QA-24](specs/QUALITY.md) (the CI gate), [UPS-QA-34](specs/QUALITY.md) (submodules) |
| **Rules it serves** | [constitution § 12](constitution.md) (merge authority and the review gate; item 9, staged promotion), § 4 (who releases and who changes branch protection) |
| **Decision** | [ADR 0015](adr/0015-branch-model-and-fleet-ruleset.md) (the model), [ADR 0035](adr/0035-staged-promotion.md) (stages) |
| **Tests** | `python3 tools/test_branch_policy.py` (offline; `gh api` is a fake), `python3 tools/test_promote.py` (real git in a scratch repository; `gh` is a fake) |

## The model

1. **One trunk.** Every repo's default branch is `main`, and every submodule tracks it (read the branch from `.gitmodules` all the same: [SUBMODULES.md](SUBMODULES.md)). There is no `develop` and no `release/*`, except in a repo that declares [stages](#stages): there the default branch is still the release, and work reaches it through them. Versions come from tags that release-please cuts on `main` ([RELEASES.md](RELEASES.md)), and a reusable workflow is referenced at a tag or a SHA, never `@main` (UPS-WORK-10), so a push to `main` cannot break a caller.
2. **Short-lived branches, named for what made them.** The prefix says whose branch it is, and tools read it (the next section).
3. **Nothing is pushed to `main`.** Every change arrives by pull request. The two sanctioned exceptions both go through [`publish-data`](../.github/actions/utilities/publish-data/action.yml), which pushes when protection allows and otherwise opens a pull request: the data snapshots the loops publish, and the daily submodule pointer bumps (each SHA was reviewed in its own repo).
4. **A merge commit, never a squash or a rebase** (constitution § 12.2). The history keeps the commits a reviewer saw. A branch that falls behind has its base merged in, never rebased: the PR queue's `update-branch` and JEV's conflict tiers both do that ([JEV.md](JEV.md)). A merge-commit flow does not need an up-to-date head, so the ruleset does not require one.
5. **Conflicts are prevented, not resolved.** A pull request never picks the next number: it writes a fragment (`HUB-NEW`, `FF-NEW`, `number: NEW`) and `jev-number.yml` assigns the id on `main` (amendment 0002). The fully generated `CATALOG.md` and `docs/README.md` are regenerated on `main` only, and CI fails a pull request that edits them (amendment 0004).
6. **Who merges.** An agent merges only a pull request that is mergeable and not held by the review gate (§ 12.1–12.2). A gated pull request (the constitution, an amendment, anything labelled `needs-amr`, `agent:hold` or `blocked`, or a change another rule reserves) is the maintainer's, and merging an amendment ratifies it (§ 12.3–12.5). Standards, ADRs, secrets, budgets, settings, security, deploys, non-trivial conflict resolutions and destructive changes need a second read, recorded on the pull request, before an agent merges them (§ 12.8).
7. **Local work is never lost.** Commits that exist only on the Mac are mirrored to `wip/mac/<branch>` on their repo's own remote by the weekly close-out, after a secret scan and the maintainer's `confirm --apply` ([WEEKLY.md](WEEKLY.md)).

## Branch names

`python3 tools/branch_policy.py classify <name>` says which kind a name is. The longest declared prefix wins, so `chore/jev-ratify` is automation although `chore/` is a work prefix.

| Kind | Prefixes | Who opens it | What follows from it |
| --- | --- | --- | --- |
| **work** | a Conventional Commit type, `feat/ fix/ docs/ style/ refactor/ perf/ test/ build/ ci/ chore/`, or `feature/` | a person, or an agent at a person's request | reviewed and ratified like any change; the hub's fan-outs reuse stable work branches (`chore/standardize-baseline`, `ci/pr-review`, …) named in their own code |
| **session** | `claude/` | a Claude Code cloud session, whose platform names the branch | a person directed it, so it is work: its merge ratifies what it carries |
| **automation** | `agent/issue-`, `ai-evolution/`, `chore/jev-`, `wip/mac/`, `wtd/`, `dependabot/`, `release-please--`, `promote/` | a loop, which creates, reuses and deletes the branch | a person does not push to it; jev ratify does not count a merge from `wtd/`, `dependabot/` or a workflow's own `branch:` as a ratification ([JEV.md](JEV.md#ratification-records)) |

A declared stage branch is kind `stage`. A name that matches nothing is `unknown`. The hub's drift check (s) warns on a pull request whose head is unknown, and `test_branch_policy.py` fails when a branch name the hub's own tools create is not declared. To add a loop, declare its prefix in `_data/fleet.yml` `branches.automation` with its owner, in the same pull request as the loop.

## Stages

A repo may declare stage branches in `branches.stages`. Work then lands on an integration branch, moves to a verification branch in batches, and is released to the default branch by the maintainer's merge (constitution § 12.9, [ADR 0035](adr/0035-staged-promotion.md)). A repo that declares none keeps one trunk, and nothing in this section applies to it.

**The hub declares stages and they are off.** `stages.enabled: false` means every tool below only plans, and the two workflows start nothing until `vars.PROMOTE_ENABLED` is `true`. [Turning it on](#turning-it-on) is the maintainer's.

| Branch | Role | Who merges into it | Tag when it moves | Soak |
| --- | --- | --- | --- | --- |
| `devl` | integrate: every work pull request targets it | an agent, under § 12 | `vX.Y.Z-dev.N` | none |
| `staging` | verify: takes promotions from `devl` | an agent, after the stage gate and the batch review | `vX.Y.Z-rc.N` | none |
| `main` | release: takes promotions from `staging`; still the default branch | the maintainer (§ 4) | `vX.Y.Z` | 24 h on `staging` |

`main` stays the default branch because GitHub runs scheduled, dispatched and issue-triggered workflows from it, so the loops keep running released code. The verification branch is `staging` and not `test`: git cannot hold a branch `test` beside the `test/…` work branches, and the policy refuses a stage name that clashes with a declared prefix.

### Which base a pull request targets

`python3 tools/branch_policy.py lane --head <branch> --base <branch>` names the lane and, for a wrong base, the command that fixes it. `stage-gate.yml` runs it on every pull request into a stage branch with the changed paths and labels. It warns until `stages.enforce` is true.

| Lane | Head | Base | Notes |
| --- | --- | --- | --- |
| work | a work, session or agent branch | `devl` | everything not listed below |
| promotion | `promote/staging/<version>-<sha>` | `staging` | a cut of `devl`; opened by `tools/dash promote open` |
| release | `promote/main/<version>-<sha>` | `main` | a cut of `staging`; carries `needs-amr` |
| sync | `promote/sync/<branch>` | that stage branch | the merge down, when it could not be pushed |
| records | a declared automation prefix, or a workflow's own `branch:` | `main` | a loop's data and state, as before |
| direction | any | `main` | only when it changes the constitution or an amendment record (so it is gated, § 12.3) and nothing else but its changelog, feature and roadmap fragments and `AGENTS.md` (§ 26.2) |
| hotfix | any | `main` | only with the `hotfix` label, which the maintainer gives |

A fork can name its branch anything, so a fork's pull request is judged by its paths and labels only.

### A promotion

```bash
tools/dash promote --fetch status
```

```bash
tools/dash promote plan --to staging --online
```

```bash
tools/dash promote open --to staging --apply
```

1. **The batch** is what the stage above holds and the target lacks, oldest first, ending at 25 pull requests or 240,000 bytes of diff (`promotion.max_prs`, `promotion.max_diff_bytes`, the second equal to the AI review's own cap so the review reads all of it). `--cut <commit>` ends it somewhere else. Into `main`, only what has been on `staging` for the soak is cut.
2. **The head is frozen.** `open` pushes `promote/<to>/<version>-<sha>` at the cut and opens one pull request. Later merges into the stage above wait for the next batch, and one promotion per stage is open at a time.
3. **The description is generated**: every pull request grouped by Conventional Commit type with the issues it closes and its `Governed by:` line, the amendments, decisions, features and fragments the batch carries, the paths where a second read is owed (`second_read_paths`) with the pull requests that touched them, the findings, and a checklist. A marker in it names the cut; `promote check-body` fails a description that is for another batch.
4. **Findings.** A commit pushed straight to a stage branch and a cut that conflicts with the target are errors, and `open` refuses. A title that is not a Conventional Commit, a missing `Governed by:` and an oversize batch are warnings.
5. **The gate.** `stage-gate.yml` holds the head to a cut of the stage above and nothing else, a clean merge, the soak, and a documented batch. `tools/dash promote guard --to <branch> --head <ref> --pr <n> --online` adds every check on the head and the hold labels (`agent:hold`, `blocked`, `needs-amr`), and answers 0 go, 3 not yet or 4 refuse.
6. **Who merges.** Into `staging`: an agent, once the guard says go and a reader who wrote none of the batch has read it whole and recorded what it found. That read is the second read (§ 12.8) for everything in the batch, which is why a pull request into `devl` does not wait for its own. Into `main`: the maintainer, and that merge is the release.

The tool never merges, never force-pushes, never moves a tag and never touches a ruleset.

### The merge down

Loop records, direction-setting changes and hotfixes land on `main` directly, so each later stage is merged down into the one before it (`main` into `staging`, `staging` into `devl`) daily and before each cut. `promote.yml` pushes the merge commit and falls back to a pull request from `promote/sync/<branch>` when the push is refused or the merge conflicts. From an agent session, `tools/dash promote sync --apply` only opens the pull request. A conflict in it is resolved like any other (§ 12.7).

### Versions and tags

`tools/dash promote version` prints the next release and each stage's tag. The bump is counted from the last `vX.Y.Z` tag on `main` over every pull request since: a breaking change (`!`) that touches an `interface_paths` entry is a major, a `feat` or a breaking change elsewhere is a minor, anything else is a patch. `promote.yml` tags a stage when it moves; a merge down is not tagged, and a tag is never moved. The floating major (`v2`) is still the maintainer's to move ([WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md)): the release tag step prints the command.

Ids are still assigned on `main` (amendment 0002). A fragment keeps its slug through the stages and gets its number at the release that carries it.

### Turning it on

`tools/dash promote ready` lists what is in place and what is not. Everything in this list is the maintainer's, in this order:

1. Finish what `ready` lists as missing in the tools ([ADR 0035](adr/0035-staged-promotion.md) P1). One item waits for step 2: Dependabot's `target-branch` is merged only after `devl` exists, because Dependabot cannot open a pull request against a branch that is not there.
2. Create the branches from `main`: `git push origin origin/main:refs/heads/staging origin/main:refs/heads/devl`.
3. Plan, then apply, each ruleset: `tools/dash protect bamr87/bamr87 --stage devl --checks '<names>'`, the same for `--stage staging`, and the default branch's without `--stage`. Each needs `--apply` from the maintainer's terminal.
4. Merge a pull request that sets `branches.stages.enabled: true`.
5. Set the switch: `gh variable set PROMOTE_ENABLED -R bamr87/bamr87 --body true`, and record the flip in `_data/fleet.yml` `switches.loops`.
6. Retarget the open work pull requests: `gh pr edit <n> --base devl`.

To turn it off, unset the variable and set `enabled: false`: the workflows start nothing and every write is refused. The branches and tags can stay.

## The fleet ruleset

`tools/dash protect <repo>` plans one ruleset, `fleet-default-branch`, on the repo's default branch; with `--stage <branch>` it plans that stage branch's own ruleset (the name the policy gives it, the same rules), and refuses while the branch does not exist. It is a dry run unless `--apply` is given, and only the maintainer applies it: an agent never changes branch protection (constitution § 4), but may plan it and audit it.

| Rule | Setting | Why |
| --- | --- | --- |
| Target | `~DEFAULT_BRANCH` | follows a rename of the default branch |
| Pull request | required; **merge commit the only allowed method** | § 12.2, enforced by GitHub rather than by each agent's prompt |
| Approvals | 0 (`--approvals N` where the repo's own constitution asks for review) | the review gate is the `needs-amr` label (§ 12.3–12.4). Agents open pull requests with the maintainer's token, so the maintainer is the author, and GitHub never lets an author approve their own pull request: a required approval is one nobody can give |
| Required checks | named with `--checks`, as the check run reports (a reusable-workflow caller job `ci` reports as `ci / ci`) | UPS-QA-24. A name that has not reported on the default branch is refused, because a required check that never reports holds every pull request; `--allow-unseen` admits one that runs only on pull requests |
| Up to date before merge | off (`--strict` turns it on) | a merge commit does not need it, and with dozens of open agent pull requests it would re-run CI on all of them after every merge |
| Force push, deletion | blocked | the trunk's history is the record |
| Linear history | **never** | it forbids the merge commit § 12.2 requires; the policy refuses to load if asked for it |
| Bypass | repository admins (`--enforce-admins` removes it) | parity with the classic protection's default, so `publish-data`'s sanctioned push under `FLEET_TOKEN` still lands |

The ruleset is created or updated by name, so other rulesets and settings a person made are left alone. A re-run without `--checks` or `--approvals` keeps the live ruleset's values, so a plan changes only what the policy or the flags change.

```bash
tools/dash protect bamr87/zer0-mistakes --checks 'ci / ci'
```

```bash
tools/dash protect bamr87/zer0-mistakes --checks 'ci / ci' --apply
```

```bash
tools/dash protect --all --check
```

`--apply` writes only after the maintainer confirms. Run from a terminal, it prints the plan and then asks for the repo's `owner/name`; anything else writes nothing. If any of `CI`, `GITHUB_ACTIONS` or `CLAUDECODE` is set, or stdin is not a terminal, there is no prompt: the plan is printed, nothing is written and the exit code is 3, the hub's "needs confirmation" code. `--i-am-the-maintainer <owner/name>` confirms without the prompt. It must name the target repo; a mismatch is also exit 3 with no writes. So an agent or a CI job that reaches `protect --apply`, by any of `tools/dash protect`, `tools/protect-branch.sh` or `tools/branch_policy.py`, gets a plan, never a write (constitution § 4, bamr87/bamr87#981). A plan without `--apply`, and `--check`, are unaffected. With `--all --apply`, each repo asks in turn.

`--check` is read-only and exits 1 on an error finding. It reads what GitHub enforces on the branch from every source (`GET repos/{repo}/rules/branches/{branch}`) and the classic protection beside it, and reports: a linear-history rule from any source, a ruleset that allows only squash or rebase, the repo setting that turns merge commits off, a required approval, a required check that has not reported on the default branch, a missing fleet ruleset, and no required check at all.

### Moving off the old protection

Until 2026-11, `tools/protect-branch.sh` PUT classic branch protection: linear history, one required approval, the checks up to date, and `CI / ci` as the required check. Each of those blocks the fleet's own flow: linear history forbids § 12.2's merge commit, the approval cannot be given on an agent's pull request, and `CI / ci` is the checks page's label (`<workflow> / <job>`) rather than the check run's name (`ci / ci`), so it never reports. A repo that still carries it shows those findings under `--check`. `--apply --drop-classic` writes the ruleset first and then deletes the classic protection, so the branch is never left unprotected.

### Limits

- **Private repos** need GitHub Pro (or a paid organisation plan) for rulesets and for classic protection alike. The tool says so when it cannot read the rulesets.
- **Stages add little test depth yet.** The hub's pull-request checks already run every Python suite on every pull request, on any base branch. What the verify stage adds today is the batch, its review, the checks on the batch as one tree, and the soak; the longer suites move there in ADR 0035's P4.
- **The hub itself** is not in `dash protect --all`, which walks the active submodules. The hub's loops publish straight to `main` through `publish-data` (`jev-number.yml` with `FLEET_TOKEN`, falling back to `GITHUB_TOKEN`, which an admin bypass does not cover), so each publisher is checked against the bypass before the hub gets the ruleset: ADR 0015's later phase.
- **Merge-method wording in the kits.** The community kit's Definition of Done still says the pull request title is the squash subject. (`CONTRIBUTING.md` and the sdlc kit's `AGENTS.md` template were corrected on 2026-12-24; `tools/fanout.sh --kit lint` corrects the copies already in the repos.) Changing the Definition of Done is a fleet rollout (a `fleet-dod` v2 that every repo's conformance check compares, and the inherited copy in `bamr87/.github`), so it is ADR 0015's second phase rather than part of the first.
