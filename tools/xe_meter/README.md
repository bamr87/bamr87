# tools/xe_meter — the hourly xe meter

> The x870e node, metered like a cloud: the host, every container and the tokens Ollama evaluated, each priced at AWS, Azure and GCP list rates, and the same tokens priced as electricity and at Anthropic, OpenAI and xAI list rates.

```bash
python3 tools/xe_meter/meter.py          # measure this hour; write .fleet/xe-meter/<stamp>.{json,md} and latest.*
python3 tools/xe_meter/test_meter.py     # offline: the token window and the price card
```

A host user timer (`xe-meter.timer`, `OnCalendar=hourly`) runs `meter.py`. Reports go to the checkout's gitignored `.fleet/xe-meter/`, kept for 14 days, so the host timer and the console container read the same hour. The console shows the latest report at **Observe → xe** (`GET /api/xe/meter`; `?refresh=1` measures again). The published site does not carry it.

There are two bills, and they are never added together. **Capacity** is what each cloud charges to leave this shape powered on: the 16 vCPU / 64 GB node, the nearest 16 GB GPU and the disks at their reserved size. **Replacement** is what each running primary service would cost on its own smallest slice; sidecars stay inside the node bill. Local tokens are priced at the GPU's electricity as the marginal cost, and the cloud token rates are list price with no cache and no batch.

## Inputs

| Source | What it gives |
| --- | --- |
| The node's Prometheus, `127.0.0.1:9091` | CPU, memory, GPU busy and power, per-container use |
| twindash's live feed, `127.0.0.1:9105` | The container inventory, filesystems and disks |
| Ollama's request log (its path from `podman inspect ollama`) | Prompt and completion token counts from the timing lines; nothing else in a line is kept |
| Ollama's `/api/ps`, `127.0.0.1:11434` | The models loaded this hour |
| [`prices.json`](prices.json) | List prices, with the date each was quoted |

Every read is best-effort: an unreachable source leaves its part of the report empty rather than failing the hour.

## Limits

- **Measure now needs the host.** Inside the console container `127.0.0.1` is the container itself, so a refresh from there reaches neither Prometheus nor the live feed, and writes an hour with no host data over the timer's report. Run `meter.py` on the host, or refresh from a console that runs natively.
- **The Prometheus it reads is the node's old pair.** [OBSERVABILITY.md](../../docs/OBSERVABILITY.md#a-nodes-metrics--one-prometheus-one-grafana) folds the node into the hub's one Prometheus and retires `xe-prometheus` on :9091 as the runbook's last step. When that happens, `PROM` moves to the hub's Prometheus and its queries to the node's job names.
- **Prices are list prices on the date in `prices.json`.** Update the file, with its `quoted` dates, when a rate changes.
