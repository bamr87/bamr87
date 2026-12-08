# The LangChain page: the local agent in the console, by console job and through the LangGraph server — evidence

> **Feature:** `HUB-NEW:langchain-in-the-harness` (`docs/features/features.d/langchain-in-the-harness.yml`, [ADR 0024](../../../docs/adr/0024-langchain-in-the-harness.md)) · **Scenario:** [`test/verify/scenarios/langchain.yml`](../../verify/scenarios/langchain.yml) · **Recorded:** 2026-12-02, on the on-prem node

What a person can do after this change: open **Operate → LangChain** in the Harness Console and ask the fleet a question that a LangChain agent answers on the node's pinned local model, at $0 metered. They can ask it as a console job or as a streamed chat with the LangGraph server, follow up on the same conversation, and see each tool the agent called.

## The public build (the runner)

`node verify/runner.mjs --base http://127.0.0.1:4020 --only langchain` against `CONSOLE_BASE=/ tools/console/build-pages.sh`, at desktop 1280×800 and mobile 390×844. It passed at both. The published page has no console behind it. Its snapshot (`snapshot/langchain.json`, `assist_local.status_doc(local=False)`) carries the committed settings only: switch off, no runs, no kit probe, no machine's address.

| Image | Viewport | What to look at |
| --- | --- | --- |
| `desktop-langchain-public.png` | 1280×800 | the page header, the *Runs on a console* banner, the four overview cards (switch **off**, the model and its pinned digest, the caps, the kit), the read tools, the two modes; no conversation and no runs table |
| `mobile-langchain-public.png` | 390×844 | the same; nothing scrolls sideways |

## A running console (the interactive pass)

A console was started from this branch on `127.0.0.1:4018` (`tools/console/run.sh` with a scratch venv, jobs folder and AI ledger), with `langchain.enabled` flipped to `true` **in that worktree only**; the committed value is `false`. The local model was the node's `qwen3-8b-cc` at its pinned digest. The LangGraph server ran on the host as `langgraph dev` on `tools/console/langgraph.json` at `127.0.0.1:8120` (what the `langgraph` compose service runs), and the console reached it through `/api/langgraph` (`LANGGRAPH_URL`). A Playwright script drove Chromium like a person: [`report-console-job.json`](report-console-job.json) for the console-job mode and [`report-langgraph.json`](report-langgraph.json) for the server mode. Neither recorded a console error.

| Image | Viewport | What to look at |
| --- | --- | --- |
| `desktop-1-overview.png` | 1366×900 | the overview with the switch on, the model *serving, pinned*, the caps and the kit, before any question |
| `desktop-2-answer.png` | 1366×900 | console-job mode: the first answer, its `loops` tool badge, the answer rendered as Markdown, *$0.0000 ($0 metered, local)*, the recent-runs table |
| `desktop-3-conversation.png` | 1366×900 | the follow-up *Of those, which one runs daily?* answered from the replayed conversation |
| `mobile-1-conversation.png` | 390×844 | the same conversation at phone width; nothing scrolls sideways (the runs table scrolls in its own box) |
| `desktop-4-langgraph-answer.png` | 1366×900 | server mode: *server up* through the console, the question, the `decision_queue` tool call, the streamed answer |
| `desktop-5-langgraph-thread.png` | 1366×900 | the follow-up *Which repo is the first one in?* answered from the thread the server keeps; after a reload the thread came back from the URL (`?t=`) |
| `mobile-2-langgraph-thread.png` | 390×844 | the server-mode thread at phone width; nothing scrolls sideways |

## Parity with LangChain's archived Agent Chat UI

The server mode ports every user-facing feature of LangChain's Agent Chat UI, which was archived upstream on 2026-11-03. The 52 features (A1–A52) were inventoried from its source at `0d21f7f`.

The run below was a Playwright script driving Chromium against the preview console and the live `langgraph dev`. One worktree-only flip was made for it: `langchain.approve_tools: [decision_queue]`, so a gated call would stop in the inbox. It recorded 20 of 20 features passing, with no console error and no page error. The edit-and-branch step (A32, A34) passed on a focused re-run ([`parity-report-branch.json`](parity-report-branch.json)) after the first run's script looked for the switcher's buttons in the wrong element. The full run is in [`parity-report-parity.json`](parity-report-parity.json).

| Features | What was done | Image |
| --- | --- | --- |
| A5, A6, A39 | the server line: *server up*, LangGraph 0.21.0.dev3, the graph, the gated tool, the Studio link | `parity-p1-interrupt-inbox.png` |
| A7–A9, A11, A12 | the thread list open (`?history=1`), a new thread, the new thread listed, another thread opened | `parity-p1-interrupt-inbox.png` |
| A35, A36, A38, A40 | a `decision_queue` call stopped in the inbox: the edit card (reads *Approve* while unchanged) with its 3 arguments, Reject, Mark as resolved, the State side panel | `parity-p1-interrupt-inbox.png` |
| A41 | Approve resumed the run to an answer | `parity-p2-approved-answer.png` |
| A29, A30 | the tool-call card and the tool-result card, expanded | `parity-p2-approved-answer.png` |
| A44–A46 | the `tool_result` generative-UI card opened the full result (20,157 characters) in the artifact panel, which then closed | `parity-p3-artifact-panel.png` |
| A47 | with the panel open, *name the tool whose result I have open* was answered `decision_queue`: the context reached the model | — |
| A17, A31 | hide tool calls removed every tool card; shown again after | `parity-p4-tools-hidden.png` |
| A33, A34 | Regenerate made a second answer, and `‹ 2 / 2 ›` appeared | — |
| A32, A34 | a sent message edited (*one* → *two*), then previous version (*1 / 2*, answer *one*) and next (*2 / 2*, answer *two*) | `parity-p5-branch-switched.png` |
| A48–A50 | a Markdown file attached, shown as a chip in the sent message, and read by the model (*PELICAN*) | `parity-p6-attachment.png` |
| A48 | a PNG refused, with a notification that the pinned model reads text only | — |
| A15 | Stop cancelled a long answer; no stray interrupt appeared | — |
| A22, A23 | a bash code block highlighted and $E = mc^2$ rendered by KaTeX, both lazy-loaded | `parity-p7-code-math.png` |
| A28 | scrolled up, *Scroll to bottom* appeared and brought the thread back | — |
| A10, A51 | the thread survived a reload | — |
| layout | 390 px: nothing scrolls sideways | `parity-m1-phone.png` |

The interrupt inbox's multi-action stepper, *Approve all* and the generic interrupt's resume were exercised in a jsdom render with a recorded stream (two actions, an edited number sent back as a number, a reject blocked until a reason was typed, `{when: 'breakpoint'}` ignored, `goto: '__end__'` on *Mark as resolved*), because the live graph raises one action at a time. The connection form and LangSmith key handling (A1–A4, A52's key injection) are replaced by the console's fixed graph, its token and its allowlisted proxy.

## What the pass found and fixed

- The job drawer covered the question box after every question, so a follow-up could not be typed: the page now runs the operation quietly and shows the answer in its own thread.
- An answer could stay at *Reading the fleet…* when the jobs list said *succeeded* before the job's tail had read the result: each turn now polls until its own tail says done.
- The SDK's React module imports `@langchain/core`, a peer that was not installed, which blanked every page of the console: it is now a dependency of the page.
- The proxy relayed the server's compressed stream without its encoding, so every streamed answer failed to parse: it now asks the server for an uncompressed stream.
- The proxy's allowlist admitted `threads/../store`, which the server would normalize to `/store`: a path segment may no longer start with a dot (`test_langgraph_proxy.py`).
- The `assist-local` operation was declared as writing to GitHub, so it asked for a write confirmation before every read-only question: the flag is gone.
- The mode switch's labels pushed the page sideways at 390 px: shorter labels, full width.

The answers in these images are the model's, from live fleet data on the day; their accuracy is what the `console-assist-local` eval set (ADR 0024, P1) has to establish before the switch is turned on.
