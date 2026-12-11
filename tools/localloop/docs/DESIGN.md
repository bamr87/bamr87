# Design

localloop turns a small local model into a worker for long, repetitive, mechanically checkable jobs on a repository. This page explains the moving parts and the reasons for each. The decision records in [adr/](adr/) hold the reasoning in more detail.

## The premise

An 8B model on a 16 GB GPU writes about 80 tokens a second and is wrong often. That is fine for work where wrong answers are cheap to detect and cheap to throw away. localloop is built around three rules:

1. **The model proposes; code disposes.** The model answers in JSON and never touches the repository or runs a command. Code checks every answer and decides what is kept ([ADR 0001](adr/0001-small-local-model-with-mechanical-checks.md), [ADR 0002](adr/0002-json-only-answers.md)).
2. **The repository is the memory.** Which items need work is worked out from the files alone, so a run can stop anywhere and start again, and a scheduled run that finds nothing to do is the normal case.
3. **Nothing reaches the repository's history without a person.** The loop writes to the working tree only. A person reads, keeps or reverts, and commits.

## Engine and task

The engine (`localloop.py`) knows nothing about any particular kind of content. It owns the loop, the model client, the workers, the ledger, the stop signal and the command line. A task (a module or package in `tasks/`) owns everything about one kind of work: the work list, what needs work and why, the prompts and JSON schemas, the checks, how an accepted draft is written, and the independent check after writing. [TASKS.md](TASKS.md) describes the contract.

## One item's way through the loop

```text
needs_work -> draft -> [model] -> check --problems--> repair -> [model] -> check ...
                                    |
                                    ok -> review -> [model] -> merge --objections--> repair ...
                                                                 |
                                                                 ok -> apply -> verify --problems--> revert, repair ...
                                                                                  |
                                                                                  ok -> done
```

- `needs_work(item)` returns `generate`, `update`, `fix` or nothing, from the repository alone. In the wargames task: no tutorial means `generate`; a tutorial carrying the loop's stamp whose page has changed since (the stamp holds a digest of the inputs) means `update`; `--recheck` replays stamped tutorials and a failure means `fix`. A tutorial without the stamp belongs to a person and is never touched.
- `draft(item, reason)` builds the chat messages; `schema_for(item)` gives the JSON Schema the answer must fit, which Ollama enforces with structured output.
- `check(item, draft)` runs the mechanical checks. It returns problems written as instructions the model can act on, and evidence: what really happened.
- `repair(item, draft, check)` asks again with the problems. It may return a `Patch` instead of a whole new request: a request for one part of the draft, and a function that puts the answer back ([ADR 0003](adr/0003-repair-the-part.md)).
- `review` and `merge` are an optional second pass by the same model, which now sees the evidence. An objection sends the draft back; corrected words are used only where they pass the same checks.
- `apply` writes the page, with a stamp that says the loop wrote it. `verify` checks what was written, independently; problems make the engine call `revert` and try again.

Each attempt raises the temperature a little (0.6, 0.75, 0.9): a repair that repeats a mistake needs more freedom, not less. The attempt limit ends an item as failed, with its last problems in the ledger.

## Concurrency

`--workers` is how many items are in flight, not how many requests reach the model. The model server here answers one request at a time (`OLLAMA_NUM_PARALLEL=1`), and `--llm-slots` (default 1) matches that. Workers exist to keep the model's queue full while other items are being checked: in the wargames task a check is a lab replay of several seconds, so four workers keep one model stream busy.

Items have a group (a game, a folder). One worker takes a whole group and works its items in order, which lets a task use what earlier items of the group produced, such as titles already used in the same game. The longest groups start first so the workers finish together.

## The ledger

Every model call, check result, review and outcome is one JSON line in `ledger.jsonl`, outside the repository (`$XDG_STATE_HOME/localloop/<repo>/<task>/` unless a run file or `--state-dir` says otherwise). Check lines carry the draft they judged, so a rejected draft can be read later. `status` summarises the ledger: items done and failed with the reason, attempts per accepted item, tokens, generation speed, the share of loop time the model spent generating, and results by kind (in template mode, by template). A line cut short by a kill is skipped, and the next run starts on a fresh line.

The ledger is the record of what happened; it is never the source of truth for what needs work. Deleting it loses history, not progress.

## Modes of the wargames task

**Invent mode** asks the model for the whole tutorial: commands, words and a prediction of the last step's output. The lab replays the commands twice and the checks hold the draft to the real output. This is the original design and stays for comparison.

**Template mode** (the default since 2026-12-11) moves the hard part out of the model ([ADR 0005](adr/0005-template-mode.md)). People write labs as templates; code picks one for the page by matching topic patterns against the page's study guide, fills one of the template's options, and runs it in the lab twice before any model call. The model then writes only the words: a title, an intro, a label and an explanation per step, and a closing exercise, looking at each step's purpose note, its commands and the real output. The words are checked for the content rules, for the template's known misconceptions, and for groundedness: every command, option, file name or number they name must be visible in that step's commands, output or purpose note, or an earlier step's. [TEMPLATES.md](TEMPLATES.md) has the details.

## Configuration

A run file (`targets/*.toml`) holds `task`, `repo`, an optional `state_dir`, and a `[run]` table of option defaults under their option names with underscores (`num_ctx`, `start_cmd`). Paths are relative to the run file. Unknown keys are refused, so a typo does not silently run with the default. Command-line options win.

The model server and the model's parameters are the hub's [infra/ollama/](../../../infra/ollama/README.md); the user service is in [systemd/](../systemd/README.md).

## Stopping

Ctrl-C or `SIGTERM` sets the stop flag: items in flight finish the attempt they are on, no new attempt or item starts, and the run ends with a `run-end` line in the ledger. The systemd unit gives that five minutes.
