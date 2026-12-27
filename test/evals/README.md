# evals

The hub's agent eval sets (constitution § 13.1–13.2). Each directory is one agent role, and its `cases.yml` holds the role's tasks: the input, the expected output, the pass criterion and, optionally, an LLM-judge rubric. A task is a real past one wherever the role has a past; a set that had to be written before its role had any says so, case by case ([SCHEMA.md](SCHEMA.md)). `tools/evals.py` runs a set. `tools/test_evals.py` validates every set offline and is run by the `python-tests` workflow on every pull request, every push to `main` and every night, so a change to a prompt, a tool or the model list that breaks a set fails that check. No workflow runs a set against a model: a model run is local and started by hand. A model is asked through a runner picked by its provider, and a run on the node's local model states its runner, digest, turns, tokens, wall clock and energy ([docs/EVALS.md](../../docs/EVALS.md#runners)).

| Role | Kind | Cases | Under test |
| --- | --- | ---: | --- |
| [`console-assist/`](console-assist/cases.yml) | model | 24 | the console's assistant (the `assist` op): its shipped prompt, tool allowlist and the real MCP layer, against a recorded page |
| [`index-supplement/`](index-supplement/cases.yml) | model | 20 | the code index's embedder (§ 30.3) on the dot-directories the hub indexes itself: 20 questions local sessions had about `.github`, each passing when its file is in the first 10 hits; the set passes at 13, the baseline it was served at |
| [`jev-classify/`](jev-classify/cases.yml) | deterministic | 31 | `tools/jev/classify.py` `classify()` + `kind_of()`: JEV's conflict tier ladder |
| [`jev-merge-judge/`](jev-merge-judge/cases.yml) | model | 18 | the merge-intent judge (§ 30.3): the pinned local model labelling resolutions of the jev-tier1-local conflicts `keeps_both` or `drops_a_side`, the check JEV's `validate()` cannot make |
| [`jev-owner-question/`](jev-owner-question/cases.yml) | model | 38 | the typed question of issue triage (`tools/jev/triage.py`, § 30.3): the pinned decision model saying which issues need the owner before an agent; passes at `min_pass` |
| [`jev-tier1-local/`](jev-tier1-local/cases.yml) | model | 8 | JEV's local tier (§ 30.3): the pinned local model resolving real three-way conflicts through `resolve_with_model("tier1_local")`, graded by JEV's `validate()` and the kept lines |
| [`jevv-direction/`](jevv-direction/cases.yml) | deterministic | 40 | `tools/jev/decide/engine.py` `ci()`: who should act on a failed CI run, against 40 real failures; passes at `min_pass` |
| [`lpic1-labs/`](lpic1-labs/cases.yml) | model | 16 | the pinned local model as an administrator: it does labs of bashOS's LPIC-1 course in fresh practice machines, and each lab's own check says how much of the work is done; passes at `min_pass` |
| [`pr-ai-analysis/`](pr-ai-analysis/cases.yml) | model | 20 | the CI failure analyst of `pr-review.yml` (§ 19.11): its shipped prompt and parser, against past failed PR runs |
| [`qa-lead/`](qa-lead/cases.yml) | deterministic | 28 | QA Lead, the § 15 completeness reviewer (`.github/scripts/dash-gen/qa_lead.py` `decide()`): the gate, the four lines and the event, against real past pull requests |
| [`t1-intake/`](t1-intake/cases.yml) | model | 14 | the issue pipeline's tier-1 intake prompt: the ready / blocked exit and the type label |

```bash
python3 tools/evals.py list                              # roles with a set
python3 tools/evals.py run jev-classify                  # offline, no model
python3 tools/evals.py run qa-lead                       # offline, no model
python3 tools/evals.py run t1-intake --dry-run           # schema only, no model
python3 tools/evals.py run console-assist --dry-run      # recordings, sources and rules, no model
python3 tools/evals.py run jev-tier1-local --dry-run     # builds every case and proves it conflicts, no model
python3 tools/evals.py run index-supplement --dry-run    # every case names a file the supplement indexes, no model
python3 tools/evals.py run index-supplement              # $0 metered: the node's pinned embedder against the built index
python3 tools/evals.py run jev-tier1-local               # $0 metered: the node's pinned local model resolves each case
python3 tools/evals.py run jev-tier1-local --judge --phoenix   # …and judge each resolution; record the run as a Phoenix experiment
python3 tools/evals.py run jev-tier1-local --model claude-haiku-5-5 --judge --phoenix   # SPENDS (~$0.02): the same cases on hosted tier 1, to compare
python3 tools/evals.py run jev-merge-judge --phoenix    # $0 metered: the judge's own set, as an experiment
python3 tools/evals.py run jev-owner-question --record  # $0 metered: the pinned decision model, 38 typed questions in about 10 seconds
python3 tools/evals.py run lpic1-labs --record          # $0 metered: the node's pinned model does 16 labs in practice machines (Podman, KVM)
python3 tools/evals.py run --all --dry-run --json        # every set offline, as JSON
python3 tools/evals.py run t1-intake                     # SPENDS: asks the set's pinned model, capped by budget.local_usd
python3 tools/evals.py run t1-intake --model qwen3-8b-cc --record        # $0 metered: the node's pinned model, kept as a row
python3 tools/evals.py run pr-ai-analysis --model qwen3-8b-cc --record   # $0 metered: the same for the CI failure analyst
python3 tools/evals.py run console-assist --canary       # SPENDS: five capped sessions on assistant.model
```

The case format, how to add a role and how to grow a set are in [docs/EVALS.md](../../docs/EVALS.md). Placement rules are in [SCHEMA.md](SCHEMA.md).
