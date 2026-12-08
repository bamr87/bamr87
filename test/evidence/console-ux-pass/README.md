# Console UX pass and the UX harness — evidence

> **Features:** `HUB-NEW:console-ux-pass` and `HUB-NEW:ux-harness` (`features/features.d/`) · **Scenario:** [`test/verify/scenarios/console-ux-pass.yml`](../../verify/scenarios/console-ux-pass.yml) for the public build, run by `verify.yml` on the pull request (not run locally) · **Console pass:** before and after screenshots from a running console, and the UX harness's audit of all 48 nav pages before and after · **Not verified:** the scenario on the public build (CI runs it); a model's answer (nothing here calls one) · 2026-12-02.

What changed for a person: the console now says what its signals, its health verdict, its switch map and the PR queue's green drafts are really waiting on, and its pages and controls name themselves plainly. What changed for an agent: a UX harness it can call (`ux_audit`, `ux_hmr`, `ux_history`, `ux_dev`) that judges every page against [`docs/specs/FRONTEND.contract.yml`](../../../docs/specs/FRONTEND.contract.yml) and lets it improve a page while a person watches.

## How it was run

*Before* is the console the maintainer runs (`:4001`, `main`'s build, commit e276b65d). *After* is this branch's page on the harness's dev server (`tools/dash ux serve`, `:5173`), against the same console's API, so both read the same data. Headless Chromium at 1335×954. Most of these changes were made while the maintainer watched them land in a paired tab.

| Image | What to look at |
| --- | --- |
| `before-overview-strip.png` / `after-overview-strip.png` | Signals: before, **132d old · oldest input: engagements** (a hand-kept file); after, **9.9d old: 6 of 8 regenerated signals** with their names, and *kept by hand: engagements 132d* on its own line |
| `before-overview-health.png` / `after-overview-health.png` | Health: after, the **judged 9.9d ago** pill, the sentence saying the scorecard and trip wires describe 2026-11-22, **Recompute health**, and the scorecard's date in orange |
| `before-switches.png` / `after-switches.png` | Switches: after, the banner *_data/fleet.yml has uncommitted changes in this checkout*, and the two flips it may hold: `hub/fleet-pm` and `hub/stargazer`, set on 2026-12-01 by bamr87, reason "test" |
| `before-prs-author.png` / `after-prs-author.png` | PR queue, *With their author*: after, under each row what its author owes (#1057: *1 unticked task … Manual verification completed*), and **Plan: mark 3 ready**, which leaves out the two drafts whose titles say they are unfinished |
| `before-config.png` / `after-config.png` | Config: before, the heading **harnesses: Harnesses — the fleet deployment contract** and the breadcrumb `harnesses:`; after, **Harnesses — the fleet deployment contract** with the key as a badge, and the breadcrumb *Config / Harnesses* |

## The audit, before and after

[`audit-first-run.md`](audit-first-run.md) is the harness's first full walk, before the fixes and before its own filters: 48 pages, **4 critical, 19 warning**. Its four critical findings were requests the walker cancelled itself by moving on, so they were the harness's mistakes, not the console's. [`audit-after.md`](audit-after.md) is the last full walk, with the contract's verdicts: **0 critical, 5 warning**. Three of those five were then fixed and re-checked (the Health page's dev-only frame errors, the GitHub avatar's alt text); the rest are open:

- `/desktop`: no top heading and no `<main>` landmark (UPS-FE-10). The Desktop is a full-screen OS shell, so whether it carries the console's landmarks is a design call.
- `/features`: 10.4 screens tall (UX-ORG-01). It needs paging or folding, which is a design call.
- the Fleet (13) and Harnesses (10) nav sections are over the contract's 9 (UX-NAV-02). Regrouping changes the keyboard map, so it's a design call.
- 15 page modules still reload the tab on edit (UX-DEV-01, `tools/dash ux hmr`).

## The harness's own evaluation

`tools/dash ux eval` on this branch scores 31 of 31 labelled rows right, with precision and recall at 100% for every check. The rows come from that day: each fix's before and after, every false positive the first run reported, and the lint's own miss. That miss was `KIND_TEXT`, an ALL_CAPS export the first lint called safe, caught when the dev server's log reported a reload. `node --test tools/console/ux/ux.test.mjs` passes 15 of 15, and `tools/console/test_ux_harness.py` passes its MCP and wiring tests.
