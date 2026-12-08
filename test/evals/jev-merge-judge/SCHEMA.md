---
schema: '0.1'
coverage: listed
---

# SCHEMA — jev-merge-judge

> The eval set for the merge-intent judge (`tools/jev/judge.py`, constitution § 30.3): conflict resolutions the node's pinned local model must label `keeps_both` or `drops_a_side`, run by `python3 tools/evals.py run jev-merge-judge`.

## Conventions

- Each case names a conflict of `../jev-tier1-local/cases.yml` (`input.conflict`) and gives one `input.result` a resolver could have written; `expected.label` is the verdict a correct judge returns.
- Every conflict has a resolution that keeps both sides and one that drops a side, so a judge that always answers one way passes half and fails the set; `--dry-run` checks that offline.
- The judge stays `shadow` (`_data/fleet.yml` `observability.traces.evaluators.judge.status`) until this set passes on the pinned model; the move to `active` is a gated pull request.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: model`, `min_cases: 18`) | required |

## Placement

- A resolution a real resolver wrote → a case in `cases.yml`, its `source` naming the shadow row, eval run or pull request it came from.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No real repository content beyond the few lines a conflict needs, and nothing secret-shaped in a case.
- No case whose conflict is not in `jev-tier1-local`: the judge is graded on the conflicts the local tier is graded on.
