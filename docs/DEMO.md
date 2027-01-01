# The demo

> Every repo has one demo: its whole story, run end to end in a sandbox, recorded in words and pictures, and shown on the site. Documents quote it and the feature index is proved by it. Rule: [constitution § 39](constitution.md#39-the-demo). Checked as UPS-QA-70..73 in [QUALITY.md](specs/QUALITY.md#demo).

A document that says "this command prints a table" is true on the day it is written. A demo that runs the command says what it prints now. So the fleet writes the story once, runs it, and lets the documents and the evidence come out of the run.

<!-- demo:summary -->

136 features and 12 foundations: 32 commands run, 49 scenarios walked in a browser, 170 test files run. Recorded 2026-12-27 at commit [`de509b2`](https://github.com/bamr87/bamr87/commit/de509b218f06ea4caaea7f62a19cc8de3fdc4b57) in a throwaway container (`mcr.microsoft.com/playwright:v1.66.1-noble`, Python 3.12.3, Node 26.15.1) with no network and no credential. [Take the tour](demo/README.md), or [watch it](https://bamr87.github.io/bamr87/demo/).

<!-- /demo -->

## The parts

| Part | Hub | Fleet repo | Who writes it |
| --- | --- | --- | --- |
| The story: foundations, chapters, scenes | [`docs/demo/demo.yml`](demo/demo.yml) | `demo/demo.yml` | a person or an agent, by hand |
| The record: what every scene printed and showed | [`_data/demo.json`](../_data/demo.json) | `demo/demo.json` | `demo run --write` |
| The pictures | `docs/demo/media/` | `demo/media/` | `demo run --write` |
| The tour: the record as a document | [`docs/demo/README.md`](demo/README.md) | `demo/README.md` | `demo run --write`, `demo render --write` |
| Quotes of a scene in any other document | anywhere | anywhere | the same two commands |
| The page | [/demo](https://bamr87.github.io/bamr87/demo/) | the hub's page links to each repo's tour | the site's build |

The tool is [`tools/demo.py`](../tools/demo.py), and the sandbox is [`tools/demo_sandbox.py`](../tools/demo_sandbox.py). Both run from the hub against any repo.

## Everything is in it

The check fails unless both of these hold. There is no list of exceptions.

- **Every foundation is shown by a scene.** The foundations are the repo's architecture: what it is built on, where that lives, and what each part needs from the others. The drawing in the tour is made from them.
- **Every implemented feature is shown.** A feature that a scene names is shown there. For any other, the run walks the feature's own scenarios in a browser and runs its own tests. A feature with neither fails the check until somebody writes a scene, a scenario or a test for it. A test entry that only says `na:` does not count.

The record says how each feature was shown, from the most to the least a viewer can see: **seen** in the browser, **run** in the terminal, or **tested**. A scene or a test that failed is recorded as failed and shown that way.

## Writing a scene

```yaml
chapters:
  - id: one-change
    title: One change, from the registry to every surface
    scenes:
      - id: change-the-registry
        title: Change one line
        say: The gate notices that the README no longer says the same thing, and fails.
        run:
          - sed -i 's/old/new/' _data/projects.yml && git diff -U0 _data/projects.yml
          - cmd: tools/check-drift.sh | grep -A2 '^(b)'
            expect: { contains: [stale] }
        features: [HUB-008]
        foundations: [registries, gates]
```

- A scene does one or more of three things: `run` a command, walk a `scenario`, or run a `test`. A command may say what to `expect`: an `exit` code (0 when it does not say) and text the output `contains`. `lines: 12` shows the first twelve lines and counts the rest; do not pipe through `head`, which stops the program in the middle.
- `say` is what the viewer should notice, in a sentence or two. It is the caption on the page and the text in the tour.
- Scenes run in order in one clone, so a scene that changes a file puts it back.
- Changing the wording does not need a new recording, only `demo render --write`. Changing what a scene does needs one, and the check says so.

Show the thing itself. A good scene fits on one screen and would make sense to somebody who has never seen the repo.

## The sandbox

`demo run` clones the commit at HEAD into a throwaway folder and works on the clone, in a container (Podman or Docker) that has no capability, no variable of the caller's environment and no other folder of the machine.

1. **Setup**, with a network. It installs what the repo needs and builds the app. Nothing is recorded.
2. **Scenes**, in a new container with no network at all. Commands run on a real pseudo-terminal, scenarios in a real browser and tests beside them.

`sandbox:` in the manifest says what this repo needs: more apt `packages`, its own `setup` commands in place of the default install, and `services`, programs that run while the scenes do (`start`, and the `ready` address that answers once it is up).

There is no way to record outside the container, and no setting that gives a scene a network. Before anything is written, the record is searched for anything shaped like a credential and for paths of the machine it ran on, and a match stops the write.

Terminal recordings are [asciicast v2](https://docs.asciinema.org/manual/asciicast/v2/), so `asciinema play` and any player of that format can show one. Long output is cut and the cut is counted.

## Quoting the demo in a document

Put the two comments in any Markdown file, and `demo render --write` fills in what stands between them. The check fails when the quote is not what the record says.

```markdown
<!-- demo:scene change-the-registry -->
<!-- /demo -->
```

| Comment | What it becomes |
| --- | --- |
| `demo:scene <id>` | the scene's commands with what they printed, or its pictures, and a link to it in the tour |
| `demo:foundations` | the architecture, as a drawing and a table |
| `demo:summary` | how much the demo covers, when it was recorded, and the link to it |

Use one wherever a document would otherwise paste output or a screenshot by hand.

## Commands

| Command | What it does |
| --- | --- |
| `tools/dash demo check [path]` | the manifest, what is missing from it, the record, and every document generated from it |
| `tools/dash demo plan [path]` | what a run would do |
| `tools/dash demo run [path] --write` | record everything and update the record and the documents. `--only <scene or feature ids>` records those and keeps the rest, and `--since <commit>` picks the ones that changed |
| `tools/dash demo run [path] --worktree` | record the uncommitted files too, to try a scene. It cannot be combined with `--write` |
| `tools/dash demo render [path] --write` | regenerate the documents from the record |
| `tools/dash demo init [path] --write` | a first manifest for a repo that has none |

A record is of a commit, so commit first, then record, then commit the record.

## In CI and across the fleet

[`fleet-demo.yml`](../.github/workflows/fleet-demo.yml) is the reusable workflow. It checks the manifest, records the demo in the same sandbox and uploads the result as the `demo-bundle` artifact. A pull request records only the scenes and features it changed (`demo run --since`), and a manual run records everything. It never commits. It is advisory until a repo sets `gate: true`.

```yaml
jobs:
  demo:
    uses: bamr87/bamr87/.github/workflows/fleet-demo.yml@v2
    with: { gate: false }
```

The workflow takes the tooling and the sandbox from its own commit, so the tag a caller pins is the only version it names.

A repo can call it from the first `v2` release that carries it. The kit seeds this caller from then on and not before, because a caller pinned to a tag without the file fails at startup ([WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md)).

The kit is [`templates/demo/`](../templates/demo/README.md), and `tools/fanout.sh --kit demo --target <repo>` opens the pull request that adopts it. Every tier carries it.

The four conformance rules report as warnings (`rollout: warn` in [`QUALITY.contract.yml`](specs/QUALITY.contract.yml)) until the fleet has adopted the kit. The hub is held to them now, by drift check (x).

## What was adopted and what was built

|  |  |
| --- | --- |
| **Adopted** | asciicast v2 as the recording format · Playwright, through the verify kit's runner · xterm.js, already the console's terminal, as the player |
| **Read, not adopted** | [VHS](https://github.com/charmbracelet/vhs) draws terminals to GIF and needs ttyd and ffmpeg; a picture of text cannot be searched, copied or checked · [Runme](https://github.com/runmedev/runme) runs the commands in a document, which makes the document the source; here the run is · [asciinema-player](https://github.com/asciinema/asciinema-player) is a WebAssembly module, which the site's content policy does not allow |
| **Built** | the join: one story over scenarios, tests and commands, its coverage of the feature index, and the documents drawn from the record |
