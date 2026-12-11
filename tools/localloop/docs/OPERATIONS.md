# Operations

How to run localloop on this machine: the model server, the model, the practice lab, runs and trials, watching a run, sharing the GPU, and what to do with the result. The numbers are from the desktop this was built on (AMD RX 9070 XT, 16 GB, ROCm, SteamOS) in December 2026.

## The model server

Ollama runs as a rootless Podman Quadlet, `~/.config/containers/systemd/ollama.container`, installed from the hub's [infra/ollama/](../../../infra/ollama/README.md) (its README has the install steps). It listens on `127.0.0.1:11434` only. On the node this was built on it does not start at boot, so start it first:

```bash
systemctl --user start ollama          # localloop's start_cmd does this when the server is down
systemctl --user status ollama
curl -s http://127.0.0.1:11434/api/ps  # which models are loaded, and their memory
```

The settings that matter to the loop: `OLLAMA_NUM_PARALLEL=1` (one request at a time; four parallel 32k contexts filled the card and cut generation from 88 to 31 tokens a second), `OLLAMA_FLASH_ATTENTION=1` with `OLLAMA_KV_CACHE_TYPE=q8_0` (a smaller context cache), and `OLLAMA_KEEP_ALIVE=10m` (the GPU is freed ten minutes after the last request).

## The model

`qwen3-8b-cc` is `qwen3:8b` (8.2B parameters, Q4_K_M) built with the hub's [infra/ollama/qwen3-8b-cc.Modelfile](../../../infra/ollama/qwen3-8b-cc.Modelfile), which sets a 32,768-token context; its sampling defaults (temperature 0.6, top_k 20, top_p 0.95, repeat_penalty 1) come from the base model (`ollama show qwen3:8b --parameters`). The hub pins it in `_data/fleet.yml` `ai_models.local`, and infra/ollama's README says how to create it on a node.

It generates about 82 tokens a second here. The loop asks for a 10,240-token context (`num_ctx` in the run file) instead of the model's 32,768: that takes 5.5 GiB of GPU memory instead of 7.2, which leaves room for another model beside it. Thinking is used only for the review pass. `qwen2.5:14b` and thinking for every answer were tried and did no better ([FINDINGS.md](FINDINGS.md)).

## The practice lab (wargames task)

The tutorials run in `localhost/wargames-lab:latest`, an Ubuntu 24.04 image whose Dockerfile is the lab section of the site's `pages/_wargames/index.md`. Build it from the site:

```bash
python3 agencies/wargames/tools/verify-tutorials.py --build   # in the site's checkout
```

The task uses the site's `verify-tutorials.py` to replay labs, so the loop and the site's own check run the same code. `prepare()` refuses to start without the image.

## Running

```bash
cd tools/localloop                                                                # in a hub checkout
python3 localloop.py run --config targets/lifehacker-wargames.toml --dry-run      # the work list and why
python3 localloop.py selftest --config targets/lifehacker-wargames.toml           # templates and examples, in the lab
python3 localloop.py run --config targets/lifehacker-wargames.toml --only 'krypton/*'
```

The wargames run file points at a worktree of the site, `~/bamr87/.fleet/wt/lifehacker-wargames-tutorials`, never at the hub's main checkout, which can hold a person's uncommitted work.

### As a service

A run longer than a few minutes belongs in a systemd user service, so it outlives the terminal and can be stopped cleanly:

```bash
systemctl --user link ~/bamr87/tools/localloop/systemd/localloop@.service      # once
systemctl --user start localloop@lifehacker-wargames                           # runs targets/lifehacker-wargames.toml
journalctl --user -u localloop@lifehacker-wargames -f                          # or: tail -f ~/.local/state/localloop/lifehacker-wargames.log
systemctl --user stop localloop@lifehacker-wargames                            # finishes the attempts in flight, then exits
```

Without linking the unit, a transient service does the same: `systemd-run --user --unit=localloop-NAME -p KillSignal=SIGTERM -p TimeoutStopSec=300 -p StandardOutput=append:/ABSOLUTE/run.log /usr/bin/python3 -B ~/bamr87/tools/localloop/localloop.py run --config …` (systemd-run wants absolute log paths).

To keep content current, add `watch = 900` to the run file's `[run]` table: after each pass the loop looks again in 15 minutes, and a pass with nothing to do costs a directory scan.

### A trial before a full run

Measure the yield on a sample first. [targets/lifehacker-wargames-trial.toml](../targets/lifehacker-wargames-trial.toml) is the pattern: the same options, an `only` list of 25 pages across every family, and its own `state_dir` so its numbers stay separate. A trial takes minutes; a full run of an approach that does not work takes hours and leaves hundreds of pages to revert.

## Watching a run

- **`status`**: `python3 localloop.py status --config targets/NAME.toml` prints items done and failed with the first problems of each failure, attempts per accepted item, tokens, generation speed, the share of loop time the model was generating, throughput, and results by template.
- **The ledger**: `ledger.jsonl` in the state directory. Every check line carries the draft it judged: `jq 'select(.event=="check" and .item=="bandit/bandit8.md")' ledger.jsonl`.
- **The log**: one line per finished item.
- **Grafana**: the xe metrics stack (twindash) at http://127.0.0.1:3003, Prometheus at :9091. The GPU dashboards show utilisation, memory, power and temperature; a steady loop holds the GPU near full utilisation in bursts, with gaps while labs replay.

## Sharing the GPU

Other callers use the same Ollama server: the triage service calls `qwen2.5:14b` at a 4,096 context, and at least one other caller used `qwen3-8b-cc` at 4,096. Ollama reloads a model whenever the model or the context size changes between requests. In one three-hour window that meant 282 loads, and 36% of the loop's model time went to loading rather than generating. Keeping the loop at one fixed `num_ctx` and small enough to stay resident beside the 14B model avoids most of it; `status` shows the cost as the gap between model time and generating time, and the ledger records `load_s` for every call.

## After a run

1. Screen the changed pages, printing rule names only: `python3 screen.py --config targets/NAME.toml --changed --revert` ([SAFETY.md](SAFETY.md#operator-protocol)). A flagged page is reverted without being printed.
2. Read every remaining page in full, as a reader would: do the words say what the commands do and what the output shows? Revert what is wrong (`git checkout -- <page>`).
3. In the site: `python3 agencies/wargames/tools/verify-tutorials.py <pages>`, the prose lint, and the site build.
4. Commit what is kept, by hand, on a branch, and open a pull request. The loop never commits.
