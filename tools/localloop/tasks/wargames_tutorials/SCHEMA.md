---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/tasks/wargames_tutorials

> The wargames-tutorials task: picks a verified lab template for a page, replays it in the site's lab, and has the model write only the words.

## Conventions

- The content rules live in `__init__.py` and only get stricter (docs/SAFETY.md).

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `__init__.py` | file | The task: work list, template planning, word checks, content rules, prompts, apply and verify | required |
| `templates/` | dir | The lab templates, one file per family | required |

## Placement

- New content rule → `__init__.py` with a test in `../../tests/test_wargames_task.py`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No loosened rule, whatever the yield (docs/SAFETY.md).
