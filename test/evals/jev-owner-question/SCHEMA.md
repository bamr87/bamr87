---
schema: '0.1'
coverage: listed
---

# SCHEMA — jev-owner-question

> The eval set for the typed question issue triage asks in shadow (`tools/jev/triage.py`, constitution § 30.3): public issues `jevv`'s rules give to an agent, each labelled with who it needs first, run by `python3 tools/evals.py run jev-owner-question`.

## Conventions

- Every case is a public issue: `input.title`, `input.body` (its first 3000 characters, as the model reads them) and `expected.to` (`person` or `agent`). No labels in the input: some of them say the answer.
- `min_pass` is above what always answering `agent` passes, so the set fails a model that adds nothing to the rules; `--dry-run` checks that offline.
- The question, the bar and the length read are `tools/jev/triage.py`'s own; changing one means running this set again with `--record`.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: model`, `min_cases: 38`, `min_pass: 31`) | required |

## Placement

- An issue the shadow record and its outcome disagree about → a case in `cases.yml`, labelled from the issue alone, its `source` naming the issue.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No issue from a private repository, and nothing secret-shaped or personal in a case.
- No case chosen, dropped or relabelled because of what a model answered.
