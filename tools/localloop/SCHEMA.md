---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop

> localloop: a small local model kept busy on long, checkable content work in a repository, where code, not the model, decides what is kept (README.md, docs/adr/0008).

## Conventions

- Python 3.11 or newer, standard library only; commands run from this directory.
- The model answers in JSON and never acts: the task's code reads, checks, writes and reverts.
- Run state (the ledger, logs) lives outside the repository, under `$XDG_STATE_HOME/localloop/` or a run file's `state_dir`.
- Registered in the hub as the local job `local:localloop` (`_data/fleet.yml`); a change to how it runs, what it reads or its model updates that entry.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What localloop is, the quick start and the layout | required |
| `AGENTS.md` | file | Agent guidance particular to localloop; the hub's AGENTS.md applies too | required |
| `CLAUDE.md` | file | Imports AGENTS.md for Claude Code |  |
| `localloop.py` | file | The engine and command line: work list, model client, workers, ledger, `status`, run files | required |
| `screen.py` | file | Screens the pages a run changed against the task's content rules, printing rule names only | required |
| `tasks/` | dir | The tasks, one each | required |
| `targets/` | dir | Run files: one repository, one task, the options | required |
| `systemd/` | dir | The user service that runs one run file |  |
| `tests/` | dir | Offline tests: no model server, no container | required |
| `docs/` | dir | Design, tasks, templates, safety, operations, findings and decision records | required |

## Placement

- New kind of work → a task in `tasks/`, a run file in `targets/`, and a trial before any full run.
- A measurement → `docs/FINDINGS.md`; a decision → a new record in `docs/adr/`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No dependency outside the standard library, and no copy of the hub's `infra/ollama/`.
- No code that commits, pushes or opens a pull request in a target repository: a person commits what is kept.
- No ledger, log or other run state committed here.
