# The Hugging Face model plane

> Every open-weight model the fleet uses, pulled from the Hugging Face Hub onto the x870e node ("xe"), pinned by commit and digest, served by one runtime per kind of work, and wired into each fleet repo that uses AI. One catalog, one store, one command.

|  |  |
| --- | --- |
| **Status** | H0 (this page, the catalog, `tools/dash hf`, the runtimes' files). Nothing is downloaded, started or switched on the node until Amr approves each deploy step (constitution § 10.5, § 30.1) |
| **Decision** | [ADR 0033](adr/0033-hugging-face-model-plane.md), proposed; Amr accepts it by merging |
| **Catalog** | [`_data/hf_models.yml`](../_data/hf_models.yml) (`fleet-hf-models/v1`) |
| **Runtimes** | [`infra/hf/`](../infra/hf/README.md) (llama.cpp's server, speaches, hf-lab) beside [`infra/ollama/`](../infra/ollama/README.md) |
| **Governed by** | Constitution § 30.3 (a local model runs harness work only when pinned in `ai_models.local` and green on its eval set), § 13.3, § 13.4, § 30.1, § 30.4, § 30.6; ADR 0019, ADR 0022, ADR 0024, ADR 0027 |
| **Roadmap** | `FF-NEW:hf-fleet-alignment`, one pull request per repo in each repo's own repository |

## The plane in one paragraph

The **catalog** names each model by its Hub repository, the commit it is pinned to, and every file's digest, under a **trust policy** (weights that cannot run code when loaded, trusted publishers, permissive licences). The **store** is the Hub's own cache layout on the node's 8 TB disk, written only by `tools/dash hf pull --apply`, which downloads at the pinned commit and checks every digest. Three **runtimes** read the store offline: llama.cpp's server for every GGUF (chat, vision, embeddings, reranking), speaches for speech on the CPU, and the hf-lab image for batch jobs and adapter training on the card; a repo's small models load **in process** from the same store. Ollama keeps serving the library models already pinned. Each **fleet repo** has a row that says what it uses today, what it takes from the plane, and the variables that wire it. The catalog is not the allowlist: harness work still moves only through `ai_models.local` and an eval set (§ 30.3).

```text
 _data/hf_models.yml ── trust · models (repo@revision, files+digests) · runtimes · sets · repos · frameworks
        │                                   │
        │ tools/dash hf pull --apply        │ tools/dash hf env <repo>   tools/dash hf preset --write
        ▼                                   ▼
 x870e ─ /var/mnt/llm/models/hf/hub/models--<org>--<name>/snapshots/<revision>/   (read-only to every runtime)
        │
        ├─ llama-server  :11435  router mode, GGUF: chat · vision · embed · /v1/rerank   ── ROCm, the card
        ├─ speaches      :11436  /v1/audio/transcriptions · /v1/audio/speech            ── CPU
        ├─ hf-lab        batch   transformers · diffusers · PEFT · TRL, --network none  ── ROCm, the card alone
        ├─ in-process    a repo's own library (Docling, GLiNER2, Chronos) with HF_HOME  ── CPU
        └─ ollama        :11434  the library models pinned in ai_models.local (unchanged)
                 │
   loopback on the node · `fleet` network for containers (http://llama-server:8080, http://speaches:8000)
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
tools/dash hf preset --write                   # llama.cpp's router preset, regenerated from the catalog
tools/dash hf json                             # the document (fleet-hf-models/v1)
```

`status`, `check`, `plan`, `verify`, `env`, `preset` and `json` read files and ask the node's loopback servers (`--offline` skips that). `resolve` reads the Hub's public API. Only `pull --apply` downloads, and it refuses when the catalog breaks a rule, when the pull would leave less than `store.free_floor_gb` free, or when the `hf` CLI is not installed.

## The models

As pinned on 2026-12-20. `tools/dash hf` prints the live table, with what is on disk and served.

| Model | Capability | Runtime | Fit on 16 GB | Size | Sets | Why |
| --- | --- | --- | --- | --- | --- | --- |
| `qwen3.5-9b` | chat, vision, code | llama-server | card, 7.5 GB | 6.6 GB | core, ladder | The general local model, trainable on the card; the successor qwen3-8b-cc must be proven against |
| `granite-4.2-8b` | chat, extraction | llama-server | card, 7 GB | 5.3 GB | core | Schema extraction and tool calls on business documents; each build signed |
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

The `core` set is 24.4 GB and every model in it fits the card alone. All nineteen are 133 GB; the archive disk has 7.9 TB free.

Five more models are served by Ollama from its own library, not the Hub, and are listed under `ollama_library:` with their digests: the two pinned in `ai_models.local` (`qwen3-8b-cc`, `nomic-embed-text`), `qwen3:8b` (the base of `qwen3-8b-cc`), and two pulled by hand (`qwen3-vl:8b-instruct`, `qwen2.5:14b`, which ragio-ai uses). `dash hf` warns about any model Ollama serves that is in neither list, and about one whose digest has moved.

### Choosing them

Each capability's choice came from the Hub's own listings on 2026-12-20 (downloads, release date, licence, gating), then from the node's limits: 16 GB of VRAM with no spill to shared memory, ROCm on RDNA 4, 16 CPU cores. A model is first-party or built by one of two quantizers (unsloth, ggml-org). Fine-tunes that strip refusals are refused by name, however many downloads they have. Every licence is permissive. The one exception is speaches' ONNX packaging of Kokoro, which states no licence of its own; the upstream it repackages is Apache-2.0, and the catalog records that.

None of these choices is a claim about quality on the fleet's work. The ladder (ADR 0022) and each repo's own evals decide that, one capability at a time.

## The fleet's repos and the plane

`state` says how far each repo is from using the plane. Each change is that repo's own pull request, one submodule per pull request, tracked by `FF-NEW:hf-fleet-alignment`.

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
| it-journey, year-of-ai.github.io, lifehacker.dev, djangoerp, recon-engine, ryuoctl, email, 1984-bookstore, README, outbox | optional | — | see the catalog's `repos:` | nothing asks for it yet |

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

**Containers on the node** reach the servers on the `fleet` network. A project's containers join `fleet-net`, not `fleet` (ADR 0026); joining both brings the `qdrant` alias collision recorded in [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md). Giving the plane's servers `fleet-`prefixed aliases on `fleet-net` is a step of H1, verified on the node before any repo depends on it.

## The trust policy

`trust:` in the catalog, enforced by `tools/dash hf check`, by the pull, and by `tools/test_fleetcore_hfmodels.py`:

- **Formats.** GGUF, safetensors, ONNX and CTranslate2 only. Pickle formats (`*.pt`, `*.pth`, `*.pkl`, `*.ckpt`, `pytorch_model*.bin`) run code when loaded, so a model that ships only those is not pulled; one with a safe twin (Kokoro's ONNX build) is pulled in that form.
- **Pins.** A 40-hex commit, never a branch. Each file has its digest: `sha256` for a file in Git LFS, `git` (the blob id) for a small file. The pull checks every one before it writes a MANIFEST row.
- **Publishers.** First-party labs, the two quantizers, and one packager whose model names its upstream. A repository whose name says it strips refusals is refused.
- **Licences.** apache-2.0, mit, bsd-3-clause, cdla-permissive-2.0. Anything else needs a `license_exception` that says why.
- **Tokens.** None: every model is public and ungated. A gated model would need `HF_TOKEN` (read scope) in the node's `.env`, never in the catalog.

## The card

One RX 9070 XT with 16 GB serves Ollama, llama.cpp's server and hf-lab, and Linux gives the card no fallback to shared memory. The catalog's `gpu.headroom_gb` keeps 1.5 GB free, so 14.5 GB is the budget. The embedder and the reranker are loaded at start and hold about 2 GB; `dash hf` notes each model that needs the card without them (`card-alone`: today gpt-oss-20b, qwen3.8-27b and qwen4-35b-a3b). Ollama unloads after ten idle minutes.

Until H4, sharing the card is a step a person takes before a large job ([infra/hf/README.md](../infra/hf/README.md#the-card)). H4 makes it the lease ADR 0027 decision 8 already gives the node's queue: one holder of the card at a time, ordered by lane.

## The document

`status_doc()` returns `fleet-hf-models/v1`. Adding a field is free; renaming one changes the marker.

| Key | Holds |
| --- | --- |
| `store` | `hf_home`, whether it exists, free bytes, the floor |
| `gpu` | VRAM, the budget after headroom, what the resident models hold |
| `runtimes` | each runtime's status, kind, whether it answered, and what it serves |
| `models` | each model: capability, repo, revision, runtime, sets, status, bytes, `disk` (present, partial, absent), `served`, fit, VRAM, consumers, its `ai_models.local` pin if any |
| `repos` | each repo: state, what it takes, its next step |
| `findings` | `catalog` (a broken rule), `partial`, `card-alone`, `unknown-served`, `digest-drift` |
| `summary` | counts, bytes in all and on disk, bytes per set, repos per state, errors |

## Guardrails

- **Not the allowlist (§ 30.3).** A catalog model runs harness work only once it is pinned in `_data/fleet.yml` `ai_models.local` and its eval set passes there. The catalog's `harness:` field names that pin when it exists. A fleet repo's own product loading a model is that repo's business, held to its own tests.
- **Deploys are Amr's (§ 10.5, § 30.1).** `pull --apply`, copying a Quadlet, starting a unit and building hf-lab each change the node. This pull request does none of them.
- **Loopback only.** Every server publishes on 127.0.0.1; nothing listens on the LAN.
- **Offline at serve time.** Every runtime runs with `HF_HUB_OFFLINE=1` and the store read-only; hf-lab has no network at all.
- **Honest cost (§ 30.4).** A run on the plane is $0 metered, with energy measured beside it by the xe meter; never summed with an API figure, never called free.

## Phases

| Phase | What | Who |
| --- | --- | --- |
| **H0** | This pull request: ADR 0033, the catalog, `tools/dash hf`, the runtimes' files, the port rows, this page | merged by Amr |
| **H1** | The first deploy: the `hf` CLI, `pull --set core --apply`, `verify --deep`, llama.cpp's server and speaches started, each image measured (ROCm against Vulkan for the server), the `fleet-net` aliases | a deploy Amr approves |
| **H2** | Harness pins: index-supplement on `qwen3-embedding-0.6b` and a rerank stage for the code index; the ladder set pulled for ADR 0022 P2; each new pin in `ai_models.local` with its recorded run | gated changes (§ 13.3) |
| **H3** | The repos: law-ai's conflict first, then the `env` repos, then the `change` repos, one pull request each in its own repository | `FF-NEW:hf-fleet-alignment` |
| **H4** | The card's lease, built into ADR 0027's queue, and hf-lab jobs run through it | with LOCAL-MODEL.md P1 |
| **H5** | A model-plane page on the console and an MCP tool, from `status_doc()` | console work |

## Decisions that are Amr's

1. Merging ADR 0033, which accepts the plane and its trust policy.
2. Each deploy step of H1, in order, with its check.
3. Each harness pin of H2: moving the code index off `nomic-embed-text` changes what Kilo Code and `dash index` return.
4. Whether law-ai stops shipping its own Ollama, or keeps it for machines without one and only skips it on the node.
5. Whether a gated model (for instance Meta's Llama Guard, or pyannote's diarization for ragio-ai) is worth a Hub token on the node.

## Files

| File | Role |
| --- | --- |
| `_data/hf_models.yml` | The catalog: trust, store, GPU, runtimes, capabilities, sets, models, the Ollama library, repos, frameworks |
| `tools/fleetcore/hfmodels.py` | The reader, the rules, the document, the plan and the pull, verify, resolve, env and the preset; `tools/dash hf` |
| `tools/test_fleetcore_hfmodels.py` | Offline tests from a made-up catalog, and the committed catalog held sound |
| `infra/hf/` | The Quadlets for llama.cpp's server and speaches, the generated preset, the hf-lab image |
| `_data/ports.yml` `nodes.x870e` | Ports 11435 and 11436 reserved (`status: planned`) |
| [ADR 0033](adr/0033-hugging-face-model-plane.md) | The decision and the alternatives |

## Related

- [AI-MODELS.md](AI-MODELS.md): the allowlist, the classes and the switch plan a harness pin goes through.
- [LOCAL-MODEL.md](LOCAL-MODEL.md): the home-grown coding model the ladder set and hf-lab serve.
- [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md): the node.
- [KILO.md](KILO.md): the code index the embedder and reranker would serve.
- [infra/ollama/](../infra/ollama/README.md): the Ollama library's pinned models.
