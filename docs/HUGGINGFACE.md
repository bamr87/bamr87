# The Hugging Face model plane

> Every open-weight model the fleet uses, pulled from the Hugging Face Hub onto the x870e node ("xe"), pinned by commit and digest, served by one runtime per kind of work, and wired into each fleet repo that uses AI. One catalog, one store, one command.

|  |  |
| --- | --- |
| **Status** | H0 in this pull request (this page, the catalog, the profiles, `tools/dash hf`, the runtimes' files). H1 run on the node on 2026-12-20 with Amr's approval: the `core` set pulled and checked, llama.cpp's server and speaches installed and started by hand ([H1 on the node](#h1-on-the-node)). Every further step on the node waits for his yes (constitution § 10.5, § 30.1) |
| **Decision** | [ADR 0033](adr/0033-hugging-face-model-plane.md), proposed; Amr accepts it by merging |
| **Catalog** | [`_data/hf_models.yml`](../_data/hf_models.yml) (`fleet-hf-models/v1`): the supply side, what is trusted, pinned and served |
| **Profiles** | [`_data/hf_profiles.yml`](../_data/hf_profiles.yml) (`fleet-hf-profiles/v1`): the demand side, each repo's models by role and the benchmarks that choose them; scores in [`_data/hf_eval_runs.yml`](../_data/hf_eval_runs.yml) |
| **Runtimes** | [`infra/hf/`](../infra/hf/README.md) (llama.cpp's server, speaches, hf-lab) beside [`infra/ollama/`](../infra/ollama/README.md) |
| **Governed by** | Constitution § 30.3 (a local model runs harness work only when pinned in `ai_models.local` and green on its eval set), § 13.3, § 13.4, § 30.1, § 30.4, § 30.6; ADR 0019, ADR 0022, ADR 0024, ADR 0027 |
| **Roadmap** | `FF-NEW:hf-fleet-alignment`, one pull request per repo in each repo's own repository |

## The plane in one paragraph

The **catalog** names each model by its Hub repository, the commit it is pinned to, and every file's digest, under a **trust policy** (weights that cannot run code when loaded, trusted publishers, permissive licences). The **store** is the Hub's own cache layout on the node's 8 TB disk, written only by `tools/dash hf pull --apply`, which downloads at the pinned commit and checks every digest. Three **runtimes** read the store offline: llama.cpp's server for every GGUF (chat, vision, embeddings, reranking), speaches for speech on the CPU, and the hf-lab image for batch jobs and adapter training on the card; a repo's small models load **in process** from the same store. Ollama keeps serving the library models already pinned. Each **fleet repo** has a **profile**: the specializations it draws on, the model bound to each of its roles and the candidates to try next, the variables that wire it, and the benchmarks a switch is held to, run by the node's **eval stacks** (lm-evaluation-harness, MTEB, the hub's own evals, the repo's own harness). The catalog is not the allowlist: harness work still moves only through `ai_models.local` and an eval set (§ 30.3).

```text
 _data/hf_models.yml ── trust · models (repo@revision, files+digests) · runtimes · sets · frameworks
 _data/hf_profiles.yml ─ stacks · benchmarks · specializations (roles, candidates) · profiles (one per repo)
        │                                   │
        │ tools/dash hf pull --apply        │ tools/dash hf env|load|eval <repo>   tools/dash hf preset --write
        ▼                                   ▼
 x870e ─ /var/mnt/llm/models/hf/hub/models--<org>--<name>/snapshots/<revision>/   (read-only to every runtime)
        │
        ├─ llama-server  :11435  router mode, GGUF: chat · vision · embed · /v1/rerank   ── ROCm, the card
        ├─ speaches      :11436  /v1/audio/transcriptions · /v1/audio/speech            ── CPU
        ├─ hf-lab        batch   transformers · diffusers · PEFT · TRL, --network none  ── ROCm, the card alone
        ├─ in-process    a repo's own library (Docling, GLiNER2, Chronos) with HF_HOME  ── CPU
        └─ ollama        :11434  the library models pinned in ai_models.local (unchanged)
                 │
   loopback on the node · `fleet` network for the core (http://llama-server:8080) · `fleet-net` for projects (http://fleet-llama-server:8080)
```

## Operate — the short card

```bash
tools/dash hf                                  # each model in the store and served, each runtime, each repo, findings
tools/dash hf check                            # the catalog against its rules; exit 1 on any
tools/dash hf plan --set core                  # what a pull fetches, the free space it leaves, the exact commands
tools/dash hf pull --set core --apply          # A DEPLOY STEP: download at the pinned commits, every digest checked
tools/dash hf verify [--deep]                  # the store against the catalog (sizes; digests with --deep)
tools/dash hf resolve [--model <id>]           # the catalog against the Hub's API at each revision; a newer upstream noted
tools/dash hf env <repo> [--from fleet]        # the variables a repo sets: for a process on the node, or a container
tools/dash hf profile [<repo>] [--offline]     # every profile, or one repo's roles: model, candidates, on disk, served, scored
tools/dash hf specialization <name>            # a domain: its roles, candidates, benchmarks, the models considered and not taken
tools/dash hf load <repo> [--candidates]       # what serving a repo's models takes; --apply imports and warms them (a deploy step)
tools/dash hf eval <repo|spec> --role <role>   # the benchmark commands for a role; --run runs them on the node, --record keeps the scores
tools/dash hf preset --write                   # llama.cpp's router preset, regenerated from the catalog
tools/dash hf json                             # the document (fleet-hf-models/v1)
```

`status`, `check`, `plan`, `verify`, `env`, `preset`, `profile`, `specialization`, `json` and `load` and `eval` without their flags read files and ask the node's loopback servers (`--offline` skips that). `resolve` reads the Hub's public API. Only `pull --apply` downloads, and it refuses when the catalog breaks a rule, when the pull would leave less than `store.free_floor_gb` free, or when the `hf` CLI is not installed. `plan` and `pull` take `--profile <repo>` (with `--candidates`) to fetch exactly what one repo names. `load --apply` and `eval --run` change what the node holds and runs, so they are deploy steps too.

## The models

As pinned on 2026-12-20. `tools/dash hf` prints the live table, with what is on disk and served.

| Model | Capability | Runtime | Fit on 16 GB | Size | Sets | Why |
| --- | --- | --- | --- | --- | --- | --- |
| `qwen3.5-9b` | chat, vision, code | llama-server | card, 7.5 GB | 6.6 GB | core, ladder | The general local model, trainable on the card; the successor qwen3-8b-cc must be proven against |
| `granite-4.2-8b` | chat, extraction | llama-server | card, 8.5 GB | 5.3 GB | core | Schema extraction and tool calls on business documents; each build signed |
| `qwen3-embedding-0.6b` | embed | llama-server | card, 1 GB, resident | 0.6 GB | core | Multilingual, 32k inputs, code included: the candidate to replace nomic-embed-text in the code index |
| `qwen3-reranker-0.6b` | rerank | llama-server | card, 1 GB, resident | 0.6 GB | core | A second stage over any vector search; the fleet has none today |
| `faster-whisper-large-v3` | asr | speaches | CPU | 3.1 GB | core, speech | The model ragio-ai already names, served once |
| `granite-docling-v2-2b` | docs | in-process | card or CPU | 5.4 GB | core, docs | Page image to Markdown with tables and reading order |
| `docling-layout-heron` | docs | in-process | CPU | 0.2 GB | core, docs | Docling's layout model for born-digital PDFs |
| `gliner2-base` | ner | in-process | CPU | 0.8 GB | core | Entities, labels and fields chosen at call time, in milliseconds |
| `gliner2-pii` | pii | in-process | CPU | 1.2 GB | core | Personal data found for redaction before text leaves a machine |
| `chronos-2` | forecast | in-process | CPU | 0.5 GB | core | Zero-shot forecasts: sensors, filings' series, the fleet's own meters |
| `gpt-oss-20b` | chat, code | llama-server | card alone, 13.5 GB | 12.1 GB | ladder | Reasoning and tools where an OpenAI-shaped client already exists |
| `qwen3.8-27b` | code | llama-server | offload, 14.5 GB | 14.4 GB | ladder | The strongest model the card nearly holds (LOCAL-MODEL.md § 2) |
| `qwen4-35b-a3b` | chat, vision, code | llama-server | split, experts in memory | 32.9 GB | ladder | The newest open release (2026-12-03); its speed here is unmeasured |
| `qwen3-vl-8b` | vision, docs | llama-server | card, 7 GB | 6.2 GB | vision, docs | Scans, covers and screenshots; the Hub's pin of what Ollama serves by hand today |
| `qwen3-asr-1.7b` | asr | hf-lab | card, 5 GB | 4.7 GB | speech | A newer recogniser to measure against Whisper |
| `qwen2-audio-7b` | audio | hf-lab | 4-bit on load | 16.8 GB | speech | The audio model ragio-ai names |
| `kokoro-82m` | tts | speaches | CPU | 0.4 GB | speech | Speech out: narration, and a voice for bashOS |
| `flux2-klein-4b` | image | hf-lab | offload, 14 GB | 16.0 GB | create | Text to image under Apache-2.0, ungated |
| `granite-guardian-4.1-8b` | guard | llama-server | card, 6.5 GB | 5.1 GB | guard | Risk scoring of a prompt or a response, for a public assistant panel |
| `qwen3-embedding-4b` | embed | llama-server | card, 3.5 GB | 2.5 GB | retrieval | The larger Qwen embedder, to measure what the small one gives up |
| `granite-embedding-english-r2` | embed | in-process | CPU | 0.6 GB | retrieval | English, 768 wide, 8k inputs: the one candidate that fits a 768-wide index as it stands |
| `granite-embedding-reranker-english-r2` | rerank | in-process | CPU | 0.6 GB | retrieval | A cross-encoder from the same family, for a repo that reranks in process |
| `granite-ttm-r3` | forecast | in-process | CPU | 5.7 MB | forecast | IBM's tiny time-series model, to measure against Chronos-2 |

The `core` set is 24.4 GB and every model in it fits the card alone. All twenty-three are 136 GB; the archive disk has 7.9 TB free.

Five more models are served by Ollama from its own library, not the Hub, and are listed under `ollama_library:` with their digests: the two pinned in `ai_models.local` (`qwen3-8b-cc`, `nomic-embed-text`), `qwen3:8b` (the base of `qwen3-8b-cc`), and two pulled by hand (`qwen3-vl:8b-instruct`, `qwen2.5:14b`, which ragio-ai uses). `dash hf` warns about any model Ollama serves that is in neither list, and about one whose digest has moved.

### Choosing them

Each capability's choice came from the Hub's own listings on 2026-12-20 (downloads, release date, licence, gating), then from the node's limits: 16 GB of VRAM with no spill to shared memory, ROCm on RDNA 4, 16 CPU cores. A model is first-party or built by one of two quantizers (unsloth, ggml-org). Fine-tunes that strip refusals are refused by name, however many downloads they have. Every licence is permissive. The one exception is speaches' ONNX packaging of Kokoro, which states no licence of its own; the upstream it repackages is Apache-2.0, and the catalog records that.

None of these choices is a claim about quality on the fleet's work. The ladder (ADR 0022) and each repo's own evals decide that, one capability at a time.

## Profiles

The catalog says which models the plane can serve. The profiles say which of them each repo uses, for what, and how a choice between two of them is settled. [`_data/hf_profiles.yml`](../_data/hf_profiles.yml) holds four things, and `tools/fleetcore/hfprofiles.py` reads them without naming any model, benchmark or domain of its own (a test holds it to that):

| Part | Holds |
| --- | --- |
| `stacks` | The eval harnesses on the node: lm-evaluation-harness, MTEB (through `tools/eval_mteb.py`), the hub's `tools/evals.py`, and a repo's own harness. Each has a command template for each way of reaching a model (a server's OpenAI API, the weights in the store, or a pin in `ai_models.local`) and says how its scores are read |
| `benchmarks` | What a role is measured on: a stack, its tasks, the metric, and a default sample size so a first run takes minutes. A repo's own harness is a benchmark too, with its command and the report it writes |
| `specializations` | Ten domains (legal, finance, documents, speech, retrieval, code, privacy, forecasting, media, assistant). Each has roles (`reason`, `embed`, `rerank`, `ner`, …), the catalog's candidates for each role, the benchmarks that measure it, and the domain models considered and not taken, each with its reason |
| `profiles` | One per fleet repo: its specializations, and for each role the model it loads now (`model`), the runtime it reaches it through (`via`), the candidates to measure next, the variables that wire it, the benchmark a switch is held to (`gate`), and what blocks a switch (`blocked`) |

A model is named by its catalog id or its Ollama tag. A Hub GGUF that a repo reaches through Ollama, as law-ai does, is imported from the store as `fleet/<id>` by `dash hf load`: the same file, checked once, under a name Ollama serves.

### Selecting, loading and measuring a repo's models: law-ai

```bash
tools/dash hf profile law-ai                       # six roles: reason, embed, rerank, ner, pii, docs, with each model's state and scores
tools/dash hf pull --profile law-ai --candidates   # fetch every model the profile names (a deploy step with --apply)
tools/dash hf load law-ai --role reason --candidates --apply
                                                   # import granite-4.2-8b and qwen3.5-9b into Ollama as fleet/…, then warm each
tools/dash hf eval law-ai --role reason            # each candidate × each benchmark: law-ai-legalbench (its own), law-reasoning, instructions
tools/dash hf eval law-ai --role reason --model granite-4.2-8b --benchmark law-reasoning --run --record
tools/dash hf eval legal --role embed --benchmark legal-retrieval --run --record
                                                   # a specialization can be measured before any repo binds it
tools/dash hf env law-ai                           # OLLAMA_DEFAULT_MODEL, FALLBACK_MODEL, OLLAMA_EMBED_MODEL, OLLAMA_BASE_URL, filled
```

A run writes its output under `store.evals` (`/var/mnt/llm/evals/<benchmark>/<model>/<time>/`, with the command's log). `--record` appends one row to [`_data/hf_eval_runs.yml`](../_data/hf_eval_runs.yml): the date, the benchmark, the model and its pinned revision, the stack and its version, the sample size, the mean score and each task's score. `dash hf profile` shows each candidate's latest score beside the bound model's, so the switch a repo makes in its own pull request comes with its numbers. law-ai's gate is its own LegalBench harness, run in its checkout through `docker compose run`; the benchmarks from lm-eval and MTEB are the hub's second opinion, comparable across repos.

### Specializations and benchmarks

| Specialization | Roles | Benchmarks that run today | Considered and not taken |
| --- | --- | --- | --- |
| legal | reason, embed, rerank, ner, pii, docs | law-reasoning (five LegalBench tasks and MMLU-Pro law), instructions, legal-retrieval (five MTEB law sets) | legal-bert (a 2020 fill-mask encoder under cc-by-sa-4.0), InLegalBERT and LegalOne-8B (Indian and Chinese law, publishers outside the trusted list), Saul-7B (a 2024 Mistral-7B fine-tune that current general models outscore) |
| finance | extract, embed, ner, docs, forecast | business-reasoning (MMLU-Pro business, economics), math-reasoning (GSM8K), finance-retrieval (FiQA, FinanceBench, FinQA, HC3) | FinBERT (sentiment only, non-commercial licence), FinBERT-tone (sentiment only, no licence stated) |
| documents | docs, vision, extract | instructions | — |
| speech | asr, audio, tts | none yet: `transcription` (word error rate through speaches) is planned | — |
| retrieval | embed, rerank, answer | general-retrieval (SciFact, NFCorpus, ArguAna), legal- and finance-retrieval | — |
| code | local, code, embed, rerank | hub-harness and code-index (the hub's own sets, on a pin), code-retrieval (CodeSearchNet, CosQA, StackOverflowQA, APPS) | — |
| privacy | pii, guard | none yet: `redaction` and `risk` against labelled samples are planned | — |
| forecasting | forecast | none yet: `forecasting` (MASE, CRPS on the fleet's own meters) is planned | TimesFM 2.5 (Apache-2.0 and strong; Google is not yet a trusted publisher) |
| media | image, tts, vision | none yet | — |
| assistant | answer | instructions, math-reasoning | — |

Every planned benchmark names its stack, so the role it measures is visible before the stack exists. A stack that reaches a model three ways keeps one command template per way, so adding a benchmark is data, and adding a stack is one template and, at most, one reader.

### The repos

`state` says how far each repo is from using the plane. Each change is that repo's own pull request, one submodule per pull request, tracked by `FF-NEW:hf-fleet-alignment`. `tools/dash hf profile` prints this table live, with how many roles are bound.

| Repo | State | Uses today | Takes from the plane | First step |
| --- | --- | --- | --- | --- |
| bamr87 (the hub) | aligned | qwen3-8b-cc (JEV local tier, the assistant), nomic-embed-text (code index) | embedder and reranker, the ladder set, GLiNER2 PII, Chronos-2, the guardian | index-supplement on qwen3-embedding-0.6b, then a rerank stage; each pin through `ai_models.local` |
| law-ai | **conflict** | its own Ollama on 11434 (Mistral 7B, nomic) | granite-4.2-8b, embedder, reranker, GLiNER2, Docling | stop running a second Ollama on the node: both bind 127.0.0.1:11434 |
| ragio-ai | env | faster-whisper large-v3, qwen2.5:14b, nomic, Qwen2-Audio | Whisper from the store, qwen3.5-9b, embedder, reranker, Qwen3-ASR, Kokoro | `HF_HOME` and `OLLAMA_URL` from `dash hf env ragio-ai` |
| bashos | env | LangGraph with an Ollama provider | qwen3.5-9b, gpt-oss-20b, Whisper, Kokoro | point its Ollama provider at the node |
| ocrmd | change | Apple Vision, RapidOCR, Claude as the second reading | qwen3-vl-8b, Docling | a local vision provider, scored by `ocrmd ocr-bench --compare` |
| fredgar-ai | change | Claude for enrichment | granite-4.2-8b, GLiNER2, Docling, Chronos-2 | field extraction held to its golden fields |
| gitorio | change | Anthropic, OpenAI, Ollama clients | qwen3.5-9b, gpt-oss-20b | confirm its OpenAI client takes a base URL |
| githubai | change | LangChain on gpt-4o | gpt-oss-20b | confirm ai-seed passes a base URL |
| zer0-cms | change | litellm, Qdrant, spaCy | qwen3.5-9b, embedder, reranker, GLiNER2 | litellm `openai/` models with an `api_base` |
| bash-365.com | change | hosted image APIs | FLUX.2 klein 4B | a batch job in hf-lab that renders to files |
| it-journey, year-of-ai.github.io, lifehacker.dev, djangoerp, recon-engine, ryuoctl, email, 1984-bookstore, README, outbox | optional | — | see each profile | nothing asks for it yet |

The **law-ai conflict** is real today: its compose file starts its own Ollama on 127.0.0.1:11434, which the node's Ollama already holds, and on the Mac the native Ollama holds the same port. So law-ai's stack cannot start beside either. The port registry shows it too: the node's Ollama has no row in `_data/ports.yml` `nodes.x870e`, because law-ai's `unique: ollama: [11434]` claims the port and the gate would (rightly) refuse the second claim. Resolving it is law-ai's first alignment pull request.

## Runtimes

| Runtime | Kind | Loopback · `fleet` | API | Device |
| --- | --- | --- | --- | --- |
| `llama-server` | server, router mode | `:11435` · `http://llama-server:8080` | OpenAI (`/v1/chat/completions`, `/v1/embeddings`), `/v1/rerank` | the card (ROCm) |
| `speaches` | server | `:11436` · `http://speaches:8000` | OpenAI audio (`/v1/audio/transcriptions`, `/v1/audio/speech`) | CPU |
| `ollama` | server | `:11434` · `http://ollama:11434` | OpenAI and Ollama's own | the card (ROCm) |
| `in-process` | library | — | the repo's own (Docling, GLiNER2, Chronos) | CPU, or the card in hf-lab |
| `hf-lab` | batch image | none (`--network none`) | Python | the card, alone |

**Why llama.cpp's server for everything from the Hub.** Its router mode serves many models from one process, loading each on demand and unloading the least recently used (`--models-max 2`). It handles what Ollama does not for a GGUF taken straight from the Hub: vision projectors, sharded files, reranking, an adapter loaded at start, and new architectures first. ADR 0022 already chose it for the adapted coding model. Its preset ([`infra/hf/llama-models.ini`](../infra/hf/llama-models.ini)) is generated from the catalog, so the model a name serves is the pinned file at the pinned commit.

**Why speaches on the CPU.** The card is the scarce resource; sixteen cores transcribe large-v3 in int8 without it, and Kokoro is 82M parameters.

**Why hf-lab is a batch image, not a server.** Its jobs (diffusion, a 7B audio model in 4 bits, adapter training) each need the card alone for minutes to hours. It runs with no network, offline, with the store read-only, as § 30.6 (c) asks of a local executor.

**Containers on the node** reach the servers by name. The core's containers are on `fleet` and use `llama-server` and `speaches`; a project's containers are on `fleet-net` (ADR 0026) and use `fleet-llama-server` and `fleet-speaches`, as `tools/fleet-dev.sh` names the core's other services there. Each alias is declared on its own network (`Network=fleet-net:alias=…`), so neither name leaks onto the other network, which is how the `qdrant` collision in [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md) arose. `tools/dash hf env <repo> --from fleet` fills the core's names.

**Started by hand.** Neither unit has an `[Install]` section, as `infra/ollama/` has none: the node is also a gaming machine. Both skip the wait for `network-online.target`, which nothing on SteamOS starts. llama.cpp's server puts a model idle for ten minutes to sleep, as `OLLAMA_KEEP_ALIVE=10m` does.

## The trust policy

`trust:` in the catalog, enforced by `tools/dash hf check`, by the pull, and by `tools/test_fleetcore_hfmodels.py`:

- **Formats.** GGUF, safetensors, ONNX and CTranslate2 only. Pickle formats (`*.pt`, `*.pth`, `*.pkl`, `*.ckpt`, `pytorch_model*.bin`) run code when loaded, so a model that ships only those is not pulled; one with a safe twin (Kokoro's ONNX build) is pulled in that form.
- **Pins.** A 40-hex commit, never a branch. Each file has its digest: `sha256` for a file in Git LFS, `git` (the blob id) for a small file. The pull checks every one before it writes a MANIFEST row.
- **Publishers.** First-party labs, the two quantizers, and one packager whose model names its upstream. A repository whose name says it strips refusals is refused.
- **Licences.** apache-2.0, mit, bsd-3-clause, cdla-permissive-2.0. Anything else needs a `license_exception` that says why.
- **Tokens.** None: every model is public and ungated. A gated model would need `HF_TOKEN` (read scope) in the node's `.env`, never in the catalog.

## The card

One RX 9070 XT with 16 GB serves Ollama, llama.cpp's server and hf-lab, and Linux gives the card no fallback to shared memory. The first H1 run met this head-on: Ollama held `qwen3-8b-cc` and `qwen2.5:14b` (13.4 GiB) for another session, so llama.cpp's server could load the reranker but not the embedder or a chat model (`unable to allocate ROCm0 buffer`). Each server sees only its own models. The catalog's `gpu.headroom_gb` keeps 1.5 GB free, so 14.5 GB is the budget. The embedder and the reranker are loaded when the server starts and hold about 2 GB, and like every model there they sleep after ten idle minutes and wake on the next request; `dash hf` notes each model that needs the card without them (`card-alone`: today gpt-oss-20b, qwen3.8-27b and qwen4-35b-a3b). Ollama unloads after ten idle minutes.

Until H4, sharing the card is a step a person takes before a large job ([infra/hf/README.md](../infra/hf/README.md#the-card)). H4 makes it the lease ADR 0027 decision 8 already gives the node's queue: one holder of the card at a time, ordered by lane.

## The document

`status_doc()` returns `fleet-hf-models/v1`; `hfprofiles.profile_doc()` returns one repo's roles, each model's state and its latest scores (`dash hf profile <repo> --json`). Adding a field is free; renaming one changes the marker.

| Key | Holds |
| --- | --- |
| `store` | `hf_home`, whether it exists, free bytes, the floor |
| `gpu` | VRAM, the budget after headroom, what the resident models hold |
| `runtimes` | each runtime's status, kind, whether it answered, and what it serves |
| `models` | each model: capability, repo, revision, runtime, sets, status, bytes, `disk` (present, partial, absent), `served`, fit, VRAM, consumers, its `ai_models.local` pin if any |
| `repos` | each profile: state, specializations, roles, how many are bound, its next step (`hfprofiles.summary`) |
| `findings` | `catalog` (a broken rule), `partial`, `card-alone`, `unknown-served`, `digest-drift` |
| `summary` | counts, bytes in all and on disk, bytes per set, repos per state, errors |

## Guardrails

- **Not the allowlist (§ 30.3).** A catalog model runs harness work only once it is pinned in `_data/fleet.yml` `ai_models.local` and its eval set passes there. The catalog's `harness:` field names that pin when it exists. A fleet repo's own product loading a model is that repo's business, held to its own tests.
- **Deploys are Amr's (§ 10.5, § 30.1).** `pull --apply`, copying a Quadlet, starting a unit, building hf-lab, `load --apply` and `eval --run` each change the node. H1's steps ran with his approval on 2026-12-20; this pull request runs none of them.
- **A score is not a switch.** A recorded run is evidence for a repo's own pull request, held to its gate; it changes nothing a repo loads.
- **Loopback only.** Every server publishes on 127.0.0.1; nothing listens on the LAN.
- **Offline at serve time.** Every runtime runs with `HF_HUB_OFFLINE=1` and the store read-only; hf-lab has no network at all.
- **Honest cost (§ 30.4).** A run on the plane is $0 metered, with energy measured beside it by the xe meter; never summed with an API figure, never called free.

## Phases

| Phase | What | Who |
| --- | --- | --- |
| **H0** | This pull request: ADR 0033, the catalog, `tools/dash hf`, the runtimes' files, the port rows, this page | merged by Amr |
| **H1** | The first deploy: the `hf` CLI, `pull --set core --apply`, `verify --deep`, llama.cpp's server and speaches started, the `fleet-net` aliases; then each image measured (ROCm against Vulkan for the server) | run 2026-12-20 with Amr's approval; the measurements wait for a free card |
| **H1.5** | Profiles: each repo's roles, ten specializations, the eval stacks and benchmarks, `load` and `eval`, the first recorded runs | this pull request |
| **H2** | Harness pins: index-supplement on `qwen3-embedding-0.6b` and a rerank stage for the code index; the ladder set pulled for ADR 0022 P2; each new pin in `ai_models.local` with its recorded run | gated changes (§ 13.3) |
| **H3** | The repos: law-ai's conflict first, then the `env` repos, then the `change` repos, one pull request each in its own repository | `FF-NEW:hf-fleet-alignment` |
| **H4** | The card's lease, built into ADR 0027's queue, and hf-lab jobs run through it | with LOCAL-MODEL.md P1 |
| **H5** | A model-plane page on the console and an MCP tool, from `status_doc()` | console work |

## H1 on the node

Run on 2026-12-20 with Amr's approval: the `hf` CLI in `/mnt/fast/llm/venvs/hf`; `pull --set core --apply` (35 files, every digest checked, 35 MANIFEST rows; `verify --deep` re-hashed the 11 models in the store in 111 s); both images pulled by digest (llama.cpp's ROCm server 23.6 GB, speaches 2.13 GB); the preset and both units installed and started by hand. The transcripts are in [`test/evidence/hf-model-plane/`](../test/evidence/hf-model-plane/README.md).

| Model | Through | Measured |
| --- | --- | --- |
| `qwen3-embedding-0.6b` | llama-server, card | 64 clauses embedded in under a second, 1024 wide |
| `qwen3-reranker-0.6b` | llama-server, card | "capital of France": Paris 0.999, a bear 0.000 |
| `granite-4.2-8b` | llama-server, card | 88 tokens a second generated, about 650 read; about 8.5 GB with a q8_0 cache at 32k tokens |
| `qwen3.5-9b` | llama-server, card | 97 tokens a second generated; 7.6 GB at 32k tokens, its hybrid attention keeping the cache small |
| `faster-whisper-large-v3` | speaches, CPU, int8 | a 3.9 s sentence transcribed word for word: 22 s with the load, 4 s warm |
| `granite-embedding-english-r2` | in process, CPU | `legal-retrieval` nDCG@10 0.598 in 305 s, the first recorded run |

A model's first load reads it from the archive disk: 86 s for qwen3.5-9b's 6.6 GB, and two to seven seconds once the file is in the page cache. Generation speed is the ROCm build's; the Vulkan build is still to measure.

What the deploy changed in the plane, each now held by the catalog, the pull or a test:

- **speaches reads the model card**, so `needs_card: true` makes `check` require `README.md` among the pinned files.
- **A name alone resolves `refs/main`**, which `hf download --revision` never writes, so offline speaches found nothing. The pull now points `refs/main` at the pin, and `verify` reports a ref that names anything else.
- **Thinking models think by default.** qwen3.5-9b spent 600 tokens before a yes-or-no answer, and lm-eval reads only the answer. Its preset turns thinking off (`reasoning = off`); a client turns it on per request.
- **A full-attention model's cache is the larger half.** granite-4.2-8b's f16 cache at 32k tokens is 5 GiB, which did not fit beside Ollama's model; a q8_0 cache halves it.
- **`--models-max 2` counts models, not memory.** A chat model loaded beside the embedder and the reranker evicts the less recently used of the two, which wakes on its next request. Ollama's own model is outside that count; when it holds 13 GiB, nothing larger than the small models loads (`unable to allocate ROCm0 buffer`). The measurements waited for Ollama's ten-minute expiry, rather than evicting a model another session was using.
- **A served model is one the server could load.** The router lists every preset entry whether its file is there or not, so `dash hf` counts a model as served only when it is listed and on disk, and marks the one on the card `loaded`.

Still to do: llama.cpp's ROCm build against its Vulkan build; Ollama joining `fleet-net` as `fleet-ollama` (a restart of Ollama, so on a quiet card); and the reasoning runs for law-ai's candidates, each holding the card for the length of a benchmark.

## Decisions that are Amr's

1. Merging ADR 0033, which accepts the plane and its trust policy.
2. Each deploy step of H1, in order, with its check.
3. Each harness pin of H2: moving the code index off `nomic-embed-text` changes what Kilo Code and `dash index` return.
4. Whether law-ai stops shipping its own Ollama, or keeps it for machines without one and only skips it on the node.
5. Whether a gated model (for instance Meta's Llama Guard, or pyannote's diarization for ragio-ai) is worth a Hub token on the node.

## Files

| File | Role |
| --- | --- |
| `_data/hf_models.yml` | The catalog: trust, store, GPU, runtimes, capabilities, sets, models, the Ollama library, frameworks |
| `_data/hf_profiles.yml` | The profiles: stacks, benchmarks, specializations, one profile per repo |
| `_data/hf_eval_runs.yml` | The recorded runs, appended only by `dash hf eval --run --record` |
| `tools/fleetcore/hfmodels.py` | The reader, the rules, the document, the plan and the pull, verify, resolve, env and the preset; `tools/dash hf` |
| `tools/fleetcore/hfprofiles.py` | The profiles' reader and rules, a repo's roles and variables, the load plan and the Ollama import, the eval plan, its readers and the record |
| `tools/eval_mteb.py` | The `mteb` stack's runner: one embedder, through a server or from the store, on MTEB tasks |
| `tools/test_fleetcore_hfmodels.py`, `tools/test_fleetcore_hfprofiles.py` | Offline tests from a made-up catalog and made-up profiles, and the committed files held sound |
| `infra/hf/` | The Quadlets for llama.cpp's server and speaches, the generated preset, the hf-lab image |
| `_data/ports.yml` `nodes.x870e` | Ports 11435 and 11436, active since H1 |
| [ADR 0033](adr/0033-hugging-face-model-plane.md) | The decision and the alternatives |

## Related

- [AI-MODELS.md](AI-MODELS.md): the allowlist, the classes and the switch plan a harness pin goes through.
- [LOCAL-MODEL.md](LOCAL-MODEL.md): the home-grown coding model the ladder set and hf-lab serve.
- [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md): the node.
- [KILO.md](KILO.md): the code index the embedder and reranker would serve.
- [infra/ollama/](../infra/ollama/README.md): the Ollama library's pinned models.
