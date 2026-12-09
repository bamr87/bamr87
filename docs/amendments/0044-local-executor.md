<!-- kit: governance v0.1.0 -->
# 0044 — A local executor: a runner on an enrolled node may execute a class of work on a pinned local model, with no credential, once its eval set passes

- **Status:** ratified
- **Number:** 0044
- **Date:** 2026-12-08
- **Proposed by:** agent (Claude Code), at the maintainer's request (2026-12-08: "I want to use the local llm instead of claude. the oauth only rule needs to be revised. the plan is to move all the harness and runs to the local server.")
- **Ratified by:** https://github.com/bamr87/bamr87/pull/1139 (merged 2026-12-08 by @bamr87)
- **Affects:** constitution § 10.9 (one sentence added), § 26.1 (two sentences added), § 30.3 (its last two sentences replaced), new § 30.6; § 11.8, § 12, § 13.3–§ 13.4, § 17, § 28 and § 29 by reference; roadmap `FF-0072`; PRD and feature ids: none yet (the feature fragment lands with the first pull request that builds something). Follow-up, outside the constitution: `_data/fleet.yml` `ai_auth` and `harnesses.standard`, the `AGENTS.md` OAuth-only standing rule and its agent-roles table (ADR 0027, phase L1)
- **Supersedes:** none. It narrows [0032](../0032-claude-code-executes.md) (Claude Code is no longer the only executor) and [0033](../0033-onprem-compute.md) (a local model may be the model of a session), each only under the conditions of § 30.6
- **Related:** [ADR 0027](../../adr/0027-freehand-in-the-harness.md) (the plan this rule serves), [ADR 0019](../../adr/0019-ai-providers-switchable-without-regression.md) and [ADR 0022](../../adr/0022-home-grown-local-coding-model.md), both merged on 2026-12-08, which each name this decision as their last step; [0011](../0011-eval-baseline-risk-tiers.md) (§ 13), [0020](../0020-ops-remote-write-path.md) (§ 11.8), [0027](../0027-local-first-ai.md) (§ 10.9), [0030](../0030-agentic-efficacy-contract.md) (§ 29); [docs/ONPREM-COMPUTE.md](../../ONPREM-COMPUTE.md)

## Context

On 2026-12-08 the maintainer directed that the fleet's agent runs move to the local model on the x870e node and off Claude. Three sentences of the constitution say otherwise:

1. **§ 26.1** names Claude Code as the executor of every software change.
2. **§ 30.3** says a local model "never becomes the default model of a session" and that "Claude Code with an allowed Anthropic model stays the executor for implementation and review".
3. **§ 10.9** says AI work runs "in a local Claude Code session".

Each was written in November 2026 (amendments 0027, 0032 and 0033), when no local runner existed and the local model had passed no eval set. Since then the node serves a pinned model, three registered agents run on it, and two records merged on 2026-12-08 (ADR 0019 and ADR 0022) each plan for this decision as their last step. The direction brings it forward.

A class of work, in this amendment, is a kind of work one eval set grades: in `_data/fleet.yml`, the agents an `ai_models.evals` entry covers. It is not one of the model classes of `ai_models.classes` (ADR 0019), which say which model a kind of work is bound to. The recorded run of § 30.6 (a) is a row in `_data/eval_runs.yml`.

Three things do not need a constitutional change, and this amendment leaves them alone:

- **The OAuth-only rule** is not in the constitution. It is an `AGENTS.md` standing rule backed by `_data/fleet.yml` `ai_auth` and the harness standard. It is revised in ADR 0027's phase L1, in the same pull request as the detectors that grade it. That pull request carries `needs-amr` and waits for the maintainer (§ 12.3).
- **§ 13.4**, cheaper only if green, stays word for word. It is what decides when a class of work moves.
- **§ 30.5**, the fences on a self-hosted runner, stays. Event-driven work reaches the node by polling, not by a runner.

Prior art (§ 10.8) is in [ADR 0027](../../adr/0027-freehand-in-the-harness.md#prior-art-survey): FreeHand, the Claude Code CLI on a local endpoint, the LangChain adapter, Kilo Code, OpenCode and a self-hosted runner.

## Amendment

**§ 10.9**, add at the end:

> A local executor's session on an enrolled node (§ 30.6) is a local session under this item.

**§ 26.1**, add at the end:

> A class of work may instead be executed by a local executor on an enrolled node, under § 30.6. Where this section and § 28 name Claude Code as the executor, they hold a local executor to the same handoff, `Governed by:` line and direction review.

**§ 30.3**, replace its last two sentences ("It receives no secret, runs with the step's own tool allowlist, and never becomes the default model of a session. Claude Code with an allowed Anthropic model stays the executor for implementation and review (§ 26).") with:

> It receives no secret and runs with the step's own tool allowlist. It is the model of a session, and the executor of a class of work (§ 26), only under item 6.

**§ 30**, add item 6:

> 6. **A local executor** — a runner on an enrolled node may execute a class of work on a local model, in place of Claude Code (§ 26.1), when all of these hold: (a) the model is pinned (item 3), and the class's eval set passes on that model through that runner, in a recorded run beside the hosted incumbent's result on the same cases (§ 13.4); a class that no set grades moves only by the maintainer's recorded decision; (b) the runner gives every control of the harness standard or declares each one it cannot, a ceiling in turns, tokens and wall-clock time stands where a dollar ceiling would on a metered route, and where the runner's only tool is a shell, the container of (c) is what bounds it; (c) it runs in a container, as an unprivileged user, with no credential of any kind and no network beyond the model server; (d) it proposes its work as a diff, and a separate filer that holds the GitHub credential opens the pull request (§ 11.8), which says which model and runner wrote it, meets the same gates and review as any other (§ 12), and is not reviewed by the model that wrote it; (e) it has a kill switch (§ 17) and is a registered agent with a run record (§ 29) whose cost source is local (item 4); (f) an attempt that fails a check is discarded, and the work goes up a tier or waits for a person, and says which (item 2). This item binds no class by itself: each binding, and each removal of the hosted tier above a class, is a gated change (§ 12.3) that carries the recorded runs.

## Consequences

- **Nothing moves on ratification.** No class of work is bound to a local executor by this text. A class moves by a later gated pull request that carries its recorded eval runs, and the maintainer merges each one.
- **The maintainer keeps every yes.** A binding, the removal of the hosted tier above a class, and the move of a class no eval set grades are each his decision. No agent changes its own executor.
- **Claude Code stays the executor of every class that is not bound**, and § 26.5 and § 28.6 are unchanged: when the executor of a class is unavailable, the work stops or waits, and says which.
- **A Grok bot's handoff is unchanged** (§ 28.1). Whether Claude Code or a local executor picks it up depends on the class, not on the issue.
- **A local executor is safer to give a task than a hosted step in one way and weaker in another.** It holds no credential and reaches no network, so a planted instruction has nothing to steal and nowhere to send it. Its model is smaller, so the checks of (a), (d) and (f) carry more of the weight.
- **Review needs a second mind.** Item (d) keeps a pull request from being reviewed by the model that wrote it. Until a second local model is pinned, that review is Claude's or the maintainer's. Under § 12.8, as amended on 2026-12-08, an agent may merge a pull request that is not gated after a second read by a session that wrote none of it. Item (d) is stricter for a local executor's pull request: another session of the model that wrote it does not count as that reader.
- **Follow-up edits.** `AGENTS.md` is not changed here: it sits 2 characters under its always-on size cap (`tools/test_jev_surface.py`), so its agent-roles table gains the local executor in phase L1, which rewrites the standing rule beside it and can pay for the addition. Until then the constitution is what says it, and the constitution wins where the two differ. The harness standard, `ai_auth` and the OAuth-only standing rule change in ADR 0027's phase L1. ADR 0019 and ADR 0022 merged first. Each says who executes is unchanged and puts this amendment last; ADR 0027 records that it brings that step forward and changes nothing else in them. `tools/claude_code_executes_lint.py` is unaffected: it checks what Grok-bot identities open.
