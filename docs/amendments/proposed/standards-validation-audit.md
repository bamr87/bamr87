<!-- kit: governance v0.1.0 -->
# NEW — Standing review and validation of fleet standards

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-16
- **Proposed by:** Grok Bot, at Amr's request on a voice call on 2026-12-16: a standing review-and-validation practice so ratified design principles and standards are verified as implemented, not just documented.
- **Ratified by:** (blank until merged)
- **Affects:** constitution § 41 (new); extends § 7, § 13, § 17, § 26, § 29 and § 30, and proposed § 38, § 39 and § 40; feature `HUB-NEW:standards-validation-audit`; requirement `FR-NEW:standards-validation-audit`
- **Supersedes:** none
- **Related amendments:** the governance cluster of 2026-12-16 — [`keyboard-first-ui-standard`](keyboard-first-ui-standard.md) (§ 39), [`inherit-shared-capabilities`](inherit-shared-capabilities.md) (§ 40), this record (§ 41), [`governance-as-infrastructure`](governance-as-infrastructure.md) (§ 42), and repo genesis § 38 ([`repo-genesis-xe`](repo-genesis-xe.md), PR [#1364](https://github.com/bamr87/bamr87/pull/1364)). The five form one coherent set awaiting Amr's ratification by merge; each is ratified only by its own merge.
- **Legal mapping** (orienting citations, not legal advice): the audit's legal-compliance check (item 7) uses the `legal_mapping` entries of each standard, recorded under § 42.

## Context

A ratified standard can sit in the constitution and in `AGENTS.md` while repositories quietly fail it. Conformance checks exist for file-level standards, but no recurring practice verifies that every ratified standard is actually implemented across the fleet, reports the result, and drives remediation. The genesis pattern (§ 38) already defines an agent-driven audit on XE with local models and capped Anthropic orchestration.

### Build-vs-adopt (surveyed 2026-12-16)

| Need | Option | Decision |
| --- | --- | --- |
| Deterministic checks | `tools/conformance.py`, `tools/audit-standards.sh`, governance, schema and feature lints, the `ux-audit` and `site-quality` gates (axe-core) | **Adopt**; the audit adds a per-standard result schema. |
| Audit orchestration | The genesis orchestrator pattern (`tools/genesis/`, proposed § 38): Claude Agent SDK, local models on Ollama/ROCm, Inspect AI evals | **Adopt** the pattern; share its components rather than build a second orchestrator (§ 40). |
| Report publishing | Generated Markdown committed to the hub by pull request | **Adopt**. |
| Issue filing | The genesis filer pattern: draft PRs and `agent:hold` issues only | **Adopt**. |

## Amendment

Add to `docs/constitution.md`:

> ## 41. Standing review and validation of fleet standards
>
> _(amendment `standards-validation-audit`, numbered at merge — see the [amendment log](amendments/README.md); follows proposed § 40 (`inherit-shared-capabilities`, this pull request), so this is § 41 and may be renumbered if merge order changes; extends § 7, § 13, § 17, § 26, § 29 and § 30, and proposed § 38, § 39 and § 40; feature `HUB-NEW:standards-validation-audit`; requirement `FR-NEW:standards-validation-audit`)_
>
> 1. **Periodic fleet-wide audit** — agents run a fleet-wide standards audit, quarterly by default, and optionally on the repo-genesis cadence (§ 38). They scan every repository under `bamr87` and the organizations the hub lists in `hub.owners` to verify that ratified standards are actually implemented, not just documented: the keyboard, shortcuts and tooltips rule and its shared framework (§ 39), the shared-capability principle (§ 40), repo genesis (§ 38), and every later amendment.
> 2. **Compliance report** — each audit publishes a compliance report in the hub at `docs/compliance/YYYY-QN.md`, listing every repository's status for every standard: **compliant**, **partial**, **missing**, or **waived** with the reason. A waiver is recorded by Amr; an agent never waives a standard for a repository.
> 3. **Remediation issues** — for each gap the audit files a remediation issue automatically, assigned to the owning bot or handed to Claude Code, and the fix goes through the normal pull-request and CI gates. Every such issue is labelled `agent:hold`; Amr releases it. Nothing is auto-merged.
> 4. **Ratchet** — once a repository is compliant with a standard it MUST NOT regress: its pull-request CI keeps the standard's gate as a hard failure. CI on a shared-kit upgrade re-verifies the repositories that depend on that kit before the upgrade pull request can be merged.
> 5. **Where and how it runs** — the audit is agent-driven on XE's local platform, following the repo-genesis pattern: local models (Ollama on ROCm) do the scanning, and the Anthropic API orchestrates and validates. It runs without manual effort, is scheduled through the harness console, and has a § 17 switch.
> 6. **Spend and authority** — hub #1047 freezes new scheduled cloud spend until Amr decides. The audit's Anthropic spend needs caps Amr sets, reusing the genesis cap model (§ 38.7): a per-run ceiling and a monthly ceiling, and the switch stays off until he sets them. The audit never merges, releases, approves or closes anything, and background runs never do.
> 7. **Legal-compliance check** — alongside technical compliance, each audit checks legal alignment: for every standard with a `legal_mapping` (§ 42), whether the repository's implementation meets the mapped requirements in the **binds** category and aligns with those in the **guides** category, and whether any mapped requirement is uncovered. Each report has a **Legal risk** section listing these findings. These are orienting checks, not legal advice.
> 8. **Ownership** — **Fleet Ops** operates the audit; **Platform Architect** owns the standards list and the result schema; Claude Code implements (§ 26).

## Consequences

- Ratified standards are measured across the fleet every quarter, with a published report and held remediation issues.
- Compliant repositories cannot regress silently, and kit upgrades re-check their dependents.
- The audit waits for Amr to set its spend caps; until then its switch stays off.
- Follow-ups by Claude Code: the audit job, the result schema, the `docs/compliance/` report format, and the ratchet checks.

## Alternatives considered

- **Rely on per-PR CI only.** Rejected: it misses repositories that are not being changed, and standards ratified after a repository's last change.
- **Manual review by Amr.** Rejected: Amr asked for an agent-driven practice without manual effort.

## Ratification

This amendment is ratified only when Amr merges the pull request that carries it (§ 8.3). No agent merges, approves or closes it.
