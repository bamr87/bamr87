---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/console/ux

> The UX harness: a runtime audit of a web UI's navigation, organization and UI against the fleet's UX contract, its history, its own evals, and the live plane an agent and a person share (README.md, docs/UX-HARNESS.md).

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `README.md` | file | What the harness is, its three planes (audit, live, observe), the functional walk, how to run each, and how it is evaluated | required |
| `audit.mjs` | file | The walker: opens every page the app's nav declares (the dev server's `src/nav.ts`, the console's source, or any site's nav links) in headless Chromium, collects facts, judges them against `docs/specs/FRONTEND.contract.yml`, scores norms and stories, writes `report.json` + `summary.md` under the user cache and appends the run to `history.jsonl`; navigates only, never clicks; `dropRequest` / `noise` keep the environment's failures out of the page's | required |
| `collect.mjs` | file | The facts of one page, run inside it (headings, breadcrumbs, controls and their names, choice groups, landmarks, size, placeholders, the error banner); self-contained, no imports | required |
| `walk.mjs` | file | The functional walk (`tools/dash ux walk`): every nav page, and with `--apps` every repo's `/apps/<id>`, used — each tab selected, each disclosure opened and closed, a filter typed into, never a control that acts, a dialog, the nav or the header — headless or `--headed`; a verdict per page, `report.json`, `summary.md` and `walk-history.jsonl`; the control `policy` is the seam a local-model explorer replaces | required |
| `rules.mjs` | file | The judgement, pure: page, nav and source findings by check id, the contract's limits (`options`), each finding's norms (`tagNorms`), the verdict on every norm and story (`evaluate`), the run-to-run `trend`, ranking and the Markdown report | required |
| `hmr.mjs` | file | The hot-swap lint: `.tsx` modules exporting anything but components (Fast Refresh reloads them whole, which ends a paired session) | required |
| `history.mjs` | file | The run history from a terminal (`tools/dash ux history`): one line per run with what changed since the last run of the same key | required |
| `evals.mjs` | file | The harness's own evaluation: the rules, the noise filters and the lint over `evals/cases.json`, scored as precision and recall per check (`tools/dash ux eval`) | required |
| `evals/` | dir | `cases.json`: labelled pages from real console states (before/after pairs and known false positives), noise rows and lint rows | required |
| `ux.test.mjs` | file | `node --test`: the rules, the contract held to the rules and to `docs/specs/FRONTEND.md`, the walker's helpers, the history, and the evals at 1.0; run by `../test_ux_harness.py` | required |

## Placement

- A new check → a rule in `rules.mjs` (its id in `CHECKS`), the fact it needs in `collect.mjs`, a norm in `docs/specs/FRONTEND.contract.yml` that names it, and a labelled case in `evals/cases.json` that it must catch and one it must not.
- A false positive → fix the rule or the noise filter, and add the case that proved it to `evals/cases.json`.
- Never a click, a typed value or a submit in `audit.mjs`: the audit reads pages, it does not use them. Its output goes under the user cache (`$HOME/.cache/fleet-ux`), never into the repository.
