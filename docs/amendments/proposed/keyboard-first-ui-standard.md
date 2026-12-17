<!-- kit: governance v0.1.0 -->
# NEW — Keyboard-first UI: full keyboard navigation, remappable shortcuts and shortcut tooltips

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-16
- **Proposed by:** Grok Bot, at Amr's request on a voice call on 2026-12-16: a fleet-wide UI/UX accessibility and power-user standard (full keyboard navigation, customizable shortcuts, contextual tooltips that show the shortcut), plus a second layer, a shared implementation framework so the rule is automatic and conflict-free rather than per-repo rework.
- **Ratified by:** (blank until merged)
- **Affects:** constitution § 39 (new); extends § 15, § 18, § 20, § 26 and § 33; feature `HUB-NEW:keyboard-first-ui-standard`; requirement `FR-NEW:keyboard-first-ui-standard`
- **Supersedes:** none (extends § 33 `standard-ui-ux-toolkit`; its accessibility gate stays in force)
- **Related amendments:** the governance cluster of 2026-12-16 — this record (§ 39, including the shared UI keyboard framework), [`inherit-shared-capabilities`](inherit-shared-capabilities.md) (§ 40), [`standards-validation-audit`](standards-validation-audit.md) (§ 41), [`governance-as-infrastructure`](governance-as-infrastructure.md) (§ 42, which carries the legal-alignment model), and repo genesis § 38 ([`repo-genesis-xe`](repo-genesis-xe.md), PR [#1364](https://github.com/bamr87/bamr87/pull/1364)). The five form one coherent set awaiting Amr's ratification by merge; each is ratified only by its own merge.
- **Legal mapping** (orienting citations, not legal advice): WCAG 2.2 — 2.1.1 Keyboard (A), 2.1.2 No Keyboard Trap (A), 2.1.4 Character Key Shortcuts (A), 2.4.3 Focus Order (A), 2.4.7 Focus Visible (AA), 2.4.11 Focus Not Obscured (AA), 1.4.13 Content on Hover or Focus (AA), 4.1.2 Name, Role, Value (A); WAI-ARIA Authoring Practices Guide (keyboard and tooltip patterns); Section 508 (Revised, which incorporates WCAG 2.0 AA); Americans with Disabilities Act (Titles II and III, as courts and the DOJ apply web-accessibility duties). Categories are defined in [`governance-as-infrastructure`](governance-as-infrastructure.md), Legal alignment.

## Context

Fleet front ends are built by agents across web apps, VS Code extensions, terminal UIs and generated interfaces. Today keyboard access, shortcut choices and help text are decided per repo and per pull request, so the result depends on who wrote the surface. WCAG 2.2 already requires keyboard operability and governs hover and focus content, and power users expect shortcuts they can learn and remap. Nothing in the constitution states this as a fleet rule, and nothing gives agents a shared implementation or a gate that checks it.

§ 33 makes accessibility a quality gate (axe-core and Playwright) for web surfaces. It does not require keyboard coverage of every control, shortcut documentation, remapping, or tooltips that reveal shortcuts.

### Build-vs-adopt (surveyed 2026-12-16)

| Need | Option | Decision |
| --- | --- | --- |
| Web keyboard and ARIA rules | WCAG 2.2, WAI-ARIA APG | **Adopt** as the normative reference. |
| Static a11y lint (web) | `eslint-plugin-jsx-a11y`, `eslint-plugin-vuejs-accessibility`, `@angular-eslint` template a11y rules | **Adopt** for the matching stack. |
| Rendered a11y checks | axe-core (`@axe-core/playwright`), pa11y | **Adopt**; already in the `ux-audit` and `site-quality` kits. |
| Keyboard walkthrough in tests | Playwright keyboard APIs (`page.keyboard.press`, Tab-order assertions) | **Adopt**. |
| Focus management, web | Focus-trap and roving-tabindex primitives in component libraries the § 33 toolkit already uses (for example Radix primitives) | **Adopt where the stack has one**; the framework wraps it behind one adapter interface. |
| Shortcut handling, web | Small maintained libraries (for example `hotkeys-js`, `tinykeys`) or the platform | **Candidate to adopt** inside the web adapter; the registry stays the fleet's own contract. |
| VS Code shortcuts | VS Code contribution points `contributes.commands`, `contributes.keybindings`, `contributes.menus`, `when` clauses, and the user's `keybindings.json` | **Adopt**: the editor already gives users remapping; the manifest mirrors these fields. |
| VS Code extension lint | `@vscode/vsce` packaging validation and extension-manifest checks | **Adopt** for manifest validation. |
| TUI shortcuts | The TUI framework's key bindings (Textual `BINDINGS`, Bubble Tea key maps, prompt_toolkit bindings) | **Adopt** through the TUI adapter; bindings come from the registry. |
| Binding-conflict data | VS Code default keybindings; macOS, Windows and Linux desktop shortcuts; major browser shortcuts | **Adopt** as a checked-in reserved-binding list the conflict check compares against. |

**Build:** only the thin fleet layer: the registry contract and manifest schema, the adapter interfaces, the tooltip binding, and the conformance checker. Everything else is adopted.

## Amendment

Add to `docs/constitution.md`:

> ## 39. Keyboard-first UI: full keyboard navigation, remappable shortcuts and shortcut tooltips
>
> _(amendment `keyboard-first-ui-standard`, numbered at merge — see the [amendment log](amendments/README.md); follows § 35 on `main`, proposed § 36 (PR [#1288](https://github.com/bamr87/bamr87/pull/1288)), proposed § 37 (PR [#1348](https://github.com/bamr87/bamr87/pull/1348)) and proposed § 38 (PR [#1364](https://github.com/bamr87/bamr87/pull/1364)), so this is § 39 and may be renumbered if merge order changes; extends § 15, § 18, § 20, § 26 and § 33; feature `HUB-NEW:keyboard-first-ui-standard`; requirement `FR-NEW:keyboard-first-ui-standard`)_
>
> 1. **Scope** — this section applies to every front-end surface in every repository under `bamr87` and the organizations the hub lists in `hub.owners` (today `bash-365`, `year-of-ai` and `ai-world-view`): web apps and sites, VS Code extensions and webviews, CLI tools with a terminal UI, editor and console interfaces, and any user interface an agent generates or changes. It binds every agent that creates or updates such a surface.
> 2. **Full keyboard navigation** — every interactive element can be reached and operated with the keyboard alone, in a logical order, with a visible focus indicator and no keyboard trap (Esc or the documented exit leaves every overlay, menu and dialog). Primary actions have a documented set of keyboard shortcuts, published in the surface's help, README or command reference.
> 3. **Customizable shortcuts** — shortcuts can be customized and remapped by the user, and the user's choices persist. A surface uses the host's own remapping where the host provides it (VS Code `keybindings.json`, the terminal's or shell's configuration); otherwise it offers its own settings. Default shortcuts MUST NOT clash with common operating-system, desktop, browser or editor bindings (macOS, Windows, Linux, major browsers, VS Code). A default that must reuse a reserved binding is recorded as a deviation with its reason.
> 4. **Contextual tooltips with the shortcut** — every interactive element that has a shortcut or help text shows a contextual tooltip on pointer hover **and** on keyboard focus. The tooltip shows the element's help text and the shortcut that triggers it, in the user's current mapping, so mouse and keyboard users both discover the shortcut. Tooltips are accessible: the tooltip is associated with its element (`aria-describedby` or the platform equivalent), appears on focus as well as hover, stays visible while hovered, is dismissible with Esc without moving focus, and never traps focus (WCAG 1.4.13).
> 5. **Agents and feature records** — every repository's `AGENTS.md` references this section, and the feature-catalog convention records it: a `FEAT-NNN` entry for a UI feature, linked to its PRD requirement, lists the feature's shortcuts (action, default binding, whether remappable) and its tooltip coverage. The hub `AGENTS.md` and the `templates/` AGENTS templates gain that reference in a follow-up pull request by Claude Code.
> 6. **Acceptance criteria before a UI pull request** — before opening any pull request that adds or changes a user interface, the agent verifies and records in the pull request: (a) a keyboard-only walkthrough that reaches and operates every interactive element on the changed surfaces; (b) a shortcut map, documented and remappable; (c) a conflict check of the default bindings against common OS, browser and editor bindings; (d) tooltips on hover and on focus that show the shortcut; (e) automated accessibility checks where tooling exists (axe-core or pa11y for web, VS Code keybinding and manifest validation for extensions). A pull request that cannot meet an item says which item and why, and files the gap as an issue labelled `agent:hold`.
> 7. **Shared implementation framework** — the rule is met through one shared, versioned implementation, not per-repo rework. The canonical home is a hub kit, `templates/ui-keyboard/`, owned by **Platform Architect**, with its runtime published as a versioned package built from that kit. pandoc-forge is not the home: it is the canonical document input/output layer (§ 37, proposed), owned by Tools, and keyboard behaviour is not document conversion. A new repository is ruled out by the § 22 cap (the `bamr87` account holds 44 repositories against a cap of 42). No repository is created by this amendment.
>    1. **Building blocks** — (a) a **keyboard-shortcut registry**, the single source of truth mapping each action to its default shortcut, with `when` clauses and user overrides; (b) a **focus-management and roving-tabindex helper** for composite widgets, menus, dialogs and lists; (c) a **tooltip component** that automatically binds to its element and displays the action's current shortcut from the registry, on hover and on focus; (d) a **manifest** in the style of VS Code contribution points (`commands`, `keybindings`, `menus`, `when`), which VS Code extensions and web apps both consume, and which TUIs consume through their adapter.
>    2. **Core and adapters** — the core is framework-agnostic plain TypeScript/JavaScript with no UI-framework dependency. Thin adapters connect it to VS Code extensions (generating `contributes.keybindings` and commands from the manifest), web front ends (React and plain DOM, following § 33), and TUI/CLI tools (mapping registry bindings onto the TUI framework's key bindings).
>    3. **Lint and CI gate** — agents run a keyboard-conformance gate on every pull request that touches a UI surface. It fails when a surface lacks keyboard coverage, when a shortcut is used but not registered in the manifest, when a default binding conflicts with a reserved OS, browser or editor binding, or when an interactive element with a shortcut or help text has no tooltip that shows the shortcut. It works by diffing the manifest against the surfaces (declared actions and shortcuts against the controls found in source, the rendered DOM or the extension manifest), running static lint rules (`eslint-plugin-jsx-a11y` and equivalents), running axe-core or pa11y on rendered pages, and validating VS Code keybinding contributions and manifests. It is offered as a reusable workflow in `bamr87/.github` (owned by Fleet Ops), called from each repo's pull-request CI through the kit.
>    4. **Single upgrade path** — one version bump of the kit propagates to every consuming repository through the hub kit fan-out (`tools/fanout.sh --upgrade`, pull requests only). Versions follow semantic versioning; the kit supports the current and previous major for at least two minor releases or 90 days, whichever is longer, the compatibility window § 37 proposes for pandoc-forge. A breaking change is announced in the changelog and warns for at least one minor release before removal.
> 8. **Existing UI** — existing surfaces are grandfathered: they are not required to change at once. A surface that an agent touches is brought into conformance for the part it touches, and each repository's remaining gaps are recorded and picked up by the periodic standards audit (§ 41) as remediation issues labelled `agent:hold`.
> 9. **Rollout and enforcement** — the gate is warn-only per repository until that repository's adoption pull request lands, then a hard failure for that repository (amendment 0016). The kit, the package, the reusable workflow, the `AGENTS.md` references and the per-repo adoption pull requests are follow-up work, executed by Claude Code after ratification (§ 26). This pull request specifies them and adds none of them.
> 10. **Governance cluster** — this section is the first instance of the shared-capability principle (§ 40). Compliance is checked by the standards audit (§ 41), its lifecycle is tracked by the governance infrastructure (§ 42), and genesis (§ 38) applies it to every new repository's foundation.

## Consequences

- Keyboard access, remapping and shortcut discovery become one fleet rule for every surface agents build, with acceptance criteria agents record in each UI pull request.
- The shared kit makes compliance the default: shortcuts, focus behaviour and tooltips come from one registry and manifest, and one gate checks them.
- Follow-ups after ratification, by Claude Code: the `templates/ui-keyboard/` kit and package, the manifest schema, the adapters, the reusable workflow in `bamr87/.github`, the reserved-binding list, `AGENTS.md` and template references, feature-catalog fields for shortcuts and tooltip coverage, and per-repo adoption PRs.
- Work-order outline: (1) manifest schema and registry core; (2) focus helper and tooltip component; (3) VS Code, web and TUI adapters; (4) conformance checker and reusable workflow, warn-only; (5) fan-out and adoption.
- Existing surfaces change when touched or when the audit files a held remediation issue.

## Alternatives considered

- **Per-repo guidance only.** Rejected: it is the status quo and drifts.
- **pandoc-forge as the home.** Rejected: different domain and owner (Tools, document I/O), and it would couple UI runtime code to a document toolchain.
- **A new shared-kit repository.** Rejected: the § 22 cap is already exceeded (44 of 42), and hub kits under `templates/` with `tools/fanout.sh` are the fleet's existing pattern for shared standards.

## Ratification

This amendment is ratified only when Amr merges the pull request that carries it (§ 8.3). No agent merges, approves or closes it.
