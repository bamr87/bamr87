# tools/feature_review/

> The weekly feature review: every fleet repo's feature index and PRD validated and matched at $0, critiqued by three capped agents, decided in bulk on the console, and applied as roadmap and feature fragments.

The operator doc is [docs/FEATURE-REVIEW.md](../../docs/FEATURE-REVIEW.md) and the decision [ADR 0030](../../docs/adr/0030-feature-review-harness.md). This page is how the code is laid out.

```bash
tools/dash features review scan          # $0: gather, validator, matcher → _data/feature_review.yml
tools/dash features review run --yes     # … and the critic, librarian and harmonizer (capped, tool-less)
tools/dash features review decide --hold --where kind=validate --note "next sprint"
tools/dash features review apply --write # approvals → _data/roadmap.d/, docs/features/features.d/
python3 tools/test_feature_review.py     # offline
```

## How a finding travels

1. **`gather.py`** reads each repo at `origin/<branch>`: its feature index, PRD, README, dependency manifests and file tree, and fingerprints them.
2. **`validate.py`** (the validator) and **`match.py`** (the matcher) turn those facts into findings, one per repo and rule, and into the clusters, the capability spread and the library candidates the agents read.
3. **`run.plan_agents`** decides which agent sessions the week needs (only what changed), **`agents.trim`** fits them inside `run_usd` and the month's headroom, and **`agents.run_session`** runs each as one tool-less `dash-gen ai-run`. The parsers (`parse_critic`, `parse_librarian`, `parse_harmonizer`) keep only what names things the session was given.
4. **`ledger.merge`** folds the week into `_data/feature_review.yml`: known keys and reworded repeats keep their key, dismissed findings stay suppressed, findings the validator no longer raises resolve, undecided agent findings expire.
5. The maintainer decides on the console (`tools/console/feature_review_api.py`, the page `web/src/pages/FeatureReview.tsx`) or with `cli decide`; **`ledger.decide`** writes `_data/feature_decisions.yml`.
6. **`apply.py`** turns approved decisions into `FF-NEW` roadmap fragments (and a `HUB-NEW` feature fragment for a hub feature) in the working tree. The merge numbers them.

**`report.py`** renders the week in Markdown (`.fleet/feature-review/<week>/report.md`, `digest`).

## The modules

| Module | What it holds |
| --- | --- |
| `config.py` | settings over DEFAULTS, model classes resolved, the enums |
| `gather.py` | targets, per-repo facts, the radar and roadmap per project |
| `validate.py` | the validator's rules |
| `match.py` | clusters, capabilities, library candidates, the agents-off findings |
| `agents.py` | prompts, schemas, the trim, the capped call |
| `ledger.py` | keys, merge, decide, view, summary |
| `apply.py` | fragments from approvals |
| `report.py` | the Markdown report |
| `page.py` | the console page's document, built without a web framework (the snapshot uses it too) |
| `run.py` | one pass and the weekly due check |
| `cli.py` | the command line |
