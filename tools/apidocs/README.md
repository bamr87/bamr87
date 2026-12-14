# tools/apidocs — the Python API reference

> The hub's Python API, generated from its source by Sphinx and read in the console's Docs page beside every other piece of the hub's documentation.

Reference that can be derived from source is generated, never written ([UPS-DOC-05](../../docs/specs/DOCS.md)), and [docs/DOCS-SYSTEM.md](../../docs/DOCS-SYSTEM.md) gives Sphinx that job for Python: library reference from docstrings. The output is not a site of its own. Sphinx's JSON builder writes one page per module, and the console's **Docs** page (Operate → Docs, `/documentation/api/python`) renders those pages with the hub's other documents, on a running console and in the public build alike ([tools/console/hub_docs.py](../console/hub_docs.py), [api_reference.py](../console/api_reference.py)). The public site stays one site, the console (constitution § 14). The console's HTTP API is documented beside it from its own OpenAPI document, by `api_reference.py`, with nothing built here.

## What it covers

Every non-test Python module of the hub's own code: `tools/` (the scripts, the console, fleetcore, jev, weekly, the TUI, this tool) and `.github/scripts/dash-gen/`. They are documented as the packages `tools` and `dash_gen`. A file whose name Python cannot import is listed under the name it could be: `tools/gen-catalog.py` is `tools.gen_catalog`. A folder without an `__init__.py` gets one for the build, and its docstring is the summary line of the folder's README. The kits' code under `templates/` is left out, because it is seeded into other repositories and documented there. So are the submodules, the page's own sources (`tools/console/web/`), tests and migrations, and any file a glob in the root `.siteignore` matches (constitution § 14.2, the same rule and the same reading of that file as the Docs page's).

Each page shows a module's docstring, its public classes, functions and constants, each with its signature and a `[source]` link to its exact lines on GitHub at the commit the reference was built from. Private names (`_helper`), dunder methods and names a module only re-exports are left out.

[sphinx-autoapi](https://github.com/readthedocs/sphinx-autoapi) reads the files statically: nothing is imported. Documenting a module therefore never runs its import-time code (the console's `app.py` starts a job manager on import) and needs none of its dependencies.

## Build it

```bash
pip install -r tools/apidocs/requirements.txt     # Sphinx, sphinx-autoapi (and FastAPI, for the HTTP reference)
python3 tools/apidocs/build.py                     # → .fleet/apidocs/ (about a minute for the whole hub)
python3 tools/apidocs/build.py --if-stale          # nothing to do when no source changed
python3 tools/apidocs/build.py --out DIR --json    # elsewhere; print the manifest's summary
```

It runs by itself in two places:

- **A console** (`tools/console/run.sh`) rebuilds it in the background at start when a source changed, so the console starts at once and the reference appears when Sphinx finishes. `CONSOLE_SKIP_APIDOCS=1` skips it. The console's requirements include this file's.
- **The public build** (`tools/console/build-pages.sh`) builds it into `HUB_APIDOCS_DIR` before the snapshot. `build-dash.yml` installs these requirements first. The second build of a run (the bash-365 site) finds it current. Without Sphinx (exit 3) the site is built without the reference and says so; a failed build fails the site build.

Until it has been built, the Docs page's API reference section says that it is missing and how to build it.

## Output

`HUB_APIDOCS_DIR` (default `.fleet/apidocs/`, gitignored):

| Path | What |
| --- | --- |
| `pages-<stamp>/<docname>.fjson` | Sphinx's JSON builder: each page's `title` and `body` (HTML) and Sphinx's navigation. The Docs page reads the body, its links rewritten to its own routes (`api_reference.rewrite_links`). Sphinx's own state (`environment.pickle`, `_sources/`, `_static/`) is removed after the build. Each build writes a new folder, then swaps `manifest.json` to name it (`os.replace`) and only then removes the older folders, so a console reading the reference during a background rebuild never meets a manifest whose pages are gone; a page that disappears between two reads is a 404, never a 500. A failed build leaves no folder behind. |
| `manifest.json` | `apidocs/v1`: when it was built, from which commit, the source hash `--if-stale` compares, the folder of its pages (`pages_dir`), the Sphinx and autoapi versions, the warning count, the module → file map, and one row per page (docname, title, summary, words, module, kind, source). |
| `build.log` | Sphinx's warnings. The hub's docstrings are prose rather than reStructuredText, so the noisiest kinds are suppressed in `conf.py`. None fails the build. |

## Notes

- Sphinx 9 marks a property the JSON builder uses (`sphinxcontrib-serializinghtml`) for removal in Sphinx 11. The always-latest policy will surface that the day it happens: `tools/test_apidocs.py` runs a real build on a scratch tree.
- Tests: `python3 tools/test_apidocs.py` covers the plan, the source hash, staging and the `[source]` lines, plus a real build when Sphinx is installed. The Docs page's side is tested by `tools/console/test_api_reference.py` and `tools/console/test_pages.py`.
