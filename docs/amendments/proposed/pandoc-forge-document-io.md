<!-- kit: governance v0.1.0 -->
# NEW — pandoc-forge is the fleet's canonical document input/output layer

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-16
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-16 (t715u): "build an epic, plan, and governance model to use pandoc as the core tool/framework to input/output all documentation forms for all repos/frameworks … the goal is to have a universal document/transformation tool that others can plug into"
- **Ratified by:** (blank until merged)
- **Affects:** constitution § 37 (new); extends § 10.8, § 14, § 18, § 22, § 26 and § 29; feature `HUB-NEW:pandoc-forge-document-io`; requirement `FR-NEW:canonical-document-io`
- **Supersedes:** none (adds § 37; it does not replace Jekyll, the zer0 theme, Django templates or Quarto where a repo already uses them for rendering)
- **Related:** epic [#1333](https://github.com/bamr87/bamr87/issues/1333) (K1 [#1334](https://github.com/bamr87/bamr87/issues/1334)); repo [bamr87/pandoc-forge](https://github.com/bamr87/pandoc-forge); work order [pandoc-forge#1](https://github.com/bamr87/pandoc-forge/issues/1); amendment [0008](../0008-harness-prior-art-research.md) (prior art, build-vs-adopt); amendment [0016](../0016-fleet-design-consistency.md) (warn-then-fail rollout); [0041](../0041-standard-ui-ux-toolkit.md) (pattern for a canonical toolkit); § 22 repository cap

## Context

The fleet produces documents in many ways: Jekyll posts on the zer0 theme family, Django templates, plain `docs/` folders, harness docs, slide decks, white papers and the occasional docx or PDF made by hand. Each repo converts formats on its own, if it converts at all, and there is no shared way to turn one Markdown source into docx, PDF, EPUB, HTML, Typst, LaTeX or slides, or to bring a docx back into Markdown. Amr asked on 2026-12-16 for one universal, pluggable transformation tool with pandoc at the core, and asked for it to start with a full-featured VS Code extension.

A build-vs-adopt survey (2026-12-16, live GitHub API; the full record is `docs/research/build-vs-adopt.md` in pandoc-forge) adopted pandoc 3.x (3.14 is current) as an external process, defaults files as profiles, Lua filters and Lua custom readers and writers as the plugin language, built-in citeproc, Typst and LaTeX as PDF engines, and `pandoc/actions/setup` for CI. It made pandoc-crossref, Panflute, `pandoc server` and pandoc-wasm optional or later. It did not adopt Quarto as the core: Quarto bundles its own pandoc and project system, and its VS Code extension is AGPL. It also passed on vscode-pandoc and Markdown Preview Enhanced, which are export-only or preview-centric. The thin core, plugin API, profiles, CLI, Action and extension are built in bamr87/pandoc-forge.

Without a constitutional rule, each repo keeps rolling its own conversions, plugins have no compatibility promise, and nothing stops a third-party filter from running arbitrary shell commands in a contributor's editor or in CI.

## Amendment

Add to `docs/constitution.md`:

> ## 37. pandoc-forge is the canonical document input/output layer
>
> 1. **Canonical layer** — when a fleet repo converts documents between formats (Markdown, HTML, docx, odt, PDF, EPUB, Typst, LaTeX, reveal.js and other pandoc formats), it does so through **pandoc-forge** (`bamr87/pandoc-forge`): its core, CLI, GitHub Action or VS Code extension. pandoc is the engine. A repo's site generator (Jekyll, Django, Quarto) still renders its own site; § 37 governs conversion, export and import, not site rendering.
> 2. **Ownership** — the Tools bot owns pandoc-forge: triage, roadmap and release notes. Claude Code executes every change (§ 26), and Amr merges. A second reviewer reads changes to the plugin API or the security model before Amr does.
> 3. **Versioning** — the core, CLI, Action and extension follow semantic versioning and release together from one tag. The plugin manifest carries its own integer `apiVersion`: a breaking change raises it, and the core supports the current and previous `apiVersion` for at least two minor releases or 90 days, whichever is longer. Supported pandoc is stated as a minimum (3.1 at launch) and tested against the minimum and the latest release.
> 4. **Adoption** — repos opt in through a pandoc-forge kit in `templates/`: a `.pandoc-forge/` config, a profile chosen by repo type (for example `jekyll-zer0`, `django-docs`, `harness-docs`, `generic`) and the reusable workflow. Checks are warn-only per repo until that repo's adoption PR lands, then fail (amendment 0016). A repo-specific profile or filter lives in that repo's `.pandoc-forge/` and is promoted upstream when a second repo needs it.
> 5. **Contributions** — every filter, profile and template in pandoc-forge has a golden test and a feature-catalog entry linked to the PRD, added in the same PR. Lua is the default filter language. A new format, plugin capability or bundled dependency needs a build-vs-adopt note (§ 10.8). Code under licences incompatible with MIT (including AGPL and GPL) is never vendored; GPL tools such as pandoc and pandoc-crossref are invoked as separate processes only.
> 6. **Plugins** — outside projects plug in through a versioned `forge-plugin.yml` manifest that declares its filters, profiles, templates, readers, writers and capabilities. The fleet's list of known plugins is a registry file in pandoc-forge, changed by PR.
> 7. **Security** — by default pandoc-forge runs only Lua filters and pandoc's built-in readers and writers. A filter that runs a separate program (shell, Python, Node or binary filters, or `--filter` executables) from a plugin or workspace is refused unless that repo or the user's own settings explicitly trust it. The VS Code extension honours workspace trust and runs in limited mode in untrusted workspaces. pandoc is always invoked without a shell, with arguments as an array, a timeout and no secrets in its environment. Conversion of untrusted input in CI runs with `contents: read` permissions and no tokens, and heavy or untrusted batch work prefers the sandboxed local lane on XE (§ 30).
> 8. **Deprecation** — a removed command, setting, profile, filter or plugin field is announced in the changelog, warns for at least one minor release, and is removed only in a major release (or an `apiVersion` bump for the plugin API). The deprecation notice gives the replacement.
> 9. **Distribution** — publishing to the VS Code Marketplace, Open VSX, npm or another registry is Amr's decision and is never done by an agent. CI builds the `.vsix` and packages as artifacts.
> 10. **Repository cap** — pandoc-forge counts against § 22. Its paired consolidation is the repository Amr names. Until he does, the account is over the cap by his explicit request of 2026-12-16.
> 11. **Executor and rollout** — Claude Code implements (§ 26). Rollout follows epic #1333. Any loop or agent that converts documents on a schedule registers under § 29 and runs through the harness console with a § 17 switch.

## Consequences

- Grok bots direct the work through epic #1333 (sub-issues K1 to K14, all `agent:hold` until Amr lifts them). Claude Code builds the repo, the kit and the per-repo adoption PRs.
- Follow-up edits, executed by Claude Code after ratification: a `features.d` entry and PRD requirement for `HUB-NEW:pandoc-forge-document-io`, the `templates/pandoc-forge` kit (K11), and the submodule and registry entry (K12). This PR does not add them.
- Amr still has to name the § 22 paired consolidation (K12).
- Repos with existing conversion scripts keep them until their adoption PR, as a warn-only deviation.
