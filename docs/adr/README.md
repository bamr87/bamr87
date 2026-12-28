<!-- kit: sdlc v0.1.0 · ADR index (UPS-WORK-04, decision D2: law-ai format) -->

# Architecture Decision Records

> Decisions for bamr87 that are hard to reverse — the stack, data model, security model, public interfaces, and any relaxation of a gate — one file each.

Add an ADR in the same PR as the change it justifies.

## Format

- File name: `NNNN-short-kebab-title.md`, where `NNNN` is a four-digit sequence (`0001`, `0002`, …). Never renumber; a skipped number stays skipped.
- Start from [`0000-template.md`](0000-template.md).
- Required sections: **Status**, **Context**, **Decision**, **Consequences**, **Alternatives considered**, **Supersedes / Superseded by**.
- Status values: `proposed`, `accepted`, `superseded`, `deprecated`. A superseded ADR is never deleted; it links forward to the ADR that replaced it.
- Optional header field **Tracking**: `- **Tracking**: #N`, the issue or epic that delivers the decision.

## Lifecycle

- **Proposed** in the PR that adds the ADR, or that adds a phase section with its own `- **Status**: proposed` line.
- **Accepted by the merge.** The merge of that PR accepts it (the maintainer's ruling of 2026-11-01, amendment `ratification-records`). The maintainer merges it, or an agent does after a second read: a session that wrote none of the PR reads the whole diff and records what it found there (constitution § 12.8). The post-merge `ratify` job in [`jev-number.yml`](../../.github/workflows/jev-number.yml) then sets that line to `accepted` (the rest of the line stays), adds `- **Accepted in**: <PR URL> (merged YYYY-MM-DD by @login)` under it, and sets the status cell of the row below (header line only). A PR merged by anyone else, from one of the hub's automation branches or opened by a bot accepts nothing. GitHub cannot tell the maintainer's own merge from an agent's with the maintainer's token (both read `bamr87`), so `Accepted in` can name the maintainer for an agent's merge; the second read recorded on the PR tells them apart.
- **Completed when the tracking epic closes.** When the maintainer closes the issue named by **Tracking** as completed and every one of its sub-issues is closed, the job adds `- **Completed**: YYYY-MM-DD (#N closed)` to the header of an accepted ADR. An issue closed by anyone else, or as not planned, leaves it pending.
- **Accepted in** and **Completed** are written by the job through a ratification-record PR (constitution § 12.3), never by hand. Run `python3 -m tools.jev ratify plan` to see what it would record ([docs/JEV.md](../JEV.md#ratification-records)).

## Index

| ID | Title | Status |
| --- | --- | --- |
| 0001 | [Record architecture decisions](0001-record-architecture-decisions.md) | accepted |
| 0002 | [Agent step specs and the local loop runner](0002-agent-step-specs-and-local-runner.md) | accepted |
| 0003 | [The fleet platform: workloads placed across nodes, OpenTofu for infrastructure, a path to any cluster](0003-fleet-platform-nodes-iac-and-scale-out.md) | accepted |
| 0004 | [Recursive harness refinement: the Harness² method adopted into JEV, the hub's harness surface as a sensor, and a human-gated experience library](0004-recursive-harness-refinement.md) | accepted |
| 0005 | [The Harness Console is the fleet's portal: one launcher from the registry, frontends mounted by frame and bridge, one shell per surface](0005-console-as-fleet-portal.md) | accepted |
| 0006 | [Django is the hub's management backend and what a frontend's private mode signs in to: accounts, admin and operational records in a database, the registries still in git, the FastAPI console ported route family by route family](0006-django-management-backend.md) | accepted |
| 0007 | [The Workflow Studio: the atlas grown to the fleet, one read model on every surface, every change planned and reviewed](0007-workflow-studio.md) | accepted |
| 0008 | [GitHub Actions as the agentic SDLC substrate: typed decisions gate risk, telemetry scores efficiency, tests gate correctness](0008-typed-decisions-as-pipeline-gates.md) | superseded by 0017 |
| 0009 | [The agentic efficacy model: one agent inventory, five KPIs per kind of agent, and checks that run in shadow before they gate](0009-agentic-efficacy-model.md) | accepted |
| 0010 | [The fleet graph and outcome learning: one model of what the control plane manages, and a shadow estimate of where each loop's work lands](0010-fleet-graph-and-outcome-learning.md) | accepted |
| 0011 | [One framework, many instances: the stack installs for any owner](0011-one-framework-many-instances.md) | accepted |
| 0012 | [Merge readiness: every pull request is checked, reviewed and adjusted before it merges, and says so in one place](0012-merge-readiness.md) | accepted |
| 0013 | [The docked assistant and the page bridge: an agent session may see and use the console page a person has open, and the confirming yes stays theirs](0013-console-page-assistant.md) | accepted |
| 0014 | [The fleet assistant baseline: one page bridge, an adapter per platform, and the console as the one broker](0014-fleet-assistant-baseline.md) | accepted |
| 0015 | [The branch model, declared once: work, session and automation prefixes, and one ruleset per repo that allows only the merge commit § 12.2 requires](0015-branch-model-and-fleet-ruleset.md) | accepted |
| 0016 | [The hub structure contract: declared layers and limits, a ledger that only shrinks, and one pass over the checks a change owes](0016-hub-structure-contract.md) | accepted |
| 0017 | [ADR 0008 withdrawn: typed decisions go back to direction, and its cost levers join the Workflow Studio](0017-withdraw-typed-decision-gates.md) | accepted |
| 0018 | [Clouds are fleet targets: providers declared once, deployments read from the repos, and one neutral contract each for identity, infrastructure, workload, telemetry and cost](0018-clouds-as-fleet-targets.md) | accepted |
| 0019 | [AI providers are switchable without regression: a class binds a kind of work to a model in one place, every other place that names a model is counted down to zero, and a switch needs its evals recorded on the target](0019-ai-providers-switchable-without-regression.md) | accepted |
| 0020 | [The platform is hosted on Google Cloud and entered through the main site: one machine that is a fleet node, one file that says what is hosted, and a sign-in page that links to each service's own sign-in](0020-platform-on-google-cloud.md) | accepted |
| 0021 | [One settings framework: every setting declared once as a typed model, and the console's Settings built from it](0021-one-settings-framework.md) | accepted |
| 0022 | [A home-grown coding model on the x870e node: the fleet owns the yardstick, the harness, the data and the adapters, serves an open-weight base under them, and a class of work moves to it only on recorded parity](0022-home-grown-local-coding-model.md) | accepted |
| 0023 | [The edge-only Mac: the Mac runs no standing containers, x870e holds every store, and one outbound link carries everything between them](0023-edge-only-mac.md) | accepted |
| 0024 | [LangChain in the harness: one contract-bound adapter for the fleet, and a local-model agent the console runs](0024-langchain-in-the-harness.md) | accepted |
| 0025 | [One orchestration plane: every loop in one record, one write path for its settings, and learning that advises before it steers](0025-one-orchestration-plane.md) | accepted |
| 0026 | [One fleet launcher: one port map, the core as the only hub stack, and a narrow network for the shared services](0026-one-fleet-launcher.md) | accepted |
| 0027 | [FreeHand on the local model: every agent run moves to the x870e node, a class of work leaves Claude when its eval set passes locally, and the rules that assumed a Claude login are revised](0027-freehand-in-the-harness.md) | accepted |
| 0028 | [The hub's VS Code extension: a fifth operator surface that attaches to the console's runtime, runs the console's pages from the same source, and adds only what an editor can](0028-hub-vscode-extension.md) | accepted |
| 0029 | [xui, the terminal toolkit repository: the toolkit layers leave bashOS and the hub for one light repository, moved with their history, while bashOS stays the runtime and OS image and the hub stays the control plane](0029-xui-terminal-toolkit.md) | accepted |
| 0031 | [The console's app shell: five regions, one page registry, and a sidebar that folds to a rail of sections](0031-console-app-shell.md) | accepted |
| 0032 | [Self-host PostHog on the local XE server as shared fleet infrastructure for the fleet's public web surfaces](0032-posthog-self-hosted-on-xe.md) | proposed |
| 0033 | [The Hugging Face model plane on the x870e node: one catalog of pinned open-weight models, one store, a runtime per kind of work, and every fleet repo wired to it](0033-hugging-face-model-plane.md) | accepted |
| 0034 | [One backing plane per node: shared data and model services by default, one version of each image family, one metrics stack, and each Dockerfile built once](0034-shared-backing-plane.md) | proposed |
| 0035 | [Staged promotion: work lands on an integration branch, moves to a verification branch in batches a reviewer can read whole, and is released to the default branch by the maintainer's merge](0035-staged-promotion.md) | proposed |
| 0036 | [jevv values each loop and directs every transaction by rule, and JEV asks typed questions of any provider through one API on the x870e node](0036-jevv-value-model.md) | proposed |
