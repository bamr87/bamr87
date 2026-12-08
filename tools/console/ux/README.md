# tools/console/ux — the UX harness

The runtime half of the fleet's UX harness ([docs/UX-HARNESS.md](../../../docs/UX-HARNESS.md)): it holds a rendered web UI to the fleet's UX contract, [`docs/specs/FRONTEND.contract.yml`](../../../docs/specs/FRONTEND.contract.yml), and lets an agent and a person improve it together while they watch. The `ux-audit` kit ([`templates/ux-audit/`](../../../templates/ux-audit/README.md)) checks a repo's source (R1–R13) and collects axe evidence; this checks what a person meets on the page: can they tell where they are, is the page's point reachable, does every control say what it does.

It was built on 2026-12-02 from a session that improved the Harness Console by walking a paired page by hand. Every rule here began as something that walk found, and every filter as something it got wrong.

## The contract

[`docs/specs/FRONTEND.contract.yml`](../../../docs/specs/FRONTEND.contract.yml) is the source: **norms** (the adopted `UPS-FE-*` rows of `docs/specs/FRONTEND.md`, and proposed `UX-*` ones no spec row states yet), the **checks** that evaluate each, the **limits** those checks use, and the user **stories** each norm protects. Every audit gives each norm a verdict (`pass`, `warn` while it carries `rollout: warn`, `fail` once it gates, `unverified` when none of its checks ran) and each story the worst verdict of its norms. A proposed norm reaches `docs/specs/FRONTEND.md` through the direction side (constitution § 28), never through this directory.

The checks are DOM reads, so they apply to any stack: the console (React), a Jekyll site, a Django template.

| Category | Checks |
| --- | --- |
| navigation | `page-crashed`, `unreachable`, `api-failed`, `no-h1`, `many-h1`, `title-mismatch` (the heading and the nav name the page differently, with no breadcrumb tying them), `code-in-heading`, `main-landmark`, `duplicate-label`, `item-named-as-section` |
| organization | `long-page`, `dense`, `stuck-loading`, `slow`, `heading-skip`, `section-size`, `layout-drift` (a title, header gap or section title unlike most of the app's pages) |
| ui | `unnamed-controls`, `same-choice-label` (two choices that read the same and name nothing), `image-no-alt`, `overflow-x`, `crushed-text` (a word stacked a letter or two per line), `text-spill` (text drawn outside its own bordered box), `console-errors` |
| dev | `hmr-reload` (a page module whose edit reloads the tab) |

## Layouts and pictures

`tools/dash ux audit --viewport all --shots` judges each page at a desktop's width, with the docked assistant's 400px taken from it, and at a phone's, and writes `gallery.html`: every page whole, in each layout, the ones with findings first. The assistant's layout sets the variable the shell sets when the dock opens, so nothing is clicked and no session starts. The second and third layouts are judged only on what a width can break (`overflow-x`, `crushed-text`, `text-spill`, a crash).

They exist because of 2026-12-07. The Config page had stacked six keys a letter per line for six weeks. The audit had passed it, since the page did not scroll sideways and was 2.4 screens tall, and the evidence picture of it stopped at the first screen, about 100px above the damage. **Look at the gallery before saying a page is fine**: the checks read geometry, not taste. `console-web.yml` runs the same audit over the public build and keeps the gallery as the `ux-gallery` artifact.

## Three planes

**Audit.** `tools/dash ux audit` (or the fleet MCP tool `ux_audit`) opens every page the nav declares in headless Chromium, never clicks or types, and returns the findings ranked worst first with the norm and story verdicts. `--only /a,/b` (`routes=`) re-checks the pages you changed in seconds. Against a Vite dev server it reads the nav from `src/nav.ts` and runs the hot-swap lint over the source; against a built console it reads the nav from the source; against any other site it follows the links in its header and nav landmarks. The Terminal page is never opened (it starts a shell).

**Live.** `tools/dash ux serve` runs the console page from this checkout on a dev server (:5173) against the running console's API. The person opens it and pairs it with a Claude Code session from the assistant dock; the session sees the page (`page_snapshot`), moves it (`page_navigate`) and points at things (`page_highlight`), and every edit it saves lands in the person's tab without a reload. A module that exports anything but components cannot be hot-swapped, so its edit reloads the tab and ends the pairing: `tools/dash ux hmr` (`ux_hmr`) lists those, and the skill [`.claude/skills/ux-evolve/`](../../../.claude/skills/ux-evolve/SKILL.md) batches them.

**Walk.** `tools/dash ux walk` is the audit's functional half: it USES every page the nav declares, and with `--apps` every repo the app portal lists at `/apps/<id>`. On each page it selects every tab, opens and closes every disclosure and types into a filter field, then reports whether the page loaded, whether a script threw, whether it shows an error on arrival or after a control, whether one of its own requests failed, and whether each control responded (a tab becomes selected, a disclosure expands). It changes nothing: it touches only those three kinds of control, never one inside a dialog, the nav or the header, and never one without a name or whose name says it acts (apply, run, start, delete, merge…; `ACTS` in `walk.mjs`), and it never presses a plain button, submits, presses Enter or follows a link. A name cannot prove that, so the browser also blocks every request that is not a GET, HEAD or OPTIONS, and the page that tried one fails with the control that caused it (a warning when it came from a framed page of another origin: Kibana and Grafana read with POST, so they look empty during a walk). `--headed` runs it in a visible browser on the desktop at a pace a person can follow (`--slow MS`, 350 by default), with a badge saying what it is doing; headless is the default, for a gate or a schedule. Each run writes `report.json` and `summary.md` under the harness's cache and a line to `walk-history.jsonl`; exit 1 when a page failed, 2 when there was nothing to walk (no nav, or `--apps` and no readable app list). Which control to touch next is one function, `policy`, so a local model choosing from the page's accessibility snapshot can replace the fixed order (roadmap `local-llm-ui-explorer`).

**Observe.** Every audit appends a line to `history.jsonl` (when, what it walked, its counts, every norm's and story's verdict, the findings' signatures): `tools/dash ux history` (`ux_history`) shows what is new and what got fixed since the last run of the same audit. The dev server's log is the live loop's record: `tools/dash ux dev` (`ux_dev`) says whether each recent edit hot-swapped or reloaded.

Everything the harness keeps is under `$HOME/.cache/fleet-ux` (`FLEET_UX_HOME`): its Playwright install (`tools/dash ux setup`), the reports, the history, the contract as JSON, the dev server's log. Not `XDG_CACHE_HOME`: a Flatpak sandbox points that inside itself, while the audit runs on the host. The MCP tools find Node on `PATH`, through `FLEET_UX_NODE`, or, inside a Flatpak sandbox (an editor's own), on the host through `flatpak-spawn --host`.

## How it is evaluated

- `tools/dash ux eval` scores the rules against labelled pages ([`evals/cases.json`](evals/cases.json)): before/after pairs of the fixes the first session made, the false positives its first run reported (requests the walker cancelled itself, a probe's refused connection, a framed tool's own CSP, a profile page headlined with copy), the noise filters and the lint. Precision and recall per check must stay at 100%; `ux.test.mjs` holds it.
- `node --test tools/console/ux/ux.test.mjs` (run by [`../test_ux_harness.py`](../test_ux_harness.py) in python-tests and by `console-web.yml`): the rules, the contract held to the rules (every check it names exists; every check belongs to a norm; every adopted id is a row of `docs/specs/FRONTEND.md`; every norm still `rollout: warn`), the walker's helpers and the history.
- The MCP tools are tested on a stubbed process runner in `../test_ux_harness.py`, and `../test_mcp_aci.py` lints what a model is told about them.
