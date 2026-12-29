# Flow

> How work moves through the factory: WIP limits, merge on green, held items that expire, the sprint freeze, right-sized spokes and one home per concern (constitution § 36, amendment `flow-first`).

The factory exists to ship. When the queue outran the one person who decides, every new rule and loop made it worse, so § 36 puts finishing ahead of starting. Settings live in `_data/fleet.yml` `flow:` and `pr_queue:`; the tool is [`tools/flow.py`](../tools/flow.py).

## WIP limits (§ 36.1)

At most 5 open pull requests in a spoke, 15 in the hub and 60 across the fleet. A loop or agent asks before it opens one, and at the limit it opens nothing and spends nothing:

```bash
python3 tools/flow.py gate --repo bamr87/README   # exit 0: room; exit 3: at the limit
python3 tools/flow.py wip                         # every repo against its limit
```

A person may always open a pull request. `wip` and `gate` read GitHub with one search, so they run locally or on a schedule, never on a pull request.

## Merge on green (§ 36.2)

An agent merges every pull request that is mergeable under § 12.1, ungated under § 12.3 and needs no second read under § 12.8, through the PR queue under standing approval:

```bash
tools/dash prs plan merge --agent-mergeable --by claude-code
tools/dash prs apply --plan-id <id> --apply --standing --actor claude-code
```

Each merge is a merge commit matched to the head commit, audited in `.fleet/prqueue/audit.jsonl` and capped at 200 ops an hour. A gated, release or ratification pull request is skipped, never merged by an agent: those stay Amr's merge on GitHub. Switches: `pr_queue.merge.enabled`, `pr_queue.merge.on_green`, `pr_queue.standing.enabled`.

## Held items expire (§ 36.3)

Anything labelled `agent:hold` or `needs-amr` carries one question Amr can answer in a line. After 14 days it goes into the weekly decision batch; an issue still unanswered after that batch is closed as not planned with a note saying how to reopen it.

```bash
python3 tools/flow.py labels    # held items past the age limit
```

## The freeze (§ 36.4)

Until 2027-01-31 (`flow.freeze.until`) the factory does not grow: no new amendment proposal, no new scheduled workflow and no net new agent. Drift check (w) runs `python3 tools/flow.py freeze --base origin/main` and fails a pull request that adds one. Fixes, retirements and repeals pass; `flow.freeze.allow` names what the cleanup itself adds.

## Right-sized spokes (§ 36.5)

A repo at the `experiment` tier (`_data/standards.yml`) carries the lite kit: README, LICENSE, `.gitignore`, `AGENTS.md` with `CLAUDE.md`, the lint kit, CI and the `@claude` handler. The lint kit is the same in every repo and every tier. `tools/fanout.sh` skips the heavier kits for it unless `FANOUT_ALLOW_EXPERIMENT=1`, and a spoke may delete them, as fleet-mobile did. A repo moves to `active`, and takes the full kits, when it ships to users.

## One home per concern (§ 36.6)

Observability's home is [bamr87/observe-ai](https://github.com/bamr87/observe-ai), which the hub plugs in as a submodule; until that move is done, the hub's own plane runs ([OBSERVABILITY.md](OBSERVABILITY.md)). bamr87/fleet-observe is retired and absorbed ([CONSOLIDATION.md](CONSOLIDATION.md)). A second home found later is merged into the first or retired.

## Agents earn their place (§ 36.7)

An agent with an R1 gap (no exact model, kill switch or budget) when the freeze ends is switched off until fixed, and a scheduled agent with no accepted outcome in 30 days is switched off by the weekly close-out, with the reason in its switch record. `tools/dash agents --verbose` lists the gaps.
