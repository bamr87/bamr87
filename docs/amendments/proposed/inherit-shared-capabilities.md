<!-- kit: governance v0.1.0 -->
# NEW — Inherit shared capabilities from one canonical fleet source

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-16
- **Proposed by:** Grok Bot, at Amr's request on a voice call on 2026-12-16: a meta-principle that shared features and functions must be inherited from a canonical fleet-wide source rather than reimplemented per repo.
- **Ratified by:** (blank until merged)
- **Affects:** constitution § 40 (new); extends § 2, § 10.8, § 16, § 18, § 22 and § 26; feature `HUB-NEW:inherit-shared-capabilities`; requirement `FR-NEW:inherit-shared-capabilities`
- **Supersedes:** none (generalizes the promotion rule § 37 proposes for pandoc-forge profiles and filters)
- **Related amendments:** the governance cluster of 2026-12-16 — [`keyboard-first-ui-standard`](keyboard-first-ui-standard.md) (§ 39, the first instance of this principle, including its shared framework), this record (§ 40), [`standards-validation-audit`](standards-validation-audit.md) (§ 41), [`governance-as-infrastructure`](governance-as-infrastructure.md) (§ 42), and repo genesis § 38 ([`repo-genesis-xe`](repo-genesis-xe.md), PR [#1364](https://github.com/bamr87/bamr87/pull/1364)). The five form one coherent set awaiting Amr's ratification by merge; each is ratified only by its own merge.
- **Legal mapping** (orienting citations, not legal advice): software licensing — MIT for fleet code, and the GPL/MIT process boundary § 37 proposes for pandoc-forge (GPL tools invoked as separate processes), aligned with the FSF's guidance on aggregates; third-party licences of adopted libraries. Category: policy where the choice is Amr's licence decision; binds where a third-party licence imposes duties.

## Context

The fleet repeats itself. Kits under `templates/`, the reusable workflows, the design tokens and the pandoc-forge layer already share some capabilities, but agents still copy utilities, schemas, workflow steps, UI components and agent instructions between repos. Copies drift, fixes land in one place only, and each repo re-solves the same problem. § 37 proposes that a repo-specific pandoc-forge profile or filter is promoted upstream when a second repo needs it; that idea has no fleet-wide form.

### Build-vs-adopt (surveyed 2026-12-16)

| Need | Option | Decision |
| --- | --- | --- |
| Delivery of shared files | Hub kits in `templates/` with `VERSION` stamps, `archive/` snapshots and `tools/fanout.sh --upgrade` (PR only) | **Adopt** as the default canonical form for templates and seeded files. |
| Delivery of shared workflows | Reusable workflows in `bamr87/.github` and the hub, pinned by tag (`docs/WORKFLOW-VERSIONING.md`) | **Adopt**. |
| Delivery of shared runtime code | Versioned packages, or a vendored pinned snapshot with a parity check (§ 35.3 for `jevv`) | **Adopt** one of these per capability; recorded by the owner. |
| Duplication detection | `jscpd` (copy-paste detector for many languages) | **Adopt**. |
| Drift detection | Hash comparison of a vendored or seeded copy against the canonical kit version, and the kit-version stamps the drift gate and `fanout.sh --upgrade` already read | **Adopt**; extend, do not duplicate. |

**Build:** a capability registry file listing each shared capability, its canonical location, owner, version and consumers, and a thin drift report over the adopted detectors.

## Amendment

Add to `docs/constitution.md`:

> ## 40. Inherit shared capabilities from one canonical fleet source
>
> _(amendment `inherit-shared-capabilities`, numbered at merge — see the [amendment log](amendments/README.md); follows proposed § 39 (`keyboard-first-ui-standard`, this pull request), so this is § 40 and may be renumbered if merge order changes; extends § 2, § 10.8, § 16, § 18, § 22 and § 26; feature `HUB-NEW:inherit-shared-capabilities`; requirement `FR-NEW:inherit-shared-capabilities`)_
>
> 1. **One canonical source** — any capability that appears in two or more repositories under `bamr87` or the organizations the hub lists in `hub.owners` — UI components, utilities, schemas, workflows, agent behaviours, documentation conventions — MUST be extracted into one canonical shared module, kit or template. That source is owned by a designated bot and repository, versioned, and consumed by the other repositories. A repository MUST NOT fork, copy or reimplement a shared capability locally, except through an approved adapter that translates between the canonical interface and the repository's stack without copying its logic.
> 2. **Promotion path** — a capability starts local to one repository. It is promoted to shared when a second consumer appears, or when an agent or a human flags it. The steps are: (a) **flag** — the agent or human notes the duplicate or the second consumer in the pull request or an issue; (b) **hub issue** — a promotion issue is filed on `bamr87/bamr87`, labelled `agent:hold`, naming the capability, the copies and their locations; (c) **owner** — the owning bot is assigned under item 3; (d) **extraction** — Claude Code extracts the capability into its canonical source, with tests and a feature-catalog entry (§ 26); (e) **migration** — consumers move to the canonical source within the compatibility window, through pull requests opened by the kit fan-out or by Claude Code. Amr releases holds and merges.
> 3. **Ownership** — capability classes map to owners using the fleet's existing ownership: **Platform Architect** owns standards and hub kits; **Fleet Ops** owns workflows and `bamr87/.github`; **Tools** owns tooling, and pandoc-forge for document input/output; **Sites** owns the zer0 theme components. When the class is unclear, the default owner is **Platform Architect**, which reassigns it. Ownership means maintaining the canonical copy, its versions and its consumers; it never means merging.
> 4. **CI expectation** — during pull requests, agents flag duplicated or drifted copies of a shared capability. A duplication and drift check compares changed files against the capability registry: `jscpd` finds copied blocks, a hash comparison finds a vendored or seeded copy that differs from the canonical kit version, and the existing kit-version drift checks report consumers behind the current version. The check reports findings on the pull request; it is warn-only until the registry exists, then follows amendment 0016 (warn-only per repository until adoption, then a hard failure).
> 5. **Registry** — shared capabilities are listed in one registry in the hub, with canonical location, owner, version, consumers and adapters. It is changed by pull request.
> 6. **Compatibility window** — consumers have at least two minor releases or 90 days, whichever is longer, to move to a new major version of a canonical source, matching § 37.3 and § 39.7.4.
> 7. **First instance** — the shared UI keyboard framework (§ 39.7) is the first instance of this principle. The governance framework itself (§ 42) is versioned under it.
> 8. **Executor and rollout** — Claude Code implements the registry and the checks (§ 26). No repository is created (§ 22).

## Consequences

- Duplicated capabilities converge on one maintained source, and fixes propagate through versions instead of repeated edits.
- Owners gain a clear duty per capability class; Platform Architect is the default.
- Follow-ups by Claude Code: the capability registry, the `jscpd` and hash-drift check, and the first promotions, starting with the keyboard framework.

## Alternatives considered

- **Allow local copies with periodic sync.** Rejected: copies drift between syncs.
- **Git submodules for shared code.** Rejected: submodule sync per machine is restricted, and § 35.3 already prefers vendored pinned snapshots.

## Ratification

This amendment is ratified only when Amr merges the pull request that carries it (§ 8.3). No agent merges, approves or closes it.
