---
schema: '0.1'
coverage: listed
---

# SCHEMA — lpic1-labs

> The eval set for a local model that administers Linux (constitution § 30.3): labs of bashOS's LPIC-1 course, each done in a fresh practice machine and judged by its own check, run by `python3 tools/evals.py run lpic1-labs`.

## Conventions

- A case names one lab (`input.lab`, a directory of `lpic-1/labs/` in bash-365/bashos) and the share of the work that passes it (`expected.work`). The task and the check stay in the course: they are never copied here.
- The set is every lab of the even objectives that needs no internet. The course's notes are tuned on the odd ones, and `--dry-run` refuses a case from that half.
- `min_pass` was fixed before the first run; only the maintainer changes it.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: model`, `min_cases: 16`, `min_pass: 7`) | required |

## Placement

- A new lab of an even objective → a case in `cases.yml`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No lab that needs the internet: the model's scripts run without it.
- No lab added, dropped or changed, and no note or prompt changed, because of what a model wrote for this set.
