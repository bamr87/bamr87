---
schema: '0.1'
coverage: listed
---

# SCHEMA — docs/prd

> Sub-PRDs: detailed product requirements for one feature area. The root `PRD.md` owns every requirement id (`FRn`/`NFRn`); a sub-PRD expands them and is linked from it and from the feature's `docs:` in `features/features.yml`.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `[A-Z]*.md` | pattern | One sub-PRD per feature area (`TOPIC.md`), with a Status line (Draft / proposed / accepted) | |
| `[A-Z]*-PLAN.md` | pattern | The phased delivery plan of the sub-PRD with the same `TOPIC`, when it is long enough to stand apart | |

## Placement

- New sub-PRD → `docs/prd/TOPIC.md`; add its requirement ids to the root `PRD.md` and the feature to `features/features.yml` in the same PR.
- New plan → `docs/prd/TOPIC-PLAN.md`, linked from `TOPIC.md`.
