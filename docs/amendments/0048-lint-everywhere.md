# 0048 — The same lint, format and test checks in every repository

- **Status:** proposed
- **Number:** 0048
- **Date:** 2026-12-24
- **Proposed by:** Claude Code, at Amr's direction on 2026-12-24: the experiment repositories "should get these checks too. no need to have exceptions. be consistent everywhere."
- **Ratified by:**
- **Affects:** constitution § 36.5; UPS-QA-06, UPS-QA-10, UPS-AGENT-16; PRD and feature ids: none
- **Supersedes:** the lite kit's list in 0047 (`flow-first`), item 5, which gains one entry
- **Related:** [`templates/lint/`](../../../templates/lint/), [docs/specs/QUALITY.md](../../specs/QUALITY.md), [docs/FLOW.md](../../FLOW.md)

## Context

§ 36.5 gives an `experiment`-tier repository the lite kit only, so that small projects are not buried in process. That also kept the fleet's lint and format checks out of 13 live repositories. The checks are not process: they are one file that a person never fills in, and they are what stops formatting noise, avoidable conflicts and careless edits, which an experiment written mostly by agents needs most.

## Amendment

§ 36.5, first sentence, adds "the lint kit" to the lite kit's list, and is followed by: "The lint kit (`templates/lint/`, UPS-QA-06) is the same in every repository and has no exception by tier: every commit and every pull request passes the same lint, format and test checks."

The rest of § 36.5 stands. The governance, SDLC, conformance, PR-review, evolve, community and AI-ready kits still wait for the `active` tier.

`_data/fleet.yml` `flow.freeze.allow` names this record, as § 36.4 requires for a proposal made before 2027-01-31.

## Consequences

- `tools/fanout.sh --kit lint` no longer skips an experiment-tier repository.
- The kit's file is what holds a repository to the checks: the shared gate fails a failing hook, or a run with no test, once the file is there. There is no variable, input or list that exempts a repository.
- A repository may list paths it does not write by hand in `.github/lint-exclude` (generated files, upstream code, files a test compares byte for byte). That is about which files are its own, not which rules apply.
- Repositories that already had hooks of their own move to the shared file; a check only they need moves to their CI's `test-command`.
