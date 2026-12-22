---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/twindash

> One machine definition, two dashboards with the same boards — a tmux terminal UI and Grafana — plus journal triage (rules and local-LLM verdicts), an agents board and a board for everything Ollama runs, deployed to a fleet node and run there as the login user (`twindash deploy <machine>`); see its README.

## Conventions

- The machine side is Python standard library only (3.11+): no pip, no sudo. Prometheus, Grafana and node_exporter run as containers bound to loopback, reached from the workstation through an ssh tunnel.
- A board is defined once in `twindash/boards.py`; `grafana.py` and `tui.py` both render it, so a panel added there appears in both.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What it is, the commands, a new machine's settings, triage and the local LLM board | required |
| `SCHEMA.md` | file | This contract | required |
| `.gitignore` | file | `__pycache__/`, `build/` | |
| `bin/` | dir | `bin/twindash`, the workstation entrypoint (symlinked onto `PATH`); runs the package from this tree | terminal |
| `twindash/` | dir | The package `deploy` rsyncs to the machine: config, collectors, exporter, boards and their Grafana/terminal renderers, the compose stack, the tmux session, OTLP spans, and `triage/` (journal patterns, rules, the Ollama judge, alerts, ELK shipping) | terminal |
| `machines/` | dir | One `<name>.toml` per machine (merged over `twindash/config.py` `DEFAULTS`), its assets named `<name>.*` (e.g. a btop profile), and `example.toml` to copy | terminal |
| `docs/` | dir | `monitoring-plan.md`: the alerting, logging and agent-layer plan and its open decisions | terminal |

## Placement

- New machine → `machines/<name>.toml` from `example.toml`, then `twindash check <name>`.
- New metric or live feed → a collector in `twindash/collectors/` and its lines in `twindash/exporter.py`; new panel → `twindash/boards.py`.
- New triage rule → `twindash/triage/rules.py`, or `[triage.rules.<name>]` in the machine file for one machine.

## Forbidden

- No third-party imports in `twindash/`: it runs on the machine with the system Python.
- No credentials or tokens in a machine file; services bind to loopback and are reached through the tunnel.
