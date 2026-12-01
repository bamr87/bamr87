# templates/instance — the fleet instance kit

The skeleton of a **fleet instance** ([ADR 0011](../../docs/adr/0011-one-framework-many-instances.md)): an owner's own control plane, built from this framework and kept aligned with it. For an organization the instance is its `.github` repository (decision 7), which is also where GitHub reads its profile.

`tools/dash init --owner <owner>` writes it (a dry run unless `--write`); `tools/dash upgrade` moves it forward when this kit changes. Both live in [`tools/instance_kit.py`](../../tools/instance_kit.py).

## What an instance holds

| File | Owner | Kit file |
| --- | --- | --- |
| `_data/projects.yml` | the instance (seeded from the framework's rows for the owner) | — |
| `_data/fleet.yml` | the instance: the settings **overlay**, with `framework: {repo, ref, kit}` | — |
| `_data/profile.yml` | the instance: the identity the console shows | — |
| `README.md` | the instance (seeded once) | `README.instance.md` |
| `profile/README.md` | the instance, except its `AUTO:projects` span, which `upgrade` regenerates from the registry | `profile.README.md` |
| `.github/workflows/instance-check.yml` | **the kit** (`upgrade` replaces an untouched copy) | `instance-check.yml` |
| `.gitignore` | **the kit** | `gitignore` |

Placeholders: `__KIT_VERSION__`, `__FRAMEWORK_REPO__`, `__FRAMEWORK_REF__`, `__OWNER__`, `__INSTANCE_REPO__`, `__NAME__`, `__TAGLINE__`, `__LINKS__`. The answers are recorded in the instance's `framework:` block and its identity files, so `upgrade` can re-render exactly what a version seeded.

## How the framework and its instances stay aligned

Each side catches the drift it can cause:

- **The instance checks itself.** The seeded `instance-check.yml` calls the reusable [`instance-check.yml`](../../.github/workflows/instance-check.yml) at the framework tag it pins, weekly and on every pull request. It runs `fleetcore.instance check`, which reports:
  - settings the framework doesn't declare, such as a typo or a key it retired;
  - registry rows that are malformed, or that disagree with the framework's own row for the same repository while both list it;
  - an identity that names no owner;
  - a skeleton older than this kit (`kit-behind`).
- **The framework checks what it generates.** [`tools/test_instance_kit.py`](../../tools/test_instance_kit.py) runs `init` into a temporary directory and requires `check` to come back clean. A framework change that would break a fresh instance therefore fails in the framework's own CI, before any instance pins it.
- **Upgrades are mechanical, edits are explicit.** `upgrade` replaces a kit-managed file only when it is byte-identical to what the recorded kit version seeded, re-rendered from the recorded answers. A hand-edited copy is named and skipped, the same rule every kit in this directory follows. Moving `framework.ref` to a new major is the owner's decision (`--ref vN`).

## Changing the kit

1. Copy the managed files as they are to `archive/<current version>/` first, so `upgrade` can still recognise copies seeded from it.
2. Edit the files, bump `VERSION`, and add a `changelog` line.
3. `python3 tools/test_instance_kit.py`.

**Pins follow the tag** ([docs/WORKFLOW-VERSIONING.md](../../docs/WORKFLOW-VERSIONING.md#pins-resolve-before-they-ship)). The seeded caller pins `instance-check.yml@<ref>`, so a new or changed reusable workflow reaches instances only once a release carrying it moves their tag. An instance seeded before that release fails at startup until it does.
