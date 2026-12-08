<!-- kit: governance v0.1.0 -->
# NEW — Terraform is the infrastructure-as-code foundation for every non-exempt repo, with a three-cloud module interface

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-11-28
- **Proposed by:** Grok Bot, at Amr's request on 2026-11-28: add a new constitutional amendment; the goal is to apply Terraform as the infrastructure as code foundation for each repo, with infra code in every repo that is compatible with the three main cloud providers Google, Amazon and Microsoft, and that follows the platform standards
- **Ratified by:** (leave blank until merged)
- **Affects:** constitution § 32 (new); AGENTS.md convention (pointer deferred: the always-on text is 7 characters under the 32,000 cap); feature `HUB-NEW:terraform-iac-foundation`; requirement `FR-NEW:terraform-iac-foundation`; a new UPS-REPO row for the IaC baseline (follow-up)
- **Supersedes:** none (adds § 32; does not replace ADR 0003, ADR 0018, ADR 0020, or § 30)
- **Related:** [ADR 0003](../../adr/0003-fleet-platform-nodes-iac-and-scale-out.md), [ADR 0018](../../adr/0018-clouds-as-fleet-targets.md), proposed [ADR 0020](../../adr/0020-platform-on-google-cloud.md) in [bamr87/bamr87#1008](https://github.com/bamr87/bamr87/pull/1008), [bamr87/bamr87#1006](https://github.com/bamr87/bamr87/pull/1006) (x870e as the workload node), [docs/PLATFORM.md](../../PLATFORM.md), [docs/CLOUDS.md](../../CLOUDS.md), [docs/HOSTING.md](../../HOSTING.md) (on #1008), 0016's warn-then-fail rollout pattern, constitution § 10.5, § 10.7, § 13.6, § 26 and § 30

## Context

The fleet already chose OpenTofu as the tool for nodes (ADR 0003) and, in ADR 0018, decided that AWS, Google Cloud and anything that spans providers use OpenTofu, that a plan is a dry run unless the maintainer applies, and that Azure may keep Bicep for the three working Azure deployments. That decision is about how the hub manages clouds. It does not yet require each repo to carry portable infrastructure as code for its own workload.

A 2026-11-28 read-only survey of the hub and the 41 submodules in `.gitmodules` (42 repos), using each repo's default-branch git tree and no apply, found:

- 2 owned repos have Terraform or OpenTofu (`.tf` / `.tofu`) on the default branch: the hub, with four files under `infra/node/` (a fleet node, not a three-provider workload interface), and `fleet-infra`, with a single `main.tf` at the repo root that validates a cluster name and lists namespaces.
- `microsoft/skills` (the upstream submodule, exempt as a fork) has three example `.tf` files under an Azure plugin workflow.
- 0 repos have the three-provider module interface (provider-agnostic modules with `gcp/`, `aws/` and `azure/` roots).
- 3 Azure Bicep trees exist, the exception ADR 0018 already recorded: the hub's `infra/azure/portal/`, `bash-365/bash-365.com` `infra/azure/`, and `bamr87/bashcrawl` `infra/azure/`.
- `law-ai` has an `infra/` directory that is Grafana and Prometheus config, not infrastructure as code.
- [bamr87/bamr87#1008](https://github.com/bamr87/bamr87/pull/1008) would add `infra/gcp/` on the hub (ADR 0020, Google Cloud hosting as code) and is not on `main`.

On 2026-11-28 Amr asked to add a constitutional amendment whose goal is to apply Terraform as the infrastructure-as-code foundation for each repo, with infra code in every repo that is compatible with the three main cloud providers — Google, Amazon and Microsoft — and that follows the platform standards. This amendment writes that rule in the hub. The seed kit, the conformance check and the per-repo fan-out are follow-up work, executed by Claude Code after ratification (constitution § 26). This amendment creates no cloud resources and authorizes no spend.

## Amendment

Add constitution § 32:

> 1. **Terraform, OpenTofu-compatible** — every non-exempt fleet repo declares its infrastructure as Terraform (HCL) that stays OpenTofu-compatible. The fleet's tool is OpenTofu (ADR 0003). Code MUST remain runnable by OpenTofu: it MUST NOT depend on Terraform Cloud-only or HashiCorp-license-only features OpenTofu cannot apply. A repo SHOULD keep `tofu` and `terraform` interchangeable for fmt, validate, plan and apply.
> 2. **Three-provider interface** — the repo's deployable workload MUST be deployable to Google Cloud, AWS and Azure through the same module interface; the provider is chosen by variables or stack, not by rewriting the modules. The standard layout is `infra/` with `modules/` (provider-agnostic interfaces), provider or environment roots for `gcp/`, `aws/` and `azure/`, and environments (`dev`, `prod`). Existing Azure-only Bicep (ADR 0018) MAY remain for current Azure static or portal deployments until a fan-out migrates them or a recorded deviation says they stay; new portable workload infrastructure uses the shared OpenTofu interface, including the Azure provider.
> 3. **Platform standards** — remote state uses the provider's backend with locking, one state per provider (and per environment). Secrets MUST NOT appear in code or in state outputs; credentials come from each cloud's secret manager and from OIDC workload identity federation, never from long-lived keys. CI plans by default and MUST NOT apply; apply happens only through an approved, human-gated workflow the maintainer runs. Every resource carries the four labels in ADR 0018 (`project`, `env`, `managed-by`, `source`). A change that would create or resize paid resources carries an explicit cost note, and a budget alert is declared for each provider that will be billed. CI runs `fmt`, `validate`, tflint and checkov or an equivalent policy check. Provider and module versions are constrained in `required_providers` / `required_version` (a documented exception to the unpinned-dependency rule, like `toolchain:` pins). The rule is cross-referenced from the PRD and the feature catalog; AGENTS.md carries only a short pointer when the always-on character cap allows it, with the detail in this section and the amendment record.
> 4. **Exemptions** — content-only repos, forks and archived or retired repos are exempt. A repo with no deployable workload is also exempt, and it declares that exemption explicitly (a standard deviation in the UPS README "Deviating" section, or an equivalent recorded note). Any other exemption is recorded the same way.
> 5. **No spend, and no mandate to spend** — this section creates no cloud resources and authorizes no spend. Any apply, new recurring cost, or flipping a provider or node switch is a deploy that goes to Needs Amr (§ 10.5, § 13.6). Self-hosting and owned hardware remain allowed (§ 30; [bamr87/bamr87#1006](https://github.com/bamr87/bamr87/pull/1006)): the standard ensures portability, it does not mandate cloud spend.
> 6. **Relation to existing work** — [ADR 0020](adr/0020-platform-on-google-cloud.md) / [bamr87/bamr87#1008](https://github.com/bamr87/bamr87/pull/1008) (the platform on Google Cloud as code) is the first instance that MUST be generalized to the three-provider interface after ratification. ADR 0003 and ADR 0018's contracts (federated identity, plan-by-default, the four labels, no account identifiers in `_data/`) still hold.
> 7. **Rollout** — the check is warn-only per repo until that repo's fan-out PR lands, then a hard failure for that repo (amendment 0016's rollout pattern). The seed kit, the conformance / fleet-doctor check, the UPS-REPO row and the per-repo PRs are follow-up work, executed by Claude Code after ratification (§ 26). This pull request does not add them.

### Standard layout

| Path | Role |
| --- | --- |
| `infra/modules/` | Provider-agnostic module interfaces for the repo's workload |
| `infra/gcp/`, `infra/aws/`, `infra/azure/` (or equivalent environment roots) | Provider-specific roots that call the same modules; the provider is selected by variables or stack |
| `infra/` environments (`dev`, `prod`) | Environment roots or workspaces, with remote state and locking per provider and environment |

A repo may nest environment directories under a provider root, or provider stacks under an environment root, as long as all three providers are reachable through the same module interface without a rewrite.

## Consequences

- **Hub, this PR.** Constitution § 32, this record, a feature fragment (`HUB-NEW:terraform-iac-foundation` / `FR-NEW:terraform-iac-foundation`), and a changelog fragment. AGENTS.md is not edited: on `main` its always-on text is 7 characters under the 32,000 cap, and [bamr87/bamr87#999](https://github.com/bamr87/bamr87/pull/999) failed CI by adding a convention line that took it to 32,408. A short pointer is follow-up, once cap room is cut to pay for it. This pull request stays a constitution change and does not add templates, checks or cloud resources.
- **Seed kit, follow-up (Claude Code, after ratification).** `templates/terraform/` (or `templates/tofu/`) with the standard layout, provider-agnostic module skeletons, `gcp/` / `aws/` / `azure/` roots, `dev` / `prod`, a `SCHEMA.md`, and CI snippets for `fmt`, `validate`, tflint and checkov or equivalent. This pull request does not add that directory.
- **Standards, follow-up.** A new UPS-REPO row covers the `infra/` baseline, the three-provider interface, the platform standards and the exemption declaration. `_data/standards.yml` gains a `terraform` (or `opentofu`) artifact. Those numbers are not claimed here.
- **Verification, follow-up.** `tools/conformance.py` and `dash audit` check that a non-exempt repo has the required layout (or a recorded exemption), that HCL formats and validates, and that plan-only CI exists. The fleet-pulse doctor can run the same check across the fleet, warn-only per repo until that repo's fan-out lands, then a hard failure (amendment 0016). A Fleet issue to add the doctor check is proposed as follow-up and is not filed by this pull request.
- **#1008 / ADR 0020, follow-up.** After #1008 is accepted, its `infra/gcp/` modules are generalized to the three-provider interface rather than remaining a Google Cloud-only tree.
- **Rollout, after ratification, executed by Claude Code (§ 26), PR-only, never merged by an agent.** (1) Seed kit and the conformance / doctor check in a hub PR. (2) Hub follow-up: a short AGENTS.md pointer if the cap allows, and any UPS-REPO / `standards.yml` update. (3) Generalize #1008's GCP modules. (4) Fan-out to each non-exempt fleet repo, one PR per repo, adding or aligning `infra/`, migrating or recording a deviation for existing Bicep, and moving `fleet-infra`'s root `main.tf` into the standard layout. A repo opts out only by a recorded exemption (item 4).

## Fan-out plan

After ratification, in this order. Each step is a pull request, dry-run first where a kit applies, never merged by the agent, and never applied to a cloud.

| # | Scope | What goes out | Why this order |
| --- | --- | --- | --- |
| 1 | **The hub** | Seed kit, conformance / doctor check, UPS-REPO and `standards.yml` updates, a short AGENTS.md pointer if the cap allows | The hub is the reference and proves the kit on itself |
| 2 | **Generalize #1008** | Lift `infra/gcp/` onto the shared module interface with `aws/` and `azure/` roots; still plan-only | It is the first real cloud tree and should set the pattern before spoke fan-out |
| 3 | **Repos that already have Terraform or Bicep** (`fleet-infra`, the hub's Azure portal, `bash-365.com`, `bashcrawl`) | Align layout, add the missing providers or record a Bicep deviation, write cross-references | Smallest honest diffs, and they settle the Bicep exception |
| 4 | **The rest of the non-exempt registry** | The full baseline from the seed kit, or an explicit no-workload exemption | Routine once 1–3 are green |

Content-only repos, forks and archived or retired repos stay exempt (item 4), including the upstream `microsoft/skills` submodule. A repo with no deployable workload declares the exemption rather than shipping empty modules.
