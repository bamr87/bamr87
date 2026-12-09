# LINTING — who formats and checks what

> One owner per file type, one config file per tool, the same hooks on a laptop and in CI, and a kit that carries the same setup to every fleet repo. Standard: [`specs/QUALITY.md`](specs/QUALITY.md) UPS-QA-01..06.

| | |
| --- | --- |
| **Hooks** | [`.pre-commit-config.yaml`](../.pre-commit-config.yaml): `pre-commit install` once per clone, `pre-commit run --all-files` for the whole tree |
| **CI, hub** | [`.github/workflows/lint.yml`](../.github/workflows/lint.yml): every hook on the files a pull request changes, through [`tools/lint_report.py`](../tools/lint_report.py); never pushes; a defect fails the job only when `vars.LINT_GATE` is `true` |
| **CI, fleet** | [`standard-ci.yml`](../.github/workflows/standard-ci.yml) input `lint`: `report` (default), `gate` or `off`; runs wherever a `.pre-commit-config.yaml` exists |
| **Kit** | [`templates/lint/`](../templates/lint/): `tools/fanout.sh --kit lint --target <name\|all>` (dry run by default) |
| **Tests** | `python3 tools/test_lint_config.py` · `python3 tools/test_lint_report.py` · `python3 templates/lint/test_lint_kit.py` |

## Who owns which file type

Two tools that both rewrite a file can never both pass, so each file type has exactly one formatter, and a linter beside it only where the linter finds defects the formatter cannot.

| Files | Formatter | Linter | Config |
| --- | --- | --- | --- |
| JS, TS, CSS, JSON | Prettier 3 (npm, pinned in the hook) | ESLint flat config where a package has one (UPS-QA-03) | [`.prettierrc`](../.prettierrc), [`.prettierignore`](../.prettierignore) |
| Python | `ruff format` (fleet standard; not a hub hook yet, see [debt](#paying-down-format-debt)) | `ruff check` | [`ruff.toml`](../ruff.toml) |
| Markdown | [`tools/unwrap-prose.py`](../tools/unwrap-prose.py): one paragraph per line | markdownlint-cli2, check only | [`.markdownlint-cli2.jsonc`](../.markdownlint-cli2.jsonc) |
| YAML | none | yamllint; workflows also actionlint (with shellcheck on `run:` blocks) | [`.yamllint.yml`](../.yamllint.yml) |
| Shell | none (shfmt is optional) | shellcheck, `--severity=warning` | the hook's arguments |
| Any text file | trailing whitespace, final newline, LF endings | merge markers, large files, private keys, JSON and TOML that parse | the hooks' arguments |
| Indentation, charset | your editor | none | [`.editorconfig`](../.editorconfig), the fleet copy (UPS-REPO-17) |

### Why Prettier does not format Markdown, YAML or HTML

- **Markdown.** Prettier's Markdown printer treats `{{ … }}` as Liquid. In a sentence such as `` a `${{ steps.x.outputs.y }}` render with `Z` `` it deletes the spaces on both sides of the inline code. Nearly every hub doc quotes a GitHub Actions expression, and half the fleet is Jekyll, so the formatter that was meant to tidy the text changed what it said. Prose shape belongs to `unwrap-prose.py`, which joins wrapped lines and touches nothing else; structure belongs to markdownlint.
- **YAML.** The registries (`_data/fleet.yml`, `_data/projects.yml`) and the workflows are aligned by hand: trailing comments in a column, an `if:` folded over three lines, a flow map on one. Prettier collapses all of it (1,503 changed lines in `fleet.yml` alone). The committed snapshots are written by PyYAML and would never match. And a kit-seeded workflow has to stay byte-identical to its kit, or `fanout.sh --upgrade` stops recognising it. yamllint finds what matters in YAML (a file that does not parse, a duplicated key, a stray boolean) and changes nothing.
- **HTML.** The HTML here is Liquid and Django templates. Prettier fails to parse them.

Markdownlint runs **without `--fix`**. Its fixes for emphasis style, spaces in code spans and a `#` at the start of a line turned `#905 was merged` into a heading and joined `_layouts/, _includes/` into one word in a trial run; those rules are off, and the remaining ones report.

## Running it

```bash
pre-commit install                                   # once per clone; tools/setup.sh does it
pre-commit run --all-files                           # the whole tree (green on main)
pre-commit run --from-ref origin/main --to-ref HEAD  # what your branch changed
pre-commit run ruff-check --files tools/x.py         # one hook, some files
```

`tools/install-prose-hook.sh` sets a global `core.hooksPath`, and pre-commit refuses to install while that is set. The two compose, because the global hook forwards to each repo's own `.git/hooks/pre-commit`: install with `GIT_CONFIG_GLOBAL=/dev/null pre-commit install` (what `tools/setup.sh` does), and a commit runs the prose fix first and the hooks after it. `bash tools/audit-git-hooks.sh` says which hook manager is live in a clone.

VS Code follows the same split: Prettier is the default formatter for JS, TS, CSS and JSON and honours `.prettierignore`, Ruff for Python, markdownlint for Markdown, and YAML formatting is off ([`.vscode/settings.json`](../.vscode/settings.json)).

## In CI

`lint.yml` runs on every pull request. It lists the changed files through the API, checks out the head commit, and hands the list to `tools/lint_report.py`, which runs each hook in `.pre-commit-config.yaml` on its own and sorts the result by what the hook left behind:

| Result | Meaning | What happens |
| --- | --- | --- |
| **format** | The hook rewrote a file (Prettier, `ruff --fix`, whitespace) | One `fleet-findings` line per place, severity `warning`. The job stays green. |
| **defect** | The hook failed and rewrote nothing, or still fails after its own fix | One finding per `path:line` the tool printed, severity `error`. Fails the job only when `vars.LINT_GATE` is `true`. |
| **error** | The hook's environment did not install | A warning; lint is skipped for that hook. |

`pr-review.yml` posts each finding inline when the pull request added that line, and the job summary lists every file. The file each hook rewrote is put back before the next hook runs, so each one reads the pull request's own bytes.

It never pushes a fix. Every automated pull request is authored as the maintainer (`FLEET_TOKEN`), so a push-back cannot tell a bot's branch from a person's, and a pushed commit breaks Dependabot's rebases and the JEV ratify guard. `unwrap-prose` is skipped there because `markdown-oneline.yml` runs it and does push its own repair. The hook list is read from the config, so a hook added there is covered in CI the same day.

`LINT_GATE` starts off: the hub's rule for new enforcement is to report first. With `pre-commit run --all-files` green on `main`, every defect the job reports was introduced by the pull request it reports on, so turning the gate on is one repository variable.

## Skipping a path

Put the path in the ignore list of the tool that would touch it, with the reason. Never in a hook's arguments: a second list drifts from the first.

| Path is | Add it to |
| --- | --- |
| Vendored from upstream | all of them: the top-level `exclude:` in `.pre-commit-config.yaml`, `.prettierignore`, `ruff.toml` `extend-exclude`, `.markdownlint-cli2.jsonc` `ignores`, `.yamllint.yml` `ignore` |
| Generated or machine-written | the tool that would rewrite it: `.prettierignore` for JSON, `.markdownlint-cli2.jsonc` for Markdown |
| A kit payload (`templates/`) | already ignored whole: its bytes change only with a kit version bump that archives the outgoing shape |
| Captured output (`test/evidence/`, fixtures) | the `&captured` pattern on the whitespace hooks |

`tools/test_lint_config.py` fails when a vendored path is missing from any tool, when a hook's `files:` or `exclude:` matches no tracked file, and when the kit's pins or rule sets differ from the hub's.

## Paying down format debt

Format debt is code a formatter owns by type but has never formatted. A pre-commit hook rewrites the whole file, so debt left in scope lands as a large unrelated diff in whichever pull request next touches the file. Debt is therefore listed, not left: `.prettierignore` names each directory under "format debt", and `ruff.toml` names each rule family not yet selected.

To pay one down, open a pull request that does nothing else:

```bash
npx prettier@3.10.2 --write tools/console && git commit -am 'style: format tools/console with Prettier'
ruff check --select I --fix . && git commit -am 'style(python): sort imports'
```

Delete the directory's line from `.prettierignore` (or add the rule to `select`) in the same pull request, run the tests for what was formatted, and merge it while few open pull requests touch those files.

Open at 2026-12-09:

| Debt | Size | Decision it waits on |
| --- | --- | --- |
| `tools/console/` (Prettier) | 250 files, +36,670 −7,388 lines | Whether the console keeps its dense style (lines of 150 to 250 columns) or adopts the fleet's width of 100. The first format is five times the current line count. |
| `.github/site-quality/` (Prettier) | 12 files, +961 −232 | Same question, small enough to go first. |
| Hub Python, `ruff format` | 428 files | Adopt per directory; UPS-QA-01 is waived for the hub until then (`.github/sdlc.yml` `deviations:`). |
| Hub Python, rules `E501`, `I`, `UP`, `B` | 2,823 · 107 · 387 · 184 findings | One rule family per pull request; `I` and most of `UP` fix themselves. |
| Markdown, `MD040` | 39 code fences with no language | Label them, then enable the rule. |

## In a fleet repo

The kit seeds configuration and reformats nothing, so its pull request is a handful of new dotfiles:

```bash
tools/fanout.sh --kit lint --target <name>          # dry run: what would be seeded
tools/fanout.sh --kit lint --target <name> --apply  # open the pull request
```

| Seeded | When | Later |
| --- | --- | --- |
| `.pre-commit-config.yaml` | always, unless the repo uses Husky | refreshed by `--upgrade` while unedited |
| `.prettierrc` | no Prettier config under any name | refreshed by `--upgrade` while unedited |
| `.markdownlint-cli2.jsonc`, `.yamllint.yml` | no config for that tool under any name | refreshed by `--upgrade` while unedited |
| `.prettierignore` | absent | the repo's own |
| `ruff.toml` | the repo has Python and configures Ruff nowhere | the repo's own |
| `.editorconfig` | absent | the hub copy (UPS-REPO-17) |

One `.pre-commit-config.yaml` fits every stack, because a hook runs only on the file types it names. The repo's `ci.yml` needs no change: the shared gate finds the config and reports. Once `pre-commit run --all-files` is clean there, the caller passes `lint: gate`:

```yaml
jobs:
  ci:
    uses: bamr87/bamr87/.github/workflows/standard-ci.yml@v2
    with:
      lint: gate
    secrets: inherit
```

A caller pinned to a major tag gets the `lint` step when that tag moves ([WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md)).

Fleet survey before the kit ([`_data/conformance.yml`](../_data/conformance.yml), 2026-11-07, 38 repos): 36 had no `.pre-commit-config.yaml` (UPS-QA-06), 11 no formatter config (UPS-QA-01), 7 Python repos no Ruff config (UPS-QA-02), 3 a missing or legacy ESLint config (UPS-QA-03), 22 no `markdown-oneline.yml` (UPS-QA-05, the prose kit's), 12 no hub `.editorconfig` (UPS-REPO-17).

## Bumping a tool

`pre-commit autoupdate` moves the `rev:` pins; the Prettier pin (`prettier@` in the hook's `additional_dependencies`) is bumped by hand. Make the same change in `templates/lint/pre-commit-config.yaml`, after copying the outgoing file to `templates/lint/archive/pre-commit-config-<version>.yaml` and raising `templates/lint/VERSION`, so deployed copies still read as machine seeds. `tools/test_lint_config.py` fails until the two files carry the same pins.

## What this replaced

Found on 2026-12-09, when `pre-commit run --all-files` rewrote 1,059 files and failed six hooks on a clean checkout of `main`:

- The Prettier hook came from `mirrors-prettier`, an archived mirror, at `v4.0.0-alpha.8`. It formatted Markdown and YAML, which is where 700 of those files were, and it corrupted inline code holding `${{ }}`.
- The markdownlint hook passed `--disable MD013 MD033 MD041` before the file names. The option takes a list, so it swallowed the names, linted nothing and passed. A second rule set sat unread in `.github/config/.markdownlint-cli2.jsonc`.
- The black and flake8 hooks were scoped to `projects/README/`, a submodule pre-commit never descends into. No linter ran on the hub's 427 Python files; Ruff found an unresolved type name, 29 unused imports and 8 dead assignments.
- `check-yaml` failed on compose's `!override` tag and on a multi-document fixture; `detect-private-key` failed on the tests that prove key redaction; shellcheck failed on two scripts.
- `prettier.yml` reported the Prettier hook's rewrites on every pull request, most of them in Markdown and YAML that no one could format without a whole-file diff.
- Twelve table rows across `AGENTS.md`, `tools/README.md` and four other files had an unescaped `|` inside a code span, which GitHub renders by dropping the cells after it.
