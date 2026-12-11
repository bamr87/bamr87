# 0008. Live in the fleet hub

- Status: accepted, with the hub pull request that moves it
- Date: 2026-12-11
- Supersedes: [0006](0006-separate-repository.md), in where the code lives; its reasons for one engine across repositories stand

## Context

[0006](0006-separate-repository.md) moved localloop out of the site into a repository of its own. That repository was never published: the bamr87 account was already over the hub constitution's cap of 42 repositories (§ 22, 44 on 2026-12-11), and a new repository there needs the maintainer's approval and an existing repository merged away in the same request.

The hub already held what localloop had copied. Its `infra/ollama/` is the model server and the pinned model that localloop's `config/ollama/` reproduced, its `_data/fleet.yml` pins that model, its agent inventory registers every local job (§ 29), and its ADR 0027 moves agent runs to the local node. localloop was a local job the hub did not know about.

## Decision

localloop lives in the hub at `tools/localloop/`, imported with its history by a merge commit. The model server and the model are the hub's `infra/ollama/`, and localloop keeps no copy. The hub registers the loop as the local job `local:localloop`, and its CI runs localloop's offline tests through `tools/test_localloop.py`.

What does not change: the engine stays standard library only and serves any repository a run file names; a task still reads its target's own tools; the docs and these records stay in `tools/localloop/docs/`, numbered here and not in the hub's `docs/adr/`.

## Consequences

- No repository is added to the account.
- A change goes through a hub pull request and the hub's gates: the SCHEMA pyramid, Prettier, the drift check, and the agent inventory. The hub's AGENTS.md and constitution apply alongside this folder's AGENTS.md.
- Paths are the hub's: the systemd unit assumes the hub is checked out at `~/bamr87`, and the commands run from `tools/localloop/`.
- A change to how the loop runs, what it reads or which model it uses updates its entry in `_data/fleet.yml` too.
