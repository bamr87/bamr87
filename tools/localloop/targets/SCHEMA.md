---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/targets

> Run files: each names one repository, one task and the options for it, with paths relative to the file.

## Conventions

- A trial is a run file with an `only` list and its own `state_dir`, kept as the record of what was measured (docs/FINDINGS.md).

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `*.toml` | pattern | One run file, `<site>-<task>[-trialN].toml`; keys `task`, `repo`, `state_dir`, `[run]` |  |

## Placement

- New target → `<site>-<task>.toml`, pointing at a worktree; its first trial → `<site>-<task>-trial.toml`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No run file pointing at a main checkout that can hold a person's uncommitted work.
