<!-- kit: governance v0.1.0 -->

# NEW — observe-ai: the observability toolset gets its own repository in the bamr87 account, with its consolidation deferred

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-29
- **Proposed by:** Claude Code, at Amr's request on 2026-12-29: "keep this in bamr87. no need to consolidate anything yet. add an amendment for the deviation. access is not being sold on this."
- **Ratified by:**
- **Affects:** constitution § 36.6 (a deviation added) and § 22 (new item 6); PRD and feature ids: none
- **Supersedes:** none
- **Related:** epic [#1473](https://github.com/bamr87/bamr87/issues/1473) (observe-ai); [#1412](https://github.com/bamr87/bamr87/issues/1412) (agents-observe enrichment); [#1444](https://github.com/bamr87/bamr87/issues/1444) (OpenLIT evaluation); amendments [0023](../0023-repo-cap-42.md) (§ 22), [0047](../0047-flow-first.md) (§ 36.6) and [0049](../0049-build-align-reuse.md) (§ 10.8)

## Context

Amr asked on 2026-12-29 for the fleet's observability tools to become a product of their own: a rebranded fork of [Agents Observe](https://github.com/simple10/agents-observe) named `observe-ai`, in a separate repository that also holds the stores, collectors and dashboards, usable as a submodule by this hub and by bash-365, and safe for more than one tenant. The Agents Observe installation that runs today stays as it is.

Two rules stand in the way:

- § 36.6 says that observability has one home, the hub's plane, and that a second home is merged into the first or retired.
- § 22 says that a new repository in the `bamr87` account comes with the consolidation of an existing one. The account holds 37 of its 42 repositories (counted on 2026-12-29, private and archived ones included).

The rule in § 36.6 is still right about the end state. What it lacks is a way to get there: the toolset has to exist beside the hub's plane for a while before the fleet can move to it.

## Build, align, and reuse review (§ 10.8)

Licenses were read on 2026-12-29.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| [simple10/agents-observe](https://github.com/simple10/agents-observe) | MIT | Fork | It has the live agent dashboard. It has no sign-in, tenants, masking or retention, and adding them changes every layer. Its history and license stay in the fork. |
| An adapter that reads a running Agents Observe (the plan in #1473) | — | Reject | The data would already be stored without tenants or masking. |
| The hub's `tools/observability/` | MIT | Align | `observe-ai` has the same kinds of store and collector, set up so that they need nothing from the hub. |
| [openlit/openlit](https://github.com/openlit/openlit) | Apache-2.0 | Undecided, in #1444 | The trace store is an optional part of `observe-ai`, so that decision stays open. |

## Amendment

Add to the end of constitution § 36 item 6:

> **Deviation for `bamr87/observe-ai`** — that repository holds the observability toolset as a product of its own: the agent dashboard, the collectors and the stores with their configuration. It may stand beside the hub's plane while the fleet still runs on that plane. The hub's plane and the services on the nodes stay as they are until the maintainer approves the fleet's move to `observe-ai` as a submodule (§ 10.5). With that move the hub keeps only its own configuration, its copy of the stack is retired, and this deviation ends. _(amendment `observe-ai-home`)_

Add item 6 to constitution § 22:

> 6. **Deferred consolidation for `observe-ai`** — `bamr87/observe-ai` is added without the paired consolidation of items 2 and 5, by the maintainer's decision of 2026-12-29. The cap of 42 stands, and so do items 2 and 5 for every other repository. _(amendment `observe-ai-home`)_

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. Amr asked for this one on 2026-12-29. As #1454 and #1467 did, this pull request adds its slug, `observe-ai-home`, to `_data/fleet.yml` `flow.freeze.allow`. Merging it accepts that exception.

## Consequences

- The account goes to 38 of 42 repositories when `bamr87/observe-ai` is created. Amr creates it.
- Until the move there are two copies of the stack's configuration, and a fix that matters to both is made in both.
- Registering `observe-ai` as a submodule here is a pull request of its own. So is the move of the fleet's plane, which needs Amr's approval to deploy.
- Epic #1473 still plans an adapter without a fork, and a backing plane that stays in the hub. It needs to be brought in line with this record.
- Access to `observe-ai` is not sold. The Elastic License 2.0, which covers the optional Phoenix part, does not allow offering that software to others as a hosted service, so selling access would need a new decision.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
