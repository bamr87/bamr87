# tools/localloop — agent guidance

Guidance for coding agents working in `tools/localloop/`. The hub's [AGENTS.md](../../AGENTS.md) and constitution apply here as everywhere; this file adds what is particular to localloop. Read [README.md](README.md) first and [docs/README.md](docs/README.md) for the rest.

## Commands

Run these from `tools/localloop/`; from the hub root, `python3 tools/test_localloop.py` runs the same tests the way CI does.

```bash
python3 -m unittest -v                                                       # offline tests; run before every commit
python3 localloop.py tasks
python3 localloop.py run --config targets/lifehacker-wargames.toml --dry-run
python3 localloop.py selftest --config targets/lifehacker-wargames.toml [--template ID] [--show-output]   # needs Podman and the lab image
python3 localloop.py status --config targets/lifehacker-wargames.toml
python3 screen.py --config targets/lifehacker-wargames.toml --changed           # after a run, before reading any page
```

Python 3.11 or newer, standard library only. No dependencies, no build step. The loop is registered in the hub as the local job `local:localloop` (`_data/fleet.yml`, `_data/agents.yml`); a change to how it runs, what it reads or which model it uses updates that entry too.

## Rules

- **The content boundary is not negotiable.** Read [docs/SAFETY.md](docs/SAFETY.md) before touching templates, prompts or rules. Never loosen a rule or add a template that crosses it, whatever the yield.
- **Screen before you read.** When inspecting pages a run wrote, run `screen.py` first; never print a flagged page. Revert it instead.
- **The loop never commits.** Do not add code that commits, pushes or opens pull requests in a target repository. A person commits what is kept.
- **Point runs at a worktree,** never at a main checkout that may hold someone's uncommitted work.
- **Measure before a full run:** a trial run file with an `only` list and its own `state_dir`.
- **Templates must pass `selftest`** with every option before they are committed, and their purpose notes must be true of every option's output.
- **Tests stay offline:** no model server, no container, under a second. Anything that needs the real target goes in a task's `selftest`.
- **Record what you measure** in [docs/FINDINGS.md](docs/FINDINGS.md), and decisions in a new [docs/adr/](docs/adr/) record.
- Never suppress type errors or leave an empty exception handler; an exception handler says why it exists.
- README first, README last: update the docs in the same change as the code.

## Layout

| Path | What it is |
| --- | --- |
| `localloop.py` | Engine and command line |
| `tasks/<name>/` or `tasks/<name>.py` | One task each; `wargames_tutorials/templates/*.toml` holds the lab templates |
| `targets/*.toml` | Run files |
| `systemd/` | The user service that runs one run file; the model server and model are the hub's `infra/ollama/` |
| `screen.py` | Screens a run's pages against the content rules; prints rule names only |
| `tests/` | Offline tests; `tests/fixtures/site/` is a tiny stand-in for the lifehacker site |
| `docs/` | Documentation and decision records |
