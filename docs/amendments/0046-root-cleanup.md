<!-- kit: governance v0.1.0 -->
# 0046 — The hub's standard, feature index, changelog fragments, diagrams, scenarios and evals leave the repository root

- **Status:** ratified
- **Number:** 0046
- **Date:** 2026-12-06
- **Proposed by:** Claude Code, at Amr's request on 2026-12-06: clean the root; `specs`, `features` and `changelog.d` belong in `docs`, and `diagrams`, `evals` and `verify` need a new home
- **Ratified by:** https://github.com/bamr87/bamr87/pull/1132 (merged 2026-12-08 by @bamr87)
- **Affects:** constitution § 3, § 5, § 6, § 20.2, § 25.3, § 26.2 (paths only); AGENTS.md; PRD and feature ids: none
- **Supersedes:** none (the paths in 0002 and later records read as the new ones below)
- **Related:** [docs/VERIFICATION.md](../../VERIFICATION.md), [docs/JEV.md](../../JEV.md), [SCHEMA.md](../../../SCHEMA.md)

## Context

The hub's root carried six folders that describe or prove the hub rather than run it. The constitution names three of them by path, so moving them is a change to it.

## Amendment

Every path to these folders in the constitution changes as follows. No rule changes.

| Was | Is |
| --- | --- |
| `specs/` | `docs/specs/` |
| `features/` | `docs/features/` |
| `changelog.d/` | `docs/changelog.d/` |
| `diagrams/` | `docs/diagrams/` |
| `evals/` | `test/evals/` |
| `verify/` | `test/verify/` |

This is the hub's own layout. The fleet standard is unchanged: a member repo keeps `features/features.yml` and `verify/` at its root (UPS-QA-50, UPS-QA-51), and the hub's tools read both layouts.

## Consequences

- A pull request opened before this merge that adds a fragment under `features/features.d/` or `changelog.d/` conflicts until its branch merges `main`; `git -c merge.directoryRenames=true merge origin/main` moves the file by itself.
- Ratified amendments, changelog entries, dated reports and evidence bundles keep the paths they were written with. They are records, and the table above translates them.
- Links in member repos to `bamr87/bamr87/tree/main/specs` stop resolving and are updated there separately.
