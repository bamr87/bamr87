# Every loop in one record: the Agents, Learning and Graph pages — evidence

> **Feature:** `HUB-NEW:orchestration-index` (`docs/features/features.d/orchestration-index.yml`, [docs/ORCHESTRATION.md](../../../docs/ORCHESTRATION.md)) · **Scenario:** [`test/verify/scenarios/agents.yml`](../../verify/scenarios/agents.yml) · **Recorded:** 2026-12-03, on the on-prem node

What a person can do after this change: open **Harnesses → Agents** and see every loop the hub runs as one record — its schedule beside the crons its workflow and its switch record carry, its kill switches, its agents and models, its dollar cap, its learning keys, and every setting with the file and key it lives at — and any place where two copies of a value disagree (none do on the hub today). On a running console they can also see each loop's outcomes and plan (Learning) and what it feeds and needs (Lineage, Graph).

## The public build (the runner)

`node verify/runner.mjs --base http://127.0.0.1:4021 --only agents` against `CONSOLE_BASE=/ tools/console/build-pages.sh`, at desktop 1280×800 and mobile 390×844. It passed at both, with no console error. The static build carries `snapshot/orchestration.json` and one document per loop (36), so the Agents pages work on GitHub Pages; Learning and Graph say they read a console's lake and checkout. The run is [`report.json`](report.json).

| Image | What to look at |
| --- | --- |
| `desktop-agents-index.png`, `mobile-agents-index.png` | the totals (36 loops, 20 with agents, 29 agents, 32 switches, 0 errors, 0 warnings, 21 notes) and the table: kind, schedule in words and as a cron, switches, agents and models, $/run cap, learning keys |
| `desktop-agent-overview.png`, `mobile-agent-overview.png` | `repo-scout`: the schedule contract, the workflow's cron and the switch record's restated cron, each marked *matches*; the switch with its gate, semantics, default, recorded state and the command that flips it |
| `desktop-agent-settings.png`, `mobile-agent-settings.png` | `repo-scout`'s 23 settings with their paths and sources; *1 editable in the console today* (`schedule.repo_scout`, on the Config page) — the gap the later phases close |
| `desktop-learning-public.png`, `desktop-graph-public.png` (and mobile) | the *Runs on a console* notice; no request is made |

## A running console (the interactive pass)

A console was started from this branch on `127.0.0.1:4019` (`tools/console/run.sh` with a scratch venv and jobs folder) with `DASH_LAKE_DIR` pointing at this machine's lake, opened read-only by `fleetcore.learn`. A Playwright script drove Chromium like a person at 1366×900 and 390×844: 16 of 16 steps passed, with no console error and no page error ([`report-console.json`](report-console.json)).

| Image | What to look at |
| --- | --- |
| `desktop-console-agents-ai.png` | *AI only* on: 20 of 36 loops, the filter in the URL (`?ai=1`) |
| `desktop-console-agent-learning.png` | `repo-evolution`'s Learning tab: 1 landed and 5 young of 6, the estimate 70% [35–96%], the backlog advice *hold*, *not yet* enough evidence, and the plan's share of the next 5 slots per repo; the shadow note says it steers nothing |
| `desktop-console-agent-lineage.png` | `repo-scout`'s Lineage tab: what its workflow node feeds and needs, from the fleet graph |
| `desktop-console-learning.png` | the Learning page: the mode read from the document (*shadow*), the configuration, the lake's 361 rows, one row per loop with outcomes, estimate, median days to land and backlog |
| `desktop-console-graph.png` | the Graph page: 1,909 nodes and 2,924 edges by kind, a search for *scout* (27 matches) |
| `mobile-console-*.png` | the same at phone width; nothing scrolls sideways |

## What the pass found and fixed

- The first switch rule compared `variables:` with a switch's fallback default and reported two warnings (`hub/pr-ai-review`, `hub/pr-readiness`). Asked to record the two flips, `tools/dash switches plan` refused: both variables are canonical (`variables:`), projected fleet-wide by `tools/dash config sync`, so the projection is their state and the map does not record it. The rule now compares a recorded state only (`switch-two-states`), and a projected canonical value is a note (`switch-projected`). The hub has no warning; these images were recorded after the fix.
- The index table's kind badge cut *scheduled* to *sc…* and the switch badges were clipped: the kind is now plain text and the switch badges wrap.
- The Learning page carried a fixed *shadow* badge: it now shows the mode the document reports, so it cannot claim *shadow* once a loop advises or steers.
- The four new pages pushed the main bundle past its 1,500 kB warning (1,503.7 kB); the Stars page is now loaded when opened, and the main bundle is 1,475.9 kB — below `main`'s 1,499.9 kB.

The numbers in the learning images are the lake's on the day; their meaning, and whether the estimate predicts anything, is what `tools/dash learn replay` tests (docs/LEARNING.md).
