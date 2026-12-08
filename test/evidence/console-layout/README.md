# One console layout, and the audit that looks at it — evidence

> **Feature:** `HUB-NEW:console-layout` (`features/features.d/console-layout.yml`) · **Scenario:** [`verify/scenarios/console-layout.yml`](../../../verify/scenarios/console-layout.yml), passed on the public build on 2026-12-07, desktop and phone (`report.json`, `*-overview-narrow.png`).

## What went wrong

The Config page stacked six keys one letter per line and drew two values outside their card from 2026-10-26, when `68d639a0` deleted a CSS class two pages still named, until 2026-12-07, when the maintainer saw it. The type-checker, the unit tests, the UX audit and the evidence pictures had all passed it. The same day's first full look found the same kind of damage on seven more pages with the assistant open, because every grid turned on the window's width and not the page's.

## Before and after, beside the assistant

Headless Chromium, 1335px wide with the assistant's 400px taken from the page. *Before* for Config is the maintainer's console on `main`; for the other three it is this branch before the shared layout. *After* is this branch on `tools/dash ux serve`. Both read the same console's API.

| Image | What to look at |
| --- | --- |
| `before-config-assistant.png` / `after-config-assistant.png` | *Read-only here*: before, `default_branch` on 14 lines and the owners outside the card; after, a key and its value on one line. The page header leads, as on every page |
| `before-overview-assistant.png` / `after-overview-assistant.png` | Five tiles in one 659px row, *WoW · worse* cut off; after, two columns |
| `before-costs-assistant.png` / `after-costs-assistant.png` | A `fleet.yml` key and a table running out of their cards; after, the key wraps and the table scrolls inside its card |
| `before-features-assistant.png` / `after-features-assistant.png` | `HUB-001` on four lines; after, on one |

## The audit

`tools/dash ux audit --viewport all --shots`, 52 pages in three layouts: no text crushed, none outside its card, no page scrolling sideways, no page laid out unlike the rest. Five warnings remain and none is layout: the Desktop has no heading or `<main>` (a design call), and three pages ask the running console for routes it does not have yet, because it runs older code than this branch.
