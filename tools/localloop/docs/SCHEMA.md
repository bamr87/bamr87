---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/docs

> localloop's documentation: how it works, how to extend and run it, its content boundary, what was measured, and why.

## Conventions

- One paragraph per line; numbers come from a ledger and say which one.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | The index of these pages | required |
| `DESIGN.md` | file | The loop, the engine and task split, concurrency, the ledger and the two modes | required |
| `TASKS.md` | file | Writing a task, and what the first one taught about writing for a small model | required |
| `TEMPLATES.md` | file | The wargames lab templates: format, ranking, misconceptions, adding one | required |
| `SAFETY.md` | file | The content boundary, its enforcement and the operator protocol | required |
| `OPERATIONS.md` | file | Model server, lab image, running, watching, sharing the GPU, after a run | required |
| `FINDINGS.md` | file | Every trial and run, with numbers, and what each changed | required |
| `adr/` | dir | localloop's decision records | required |

## Placement

- New measurement → `FINDINGS.md`; new decision → `adr/`; a page for a new task's specifics → a section in `TASKS.md` first.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No unscreened model output quoted from a run: name the rule it tripped instead (SAFETY.md).
