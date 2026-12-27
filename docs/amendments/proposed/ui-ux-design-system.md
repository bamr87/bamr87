<!-- kit: governance v0.1.0 -->

# NEW — UI/UX design system: zer0-mistakes is the master theme repo for the entire fleet

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-26
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-26: "i need to establish, define, organize, and centralized a UI/UX design system and framework that can be maintained and applied across any/all repos. We will use zer0-mistakes as the core repo for everything ui/UX design related but applies to all frontend frameworks, not just jekyll. this needs to be a constitutional amendment and epic. the design system should have a similar studio/integration as the bamr87/arch repo. add the project plan, backlog, etc."
- **Ratified by:**
- **Affects:** constitution § 38 (new); amends § 18.2 and § 18.3 (the shared app shell and the design tokens both move from the hub to `bamr87/zer0-mistakes`, the master theme repo for the entire fleet); PRD and feature ids: none
- **Supersedes:** none (extends § 18 and § 33; does not replace the § 33 toolkit or the zer0 Jekyll theme)
- **Related:** epic [#1450](https://github.com/bamr87/bamr87/issues/1450) (project plan and phased backlog DS-01 to DS-24); constitution § 15, § 18, § 24, § 26, § 33, § 36.4, § 36.6; amendment [0016](../0016-fleet-design-consistency.md); amendment [0041](../0041-standard-ui-ux-toolkit.md); amendment [0049](../0049-build-align-reuse.md); [docs/FRONTEND-PLATFORM.md](../../FRONTEND-PLATFORM.md); the closed keyboard-first UI draft (PR [#1366](https://github.com/bamr87/bamr87/pull/1366), branch `docs/ui-keyboard-a11y-amendment`)

## Context

The fleet already asks for one design language. § 18 requires shared design tokens and light and dark themes on every front end, and § 33 says the standard UI/UX toolkit consumes those tokens. The tokens themselves are not in one place that every framework can use:

- `bamr87/zer0-mistakes` keeps the `--zer0-*` tokens in `_sass/tokens/` (colour, spacing, radius, typography, shadow, motion, breakpoints, layers), seven skins in `_sass/theme/_skins.scss`, and a Claude Design mirror in `_design-system/tokens/*.css`, kept in step by `scripts/design-system-check.rb`. Beside the theme is **zer0 studio** (`studio/`), a Rails workbench that edits tokens and skins, checks WCAG contrast, runs a design doctor, previews the docs site, audits consumer sites and reports pin drift from `_data/consumers.yml`.
- The hub's [docs/FRONTEND-PLATFORM.md](../../FRONTEND-PLATFORM.md) plans one W3C Design Tokens JSON source, built with Style Dictionary into `--fleet-*` CSS custom properties as `@bamr87/fleet-tokens`. No such package or JSON source is committed in the hub. `bamr87/arch` follows those names in `frontend/src/theme.css`.
- § 18.3 says the hub owns the tokens and the shell package, and Sites owns the zer0 theme family.

So a React, Django or console surface can follow a different token set from a Jekyll site, and nothing names one studio where the design system is inspected, checked and consumed.

Amr asked on 2026-12-26 for one UI/UX design system, maintained in `bamr87/zer0-mistakes`, that applies to every frontend framework, with a studio and integration model like `bamr87/arch`.

After reviewing the first draft of this proposal, Amr directed on 2026-12-26: "The app shell should be defined in zer0-mistakes as well. Converge, sync, and extend the design systems to be frontend framework agnostic. It will be the master theme repo for the entire fleet." This revision moves the app shell, as well as the tokens, to `bamr87/zer0-mistakes`, and requires the hub's `--fleet-*` tokens and app shell to converge into it and sync from it.

## Build, align, and reuse review (§ 10.8)

Internal reuse comes first. Licenses and star counts were read from GitHub on 2026-12-26.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| `bamr87/zer0-mistakes` `_sass/tokens/`, `_sass/theme/_skins.scss`, `_design-system/`, `scripts/design-system-check.rb` | MIT | Reuse | The existing tokens, skins, design-system mirror and parity check. They become generated outputs of one token source. |
| zer0 studio (`studio/`: Design / Tokens, Skins, Doctor, Previews; Sites audit; Update / Consumers) | MIT | Reuse and extend | Already the theme's design workbench, with digest-guarded writes, contrast checks and consumer audit. It becomes the Design Studio. No second studio app. |
| zer0 consumer kit (`_data/consumers.yml`, `scripts/propagate.rb`, `scripts/bin/audit-consumer`, `templates/consumer/`) | MIT | Reuse and extend | Existing pin registry, drift report and bump workflow for Jekyll consumers. Extend it to other frameworks. |
| `bamr87/arch` studio model (one file contract in git, doors on one core, generated outputs, checks, drift, library, read-only MCP, loopback only) | MIT | Align | The studio and integration model Amr named. |
| [docs/FRONTEND-PLATFORM.md](../../FRONTEND-PLATFORM.md) token layer and § 18 | — | Align | Already chooses W3C Design Tokens, Style Dictionary, `--fleet-*` names and a conformance registry. The `--fleet-*` names stay as aliases. |
| [W3C Design Tokens Community Group format](https://www.designtokens.org/) | W3C specification | Adopt | Framework-agnostic JSON source of truth for colour, typography, spacing, radii, elevation, motion and layers. |
| [style-dictionary/style-dictionary](https://github.com/style-dictionary/style-dictionary) | Apache-2.0 | Adopt | Compiles the tokens to CSS custom properties, SCSS, JS/TS, Tailwind and JSON. |
| [storybookjs/storybook](https://github.com/storybookjs/storybook) | MIT | Reference | Component catalog. § 33 already requires it where a repo keeps a shared component library. Use it only if the studio cannot show the components; do not run a second catalog. |
| [lit/lit](https://github.com/lit/lit) | BSD-3-Clause | Align | FRONTEND-PLATFORM.md names framework-neutral Web Components. A later option for shared primitives, not a requirement for the token foundation. |
| WCAG 2.2 AA, WAI-ARIA APG, axe-core (already a zer0 dev dependency), Playwright snapshots (already in zer0 `package.json`) | W3C / MPL-2.0 / Apache-2.0 | Adopt | Accessibility baseline and visual regression, with tools the repo already runs. |
| A new design-system repository or studio | — | Build: rejected | § 36.6 (one home per concern) and the § 22 repository cap. |

## Amendment

Add constitution § 38:

> ## 38. UI/UX design system
>
> _(amendment `ui-ux-design-system`)_
>
> 1. **One home** — `bamr87/zer0-mistakes` is the master theme repo for the entire fleet and the single canonical repository for the fleet's UI/UX design system. It owns the unified design tokens, skins, the app shell (navigation, header, sidebar, footer, layout chrome, the theme switcher, and the frontend shell contract), component primitives, guidelines and the Design Studio. It applies to every frontend framework, including Jekyll, React, Vite, Next.js, Django and HTMX, static HTML, and the harness console and dashboards. This changes § 18.2 and § 18.3: the shared app shell is defined in `bamr87/zer0-mistakes`, not in the hub. `bamr87/bamr87` and every other frontend repo consume the tokens and the shell from `bamr87/zer0-mistakes`. A repository may extend the design system, and does not fork it (§ 18.3).
> 2. **Token-first, framework-agnostic contract** — the source of truth is one set of design tokens in the W3C Design Tokens (DTCG) JSON format, covering colour, typography, spacing, radii, elevation, motion, breakpoints and layers, with light, dark and high-contrast themes and the zer0 skins. A build compiles them into CSS custom properties, SCSS, JavaScript or TypeScript, and a JSON manifest. The existing `--zer0-*` names stay, and the hub's `--fleet-*` names stay available as aliases while repositories migrate. Existing fleet design systems, including the hub's `--fleet-*` tokens and the hub app shell described in `docs/FRONTEND-PLATFORM.md`, in `bamr87/arch` and in the harness console, converge into `bamr87/zer0-mistakes` and sync from it. They are extended there into framework-agnostic token and shell contracts, with adapters for Jekyll layouts, React/TypeScript, Django/HTMX base templates, plain HTML/CSS, and dashboards. No repository invents a parallel palette, type scale, spacing scale or app shell.
> 3. **Design Studio and consumer integration, on the `bamr87/arch` model** — the design system is maintained in a Design Studio in `bamr87/zer0-mistakes`, extending the existing zer0 studio rather than adding another app. Like arch, the token files in git are the truth; generated outputs are never edited by hand; the studio, a command line and a read-only agent interface work on the same core; checks name the fix; a drift check compares each consumer with the pinned version; and a library holds guidelines and component contracts. Consumers take a pinned version through a thin adapter for their framework and record that pin in a small design manifest. Coding agents read a machine-readable contract (`DESIGN.md` and the token manifest) and use the design system's tokens and components instead of ad-hoc CSS.
> 4. **Accessibility, keyboard and tooltip baseline** — the design system meets WCAG 2.2 AA: text contrast of at least 4.5:1 (3:1 for large text and user-interface parts) in every theme and skin, visible focus, and every control operable by keyboard. Keyboard navigation, remappable shortcuts and shortcut tooltips follow the fleet keyboard-first UI standard when one is ratified; until then they follow WCAG 2.2 and the WAI-ARIA Authoring Practices. The closed draft in PR #1366 is not in force.
> 5. **Proportional adoption** — checks are warn-only for a repository until that repository's adoption pull request lands, then a hard failure for that repository (§ 18.4). Existing sites and apps migrate incrementally, and keep their current look through aliases until they do. Content-only repositories with no front end they control, CLIs, libraries without a UI, and archived or retired repositories are exempt, as in § 18.6.
> 6. **Rollout** — Claude Code implements this after ratification (§ 26), following the epic [#1450](https://github.com/bamr87/bamr87/issues/1450): the token foundation, the Design Studio, the framework adapters, consumer pinning and drift checks, and documentation with visual regression. This amendment's pull request adds none of them. Nothing on the maintainer's machines changes until he approves that deploy (§ 10.5).

Amend constitution § 18.2 from:

> 2. **One shell** — app front-ends use the shared app shell from the hub (the Harness Console shell, roadmap FF-0032): collapsible, manageable, customizable regions with the same navigation model. Jekyll sites keep the zer0 theme (§ 14), which consumes the same tokens.

to:

> 2. **One shell** — app front-ends use the shared app shell defined in `bamr87/zer0-mistakes` (§ 38), the master theme repo for the entire fleet: collapsible, manageable, customizable regions with the same navigation model, covering navigation, header, sidebar, footer, layout chrome and the theme switcher. Jekyll sites keep the zer0 theme (§ 14), which consumes the same tokens and the same shell contract.

§ 18.2 is amended with § 18.3 so the constitution does not still say the shared shell comes from the hub.

Amend constitution § 18.3 from:

> 3. **Ownership** — the hub owns the tokens and the shell package; Sites owns the zer0 theme family; a repo may extend but not fork them.

to:

> 3. **Ownership** — `bamr87/zer0-mistakes` is the master theme repo for the entire fleet. It owns the shared design tokens and the shared app shell (§ 38): navigation, header, sidebar, footer, layout chrome, the theme switcher, and the frontend shell contract. `bamr87/bamr87` and every other frontend repo, regardless of framework, consume them from `bamr87/zer0-mistakes` and do not maintain a separate hub-owned shell or token system. Sites owns the zer0 theme family as maintained in that repo. A repo may extend but not fork them.

§ 34 stays unused: amendment 0042 notes it is reserved by the draft Django amendment. § 38 is the next free section on `main` after § 37 (amendment 0050, #1447, merged). Closed, unmerged proposals previously drafted § 38 (repo genesis, PR #1364) and § 39 to § 42 (PR #1366). They are not on `main`. If one is revived, it takes the next free section when it lands.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-26. Following the `build-align-reuse` precedent (#1437) and `ai-contributor-attribution` (#1447), this pull request adds the slug `ui-ux-design-system` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision. If he would rather wait for the freeze to end, the pull request can stay open or be closed and refiled after 2027-01-31.

## Consequences

- Every fleet front end has one design-system home, `bamr87/zer0-mistakes`, the master theme repo for the entire fleet, whatever framework it uses.
- `bamr87/zer0-mistakes` owns the unified design tokens, skins, app shell and component primitives. The hub and every other frontend repo consume them from there.
- Existing fleet design systems, including the hub's `--fleet-*` tokens and app shell, converge into `bamr87/zer0-mistakes` and sync from it, extended to be framework-agnostic.
- Tokens have one framework-agnostic source, compiled into the formats each framework reads. `--zer0-*` and `--fleet-*` keep working during migration.
- The existing zer0 studio grows into the Design Studio, with arch's contract: files in git, generated outputs, checks, drift, a library, and read-only access for agents.
- Accessibility stays at WCAG 2.2 AA, and a later keyboard-first standard plugs in rather than competing.
- Follow-up, after ratification and executed by Claude Code (§ 26): epic #1450, phases 0 to 4. This pull request does not change zer0-mistakes, arch, tokens, workflows or labels.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
