# config/ollama

| File | What it is |
| --- | --- |
| `ollama.container` | A reference copy of the Podman Quadlet that runs the model server on this machine. The live file is `~/.config/containers/systemd/ollama.container`, owned by the hub repository; change it there |
| `qwen3-8b-cc.Modelfile` | The pinned model: `qwen3:8b` with its sampling parameters and a 32k context |

The settings and the reasons for them are in [docs/OPERATIONS.md](../../docs/OPERATIONS.md#the-model-server). The loop needs only an Ollama server on loopback that serves the model named in the run file; another server or model works if `--url` and `--model` (or the run file) say so.
