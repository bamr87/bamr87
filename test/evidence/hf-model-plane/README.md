# The Hugging Face model plane — evidence

> **Feature:** `HUB-NEW:hf-model-plane` (`docs/features/features.d/hf-model-plane.yml`; serves `FR-NEW:hf-model-plane` and `FR-NEW:hf-model-profiles`) · **Decision:** ADR 0033 · **Result:** PASS, by hand, on 2026-12-20, on the x870e node itself, in three rounds: H0 (read-only, before anything was on the node), H1 (the deploy Amr approved: the `core` set pulled, both servers started), and the profiles (a repo's model set selected, planned, loaded and measured).

What a person can do after this change: in a terminal on the node, see every open-weight model the fleet pins, whether it is in the store and served, which runtime serves it, and what each fleet repo takes from it; see exactly what a pull would fetch and run before anything is fetched; check the catalog against the Hugging Face Hub; and print the variables that wire one repo to the plane.

## How it was run

- The branch `feat/hf-model-plane`, from a worktree on the node (hostname `steamdeck`, the x870e), with the host's `python3` and PyYAML.
- The node's Ollama was live on `127.0.0.1:11434` and serving its five models; llama.cpp's server and speaches were not installed (their units are in `infra/hf/`, unstarted).
- The store `/var/mnt/llm/models/hf` existed and was empty. The `hf` CLI was not installed, so the plan was refused, as it should be. (H0's transcripts below; H1's and the profiles' follow.)
- `resolve` read the Hub's public API, with no token.

## What to look at

| File | What it shows |
| --- | --- |
| `status.txt` | `tools/dash hf`: the 19 models with capability, runtime, sets, size, fit, disk and served; the five runtimes (Ollama answering with 5 models, the two planned servers not); the store's free space; bytes per set; repos per state; and three `card-alone` notes. No `unknown-served` or `digest-drift` finding: what Ollama serves matches the catalog's `ollama_library:` and its digests. |
| `check.txt` | `tools/dash hf check`: the committed catalog is sound against every rule of its trust policy. |
| `plan-core.txt` | `tools/dash hf plan --set core`: 10 models, 35 files, 24.4 GB, the free space before and after against the floor, each `hf download` at its 40-hex commit, the preset step, then **REFUSED** because the CLI is not installed (exit 1). |
| `resolve.txt` | `tools/dash hf resolve`: all 19 pins exist on the Hub at their commits with the files and digests the catalog records (exit 0). |
| `env-and-verify.txt` | `tools/dash hf env ragio-ai` (the variables a process on the node sets, under the repo's own names), `env law-ai --from fleet` (the same for a container on the `fleet` network), and `tools/dash hf verify` (every model absent, exit 0: absent is not an error, a partial or a bad digest is). |

The files above are H0's, kept as they were: they show the plane before anything was on the node.

## H1 — the deploy (2026-12-20, approved by Amr)

What was done on the node, in order: the `hf` CLI in `/mnt/fast/llm/venvs/hf`; `tools/dash hf pull --set core --apply` (35 files, every digest checked, 35 MANIFEST rows); both images pulled by digest (llama.cpp's ROCm server 23.6 GB, speaches 2.13 GB); the generated preset and both Quadlets copied into place; `systemctl --user start llama-server speaches`.

| File | What it shows |
| --- | --- |
| `h1-status.txt` | `tools/dash hf` after the deploy: 11 of 23 models in the store (24.7 GB), all three servers answering. A model counts as served only when its server lists it _and_, for a server that reads the store, its files are there; `loaded` marks what is on the card now. |
| `h1-verify-deep.txt` | `tools/dash hf verify --deep`: every file of every model in the store hashed again against the catalog. |
| `h1-smoke.txt` | A request answered by each server: llama.cpp's `/v1/rerank`, `/v1/embeddings` and a chat completion with their timings, speaches transcribing a spoken sentence, and both servers reached by their `fleet-net` names from a container on that network only. |

Found and fixed on the way, each now held by the catalog, the pull or a test:

- **speaches reads the model card.** It refused faster-whisper until the snapshot held `README.md`. The runtime now says `needs_card: true`, and `dash hf check` requires the file among the pinned ones.
- **`refs/main` was missing.** speaches asks for a repo by name, which resolves `refs/main` in the cache; `hf download --revision <commit>` writes none, so offline it found nothing ("Cannot find an appropriate cached snapshot folder"). The pull now points `refs/main` at the pin, and `verify` reports a ref that names anything else.
- **CTranslate2's default compute type** kept large-v3 in float16 on a CPU; `WHISPER__COMPUTE_TYPE=int8` cut a warm transcription from 10 s to 4 s with the same text.
- **The card is shared.** Ollama held 13.4 GiB for another session, so llama.cpp's server loaded the reranker but not the embedder or a chat model (`unable to allocate ROCm0 buffer`). Nothing was evicted; the measurements waited for Ollama's ten-minute expiry.
- **Waiting for a network that never comes.** Both units now set `DefaultDependencies=false` and have no `[Install]`, as Ollama's unit: SteamOS never starts `network-online.target`, and the node is also a gaming machine.

## Profiles — a model set for a repo (2026-12-20)

| File | What it shows |
| --- | --- |
| `profiles.txt` | `tools/dash hf profile`: the twenty profiles with state, specializations, roles and how many are bound, then the ten specializations with the profiles that draw on each. |
| `profile-law-ai.txt` | `tools/dash hf profile law-ai`: six roles, each with the model it loads now (`*`), its candidates, whether each is on disk and served, and a column per benchmark with the latest recorded score (granite-embedding-english-r2 on legal-retrieval: 0.598); then `specialization legal`: its roles, candidates, benchmarks and the four domain models considered and not taken, with why. |
| `load-and-eval-plan.txt` | `tools/dash hf load law-ai --candidates` (each model's step: warm, import into Ollama as `fleet/<id>`, pull, or ready in process, and the card's budget) and `tools/dash hf eval law-ai --role reason` (nine runs: three models × law-ai's own LegalBench, law-reasoning and instructions, each the exact command, with a file-safe report name). Both dry runs. |
| `eval-legal-retrieval.txt` | `tools/dash hf eval law-ai --role embed --model granite-embedding-english-r2 --benchmark legal-retrieval --run --record`: MTEB on the CPU from the pinned snapshot, five tasks in 305 s, nDCG@10 0.598 (ConsumerContractsQA 0.746, CorporateLobbying 0.936, LegalSummarization 0.623, BarExamQA 0.408, AILAStatutes 0.279), and the row it appended to `_data/hf_eval_runs.yml`. |
| `env-networks.txt` | `tools/dash hf env law-ai` (its four variables, filled), `env zer0-cms --from fleet-net` (the `fleet-` names a project's container uses), and `env law-ai --from fleet-net` refused with the reason (Ollama is not on `fleet-net` yet), exit 2, instead of an empty URL. |

## The cutover (2026-12-21)

The plane moved to its own repository, bamr87/model-plane, checked out as `projects/model-plane`; `tools/dash hf` now runs its `bin/model-plane` with the hub as `FLEET_HOME`. Before this round the node logged in as the Hugging Face account `bamr87` (Amr ran the login, which reads the token from the node's `.env`), and `account collections --apply` created ten private collections on the account; each one is refused to an anonymous reader, and a second run kept all ten unchanged.

| File | What it shows |
| --- | --- |
| `cutover.txt` | Through the hub's `tools/dash hf`, from the submodule: `check` and `account check` sound (exit 0); the ten collections the account holds, each private, with its count of models; `profile law-ai --offline`; the status (the same 23 models, runtimes and repo states as before the move); and, beside an empty `projects/model-plane`, `tools/dash hf status` refused with the command that checks the submodule out (exit 1). |

The files above the cutover name the hub paths of their day (`_data/hf_models.yml`, `infra/hf/`); the plane keeps them as `catalog/models.yml` and `infra/`.

## Not verified here

- `load --apply` and the reasoning runs (`eval --role reason --run`): each imports into Ollama or holds the card for a long run while another session uses it, so they wait for Amr's yes and a quiet card.
- law-ai's own LegalBench through the plane: law-ai's stack cannot start beside the node's Ollama until its port conflict is resolved, which is law-ai's own pull request.
- Any model's quality on a repo's own work: a score here ranks candidates; the repo's gate decides a switch.
