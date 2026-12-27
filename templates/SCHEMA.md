---
schema: "0.1"
coverage: listed
---

# SCHEMA — templates

> Seedable artifact kits: files the hub fans out into submodule repos via dispatch workflows and seed scripts.

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `README.md` | file | Index of kits and how fan-out works | required |
| `agent-context/` | dir | Agent-context kit: CLAUDE.md scaffold + @claude OAuth workflow, seeded by fanout.yml (kit standardize) | terminal |
| `community/` | dir | Community kit: the ONE PR template carrying the fleet Definition of Done (`fleet-dod` markers), issue forms with fleet labels, `labels.yml` taxonomy, CODEOWNERS, Dependabot, CONTRIBUTING, SECURITY, Code of Conduct; distributed by owner `.github` inheritance (UPS-REPO-14..19, UPS-QA-41, UPS-WORK-03/09) | terminal |
| `standard-ci/` | dir | Reusable CI gate caller seeded by fanout.yml (kit standardize) | terminal |
| `release-pipeline/` | dir | release-please pipeline kit seeded by adopt-release: ci.yml + release.yml callers (`bamr87/.github` release workflows pinned `@v1`), RELEASING.md, VERSION + archive (`adopt-release.sh --upgrade`) | terminal |
| `lint/` | dir | Lint kit: the one `.pre-commit-config.yaml` every repo runs on commit and in CI (UPS-QA-06), the ruff defaults and `lint_kit.py`, which applies and checks it, seeded by `tools/fanout.sh --kit lint`; VERSION + test | terminal |
| `prose/` | dir | Prose style kit: markdown-oneline CI check enforcing one-paragraph-per-line (self-healing on PRs), seeded by fanout; VERSION + archive of every seeded shape, contract test `test_prose_kit.py` | terminal |
| `conformance/` | dir | In-repo UPS gate kit: thin caller of the reusable fleet-conformance.yml (artifact `conformance`) | terminal |
| `instance/` | dir | The fleet instance kit (ADR 0011): an owner's control plane — the scheduled caller of the reusable instance-check.yml, the .gitignore, the instance README and the organization profile README; seeded by `tools/dash init`, moved forward by `tools/dash upgrade` (tools/instance_kit.py), VERSION, contract test `test_instance_kit.py` | terminal |
| `pr-review/` | dir | The fleet's one PR comment: stub calling the reusable pr-review.yml (constitution § 19), seeded by fanout, VERSION + archive | terminal |
| `ux-audit/` | dir | OPT-IN UX audit kit: R1–R13 gate + axe evidence + critique prompts (UPS-FE-53/60) | terminal |
| `governance/` | dir | Governance kit: constitution template, amendment log (README, 0000 template, 0001 ratification record), PRD ↔ feature catalog link (docs/specs/WORK.md UPS-WORK-15/16; validator tools/governance_lint.py; fan-out `tools/fanout.sh --kit governance`), VERSION | terminal |
| `projects/` | dir | Work-tracking kit (constitution § 9, amendment 0003): `framework.yml` — the projects/fields/lifecycle/label-map spec checked by `tools/projects_lint.py` — and `auto-add.yml`, the reusable auto-add workflow skeleton for bamr87/.github (docs/PROJECTS-FRAMEWORK.md) | terminal |
| `spec-driven/` | dir | Spec-driven (AO-SDLC) kit, consumed by reference: ALSO the `spec-driven` Claude Code plugin (`.claude-plugin/plugin.json`, `skills/` chain + `/evolve`, `agents/backlog-triager`, `hooks/hooks.json` gate hook) published by the root `.claude-plugin/marketplace.json`; the stdlib tools (spec validator, backlog lint, id minter, evolve picker, discovery audit), `fleet-kit.sh` (the one file a consumer vendors), the `spec-gate.yml` reusable-workflow caller, spec/BACKLOG/constitution templates, VERSION + archive (docs/SPEC-DRIVEN.md) | terminal |
| `assistant/` | dir | Fleet assistant kit: the page bridge payload `fleet-assist.js` (`<fleet-assist>`) + stack adapters, so a paired Claude Code session can see and use a fleet page (spec: docs/specs/ASSIST.md, ADR 0014) | terminal |
| `feedback/` | dir | Universal feedback widget kit: `<fleet-feedback>` web component + taxonomy + issue form + stack adapters (spec: docs/specs/FEEDBACK.md) | terminal |
| `issue-autopilot/` | dir | Issue-autopilot kit (OPT-IN): the canonical issue-triage engine + verify-and-close gate + skill/agent skeletons, seeded by fanout.yml (kit standardize). Policy stays in each repo's `.issues/config.yml`, which the kit never writes | terminal |
| `ai-runner/` | dir | AI runner kit: the fleet's model step, consumed BY REFERENCE (`.github/actions/claude-run` + reusable `ai-lane.yml`) — caller template, contract tests, VERSION + archive | terminal |
| `langchain/` | dir | LangChain kit: the `fleet-langchain` Python package, consumed BY DEPENDENCY (pip from this directory) by the hub's console agent and fleet apps — a chat model under the fleet's AI contract (Claude over Claude Code OAuth, the pinned local model via Ollama, caps, a run record per call), the stdlib contract test `test_langchain_kit.py`, the offline pytest suite, VERSION (ADR 0024) | terminal |
| `fleet-engines/` | dir | Fleet engines kit: the fleet/v1 manifest, workflow facts, the audit rulebook, harness scorecard — published to npm as `@bamr87/fleet-engines`, consumed by dependency by GitFactory and zer0-CMS | terminal |
| `elk/` | dir | ELK kit: the vendored Filebeat shipper config, the `com.bamr87.fleet.*` label + rotation fragment (UPS-OPS-17), a standalone single-node ES+Kibana overlay, and one UPS-OPS-10 JSON emitter per stack with the UPS-OPS-12 redaction attached; seeded by `fanout.sh --kit elk` (docs/OBSERVABILITY.md) | terminal |
| `schema/` | dir | Pyramid Schema seed kit: template, protocol snippet, CI check, provenance | required |
| `sdlc/` | dir | SDLC kit (core, per repo): `.github/sdlc.yml` profile + its JSON Schema (`sdlc.schema.json`, the UPS-WORK-01 contract), canonical `AGENTS.md` + pointer `CLAUDE.md` (D4), law-ai-format ADR log (D2), release-please caller `@v1` + one config per release type + manifest + CHANGELOG seed (D5), content queue (UPS-WORK-01/04/05/12, AGENT-07/08/09, REPO-21) | terminal |
| `verify/` | dir | Agent verification kit: feature index scaffold, verify run config, user scenario, Playwright runner + MCP config, fleet-verify caller, verify-feature skill + verifier agent, VERSION + archive (spec: docs/specs/QUALITY.md UPS-QA-50..53; doc: docs/VERIFICATION.md) | terminal |
| `demo/` | dir | Demo kit (constitution § 39): the drafted `demo/demo.yml`, the sandbox `Dockerfile` every recording is made in, VERSION + contract test; seeded by `tools/fanout.sh --kit demo` in every tier (spec: docs/specs/QUALITY.md UPS-QA-70..73; doc: docs/DEMO.md) | terminal |
| `site-quality/` | dir | Site quality kit: thin caller of the reusable site-quality.yml (pinned `@v2`; Lighthouse CI + axe-core 390/1366 px + pa11y contrast, fresh-theme build or live URLs), the `.github/site-quality.yml` config template + its JSON Schema, pass/fail fixture sites and schema fixtures; seeded by `fanout.sh --kit site-quality` (spec: docs/specs/QUALITY.md UPS-QA-60..63) | terminal |
| `ai-ready/` | dir | AI-ready foundation kit (constitution § 16): the A2A v1.0 Agent Card template and kit tests, plus the spec for the `ai-ready.yml` manifest, llms.txt and data API generators, MCP servers (per service and per content site), `server.json`, CLI `--json` and the AIEO score threshold, each planned file linked to its issue; checked by `tools/conformance.py` `ai-ready` | terminal |

## Placement

- New kit → `templates/<kit-name>/` with its own SCHEMA.md if the hub must verify its contents.

## Forbidden

- Kits are copied verbatim into other repos — nothing repo-specific beyond documented `__PLACEHOLDER__` tokens.
