"""A machine definition: one TOML file (machines/<name>.toml) merged over DEFAULTS. Everything machine-specific —
names, ports, sensors, mounts, thresholds, which containers get application probes, which terminal extras exist —
lives there; the code reads it through load()."""
from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path

DEFAULTS: dict = {
    "machine": {
        "name": "",                       # short name, used in titles (defaults to the file name)
        "prefix": "td",                   # metric prefix (<prefix>_host_cpu_percent) and Grafana uid prefix
        "ssh": "",                        # ssh destination from the workstation (defaults to name)
        "root": "~/.local/share/twindash",   # where deploy puts the package on the machine
        "python": "/usr/bin/python3",
        "tunnel_offset": 10000,           # workstation port = machine port + offset (ssh -L)
        "description": "",
    },
    "exporter": {"listen": "127.0.0.1", "port": 9105, "fast": 5.0, "slow": 15.0, "net_slow": 30.0,
                 "replaces": []},                # systemd user units it takes over from (stopped + disabled on up)
    "prometheus": {
        "deploy": True, "listen": "127.0.0.1", "port": 9090, "image": "prom/prometheus:v3.13.4",
        "retention": "30d", "retention_size": "20GB",
        "scrape": "15s",                  # the machine's own jobs (exporter + node_exporter): the TUI's resolution
        "scrape_other": "15s",            # everything in [[prometheus.extra]]
        "extra": [],                      # [{job, target}] — other /metrics endpoints on the machine
    },
    "grafana": {
        "deploy": True, "listen": "127.0.0.1", "port": 3000, "image": "grafana/grafana:12.4",
        "plugins": ["yesoreyeram-infinity-datasource"],   # the live tables read the exporter's JSON through it
        "theme": "dark", "anonymous": True,
    },
    "node_exporter": {
        "deploy": True, "listen": "127.0.0.1", "port": 9100, "image": "quay.io/prometheus/node-exporter:v1.9.1",
        "args": ["--collector.processes"],
        "exclude_mounts": "^/(dev|proc|sys|run|var/lib/containers|var/lib/docker)($|/)",
    },
    "stack": {
        "project": "twindash",            # compose project
        "container_prefix": "td-",
        "compose": "docker-compose",      # compose binary on the machine
        "runtime": "podman",              # podman | docker (also what [containers] watches)
    },
    "host": {
        "nic": "",                        # the uplink (defaults to the default route's interface)
        "nic_pattern": "^(en|eth|wl)",    # interfaces the host collector exports
        "temps": ["k10temp", "coretemp", "nvme"],   # hwmon chips exported as host temperatures
        "cpu_temp": {"chip": "k10temp", "sensor": "Tctl", "group_prefix": "Tccd", "warn": 85, "crit": 95},
        "disk_temp": {"chip": "nvme", "sensor": "Composite", "warn": 70, "crit": 80},
        "load_per_cpu": [1.5, 3.0],       # warn, crit: 1-minute load per hardware thread
        "memory": [90, 97],               # warn, crit: % used
        "swap": [60, 85],                 # warn, crit: % of swap used (zram machines sit high)
        "mounts": [{"path": "/", "warn": 85, "crit": 95}],
        "disks": "nvme.n1|sd[a-z]|vd[a-z]",   # node_exporter device regex for the disk panels
        "units": True,                    # failed systemd units (system + user)
    },
    "gpu": {
        "enabled": True,
        "names": {},                      # PCI device id → name, e.g. {"0x7550" = "RX 9070 XT"}
        "igpu_vram_max": 4 * 2**30,       # cards with at most this much VRAM are called "iGPU"
        "hot": [95, 105], "vram": [95, 99], "power": [250, 320], "busy": [70, 90],
        "processes": True,                # per-process VRAM/GTT/engine time from /proc/*/fdinfo (own processes)
    },
    "containers": {"enabled": True, "runtime": "", "logs": True},
    "boards": [],                         # which boards, in order, in both UIs ([] = all of boards.ORDER)
    "apps": [],                           # application probes, see README
    "checks": {"apps": []},               # app names that get their own line in the health verdicts
    "net": {
        "enabled": True,
        "internet": ["1.1.1.1", "2606:4700:4700::1111"],
        "lookup": "github.com",
        "firewall": "auto",               # auto | firewalld | none
        "ports": {},                      # port → name for listeners ss can't name well
        "remote": {},                     # remote port → name in the connections list
        "ping_every": 2.0,
    },
    "journal": {"enabled": True, "priority": "warning", "exclude": "", "exclude_ids": [], "keep": 300,
                "containers": False},             # container output: counted on the containers board instead
    "storage": {
        "enabled": True,
        "default": [85, 95],              # warn, crit % for filesystems [host].mounts doesn't list
        "scan": [],                       # du roots: [{path, depth}] — "what uses the space", at idle I/O priority
        "scan_every": 3600,
        "top": 8,                         # children listed per directory …
        "min": 2**30,                     # … when at least this big (the rest fold into "+ N smaller")
        "smart": True,                    # drive health from udisks2 over D-Bus (no root needed)
        "smart_every": 600,               # also: container storage (system df) and Steam game sizes
        "disk_temp": {"hdd": [50, 60], "ssd": [70, 80]},
        "wear": [80, 95],                 # % of rated life used
        "endurance": {},                  # disk → {tbw, years}: the write budget (TBW over the warranty, per day)
        "write_budget": [2, 10],          # warn above 2× the budget for an hour, crit above 10× for 15 minutes
    },
    "crashes": {
        "enabled": True,
        "loop": [3, 900],                 # warn: the same program crashing this many times within this many seconds
        "storm": [10, 3600],              # crit
    },
    "steam": {"enabled": False, "libraries": ["~/.local/share/Steam/steamapps"]},
    "agents": {                           # the agents board: what the AI agents here are doing, live
        "enabled": False,
        "processes": ["claude"],          # process names counted as agents (Claude Code: the CLI and the VS Code extension's)
        "observe": "",                    # Agents Observe API for the hook event stream, e.g. http://127.0.0.1:4981/api
        "dashboard": "",                  # links: Agents Observe as the viewer's browser reaches it, e.g. http://localhost:14981
        "phoenix": "",                    # links: Phoenix as the viewer's browser reaches it (triage judgments' traces)
        "ollama": "",                     # Ollama API: the models loaded, e.g. http://127.0.0.1:11434
        "triage": True,                   # the triage daemon's recent LLM judgments ([triage] listen/port)
        "otel": False,                    # Claude Code's own OTel metrics (claude_code_*) are in this Prometheus: chart them
        "hosts": {},                      # path prefix → host, for sessions other machines send, e.g. {"/Users/" = "mac"}
        "every": 3.0,                     # seconds between polls
        "window": 3600,                   # sessions with activity this recent are listed
        "keep": 300,                      # stream rows kept
    },
    "terminal": {
        "socket": "twindash",             # its own tmux server; the machine's other tmux is untouched
        "session": "twindash",
        "refresh": 5.0,                   # seconds between redraws of a board
        "range": "30m",                   # time range the boards' graphs show (Grafana's default is 6h)
        "btop": {"enabled": True, "bin": "btop", "conf": "", "loader": "", "lib_path": "", "gpu": False, "net": True},
        "native": [],                     # extra windows: [{name, cmd, title}]
    },
}

# Each app kind: the container port it listens on (to find the published host port) and the URL path probed.
APP_KINDS = {
    "postgres": {"port": 5432}, "redis": {"port": 6379}, "elasticsearch": {"port": 9200},
    "kibana": {"port": 5601}, "logstash": {"port": 9600}, "prometheus": {"port": 9090}, "grafana": {"port": 3000},
    "qdrant": {"port": 6333}, "phoenix": {"port": 6006}, "langgraph": {"port": 2024}, "ollama": {"port": 11434},
    "http": {"port": 80},
}


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def expand(p: str) -> str:
    return os.path.expanduser(p)


def load(path: str | Path) -> dict:
    path = Path(path).expanduser()
    with path.open("rb") as f:
        cfg = merge(DEFAULTS, tomllib.load(f))
    m = cfg["machine"]
    m["name"] = m["name"] or path.stem
    m["ssh"] = m["ssh"] or m["name"]
    cfg["containers"]["runtime"] = cfg["containers"]["runtime"] or cfg["stack"]["runtime"]
    for i, app in enumerate(cfg["apps"]):
        if app.get("kind") not in APP_KINDS:
            raise ValueError(f"{path}: apps[{i}] kind {app.get('kind')!r} is not one of {', '.join(APP_KINDS)}")
        app.setdefault("name", app["kind"])
    cfg["_path"] = str(path)
    return cfg


def find(name_or_path: str | None, here: Path | None = None) -> Path:
    """A machine file by path, by name under machines/, or the deployed machine.toml next to the package."""
    pkg_root = Path(__file__).resolve().parent.parent
    if not name_or_path:
        for cand in (pkg_root / "machine.toml", Path(expand(DEFAULTS["machine"]["root"])) / "machine.toml"):
            if cand.exists():
                return cand
        raise SystemExit("no machine given and no deployed machine.toml found")
    p = Path(name_or_path).expanduser()
    if p.suffix == ".toml" and p.exists():
        return p
    for cand in ((here or pkg_root) / "machines" / f"{name_or_path}.toml", pkg_root / "machines" / f"{name_or_path}.toml"):
        if cand.exists():
            return cand
    raise SystemExit(f"no machine file for {name_or_path!r} (looked in {pkg_root / 'machines'})")
