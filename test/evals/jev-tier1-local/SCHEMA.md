---
schema: '0.1'
coverage: listed
---

# SCHEMA — jev-tier1-local

> The eval set for JEV's local tier (`jev.tiers.tier1_local`, constitution § 30.3): real three-way conflicts the node's pinned local model must resolve, run by `python3 tools/evals.py run jev-tier1-local`.

## Conventions

- Each case is one file in three versions — `base`, `ours` (the pull request's branch), `theirs` (main) — that conflict inside tier 1's envelope; `--dry-run` proves both, offline.
- A case is graded by JEV's own `validate()` and its `contains` / `absent` lines, never by a model.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: model`, `min_cases: 8`) | required |

## Placement

- A new conflict shape → a case in `cases.yml`, its `source` naming the shadow row or pull request it came from.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No real repository content beyond the few lines a conflict needs, and nothing secret-shaped in a case.
