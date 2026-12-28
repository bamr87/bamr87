---
schema: '0.1'
coverage: listed
---

# SCHEMA — evals

> The agent eval sets (constitution § 13.1): one directory per agent role, each holding the role's tasks with their expected output, run by `tools/evals.py` and checked offline by `tools/test_evals.py` in the `python-tests` workflow.

## Conventions

- One directory per role, named as `tools/evals.py` `ADAPTERS` names it; the directory holds exactly one `cases.yml` (`schema: evals/v1`).
- Every case has `id`, `source`, `input`, `expected` and `pass`; a set may add `rubric` for an LLM judge and `min_cases` as a floor the runner enforces.
- `source` is the real task a case came from: an issue, a pull request, a ledger row, a conversation. A role with no history yet may hold a case written for one stated rule of its prompt instead, on three conditions: `source` says so and quotes the rule, the set's header says that its cases were written this way and are to be replaced (the runner reports how many there are), and a real task replaces the case once one exists. `console-assist` is the first such role: it was written when its model had answered two messages, neither on a page that was recorded.
- A ranked set (retrieval) names `top_k` and `min_pass`: a case passes inside the first `top_k` results and the set passes at `min_pass` cases. Both are fixed before the first run; only the maintainer changes one afterwards, and the set's header says when and why.
- A model-backed set names its `model`, an id in `_data/fleet.yml` `ai_models.allowed`, or, where the role's own configuration pins one, `model_from` naming that key.
- A set whose cases point at another set's inputs names that set in `inputs_from`, so a recorded run goes stale when either file changes (`fleetcore.aimodels.set_hash`).

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What an eval set is, the case format, and how to run and grow one | required |
| `console-assist/` | dir | The console's assistant (`assist` op): a question, a recorded page and deterministic rules; validated offline, model-run by hand on a canary subset | required |
| `index-supplement/` | dir | The code index's embedder on the dot-directories the hub indexes itself (`observability.indexing.supplement`, § 30.3): questions local sessions had about `.github` and the file that answers each; validated offline, model-run on the node at $0 metered against the built index | required |
| `jev-classify/` | dir | JEV's deterministic conflict classifier (`tools/jev/classify.py`), run fully offline | required |
| `jev-merge-judge/` | dir | The merge-intent judge (`tools/jev/judge.py`, § 30.3): resolutions of the jev-tier1-local conflicts, each with the verdict a correct judge returns (`keeps_both` / `drops_a_side`); model-run on the node at $0 metered | required |
| `jev-owner-question/` | dir | The typed question issue triage asks in shadow (`tools/jev/triage.py`, § 30.3): public issues the rules give to an agent, labelled with who each needs first; validated offline, model-run on the node at $0 metered, with a floor (`min_pass`) | required |
| `jev-tier1-local/` | dir | JEV's local tier (`jev.tiers.tier1_local`, § 30.3): real three-way conflicts resolved by the pinned local model through `resolve_with_model`; each case proven to conflict offline, model-run on the node at $0 metered | required |
| `jevv-direction/` | dir | `jevv`'s rules for who acts on a failed CI run (`tools/jev/decide/engine.py`): real failures labelled by a reader who had not seen the rules; run fully offline, with a floor (`min_pass`) | required |
| `lpic1-labs/` | dir | The pinned local model as an administrator (`tools/evals_lpic1.py`, § 30.3): the labs of bashOS's LPIC-1 course that nobody tunes on, done in fresh practice machines and judged by each lab's check; validated offline, model-run on the node at $0 metered, with a floor (`min_pass`) | required |
| `pr-ai-analysis/` | dir | The CI failure analyst of `pr-review.yml` (§ 19.11): past failed PR runs, the caused-by-PR verdict and the root cause; schema-checked offline, model-run locally | required |
| `qa-lead/` | dir | QA Lead, the § 15 completeness reviewer (`.github/scripts/dash-gen/qa_lead.py`): real past pull requests and the gate, event and lines each must get; run fully offline | required |
| `t1-intake/` | dir | Issue-pipeline tier 1 intake: ready / blocked and the type label; schema-checked offline, model-run locally | required |

## Placement

- New agent role → `<role>/cases.yml` here, an adapter in `tools/evals.py` `ADAPTERS`, a row in this table, and the role named in `docs/EVALS.md`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No secrets, tokens or private issue text in a case — `input` is a summary of a public issue, or its opening lines where the role reads the issue itself.
- No case invented to make a set pass. A case written for a rule is held to the convention above: it names the rule it tests, and it is never tuned to what a model happened to answer.
