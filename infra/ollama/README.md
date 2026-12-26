# infra/ollama — the local-model server

> What serves the fleet's pinned local models on an enrolled on-premise node (constitution § 30): Ollama in a rootless Podman container on the node's GPU, loopback only, and the Modelfile behind each pinned model.

## What runs

| Piece | Where | Why |
| --- | --- | --- |
| [`ollama.container`](ollama.container) | `~/.config/containers/systemd/` on the node | Ollama by image digest, ROCm on the GPU (`/dev/kfd`, `/dev/dri`), published on `127.0.0.1:11434` only, on the `fleet` network as `ollama` |
| [`qwen3-8b-cc.Modelfile`](qwen3-8b-cc.Modelfile) | built into the node's model store | Qwen3 8B with a 32k context — the model `_data/fleet.yml` pins in `ai_models.local` |

Three settings came from measurement on the node (2026-11-29, RX 9070 XT, 16 GB):

- **`OLLAMA_NUM_PARALLEL=1`.** With 4 slots at a 32k context the KV cache took 9.8 GB, the model used 15 of 16 GB, and generation fell from 88 to 31 tokens/s. A harness is one stream.
- **Loopback plus the `fleet` network.** Rootless Podman's `host.docker.internal` cannot reach a host loopback port, so the console and devenv reach Ollama as `http://ollama:11434` (`.env` `FLEET_OLLAMA_URL`) while nothing listens on the LAN (§ 30.1).
- **`num_ctx 32768` in the Modelfile.** Claude Code's system prompt is about 12k tokens and Kilo Code's about 18k; the base model's 8k default cannot hold either.

Two more make it observable: the `com.bamr87.fleet.*` labels and `LogDriver=k8s-file`, so Filebeat ships its request log to Kibana beside the runs it served (a Quadlet's default journald log has no file for Filebeat to read). The cost a Claude Code session books against the local model is removed at the OTel collector (docs/OBSERVABILITY.md), since it is $0 metered (§ 30.4).

## Install or update on a node (a deploy step, § 10.5)

```bash
cp infra/ollama/ollama.container ~/.config/containers/systemd/
systemctl --user daemon-reload && systemctl --user restart ollama
podman exec ollama ollama pull qwen3:8b
podman exec ollama ollama pull nomic-embed-text          # the code index's embedder
podman exec ollama ollama pull kev:4b-q8_0               # the decision model behind jev.typed (`kev-4b`), no Modelfile
podman cp infra/ollama/qwen3-8b-cc.Modelfile ollama:/tmp/
podman exec ollama ollama create qwen3-8b-cc -f /tmp/qwen3-8b-cc.Modelfile
curl -s http://127.0.0.1:11434/api/tags                  # compare each digest with ai_models.local
```

## The eval runner's Python

The eval runner asks a local pin through the fleet-langchain kit's `local` tier for its single-call sets ([docs/EVALS.md](../../docs/EVALS.md#runners)). The kit needs `langchain-core` and `langchain-ollama`, which the hub's tools do not, so a node keeps them in a small virtualenv beside the model store and names it:

```bash
python3 -m venv /mnt/fast/llm/venvs/fleet-langchain
/mnt/fast/llm/venvs/fleet-langchain/bin/python -m pip install 'langchain-core>=1.0' 'langchain-ollama>=1.0'
export FLEET_LANGCHAIN_PYTHON=/mnt/fast/llm/venvs/fleet-langchain/bin/python
python3 tools/evals.py run t1-intake --model qwen3-8b-cc     # $0 metered
```

The kit itself is not installed there: the runner puts the tree's `templates/langchain` on `PYTHONPATH`, so what is measured is the kit in the checkout.

## Re-pinning a model

A pin is the served manifest digest and the weights blob (`_data/fleet.yml` `ai_models.local.<tag>`). JEV's local tier and its eval set check both before they run (`tools/jev/conflicts.py` `local_pin_problem`) and refuse a mismatch. Rebuilding or re-pulling a model can change its digest; when it does, update the pin and re-run its eval set (`python3 tools/evals.py run jev-tier1-local`) in the same pull request. That change is gated (§ 13.3).

## Related

- [docs/KILO.md](../../docs/KILO.md): Kilo Code's routing — the Opus orchestrator, the local worker, the Sonnet validator.
- [docs/JEV.md](../../docs/JEV.md): the local tier and its shadow.
- [docs/ONPREM-COMPUTE.md](../../docs/ONPREM-COMPUTE.md): the node plan this serves.
- [docs/HUGGINGFACE.md](../../docs/HUGGINGFACE.md) and [bamr87/model-plane](https://github.com/bamr87/model-plane) (`projects/model-plane`): the models from the Hugging Face Hub, served beside this one by llama.cpp's server and speaches; the plane's `catalog/models.yml` `ollama_library:` lists what this server holds, and `tools/dash hf` warns when it serves a model in neither list.
