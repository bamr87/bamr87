# Fleet design harmonization — roadmap and plan

> One look and one set of behaviours for every fleet frontend, drawn from the Harness Console, owned by zer0-mistakes, delivered through the standard component library each framework already uses, with a theme each site edits, previews and commits from its own screen. Rule: constitution [§ 18 and § 38](constitution.md#38-uiux-design-system) ([amendment 0052](amendments/0052-ui-ux-design-system.md)). Work: epic [#1450](https://github.com/bamr87/bamr87/issues/1450) (items DS-01 to DS-28) and [#1466](https://github.com/bamr87/bamr87/issues/1466) (the GitHub source link).

Status: proposed 2026-12-28, waiting on the [decisions](#decisions-for-amr) below. Nothing here has been implemented by this document.

## What this delivers

1. **One UI.** The console's look and its five-region shell become the default for every site and app. A Jekyll page, a React app and a Django template show the same header, navigation, cards, tables, status marks and focus ring.
2. **One owner.** `bamr87/zer0-mistakes` holds the tokens, the shell, the component contracts and the theme editor. Every other repo, the hub included, takes a pinned version.
3. **A theme per site.** One file, `zer0.design.json`, in the site's own repo says how that site differs. A screen in the site edits it, shows the result on the live page, and commits it as a pull request.
4. **Nothing lost.** Every UI feature any repo has today has a place in the shared set or stays in its repo as a domain feature on the shared tokens.

## Where things stand

Measured on 2026-12-28 from the submodule checkouts and GitHub.

### Most of the foundation is written and unpushed

On 2026-11-20 the token package, the shell and a theme workspace were built on six local branches. None is on GitHub; a bundle of each is in `~/bamr87-archive/workspace-cleanup-2026-12-20/`. The epic was written later and does not mention them.

| Repo and branch | Commits (behind `main`) | What it holds | Epic items it covers |
| --- | --- | --- | --- |
| zer0-mistakes `feat/universal-design-system` | 8 (39) | `packages/tokens`: tokens in the W3C format, seven skins plus `primer` and `bashos`, builds for CSS, Bootstrap, Tailwind, JSON; `packages/cli`: `zer0-design init, build, vendor, check`. Its 45 tests pass today | DS-02, DS-04, most of DS-13; half of DS-15 and DS-17 |
| bamr87.github.io `feat/app-shell` | 17 (52) | `<fleet-shell>`: a dependency-free custom element with header, navigation, drawer, colour mode, app launcher and footer | A first version of DS-25 and DS-27 |
| zer0-CMS `feat/design-system` | 10 (89) | The Design workspace: pick a skin, override tokens, make a brand skin, preview, contrast report, export. It does not write to a site's files | The editor this plan needs |
| hub `feat/zer0-design-system` | 4 (934) | The console rendered in that shell, with evidence | The console half of DS-20 and DS-28 |
| it-journey `feat/design-system-pilot` | 17 (144) | The site's own `cosmic` skin and generated tokens | A pilot for DS-20 |
| bash-365.com `feat/design-system-align` | 6 (58) | The site's brand as tokens, with a computed-style comparison | A pilot for DS-20 |

A trial merge of each branch conflicts, mostly in shared index and registry files (feature lists, PRDs, READMEs). The exception is the hub branch, which predates the console's new sidebar and conflicts in the shell code itself.

### What is different across the fleet

| Fact | Detail |
| --- | --- |
| 26 frontends in the hub registry, plus the console | 12 at the `shell` tier, 14 at `tokens`. None has adopted a token version |
| At least ten token vocabularies | `--zer0-*`, `--fleet-*`, `--c-*`, `--z-*`, `--ij-*`, `--bc-*`, `--color-*`, bare `--ink`/`--surface`, and others, for the same roles |
| Eight separate React app shells | law-ai, fredgar-ai, arch, bashcrawl, rewind-arcade, zer0-CMS (two) and the console |
| Theme editing exists in three places, and none commits | zer0-mistakes' settings pages copy or download YAML; zer0-CMS's workspace exports; zer0 studio writes only to a checkout on the same machine |

### Four hazards that set the order of work

1. **All six Jekyll sites follow zer0-mistakes `main` with no version pin.** A change to the theme's default look reaches every one of them on merge. They must be pinned first.
2. **it-journey and bamr87.github.io ask for `theme_skin: dark`, which the theme no longer ships.** Neither gets a contrast-checked skin; both render from the loose `theme_color` values in their config. On bamr87.github.io that is `#007bff`, where white text is 3.98:1, under WCAG AA.
3. **The console's own light accent misses AA.** `#008a94` is 4.15:1 on white and 3.83:1 on the page background; 4.5:1 is needed for text. It has to be corrected before it becomes everyone's default.
4. **The fleet has 55 of its 60 allowed open pull requests** ([§ 36](constitution.md#36-flow-finish-before-starting)). Fan-out has to run in small waves.

## The design

### One look, taken from the console

The console's palette and component styling become the base that every theme starts from. Today they live in `tools/fleetcore/theme.py`, `tools/console/web/src/theme.ts` and the console's CSS modules; they move into the token source in zer0-mistakes, and the console and the terminal dash then read them from there.

|  | Same everywhere | A site may change |
| --- | --- | --- |
| Structure | Shell regions, navigation model, page header, one `main`, skip link, source link | Which regions show, navigation items, brand name and logo |
| Components | Parts, states, spacing steps, focus ring, keyboard behaviour | Density (comfortable or compact), corner radius, card style |
| Colour | Role names; AA contrast in every mode | Every role's value, through a skin or an override |
| Type | Scale and line heights | Font families |
| Motion and layers | Durations, reduced-motion rule, z-order | Nothing |

A theme has four settings, each building on the one before: the **design** (form: `console` as the new default, with today's `classic`, `marketing` and `desktop` kept), the **skin** (colour), the **mode** (light, dark, high contrast or automatic) and the site's own **overrides**. zer0-mistakes added designs on 2026-12-22 as Jekyll-only Sass; they become token sets so every framework gets them.

The accent becomes `#00757d` in light mode, which is at least 4.6:1 on all three console surfaces. The muted, secondary and warning greys and the dark-mode error red need shifts of a few percent for the same reason.

### One contract, three standard component libraries

No new component library is written. Each component has one contract in zer0-mistakes (its parts, states, tokens and keyboard behaviour), and each stack meets it with the library it already uses.

| Library | Frontends | What zer0-mistakes ships |
| --- | --- | --- |
| Bootstrap 5.3 | The Jekyll sites; Django and static HTML apps when they are reworked | The theme, and a stylesheet that maps Bootstrap's variables to the tokens (built) |
| shadcn/ui on Radix and Tailwind 4 | cv-pro, already on it; law-ai, rewind-arcade and bashcrawl, on Tailwind without shadcn; gitorio, arch and fredgar-ai, on their own CSS, as they are reworked | A Tailwind theme (built) and a shadcn registry of restyled components |
| Mantine | The console, zer0-CMS | A Mantine theme extracted from the console's `theme.ts` |
| Tokens only | README (MkDocs), VS Code webviews, godotgo, fleet-mobile, terminals | A generated variable or constant file |

Three things have no standard equivalent and stay custom: the shell element, the theme editor, and the existing feedback and assistant widgets.

### The shell

The shell takes its regions and rules from [ADR 0031](adr/0031-console-app-shell.md): header, sidebar that folds to a rail, main, one right-hand dock, and status bar. The November element is the starting code and gains the sidebar sections, rail, dock and status bar. It moves from bamr87.github.io to zer0-mistakes, as § 38 requires. A frontend picks a preset:

| Preset | Regions | For |
| --- | --- | --- |
| `app` | All five | The console, zer0-CMS, law-ai, gitorio, arch, fredgar-ai, djangoerp |
| `site` | Header, optional sidebar and table of contents, main, footer | The Jekyll sites, the README docs, bash-365-apex |
| `strip` | One row: brand, launcher, mode | Games, and pages that own their full screen |

### The theme file

```json
{
  "version": "1.0.0",
  "design": "console",
  "skin": "aqua",
  "mode": { "default": "auto", "locked": false },
  "density": "comfortable",
  "shell": { "preset": "site", "sidebar": true, "toc": true },
  "brand": { "name": "BASH", "logo": "/assets/images/logo.svg" },
  "tokens": { "radius": "8px", "color.accent": "#f0a742" },
  "darkTokens": { "color.bg": "#0b0a1e" },
  "outputs": { "css": "assets/css/site-tokens.css" }
}
```

`version` pins the design system, so this file is also the consumer manifest the epic asks for (DS-18). The `skin`, `tokens`, `darkTokens` and `outputs` keys work today; `version`, `design`, `mode`, `density`, `shell` and `brand` are new.

### The theme screen

One editor, written once as a custom element, opens inside every site. Its logic is the zer0-CMS workspace's, which already has no React in it. Its own interface sits in a shadow root with a fixed look, so a broken draft cannot make the editor unreadable.

| Step | What happens |
| --- | --- |
| **Open** | From the shell's Appearance control in development and in the console's Apps page; on a public site by adding `?design=edit`, so visitors do not meet it. A visitor's own light, dark and density choice stays separate and stays in their browser |
| **Modify** | Design, skin, brand colours, fonts, radius, density, background, shell regions, then any single token. Each field is generated from the token catalogue, and a bad value is refused as it is typed |
| **Preview** | The real page restyles immediately, using the same builder as CI. The draft follows the person from page to page in that tab under a "Previewing a draft" bar with Discard. Light, dark and phone views, and a comparison with the published theme |
| **Check** | Contrast for every text pair in every mode. A failure names the pair, the ratio and the nearest passing colour, and blocks the commit unless it is accepted with a reason that is saved in the file |
| **Commit** | The draft goes to the console, which rebuilds it, shows the exact file changes and, on confirmation, puts `zer0.design.json` and its generated files on a `theme/…` branch as a draft pull request. The site shows the link |

**No site ever asks for a GitHub token.** Several apps share the `bamr87.github.io` origin, so a token saved by one could be read by the others. The console already holds a GitHub connection, so it is the one place that writes:

| Where the console runs | Signs in with |
| --- | --- |
| On this machine | The existing `gh` login, through the console's confirmed remote-write path (§ 11.8) |
| The public build on GitHub Pages | The token connected on its Connect page |
| No console available | Nothing: the editor offers the files to download or copy |

The commit names the revision it was edited from and is refused if the file has changed since. It never writes to `main` and never merges. zer0-CMS mounts the same editor in place of its own panels. zer0 studio stays the place where the theme's maintainers change the shared tokens themselves.

### Libraries

| Concern | Choice |
| --- | --- |
| Token format | W3C Design Tokens JSON (in use on the branch) |
| Token build | Try [Style Dictionary](https://styledictionary.com), as amendment 0052 decided; see below |
| Theme editor element | Lit |
| Dialogs, menus, tabs, tables, toasts, palettes | Whatever each stack's library provides (Bootstrap, shadcn with cmdk and Sonner, Mantine) |
| Commits | Octokit in the browser build, `gh` in the local console |
| Component catalogue | zer0 studio first; Storybook only if the studio cannot show React components |
| Checks | Playwright and axe-core, already in use |

The November branch wrote its own dependency-free builder and turned Style Dictionary down partly because "it does not run in a browser". Its current documentation shows a browser build with an in-memory file system, so that reason no longer holds. The same documentation says support for the 2025.10 token format, which our source uses, is still incomplete. Phase 1 therefore tries it behind the same command: adopt it if it reproduces the current outputs, otherwise keep the builder and record why.

## Every feature, and where it goes

The counts behind this table come from a text search, so Phase 1 replaces it with a checked list, one row per component. **Core** is on every surface. **Kit** is ready for any repo to take. **Domain** stays in its repo and uses the shared tokens.

| Feature | Best source today | Goes to |
| --- | --- | --- |
| Skip link, landmarks, colour mode, reduced motion | zer0-mistakes, fleet shell | Core |
| Sidebar sections, rail, flyouts, status bar, dock | Console (ADR 0031) | Core |
| App launcher across the fleet | fleet shell | Core |
| Source link to the page's file | Epic #1466 | Core |
| Command palette and site search | Console; law-ai; zer0-mistakes search | Core |
| Keyboard shortcuts and their help sheet | zer0-mistakes, law-ai | Core |
| Feedback widget (19 repos), page assistant (6 repos) | Hub kits | Core |
| Toasts, 404 page, error, empty and loading states | fredgar-ai, law-ai | Core |
| Cookie consent and analytics gate | zer0-mistakes, bashcrawl | Core for public sites |
| Page header, cards, stat tiles, chips, meters, banners, tabs | Console | Kit |
| Data table with sort, filter and paging | Console, fredgar-ai | Kit |
| Charts, sparklines, heat strips, timelines, lanes | Console | Kit |
| Forms, fields, drawers, dialogs, menus | cv-pro (46 shadcn components), Mantine | Kit |
| Settings form built from a schema | rewind-arcade, law-ai, console | Kit |
| Inspector panel, resizable panes, layout menu, mobile tab bar | law-ai | Kit |
| Log and terminal view | Console | Kit |
| Diff, revision history, run timeline | zer0-CMS | Kit |
| Graphs, Mermaid, diagram frame | Console, gitorio, zer0-mistakes | Kit |
| Table of contents, breadcrumbs, back to top, code and table copy | zer0-mistakes | Kit for content |
| Share, comments, page views, author cards, language switch, math, notebooks | zer0-mistakes | Kit for content |
| Backgrounds, particles, palette generator, skin editor | zer0-mistakes | Folded into the theme editor |
| Guided tour, consent dialog, sound and effects toggles | bashcrawl | Kit (tour); the rest domain |
| Quests, home widgets, notes workbench | it-journey | Domain |
| Books, recipes, setup wizard | zer0-mistakes | Domain |
| Newsroom, outbox, reputation, research desks | zer0-CMS | Domain |
| Legal study tools, matters, agent runs | law-ai | Domain |
| Factory canvas, architecture canvas | gitorio, arch | Domain |
| Game screens and HUDs | bashcrawl, rewind-arcade | Domain |
| Constellation, reviews, contact methods | bash-365.com | Domain |
| Storefront, till, receipts | 1984-bookstore | Domain |

## Phases

Phases 2 and 3 both need only Phase 1, so they can run side by side. The shortest route to a working theme screen on one site is 0, 1, 3.

### Phase 0 — Make it safe (no visible change)

| Work | Repo | Done when |
| --- | --- | --- |
| Push the six November branches | six repos | Each is on GitHub |
| Pin every Jekyll site to the first release holding today's `main` (1.35.0, waiting in zer0-mistakes [#717](https://github.com/bamr87/zer0-mistakes/pull/717)) | six sites | Each `remote_theme` names a tag and the site builds unchanged |
| Replace the missing `dark` skin with a named one | it-journey, bamr87.github.io | The page looks the same and its contrast is reported |
| Update the epic: mark what is built, add the theme screen and the console base | hub | #1450 matches this plan |
| Correct the documents that still say the hub owns tokens and shell | hub | [FRONTEND-PLATFORM.md](FRONTEND-PLATFORM.md) and [FRONTEND.md](specs/FRONTEND.md) UPS-FE-70 to 73 agree with § 38 |

### Phase 1 — Tokens and themes (zer0-mistakes)

| Work | Epic | Done when |
| --- | --- | --- |
| Land the token package and command | DS-02, 04 | Merged; its tests run in CI |
| Inventory tokens and components fleet-wide | DS-01 | One checked row per item, with its destination |
| Make the corrected console palette and form the base; keep the old base as a named skin | new | All text pairs pass AA in light and dark |
| Add high contrast, density and designs as token sets | DS-03 | Every skin and design passes in every mode |
| Generate the theme's Sass from the source | DS-05 | Rendered CSS for existing skins is unchanged |
| Style Dictionary trial | DS-04 | Adopted, or the reason is recorded |
| Console and terminal dash read the generated palette | DS-26 | `fleetcore/theme.py` holds no colour of its own |

### Phase 2 — Shell and components (zer0-mistakes)

| Work | Epic | Done when |
| --- | --- | --- |
| Move the shell in, add ADR 0031's regions and the three presets | DS-25, 26 | One demo page per preset passes axe and keyboard tests |
| Add the source link | #1466 | Every preset carries it |
| Write the component contracts, starting with the console's set | DS-08 | Each names parts, states, tokens and keys |
| Ship the Mantine theme, shadcn registry and Bootstrap mapping | DS-14 to 17, 27 | The same sample screen in each library matches the contract |

### Phase 3 — The theme screen

| Work | Repo | Done when |
| --- | --- | --- |
| Editor element from the zer0-CMS logic | zer0-mistakes | Modify, preview and check work on a Jekyll page, a React app and a Django page |
| `theme-commit` operation: preview, confirm, draft pull request | hub | A theme edited on a site arrives as a pull request holding only its design files |
| Same commit from the public console | hub | Works with a connected token, and refuses a stale edit |
| Replace the CMS panels and the theme's older customizer pages | zer0-CMS, zer0-mistakes | One editor remains |

### Phase 4 — Pilots, one per library

| Pilot | Why |
| --- | --- |
| Harness Console (Mantine) | It is the reference, so it must run on the shared version without changing how it looks |
| it-journey (Jekyll) | Its skin is already built on a branch |
| arch (React) | Small, and already uses `--fleet-*` names |
| email (static HTML served by FastAPI) | One stylesheet and one page, with no build step |

Each pilot is edited, previewed and committed once from its own theme screen, with before and after screenshots.

### Phase 5 — Fan-out

At most five pull requests open at a time, each wave merged before the next. A repo's checks turn from warning to failure when its pull request merges.

| Wave | Repos | Preset | Notes |
| --- | --- | --- | --- |
| 1 | bamr87.github.io, lifehacker.dev, bash-365.com, year-of-ai, ai-world-view | `site` | Each keeps its colours as a skin and moves to the `console` design in its own pull request |
| 2 | zer0-CMS, law-ai, gitorio, cv-pro, fredgar-ai | `app` | Tokens first, shell second. law-ai needs its own amendment; year-of-ai in wave 1 needs a genome entry |
| 3 | djangoerp, 1984-bookstore, ragio-ai, ocrmd, bash-365-apex | `app`, `site` | 1984-bookstore keeps its strong brand as a skin |
| 4 | rewind-arcade, bashcrawl, README, label-studio, vs-sonic-pi | `strip`, tokens | Menus and settings only; the games' art is untouched |
| 5 | godotgo, fleet-mobile | tokens | Generated constants, not a web shell |

Also included when touched: the `skills` docs site and `githubai`, whose registry entries say they have no frontend although both contain one.

### Phase 6 — Remove the duplicates

Delete `tools/console/design-system`, the console's own shell code, the theme's old skin editor and customizer scripts, and each repo's private token file. Turn on the drift report for versions that fall behind (DS-19, DS-24).

## How we will know it worked

- Every registry frontend names a pinned design-system version, and none carries a private palette.
- One sample screen, rendered in Bootstrap, shadcn and Mantine, has matching sizes, colours and states.
- A theme change on any adopted site goes from edit to draft pull request without opening an editor or a terminal.
- axe reports no serious violation on any adopted site in light, dark or high contrast.
- The console looks the same before and after it moves onto the shared version, apart from the contrast corrections.

## Risks

| Risk | Answer |
| --- | --- |
| A theme release breaks every site at once | Pins from Phase 0; releases reach a site only by its own pull request |
| Sites lose their identity | Colour, type, logo and background stay theirs; only structure and behaviour are shared |
| The shell element and React both change the same page nodes | The November console branch already ran this way; repeat its tests on the new regions |
| Three libraries drift apart | The shared sample screen is compared in CI on every zer0-mistakes change |
| Too many pull requests in flight | Waves of five, and a wave waits for room under § 36 |

## Decisions for Amr

| # | Question | Recommendation | If the answer is no |
| --- | --- | --- | --- |
| 1 | Should the Jekyll sites move to the console look, or only share its tokens and shell? | Move, one pull request per site, keeping each site's colours | They stay on `classic`; the fleet shares colour roles and shell but not component style |
| 2 | Keep Mantine for the console and zer0-CMS? § 33 names shadcn as the standard and allows Mantine only until a rework | Keep it and record an ADR. The console is the reference and has about 60 pages on Mantine | The console is rebuilt on shadcn before Phase 2, which delays everything after it |
| 3 | Is a draft pull request the right meaning of "commit"? | Yes: it matches § 11.8, and the build checks the theme before it goes live | Direct commits to `main` need a rule change |
| 4 | Ship the package by npm as well as by copied, checksummed files? | Copied files first; publish when a React repo asks for it | Publishing is a release you approve either way |

## Not verified

- The November shell, CMS and site branches were test-merged but not rebuilt or run. Only the token package's tests were run.
- The feature table and vocabulary count come from searches of the checkouts; arch and 1984-bookstore were read as file lists on GitHub.
- Lit, Octokit and the shadcn registry are named from their documented purpose and have not been tried here.
