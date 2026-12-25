# NEW — Build, align, and reuse: an OSS and fleet review before every project, improvement, or update

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-24
- **Proposed by:** Grok Bot, at Amr's direction on 2026-12-24: this review "should be a constitutional ammendment and requirement for every new project/improvement/update to any repo going forward. the goal is to build and align and reuse what has already been built."
- **Ratified by:**
- **Affects:** constitution § 10.8 (extended); PRD and feature ids: none
- **Supersedes:** none (extends amendment [0008](../0008-harness-prior-art-research.md); its harness and loop requirements stay in force)
- **Related:** amendment [0008](../0008-harness-prior-art-research.md), [bamr87/bamr87#1412](https://github.com/bamr87/bamr87/issues/1412) (agents-observe enrichment, with five starred OSS north-star repos), [bamr87/bamr87#476](https://github.com/bamr87/bamr87/issues/476) (Starred Repos dashboard), constitution § 33.5 and § 35.10 (which cite § 10.8), constitution § 36.4 (freeze)

## Context

Amendment 0008 made prior-art research and a build-vs-adopt decision mandatory, but only for a new harness or loop design. Everything else in the fleet — a new project or repository, a feature, an improvement, an update to an existing repo — can still be designed from scratch without looking at what the fleet already has or what open source already solves.

On 2026-12-24 the first **Shoot for the Stars** run, focused on agent-observation tools, starred five maintained, permissively licensed repositories ([patoles/agent-flow](https://github.com/patoles/agent-flow), [hoangsonww/Claude-Code-Agent-Monitor](https://github.com/hoangsonww/Claude-Code-Agent-Monitor), [sodiumsun/agenttrail](https://github.com/sodiumsun/agenttrail), [grafana/agento11y](https://github.com/grafana/agento11y), [JayantDevkar/claude-code-karma](https://github.com/JayantDevkar/claude-code-karma)). Amr had them added to [#1412](https://github.com/bamr87/bamr87/issues/1412) as north-star goals and target direction for the current agents-observe work, and asked that this scouting and review step become a constitutional requirement for every new project, improvement, or update to any repo, so the fleet builds on, aligns with, and reuses what has already been built.

## Amendment

Replace constitution § 10, item 8, with:

> 8. **Build, align, and reuse first** — before designing or implementing any new project, repository, feature, improvement, or non-trivial update to any fleet repo, every agent and contributor runs an OSS and internal-fleet **build, align, and reuse review** (amendment [0008](amendments/0008-harness-prior-art-research.md), extended by amendment `build-align-reuse`):
>    1. **Internal reuse check first** — check existing fleet repos, shared libraries, templates, console tools, and the starred-repo catalog (the Shoot for the Stars catalog and `@bamr87` stars) for something to reuse.
>    2. **External OSS scouting and evaluation** — search for actively maintained, permissively licensed OSS repositories and standards that solve the problem, and note each one's license, maintenance recency, adoption, and architectural fit.
>    3. **Decision record** — record in the epic, issue, or PR body, for each candidate, whether it is **Adopt** (used as-is), **Align** (its patterns, protocols, or schemas are followed), **Reference** (a north-star goal to build toward), or **Build** (custom code is strictly required, with the reason). High-signal discoveries are starred so they enter the fleet catalog and console for other coding agents. The needs assessment and recorded build-vs-adopt decision that amendment 0008 requires of every new harness or loop design remain part of this review, and the review is an acceptance criterion that implementation PRs link.
>    4. **Scope and proportionality** — epics, new repos or projects, and major features carry the full review as a table; smaller improvements and updates carry a concise one-to-three-line reuse and alignment check; only trivial typo, documentation, and config fixes are exempt.

Items 1–7 and 9 of § 10 are unchanged. § 33.5 and § 35.10, which cite § 10.8, now point at this wider review and need no text change.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-24. Following the `lint-everywhere` precedent (#1426), this pull request adds the slug `build-align-reuse` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision; if he would rather wait for the freeze to end, the pull request can stay open or be closed and refiled after 2027-01-31.

## Consequences

- Every epic, new project or repo, feature, improvement, and non-trivial update across the fleet carries a build-align-reuse review before design or implementation, sized to the change.
- The Shoot for the Stars catalog and `@bamr87` stars become the shared input to that review, and reviews feed new high-signal repos back into it.
- Follow-up, after ratification and executed by Claude Code (§ 26): mention the review in `AGENTS.md` / `docs/STANDING-RULES.md` and in the pull request template, and add any check that flags a missing review (warn-only until adoption). This pull request does not add them.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
