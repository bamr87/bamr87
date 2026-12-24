# ADR 0031 — The console's app shell: five regions, one page registry, and a sidebar that folds to a rail of sections

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1365 (merged 2026-12-18 by @bamr87)
- **Date**: 2026-12-16
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-16, from a paired console page: "add a left sidebar collapse feature to the UI so only icons are visible"; on the first rail, "i don't like the design/layout, especially the list collapse within the sidebar when it's small. improve the ui/ux", "there should also be a collapse/expand all option", then "research other appshell UI/UX's with regards to navigation, sidebars, headers, footers, etc. we need a comprehensive, scalable, extensible, and organized structure"; and "go ahead, write the ADR when the research is in")
- **Related**: roadmap FF-0032 (the app shell: collapsible, manageable, customizable, shared across the fleet); [docs/DESIGN-HARMONIZATION.md](../DESIGN-HARMONIZATION.md) phase 2; [docs/FRONTEND-PLATFORM.md](../FRONTEND-PLATFORM.md) layer 3 (`@bamr87/fleet-shell`, `fleet-mfe.json`); [ADR 0005](0005-console-as-fleet-portal.md) (the console as the fleet's portal); [docs/specs/FRONTEND.md](../specs/FRONTEND.md) UPS-FE-10, 11, 21, 22, 31 and the proposed UX-NAV rows in `docs/specs/FRONTEND.contract.yml`; feature HUB-089 (the console's frame); PR #1365 (the first rail, phase S1 below)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

**What the shell is today.** The Harness Console's frame (`tools/console/web/src/components/Shell.tsx`, `ShellNav.tsx`, `src/nav.ts`) is a Mantine `AppShell` with three regions. The header carries the brand, four status chips (git branch, tree state, GitHub sign-in, token count; on the public build the snapshot's age and a GitHub connection), the palette button (`:` or ⌘K), the jobs indicator, the assistant toggle, refresh, the theme toggle and the API docs link. The sidebar holds 57 pages in nine sections that fold, with live counts on four pages; its foot holds the keys button, and below the `md` breakpoint the status chips. The assistant dock is a fixed 400px `aside` on the right. There is no footer landmark, though UPS-FE-10 asks for one. Below 768px the sidebar is a full-width drawer behind a burger. keys v1, shared with the terminal dash, binds `1`–`9` to the sections and `[` / `]` to the pages in order.

**What does not scale.** A page is declared five times: in `nav.ts` (label, icon, hint, section), in the routes of `main.tsx`, in `lib/links.ts`, in `snapshot.STATIC_ROUTES` (title and description for the public build) and in `assist_briefs.py` (section, title, paths, the assistant's brief); `test_pages.py` holds two of them equal. The header has run out of room: its chips clip from `md` down and move into the sidebar's foot. The digits cap the sections at nine. Two sections (Fleet 14 pages, Harnesses 13) sit near the proposed UX-NAV-02 limit. Nothing in the shell can be resized, and its only memory is which sections are open.

**What was tried.** PR #1365 first added an icon rail that kept the folding sections, each header shrunk to a chevron on a rule. The maintainer rejected that layout: folding lists inside a 60px rail. That is the reversal this decision starts from.

**What the research found.** Three surveys were run on 2026-12-16, each from current sources: nine design systems (Carbon, Material 3, Fluent 2, Primer, Atlassian, GitLab Pajamas, Ant Design Pro, Polaris, Mantine), twelve product consoles and developer tools (GitLab, Grafana, Azure, AWS and Cloudscape, Google Cloud, Vercel, Linear, GitHub, Datadog, Backstage, VS Code, and four AI assistant panels), and the usability and accessibility evidence (Nielsen Norman Group, W3C ARIA Authoring Practices, WCAG 2.2, GOV.UK, Baymard). The findings that decide this record, with sources in the appendix:

- Two levels of navigation is the consensus (Carbon, Fluent, GitLab, Polaris, Cloudscape, Microsoft's NavigationView guidance); a third level goes into tabs inside the page (Carbon, Grafana).
- A vertical left nav suits a broad and growing set of destinations; top navigation suits five or fewer (NN/g, Microsoft).
- Section headers toggle and never navigate; for site navigation the pattern is a disclosure button (`aria-expanded`, `aria-controls`) over a list of links, not `role="menu"`, which promises arrow keys and roving focus a nav does not need (W3C APG disclosure navigation; Carbon, Primer, Fluent).
- Icons alone are poorly understood, tooltips are a fallback rather than a label, and hidden navigation is used less and slows tasks (NN/g). A rail therefore stays opt-in, with the labelled sidebar as the default (NN/g; Cloudscape: "keep the navigation open by default", "don't offer a rail where icons can't clearly represent destinations").
- Where a rail exists at this scale, only the top level has icons and a section's pages open in a flyout from its icon (GitLab's icon mode, Ant Design Pro, Backstage, Datadog, Mantine's DoubleNavbar pattern); Grafana gives icons to level one only, and Cloudscape hides icon-less pages in its rail.
- Hover-only reveal is fragile: GitLab's 6px hover hot spot drew complaints, Linear shipped a hover fix, Backstage added expand-on-click. Open on click, Enter or Space; hover is an addition with a 300–500ms open delay and about 500ms of grace on leaving (NN/g, Baymard), and none on touch.
- Several sections may be open at once; the current page's section opens itself, the open set persists, and the selection shows on a folded section (Fluent, GOV.UK, Microsoft). "Show all sections" / "Hide all sections" as one text button at the top of the list is GOV.UK's accessible form of expand-all and collapse-all; Ant Design Pro ships the same, and Azure's service menus have a toggle-all.
- Every product at this size adds a personal layer (pins, bookmarks, favorites, recents) and keeps search as the way to the long tail (GitLab, Grafana, Azure, AWS, Google Cloud, Linear, GitHub, Vercel).
- Navigation is derived from one declaration per page: Backstage removed its separate nav-item API in favour of a page's own title and icon, Grafana's plugins declare `includes[]` with `addToNav`, VS Code's extensions contribute views with a `when` condition, and Ant Design Pro builds menu and breadcrumbs from the route tree. A module that names no section lands in a holding section (Grafana's "More apps").
- An assistant panel opens from the header on the right and pushes the page when docked: 400px by default, 320px minimum, resizable, its width remembered, focus moved in on open and back to the trigger on close (Atlassian's ChatPanel; Azure, GitHub, Google Cloud, VS Code). Grafana moved its assistant to a floating box by default in November 2026 to give the page its width back.
- Workspace status belongs in a status bar (VS Code: whole-workspace items left, contextual items right, few items, colour only as a last resort). A status bar is an IDE norm rather than a web-console one, which is why it is a decision here rather than a given.
- WCAG 2.2 adds rules the shell must meet: single-character shortcuts (`:`, `1`–`9`, `[`, `]`, `?`) need a way to be turned off or remapped (2.1.4); a focused control is never entirely hidden by a sticky region (2.4.11); targets are at least 24×24px (2.5.8); a resizer has a single-pointer alternative (2.5.7); the panel reflows at 320px (1.4.10); the assistant, a help mechanism, keeps its place in the header on every page (3.2.6); counts are polite status messages read as whole phrases (4.1.3).

If nothing is decided, each new page adds five edits, the header keeps clipping, the rail stays a variant nobody wanted, and FF-0032's package would extract today's fixed shell rather than one other repos can adopt.

## Decision

The console's shell has five regions, each with one job; every page is declared once and the shell derives everything else from that declaration; and the sidebar has two forms, the labelled sidebar and a rail of sections. The decisions are numbered so the phases below can cite them.

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ [≡|⇤] brand        [ Search or run…  : ]          jobs  assistant  theme  ⋯ │ banner
├────────────┬────────────────────────────────────────────────┬───────────────┤
│ Show all ▾ │                                                │               │
│ ★ Pinned   │                                                │   Assistant   │
│ ▸ PROFILE  │                    main                        │   (aside,     │
│   Overview │            (one <main>, ≥ 320px)               │   400px,      │
│ ▾ FLEET    │                                                │   resizable)  │
│   …        │                                                │               │
│ ⌨ ⚙        │                                                │               │
├────────────┴────────────────────────────────────────────────┴───────────────┤
│ ● console  ⎇ main 87a08f0  ✎ 20  ✓ gh  🔑 3        2 jobs running · read 4m │ contentinfo
└──────────────────────────────────────────────────────────────────────────────┘
   nav (labelled, 236px)  ⇄  rail (60px): one icon per section, a flyout each
```

1. **Five regions.** The header (`banner`) holds what is global: the sidebar control (the burger below `sm`, the rail toggle from `sm`), the brand, the palette, and the utilities in a fixed order from product to global: jobs, assistant, theme, then a "More" menu holding refresh, API docs and the layout commands. The assistant toggle keeps its place on every page. When the header's own width runs out (it narrows when the dock opens), utilities move into "More" from the left of that list, never the palette or the assistant. The sidebar (`nav`, label "Console") holds navigation only: a top strip (decision 4), the sections, and a foot with keys and settings. `main` is the page, at least 320px wide. The assistant dock (`aside`, label "Assistant") is the one right-hand slot: any later inspector or detail panel takes the same slot, one at a time (Cloudscape's rule). The status bar (`footer`, `contentinfo`) holds the workspace status: on the left where you are working (mode, branch and head, tree, GitHub sign-in, tokens; on the public build the snapshot's age and the GitHub connection), on the right what is happening (jobs running, how old the page's data is). It is 28px, sticky, sets `scroll-padding-bottom` so focus is never under it, and below `sm` its chips return to the drawer's foot. The status chips leave the header.

2. **One page registry.** Every page is declared once, in `tools/console/web/src/shell/pages.json`: `id`, `path`, `label`, `section`, `order`, `icon` (a Tabler icon name, resolved through one map), `hint`, `match` and `exact`, `modes` (`public`, `console`), `count` (which live number it carries, if any), and `static` (title and description for the public build). Sections are declared in the same file: `id`, `label`, `icon`, `order`. The sidebar, the rail and its flyouts, the palette's pages, keys v1's order, the page title fallback, `snapshot.STATIC_ROUTES` and the paths in `assist_briefs.py` are read from it (Python reads the JSON; the route table pairs each `id` with its lazily loaded component, and a test fails when a page has no component or a component no page). A page that names no section lands in **Apps**, the holding section; the operator can move it by editing the registry. A micro-frontend's `fleet-mfe.json` contributes pages in the same schema (FRONTEND-PLATFORM layer 3), merged into the registry at load and validated by the same test.

3. **Two levels, at most nine sections.** A section holds pages; a page never holds pages in the nav. Anything deeper is a tab inside the page. The section count stays at nine or fewer so keys `1`–`9` keep reaching every section; a tenth section needs a change to this record (merging two, or a key scheme beyond digits). A section past the UX-NAV-02 page limit is split or its pages folded into tabs; Fleet and Harnesses are reviewed in phase S2.

4. **The labelled sidebar is the default and folds by section.** A section header is a disclosure button (`aria-expanded`, `aria-controls`), never a link. Several sections can be open; the current page's section opens on arrival; folding it by hand stays folded until the section changes; and the open set persists (decision 9). A folded section that holds the current page shows it, and sums its counts. The top strip holds one text button, **Show all sections** or **Hide all sections**, whichever would change something: it reads "Show all" while any section is folded and "Hide all" when every one is open (GOV.UK). Counts sit after the page's label and are part of its accessible name ("Inbox, 31 flagged items"). Exactly one link carries `aria-current="page"`.

5. **The rail is opt-in and shows sections, not pages.** The rail toggle in the header switches the sidebar to a 60px rail from `sm` up; below `sm` the sidebar is always the labelled drawer. The first-run state is the labelled sidebar. In the rail each section is one icon of its own, never one a page uses, and a section of one page is that page's link. A section's icon is a disclosure button: click, Enter or Space opens a flyout beside the rail that is a heading (the section's name and its key) over the list of its pages as links, each with its icon, label and count. Hover opens it as well, after 300ms, with 500ms of grace on leaving, only where the pointer is fine and can hover. Escape closes it and returns focus to the icon; focus or the pointer leaving closes it; following a link closes it. The flyout is rendered inside the `nav` landmark (not portalled out of it) and is not a `role="menu"`. The current section's icon is marked by shape as well as colour (a bar on its edge) and its name says so ("Fleet, current section"); a section holding counts shows a dot, and its name carries the sum. Nothing folds inside the rail. Every icon has a tooltip on hover and on keyboard focus, to the right, that Escape dismisses.

6. **The assistant dock is resizable and pushes the page.** It opens at 400px, resizes from 320px to half the window through a separator (`role="separator"`, value attributes, arrow keys, Enter to collapse, Home and End) with width presets in "More" as the single-pointer alternative (Mantine's `useAppShellResize`), and its width persists. It pushes `main` while `main` keeps 320px; past that it overlays the page. While it is open and `main` would fall under 720px, the sidebar shows as a rail without changing the person's own choice, and returns when the dock closes. Opening it moves focus into it; closing returns focus to the toggle.

7. **The palette reaches everything.** Every page, by section ("Fleet › PR queue"), and every shell action is a palette command: collapse or expand the sidebar, show or hide all sections, open or close the assistant, dock width presets, reset layout. The palette stays a modal dialog over a combobox, and announces its result count politely.

8. **Keys stay keys v1, and can be turned off.** No new single-character key is added (`[` is taken, which rules out Linear's sidebar key). Settings gain one switch, on by default, that turns off the single-character keys in the browser (WCAG 2.1.4); ⌘K and Ctrl+K always work. A control's tooltip shows its key where it has one.

9. **The layout is one remembered document.** The browser keeps one versioned document, `console_layout` (`v`, `rail`, `open`, `dock`: open and width, `pinned`), migrating today's `console_nav_open` and `console_nav_rail` keys. **Reset layout** restores the defaults. Remembered state never reorders the nav. When the console gains a signed-in user (ADR 0006), the document moves to the account so it follows the person between devices; until then it is per browser.

10. **Pinned pages come last.** A **Pinned** group at the top of the sidebar (and, in the rail, a pin icon whose flyout lists them) holds the pages a person pins from a page's header or from the palette; recents stay in the palette. It is phase S6, after the structure has settled, because pinning is rarely used where the nav is coherent (one product measured about 2% of customers pinning).

11. **The shell is built to be extracted.** The shell's code moves under `tools/console/web/src/shell/` (regions, registry, layout document) and takes the registry and the status sources as inputs, so FF-0032 phase 2 can publish it as `@bamr87/fleet-shell` without rewriting it, and the static Pages build renders the same shell.

### Phases

| Phase | What lands | Decisions |
| --- | --- | --- |
| S1 | The rail rebuilt as sections with flyouts; **Show all / Hide all sections**; section icons; hover intent; scenarios and evidence (PR #1365) | 4, 5 |
| S2 | `pages.json` as the one registry; routes, palette, keys, `STATIC_ROUTES` and the briefs read from it; Fleet and Harnesses reviewed against UX-NAV-02 | 2, 3 |
| S3 | The status bar; the header's fixed order and its "More" overflow | 1 |
| S4 | The resizable dock, its presets, and the rail while it is open | 6 |
| S5 | `console_layout`, Reset layout, the shell's palette commands, the single-key switch | 7, 8, 9 |
| S6 | Pinned pages | 10 |
| S7 | The shell under `src/shell/` and published as `@bamr87/fleet-shell`; `fleet-mfe.json` contributions | 2, 11 |

Each phase is its own pull request with its scenarios and evidence; S1 rides in PR #1365 with this record.

## Consequences

**Positive**

- A page is added in one place, and the nav, palette, keys, public build and assistant agree by construction.
- The rail is a usable second form: nine icons that fit any screen, every page two keystrokes away and named, instead of a column of folded rules.
- The header keeps only global actions, so it stops clipping; the workspace status has a home at every width and the console gains the footer landmark UPS-FE-10 asks for.
- The assistant and the page share the width on the person's terms, and the shell meets the WCAG 2.2 rules it now misses (2.1.4 above all).
- The structure is the one FF-0032 extracts, so other repos adopt a shell built for contribution rather than a fixed frame.

**Negative**

- A section icon is one more symbol to learn; the flyout's heading and the tooltip carry the name, but the rail will always be slower to read than labels, which is why it stays opt-in.
- The status bar costs 28px of height on every page, and moves chips people know from the header.
- `pages.json` becomes a file every page change touches, and the move from five declarations to one is a migration with a parity test until it is done.
- A flyout inside the `nav` landmark must escape the sidebar's scroll area without a portal (a fixed-position popover); that is more delicate than a portalled menu.
- The cap of nine sections is a real constraint; it will have to be revisited if the console outgrows it.

## Alternatives considered

- **Keep folding sections in the rail** (PR #1365's first version). Rejected by the maintainer, and unsupported by the research: no system folds lists inside a rail.
- **Every page's icon in the rail, no sections.** 57 icons, about 2,000px tall, with most icons meaningless out of context; Grafana and Cloudscape give icons to the top level only.
- **Hide the sidebar entirely with a hover peek** (GitLab 16, Linear, Vercel). Saves the most space, but hidden navigation is used less and slows tasks (NN/g), and the peek's hover target drew complaints at GitLab.
- **Expand the whole rail as an overlay on hover** (Carbon). One state to maintain, but a hover over the rail covers the page each time the pointer crosses it, and it still needs a keyboard path.
- **Mantine `Menu` for the flyouts.** It renders `role="menu"`, which ARIA Authoring Practices advises against for site navigation, and portals its items out of the `nav` landmark.
- **Top navigation.** Suits five sections or fewer; nine do not fit, and the console's pages are many.
- **A permanent icon column beside a labelled column** (Mantine's DoubleNavbar). Clear, but it takes width at all times for what the rail gives on demand.
- **A floating assistant by default** (Grafana, November 2026). Gives the page its width, but covers content and focus; the dock that pushes the page is kept, with the rail taking the width it needs.
- **Leave the status chips in the header and add an overflow only.** Keeps the header crowded and the chips hidden at the widths where they clip today.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none

## Appendix: sources

Read on 2026-12-16.

- **Design systems.** Carbon UI shell: <https://carbondesignsystem.com/components/UI-shell-header/usage/>, <https://carbondesignsystem.com/components/UI-shell-left-panel/usage/>, <https://carbondesignsystem.com/patterns/global-header/>. Material 3 navigation rail (Android docs): <https://developer.android.com/develop/ui/compose/components/navigation-rail>, <https://developer.android.com/develop/ui/compose/layouts/adaptive/build-adaptive-navigation>. Fluent 2 Nav: <https://fluent2.microsoft.design/components/web/react/core/nav/usage>. Primer NavList and page layout: <https://primer.style/product/components/nav-list>, <https://primer.style/product/ui-patterns/navigation>. Atlassian navigation system: <https://www.atlassian.com/blog/design/designing-atlassians-new-navigation>. GitLab navigation sidebar: <https://design.gitlab.com/patterns/navigation-sidebar>. Ant Design Pro ProLayout: <https://github.com/ant-design/pro-components>. Mantine AppShell: <https://mantine.dev/core/app-shell/>, <https://ui.mantine.dev/category/navbars>.
- **Products.** GitLab's redesign: <https://about.gitlab.com/blog/2023/05/15/overhauling-the-navigation-is-like-building-a-dream-home/>, <https://about.gitlab.com/blog/navigation-research-blog-post/>. Grafana: <https://grafana.com/developers/saga/patterns/navigation/>, <https://grafana.com/developers/plugin-tools/reference/plugin-json>, <https://grafana.com/whats-new/2026-11-03-keep-more-of-your-dashboard-visible-with-grafana-assistant/>. Azure portal: <https://learn.microsoft.com/en-us/azure/azure-portal/set-preferences>. Cloudscape side navigation: <https://cloudscape.design/patterns/general/service-navigation/side-navigation/>, secondary panels: <https://cloudscape.design/patterns/general/secondary-panels/>. Linear: <https://linear.app/changelog/2024-12-18-personalized-sidebar>. Vercel: <https://vercel.com/changelog/dashboard-navigation-redesign-rollout>. Datadog: <https://www.datadoghq.com/blog/datadog-navigation-redesign/>. Backstage: <https://backstage.io/docs/frontend-system/building-apps/built-in-extensions>. VS Code: <https://code.visualstudio.com/api/ux-guidelines/overview>, <https://code.visualstudio.com/api/ux-guidelines/status-bar>.
- **Evidence and standards.** NN/g: <https://www.nngroup.com/articles/vertical-nav/>, <https://www.nngroup.com/articles/menu-design/>, <https://www.nngroup.com/articles/icon-usability/>, <https://www.nngroup.com/articles/hamburger-menus/>, <https://www.nngroup.com/articles/timing-exposing-content/>, <https://www.nngroup.com/articles/accordions-on-desktop/>. Baymard on hover delay: <https://baymard.com/blog/dropdown-menu-flickering-issue>. Microsoft NavigationView: <https://learn.microsoft.com/en-us/windows/apps/design/controls/navigationview>. W3C APG: disclosure navigation <https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/examples/disclosure-navigation/>, menubar <https://www.w3.org/WAI/ARIA/apg/patterns/menubar/>, landmarks <https://www.w3.org/WAI/ARIA/apg/practices/landmark-regions/>, window splitter <https://www.w3.org/WAI/ARIA/apg/patterns/windowsplitter/>. WCAG 2.2 Understanding: 2.1.4 <https://www.w3.org/WAI/WCAG22/Understanding/character-key-shortcuts.html>, 2.4.11 <https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html>, 2.5.7 <https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html>, 2.5.8 <https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html>, 1.4.13 <https://www.w3.org/WAI/WCAG22/Understanding/content-on-hover-or-focus.html>, 3.2.6 <https://www.w3.org/WAI/WCAG22/Understanding/consistent-help.html>, 4.1.3 <https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html>. GOV.UK accordion: <https://design-system.service.gov.uk/components/accordion/>, <https://insidegovuk.blog.gov.uk/2021/10/29/how-we-made-the-gov-uk-accordion-component-more-accessible>.
- **Not verified from a primary source**: Material 3's own pages (rendered client-side; Google's Android docs used instead); Atlassian's side-nav item behaviour (internal docs); GitLab's icon-only mode and flyouts (seen in source code, not in Pajamas); the 2% pinning figure (a GitLab-internal issue); VS Code's sidebar shortcut.
