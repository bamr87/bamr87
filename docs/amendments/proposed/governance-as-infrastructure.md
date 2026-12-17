<!-- kit: governance v0.1.0 -->
# NEW — Governance as orchestrated hub infrastructure, with legal alignment

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-16
- **Proposed by:** Grok Bot, at Amr's request on a voice call on 2026-12-16: the governance process itself (proposing, reviewing, ratifying, implementing, enforcing and auditing amendments and standards) must be a first-class, orchestrated capability living as core infrastructure in the hub; extended the same day with a legal-alignment dimension.
- **Ratified by:** (blank until merged)
- **Affects:** constitution § 42 (new); extends § 6, § 7, § 8 (the amendment process), § 12, § 17, § 26, § 29 and § 30, and proposed § 38 to § 41; feature `HUB-NEW:governance-as-infrastructure`; requirement `FR-NEW:governance-lifecycle-registry`
- **Supersedes:** none (extends § 8; the ratification rule — only Amr's merge ratifies — is unchanged)
- **Related amendments:** the governance cluster of 2026-12-16 — [`keyboard-first-ui-standard`](keyboard-first-ui-standard.md) (§ 39), [`inherit-shared-capabilities`](inherit-shared-capabilities.md) (§ 40), [`standards-validation-audit`](standards-validation-audit.md) (§ 41), this record (§ 42), and repo genesis § 38 ([`repo-genesis-xe`](repo-genesis-xe.md), PR [#1364](https://github.com/bamr87/bamr87/pull/1364)). The five form one coherent set awaiting Amr's ratification by merge; each is ratified only by its own merge. Related issue: archives epic [#1308](https://github.com/bamr87/bamr87/issues/1308), the first real legal-mapping use case.
- **Legal mapping** (orienting citations, not legal advice): this record defines the mapping model; its own mappings are the AI-accountability norms in the seed table (NIST AI RMF as guidance).

## Context

Amendments are proposed, reviewed, ratified and later implemented by separate human and agent steps spread across pull requests, issues and repositories. § 8 defines propose, review, ratify and supersede, and § 8.3 has a post-merge job record ratification. Nothing records, in one machine-readable place, whether a ratified standard has been implemented, gated, adopted and complied with, or which amendments depend on which. Rules can be ratified without the machinery to obey them.

Standards also touch external law and norms: accessibility law for the keyboard standard, copyright and licensing for the archives work, licence boundaries for pandoc-forge, privacy, and AI-accountability norms. Nothing records which authority a standard aligns with, or flags a conflict before ratification.

### Build-vs-adopt (surveyed 2026-12-16)

| Need | Option | Decision |
| --- | --- | --- |
| Numbering and ratification records | `tools/jev/number.py` and the `ratify` job (amendments 0002, 0015) | **Adopt**; the registry reads their output. |
| Lifecycle data | A YAML registry with a JSON Schema, validated by the drift gate, like `_data/org.yml` proposed in § 36 | **Adopt** the pattern: `docs/amendments/registry.yml`. |
| Status of PRs and issues | GitHub REST API | **Adopt** (no GraphQL). |
| Status surface | `tools/dash` subcommand plus generated Markdown on the hub docs site (§ 14) | **Adopt**; no new web app. |
| Orchestration | The genesis orchestrator pattern (§ 38), local models on XE, Anthropic API planning | **Adopt** and share (§ 40). |

**Build:** the registry schema, the lifecycle checker, the `dash governance` view and the thin orchestration glue.

## Amendment

Add to `docs/constitution.md`:

> ## 42. Governance as orchestrated hub infrastructure
>
> _(amendment `governance-as-infrastructure`, numbered at merge — see the [amendment log](amendments/README.md); follows proposed § 41 (`standards-validation-audit`, this pull request), so this is § 42 and may be renumbered if merge order changes; extends § 6, § 7, § 8, § 12, § 17, § 26, § 29 and § 30, and proposed § 38 to § 41; feature `HUB-NEW:governance-as-infrastructure`; requirement `FR-NEW:governance-lifecycle-registry`)_
>
> 1. **Governance lives in the hub** — the governance process itself — proposing, reviewing, ratifying, implementing, enforcing and auditing amendments and standards — is a first-class, orchestrated capability. It lives as core infrastructure in `bamr87/bamr87`, the constitutional repository, not scattered across individual repositories. This section extends the amendment process in § 8 and does not change who ratifies: only the maintainer's merge (§ 8.3).
> 2. **Machine-readable lifecycle** — every amendment has one state: **draft** (record written, no pull request), **proposed** (pull request open), **under review** (review requested or review comments open), **ratified** (merged by Amr), **in force** (implementation and CI gate verified), **superseded** (replaced by a later amendment), or **withdrawn** / **rejected** (pull request closed unmerged, or withdrawn). Transitions: draft → proposed when the pull request opens; proposed → under review when a review is requested or begins; under review → ratified when Amr merges; ratified → in force when the linked implementation and CI gate are verified; ratified or in force → superseded when a later amendment that supersedes it is ratified; any pre-ratification state → withdrawn or rejected when the pull request is closed unmerged or the proposal is withdrawn. Each transition records its event, time and actor.
> 3. **Registry** — the lifecycle is kept in `docs/amendments/registry.yml`, validated against a JSON Schema. Each entry has `id`, `section`, `state`, `owner`, `depends_on`, `implementation_ref`, `ci_gate_ref`, `adoption_count`, `compliance_pct` and `legal_mapping`, plus `waivers`. The registry is derived from git and GitHub where it can be, and is changed by pull request.
> 4. **Orchestration engine** — agents run the engine on XE's local platform. The Anthropic API plans and sequences; local models execute scans and checks. The engine moves amendments through the lifecycle, files pull requests and issues labelled `agent:hold`, and tracks dependencies between amendments. It requests Amr's ratification only at the merge gate, by listing the pull request for him. It never merges, approves, releases or closes anything. It is subject to the same spend caps and the hub #1047 freeze as the standards audit (§ 41.6): per-run and monthly caps Amr sets, and a switch that stays off until he sets them.
> 5. **Dependencies, worked example** — this cluster depends on repo genesis: § 39 (keyboard standard and shared framework), § 40 (inheritance), § 41 (validation) and § 42 (this section) each reference § 38 (PR [#1364](https://github.com/bamr87/bamr87/pull/1364)). § 39 depends on § 40 for its upgrade path; § 41 depends on § 39 and § 40 as standards it audits; § 42 depends on § 40 for its own versioning and on § 41 for compliance figures. If a dependency is not ratified, the dependent stays ratified-but-not-in-force where it relies on it, and the status surface shows the gap.
> 6. **Single status surface** — one CLI command (for example `tools/dash governance`) and one generated hub page show every standard's state, how many repositories have adopted it, its compliance percentage from the audit (§ 41), and its open remediation issues. It is built from the registry, GitHub REST and generated Markdown.
> 7. **Rules and machinery ship together** — an amendment MUST NOT be ratified until its linked implementation framework and CI gate exist: at minimum specified, with a referenced work-order issue, or merged. A registry check on amendment pull requests verifies that `implementation_ref` and `ci_gate_ref` resolve to an existing specification, work order or merged implementation, and fails otherwise. Making that check a required status check is a repository-settings change and needs Amr's OK. Until then the check reports but does not block, and Amr decides each merge.
> 8. **The framework is versioned** — the governance framework (registry schema, lifecycle, engine, status surface and checks) is itself a shared capability under § 40: one canonical, versioned source in the hub, changed through the same amendment process.
> 9. **Legal alignment** — every amendment and standard carries a `legal_mapping`, in the registry and in the record, citing the external authority it aligns with or implements. Each mapped item has one category: **binds** (must comply), **guides** (should align) or **policy** (Amr's discretion). Mappings are orienting citations, not legal advice. A qualified attorney review is a policy option, and any attorney spend needs Amr's OK.
>    1. **Flags and waivers** — the engine flags a proposed amendment or an agent action that conflicts with, or leaves uncovered, an applicable legal requirement in the **binds** category, and blocks ratification until it is resolved or Amr explicitly waives it with a recorded reason, as a waiver entry in the registry. Agents can never waive.
>    2. **Audit** — the standards audit (§ 41.7) checks legal alignment and reports a Legal risk section.
> 10. **Executor** — Claude Code implements the registry, engine, checks and status surface (§ 26). **Platform Architect** owns the governance framework; **Fleet Ops** operates the engine.

### Seed legal mappings (orienting, not legal advice)

| Standard or work | External authority | Category |
| --- | --- | --- |
| Keyboard standard (§ 39) | WCAG 2.2: 2.1.1 Keyboard, 2.1.4 Character Key Shortcuts, 1.4.13 Content on Hover or Focus, 2.4.7 Focus Visible | guides (a technical standard); binds where Section 508 or the ADA applies to the surface |
| Keyboard standard (§ 39) | Section 508 (Revised); Americans with Disabilities Act | binds for covered surfaces (federal procurement; public accommodations and government services as applied) |
| Archives rights ladder (epic #1308) | US copyright law: 17 U.S.C. §§ 107 (fair use), 108 (library and archives reproduction), 1201 (circumvention); DMCA; licences of source material | binds |
| Archives work (epic #1308) | Open-records and archival law, and archives' terms of use | binds where applicable; otherwise policy |
| pandoc-forge (§ 37) | GPL and MIT licence terms; FSF guidance on aggregates and the process boundary | binds (licence duties) |
| Data held by fleet tools | GDPR; CCPA/CPRA; Colorado Privacy Act | binds where the regime applies to the data and the operator |
| Agent workforce and autonomy (§ 36, proposed) | Colorado AI Act (SB 24-205); EU AI Act; NIST AI RMF | binds where applicable and in force; NIST AI RMF guides |
| Agent seats standing in for roles | Employment norms | guides; policy for Amr's choices |

## Consequences

- Every amendment gets a visible state from draft to in force or superseded, with dependencies and adoption in one place.
- An amendment cannot reach in force, and the registry check flags it before ratification, without its implementation and gate at least specified.
- Legal mappings make external obligations visible before ratification; only Amr can waive a binds-category conflict.
- The engine waits for Amr to set spend caps, and making the registry check required needs his settings OK.
- Follow-ups by Claude Code: `docs/amendments/registry.yml` and its schema, the lifecycle checker, `tools/dash governance`, the generated status page, and the engine glue on the genesis pattern.

## Alternatives considered

- **Keep governance as a written process only.** Rejected: implementation and compliance stay invisible.
- **A separate governance web app.** Rejected: a CLI and generated Markdown reuse existing tooling.
- **Block ratification automatically with a required check now.** Rejected for now: required checks are a settings change for Amr.

## Ratification

This amendment is ratified only when Amr merges the pull request that carries it (§ 8.3). No agent merges, approves or closes it.
