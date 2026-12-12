# 0006. A repository of its own

- Status: superseded by [0008](0008-live-in-the-hub.md) in where the code lives
- Date: 2026-12-11

## Context

The loop started as `scripts/localloop/` inside the site it first wrote for (lifehacker). The user intends to use the same harness across repositories, continuously, and the engine never needed anything from that site.

## Decision

Move the engine, the tasks, the configuration and the documentation into their own repository, `localloop`. A run file in `targets/` names the repository to work on; the task reads that repository's own tools (the wargames task loads the site's `verify-tutorials.py`), so the site keeps its replay check and the loop keeps no copy of it.

## Consequences

- One loop serves many repositories; each gets a run file, and a task if its work is new.
- A task depends on its target's layout and tools. The tests use a small fixture site; `selftest` runs against the real one.
- The site documents its tutorials and points at this repository for how they are drafted.
