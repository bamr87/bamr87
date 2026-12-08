---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/console/ux/evals

> The UX harness's labelled evaluation set: what its rules must catch and must not, scored by ../evals.mjs.

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `cases.json` | file | `ux-audit-evals/v1`: `cases` (a page's facts, its nav item, what the walker saw, the checks that must fire and those that must not), `noise` (requests and console lines the walker must drop or keep) and `hmr` (module sources and the exports that reload the tab) | required |

## Placement

- A new case → one object in `cases.json` from a real page's facts (`report.json` of an audit holds them), labelled with `expect` and `forbid`; a fix adds its before and its after.
- Never a case that only passes by a rule written for it alone: a case states what a person would call a defect.
