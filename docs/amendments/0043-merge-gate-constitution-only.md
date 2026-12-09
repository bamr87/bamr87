<!-- kit: governance v0.1.0 -->
# 0043 — Only constitution and amendment changes wait for the maintainer

- **Status:** ratified
- **Number:** 0043
- **Date:** 2026-12-08
- **Proposed by:** Claude Code (agent), at Amr's request on 2026-12-08
- **Ratified by:** https://github.com/bamr87/bamr87/pull/1141 (merged 2026-12-08 by @bamr87)
- **Affects:** constitution § 12.1, § 12.3, § 12.7, § 12.8 (new) and § 15.1; `AGENTS.md` (the merge-conflict rule); requirements none; feature ids none
- **Supersedes:** none (amends § 12 as written by `agent-merge-review-gate` and `local-first-ai`)
- **Related:** [docs/PR-QUEUE.md](../../PR-QUEUE.md), [docs/JEV.md](../../JEV.md), [ADR 0012](../../adr/0012-merge-readiness.md)

## Context

§ 12.3 holds a long list of changes for the maintainer: standards, ADRs, secrets, budgets, settings, security, deploys, conflict resolutions and destructive changes, besides amendments. On 2026-12-08, with a large queue of open pull requests, Amr wrote: "I only want to review/merge PR's for ammendment/constitutional changes." A chat message cannot change this constitution, so the rule needs a record.

Dropping the list alone would let the session that wrote a security or deploy change merge it with nobody else having read it. The list therefore stays, but it now asks for a second reader instead of for Amr.

## Amendment

§ 12.1 gains a fifth condition:

> 5. the second read (item 8) is done wherever item 8 asks for one.

The first sentence of § 12.3, with its list, is replaced. The ratification-record text that follows it is unchanged:

> 3. **Review gate** — a PR waits for the maintainer, and is gated, when any of these holds: it changes this constitution, another repo's constitution or an amendment record; it carries the label `agent:hold`, `blocked` or `needs-amr`; or another rule of this constitution, or a rule of the repo's own constitution, calls the change gated or gives its merge to Amr. An agent may merge any other PR under items 1, 2 and 8.

In § 12.7, "so it carries the gate of item 3" becomes "so it needs the second read of item 8".

§ 12 gains item 8:

> 8. **Second read** — a PR that is not gated needs a second reader before an agent merges it when it touches any of: a fleet standard; an architecture decision record (`docs/adr/`), whose merge accepts it; secrets, tokens, budgets or billing; repo or org settings, branch protection, rulesets or permissions; security-sensitive code or config; deploys or anything that changes the maintainer's machines; a non-trivial conflict resolution; destructive or data-deleting changes. The reader is the maintainer, or an agent session that wrote none of the PR. It reads the whole diff at the commit to be merged and records on the PR what it read and what it found; an open finding blocks the merge, and a question only Amr can answer gets the `needs-amr` label. It is a condition of its own, not a review under item 1.2, so § 19.5 is unchanged. Merging is not acting: changing live settings or secrets stays the maintainer's (§ 4), a change to the maintainer's machines still waits for the approved deploy step (§ 10), and where the merge itself would start an irreversible or money action, that action waits for Amr's yes (§ 13.6).

In § 15.1, "§ 12.3 areas" becomes "§ 12.3 and § 12.8 areas".

**Transition.** When this is ratified, an agent may remove a `needs-amr` label that only the old list asked for, with a comment that says so. This is the one exception to § 12.4, and it covers only pull requests opened before the ratification.

## Consequences

- Amr reviews and merges constitution and amendment pull requests, in the hub and in every repo. The rest no longer wait for Amr unless a label or another rule holds them.
- These rules elsewhere call a change gated or give its merge to Amr, so they still hold: the allowed-model list (§ 13.3), risk tiers (§ 13.9), expedite sprints (§ 27), the agent efficacy contract (§ 29.7, § 29.8), promoting `jevv` advice to a decision (§ 35.6), and any change to the ratification guard or job (§ 12.3).
- An ADR can now be accepted by an agent's merge after a second read.
- A repo whose own constitution restates the old list keeps it until that repo amends it (§ 12.6).
- Follow-up for Claude Code after ratification, in its own pull request: the gate in `tools/weekly/closeout.py` and the PR queue, merge readiness, JEV's `needs-amr` label on model resolutions, and the docs that restate the old list. Until then those tools keep marking the old list as gated, which is stricter than the rule and never looser.

## Alternatives considered

- **Drop the list with no second reader.** Simpler, and it matches the request most literally. Not proposed, because an author would then be the only reader of its own security, secrets or deploy change. To choose it, strike item 8, condition 5 and the § 12.7 and § 15.1 edits before merging.
- **Keep § 12.3 and have Amr approve batches in chat.** This is how 2026-12-08 worked. It still waits for Amr every time.
