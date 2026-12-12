---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/tasks

> The tasks: each knows one kind of work, decides from the repository which items need it, and checks, applies and verifies what the model drafts.

## Conventions

- A task is a package `<name>/` (or a module `<name>.py`) loaded by name; its contract is in docs/TASKS.md.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `wargames_tutorials/` | dir | The first task: a practice-lab tutorial for each Wargames study guide on lifehacker.dev | required |

## Placement

- New task → `<snake_name>/__init__.py` here, its tests in `../tests/`, and a run file in `../targets/`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No task that lets the model run a command or write a file itself.
