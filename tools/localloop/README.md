# localloop

> Keep a small local model busy with long, checkable work on a repository: generate, update and fix content page by page, where code, not the model, decides what is kept.

localloop is part of the bamr87 hub, at `tools/localloop/`; it began as a repository of its own and was imported with its history. The hub registers it as the local job `local:localloop` ([_data/fleet.yml](../../_data/fleet.yml)), and its tests run in the hub's CI through [tools/test_localloop.py](../test_localloop.py).

A big model is asked to be right. A small one is asked to try, and something that is not a model decides whether the attempt is kept. localloop is that arrangement, built to put a desktop GPU's idle hours to work with an 8B model:

```text
work list -> draft -> check -> (repair, up to N times) -> review -> apply -> verify
   task      model    task          model                model     task     task
```

The model never touches the repository and never runs a command. It answers in JSON whose shape the model server enforces; the task's code does everything else. A draft that fails the checks goes back with what the checks found, and a page that fails after it is written is put back as it was. A mistake by the model costs one more attempt and nothing else, which is what makes a small model usable for unattended work.

The repository is the loop's memory. A task decides from the files alone which items need work and why (`generate`, `update`, `fix`), so a run can stop at any point and start again, and the same command on a timer keeps the content current: "nothing needs work" is the normal result.

## What it does today

The first task, `wargames-tutorials`, writes a practice-lab tutorial at the end of every study guide in the war games section of [lifehacker.dev](https://lifehacker.dev) (218 level and game pages across 18 games). Each tutorial is a short lab the reader runs on their own machine, replayed in a container before it is kept.

It runs in **template mode**: code picks one of 29 hand-written, verified labs that fits the page's study guide, fills in one of its options, and runs it in the lab; the model then writes only the words around commands that already work, looking at what the lab really printed. Before templates the model invented the labs too, and in the second full run the checks accepted 23 of 79 pages and a person's read kept none. In template mode, three trials on a 25-page sample took 28 minutes of loop time; a person's read kept tutorials for 19 of the 25 pages, and every error the read found became a rule ([docs/FINDINGS.md](docs/FINDINGS.md)). Every page still gets a person's read before it is committed.

The content is purely educational and benign by construction: build, observe, inspect, compare, fix. [docs/SAFETY.md](docs/SAFETY.md) is the boundary and how it is enforced.

## Quick start

It needs Python 3.11 or newer (standard library only), the hub's local model server ([infra/ollama/](../../infra/ollama/README.md)) on loopback, and for the wargames task Podman (or Docker) with the site's practice-lab image. The commands run from `tools/localloop/`.

```bash
python3 localloop.py tasks                                                  # the tasks this checkout has
python3 -m unittest -v                                                      # offline tests: no model, no container
python3 localloop.py selftest --config targets/lifehacker-wargames.toml     # every template option runs cleanly in the lab
python3 localloop.py run --config targets/lifehacker-wargames.toml --dry-run    # what needs work, and why
python3 localloop.py run --config targets/lifehacker-wargames.toml --only 'bandit/*' --limit 5
python3 localloop.py status --config targets/lifehacker-wargames.toml       # results, tokens, how busy the GPU was
```

A run file in `targets/` names the repository, the task and the options; anything on the command line wins over it. Long runs go in a systemd user service: [docs/OPERATIONS.md](docs/OPERATIONS.md).

The loop writes only to the working tree of the repository it is pointed at. It never commits, pushes or opens a pull request: a person reads what it wrote and commits it like any other change.

## Layout

| Path | What it is |
| --- | --- |
| `localloop.py` | The engine and command line: the loop, the Ollama client, workers, the ledger, `status`, run files |
| `tasks/wargames_tutorials/` | The first task, with its lab templates in `templates/*.toml` |
| `targets/` | Run files: one repository, one task, and the options for it |
| `systemd/` | A user service that runs one run file |
| `screen.py` | The first step after a run: screens what it wrote against the content rules, printing rule names only |
| `tests/` | Offline tests and a small fixture site |
| `docs/` | Design, tasks, templates, safety, operations, findings, and decision records |

## Documentation

- [docs/DESIGN.md](docs/DESIGN.md): how the loop works and why it is shaped this way
- [docs/TASKS.md](docs/TASKS.md): writing a task, and what the first one taught about writing for a small model
- [docs/TEMPLATES.md](docs/TEMPLATES.md): the wargames lab templates, and how to add one
- [docs/SAFETY.md](docs/SAFETY.md): the content boundary and its enforcement
- [docs/OPERATIONS.md](docs/OPERATIONS.md): model server, lab image, running, monitoring, sharing the GPU
- [docs/FINDINGS.md](docs/FINDINGS.md): every trial and run, with numbers
- [docs/adr/](docs/adr/): the decisions, one per file

## License

MIT, like the rest of the hub; see the hub's [LICENSE](../../LICENSE).
