# verify

The hub's own agent-verification harness (kit: `templates/verify/`, standard: [`docs/VERIFICATION.md`](../../docs/VERIFICATION.md)) — how to run the dash like a user.

- `verify.yml` — run config (`verify/v1`): build + static serve of the Jekyll site, viewports, paths, agent guardrails.
- `scenarios/*.yml` — one `scenario/v1` user path per dash page, each naming its `HUB-NNN` feature.
- `runner.mjs` — rendered copy of the kit's Playwright runner (machine seed; change `templates/verify/runner.mjs` instead).
- `mcp.json` — the Playwright MCP server the verification agent drives the site with.

The `overview-story` scenario checks the scored population and queue counts across both views. The `nodes` scenario checks disabled deployment and unprobed targets separately on the published build.

Outputs land in `test/evidence/`. Run it with `tools/dash verify`. `report.json` records every screenshot path repo-relative (`test/evidence/<id>/<file>`), even when `--out` writes the bundle to a scratchpad outside the checkout; `tools/features_index.py check` fails a bundle with an absolute or `../` path.
