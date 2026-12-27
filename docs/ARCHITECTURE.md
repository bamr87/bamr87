# Architecture

> How the hub's own code is laid out, the five structural rules it is held to, and the one command that names the checks a change owes. The rules are a contract in `_data/architecture.yml`, checked on every pull request. Decision: [ADR 0016](adr/0016-hub-structure-contract.md).

The hub is a control plane: it holds about forty project submodules it never builds, and everything else exists to register, check, document and automate them. This page is about that machinery, not about the projects.

| | |
| --- | --- |
| **Contract** | [`_data/architecture.yml`](../_data/architecture.yml) (`architecture/v1`): limits, layers, layer exceptions, the ledger |
| **Gate** | [`tools/architecture.py`](../tools/architecture.py) `check` · `report [--json]` · `ledger [--write] [--accept-new]` |
| **Runs** | on every pull request through [`tools/test_architecture.py`](../tools/test_architecture.py) (`python-tests.yml` runs every `tools/test_*.py`) |
| **Checks for a change** | [`tools/focus.py`](../tools/focus.py) over [`_data/checks.yml`](../_data/checks.yml) (`checks/v1`) |
| **Diagram** | [`docs/diagrams/hub-architecture.architecture`](diagrams/hub-architecture.architecture.json), rendered to `docs/diagrams/hub-architecture.architecture.html` |

## The shape

Data moves in one direction. The registries in `_data/` are written by hand, the generators turn them and GitHub's signals into committed snapshots and the local lake, the shared core loads those, and the surfaces serve them. Loops run the generators on a schedule and reach the fleet only through pull requests and issues. Gates hold the registries and their projections equal, and only the maintainer merges.

<!-- demo:foundations -->

```mermaid
flowchart TD
  f0["Registries"]
  f1["Generators"]
  f2["Shared core"]
  f3["Engines"]
  f4["Surfaces"]
  f5["Gates"]
  f6["Standards and kits"]
  f7["Loops"]
  f8["AI layer"]
  f9["Nodes"]
  f10["Evidence"]
  f11["Governance"]
  f0 --> f1
  f0 --> f2
  f1 --> f2
  f2 --> f3
  f2 --> f4
  f3 --> f4
  f0 --> f5
  f1 --> f5
  f0 --> f6
  f5 --> f6
  f3 --> f7
  f6 --> f7
  f7 --> f8
  f0 --> f9
  f4 --> f10
  f5 --> f10
  f6 --> f11
  f7 --> f11
  f10 --> f11
```

| Foundation | What it is | Where | Shown in |
| --- | --- | --- | --- |
| [Registries](FLEET-CONFIG.md) | Hand-written YAML that says what the fleet is. Nothing else is a source of truth. | `_data/projects.yml`, `_data/fleet.yml`, `_data/standards.yml` | [home](demo/README.md#home), [change-the-registry](demo/README.md#change-the-registry), [settings](demo/README.md#settings), [new-fleet](demo/README.md#new-fleet) |
| [Generators](ARCHITECTURE.md) | Scripts that turn the registries and GitHub's signals into the README, the snapshots and the site's data. | `.github/scripts/dash-gen` | [regenerate](demo/README.md#regenerate) |
| [Shared core](ARCHITECTURE.md) | The one model of the fleet that every surface reads, so no two of them disagree. | `tools/fleetcore` | [what-it-reaches](demo/README.md#what-it-reaches), [layers](demo/README.md#layers), [settings](demo/README.md#settings), [graph](demo/README.md#graph) |
| [Engines](JEV.md) | What does the work between a decision and a pull request. The loop runner, numbering, conflicts, the weekly routine. | `tools/jev`, `tools/weekly` | [layers](demo/README.md#layers), [numbering](demo/README.md#numbering), [who-acts](demo/README.md#who-acts), [budget](demo/README.md#budget) |
| [Surfaces](DASH.md) | Four doors onto the same operations. The command line, the console, the terminal app and the MCP server. | `tools/dash`, `tools/console`, `tools/tui` | [home](demo/README.md#home), [overview](demo/README.md#overview), [live-console](demo/README.md#live-console), [pull-requests](demo/README.md#pull-requests), [graph](demo/README.md#graph), [desktop](demo/README.md#desktop), [writing](demo/README.md#writing) |
| [Gates](ARCHITECTURE.md) | Checks that fail a change when a registry, a projection, a schema or the structure of the code is wrong. | `tools/check-drift.sh`, `tools/architecture.py`, `tools/schema_lint.py`, `tools/focus.py` | [change-the-registry](demo/README.md#change-the-registry), [regenerate](demo/README.md#regenerate), [what-it-owes](demo/README.md#what-it-owes), [layers](demo/README.md#layers), [schema-pyramid](demo/README.md#schema-pyramid), [workflows](demo/README.md#workflows) |
| [Standards and kits](STANDARDS.md) | What every repo is built to, written once, checked by a program and sent out as pull requests. | `docs/specs`, `templates`, `tools/conformance.py`, `tools/fanout.sh` | [check-a-repo](demo/README.md#check-a-repo), [new-fleet](demo/README.md#new-fleet), [fan-out](demo/README.md#fan-out) |
| [Loops](LOOPS.md) | Scheduled workflows and local agents, each with a switch, a budget and a place in one inventory. | `.github/workflows`, `_data/agents.yml` | [inventory](demo/README.md#inventory), [workflows](demo/README.md#workflows), [budget](demo/README.md#budget), [harnesses](demo/README.md#harnesses) |
| [AI layer](HARNESS.md) | The skills, prompts, models and evals the agents work with, kept under a size limit and measured. | `.claude`, `test/evals`, `.mcp.json` | [models](demo/README.md#models), [surface](demo/README.md#surface), [evals](demo/README.md#evals), [harnesses](demo/README.md#harnesses) |
| [Nodes](PLATFORM.md) | The machines. Where each workload runs, what it listens on, and how a node is built from code. | `infra`, `compose`, `tools/observability` | [nodes](demo/README.md#nodes), [live-console](demo/README.md#live-console) |
| [Evidence](DEMO.md) | The feature index, the scenarios a browser walks, and this demo, which the documents quote. | `docs/features/features.yml`, `test/verify`, `docs/demo` | [features-page](demo/README.md#features-page), [the-plan](demo/README.md#the-plan) |
| [Governance](constitution.md) | The constitution every rule above comes from, and the amendments only the maintainer can ratify. | `docs/constitution.md`, `docs/amendments`, `PRD.md` | [constitution](demo/README.md#constitution), [numbering](demo/README.md#numbering) |

<!-- /demo -->

The hub's code is install-free on purpose. Every script runs from a checkout on a bare interpreter, in CI, in a fleet repo that has the hub at `.fleet-hub`, and as a vendored single file. Nothing therefore enforces a package boundary for it, and the contract below is that boundary written down.

## The five rules

Run `python3 tools/architecture.py report` to see every number behind them.

### Layers

Code units are ordered low to high: `generators`, `core`, `engines`, `surfaces`. A unit imports from its own layer or a lower one, never a higher one. The loose scripts directly under `tools/` are entry points and are not layered. An import that goes up today is listed in `layer_exceptions` with the file, the imported name and a `why`; each is a lazy import inside one function, and the `why` says where the shared code belongs.

When the check reports an upward import, move the shared code down a layer: a function two layers both need belongs in the lower one. If the change cannot wait for that, add a `layer_exceptions` entry by hand with a `why`. The tool never adds one.

<!-- demo:scene layers -->

```console
$ python3 tools/architecture.py check
architecture: ok
```

```console
$ python3 tools/architecture.py report | grep -A8 '^layers'
layers (low to high): generators < core < engines < surfaces
  tools/console                -> tools/fleetcore               17
  tools/console                -> .github/scripts/dash-gen       9
  tools/fleetcore              -> .github/scripts/dash-gen       5
  tools/console                -> tools/jev                      4
  tools/weekly                 -> .github/scripts/dash-gen       3
  tools/weekly                 -> tools/jev                      3
  .github/scripts/dash-gen     -> tools/jev                      2
  .github/scripts/dash-gen     -> tools/fleetcore                1
```

From the demo: [Layers, sizes and who may import whom](demo/README.md#layers).

<!-- /demo -->

### Paths

A non-test Python module that changes `sys.path` is listed in the ledger with how many times it does. A new module does not get to: import through a module that is already on the path. A script directly under `tools/` already has `tools/` on its path, so `import fleetcore` needs nothing, and a module the console imports is found through `app.py`. Test files run standalone by design and are not counted.

### Sizes

A source file past `limits.module_lines` (1,500) is listed in the ledger with the number it is held to: its length when recorded plus 50 to 100 lines, so a small fix fits and most pull requests never touch the ledger. A file that is not listed may not pass the limit, and a listed file may not pass its number. Tests are not counted. `sources:` in the contract says which files this covers: the hub's Python, shell, the console's TypeScript and the workflows.

When a file reaches its number, move a section out along a seam: a cohesive part with the state only it uses, into a sibling module the original re-exports. Tests that replace a name on the old module are pointed at the module that now owns it. Raising a number is a hand edit to the contract, visible in review, with the reason in the pull request.

### Data

A committed `_data` file past `limits.data_file_kb` (512) fails. Committed snapshots are the fleet's memory and are cheap: on 2026-11-22 every `_data` blob in history came to 5.6 MiB of an 81 MiB pack. The limit exists so one snapshot cannot grow without anyone deciding it should.

### Settings

A value of `_data/fleet.yml` is read through `fleetcore.settings.load()` ([ADR 0021](adr/0021-one-settings-framework.md), [SETTINGS.md](SETTINGS.md)). A non-test Python module that names the file itself, outside the loader listed under `settings:` in the contract, is in the ledger with how many times it does. A new module does not get to. Moving one onto the loader deletes its private defaults and drops its ledger entry in the same change. The count is of path literals, so a module that names the file for another reason (to write it, or to list it as an input) is counted too.

## The ledger only shrinks

The ledger at the end of the contract records what the tree carries past a limit. A reduction has to be recorded in the change that makes it: a listed file that has dropped under the limit, or more than twice `ledger_headroom_lines` under its number, fails the check until the ledger says so. That is one command.

```bash
python3 tools/architecture.py ledger --write
```

`--write` lowers numbers and drops entries. It adds an entry only with `--accept-new`, and it never raises one.

## The checks a change owes

A change is done when the drift gate is green and the focused tests for what it touched pass. `tools/focus.py` reads the change against `origin/main` (committed, staged, unstaged and untracked), looks up `_data/checks.yml`, and names every check that change owes: the registry's checks whose paths it touched, and the test file beside each changed module.

```bash
python3 tools/focus.py
```

```bash
python3 tools/focus.py --run --keep-going
```

It adds no rule: each entry is an existing gate or test, and the registry only says which paths owe it. A check whose `needs:` is missing on this machine (`actionlint`, `shellcheck`, the console's `node_modules`) is reported as not run, never as passed. A new gate adds its entry to `_data/checks.yml` in the same change.

<!-- demo:scene what-it-owes -->

```console
$ echo '# a one-line change' >> tools/jev/number.py
python3 tools/focus.py
git checkout --quiet -- tools/jev/number.py
focus: 1 changed file(s) against origin/main; 6 check(s) owed
  drift                      tools/check-drift.sh
                             The hub gate (registry parity, generated files, schema, policy)  [tools/jev/number.py]
  schema                     python3 tools/schema_lint.py check .
                             SCHEMA pyramid (a new, moved or removed file has its row)  [tools/jev/number.py]
  generated-guard            python3 -m tools.jev generated guard --base origin/main
                             No main-only generated file in the change  [tools/jev/number.py]
  architecture               python3 tools/architecture.py check
                             Structure contract (layers, sizes, sys.path, data files, settings readers)  [tools/jev/number.py]
  agents                     tools/dash agents --check
                             Agent inventory is current (drift check p)  [tools/jev/number.py]
  test:tools/test_jev_number.py python3 tools/test_jev_number.py
                             Tests beside tools/jev/number.py  [tools/jev/number.py]
run them: python3 tools/focus.py --run
```

From the demo: [Ask which checks a change owes](demo/README.md#what-it-owes).

<!-- /demo -->

## What is not decided here

[ADR 0016](adr/0016-hub-structure-contract.md) records what was considered and left alone: packaging the hub's code as one installable distribution, splitting `_data/fleet.yml` into sections, and moving committed snapshots out of git.
