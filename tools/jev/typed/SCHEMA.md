---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/jev/typed

> Typed questions for JEV (`jev-typed`): a yes/no, a choice or a score in, a probability per allowed answer out, from whichever decision model `_data/fleet.yml` `jev.typed` pins (ADR 0036, [docs/JEV.md](../../../docs/JEV.md#typed-decisions)).

## Conventions

- No vendor and no model is named in code: the provider is a setting, and every provider is reached by the one System One request.
- Passes `mypy --strict` with no ignores (`tools/test_jev_typed.py`, which CI runs with mypy installed).

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `__init__.py` | file | The public names: the question and answer types, the two exceptions, the two parsers | required |
| `questions.py` | file | The three question types, the answers, the checks both ways, one confidence formula per type, the request and response shapes; standard library only, no network, nothing imported from the hub | required |
| `service.py` | file | `jev.typed` read and checked, the pin check before every request, `ask` (one request), `answer` (a whole request with its record: what the CLI and the console's API run), `status`, the owner-only record `.fleet/typed/decisions.jsonl` (`records` reads it back; `about` names what a question was about) | required |

## Placement

- A new question type or a change to the request's shape → `questions.py`, with a published example in `tools/test_jev_typed.py`.
- A new provider → a pin in `_data/fleet.yml`, never a branch here; one that proves its weights another way → `conflicts.local_pin_problem`.
- One loop's own question → that loop's module (issue triage: [`../triage.py`](../triage.py)), with its eval set under `test/evals/`.

## Forbidden

- No credential in a request, and no address off the node (constitution § 30.1).
- No text of a state or a question in a record.
- No mode in which an answer is acted on: a loop that follows one is a gated change (constitution § 12.3, § 13).
