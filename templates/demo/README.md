# templates/demo/ — the demo kit

> One end-to-end demo per repo, recorded in a sandbox, that its documents and evidence come from ([constitution § 39](../../docs/constitution.md#39-the-demo)).

The standard, how to write a scene and every command are in [docs/DEMO.md](../../docs/DEMO.md). This folder is what a repo receives and what the sandbox is built from.

| File | Role |
| --- | --- |
| `demo.template.yml` | The head of `demo/demo.yml`. `tools/demo.py init` completes it from the repo's README, folders and test command |
| `Dockerfile` | The sandbox: Playwright's image with Python, a C toolchain and a few shell tools. Built from the hub, never copied into a repo |
| `VERSION` | The kit version |
| `test_demo_kit.py` | Contract test (`python3 templates/demo/test_demo_kit.py`) |

## Adopting it

```bash
tools/fanout.sh --kit demo --target <repo>            # dry run: what the pull request would hold
tools/fanout.sh --kit demo --target <repo> --apply    # opens it
```

The drafted manifest is valid, and it is a start: it names the repo's folders as its foundations and runs its test command as the only scene. Replace each `TODO`, add the scenes that show what the repo is for, commit, and then record it.

```bash
python3 <hub>/tools/demo.py check .
python3 <hub>/tools/demo.py run . --write
```

The caller of the reusable [`fleet-demo.yml`](../../.github/workflows/fleet-demo.yml) joins the kit in the release after `v2` carries that workflow, because a kit pins only a tag that holds its target ([WORKFLOW-VERSIONING.md](../../docs/WORKFLOW-VERSIONING.md)). Fan the kit out after that, so each repo gets one pull request and not two.

Every tier carries the kit, `experiment` included (§ 36.5). A repo with no feature index and no verify kit can adopt it: its scenes are commands and tests.
