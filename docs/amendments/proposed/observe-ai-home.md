<!-- kit: governance v0.1.0 -->

# NEW — observe-ai becomes the home of observability, and the hub plugs it in as a submodule

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-29
- **Proposed by:** Claude Code, at Amr's request on 2026-12-29: "keep this in bamr87. no need to consolidate anything yet. add an amendment for the deviation. access is not being sold on this." And later that day: "be sure to migrate the monorepos codebase out to observe-ai as a replacement. the goal is to plugin to the observe-ai as a submodule to montior the fleet."
- **Ratified by:**
- **Affects:** constitution § 36.6 (observability's home moves) and § 22 (new item 6); PRD and feature ids: none
- **Supersedes:** none
- **Related:** epic [#1473](https://github.com/bamr87/bamr87/issues/1473) (observe-ai); [#1412](https://github.com/bamr87/bamr87/issues/1412) (agents-observe enrichment); [#1444](https://github.com/bamr87/bamr87/issues/1444) (OpenLIT evaluation); amendments [0023](../0023-repo-cap-42.md) (§ 22), [0047](../0047-flow-first.md) (§ 36.6) and [0049](../0049-build-align-reuse.md) (§ 10.8)

## Context

Amr asked on 2026-12-29 for the fleet's observability tools to become a product of their own: a rebranded fork of [Agents Observe](https://github.com/simple10/agents-observe) named `observe-ai`, in a separate repository that also holds the stores, collectors and dashboards, usable as a submodule by this hub and by bash-365, and safe for more than one tenant. The Agents Observe installation that runs today stays as it is until he approves replacing it. The hub's own observability code moves to `observe-ai`, and the hub uses it from there.

Two rules do not allow that today:

- § 36.6 names the hub's plane as the one home of observability. A second home is merged into it or retired.
- § 22 says that a new repository in the `bamr87` account comes with the consolidation of an existing one. Before `observe-ai` the account held 37 of its 42 repositories (counted on 2026-12-29, private and archived ones included).

The rule stays: one home. The home changes, and for the length of the move there are two copies.

## Build, align, and reuse review (§ 10.8)

Licenses were read on 2026-12-29.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| [simple10/agents-observe](https://github.com/simple10/agents-observe) | MIT | Fork | It has the live agent dashboard. It has no sign-in, tenants, masking or retention, and adding them changes every layer. Its history and license stay in the fork. |
| An adapter that reads a running Agents Observe (the plan in #1473) | — | Reject | The data would already be stored without tenants or masking. |
| The hub's `tools/observability/`, its session analysis, telemetry queries, session names and trace evaluators | MIT | Move | They are about any fleet of agents, not about this one. The hub keeps the parts that read its own lake, ledgers and settings. |
| [openlit/openlit](https://github.com/openlit/openlit) | Apache-2.0 | Undecided, in #1444 | The trace store is an optional part of `observe-ai`, so that decision stays open. |

## Amendment

Replace constitution § 36 item 6 with:

> 6. **One home per concern** — a concern has one home in the fleet. Observability's home is `bamr87/observe-ai`, which holds the toolset as a product of its own: the agent dashboard and its analysis, the collectors, and the stores with their configuration. The hub plugs it in as the submodule `projects/observe-ai` to monitor the fleet, and keeps only what is about this fleet: the settings (`_data/fleet.yml` `observability:`), the shippers and joins that read its own lake and ledgers, and the adapters (`tools/dash observe`, the console's Observe pages). The hub's earlier copy (`tools/observability/` and its compose services) is removed once the hub runs from the submodule; until then it takes fixes only. What runs on a node changes when the maintainer approves that deploy (§ 10.5). bamr87/fleet-observe is retired and archived. A second home found later is merged into the first or retired. _(amendment `observe-ai-home`)_

Add item 6 to constitution § 22:

> 6. **Deferred consolidation for `observe-ai`** — `bamr87/observe-ai` is added without the paired consolidation of items 2 and 5, by the maintainer's decision of 2026-12-29. The cap of 42 stands, and so do items 2 and 5 for every other repository. _(amendment `observe-ai-home`)_

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. Amr asked for this one on 2026-12-29. As #1454 and #1467 did, this pull request adds its slug, `observe-ai-home`, to `_data/fleet.yml` `flow.freeze.allow`. Merging it accepts that exception.

## Consequences

- The account holds 38 of 42 repositories. Amr created `bamr87/observe-ai` on 2026-12-29.
- The move takes several pull requests: the submodule is registered, the code moves to `observe-ai`, and the hub switches to it and removes its own copy.
- History in the hub's stores is not carried over by itself. The stores it leaves behind stay on the node until Amr says that they can go.
- Epic #1473 still plans an adapter without a fork, and a backing plane that stays in the hub. It needs to be brought in line with this record.
- Access to `observe-ai` is not sold. The Elastic License 2.0, which covers the optional Phoenix part, does not allow offering that software to others as a hosted service, so selling access would need a new decision.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
