# The Hugging Face model plane — evidence

> **Feature:** `HUB-NEW:hf-model-plane` (`docs/features/features.d/hf-model-plane.yml`; serves `FR-NEW:hf-model-plane`) · **Decision:** ADR 0033 · **Result:** PASS for what H0 delivers, by hand, on 2026-12-20, on the x870e node itself. Nothing was downloaded or started: every transcript is read-only, and the one command that would change the node (`pull --apply`) was not run.

What a person can do after this change: in a terminal on the node, see every open-weight model the fleet pins, whether it is in the store and served, which runtime serves it, and what each fleet repo takes from it; see exactly what a pull would fetch and run before anything is fetched; check the catalog against the Hugging Face Hub; and print the variables that wire one repo to the plane.

## How it was run

- The branch `feat/hf-model-plane`, from a worktree on the node (hostname `steamdeck`, the x870e), with the host's `python3` and PyYAML.
- The node's Ollama was live on `127.0.0.1:11434` and serving its five models; llama.cpp's server and speaches were not installed (their units are in `infra/hf/`, unstarted).
- The store `/var/mnt/llm/models/hf` existed and was empty. The `hf` CLI was not installed, so the plan was refused, as it should be.
- `resolve` read the Hub's public API, with no token.

## What to look at

| File | What it shows |
| --- | --- |
| `status.txt` | `tools/dash hf`: the 19 models with capability, runtime, sets, size, fit, disk and served; the five runtimes (Ollama answering with 5 models, the two planned servers not); the store's free space; bytes per set; repos per state; and three `card-alone` notes. No `unknown-served` or `digest-drift` finding: what Ollama serves matches the catalog's `ollama_library:` and its digests. |
| `check.txt` | `tools/dash hf check`: the committed catalog is sound against every rule of its trust policy. |
| `plan-core.txt` | `tools/dash hf plan --set core`: 10 models, 35 files, 24.4 GB, the free space before and after against the floor, each `hf download` at its 40-hex commit, the preset step, then **REFUSED** because the CLI is not installed (exit 1). |
| `resolve.txt` | `tools/dash hf resolve`: all 19 pins exist on the Hub at their commits with the files and digests the catalog records (exit 0). |
| `env-and-verify.txt` | `tools/dash hf env ragio-ai` (the variables a process on the node sets, under the repo's own names), `env law-ai --from fleet` (the same for a container on the `fleet` network), and `tools/dash hf verify` (every model absent, exit 0: absent is not an error, a partial or a bad digest is). |

## Not verified here

- A pull, the servers starting, and a request answered by each: those are H1, a deploy step Amr approves.
- Any model's quality on the fleet's work: the ladder (ADR 0022) and each repo's own tests decide that.
