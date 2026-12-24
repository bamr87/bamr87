---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/jev/decide

> jevv's direction: for each prompt, command, failed CI run and open issue, who should act next and which skill fits, from rules alone (ADR 0036, [docs/JEV.md](../../../docs/JEV.md#direction-for-every-transaction)).

## Conventions

- `engine.py`, `skills.py` and `journal.py` use the standard library only: the hook runs them on whatever `python3` is on PATH, inside the hub's 50 ms hook budget.
- Passes `mypy --strict` with no ignores (`tools/test_jev_typed.py`, which CI runs with mypy installed).
- A rule stays only while the replay or the eval set shows it earns its place; one that never fires is removed.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `__init__.py` | file | Package marker | required |
| `engine.py` | file | The rules: `ci`, `issue`, `command`, `prompt`, and `decide` for an event given as a document; pure, no file, clock, network or model | required |
| `skills.py` | file | The router: the registered skills and commands, matched by name, by a phrase their description quotes, or by a cue (`CUES`) | required |
| `journal.py` | file | `observe` (a hook's event → decision, record, text), the owner-only monthly record `.fleet/direction/<YYYY-MM>.jsonl`, `summary` | required |
| `replay.py` | file | Past sessions through the same `observe`, in memory: coverage, how often it speaks, time per decision, and whether a record would carry text | required |
| `cli.py` | file | `python3 -m tools.jev decide ask / skills / queue / report / replay`; `decide_issue` and `queue`, which the issue pipeline and the console's API also call | required |

## Placement

- A new rule → `engine.py`, with a case in `test/evals/jevv-direction/` (a CI failure) or a test in `tools/test_jev_decide.py`, and a replay before it ships.
- A phrase people use for a skill → the skill's own description, in quotes, first; `CUES` only when it does not belong there.
- A new kind of event → a function and a `_FIELDS` row in `engine.py`.

## Forbidden

- No model call, network client or subprocess (constitution § 35.7), and no import of dash-gen.
- No write but the record: nothing here re-runs, assigns, labels, switches, blocks or refuses (§ 35.1).
- No text of a prompt, a command or its output in a record.
