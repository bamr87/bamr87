---
schema: '0.1'
coverage: listed
---

# SCHEMA — index-supplement

> The eval set for the code index's embedder on the dot-directories the hub indexes itself (`_data/fleet.yml` `observability.indexing.supplement`, constitution § 30.3): questions local sessions had about `.github`, each with the file that answers it, run by `python3 tools/evals.py run index-supplement`.

## Conventions

- Each case is one question (`input.query`, in words) and the file or files that answer it (`expected.paths`), every one a file under a tree the supplement indexes.
- `source` names the local session the question came from (the first eight characters of its id), the day, and the shell search it ran; the pattern it grepped for stays in `source` and out of `query`.
- A case passes when one of its paths is among the first `top_k` hits at or above the contract floor, searched as it would be served: the workspace collection and the supplement taking turns. The set passes at `min_pass` cases, not at every case: retrieval is ranked, not exact.
- `top_k` was fixed before the first run. `min_pass` was 16 before the first run, which scored 13 on 2026-11-30; the maintainer then chose to serve the supplement (`observability.indexing.supplement.serve`) at that baseline and set `min_pass` to 13, the floor the served index must hold. An agent never lowers either number to meet a run: a change is the maintainer's, in a gated pull request, and the set's header says when and why.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `cases.yml` | file | The cases (`schema: evals/v1`, `mode: model`, `top_k: 10`, `min_cases: 20`, `min_pass: 13`) | required |

## Placement

- A question a session had about a dot-directory → a case in `cases.yml`, its `source` naming the session and the search.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No case written after seeing where the index ranks its answer: a case is a past task, never a probe of the model.
- No path outside the trees the supplement indexes: the workspace collection is Kilo's, and this set does not grade it.
