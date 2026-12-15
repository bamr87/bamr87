# Release notes: every pending release, change by change, reviewed by an agent

> Every repo in the fleet releases through release-please ([RELEASES.md](RELEASES.md)): an open release pull request carries the next version and its changelog, and merging it publishes the release. The release notes compile each of those pull requests change by change, from the changelog and the commit and pull request behind every entry, and an agent reviews each one: a summary, the highlights, the risks and a verdict. One page, `/releases`, shows what each release ships before the maintainer merges it. Read-only on GitHub; only the review spends, capped and behind a yes.

A release pull request says "0.4.1, Bug Fixes: restore the lockfile entries" and links a commit. To decide whether to merge it, the maintainer opened the commit, then the pull request behind it, then the next entry, repo by repo. The PR queue listed the release pull requests, but not what they shipped. The release notes do that reading once, for every pending release. They also flag what deserves a look: a version bump smaller than the changes, a breaking change, an entry that appears three times, and a change that reached the default branch without a pull request.

|  |  |
| --- | --- |
| **Model** | [`tools/fleetcore/releasenotes.py`](../tools/fleetcore/releasenotes.py) (`release-notes/v1`): the changelog parse, the bump check, the flags, the reviewer's prompt and the hold on its answer, the Markdown notes. Pure: no network, no writes |
| **Engine** | [`tools/console/release_notes.py`](../tools/console/release_notes.py): reads GitHub inside a time budget, caches the read, runs the reviewer, answers the CLI |
| **CLI** | `tools/dash releases …` |
| **Console** | `/releases`, `GET /api/releases`, the operations `releases` ($0) and `releases-review` (spends; asks first) |
| **MCP** | `release_notes` on the `fleet` server (read-only) |
| **Agent** | `local:release-notes` in [`_data/agents.yml`](../_data/agents.yml): on demand, no schedule |
| **State** | `.fleet/releases/` (gitignored, owner-only; `DASH_RELEASES_DIR` moves it): `read.json`, the cached read, and `reviews.json` (`release-notes-reviews/v1`), the reviews and the last 50 runs |
| **Settings** | `_data/fleet.yml` `release_notes:` |

## How a release is compiled

1. **The release pull requests.** The PR queue ([PR-QUEUE.md](PR-QUEUE.md)) already knows every open pull request of the hub and the registry repos, and which ones are releases (`kind: release`). The release notes take those rows, with the queue's checks and review gate. The queue's read gets at most half of the time budget.
2. **The changelog.** One GraphQL query reads the description of up to ten release pull requests. The parser reads release-please's format: `## [version](compare URL) (date)`, then `### Features`, `### Bug Fixes`, `### ⚠ BREAKING CHANGES` and the Keep a Changelog headings (`Added`, `Fixed`, …). A monorepo's `<details><summary>name: version</summary>` blocks become one component each. Each entry keeps its scope, its text, its commit and the pull requests it names.
3. **What is behind each entry.** One query per repo reads each commit (its headline, its size and the pull request it came from) and each pull request an entry names without a commit. At most `max_entries` changes are read per release. A release with more is flagged `partial`.
4. **The checks.** The model computes the bump from the previous version to the new one and the bump the changes call for (a breaking change asks for a major, a feature for a minor, anything else for a patch). Before 1.0, one level lower is fine. It then sets the flags:

| Flag            | Means                                                                |
| --------------- | -------------------------------------------------------------------- |
| `bump-low`      | the version bump is smaller than its changes say                     |
| `bump-high`     | the version bump is larger than its changes say                      |
| `breaking`      | it carries a breaking change                                         |
| `repeats`       | the same entry appears more than once (folded into one change, `×N`) |
| `no-pr`         | some changes reached the default branch without a pull request       |
| `partial`       | it has more entries than were read in full                           |
| `checks`        | its checks are not green                                             |
| `not-changelog` | its description is not a release-please changelog                    |

The read is cached in `.fleet/releases/read.json` and read again when the release pull request changes or after `ttl_s`. A release that merged or closed leaves the cache. A slow GitHub gives a dated, partial answer that says which releases are old (`status: partial` and a warning), never an error.

## The reviewer

`local:release-notes` is one capped, tool-less Claude session per release, through `tools/dash-gen ai-run` (the AI ledger, the dollar cap, the usage-limit skip). It runs on demand only: `tools/dash releases review --yes`, or **Review with the agent** on the console, which asks first because it spends. Without `--yes` the command prints the plan (which releases and the ceiling) and spends nothing.

- **What it reads:** the release as data inside a `<release>` fence, and nothing else. That covers each entry's id, kind, text and commit headline, plus the pull request's title, labels and description excerpt. The session has every tool denied, no MCP server and an empty working directory, so text in a pull request cannot make it act.
- **What it writes:** one JSON object. It holds a summary, one to five highlights and up to four risks, each citing the entry ids it rests on, plus who notices the release, a risk level, whether the version fits and a verdict: **ship** (merge it), **check** (merge after looking at a named thing) or **hold** (do not merge yet), with why.
- **The hold on its answer:** every field is held to its type, its set and its length. A highlight or a risk that cites no entry of this release is dropped and counted, so a change the model made up never reaches the page. An answer with no summary is recorded as a failed run and never stored.
- **How long a review lasts:** each release has a `basis`, a hash of its head commit and its description. A review is `current` while the basis matches and `stale` once the release pull request changes. A stale review stays on the page, marked, until it is reviewed again. `--again` (or **Review again** on a card) reviews a current one.
- **The caps:** `release_notes.review` in `_data/fleet.yml` sets the model (an exact id in `ai_models.allowed`), `budget_usd` per session, `max_turns`, `timeout_s` and `max_per_run` releases per run, and the agent inventory counts it against the loop budget `budget.loops.monthly_usd`. Cost is API-equivalent (an estimate). One review run runs at a time.

The switch is `release_notes.review.enabled`; with it off, the releases are still compiled and nobody reviews them.

## The page

`/releases`, under Fleet, after the PR queue:

- **The counts:** pending releases and repos, changes and how many a user notices, reviews (current, changed since, not yet) and verdicts.
- **The filters:** All, To review (no current review), Ship, Check, Hold, Flagged, and a search over repo, title and version. The order puts what waits on the maintainer first: hold, then check, then unreviewed, then ship, oldest first.
- **A card per release:** its version (`0.4.0 → 0.5.0`), the bump, the verdict, the checks, the flags with what each means, the compare link. Then the review: the summary, the highlights with their citations (each opens its pull request or commit), the risks, why the verdict, whether the version fits, the model, when, and the cost. Then every change by section: its scope, text, the pull request behind it with its author, size and the first lines of its description.
- **Copy the notes:** the release as Markdown, ready for a GitHub release or a post.
- **In the PR queue:** opens the release pull request's drawer on `/prs`, where merging it stays the maintainer's.
- **Review runs:** the reviewer's last sessions, their verdicts and cost.

The public build shows the header and "Runs on a console". The release notes read GitHub under the console's identity and the reviews stay on the operator's machine, so they are never published.

## Run it

```bash
tools/dash releases                                    # every pending release, its changes, flags and review
tools/dash releases --repo gitorio --refresh force     # one repo, read GitHub now
tools/dash releases show --pr bamr87/gitorio#207 --markdown   # one release's notes, ready to paste
tools/dash releases review                             # the reviewer's plan: which releases, the ceiling ($0)
tools/dash releases review --yes                       # run it (spends; capped; recorded in the AI ledger)
tools/dash releases review --pr bamr87/gitorio#207 --again --yes   # one release, again
tools/dash releases --json --compact                   # the agent's view
```

The F5 entry "📦 Releases" runs the list and the plan. The console's `releases` operation is the list as a job. An agent reads the same document through the MCP's `release_notes`, compact by default and one release in full with `pr`.

## Settings

```yaml
release_notes:
  ttl_s: 3600 # a changelog read older than this, or before the pull request's last update, is read again
  budget_s: 40 # the wall clock of one /api/releases answer
  max_entries: 60 # changes read behind one release
  body_chars: 1200 # of each pull request's description, for the page and the reviewer
  review:
    enabled: true
    model: claude-sonnet-5-5
    budget_usd: 0.75 # one session, API-equivalent (estimate)
    max_turns: 2
    timeout_s: 420
    max_per_run: 8
```

Every key is optional; the defaults are `DEFAULTS` in `tools/fleetcore/releasenotes.py`.

## Governance

- **Read-only on GitHub.** Nothing here posts, labels, merges or edits; a release is published by the maintainer merging its pull request on GitHub (constitution § 11.2; the console never merges).
- **Every agent is registered** (§ 29): `local:release-notes` is in `_data/agents.yml`, with its switch, model, caps, sources and local entry.
- **AI runs locally first** (§ 10.9): the reviewer is a local session; there is no CI twin.
- **The planned PM brief** ([PM.md](PM.md) P4) can read these notes instead of drafting its own.

## Verification

[`tools/test_fleetcore_releasenotes.py`](../tools/test_fleetcore_releasenotes.py) (the model), [`tools/console/test_release_notes.py`](../tools/console/test_release_notes.py) (the engine, against an in-memory GitHub and reviewer), `test_mcp_layer.py` `ReleaseNotesTool`, `test_console.py` (the operations), [`releasesView.test.ts`](../tools/console/web/src/pages/releasesView.test.ts) (the page's order and filters), the scenario [`test/verify/scenarios/release-notes.yml`](../test/verify/scenarios/release-notes.yml) and the evidence in [`test/evidence/release-notes/`](../test/evidence/release-notes/).
