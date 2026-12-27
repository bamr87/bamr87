# The Operations page finds an operation in one screen and says what running it can do — evidence

> **Feature:** `HUB-NEW:console-operations-index` · **Scenario:** [`test/verify/scenarios/console-operations.yml`](../../verify/scenarios/console-operations.yml), passed at desktop and mobile widths against a local public build on 2026-12-26 · **Console half:** before and after pictures from the running console's data, and a browser session by hand with every request that is not a read blocked · **Not verified:** pressing Run again (it would start a real job); the three reworded descriptions of `status`, `audit` and `config-show` on a running console (they show once it restarts on this code).

What changed for a person: the page was 89 equal cards, 42 of them under one heading, and most of its "can write" warnings were cut to "ca…". It now opens as an index of titles by topic, and a group, a word or _Asks first_ narrows it and says what each operation does.

|  | Before | After |
| --- | --- | --- |
| Page height at 1335×954 | 4,699px | 1,992px |
| Page height on a phone (390×844) | 12,270px | 5,001px |
| What an operation can do | "can write", mostly cut short | _can write_, _spends budget_ or _deletes data_, never cut |
| The 12 operations this console cannot run | looked like the rest | marked, with the reason, and can be hidden |
| A search nothing matches | an empty page | says so and offers to clear the filters |

## What each image shows

| Image | Viewport | What to look at |
| --- | --- | --- |
| `before-desktop.png` / `after-desktop.png` | 1335×954, whole page | The wall of cards with "ca…" badges; then the index, with _Recently run_ on top and _not here_ on what this console cannot run |
| `before-phone.png` / `after-phone.png` | 390×844, whole page | The same on a phone |
| `after-observe.png` | 1335×954, whole page | Observe chosen: seven topics, a sentence for each operation, when it last ran and whether that failed |
| `desktop-index.png`, `mobile-index.png` | scenario | The public build: the same index, with the banner that says operations need a console |
| `desktop-one-group.png`, `mobile-one-group.png` | scenario | Deploy chosen: only its operations, each marked _can write_ |
| `desktop-no-match.png`, `mobile-no-match.png` | scenario | A search nothing matches, and _Clear the filters_ |

## Checked by hand on the console's data

- Typing `credentials keys` at full speed keeps every letter and leaves `keys-status`, `keys-verify` and `keys-watch`. The first version kept the text in the address and lost letters; the box now owns its text and the address follows.
- Choosing a group straight after typing keeps both; the back button from an operation returns to the same filters.
- Tab reaches each title and shows its description, as resting the pointer on it does.
- The marks' text contrast is at least 6.2:1 in both schemes; the light scheme's yellow badge was under 3:1.
- `ux_audit` at the three widths: no finding on `/ops` before or after, so its rules do not see a badge cut short. On `/ops/:id` the heading skip it reported is fixed.

Raw data: [`report.json`](report.json).
