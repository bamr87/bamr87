---
schema: "0.1"
coverage: listed
---

# SCHEMA — consolidation.d

> One permanent record per repository added, absorbed or retired by the hub. The directory exists so two pull requests never edit the same lines of `../CONSOLIDATION.md`.

## Conventions

- One paragraph per line, like every other Markdown file here; links are relative to this directory.
- A record is edited only to correct it or to say that something it left open is done.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What a record holds and how to add one | required |
| `*.md` | pattern | One move, named `YYYY-MM-DD-<slug>.md` | |

## Placement

- New move → `YYYY-MM-DD-<slug>.md` here, in the pull request that makes the move.

## Forbidden

- No index or table of the records: a shared list is the conflict this directory removes.
