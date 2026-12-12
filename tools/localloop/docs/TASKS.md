# Writing a task

A task is one module, `tasks/<name>.py`, or one package, `tasks/<name>/__init__.py`, that subclasses `localloop.Task` and exposes the class as `TASK`. Dashes in a task's name become underscores in its file name: `wargames-tutorials` lives in `tasks/wargames_tutorials/`. `localloop.py tasks` lists what it finds.

## The contract

The engine calls these in this order. Only `items`, `needs_work`, `draft`, `check`, `repair`, `apply` and `revert` are required.

| Method | What it answers |
| --- | --- |
| `add_arguments(ap)` | Task-specific command-line options, added to `run` and `selftest`. A run file's `[run]` table may set them too |
| `prepare()` | Is everything the task needs in place (an image, a tool)? Problems stop the run before any work. Not called on `--dry-run` |
| `items()` | The whole work list, each item with an `id`, a `group` and a `path`. One worker takes a group and works its items in order |
| `needs_work(item)` | Why this item needs work now (`generate`, `update`, `fix`), or `None`. Decided from the repository alone |
| `draft(item, reason)` | The chat messages asking for a first draft. Raising here records the item as failed without asking the model |
| `schema_for(item)` | The JSON Schema the answer must fit; defaults to the class's `schema`. Called after `draft` |
| `check(item, draft)` | The mechanical checks, no model. Returns a `Check`: problems written as sentences the model can act on, and evidence (what really happened). It may rewrite `draft` in place; the engine carries the result forward |
| `repair(item, draft, check)` | The messages asking for a corrected draft; or a `Patch`, which asks for one part and says how to put the answer back |
| `review(item, draft, check)`, `merge(...)` | Optional second pass (set `review_schema`). `merge` decides what of the review is used; objections it returns send the draft back |
| `apply(item, draft, check, stamp)` | Write the accepted draft, with a stamp that says a loop wrote it |
| `verify(item)`, `revert(item)` | An independent check of what was written; problems make the engine call `revert` and try again |
| `selftest()` | Optional: run by `localloop.py selftest`. Returns the number of failures |

Class attributes: `name`, `summary`, `schema`, `max_tokens` (the longest answer), `review_schema` (None for no review), `review_thinks` (let a thinking model think before reviewing, whatever `--think` says).

`item.data` is the task's own scratch space for an item, kept across attempts. One key is read by the engine: `item.data["kind"]`, a short label written into the item's ledger events, which `status` counts results by.

## What the first task taught about writing for a small model

- **Ask for the part only a model can do.** The wargames task asks for words, never for output: the lab supplies the output, and the page's layout is rendered by code. In template mode it no longer asks for commands either ([ADR 0005](adr/0005-template-mode.md)).
- **Check everything that can be checked without a model.** Formats, forbidden content, commands that fail, output that changes between runs, steps that repeat each other, names the reader cannot see. A reviewer that is the same small model catches little; a rule in code catches every time.
- **Repair the part, not the whole.** Asked to write everything again, a small model fixes one mistake and makes another somewhere else. When the checks point at one step, invent mode asks for that step alone (`Patch`) and code puts it back; after two tries at the same step it asks for a whole new draft ([ADR 0003](adr/0003-repair-the-part.md)).
- **Let code fix what code can.** A rule the model keeps breaking and code could apply itself is a rule in the wrong place. The task strips a leading "Step 2:" from a label, drops an untested command from the practice paragraph, and works out from the lab which step really ends in an error, instead of sending the draft back for any of them.
- **Do not ask a small model to predict.** Asked what its own commands would print, this one was wrong about a quarter of the time. The lab knows the output ([ADR 0004](adr/0004-no-predictions.md)).
- **Write problems as instructions.** "Step 2: a command failed: `…` returned 1. Change the commands so that every one succeeds" gets repaired. "Invalid draft" does not.
- **Read the output for the errors an exit status hides.** A step that ends in `|| true`, or a pipe, exits 0 even when a tool inside it failed, but the tool still prints `tool: message`. The task rejects a step whose output has that shape from a tool the step ran.
- **Look for the repair in the words.** Asked to fix something, a small model often writes about the fix ("the command failed because…", "the corrected command…") in the text the reader sees. The task rejects those phrases in every field a reader reads, and holds a reviewer's rewrite to the same checks.
- **Check that the words are true of what happened.** The commands running proves nothing about the sentences around them. In template mode every name and number the words use must be visible in the step's commands, output or vetted purpose note, or an earlier step's.
- **Turn each catch into a rule.** Every error a person's read finds is a question: could code have caught it? A phrase pattern (an injection suggestion, the word password), a narrow misconception on one template, or a mechanical repair (a near-miss command quote is replaced by the real line; a closing sentence that hints at the level is dropped and replaced) each cost minutes and catch it every time after.
- **Give the worked example the same test.** The examples a task shows the model are run through the checks by `selftest`, so an example cannot teach something the checks reject. The template mode example's stored output is compared with what the lab prints today.
- **Stamp what the loop wrote, and leave everything else alone.** The stamp carries a digest of the inputs, which is how `update` is detected, and its absence is how a person takes a page over.
- **Bound the cost of a bad answer.** A token limit, a repeat penalty and an attempt limit: a small model sometimes repeats itself until something stops it.
- **Measure on a sample before a full run.** A trial of 10 to 25 items across the work list's kinds costs minutes and tells you the yield; a full run of an approach with no yield costs hours.

## Testing a task

- Offline tests go in `tests/`, using the fixture site in `tests/fixtures/site/` or a new fixture. They must not need a model server or a container: `python3 -m unittest` runs them all in under a second.
- Anything that needs the real target (a lab, a site's tools) belongs in the task's `selftest`, run against the real repository with `localloop.py selftest --config targets/<name>.toml`.
- Before a full run: `--dry-run` to see the work list, then a trial run file with an `only` list and its own `state_dir` ([OPERATIONS.md](OPERATIONS.md#a-trial-before-a-full-run)).
