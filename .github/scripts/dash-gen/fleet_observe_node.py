#!/usr/bin/env python3
"""
The node half of the metrics plane: the `fleet-node` Grafana dashboard, rendered
from `_data/fleet.yml` `observability.metrics.node` and never hand-edited
(`tools/dash observe verify --write`, which fleet_observe.cmd_verify runs).

One Prometheus and one Grafana serve a bench. A node adds its own scrape jobs
through prometheus.yml's `scrape_config_files` (the directory its compose
overlay mounts at /etc/prometheus/scrape.d, tools/observability/prometheus/
nodes/<node>/), and this module adds the panels over what those jobs read:

  * the GPU, from node-exporter's `drm` collector (amdgpu sysfs: VRAM used and
    size, busy %) and its `hwmon` collector (the card's temperature and power,
    joined to the amdgpu chip through node_hwmon_chip_names);
  * the host — CPU, memory, load, the model stores' free space;
  * whether every scrape target the node declares is up, twindash included.

Why plain rate() and not `anchored`: fleet-logs' Claude Code panels anchor
every range because a session is a short series with a handful of samples.
A node's series are continuous at the scrape interval, where plain rate()
is exact enough and `anchored` buys nothing.

Metric names are node-exporter's (constitution § 10.8: adopt, never a custom
exporter); the amdgpu `drm` names were written against node-exporter 1.6+ and
are checked on the node, not here (docs/XE-RUNBOOK.md step 3).
"""
from __future__ import annotations

from fleet_observe import GRAFANA_PROM_UID

DEFAULT_UID = "fleet-node"
DEFAULT_TITLE = "Fleet node — host and GPU"


def node_contract(contract: dict) -> dict:
    """`observability.metrics.node` with the defaults filled in."""
    node = dict(((contract.get("metrics") or {}).get("node")) or {})
    dash = dict(node.get("dashboard") or {})
    node["dashboard"] = {"uid": dash.get("uid") or DEFAULT_UID, "title": dash.get("title") or DEFAULT_TITLE}
    node.setdefault("scrape_dir", "tools/observability/prometheus/nodes")
    node.setdefault("job", "node")
    node.setdefault("gpu", {})
    node["gpu"] = {"driver": node["gpu"].get("driver") or "amdgpu", "collector": node["gpu"].get("collector") or "drm"}
    node.setdefault("stores", ["/var/mnt/fast", "/var/mnt/llm", "/"])
    return node


def node_dashboard(contract: dict) -> dict:
    """The fleet-node dashboard, deterministic for one contract."""
    node = node_contract(contract)
    job = node["job"]
    gpu = node["gpu"]["driver"]
    ds = {"type": "prometheus", "uid": GRAFANA_PROM_UID}
    # The hwmon collector labels a sensor by its chip path, not its driver; the
    # info series node_hwmon_chip_names carries the driver, so every GPU sensor
    # is joined to it and the CPU's and the board's sensors fall out.
    on_gpu = f'* on(chip) group_left(chip_name) node_hwmon_chip_names{{job="{job}",chip_name="{gpu}"}}'
    # A Prometheus regex matcher is anchored, so `/` alone matches only the root.
    stores = "|".join(node["stores"])

    def q(expr: str, legend: str = "", ref: str = "A", instant: bool = False) -> dict:
        return {"refId": ref, "datasource": ds, "expr": expr, "legendFormat": legend,
                "instant": instant, "range": not instant}

    def stat(pid: int, title: str, desc: str, expr: str, x: int, y: int, unit: str,
             decimals: int = 1, w: int = 4, thresholds: list | None = None) -> dict:
        panel = {"id": pid, "type": "stat", "title": title, "description": desc,
                 "gridPos": {"h": 4, "w": w, "x": x, "y": y}, "datasource": ds,
                 "fieldConfig": {"defaults": {"unit": unit, "decimals": decimals}, "overrides": []},
                 "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "none",
                             "graphMode": "area"},
                 "targets": [q(expr, "", instant=True)]}
        if thresholds is not None:
            panel["fieldConfig"]["defaults"]["thresholds"] = {"mode": "absolute", "steps": thresholds}
            panel["options"]["colorMode"] = "background"
            panel["options"]["graphMode"] = "none"
        return panel

    def ts(pid: int, title: str, desc: str, targets: list[dict], x: int, y: int, unit: str,
           w: int = 12, h: int = 8, maximum: float | None = None) -> dict:
        defaults: dict = {"unit": unit, "min": 0}
        if maximum is not None:
            defaults["max"] = maximum
        return {"id": pid, "type": "timeseries", "title": title, "description": desc,
                "gridPos": {"h": h, "w": w, "x": x, "y": y}, "datasource": ds,
                "fieldConfig": {"defaults": defaults, "overrides": []},
                "options": {"legend": {"displayMode": "list", "placement": "bottom"},
                            "tooltip": {"mode": "multi"}},
                "targets": targets}

    def row(pid: int, title: str, y: int) -> dict:
        return {"id": pid, "type": "row", "title": title, "gridPos": {"h": 1, "w": 24, "x": 0, "y": y},
                "collapsed": False, "panels": []}

    vram_used = f'max(node_drm_memory_vram_used_bytes{{job="{job}"}})'
    vram_size = f'max(node_drm_memory_vram_size_bytes{{job="{job}"}})'
    busy = f'max(node_drm_gpu_busy_percent{{job="{job}"}})'
    temp = f'max(node_hwmon_temp_celsius{{job="{job}"}} {on_gpu})'
    power = (f'max((node_hwmon_power_average_watt{{job="{job}"}} or node_hwmon_power_watt{{job="{job}"}}) '
             f'{on_gpu})')
    cpu = f'100 * (1 - avg(rate(node_cpu_seconds_total{{job="{job}",mode="idle"}}[5m])))'
    mem = f'100 * (1 - node_memory_MemAvailable_bytes{{job="{job}"}} / node_memory_MemTotal_bytes{{job="{job}"}})'
    fs = f'node_filesystem_avail_bytes{{job="{job}",mountpoint=~"{stores}"}}'
    up_by_job = 'min by (job) (up{node!=""})'
    pct = "percent"

    panels = [
        row(1, f"GPU — {gpu} through node-exporter's {node['gpu']['collector']} and hwmon collectors", 0),
        stat(10, "VRAM used", "node_drm_memory_vram_used_bytes: the model store's resident weights and KV cache. "
             "OLLAMA_KEEP_ALIVE frees it after idle minutes so the owner's games get the card back.",
             vram_used, 0, 1, "bytes", 2),
        stat(11, "VRAM used %", "Used over size. Above 95 % a second model or a longer context evicts the first "
             "(#1200's eviction-loop alert reads this).", f"100 * {vram_used} / {vram_size}", 4, 1, pct, 0,
             thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 80},
                         {"color": "red", "value": 95}]),
        stat(12, "GPU busy", "node_drm_gpu_busy_percent, sampled at the scrape interval: a generation in "
             "flight reads near 100, an idle card 0.", busy, 8, 1, pct, 0),
        stat(13, "GPU temperature", "hwmon temp sensors joined to the amdgpu chip (node_hwmon_chip_names).",
             temp, 12, 1, "celsius", 0),
        stat(14, "GPU power", "hwmon power1_average (or power1_input on newer kernels), amdgpu only. "
             "Energy beside a run is this integrated over the run (constitution § 30.4).",
             power, 16, 1, "watt", 0),
        stat(15, "Scrape targets up", f"min(up) over the node's jobs: {job}, twindash-exporter, twindash-triage. "
             "0 means at least one host target is unreachable from the container (docs/XE-RUNBOOK.md step 3).",
             'min(up{node!=""})', 20, 1, "none", 0,
             thresholds=[{"color": "red", "value": None}, {"color": "green", "value": 1}]),
        ts(20, "VRAM used vs size", "The card's memory over time, in bytes.",
           [q(vram_used, "used"), q(vram_size, "size", "B")], 0, 5, "bytes"),
        ts(21, "GPU busy, temperature and power", "Busy % and temperature on the left axis in their own units; "
           "power in watts.", [q(busy, "busy %"), q(temp, "°C", "B"), q(power, "W", "C")], 12, 5, "none"),
        row(2, "Host — CPU, memory, load and the model stores", 13),
        ts(30, "CPU busy %", "1 − the idle share of every core, 5 m rate.", [q(cpu, "busy")], 0, 14, pct, 8, 7, 100),
        ts(31, "Memory used %", "1 − MemAvailable / MemTotal.", [q(mem, "used")], 8, 14, pct, 8, 7, 100),
        ts(32, "Free space on the model stores", "node_filesystem_avail_bytes on /var/mnt/fast (live models), "
           "/var/mnt/llm (the archive) and /.", [q(fs, "{{mountpoint}}")], 16, 14, "bytes", 8, 7),
        row(3, "Scrape targets — the node's jobs, up or down", 21),
        ts(40, "up by job", "1 when Prometheus scraped the target on its last try. A twindash job at 0 is the "
           "host.containers.internal question in docs/XE-RUNBOOK.md.", [q(up_by_job, "{{job}}")],
           0, 22, "none", 24, 6, 1),
    ]
    return {
        "uid": node["dashboard"]["uid"],
        "title": node["dashboard"]["title"],
        "description": (
            f"A fleet node's host and GPU from node-exporter ({node['gpu']['collector']} + hwmon), and whether "
            f"its scrape jobs are up. GENERATED by `dash observe verify --write` from _data/fleet.yml "
            f"observability.metrics.node — edit the contract, not this file. The jobs live under "
            f"{node['scrape_dir']}/<node>/ and reach Prometheus through compose/<node>.yml."),
        "tags": ["fleet", "node", "generated"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 1,
        "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "panels": panels,
    }
