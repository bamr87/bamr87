# Standardization

> The tiered standardization baseline — which files each kind of repository must have — and the way to the Universal Project Standard in `docs/specs/`.

The dash holds ~40 submodules to a shared baseline so any one of them is navigable, buildable, and safe to hand to an agent. A flat checklist would punish experiments and forks unfairly, so the baseline is **tiered by what a repo is**.

The machine-readable definition is **[`_data/standards.yml`](../_data/standards.yml)**; this page is its narrative. Enforcement and reporting:

```bash
tools/dash audit            # full conformance matrix (all submodules)
tools/dash audit <name>     # one repo, verbose
tools/dash audit --gate     # exit non-zero if a required artifact is missing
```

`tools/check-drift.sh` runs the gate slice in CI, and `.github/workflows/fanout.yml (kit: standardize)` opens PRs that bring repos up to it.

## Tiers

Tier is assigned by (in precedence order): an explicit `tier:` on the registry entry → `tier_overrides` in `standards.yml` → the registry `status` (active/maintenance → **active**, experiment → **experiment**, archived → **archived**) → fallback **experiment**. Forks and pure-content repos are set via `tier_overrides`.

| Tier | Who | Baseline |
| --- | --- | --- |
| **active** | production / maintained apps & libs | README, LICENSE, .gitignore, agent context, CI, tests **required**; .editorconfig, container, release automation **recommended** |
| **experiment** | early / single-commit | README, LICENSE, .gitignore **required**; CI, agent context, .editorconfig **recommended**; tests/container/release not expected |
| **content** | markdown / knowledge bases | README, LICENSE, .gitignore **required**; agent context, .editorconfig **recommended**; no build/tests/release |
| **fork** | forks of upstream projects | rely on upstream; README + LICENSE **recommended**; standardize only what bamr87 _adds_ |
| **archived** | read-only / retired | README **required**; LICENSE **recommended**; nothing else |

`required` missing → **fail** (red). `recommended` missing → **warn** (amber). Not-expected → grey.

### Kinds adjust the tier

Tier is lifecycle; **kind** is stack. `kind_overrides` in `standards.yml` lowers an artifact's level for a kind, applied after the tier and never raising anything: a Jekyll `site` proves itself with its build gate and `verify/scenarios/`, so `tests` is **recommended** rather than required there, and a `content` repo has no tests at all. A repo's kinds come from the registry `kinds:` field, else its `.github/sdlc.yml` (`kinds:`, or `type:` mapped as the sdlc kit documents), else detection (a root `_config.yml` is a site). `tools/dash audit <name>` prints the kinds it used and marks every cell a kind lowered.

### Override hygiene

Every `tier_overrides` key must be a registry `name` and every value a declared tier. The audit lists offenders (`stale_overrides` in `--json`) and **drift check (f) fails on them**, offline, on every PR. Before this gate a stale key silently no-opped, which is how a renamed repo lost its tier and three retired names (`1987`, `2005`, `cv`) sat in the file for months.

## Beyond presence: the Universal Project Standard

The tiers above say which files a repo must *have*. [`docs/specs/`](specs/README.md) (UPS 1.0, machine-readable twin [`_data/specs.yml`](../_data/specs.yml)) says what they must *contain* and what every product must *do*: repository layout and file contracts, agent context, quality gates per stack, the design-token and core-component set every UI ships (including the universal feedback → GitHub issue widget from [`templates/feedback/`](../templates/feedback/)), API/error/health conventions, and configuration/logging/security/data rules. Rows are `MUST`/`SHOULD`/`MAY` and bind by stack kind ([`docs/specs/STACKS.md`](specs/STACKS.md)); adoption order and the 2026-09 fleet gap list are in [`docs/specs/CONFORMANCE.md`](specs/CONFORMANCE.md). Check a repo with `tools/dash spec check <path>`, snapshot the fleet with `tools/dash spec fleet --write` (→ `_data/conformance.yml`, read by the weekly repo-evolution brief), and gate it in the repo's own CI with the `conformance` fan-out artifact.

## The artifacts

| Artifact | Satisfied by |
| --- | --- |
| README | `README.md` / `.rst` |
| LICENSE | `LICENSE*` / `COPYING*` |
| .gitignore | `.gitignore` |
| .editorconfig | `.editorconfig` (a copy of the root [`.editorconfig`](../.editorconfig) is the canonical template) |
| CI | `.github/workflows/` with ≥1 workflow |
| Agent context | `CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md` / `.cursorrules` |
| Tests | a test dir at the root or one level down (`tests/`, `test/`, `*/tests`, `app/cypress`, `*/tests.py`, `packages/*/tests`), a runner config (`pytest.ini`, `vitest.config.*`, `playwright.config.*`, `.vscode-test.mjs`…), or `verify/scenarios/` from the agent-verification kit |
| Container | `Dockerfile` / `.devcontainer/` / `docker-compose.yml` / `compose.yml` |
| Release automation | `release-please-config.json` / `.release-please-manifest.json` / `CHANGELOG.md` |

## Bringing a repo up to standard

1. `tools/dash audit <name>` — see what's missing for its tier.
2. `.editorconfig`: fan out the root template (`fanout.yml` (kit `standardize`), or the `/standardize-project` skill for a single repo).
3. Agent context: fan out the agent-context kit — dispatch `fanout.yml` (kit `standardize`) with artifacts `agent-context,claude` (a `CLAUDE.md` scaffold plus the `@claude` mention workflow; defaults stay `editorconfig,ci`), or use the `/standardize-project` skill for one repo. Fan-outs ride [`tools/fanout.sh`](../tools/fanout.sh) — dry-run by default, additive-only, PRs only. See [AI-INTEGRATION.md](AI-INTEGRATION.md).
4. LICENSE / release automation: `tools/adopt-release.sh <name>` scaffolds the release-please pipeline; add the SPDX id to the registry `license:` field.
5. CI: adopt the reusable [`standard-ci.yml`](../.github/workflows/standard-ci.yml) via a short caller workflow (what the fan-out drops in).

Changes are always committed in the submodule's own repo first, then the pointer is bumped in root — see [SUBMODULES.md](SUBMODULES.md).

The public-facing map of those files — what a visitor sees in the README, in a fixed order, with required and optional entries — is the about-section site map in [ABOUT-SECTION.md](ABOUT-SECTION.md) (constitution § 31). The tiers above still decide which files a repo must have; the about section decides how they are linked.
