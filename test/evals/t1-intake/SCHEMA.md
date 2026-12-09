---
schema: '0.1'
coverage: listed
---

# SCHEMA — t1-intake

> The seed eval set for the decision rule of issue-pipeline tier 1 (intake): the ready / blocked exit and type label for past issues, asked of a stand-in classifier and not of the workflow's own session, schema-checked offline by `python3 tools/evals.py run t1-intake --dry-run`.

## Conventions

- Each case is one past intake decision that stood after review; `source` is the issue reference.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: model`, `min_cases: 10`), the pinned `model` and `under_test` (the prompt below) | required |
| `prompt.txt` | file | The stand-in classifier each case is asked: tier 1's ready / blocked rule in one turn with no tools. The runner fills `{types}`, `{repo}`, `{title}`, `{summary}` and `{gaps}`. It is what this set tests, so changing it makes a recorded run stale | required |

## Placement

- A new intake decision → a case in `cases.yml` with its issue in `source`.
- A set for the workflow's real tier-1 session → its own role directory, bound to that step of `issue-pipeline.yml`, never this one.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No private repository content, secrets or credential-shaped strings in a summary.
