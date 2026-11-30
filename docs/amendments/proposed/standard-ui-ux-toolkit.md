<!-- kit: governance v0.1.0 -->
# NEW — The fleet's standard UI/UX toolkit for new and reworked React/web surfaces

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-11-29
- **Proposed by:** Grok Bot, at Amr's request on 2026-11-29: incorporate this list of 17 GitHub UI/UX tools into the platform
- **Ratified by:** (leave blank until merged)
- **Affects:** constitution § 33 (new); extends § 18, § 15 and § 10.8; feature `HUB-NEW:standard-ui-ux-toolkit`; requirement `FR-NEW:standard-ui-ux-toolkit`; AGENTS.md pointer deferred (the always-on text is already at the 32,000-character cap)
- **Supersedes:** none (adds § 33; does not replace § 18, [FRONTEND-PLATFORM.md](../../FRONTEND-PLATFORM.md), the zer0 theme, or existing Mantine surfaces)
- **Related:** amendment [0016](../0016-fleet-design-consistency.md) (§ 18), amendment [0008](../0008-harness-prior-art-research.md) (prior art / build-vs-adopt), amendment [0010](../0010-major-change-evidence.md) (§ 15 visual evidence), [docs/FRONTEND-PLATFORM.md](../../FRONTEND-PLATFORM.md), [docs/DESIGN-HARMONIZATION.md](../../DESIGN-HARMONIZATION.md), [docs/UX-HARNESS.md](../../UX-HARNESS.md), [ADR 0005](../../adr/0005-console-as-fleet-portal.md), `templates/ux-audit/` (Playwright + axe evidence already), specs UPS-FE, 0016's warn-then-fail rollout, constitution § 26

## Context

Constitution § 18 already requires one design language (shared tokens, light and dark themes), one app shell, and the zer0 theme for Jekyll sites, with visual evidence under § 15. [FRONTEND-PLATFORM.md](../../FRONTEND-PLATFORM.md) standardizes the layers *between* frameworks (tokens, components, shell, identity, contracts, registry) and does not pick a single UI framework. The Harness Console and `zer0-CMS` are React + Mantine; several other React apps already use Vite or Next.js with Tailwind (`gitorio`, `law-ai`, `bashcrawl`, `rewind-arcade`, `cv-pro`, `fredgar-ai`). The `ux-audit` kit already collects Playwright and axe-core evidence, but that is an opt-in kit, not a fleet-wide toolkit standard.

The 17 tools Amr sent on 2026-11-29 are an adopted stack for generating design systems, prototyping, building accessible React interfaces, and gating quality. Without a constitutional rule, new React work can still pick a different component library, and the existing § 18 token/shell rules have no standard way to implement controls, icons, motion, toasts, charts or accessibility CI.

A 2026-11-29 read-only check of each GitHub URL (live API, default branch) found every repository present and not archived. Two URLs redirect to a new canonical home, which this record uses going forward:

- Motion: `https://github.com/framer/motion` redirects to [`motiondivision/motion`](https://github.com/motiondivision/motion) (same repository id; MIT).
- cmdk: `https://github.com/pacocoursey/cmdk` redirects to [`dip/cmdk`](https://github.com/dip/cmdk) (MIT).

Licenses are all OSI-approved. Two are copyleft MPL-2.0 (Penpot, axe-core). Lucide's GitHub license field is `Other` because the file is dual-licensed (ISC for Lucide, MIT for icons derived from Feather); both are OSI-approved. UI UX Pro Max is an AI agent skill (MIT), not a runtime library, and must not be shipped as a production dependency. shadcn/ui and Magic UI are copy-into-the-repo registries, not versioned runtime packages. shadcn/ui's topics now also mention Base UI; this amendment still adopts Radix as the accessible-primitive layer, and a move to Base UI needs an ADR (item 5).

This amendment writes the toolkit rule in the hub. It does not replace § 18 tokens or the shared shell, and it does not force non-React stacks onto React. The seed kit, shared package, CI gates and per-repo adoption are follow-up work, executed by Claude Code after ratification (constitution § 26).

## Amendment

Add constitution § 33:

> 1. **Standard toolkit** — new or substantially reworked React/web UI surfaces use the fleet's standard UI/UX toolkit (the 17 tools Amr adopted on 2026-11-29), grouped as design and prototyping, foundation, interaction and motion, data visualization, and quality gates. The catalog, canonical repositories, licenses and roles live in the amendment record.
> 2. **Tokens still win** — the toolkit consumes the fleet's shared design tokens and the shared app shell (§ 18). It does not replace them. shadcn/ui components are copied into the repo and restyled with those tokens; a repo does not fork the token source.
> 3. **Scope** — the component and styling layers apply to new or reworked React/web UIs. Existing non-React stacks (the zer0 Jekyll theme family, Django templates, static HTML, Godot, native and terminal UIs) stay exempt from those layers by default. Existing Mantine (or other) React surfaces may remain until a rework PR, recorded as a temporary deviation.
> 4. **Quality gates** — accessibility is a gate. axe-core and Playwright apply to every public or operator-facing site where feasible, including exempt stacks. Storybook is required where a repo maintains a shared or multi-state component library. These gates extend the existing `ux-audit` kit and § 15 visual evidence; they do not replace them.
> 5. **Deviation** — a departure from the toolkit (a different library, skipping a layer, or keeping a legacy stack past a rework) is recorded as an ADR, or as a standard deviation the § 15 completeness review accepts. Additions or replacements still follow prior-art research and a build-vs-adopt decision (§ 10.8 / amendment 0008).
> 6. **Design for failure** — toolkit choices are reviewed for failure modes (inaccessible motion, missing focus management, toast or overlay leakage, chart data that cannot be read without color, prototype-to-code drift) and for recovery (axe/Playwright CI, `prefers-reduced-motion`, ADR deviations). This feeds design-governance review when that process is in force.
> 7. **Rollout** — checks are warn-only per repo until that repo's adoption PR lands, then a hard failure for that repo (amendment 0016). The seed kit, shared component package, CI gates and per-repo PRs are follow-up work, executed by Claude Code after ratification (§ 26). This pull request does not add them.

### The 17-tool catalog

Canonical GitHub URLs are the live homes as of 2026-11-29. Roles are the ones Amr listed, grouped into layers.

| Layer | Tool | Role | Canonical repository | License | Notes |
| --- | --- | --- | --- | --- | --- |
| Design / prototyping | UI UX Pro Max | Generate design systems | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | MIT | AI agent skill, not a runtime library; do not ship it in production bundles |
| Design / prototyping | Penpot | Build clickable prototypes | [penpot/penpot](https://github.com/penpot/penpot) | MPL-2.0 | Prefer the hosted product or a self-hosted instance as a tool; shipping modified Penpot source carries MPL obligations |
| Foundation | shadcn/ui | Customize ready-made components | [shadcn-ui/ui](https://github.com/shadcn-ui/ui) | MIT | Copy-into-repo registry; restyle with fleet tokens |
| Foundation | Radix UI | Build accessible controls | [radix-ui/primitives](https://github.com/radix-ui/primitives) | MIT | Accessible primitive layer under shadcn/ui |
| Foundation | Tailwind CSS | Style responsive layouts | [tailwindlabs/tailwindcss](https://github.com/tailwindlabs/tailwindcss) | MIT | Maps fleet tokens to utilities; several React apps already use it |
| Foundation | Lucide | Add consistent icons | [lucide-icons/lucide](https://github.com/lucide-icons/lucide) | ISC (Feather-derived icons also MIT) | GitHub license field shows `Other` because of the dual-license file; both licenses are OSI-approved |
| Interaction / motion | Motion | Animate layouts and gestures | [motiondivision/motion](https://github.com/motiondivision/motion) | MIT | `framer/motion` redirects here; honour `prefers-reduced-motion` |
| Interaction / motion | Magic UI | Add animated borders and effects | [magicuidesign/magicui](https://github.com/magicuidesign/magicui) | MIT | Copy-into-repo; use sparingly and accessibly |
| Interaction / motion | Floating UI | Anchor tooltips and popovers | [floating-ui/floating-ui](https://github.com/floating-ui/floating-ui) | MIT | |
| Interaction / motion | cmdk | Build searchable command menus | [dip/cmdk](https://github.com/dip/cmdk) | MIT | `pacocoursey/cmdk` redirects here; aligns with the shell's ⌘K palette |
| Interaction / motion | Sonner | Show toast notifications | [emilkowalski/sonner](https://github.com/emilkowalski/sonner) | MIT | |
| Interaction / motion | Embla Carousel | Create swipeable galleries | [davidjerleke/embla-carousel](https://github.com/davidjerleke/embla-carousel) | MIT | |
| Interaction / motion | dnd kit | Drag and reorder cards | [clauderic/dnd-kit](https://github.com/clauderic/dnd-kit) | MIT | |
| Data visualization | Recharts | Build interactive charts | [recharts/recharts](https://github.com/recharts/recharts) | MIT | Charts must remain readable without color alone |
| Quality gates | Storybook | Preview component states | [storybookjs/storybook](https://github.com/storybookjs/storybook) | MIT | Required where a repo maintains a shared or multi-state component library |
| Quality gates | axe-core | Catch accessibility issues | [dequelabs/axe-core](https://github.com/dequelabs/axe-core) | MPL-2.0 | Already used by `templates/ux-audit/`; OSI copyleft as a test dependency |
| Quality gates | Playwright | Test across browsers | [microsoft/playwright](https://github.com/microsoft/playwright) | Apache-2.0 | Already used by `templates/ux-audit/` |

### Repos in scope (from the hub frontend registry)

Component and styling layers apply to **new or substantially reworked** React/web UI surfaces. The registry as of this writing (`docs/FRONTEND-PLATFORM.md`) lists:

| Repo | Current framework | Toolkit implication |
| --- | --- | --- |
| hub Harness Console (`tools/console/web`) | React + Mantine | Keep Mantine until a rework PR; a rework adopts the toolkit and keeps the § 18 shell |
| `zer0-CMS` | react-mantine + VS Code + Django | Same temporary Mantine deviation until rework |
| `gitorio` | react-vite-tailwind | Already on the foundation layer; converge the rest incrementally |
| `law-ai` | nextjs-tailwind | Already on the foundation layer; converge the rest incrementally |
| `fredgar-ai` | react-vite + Django | Already on Vite/React; converge to the toolkit on rework |
| `bashcrawl` | react-vite-tailwind | Game type, tokens tier; React UI still uses the toolkit when reworked |
| `rewind-arcade` | react-vite-tailwind-canvas | Same as bashcrawl for its React/web surface |
| `cv-pro` | react-vite-tailwind | Already on the foundation layer; converge the rest incrementally |

`githubai` is currently registered with no frontend (generated repo app only). It enters this scope when it gains a React/web UI.

Exempt from the component and styling layers by default, but in scope for axe-core and Playwright where feasible: Jekyll/zer0 sites (`it-journey`, `zer0-mistakes`, `bamr87.github.io`, `lifehacker.dev`, `year-of-ai.github.io`, `ai-world-view.github.io`, `bash-365.com`), Django templates (`djangoerp`), static HTML (`ocrmd`, `bash-365-apex`, `ragio-ai`), Godot (`godotgo`), native (`fleet-mobile`), terminal UIs, CLIs, libraries, forks, and archived or retired repos. § 18 token rules still apply to the tiers that document already names.

No `bash-ui` repository or workstream was found in the bamr87 account or the year-of-ai, ai-world-view, bash-365 or EissaLab orgs. A shared React component package, if one is needed, should extend the planned `@bamr87/fleet-components` / `@bamr87/fleet-shell` line rather than mint a new repo under the § 22 cap, unless Amr authorizes a consolidation.

## Consequences

- **Hub, this PR.** Constitution § 33, this record, a feature fragment (`HUB-NEW:standard-ui-ux-toolkit` / `FR-NEW:standard-ui-ux-toolkit`), and a changelog fragment. AGENTS.md is not edited: [bamr87/bamr87#999](https://github.com/bamr87/bamr87/pull/999) failed CI by adding a convention line that took the always-on text over the 32,000-character cap, and [bamr87/bamr87#1009](https://github.com/bamr87/bamr87/pull/1009) deferred its pointer for the same reason. A short pointer is follow-up, once cap room is cut to pay for it. This pull request stays a constitution change and does not add templates, packages or CI workflows.
- **Overlap with existing standards.** § 18 tokens, shell, ownership, conformance and evidence still bind. FRONTEND-PLATFORM's "standardize the layers between frameworks" still binds: this toolkit is the React implementation of those layers, not a mandate that every frontend become React. The `ux-audit` kit and UPS-FE accessibility/visual rules are extended, not replaced. Mantine in the console and `zer0-CMS` is a recorded temporary deviation until rework, not a silent second standard.
- **Seed kit and shared package, follow-up (Claude Code, after ratification).** A hub kit (token-mapped Tailwind/shadcn baselines, Storybook, Playwright and axe snippets) and, if needed, a shared React component package beside `@bamr87/fleet-components`. This pull request does not add those directories. Draft follow-up Fleet issues are saved at `/workspace/drafts/ui-toolkit-followups.md` and are not filed here.
- **Verification, follow-up.** `tools/conformance.py` and the ux-audit / fleet-doctor path check that a new or reworked React surface uses the toolkit (or a recorded ADR / deviation), and that axe-core and Playwright run where feasible. Warn-only per repo until that repo's adoption PR lands, then a hard failure (amendment 0016).
- **Rollout, after ratification, executed by Claude Code (§ 26), PR-only, never merged by an agent.** (1) Seed kit, conformance / doctor check, and CI gate snippets in a hub PR. (2) Shared package, only if the planned fleet component line is the right home. (3) Fan-out to each in-scope React surface, one PR per repo, with § 15 evidence. A repo opts out only by a recorded ADR or a deviation the § 15 completeness review accepts.

## Fan-out plan

After ratification, in this order. Each step is a pull request, never merged by the agent.

| # | Scope | What goes out | Why this order |
| --- | --- | --- | --- |
| 1 | **The hub** | Seed kit, conformance / doctor check, CI snippets for axe and Playwright, a short AGENTS.md pointer if the cap allows | The hub is the reference and proves the kit on itself |
| 2 | **React apps already on Tailwind** (`gitorio`, `law-ai`, `cv-pro`, `bashcrawl`, `rewind-arcade`, `fredgar-ai`) | Align shadcn/Radix/Lucide and the quality gates; fill missing toolkit layers | Smallest honest diffs; they already share the foundation |
| 3 | **Mantine surfaces** (Harness Console, `zer0-CMS`) | Rework to the toolkit, or record a longer-lived ADR if Mantine should stay | Higher cost; tokens and the § 18 shell must survive the rework |
| 4 | **Sites and other exempt stacks** | axe-core and Playwright where feasible, through the ux-audit kit; no component-stack rewrite | Quality gates only |
| 5 | **New React surfaces** (including `githubai` if it gains a web UI) | Start on the toolkit | No legacy to migrate |
