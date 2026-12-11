---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/docs/adr

> localloop's decision records, numbered in this folder and not in the hub's `docs/adr/` (0008).

## Conventions

- A record states its context, decision and consequences, and is not rewritten once accepted: a change of mind is a new record, and the old one's status names it.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | The index of records | required |
| `[0-9][0-9][0-9][0-9]-*.md` | pattern | One decision, `NNNN-kebab-title.md`, next free number |  |

## Placement

- New decision → the next number here, and a row in `README.md`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No renumbering, and no rewriting an accepted record's reasoning.
