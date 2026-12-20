# ADR 0033 — The Hugging Face model plane on the x870e node: one catalog of pinned open-weight models, one store, a runtime per kind of work, and every fleet repo wired to it

- **Status**: proposed
- **Date**: 2026-12-20
- **Deciders**: Amr (maintainer), who asked on 2026-12-20 to integrate the whole monorepo, fleet and harness with Hugging Face and the local models on the xe machine, so that a complete set of Hugging Face models and frameworks supports the repos and their AI integration
- **Related**: [docs/HUGGINGFACE.md](../HUGGINGFACE.md); [`_data/hf_models.yml`](../../_data/hf_models.yml); [infra/hf/](../../infra/hf/README.md); roadmap `FF-NEW:hf-fleet-alignment`; constitution § 13.3, § 13.4, § 30; ADR 0019, ADR 0022, ADR 0024, ADR 0027; bamr87/bamr87#1197 (the node's model storage), #1205 (the node's listeners)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

The x870e node runs Ollama on its RX 9070 XT with five models, two of them pinned in `_data/fleet.yml` `ai_models.local` (`qwen3-8b-cc`, `nomic-embed-text`) and three pulled by hand. Its 8 TB disk was laid out on 2026-11-28 for `models/{hf,gguf,torch}` with an empty `MANIFEST.md`, and those folders are still empty (bamr87/bamr87#1197). ADR 0022 plans a home-grown coding model that needs Hugging Face's training libraries and llama.cpp's server; ADR 0027 moves agent runs onto the node; neither says where the weights come from, how they are pinned, or what serves the models that are not chat models.

Meanwhile the fleet's repos each reach for models on their own. A survey of their dependency files and `.env.example` files on 2026-12-20 found:

- ragio-ai loads faster-whisper large-v3 in its own process, Qwen2-Audio through `transformers`, and `qwen2.5:14b` and `nomic-embed-text` from Ollama.
- law-ai ships its own Ollama container (Mistral 7B), Chroma, spaCy and vLLM. Its Ollama binds 127.0.0.1:11434, the port the node's Ollama holds, so its stack cannot start on the node.
- ocrmd reads every page with local OCR engines, then with Claude.
- fredgar-ai, gitorio, githubai, zer0-cms and bashos call hosted or OpenAI-shaped APIs, some with an Ollama fallback.
- bash-365.com buys images from hosted APIs.

No repo pins a model by commit, and nothing checks what was downloaded. Nothing in the fleet reranks retrieved passages, extracts entities without an LLM call, transcribes on the node, or forecasts a series.

The Hub has what these need in forms the card can serve, as of the same day: chat and vision models from 8B to a 35B mixture of experts with 3B active; 0.6B embedding and reranking models; Whisper in CTranslate2; Docling's document models; GLiNER2 for entities and PII; Chronos-2 for forecasting; and an Apache-2.0, ungated image model. The Hub also has thousands of re-uploads, some in pickle formats that run code when loaded and some fine-tuned to remove refusals.

## Decision

1. **The Hub is the fleet's source of open weights, through one catalog.** `_data/hf_models.yml` (`fleet-hf-models/v1`) names each model by its Hub repository, the commit it is pinned to, and every file with its size and digest (`sha256` for a Git LFS file, the Git blob id for a small one). It also gives the model's capability, the runtime that serves it, the sets it is pulled in, and the fleet repos that use it. A model is added, re-pinned or removed there, and nowhere else.
2. **The catalog is not the allowlist.** A model runs a harness step, a JEV tier, a typed decision or an embedding job only when it is pinned in `ai_models.local` and its eval set passes there (§ 30.3, § 13.4); the catalog is where such a pin comes from. A fleet repo's own product may load a catalog model under that repo's own tests.
3. **A trust policy decides what may be pulled.** Weights must be GGUF, safetensors, ONNX or CTranslate2, never a pickle format. The publisher must be a first-party lab, one of two quantizers (unsloth, ggml-org) or a packager whose model names its upstream. A fine-tune whose name says it strips refusals is refused. The licence must be permissive, or carry a recorded exception. The revision must be a commit, never a branch.
4. **One store, written once.** The store is the Hub's own cache layout under `/var/mnt/llm/models/hf` on the archive disk. Its one writer is `tools/dash hf pull --apply`: it runs `hf download` at the pinned commit, checks every file's digest, and appends a row to the node's `MANIFEST.md` for each file that checks. Every runtime mounts the store read-only and runs with `HF_HUB_OFFLINE=1`.
5. **A runtime per kind of work.**
   - **llama.cpp's server** in router mode serves every GGUF from the Hub (chat, vision, embeddings, reranking). Its preset is generated from the catalog.
   - **speaches** serves speech to text and text to speech on the CPU.
   - **An hf-lab image** (AMD's ROCm PyTorch with transformers, diffusers, PEFT and TRL) runs batch jobs and adapter training with no network.
   - **Small models** (Docling, GLiNER2, Chronos-2) load in the consumer's own process from the same store.
   - **Ollama** keeps the library models already pinned.

   Every server binds the node's loopback only, and containers on the `fleet` network reach each server by its own alias.

6. **Every AI-using fleet repo has a row.** The catalog's `repos:` says what the repo uses today, what it takes from the plane, the variables that wire it (`tools/dash hf env <repo>`), and a state: aligned, env, change, conflict or optional. Each change is that repo's own pull request, one submodule per pull request, tracked by `FF-NEW:hf-fleet-alignment`. law-ai's port conflict is the first.
7. **The Hugging Face libraries are adopted by role, and the rest are declined with a reason.**
   - **Adopted:** huggingface_hub, transformers, sentence-transformers, diffusers, PEFT, TRL, accelerate, bitsandbytes, datasets, evaluate, optimum, safetensors, docling, gliner2 and chronos-forecasting.
   - **A candidate:** transformers.js, for small models in a static site's own page.
   - **Not adopted:** TGI, TEI and vLLM, because llama.cpp's server already covers what one 16 GB card serves. smolagents, because the harness's agent kit is LangChain (ADR 0024).
8. **The card is shared deliberately.** The catalog gives each model's VRAM and fit (card, split, offload, cpu), and `tools/dash hf` notes each model that needs the card to itself. The lease that enforces this is ADR 0027's queue lease (decision 8), extended to cover hf-lab, not a second mechanism.
9. **Phases.**
   - **H0:** this pull request.
   - **H1:** the first deploy of the `core` set and the two servers, each measured.
   - **H2:** harness pins through `ai_models.local`, starting with the code index's embedder and a rerank stage.
   - **H3:** the repos.
   - **H4:** the lease.
   - **H5:** a console page and an MCP tool.

   Each deploy step is Amr's (§ 10.5), and each pin is a gated change (§ 13.3).

## Consequences

**Positive**

- What the node serves is reproducible: a commit and a digest per file, checked at download and re-checked by `tools/dash hf verify --deep` and `resolve`.
- Pickle weights and refusal-stripping fine-tunes never reach the node by accident.
- Retrieval gains a reranker, and every repo gains entities, PII, documents, speech and forecasts without a hosted call, on $0 metered compute (§ 30.4).
- ADR 0022's ladder and adapter training get their store, their base models and their image in one place, and ADR 0027's runner gets the servers it would call.
- A repo moves to the plane by setting the variables `tools/dash hf env` prints, or by one bounded change, each measured by its own tests.
- The law-ai port conflict is named, not discovered at the next `dash dev up`.

**Negative**

- One more file of pins to keep current. A newer upstream does not arrive by itself, and `resolve` only reports it.
- Two more services on the node (llama.cpp's server and speaches), each with an image to bump on purpose.
- The 16 GB card cannot hold every model at once, so a large model waits for the card, and until H4 a person frees it.
- Nothing here measures quality: every model is a candidate until a ladder rung or a repo's evals say otherwise.
- The images are pinned by digest but have not yet run on this card; H1 may replace the ROCm build of llama.cpp's server with the Vulkan one.

## Alternatives considered

- **Pull everything through Ollama (`ollama pull hf.co/<repo>:<quant>`).** Ollama takes no Hub commit, so the file pulled is whatever is current. It does not rerank, and the fleet has no measurement of its handling of vision projectors and sharded files from the Hub. It stays for the library models already pinned.
- **One Hugging Face inference server per kind (TGI for chat, TEI for embeddings).** Two more services aimed at datacenter GPUs, where llama.cpp's server already serves, embeds and reranks GGUF on this card with the adapters ADR 0022 needs.
- **vLLM.** Built for batching many streams on large cards; a harness is one stream on one 16 GB card. Re-checked if a model needs it.
- **Let each repo download its own models (the status quo).** Copies of the same weights per repo, nothing pinned, nothing checked, and port collisions like law-ai's.
- **Put the models in `ai_models` in `_data/fleet.yml`.** That block is the allowlist and the switch plan (ADR 0019). Adding product models and runtime wiring would blur what is allowed to run harness work. The catalog is the source a pin comes from, and the allowlist stays small.
- **A gateway (LiteLLM proxy) in front of every runtime.** One address for every repo, at the cost of one more service and one more place a model is named. Deferred: the runtimes' OpenAI-shaped APIs and `dash hf env` cover the repos' needs today, and H3 shows whether a gateway would earn its place.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
