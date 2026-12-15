---
schema: '0.1'
coverage: listed
---

# SCHEMA — tools/apidocs

> The hub's Python API reference, generated from its source by Sphinx and rendered by the console's Docs page: the build, its Sphinx configuration and the tools it needs.

## Conventions

- The reference is generated, never written (UPS-DOC-05): nothing here is a page; the output goes to `.fleet/apidocs/` (gitignored) or `HUB_APIDOCS_DIR`.
- Nothing of the hub is imported to document it: sphinx-autoapi reads the staged source statically.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What the reference covers, how it is built and where it shows | required |
| `build.py` | file | Stages `tools/` and `.github/scripts/dash-gen/` as the packages `tools` and `dash_gen`, runs Sphinx's JSON builder with sphinx-autoapi, writes each build's pages to a new `pages-<stamp>/` and swaps `manifest.json` (`apidocs/v1`) to it; leaves out what the root `.siteignore` matches; `--if-stale` skips an unchanged tree; exit 3 without Sphinx | required |
| `conf.py` | file | The Sphinx configuration `build.py` runs: autoapi over the staged packages, the public surface only, a `[source]` link to each object's lines on GitHub (`sphinx.ext.linkcode`, found with `ast`) | required |
| `requirements.txt` | file | Always-latest: Sphinx and sphinx-autoapi (the Python reference) and FastAPI (the public build reads the console's OpenAPI document for the HTTP reference) | required |

## Placement

- A setting of the build → `conf.py`; which code is documented → `build.py` `SOURCES`, `SKIP_DIRS`, `SKIP_FILE`.
- How the Docs page lists or renders a page → `tools/console/api_reference.py` and `tools/console/hub_docs.py`, not here.
- Tests → `tools/test_apidocs.py` (the hub's test sweep runs `tools/test_*.py`).

## Forbidden

- Committing the build's output, or a hand-written page of reference.
- Importing a hub module to document it.
