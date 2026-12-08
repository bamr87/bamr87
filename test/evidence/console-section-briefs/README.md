# The assistant in every section — evidence

> **Feature:** `HUB-NEW:console-section-briefs` (`features/features.d/console-section-briefs.yml`) · **Scenario:** [`test/verify/scenarios/console-section-briefs.yml`](../../verify/scenarios/console-section-briefs.yml), for the public build, run by `verify.yml` on the pull request (not run locally) · **Console pass:** **PASS**, a real headless Chromium (Playwright 1.65) against two consoles started from this branch, 32 checks in `report-cli.json` and `report-no_cli.json` · **Not verified:** an answer from the real model (it spends, and that yes is the maintainer's); the pull request drawer's button, which needs a live pull request read (the same component, and its question is unit-tested in `assist/briefs.test.ts`) · 2026-12-01.

What a person can do after this change: on any console page, open the assistant and see the questions that page answers, and from a job, a project or a workflow page (or a pull request's drawer), press *Ask about…* to get a question about that one thing written for them. The session that answers starts from the tools that answer questions on that page. What stays theirs: the question is never sent for them, and sending asks before it spends, like every message.

## How it was run

Two consoles were started from this branch on loopback with `tools/console/run.sh`, each with its own state directory and `CONSOLE_AUTO_HEALTH=0`: `:4012` with the Claude Code CLI on its PATH, and `:4013` with `PATH=/usr/bin:/bin`, so no `claude`, which is how the console's container is built. The live console on `:4001` was not touched. The page was built from this branch (`vite build`). Each console ran one `config-show` job (read-only, $0) so a finished job page existed. A Node script drove Chromium through the pages below at 1280×800 and 390×844, and read the console's job list before and after: no `assist` job was started and the job count did not change, so nothing was sent and nothing was spent. The consoles had the host's `gh` sign-in for reads; nothing here writes to GitHub.

| Image | Viewport | What to look at |
| --- | --- | --- |
| `desktop-dock-switches.png` | 1280×800 | the dock open on `/switches`: *It starts from what answers questions on Switches (Harnesses).* and that page's two questions (which loops are off and whether a switch drifts; what flipping one back would write) in place of the generic three |
| `desktop-dock-prs.png` | 1280×800 | the dock on the PR queue: *PR queue (Fleet)* and its three questions (what can I merge now and in what order; which failing pull requests share a cause; which one merge unblocks several others) |
| `desktop-job-ask.png` | 1280×800 | a finished job's page: *Explain this job* beside *Run again*; pressed, the dock opened with *What did job 777ff88bf785 (config-show) do, and is there anything in its log I should act on?* in the composer, Send enabled and not pressed, the brief line naming *Jobs (Operate)* |
| `mobile-job-ask.png` | 390×844 | the same at phone width: the dock takes the width under the header, the drafted question in the composer, nothing scrolls sideways |
| `desktop-project-ask.png` | 1280×800 | `/projects/zer0-mistakes`: *Ask about this project* drafts *What needs attention in zer0-mistakes right now, and what is the one next step for each?* |
| `desktop-workflow-ask.png` | 1280×800 | `/workflows/drift-check`: *Ask about this workflow* drafts a question about `.github/workflows/drift-check.yml`: whether its failures are the code, a setting, a quota or a flake, and which standards it breaks |
| `desktop-no-cli-job-ask.png` | 1280×800 | the console with no CLI: *Explain this job* opens the dock, which has no composer there, so the drafted question is shown under *Your question* with *This console cannot send it: ask it in a paired session or on a console on the host.* and **Copy the question**, above the existing *This console cannot start a session itself* and its two ways forward |

Every step also checked that the page scrolls nowhere sideways and that no page error was thrown.

## What the tests hold

- `tools/console/test_assist_briefs.py`: every brief has an id, a section, a title, paths and a focus; every tool it names is a read tool of the MCP layer (`@mcp.tool(annotations=READ)`), every file exists and every operation is in `core.OPS`; every page in `web/src/nav.ts` but the profile has a brief of its own section, and every brief path is a nav page; the longest whole-segment match (`/harnesses/health` over `/harnesses`, `/prsx` matching nothing); the block's cap; the document carries no prompt text.
- `tools/console/test_console.py`: the `assist` op's prompt carries `# THIS SECTION` with the page's brief before `# THE QUESTION`, and `/api/assist` lists the briefs.
- `evals/console-assist` case `section-brief-picks-the-tool`, with its passing and failing session pair in `tools/test_evals.py`: asked on Switches whether a switch drifts, the session must call `switches_list`, run nothing and name `hub/repo-scout`. The offline half (`python3 tools/evals.py run console-assist --dry-run`) passes 25 of 25; the canary that spends is the maintainer's to run.
- `web/src/assist/briefs.test.ts`: the dock's match is the server's, and the questions the buttons draft (at most three failing checks named).
