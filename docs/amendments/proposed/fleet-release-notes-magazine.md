<!-- kit: governance v0.1.0 -->

# NEW — Fleet releases and the weekly release magazine: a release manifest for every release, and an agent-written weekly magazine of releases on lifehacker.dev

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-28
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-28: "I need to add a repowide framework and standard around releases and release notes. the goal is to receive a notification/email with a summary and index of all the changes released but in a form of a newsletter with preprocessing by AI agents into such format. essentially a progress report by the AI agents across the fleet, each section written by an specialized agent and voice. use lifehacker.dev as a baseline/hub for weekly magazine of such releases. there needs to be screenshots, and satirical dialog to inform but entertain interested subscribers. think of this as a marketing approach to informing about new features or fixes with links to the documentation details if needed."
- **Ratified by:**
- **Affects:** constitution § 42 (new); PRD and feature ids: none
- **Supersedes:** none (extends § 2, § 4, § 23.6, § 23.7, § 24, § 39 and § 40; does not change how releases are cut or who merges them)
- **Related:** rollout epic [#1470](https://github.com/bamr87/bamr87/issues/1470) (phased backlog REL-01 to REL-20); documentation epic [#1453](https://github.com/bamr87/bamr87/issues/1453); design-system epic [#1450](https://github.com/bamr87/bamr87/issues/1450); GitHub source-link epic [#1466](https://github.com/bamr87/bamr87/issues/1466); epic tracking loop [#1435](https://github.com/bamr87/bamr87/issues/1435); open amendment PR [#1469](https://github.com/bamr87/bamr87/pull/1469) (proposes § 41); [RELEASES.md](../../RELEASES.md); [RELEASE-NOTES.md](../../RELEASE-NOTES.md); constitution § 8, § 10.8, § 17, § 26, § 30, § 36.4, § 36.6

## Context

The fleet already releases consistently and already reads releases for the maintainer, but nothing turns published releases into something a reader receives:

- Every repository releases through release-please ([RELEASES.md](../../RELEASES.md)). Merging the release pull request tags the version and creates the GitHub Release, and the maintainer merges it.
- The hub's release notes (HUB-165, [RELEASE-NOTES.md](../../RELEASE-NOTES.md), `tools/dash releases`, console `/releases`) compile every **pending** release change by change, and an agent reviews it with a summary, highlights and risks that must cite the release's entries. That serves the merge decision. It does not cover releases after they ship, and it is not published.
- lifehacker.dev is the fleet's news agency (§ 23.6), written in the voices of its site characters under the shared voice model `voices/v1` (§ 23.7, [`_data/voices/voices.yml`](../../../_data/voices/voices.yml)). Its weekly-epic line already retells the prior week's publications as one Top Story from a deterministic digest, as one pull request that never merges. RSS is its only subscription channel.
- Releases are spread across repositories and changelogs, so there is no single weekly summary and index of what the fleet shipped.

Amr asked on 2026-12-28 for a repo-wide release and release-notes framework whose output is a notification or email with a summary and index of all released changes, preprocessed by AI agents into a newsletter: a progress report by the fleet's agents, each section in a specialized agent's voice, published weekly as a magazine on lifehacker.dev, with screenshots, satirical dialogue, marketing-style framing of features and fixes, and links to the documentation.

## Build, align, and reuse review (§ 10.8)

Internal reuse comes first. Licenses were read from GitHub on 2026-12-28.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| release-please | Apache-2.0 | Reuse | Already the fleet's release pipeline. Conventional Commits and `CHANGELOG.md` stay as they are. |
| Hub release notes `release-notes/v1` (HUB-165) | MIT | Extend | The release manifest extends this model to published releases. No second changelog parser. |
| [orhun/git-cliff](https://github.com/orhun/git-cliff) | Apache-2.0 | Skip | A second changelog generator would compete with release-please (§ 36.6). |
| lifehacker.dev `scripts/content/weekly_digest.rb`, `scripts/media/figures.mjs` and the weekly-epic pull request flow | MIT | Reuse / align | Deterministic weekly window, offline figures, one draft pull request per edition. |
| `voices/v1` ([`_data/voices/voices.yml`](../../../_data/voices/voices.yml)) | MIT | Reuse | The canonical personas and beats for lifehacker.dev. No new voice registry. |
| § 39 demo sandbox (`tools/demo.py`, `tools/demo_sandbox.py`) and [microsoft/playwright](https://github.com/microsoft/playwright) | MIT / Apache-2.0 | Reuse | Screenshots come from recorded demo scenes or the same sandbox pattern at the release commit. |
| `bamr87/pandoc-forge` (§ 40) | MIT | Reuse | One Markdown source converted to web, email HTML and plain text; stable document ids and anchors for documentation links. |
| `bamr87/zer0-mistakes` (§ 38) | MIT | Reuse | Edition layout, tokens and app shell. |
| jekyll-feed (enabled on lifehacker.dev) | MIT | Reuse | A magazine feed for readers who subscribe by RSS. |
| [mjmlio/mjml](https://github.com/mjmlio/mjml) | MIT | Adopt (candidate) | Responsive HTML email from one template. |
| [maizzle/framework](https://github.com/maizzle/framework), [resend/react-email](https://github.com/resend/react-email) | MIT | Skip | Overlap MJML; React templates do not fit the Jekyll hub. |
| [knadh/listmonk](https://github.com/knadh/listmonk) | AGPL-3.0 | Reference (maintainer's choice) | Self-hosted lists with opt-in and unsubscribe; a new service on XE that needs an outbound mail relay. |
| Buttondown, Resend | hosted SaaS | Reference (maintainer's choice) | Hosted delivery; adds a vendor, subscriber data outside the fleet and cost. |
| `bamr87/email` | MIT | Skip for delivery | It never relays, so it cannot reach subscribers. |
| A new magazine repository or newsletter service built in-house | — | Build: rejected | § 36.6, one home per concern. lifehacker.dev is the publishing hub and the harness console runs the jobs. |

## Amendment

Add constitution § 42:

> ## 42. Fleet releases and the weekly release magazine
>
> 1. **One release pipeline, one record per release** — every fleet repository releases through release-please from Conventional Commits, and `CHANGELOG.md` stays generated and is not hand-edited (§ 2). Each published release also gets one machine-readable release manifest (`release-manifest/v1`), derived from its release-please changelog and the hub's release-notes model (`release-notes/v1`, [RELEASE-NOTES.md](RELEASE-NOTES.md)). The manifest records the repository, tag, version, dates and links; each change with its kind, pull request and commit; `highlights`; `audience_pitch`, who benefits and why; `screenshots`; `doc_links`; `breaking`; `agent_beat`; and its safety status. The manifest describes a release and never replaces the changelog or the GitHub Release. Releases stay the maintainer's: no agent merges a release pull request or publishes a release (§ 4, § 36.2).
>
> 2. **The weekly release magazine** — `bamr87/lifehacker.dev` is the hub for a weekly magazine of the fleet's releases: a progress report by the fleet's AI agents on everything released in the window. Each edition has an editor's letter, an executive summary, one section per beat, a satirical dialogue between the agents, and a full index of every release in the window with its repository, version, date and link. Featured changes are framed for readers as a marketing piece would frame them, truthfully, and link to the release, the pull requests and the documentation details (§ 14, § 40). Satire is the framing, never the facts: every claim about what shipped rests on a manifest entry, and a claim that cites none is dropped.
>
> 3. **Specialized agents and voices** — each section is drafted by a specialized fleet desk in its own voice, using the shared voice model `voices/v1` (§ 23.7) and lifehacker.dev's own personas, so the magazine keeps lifehacker.dev's voice and is not a copy of another site's. Content & Comms is editor-in-chief: it assembles the edition, writes the summary and the index, and hosts the dialogue. The beat map lives in the rollout epic.
>
> 4. **Screenshots** — featured user-visible changes carry screenshots or terminal captures. They come from the repository's recorded demo at the release commit, or from a capture made on the demo's sandbox pattern (§ 39.4), and follow § 24 for naming, alt text and redaction. A change with nothing to show says so instead of carrying a decorative image.
>
> 5. **Preprocessing through the harness console** — harvesting releases, capturing screenshots, drafting beats, assembling the edition and checking it run as jobs invoked, scheduled and maintained through `bamr87-console-harness`, each with a § 17 switch, and not as ad-hoc runs or a new scheduled workflow. Drafting runs on local models on XE where they can do the job (§ 10.9, § 30), and adds no cloud evaluation spend while that is on hold. The pipeline opens one draft pull request per edition in lifehacker.dev.
>
> 6. **Review and delivery gates** — an edition is a draft until it is reviewed. Publishing the web edition follows § 23.6. The notification to the maintainer is a draft or a digest to him. No email goes to subscribers until the maintainer has approved that edition, and the send records who approved it and when. A delivery backend is chosen by the maintainer.
>
> 7. **Public-content safety** — a deterministic check runs on every edition before it is proposed: secrets and private URLs, claims of changes that were not released, broken links, missing alt text, and the public-content rule that published content never names, dates or locates the maintainer's former employer, never mentions separation terms, and never disparages anyone. An edition that fails is not proposed for publishing or sending.
>
> 8. **Rollout** — Claude Code implements this after ratification (§ 26), following the rollout epic [#1470](https://github.com/bamr87/bamr87/issues/1470): the standard and manifest, the harvester and screenshots, the beat drafts and editor assembly, the lifehacker.dev magazine collection, feed and email render, and the notification and approval gate. Checks are warn-only for a repository until that repository's adoption pull request lands, then a hard failure for that repository. This amendment's pull request adds none of them. Nothing on the maintainer's machines or on XE changes until he approves that deploy (§ 10.5).

## Section number

§ 40 is the highest section on `main`. Open pull request [#1469](https://github.com/bamr87/bamr87/pull/1469) proposes § 41 (space budgets), so this proposal takes § 42. If #1469 is closed without merging, this section can move to § 41 before it is ratified. It does not depend on #1454, which is merged as § 40.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-28. Following the `universal-documentation-standard` (#1454) and `frontend-github-source-link` (#1467) precedent, this pull request adds the slug `fleet-release-notes-magazine` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision. If he would rather wait for the freeze to end, the pull request can stay open or be closed and refiled after 2027-01-31.

## Consequences

- Every published release has a machine-readable manifest beside its changelog, with highlights, audience pitch, screenshots, documentation links and the beat that covers it.
- lifehacker.dev publishes a weekly magazine of fleet releases, written by specialized agent desks in its own voices, with screenshots, a satirical dialogue between agents, and a full release index.
- The maintainer gets a draft or digest notification. No subscriber email is sent without his approval of that edition.
- Releases, release pull requests and publishing stay under the existing gates; this amendment releases, merges and sends nothing.
- Follow-up, after ratification and executed by Claude Code (§ 26): epic #1470, phases 0 to 4. This pull request changes no workflow, site, job or label.
- Decisions left to Amr: the email delivery backend, the weekly publication day, and whether the web edition may publish through lifehacker.dev's reviewed content gate or always needs his merge.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
