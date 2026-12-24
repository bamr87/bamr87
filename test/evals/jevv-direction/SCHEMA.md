---
schema: '0.1'
coverage: listed
---

# SCHEMA — jevv-direction

> The eval set for `jevv`'s rules on who acts next on a failed CI run (`tools/jev/decide/engine.py` `ci()`): real failures of public fleet repositories, each with the takers that are acceptable; run fully offline by `python3 tools/evals.py run jevv-direction`.

## Conventions

- Each case is one real failed run of a public repository; `source` names it.
- The acceptable takers were chosen by a reader who had not seen the rules or their answers.
- The set passes at `min_pass`. A case the rules get wrong stays in the set and says so.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: deterministic`) and the floor `min_pass` | required |

## Placement

- A failure the rules sent to the wrong taker → a case in `cases.yml` with its run in `source`, labelled before the rule is changed.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No private repository content, and no secrets or credential-shaped strings.
- No label changed to match what the rules answered, and no lower `min_pass` to make a change pass.
