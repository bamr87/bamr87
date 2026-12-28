<!-- kit: governance v0.1.0 -->

# NEW — Frontend GitHub source-link control: the GitHub mark in every app shell links to the page's source file or the repository

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-27
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-27: "need to establish and roll out a new UI standard for all frontends that contain the github repo link to either the main repo, or to the specific page/file in the repo that corresponds to the browser page. the link should be the github logo/favicon."
- **Ratified by:**
- **Affects:** constitution § 38 (new item 7); PRD and feature ids: none
- **Supersedes:** none (extends § 18.2, § 18.3 and § 38; does not change the app-shell contract beyond adding one control)
- **Related:** rollout epic [#1466](https://github.com/bamr87/bamr87/issues/1466) (specification and phased backlog GSL-01 to GSL-14); design-system epic [#1450](https://github.com/bamr87/bamr87/issues/1450) (app-shell contract DS-25, shell adapters DS-27, compliance check DS-19); amendment [0052](../0052-ui-ux-design-system.md) (§ 38); amendment [0016](../0016-fleet-design-consistency.md) (§ 18); constitution § 8, § 10.8, § 15, § 18, § 26, § 36.4, § 36.6, § 38

## Context

Fleet front ends already link to GitHub in several different ways, and none of them is on every page:

- `bamr87/zer0-mistakes` resolves the repository file behind each page in `_includes/core/source-path.html`, which handles collection prefixes and `jekyll-paginate` pager pages. `_includes/content/intro.html` uses it for a "View source" link and an "Edit on GitHub" button, drawn with the Bootstrap Icons `bi-github` glyph. Those links appear only on layouts that render the intro.
- The zer0 header's top-right utility group (`navbar-utility-controls`: search, settings, mobile menu) has no GitHub link. Other GitHub links sit in landing quick links, the 404 layout, theme information, author cards and footer social links, and point at the repository root or a profile.
- The harness console builds GitHub URLs in `tools/console/web/src/lib/links.ts` (`gh.repo`, `gh.hubFile`), and `bamr87/arch` has its own shell (`frontend/src/shell/AppShell.tsx`). Neither shell has a standard source-link control.
- Closed issue [bamr87/bamr87.github.io#23](https://github.com/bamr87/bamr87.github.io/issues/23) reported wrong "View on GitHub" links on paginated pages, which is the kind of drift one shared resolver prevents.

Amr asked on 2026-12-27 for one UI standard, rolled out to all front ends, that puts the GitHub logo on every page and links it to the source file of that page when there is one, and otherwise to the main repository.

## Build, align, and reuse review (§ 10.8)

Internal reuse comes first. Licenses were read from GitHub on 2026-12-27.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| zer0 `_includes/core/source-path.html` | MIT | Reuse | Already resolves the repository file behind every page, including collection prefixes and pager pages. The Jekyll control reads it. |
| zer0 intro "View source" and "Edit on GitHub" links | MIT | Align | Existing page-level blob links. They keep working and follow the same URL rule. |
| zer0 header `navbar-utility-controls` and footer | MIT | Reuse | The existing top-right utility slot, with the theme's `aria-label` and `title` pattern, and the footer fallback. No new chrome. |
| Hub console `tools/console/web/src/lib/links.ts` | MIT | Reuse | Existing GitHub URL builders for the console route map. |
| zer0 consumer kit (`_data/consumers.yml`, `scripts/bin/audit-consumer`) and the planned compliance check (DS-19, #1450) | MIT | Extend | The source-link check joins the design-system compliance check. No new auditor. |
| [primer/octicons](https://github.com/primer/octicons) `mark-github` | MIT | Adopt (vendor one SVG) | GitHub's own mark as one inline SVG path filled with `currentColor`, so it follows every skin. No package dependency and no network request. |
| Bootstrap Icons `bi-github` (vendored in zer0 1.11.3) | MIT | Align, not canonical | Already used by content links. It is an icon-font glyph and not GitHub's own asset. Existing content links may keep it. |
| `@primer/octicons-react`, `@tabler/icons-react`, `lucide-react` | MIT / MIT / ISC | Reject as the source | Framework-bound packages; the fleet spans Jekyll, React, Next.js, Django and static HTML. |
| GitHub `favicon.ico` hotlinked from github.com | GitHub trademark asset | Reject | A raster icon blurs at UI sizes, adds a third-party request, and fails in offline or loopback builds. |
| `jekyll-github-metadata` (`site.github.repository_url`) | MIT | Reuse as fallback | Supplies the repository URL when `site.repository` is unset. |
| A new link service, redirector or repository | — | Build: rejected | § 36.6, one home per concern. The link is static markup resolved at build time or from route metadata. |

## Amendment

Add item 7 to constitution § 38:

> 7. **GitHub source-link control** — every fleet front end shows one GitHub source-link control in the shared app shell from `bamr87/zer0-mistakes` (§ 18.2), which owns the control and its adapters for each framework. The control is the official GitHub mark, the Primer Octicon `mark-github`, as an inline SVG that uses `currentColor`, sized to the adjacent shell icon controls, with a hit target of at least 32×32 CSS pixels (44×44 on coarse pointers), and it follows the active theme and skin. It is not a hotlinked or raster favicon. It sits in the header's top-right utility slot, or in the footer on a minimal or chromeless page that has no header. When the browser page corresponds one-to-one to a tracked source file, the control links to that file at `https://github.com/<owner>/<repo>/blob/<default_branch>/<repo-relative-path>`; Jekyll pages use the theme's resolved source path, and single-page apps, React, Next.js and Django views use a declared route-to-source mapping. Otherwise, including dynamic, dashboard, search, error and aggregate views, it links to the repository root `https://github.com/<owner>/<repo>`. A public front end backed by a private repository links only to a declared public mirror, and otherwise omits the control rather than showing visitors a dead link; an internal or loopback app, such as the harness console, always links. The control has an `aria-label` and a hover and focus tooltip that name the target ("View source on GitHub: <path>" or "View repository on GitHub: <owner>/<repo>"), opens in a new tab with `rel="noopener noreferrer"`, is reachable by keyboard, and shows a visible focus ring from the design-system focus tokens (item 4). The `bamr87/zer0-mistakes` consumer and design-system compliance check verifies that the control is present, uses the inline mark, has a valid `https://github.com/<owner>/<repo>` URL and has a non-empty `aria-label`; the check is warn-only for a repository until that repository adopts it, then a hard failure for that repository (item 5). Claude Code implements this after ratification (§ 26), following the rollout epic [#1466](https://github.com/bamr87/bamr87/issues/1466).

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-27. Following the `ui-ux-design-system` (#1451) and `universal-documentation-standard` (#1454) precedent, this pull request adds the slug `frontend-github-source-link` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision. If he would rather wait for the freeze to end, the pull request can stay open or be closed and refiled after 2027-01-31.

## Consequences

- Every fleet front end has one GitHub source-link control, shown as the GitHub mark, in the same place in the shared app shell.
- The control links to the page's source file when the page maps one-to-one to a tracked file, and otherwise to the repository root.
- Public pages never show visitors a link into a private repository.
- The control meets the § 38.4 accessibility baseline: a named target, keyboard access and a visible focus ring.
- `bamr87/zer0-mistakes` owns the control, its adapters and its check, as it owns the app shell.
- Follow-up, after ratification and executed by Claude Code (§ 26): epic #1466, phases 0 to 3. This pull request does not change zer0-mistakes, the console, arch, any site, workflows or labels.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
