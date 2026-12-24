<!-- kit: governance v0.1.0 -->

# NEW — Staged promotion: stage branches, the promotion, and a release only the maintainer merges

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-11
- **Proposed by:** Claude Code (agent), at Amr's request on 2026-12-11
- **Ratified by:**
- **Affects:** constitution § 4 (what an agent may not push to), § 12.1 (condition 5) and § 12.9 (new); `AGENTS.md` (the "Never" line and the loop table); requirement `FR-NEW:staged-promotion`; feature `HUB-NEW:staged-promotion`
- **Supersedes:** none (extends § 12 as amended by `merge-gate-constitution-only`)
- **Related:** [ADR 0035](../../adr/0035-staged-promotion.md), [ADR 0015](../../adr/0015-branch-model-and-fleet-ruleset.md), [docs/BRANCHING.md](../../BRANCHING.md#stages), [docs/WORKFLOW-VERSIONING.md](../../WORKFLOW-VERSIONING.md)

## Context

On 2026-12-11 Amr asked for a review of the branching philosophy and the SDLC, and wrote: "maybe we need a devl branch is where everything merges into with version tags, a test branch were more indepth tests and checks are performed, and then periodically, if everything passes, and every approved, it is released to main. merging PRs into devl should be the least restrictive. PRs to tests should be grouped, documented, referenced, reviewed, linted, etc. automatically using AI providoers and workflows."

The review found the hub's `main` doing three jobs at once. In the 14 days to 2026-12-11 it took 142 pull-request merges (77 in one day) and about 110 commits pushed by automation, while every scheduled loop, the published site and every fleet repo's reusable-workflow call read it. Each pull request is read alone; nothing is read as a batch, and a release is whatever `main` holds when a tag is cut by hand. [ADR 0035](../../adr/0035-staged-promotion.md) has the measurements, the prior art and the design.

The constitution has no words for a branch that is long-lived and is not the default branch. § 4 forbids an agent to push to "the default branch" only. § 12 lets an agent merge any mergeable pull request that is not gated, into any base, so a release into `main` would be an agent's to merge. § 12.8 asks for the second read on each pull request, which is the opposite of "least restrictive" for an integration branch. So stages need a rule before they can be turned on.

Nothing in this amendment turns them on. The hub's policy declares the chain with `enabled: false`; putting it in force is a later step that only the maintainer takes.

## Amendment

In the § 4 table, in what an AI agent may not do, "push to the default branch" becomes:

> push to the default branch or to a stage branch (§ 12.9)

§ 12.1 condition 5 becomes:

> 5. the second read (item 8) is done wherever item 8 asks for one, or is owed to the promotion where item 9 allows that.

§ 12 gains item 9:

> 9. **Staged promotion** — a repo may declare stage branches in its branch policy (in the hub, `_data/fleet.yml` `branches.stages`): an integration branch, optionally a verification branch, and the default branch, which is the release. A repo that declares none keeps one trunk, and this item does not apply to it. Only the maintainer puts stages in force or takes them out, and creates, deletes or protects a stage branch (§ 4). Where they are in force: _(amendment `staged-promotion`, numbered at merge)_
>    1. **Work lands on the integration branch.** Every pull request targets it unless sub-item 5 gives it a lane to the default branch. Items 1 to 3 apply there unchanged, so a pull request that changes this constitution is gated on whichever branch it targets. The second read of item 8 is still owed, but it may be given on the promotion that carries the change instead of on the pull request itself.
>    2. **A promotion** is a pull request whose head is a commit the stage before it already holds, and nothing else. It is merged with a merge commit. Its description names every pull request it carries, the records among them, and the paths where item 8 asks for a second read.
>    3. **Into the verification branch**, an agent may merge a promotion under items 1 and 2 once the repo's stage gate has passed and a reader as item 8 defines one, who wrote none of what it carries, has read the whole batch at the commit to be merged and recorded on the promotion what it read and found. That read is the second read for everything in the batch; an open finding blocks the merge.
>    4. **Into the default branch**, a promotion is a release. It is gated (item 3) and only the maintainer merges it (§ 4), after it has been on the stage before it for the soak the policy declares. Where there is no verification branch, the read of sub-item 3 is done on the release.
>    5. **Three lanes still reach the default branch directly:** a loop's own records and state, from a branch the policy declares for automation; a direction-setting pull request (§ 26.2), which changes this constitution or an amendment record and nothing but what § 26.2 lets it carry; and a fix that carries the `hotfix` label, which only the maintainer gives. Items 1 to 8 apply to each as before.
>    6. **The merge down** — what the default branch holds is merged into the verification branch, and that into the integration branch, with a merge commit, before the next cut. The promotion loop may push that merge commit; nothing else is pushed to an integration or verification branch, and an agent session never pushes to one. A conflict in it is resolved under item 7.
>    7. **Numbers** — ids are still assigned on the default branch (§ 8.1). A record that travels with work keeps its slug through the stages and gets its number when the release that carries it is merged; the ratification, acceptance or completion the maintainer's merges decided (§ 8.3) is recorded then.

## Consequences

- A repo with no stages declared is not affected. That is every fleet repo today; the hub declares stages and they are off.
- With stages in force, an agent's merge into the integration branch needs green checks, no conflict and no hold label, and no second read of its own. The second read moves to the promotion, where one reader reads the batch whole. A change that § 12.8 names therefore cannot reach the default branch unread, but it can sit on the integration branch unread until its batch is cut.
- A release is the maintainer's merge. Amr merges one release pull request with a generated description instead of reading a day's commit log; the size of a batch and the soak are numbers in the policy.
- Amendment pull requests are unchanged: a direction-setting pull request still targets the default branch and is ratified by Amr's merge. One that also carries its implementation targets the integration branch, stays gated there, and is numbered at the release.
- Rules elsewhere that give a merge to Amr still hold on every branch (§ 13.3, § 13.9, § 27, § 29.7, § 29.8, § 35.6, and the ratification guard of § 12.3).
- The tools that must know the chain do, and follow the policy's switch ([ADR 0035](../../adr/0035-staged-promotion.md) P1, listed live by `tools/dash promote ready`): `tools/jev/ratify.py` credits a record the maintainer merged into a stage branch to that pull request and not to the release that carries it, and the tools that open pull requests take their base from the policy.
- § 36.4 freezes new amendments and scheduled workflows until 2027-01-31. Amr asked for this one by name on 2026-12-24, so `_data/fleet.yml` `flow.freeze.allow` names the amendment and `promote.yml`, and nothing else.
- `AGENTS.md` names the stage branches beside `main` in its "Never" line and lists `promote.yml`.

## Alternatives considered

- **Stages with no rule of their own.** § 12 as written would let an agent merge a release and would ask for a second read on every pull request into the integration branch. Both are the opposite of what was asked for.
- **Keep the second read on each pull request into the integration branch.** Safer for what sits on that branch, and it reads each change twice. Not proposed, because the request was that merging there be the least restrictive, and nothing a loop, the site or another repo reads comes from that branch. To choose it, strike the last sentence of sub-item 1 and the change to § 12.1 condition 5 before merging.
- **Let an agent merge a release when every check is green and the batch was read.** § 4 gives releases to the maintainer. § 13.7 is the way to earn that for a class of release, on evidence, and ADR 0035 lists it as a later phase.
- **Send direction-setting pull requests through the stages too.** A rule would then be ratified on one branch and in force on another for days. Not proposed.
- **Name the branches in the constitution.** The names are policy (`devl`, `staging`, `main` in the hub); the rule is about roles, so a repo can declare two stages or other names without an amendment.
