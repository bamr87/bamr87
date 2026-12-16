# verify

The hub's own agent-verification harness (kit: `templates/verify/`, standard: [`docs/VERIFICATION.md`](../../docs/VERIFICATION.md)) — how to run the dash like a user.

- `verify.yml` — run config (`verify/v1`): build + static serve of the Jekyll site, viewports, paths, agent guardrails.
- `scenarios/*.yml` — one `scenario/v1` user path per dash page, each naming its `HUB-NNN` feature.
- `runner.mjs` — rendered copy of the kit's Playwright runner (machine seed; change `templates/verify/runner.mjs` instead).
- `mcp.json` — the Playwright MCP server the verification agent drives the site with.
- `console.yml` and `console/` — the live Harness Console in a sandbox: a free port, a temp dir, no tokens, `claude` hidden, GitHub unreachable (the PR queue and decisions come from recorded public fixtures, refreshed with `python3 test/verify/console/seed.py capture <index> <detail>`), and a browser that reaches only loopback. `tools/dash verify console` runs every console feature as a test → `test/evidence/console-sandbox/`; `tools/dash verify console --demo` films the same scenarios as the console's narrated tour → `~/.cache/verify-demo/<repo>/` (ffmpeg with libx264 on PATH or `$VERIFY_FFMPEG`).
- `demo/` — rendered copies of the kit's demo modules (machine seed; change `templates/verify/demo/` instead).

Outputs land in `test/evidence/`. Run it with `tools/dash verify`. `report.json` records every screenshot path repo-relative (`test/evidence/<id>/<file>`), even when `--out` writes the bundle to a scratchpad outside the checkout; `tools/features_index.py check` fails a bundle with an absolute or `../` path.
