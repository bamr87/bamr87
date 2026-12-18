# Kilo Code in the hub — local models do the work, Opus orchestrates, Sonnet validates

> How Kilo Code is configured for the hub (`kilo.jsonc`): an Opus orchestrator at low effort plans and routes every subtask down JEV's tier ladder, the node's pinned local model does the work at $0, and Sonnet validates what the local model produced. No other provider is reachable. Constitution § 30.3 holds throughout: the local model is never the session default and never sees a secret.

## The routing

| Agent | Model | Role | Can it edit? |
| --- | --- | --- | --- |
| `orchestrator` (default) | `anthropic/claude-opus-5-5`, effort `low` | Reads what it needs, plans, delegates each subtask, decides when to stop | Only with your yes (`ask`); it is told never to |
| `local` | `ollama/qwen3-8b-cc` (pinned in `_data/fleet.yml` `ai_models.local`) | The worker: one bounded subtask at a time, with the command that proves it | Yes, through the `edit` tool only |
| `validator` | `anthropic/claude-sonnet-5-5`, effort `medium` | Reviews each local result against its acceptance criteria; answers PASS or FAIL with defects | No |
| `code`, `ask`, `debug`, `plan`, `explore`, `general` | `ollama/qwen3-8b-cc` | Kilo's built-in agents, all local | as Kilo defines them |
| `title`, `summary`, `compaction`, memory saves | `ollama/qwen3-8b-cc` | Housekeeping calls | — |

`enabled_providers: ["ollama", "anthropic"]` leaves nothing else reachable (the Kilo Gateway's 400 models disappear), and the Anthropic provider is narrowed to the two models above. `kilo models` lists exactly three.

### The orchestrator follows JEV's ladder

The orchestrator's prompt is [JEV's tier ladder](JEV.md#half-two--the-conflict-engine) applied to any task:

1. **Tier 0, $0:** if a repository script or gate does the job (a generator, a `tools/dash` subcommand, `tools/check-drift.sh`, a `--fix`), the local agent runs the script instead of writing code.
2. **Tier 1, the local model:** one bounded subtask per call — at most 3 files and about 200 changed lines, with exact files, the change and the proving command. Its 32k window holds about 14k tokens of work once Kilo's own prompt is in, so the orchestrator passes facts, not files.
3. **Validate:** every tier-1 result goes to the validator.
4. **Retry once** with the validator's defects.
5. **Tier 3, you:** a second failure, a subtask larger than tier 1 that cannot be split, or anything touching `.github/workflows/`, credentials, authentication, a migration or a lockfile is reported back, never done by Opus.

## The Anthropic key

The repository never holds it, and cannot: Kilo refuses `{env:…}` references in a project config ("environment references are not allowed in project config"). The key lives in Kilo's own credential store on the machine (`~/.local/share/kilo/auth.json`; under the VS Code Flatpak `~/.var/app/com.visualstudio.code/data/kilo/auth.json`), mode `0600`, copied from the hub's `.env` without being printed:

```bash
python3 - <<'EOF'
import json, os
path = os.path.expanduser("~/.var/app/com.visualstudio.code/data/kilo/auth.json")  # or ~/.local/share/kilo/auth.json
key = next(l.split("=", 1)[1].strip().strip("\"'") for l in open(".env") if l.startswith("ANTHROPIC_API_KEY="))
data = json.load(open(path)) if os.path.exists(path) else {}
data["anthropic"] = {"type": "api", "key": key}
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f: json.dump(data, f, indent=2)
EOF
kilo auth list          # ●  Anthropic api
```

This is the maintainer's own interactive editor session, not a fleet call site: the fleet's call sites stay OAuth-only (`ai_auth`, [AI-INTEGRATION.md](AI-INTEGRATION.md)). Kilo's spend appears in Kilo (`kilo stats`), not in the fleet ledger.

## Measured (2026-11-29, Kilo 7.8.40, the on-premise node)

A seeded bug (`stats.py`, an operator-precedence error with a failing test), headless with `kilo run`:

| Run | What happened | Cost |
| --- | --- | --- |
| `--agent local` alone, ×3 | read → edit → test, `ALL PASS` each time, 27–41 s | $0 |
| The full routing | Opus delegated one subtask; the local model fixed it; Sonnet returned PASS (one changed line, the test untouched, `ALL PASS`); Opus closed with nothing left for the human | Opus $0.13 (of it $0.10 a one-time prompt-cache write), Sonnet $0.02, local $0 |

On a one-line fix the split costs more than Opus alone would (about $0.05). It pays where the local model does the bulk of a larger task and Opus only routes.

## Three things that cost an attempt each

- **A small model needs a small toolbox.** With Kilo's 22 tools the local model sent an edit's arguments (`file`, `old`, `new`) to `bash` and stopped on the schema error. The `local` agent now gets six tools (`read`, `edit`, `write`, `glob`, `grep`, `bash`), and its prompt says to change files with `edit` only — `sed -i` and `perl -i` are denied, and it must re-read a change before reporting it. Once it claimed an edit it never made; the validator caught it, which is what the validator is for.
- **A caller's denies are inherited.** Kilo hands every `deny` in the calling agent's rules to the subagents it starts. Denying `edit` to the orchestrator left the local worker unable to edit. The orchestrator's `edit` and `bash` are therefore `ask`, never `deny`: an edit by Opus needs your yes in the editor (and is refused in a headless run), and its workers keep theirs.
- **This build runs the V1 engine.** Kilo's published schema also offers `agents`, `permissions`, `policies` and `model#variant`; the 7.8.40 engine rejects the first three ("V2 … not supported by OpenCode V1", "Unrecognized key") and does not resolve the last at run time. `kilo.jsonc` uses the V1 forms: `agent`, `permission`, `enabled_providers`, and `variant` as its own key.

## The local model's limits

`qwen3-8b-cc` is Qwen3 8B with a 32k context ([infra/ollama/](../infra/ollama/README.md)). Kilo's system prompt takes about 18k of that, so the provider entry declares `limit: {context: 32768, output: 8192}`: without it a harness assumes a 1M window and a 32k output reserve for an unknown model and either never compacts or compacts on every turn. The local model answers at about 88 tokens/s on the node's GPU.

## Check it

```bash
kilo config check                      # No config warnings.
kilo models                            # anthropic/claude-opus-5-5, anthropic/claude-sonnet-5-5, ollama/qwen3-8b-cc
kilo debug agent orchestrator          # model anthropic/claude-opus-5-5, variant low
kilo run --agent local "…"             # one bounded subtask, $0
```

## Observing Kilo

Kilo's engine (7.8.x, the OpenCode V1 engine) exports no OpenTelemetry the hub has seen, so its calls to the local model are observed from the server side: Ollama's request log reaches Kibana through the Quadlet's labels (`logs-fleet.container-*`, `fleet.stack: ollama`), the node's GPU and host panels show the card while a run is in flight (`fleet-node` in Grafana), and `kilo stats` keeps Kilo's own spend. Set the standard OpenTelemetry environment on the process that starts Kilo anyway, so a build or plugin that does export lands in the fleet's collector as its own Phoenix project rather than nowhere:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318
export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
export OTEL_SERVICE_NAME=kilo
export OTEL_RESOURCE_ATTRIBUTES=fleet.source=kilo,fleet.call_site=local,fleet.cost_source=local
kilo --version 2>&1 | head -1; kilo --help 2>&1 | grep -ci 'otel\|telemetry' || echo 'no OTel switch in this build'
```

The collector maps GenAI-convention spans (`gen_ai.*`) onto what Phoenix renders and labels an `ollama` provider `local` at $0 metered, so nothing on the consumer side changes when Kilo starts exporting ([OBSERVABILITY.md](OBSERVABILITY.md#local-model-callers-observed--jev-kilo-the-genai-conventions)). The labels are names, never values.

## Related

- [JEV.md](JEV.md#the-local-tier): the same model as JEV's `tier1_local`, in shadow.
- [infra/ollama/](../infra/ollama/README.md): the server, the Modelfile and re-pinning.
- [OBSERVABILITY.md](OBSERVABILITY.md#the-code-index): the code index, the other half of `kilo.jsonc`.
- [ONPREM-COMPUTE.md](ONPREM-COMPUTE.md): the node plan.
