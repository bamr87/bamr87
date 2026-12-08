---
schema: '0.1'
coverage: listed
---

# SCHEMA — infra/ollama

> The local-model server on an enrolled node: its rootless Podman Quadlet and the Modelfile behind every model pinned in `_data/fleet.yml` `ai_models.local` (constitution § 30.3).

## Conventions

- Not OpenTofu: `.github/workflows/infra.yml` validates only directories with `.tf` files and skips this one. A node gets these files by a deploy step (§ 10.5) until Ansible owns it (ADR 0003).
- One `<tag>.Modelfile` per pinned local model, named after the tag in `ai_models.local`. Rebuilding one on a node changes its served digest, so the pin is updated in the same pull request.
- The Quadlet publishes Ollama on the node's loopback only (§ 30.1) and joins the `fleet` network, so containers reach it as `http://ollama:11434`.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What runs, how to install it on a node, and how to rebuild and re-pin a model | required |
| `ollama.container` | file | The Quadlet for `~/.config/containers/systemd/`: the pinned image, GPU devices, loopback port, `fleet` network, one parallel slot | required |
| `*.Modelfile` | pattern | `<tag>.Modelfile` — how a pinned local model is built from its base | |

## Placement

- New local model → `<tag>.Modelfile` here, its pin in `_data/fleet.yml` `ai_models.local`, its id in `ai_models.allowed.local`, and an eval set under `test/evals/` it must pass (§ 30.3).
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No model weights or blobs: a Modelfile names its base by tag, and the pin names the digests.
- No port bound beyond loopback, and no credential: Ollama needs none.
