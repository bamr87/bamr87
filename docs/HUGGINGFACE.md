# The Hugging Face model plane

> Every open-weight model the fleet uses, pulled from the Hugging Face Hub onto the x870e node ("xe"), pinned by commit and digest, served by one runtime per kind of work, and wired into each fleet repo that uses AI. Since 2026-12-21 the plane is its own repository, [bamr87/model-plane](https://github.com/bamr87/model-plane), checked out here as the `projects/model-plane` submodule. This page is the hub's side of it; the plane's own operator doc is [PLANE.md](https://github.com/bamr87/model-plane/blob/main/docs/PLANE.md).

|  |  |
| --- | --- |
| **Status** | H0 and H1.5 merged in #1405, H1 run on the node on 2026-12-20 with Amr's approval ([PLANE.md](https://github.com/bamr87/model-plane/blob/main/docs/PLANE.md#h1-on-the-node)). On 2026-12-21 the plane moved to its own repository, the node logged in as the Hugging Face account `bamr87`, and the account got one private collection per specialization. Every further step on the node waits for his yes (constitution § 10.5, § 30.1) |
| **Decision** | [ADR 0033](adr/0033-hugging-face-model-plane.md) |
| **Repository** | [bamr87/model-plane](https://github.com/bamr87/model-plane) (`projects/model-plane`, registered in `_data/projects.yml`) |
| **Catalog** | [`catalog/models.yml`](https://github.com/bamr87/model-plane/blob/main/catalog/models.yml) (`fleet-hf-models/v1`): the supply side, what is trusted, pinned and served |
| **Profiles** | [`catalog/profiles.yml`](https://github.com/bamr87/model-plane/blob/main/catalog/profiles.yml) (`fleet-hf-profiles/v1`): the demand side, each repo's models by role and the benchmarks that choose them; scores in [`catalog/eval_runs.yml`](https://github.com/bamr87/model-plane/blob/main/catalog/eval_runs.yml) |
| **Runtimes** | [`infra/`](https://github.com/bamr87/model-plane/tree/main/infra) of the plane (llama.cpp's server, speaches, hf-lab) beside the hub's [`infra/ollama/`](../infra/ollama/README.md) |
| **Account** | [`account/huggingface.yml`](https://github.com/bamr87/model-plane/blob/main/account/huggingface.yml): the Hub account the plane acts as, the variables its tokens come from, its collections |
| **Governed by** | Constitution § 30.3 (a local model runs harness work only when pinned in `ai_models.local` and green on its eval set), § 13.3, § 13.4, § 22, § 30.1, § 30.4, § 30.6; ADR 0019, ADR 0022, ADR 0024, ADR 0027 |
| **Roadmap** | FF-0081, one pull request per repo in each repo's own repository |

## What the hub keeps

The plane's files moved; what the rest of the fleet reads from the hub did not.

| Hub file | Why it stays here |
| --- | --- |
| [ADR 0033](adr/0033-hugging-face-model-plane.md) | The decision and its alternatives |
| `_data/fleet.yml` `ai_models.local` | The allowlist (§ 30.3). The plane's catalog names each of its pins at the same tag, and the plane's CI holds that against the hub's `main` |
| `_data/ports.yml` `nodes.x870e` | Ports 11435 (llama.cpp's server) and 11436 (speaches), active since H1 |
| `_data/projects.yml` | The registry the profiles answer to: every repo that uses AI has one, and every profile names a registered repo |
| `tools/dash hf` | Runs `projects/model-plane/bin/model-plane` with `FLEET_HOME` set to this checkout |
| `.env` (from `.env.example`) | The node's `HF_TOKEN` (reads and pulls) and `HF_TOKEN_WRITE` (the collections); never committed |
| `test/evidence/hf-model-plane/` | What H0, H1 and H1.5 showed on the node |
| [`infra/ollama/`](../infra/ollama/README.md) | The Ollama library's pinned models, served beside the plane |

## Operate — the short card

Check the submodule out once (`git submodule update --init projects/model-plane`). Then:

```bash
tools/dash hf                                  # each model in the store and served, each runtime, each repo, findings
tools/dash hf check                            # the catalog and the profiles against their rules and this hub; exit 1 on any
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
tools/dash hf account whoami                   # the Hugging Face account and the token's role, never the token
tools/dash hf account collections              # one private collection per specialization; --apply writes them to the account
```

The same commands run from the plane's own checkout as `bin/model-plane …`. Reading is free: everything above without `--apply` or `--run` reads files and asks the node's loopback servers, and `resolve` reads the Hub's public API. `pull --apply`, `load --apply`, `eval --run` and `account collections --apply` change what the node holds and runs, or what the account holds, so each is a step Amr approves.

## Profiles

The catalog says which models the plane can serve. The profiles say which of them each repo uses, for what, and how a choice between two of them is settled: the eval stacks on the node (lm-evaluation-harness, MTEB, the hub's `tools/evals.py`, a repo's own harness), the benchmarks each role is measured on, ten specializations (law, finance, documents, speech, knowledge, code, privacy, forecasting, media, assistants), and one profile for every registered repo that uses AI. `tools/dash hf profile law-ai` shows one repo's roles, each model's state and its latest scores. A repo's switch to a profiled model is that repo's own pull request, held to its profile's gate; harness work still needs the model in `ai_models.local` with its eval set green (§ 30.3). The full reference is [PLANE.md, Profiles](https://github.com/bamr87/model-plane/blob/main/docs/PLANE.md#profiles).

## The Hugging Face account

The plane acts as one Hub account, `bamr87`. Its tokens are never in a repository: the node keeps them in the hub's `.env`, and `tools/dash hf account login --record`, run with `HF_TOKEN` in its environment, checks the token against the Hub and keeps it at `~/.config/model-plane/hf/token` (mode 600). Every pull then runs as the account, under its rate limit, and reaches a gated model once its terms are accepted on the Hub. The account holds ten private collections, one per specialization, each model at its pinned repository with its roles and why it is there; [`account/collections.yml`](https://github.com/bamr87/model-plane/blob/main/account/collections.yml) records their slugs.

## The console page

The Harness Console's **Models** page (`/models`, in the Fleet section) shows the plane as the node sees it, read-only. The console runs the plane's own commands in the `projects/model-plane` submodule (`json`, `account collections` and `profile`) through `tools/fleetcore/modelplane.py`, so the page and `tools/dash hf` never disagree; `GET /api/model-plane` returns the document (`fleet-model-plane-view/v1`) in about 0.3 seconds, and `?probe=0` skips asking the node's servers. The page opens on four numbers (the models the store holds, the servers that answer, the repos aligned with the plane, and what needs attention), and its Overview names first any model a runtime advertises but the store does not hold: a client that picks one from that runtime's list fails to load it. Its tabs are the models (filtered by capability, runtime, set and disk, each linked to the Hub at its pinned commit), the repos (pick one for its roles, candidates, state and latest scores, the same as `tools/dash hf profile <repo>`), the runtimes with the card's budget, and the account's collections. The MCP tool `model_plane` returns the same document without the collections' items, or one repo's profile with `repo=`, and answers without a console from the same reader. The page reads the store only where the console runs on the node: a console in a container, or the published site, says so instead.

## Where the checks run

The plane's checks moved with it. The `hf-models` and `hf-profiles` checks of `_data/checks.yml` are now the plane's CI on every push and pull request (its three test suites, `check`, `account check` and `preset --check`), which reads this hub's `_data/projects.yml` and `_data/fleet.yml` from `main`. A hub pull request that changes `ai_models.local` or registers a repo that uses AI is not held to the plane by its own CI: run `tools/dash hf check` with the submodule checked out before opening it. The plane's suites run from its checkout (`python3 tests/test_catalog.py`, and the same for `test_profiles.py` and `test_account.py`); `tools/run-all-tests.sh` runs them only where the submodule has its own `.venv` with pytest.

## Phases

| Phase | What | Who |
| --- | --- | --- |
| **H0** | ADR 0033, the catalog, `tools/dash hf`, the runtimes' files, the port rows, this page | merged by Amr in #1405 |
| **H1** | The first deploy: the `hf` CLI, `pull --set core --apply`, `verify --deep`, llama.cpp's server and speaches started, the `fleet-net` aliases; then each image measured (ROCm against Vulkan for the server) | run 2026-12-20 with Amr's approval; the measurements wait for a free card |
| **H1.5** | Profiles: each repo's roles, ten specializations, the eval stacks and benchmarks, `load` and `eval`, the first recorded runs | merged in #1405 |
| **Repo** | The plane as its own repository, the Hugging Face account logged in on the node, one private collection per specialization | 2026-12-21: bamr87/model-plane, and the hub's cutover |
| **H2** | Harness pins: index-supplement on `qwen3-embedding-0.6b` and a rerank stage for the code index; the ladder set pulled for ADR 0022 P2; each new pin in `ai_models.local` with its recorded run | gated changes (§ 13.3) |
| **H3** | The repos: law-ai's conflict first, then the `env` repos, then the `change` repos, one pull request each in its own repository | FF-0081 |
| **H4** | The card's lease, built into ADR 0027's queue, and hf-lab jobs run through it | with LOCAL-MODEL.md P1 |
| **H5** | A model-plane page on the console and an MCP tool, from the plane's `json` document | the **Models** page and MCP `model_plane` ([the console page](#the-console-page)) |

## Decisions that are Amr's

1. Each further step on the node: a pull, a load, an eval run, a runtime started or restarted.
2. Each harness pin of H2: moving the code index off `nomic-embed-text` changes what Kilo Code and `dash index` return.
3. Whether law-ai stops shipping its own Ollama, or keeps it for machines without one and only skips it on the node.
4. Whether a gated model (for instance Meta's Llama Guard, or pyannote's diarization for ragio-ai) is worth accepting its terms on the account.
5. Whether a collection on the account goes public.

## Related

- [bamr87/model-plane](https://github.com/bamr87/model-plane) and its [PLANE.md](https://github.com/bamr87/model-plane/blob/main/docs/PLANE.md): the plane itself.
- [AI-MODELS.md](AI-MODELS.md): the allowlist, the classes and the switch plan a harness pin goes through.
- [LOCAL-MODEL.md](LOCAL-MODEL.md): the home-grown coding model the ladder set and hf-lab serve.
- [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md): the node.
- [KILO.md](KILO.md): the code index the embedder and reranker would serve.
- [infra/ollama/](../infra/ollama/README.md): the Ollama library's pinned models.
