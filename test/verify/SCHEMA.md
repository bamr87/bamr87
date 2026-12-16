---
schema: "0.1"
coverage: listed
---

# SCHEMA — verify

> The hub's own agent-verification harness (kit: `templates/verify/`): how to run the dash like a user, the user scenarios both `runner.mjs` and a Claude Code pass execute, and the Playwright MCP config. Outputs go to `test/evidence/` (see root `SCHEMA.md`).

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `README.md` | file | What this directory holds and how to regenerate it | required |
| `verify.yml` | file | Run config (`verify/v1`): build + static serve of the Jekyll site with an empty baseurl, viewports, paths, agent guardrails | required |
| `runner.mjs` | file | Rendered copy of the kit's Playwright scenario runner (machine seed — refresh from `templates/verify/runner.mjs`, never hand-edit) | generated |
| `console.yml` | file | Run config (`verify/v1`) for the live Harness Console in a sandbox (`tools/dash verify console [--demo]`): `run.sh` start, the sandbox environment, and the demo's order, cards and narration | required |
| `console/` | dir | The live-console adopter: `scenarios/` (one per console feature, which are also the demo's scenes), `seed.py` and `fixtures/` (a recorded, public PR queue and decision index the sandbox serves with no GitHub call), and `frame-init.js` (the demo-only framing hook) | terminal |
| `demo/` | dir | Rendered copies of the kit's demo modules (`templates/verify/demo/`: director, recorder, music, media, stage) that `runner.mjs --demo` loads (machine seed, never hand-edited) | generated |
| `mcp.json` | file | Playwright MCP server definition the verification agent drives the site with | required |
| `scenarios/` | dir | One `scenario/v1` YAML per user path through a dash page (`id`, `feature: HUB-NNN`, steps) | terminal |
| `sites/` | dir | Scenarios for a site build of the console (`CONSOLE_SITE`, docs/CONSOLE-PAGES.md "Site builds"), which the default build cannot pass: run with `node test/verify/runner.mjs --scenarios test/verify/sites --base <the site build's URL>`, never by the default run | terminal |
| `BRIEF.md` | file | Ephemeral brief written by fleet-verify.yml for the agent pass (gitignored) | generated |
| `AGENT-REPORT.md` | file | Ephemeral report the agent pass writes; the workflow posts it (gitignored) | generated |

## Placement

- New dash page → `scenarios/<slug>.yml` naming its `HUB-NNN` feature, then link it from `docs/features/features.yml`.
- A user path that exists only in a site build → `sites/<slug>.yml`, with the build and serve commands in its header comment.
- A console feature that needs the running console (jobs, the terminal, the PR queue) → `console/scenarios/<nn>-<slug>.yml` naming its `HUB-NNN`, with a `demo:` block; list it in `console.yml` `demo.scenarios` to put it in the film.

## Forbidden

- No hand edits to `runner.mjs` — change `templates/verify/runner.mjs` (snapshot to `archive/` first) and re-render.
- No hand edits to `demo/` — change `templates/verify/demo/` (snapshot a changed module to `templates/verify/demo/archive/` first) and copy it over.
- No credentials in `console.yml` or the fixtures: the sandbox removes every token, and `seed.py capture` drops private repos.
