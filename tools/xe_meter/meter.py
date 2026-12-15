#!/usr/bin/env python3
"""Hourly xe utilization report, priced like a cloud invoice.

Two bills, never added together:

- Capacity: what AWS, Azure, and GCP charge to leave this shape powered on
  (the 16 vCPU / 64 GB node, the nearest 16 GB GPU, and the disks).
- Replacement: what those clouds charge for each running primary service on
  its own smallest slice. Sidecars stay inside the node bill.

List prices live in prices.json. Measured use comes from the xe Prometheus
on 127.0.0.1:9091, with the twindash live feed as the inventory.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
# Reports sit in the checkout's gitignored .fleet, so the host timer and the
# console container (which mounts this repo, and whose home is not the host's)
# read the same hour. Never committed.
REPORTS = ROOT.parents[1] / ".fleet" / "xe-meter"
PRICES_PATH = ROOT / "prices.json"
ZONE = ZoneInfo("America/Denver")
PROM = "http://127.0.0.1:9091"
LIVE = "http://127.0.0.1:9105"
KEEP_DAYS = 14
GiB = 1024 ** 3
TIMING = re.compile(r"(prompt eval|eval) time\s*=\s*([\d.]+) ms /\s*(\d+) tokens")
STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?([+-]\d{2}:\d{2})")

# First match wins. Keywords are tested against the container's service, then its name.
ROLES = [
    (("postgres",), "postgres"),
    (("redis",), "redis"),
    (("elasticsearch", "opensearch"), "search"),
    (("qdrant",), "vector"),
    (("neo4j",), "graph"),
    (("ollama",), "llm"),
    (("phoenix",), "traces"),
    (("node-exporter",), "exporter"),
    (("kibana",), "search-ui"),
    (("prometheus",), "metrics"),
    (("grafana",), "dashboard"),
    (("filebeat", "logstash", "beat"), "logs"),
    (("otel", "collector"), "otel"),
    (("smb",), "fileshare"),
    (("homeassistant", "home-assistant"), "app"),
]

# bill "node" : a whole vCPU step of the node family, included in the replacement bill
# bill "gpu"  : the T4 instance, included in the replacement bill
# bill "share": measured share only; the provisioned cost sits on the node line
PRODUCTS = {
    "postgres": {
        "bill": "node",
        "aws": "RDS for PostgreSQL",
        "azure": "Azure Database for PostgreSQL Flexible Server",
        "gcp": "Cloud SQL for PostgreSQL",
    },
    "redis": {
        "bill": "node",
        "aws": "ElastiCache for Redis",
        "azure": "Azure Cache for Redis",
        "gcp": "Memorystore for Redis",
    },
    "search": {
        "bill": "node",
        "aws": "OpenSearch Service",
        "azure": "Elasticsearch on a VM (Azure has no first-party Elasticsearch)",
        "gcp": "Elasticsearch on a VM (GCP has no first-party Elasticsearch)",
    },
    "vector": {
        "bill": "node",
        "aws": "Qdrant on EC2",
        "azure": "Qdrant on a VM",
        "gcp": "Qdrant on Compute Engine",
    },
    "graph": {
        "bill": "node",
        "aws": "Neo4j on EC2",
        "azure": "Neo4j on a VM",
        "gcp": "Neo4j on Compute Engine",
    },
    "llm": {
        "bill": "gpu",
        "aws": "EC2 g4dn.xlarge (T4 16 GB)",
        "azure": "NC4as_T4_v3 (T4 16 GB)",
        "gcp": "Compute Engine n1-standard-4 + T4",
    },
    "traces": {
        "bill": "node",
        "aws": "X-Ray, self-hosted Phoenix priced as a VM",
        "azure": "Application Insights, self-hosted Phoenix priced as a VM",
        "gcp": "Cloud Trace, self-hosted Phoenix priced as a VM",
    },
    "exporter": {
        "bill": "share",
        "aws": "CloudWatch agent",
        "azure": "Azure Monitor agent",
        "gcp": "Ops Agent",
    },
    "search-ui": {
        "bill": "share",
        "aws": "OpenSearch Dashboards",
        "azure": "Kibana (bundled with Elastic; no separate Azure product)",
        "gcp": "Kibana (bundled with Elastic; no separate GCP product)",
    },
    "metrics": {
        "bill": "share",
        "aws": "Amazon Managed Prometheus",
        "azure": "Azure Monitor managed Prometheus",
        "gcp": "Google Managed Prometheus",
    },
    "dashboard": {
        "bill": "share",
        "aws": "Amazon Managed Grafana",
        "azure": "Azure Managed Grafana",
        "gcp": "Grafana on Compute Engine (no first-party Grafana)",
    },
    "logs": {
        "bill": "share",
        "aws": "CloudWatch agent",
        "azure": "Azure Monitor agent",
        "gcp": "Ops Agent",
    },
    "otel": {
        "bill": "share",
        "aws": "AWS Distro for OpenTelemetry",
        "azure": "Azure Monitor OpenTelemetry Distro",
        "gcp": "Ops Agent / OTel collector",
    },
    "fileshare": {
        "bill": "node",
        "aws": "EFS (the bytes are on the disk line; this is the server)",
        "azure": "Azure Files (the bytes are on the disk line; this is the server)",
        "gcp": "Filestore (the bytes are on the disk line; this is the server)",
    },
    "app": {
        "bill": "node",
        "aws": "Application on EC2",
        "azure": "Application on Virtual Machines",
        "gcp": "Application on Compute Engine",
    },
    "agent": {
        "bill": "share",
        "aws": "Process on the same EC2 instance",
        "azure": "Process on the same VM",
        "gcp": "Process on the same Compute Engine instance",
    },
}

# Host processes that are part of the platform and are not already a container.
HOST_UNITS = (
    "observe-digest.service",
    "grok-bot-observe.service",
    "twindash-exporter.service",
    "twindash-triage.service",
)


def get_json(url: str, timeout: float = 8):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def prom(query: str) -> list:
    url = PROM + "/api/v1/query?" + urllib.parse.urlencode({"query": query})
    try:
        body = get_json(url)
    except Exception:
        return []
    if body.get("status") != "success":
        return []
    return body["data"]["result"]


def scalar(query: str) -> float | None:
    rows = prom(query)
    if not rows:
        return None
    try:
        return float(rows[0]["value"][1])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def money(value: float) -> str:
    if value == 0:
        return "$0"
    if abs(value) >= 1:
        return f"${value:,.2f}"
    if abs(value) >= 0.01:
        return f"${value:,.4f}"
    return f"${value:,.6f}"


def gib(nbytes: float) -> str:
    return f"{nbytes / GiB:.1f} GiB"


def mem_text(nbytes: float) -> str:
    if nbytes <= 0:
        return "—"
    if nbytes < 0.1 * GiB:
        return f"{nbytes / (1024 ** 2):.0f} MiB"
    return f"{nbytes / GiB:.1f} GiB"


def role_of(service: str, name: str) -> str:
    haystack = f"{service} {name}".lower()
    # `db` is the fleet's name for Postgres. Don't let it swallow neo4j or redis.
    if service == "db" or "postgres" in haystack:
        return "postgres"
    for words, role in ROLES:
        if any(word in haystack for word in words):
            return role
    return "app"


def fit_vcpu(cpu_cores: float, mem_bytes: float) -> int:
    """Smallest step of the 16 vCPU / 64 GB shape: 4 GiB per vCPU, at least 1."""
    by_cpu = int(cpu_cores + 0.999) if cpu_cores > 1 else 1
    by_mem = int((mem_bytes / GiB) / 4 + 0.999) if mem_bytes > 0 else 1
    return max(1, min(16, max(by_cpu, by_mem)))


def main() -> int:
    prices = json.loads(PRICES_PATH.read_text())
    now = datetime.now(ZONE)
    hour_label = now.strftime("%Y-%m-%d %H:00 %Z")
    stamp = now.strftime("%Y-%m-%dT%H")

    node = prices["node"]
    gpu_price = prices["gpu"]
    vcpu = node["vcpu"]
    mem_total = scalar("xe_host_memory_total_bytes") or (node["memory_gib"] * GiB)
    cpu_pct = scalar("avg_over_time(xe_host_cpu_percent[1h])")
    mem_used = scalar("avg_over_time(xe_host_memory_used_bytes[1h])")
    point = cpu_pct is None or mem_used is None
    if cpu_pct is None:
        cpu_pct = scalar("xe_host_cpu_percent") or 0.0
    if mem_used is None:
        mem_used = scalar("xe_host_memory_used_bytes") or 0.0

    gpu_rows = prom("avg_over_time(xe_gpu_busy_percent[1h])") or prom("xe_gpu_busy_percent")
    power_rows = prom("avg_over_time(xe_gpu_power_watts[1h])") or prom("xe_gpu_power_watts")
    vram_rows = prom("avg_over_time(xe_gpu_vram_used_bytes[1h])") or prom("xe_gpu_vram_used_bytes")
    vram_total_rows = prom("xe_gpu_vram_total_bytes")
    # The discrete card is the one with a real framebuffer. The iGPU is tiny.
    def gpu_index() -> int:
        best, size = 0, 0.0
        for i, row in enumerate(vram_total_rows):
            try:
                n = float(row["value"][1])
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if n > size:
                best, size = i, n
        return best

    gi = gpu_index()

    def gpu_value(rows: list) -> float:
        if not rows:
            return 0.0
        row = rows[gi] if gi < len(rows) else rows[0]
        try:
            return float(row["value"][1])
        except (KeyError, IndexError, TypeError, ValueError):
            return 0.0

    gpu_busy = gpu_value(gpu_rows)
    gpu_watts = gpu_value(power_rows)
    gpu_vram = gpu_value(vram_rows)
    gpu_vram_total = gpu_value(vram_total_rows)

    rx = scalar("increase(xe_host_network_receive_bytes_total[1h])") or 0.0
    tx = scalar("increase(xe_host_network_transmit_bytes_total[1h])") or 0.0

    cpu_rate = {}
    for row in prom("rate(xe_container_cpu_seconds_total[1h])"):
        name = row.get("metric", {}).get("container")
        if name:
            cpu_rate[name] = float(row["value"][1])
    mem_avg = {}
    for row in prom("avg_over_time(xe_container_memory_bytes[1h])") or prom("xe_container_memory_bytes"):
        name = row.get("metric", {}).get("container")
        if name:
            mem_avg[name] = float(row["value"][1])

    try:
        live = get_json(LIVE + "/api/live/containers")
        containers = live.get("rows") or []
    except Exception:
        containers = []
    try:
        filesystems = get_json(LIVE + "/api/live/filesystems").get("rows") or []
    except Exception:
        filesystems = []
    try:
        disks = get_json(LIVE + "/api/live/disks").get("rows") or []
    except Exception:
        disks = []
    disk_kind = {row.get("disk"): (row.get("kind") or "") for row in disks}

    providers = ("aws", "azure", "gcp")

    def node_hour(provider: str) -> float:
        return node[provider]["usd_hour"]

    def gpu_hour(provider: str) -> float:
        return gpu_price[provider]["usd_hour"]

    def slice_hour(provider: str, steps: int) -> float:
        return node_hour(provider) * (steps / vcpu)

    # Disks: one line per physical disk, at the provisioned size a cloud volume would bill.
    used_on: dict[str, float] = {}
    mounts_on: dict[str, list[str]] = {}
    for fs in filesystems:
        disk = fs.get("disk")
        if not disk:
            continue
        used_on[disk] = used_on.get(disk, 0.0) + float(fs.get("used") or 0)
        mount = fs.get("mount")
        if mount and fs.get("configured"):
            mounts_on.setdefault(disk, []).append(mount)

    disk_lines = []
    disk_provisioned = {p: 0.0 for p in providers}
    disk_measured = {p: 0.0 for p in providers}
    rates = prices["disk_gib_month"]
    month_hours = prices["hours_per_month"]
    for row in disks:
        disk_name = row.get("disk")
        size = float(row.get("size") or 0)
        if not disk_name or size <= 0:
            continue
        kind = disk_kind.get(disk_name, "")
        media = "hdd" if "HDD" in kind.upper() else "ssd"
        used = min(used_on.get(disk_name, 0.0), size)
        gibs = size / GiB
        used_frac = used / size
        rate = rates[media]
        line = {
            "disk": disk_name,
            "mount": ", ".join(mounts_on.get(disk_name) or []),
            "model": row.get("model") or kind,
            "media": media,
            "gib": round(gibs, 1),
            "used_pct": round(used_frac * 100, 1),
            "products": {},
        }
        for provider in providers:
            hourly = gibs * rate[provider] / month_hours
            disk_provisioned[provider] += hourly
            disk_measured[provider] += hourly * used_frac
            line["products"][provider] = {
                "sku": rate[f"{provider}_sku"],
                "usd_hour": hourly,
            }
        disk_lines.append(line)

    # Containers.
    gpu_claimed = False
    container_lines = []
    replacement = {p: 0.0 for p in providers}
    measured_containers = {p: 0.0 for p in providers}
    for row in containers:
        name = row.get("name") or ""
        service = (row.get("service") or "").lower()
        state = row.get("state") or ""
        running = state == "running"
        role = role_of(service, name)
        product = PRODUCTS[role]
        cores = cpu_rate.get(name, 0.0) if running else 0.0
        mem = mem_avg.get(name, float(row.get("mem") or 0)) if running else 0.0
        share = 0.0
        if running and mem_total:
            share = max(cores / vcpu, mem / mem_total)
        steps = fit_vcpu(cores, mem) if running else 0
        line = {
            "name": name,
            "project": row.get("project") or "",
            "service": row.get("service") or "",
            "image": row.get("image") or "",
            "state": state,
            "role": role,
            "cpu_cores": round(cores, 4),
            "mem_bytes": int(mem),
            "vram_bytes": int(row.get("vram") or 0),
            "products": {},
        }
        for provider in providers:
            measured = share * node_hour(provider)
            if product["bill"] == "gpu":
                provisioned = gpu_hour(provider) if running and not gpu_claimed else 0.0
            elif product["bill"] == "node" and running:
                provisioned = slice_hour(provider, steps)
            else:
                provisioned = 0.0
            measured_containers[provider] += measured
            replacement[provider] += provisioned
            line["products"][provider] = {
                "solution": product[provider],
                "usd_hour_measured": measured,
                "usd_hour_provisioned": provisioned,
            }
        if product["bill"] == "gpu" and running:
            gpu_claimed = True
        line["vcpu_step"] = steps
        container_lines.append(line)

    # Host units that are not containers.
    host_lines = []
    for unit in HOST_UNITS:
        pid = unit_pid(unit)
        rss = rss_bytes(pid)
        share = (rss / mem_total) if (pid and mem_total) else 0.0
        product = PRODUCTS["agent"]
        line = {"unit": unit, "pid": pid, "mem_bytes": rss, "products": {}}
        for provider in providers:
            measured = share * node_hour(provider)
            measured_containers[provider] += measured
            line["products"][provider] = {
                "solution": product[provider],
                "usd_hour_measured": measured,
                "usd_hour_provisioned": 0.0,
            }
        host_lines.append(line)

    capacity = {}
    measured_host = {}
    mem_frac = (mem_used / mem_total) if mem_total else 0
    use_frac = max(cpu_pct / 100.0, mem_frac)
    gpu_frac = gpu_busy / 100.0
    for provider in providers:
        capacity[provider] = node_hour(provider) + gpu_hour(provider) + disk_provisioned[provider]
        measured_host[provider] = (
            use_frac * node_hour(provider)
            + gpu_frac * gpu_hour(provider)
            + disk_measured[provider]
        )

    models = local_models(now, gpu_watts, prices)
    running_n = sum(1 for line in container_lines if line["state"] == "running")
    stopped_n = len(container_lines) - running_n
    busiest = max(container_lines, key=lambda line: line["cpu_cores"], default=None)

    previous = load_previous(stamp)
    report = {
        "schema": "xe-meter/v1",
        "machine": "xe",
        "hour": hour_label,
        "generated": now.isoformat(timespec="seconds"),
        "sample": "point" if point else "hour-average",
        "prices_as_of": prices["as_of"],
        "regions": prices["regions"],
        "basis": prices["basis"],
        "host": {
            "cpu_pct": round(cpu_pct, 2),
            "mem_used_bytes": int(mem_used),
            "mem_total_bytes": int(mem_total),
            "gpu_busy_pct": round(gpu_busy, 2),
            "gpu_watts": round(gpu_watts, 1),
            "gpu_vram_bytes": int(gpu_vram),
            "gpu_vram_total_bytes": int(gpu_vram_total),
            "net_rx_bytes": int(rx),
            "net_tx_bytes": int(tx),
        },
        "node": {p: {"sku": node[p]["sku"], "product": node[p]["product"], "usd_hour": node_hour(p)} for p in providers},
        "gpu": {p: {"sku": gpu_price[p]["sku"], "product": gpu_price[p]["product"], "usd_hour": gpu_hour(p)} for p in providers},
        "gpu_note": gpu_price["note"],
        "disks": disk_lines,
        "containers": container_lines,
        "host_units": host_lines,
        "totals": {
            "capacity_usd_hour": capacity,
            "measured_usd_hour": measured_host,
            "replacement_usd_hour": replacement,
            "container_measured_usd_hour": measured_containers,
        },
        "counts": {"containers": len(container_lines), "running": running_n, "stopped": stopped_n},
        "models": models,
    }
    if previous:
        report["previous_hour"] = previous.get("hour")
        report["previous_capacity_usd_hour"] = previous.get("totals", {}).get("capacity_usd_hour")

    REPORTS.mkdir(parents=True, exist_ok=True)
    json_path = REPORTS / f"{stamp}.json"
    md_path = REPORTS / f"{stamp}.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n")
    text = render(report, prices)
    md_path.write_text(text)
    (REPORTS / "latest.md").write_text(text)
    (REPORTS / "latest.json").write_text(json_path.read_text())
    prune()
    print(md_path)
    return 0


def latest() -> dict | None:
    """The last report the timer or a refresh wrote. None when this machine has not run one."""
    path = REPORTS / "latest.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def current(refresh: bool = False) -> dict:
    """The latest report, or a new one when refresh is set or none exists yet."""
    if not refresh:
        doc = latest()
        if doc:
            return doc
    main()
    doc = latest()
    if not doc:
        raise RuntimeError("the xe meter wrote no report")
    return doc


def unit_pid(unit: str) -> int:
    try:
        out = subprocess.run(
            ["systemctl", "--user", "show", unit, "-p", "MainPID", "--value"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return int(out.stdout.strip() or "0")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def rss_bytes(pid: int) -> int:
    if not pid:
        return 0
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, IndexError, ValueError):
        return 0
    return 0


def ollama_log_path() -> Path | None:
    try:
        out = subprocess.run(
            ["podman", "inspect", "ollama", "--format", "{{.HostConfig.LogConfig.Path}}"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    path = Path(out.stdout.strip())
    return path if path.is_file() else None


def loaded_models() -> list[str]:
    try:
        body = get_json("http://127.0.0.1:11434/api/ps")
    except Exception:
        return []
    return [row.get("name") or "" for row in body.get("models") or [] if row.get("name")]


def parse_stamp(text: str) -> datetime | None:
    match = STAMP.match(text)
    if not match:
        return None
    frac = (match.group(2) or "0")[:6].ljust(6, "0")
    try:
        return datetime.fromisoformat(f"{match.group(1)}.{frac}{match.group(3)}")
    except ValueError:
        return None


def recent_log_lines(path: Path, start: datetime) -> list[bytes]:
    """Lines whose timestamp is at or after start, read from the end of the file."""
    chunk = 1024 * 1024
    collected: list[bytes] = []
    with path.open("rb") as handle:
        handle.seek(0, 2)
        pos = handle.tell()
        pending = b""
        found_old = False
        while pos > 0 and not found_old:
            take = min(chunk, pos)
            pos -= take
            handle.seek(pos)
            block = handle.read(take) + pending
            pending = b""
            parts = block.split(b"\n")
            if pos > 0:
                pending = parts[0]
                parts = parts[1:]
            for line in reversed(parts):
                if not line:
                    continue
                when = parse_stamp(line.split(b" ", 1)[0].decode("ascii", "ignore"))
                if when is None:
                    continue
                if when < start:
                    found_old = True
                    break
                collected.append(line)
        if pos == 0 and pending and not found_old:
            collected.append(pending)
    collected.reverse()
    return collected


def count_tokens(lines: list[bytes]) -> dict:
    """Sum prompt and completion tokens from Ollama timing lines. Nothing else in the line is kept."""
    prompt = completion = 0
    prompt_ms = eval_ms = 0.0
    calls = 0
    for raw in lines:
        match = TIMING.search(raw.decode("utf-8", "replace"))
        if not match:
            continue
        milliseconds = float(match.group(2))
        tokens = int(match.group(3))
        if match.group(1) == "prompt eval":
            prompt += tokens
            prompt_ms += milliseconds
        else:
            completion += tokens
            eval_ms += milliseconds
            calls += 1
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "prompt_ms": prompt_ms,
        "eval_ms": eval_ms,
        "calls": calls,
    }


def local_models(now: datetime, gpu_watts: float, prices: dict) -> dict:
    """Tokens Ollama evaluated in the last hour, priced as electricity and as three API bills."""
    card = prices["tokens"]
    start = now - timedelta(hours=1)
    path = ollama_log_path()
    counted = count_tokens(recent_log_lines(path, start) if path is not None else [])
    prompt = counted["prompt_tokens"]
    completion = counted["completion_tokens"]
    prompt_ms = counted["prompt_ms"]
    eval_ms = counted["eval_ms"]
    calls = counted["calls"]
    seconds = (prompt_ms + eval_ms) / 1000
    watts = gpu_watts if gpu_watts > 0 else 250.0
    kwh = seconds / 3600 * (watts / 1000)
    local_usd = kwh * card["usd_per_kwh"]

    def cost(rate: dict) -> float:
        return prompt / 1e6 * rate["input_per_mtok"] + completion / 1e6 * rate["output_per_mtok"]

    def side(group: str) -> dict:
        return {
            name: {**rate, "usd": cost(rate)}
            for name, rate in card[group].items()
        }

    return {
        "source": str(path) if path else "",
        "loaded": loaded_models(),
        "calls": calls,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "eval_seconds": round(seconds, 1),
        "gpu_watts": round(watts, 1),
        "kwh": kwh,
        "local_usd": local_usd,
        "peers": side("peers"),
        "coding": side("coding"),
    }


def load_previous(stamp: str) -> dict | None:
    files = sorted(REPORTS.glob("20*.json"))
    files = [path for path in files if path.stem != stamp and path.stem != "latest"]
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text())
    except (OSError, json.JSONDecodeError):
        return None


def prune() -> None:
    cutoff = time.time() - KEEP_DAYS * 86400
    for path in REPORTS.glob("20*"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def render(report: dict, prices: dict) -> str:
    host = report["host"]
    providers = ("aws", "azure", "gcp")
    names = {"aws": "AWS", "azure": "Azure", "gcp": "GCP"}
    regions = report["regions"]
    totals = report["totals"]
    cap = totals["capacity_usd_hour"]
    measured = totals["measured_usd_hour"]
    repl = totals["replacement_usd_hour"]
    cheapest = min(providers, key=lambda p: cap[p])
    lines = []
    add = lines.append
    add(f"# xe hourly meter — {report['hour']}")
    add("")
    add(report["basis"])
    add(f"Sample: {report['sample']} from Prometheus on :9091 and the twindash inventory on :9105.")
    add("Regions: " + ", ".join(f"{names[p]} {regions[p]}" for p in providers) + ".")
    add("")
    add("The capacity bill is what it costs to leave this machine's shape powered on. The replacement bill is what the running databases, the app containers, and Ollama would cost as their own products. Those two bills are alternatives. Adding them double-counts the same machine.")
    add("")
    add("## This hour")
    add("")
    mem_pct = 100 * host["mem_used_bytes"] / host["mem_total_bytes"] if host["mem_total_bytes"] else 0
    add(f"CPU {host['cpu_pct']:.1f}% of 16 cores. Memory {gib(host['mem_used_bytes'])} of {gib(host['mem_total_bytes'])} ({mem_pct:.0f}%).")
    if host["gpu_vram_total_bytes"]:
        vram_pct = 100 * host["gpu_vram_bytes"] / host["gpu_vram_total_bytes"]
        add(f"RX 9070 XT busy {host['gpu_busy_pct']:.0f}%, {host['gpu_watts']:.0f} W, VRAM {gib(host['gpu_vram_bytes'])} of {gib(host['gpu_vram_total_bytes'])} ({vram_pct:.0f}%). The busy figure is the whole card, which the desktop shares with Ollama.")
    add(f"Network {host['net_rx_bytes'] / GiB:.2f} GiB in, {host['net_tx_bytes'] / GiB:.2f} GiB out. Egress is not priced; the first 100 GiB of cloud egress is free and this NIC is on the LAN.")
    add(f"Containers: {report['counts']['running']} running, {report['counts']['stopped']} stopped. Stopped containers are listed and cost nothing this hour.")
    add("")
    add("## Capacity bill")
    add("")
    add("| Resource | AWS | Azure | GCP |")
    add("| --- | --- | --- | --- |")
    node = report["node"]
    gpu = report["gpu"]
    add("| " + " | ".join([
        "Compute, 16 vCPU / 64 GiB, powered on",
        f"{node['aws']['sku']} {money(node['aws']['usd_hour'])}/hr",
        f"{node['azure']['sku']} {money(node['azure']['usd_hour'])}/hr",
        f"{node['gcp']['sku']} {money(node['gcp']['usd_hour'])}/hr",
    ]) + " |")
    add("| " + " | ".join([
        "GPU, nearest 16 GB accelerator, powered on",
        f"{gpu['aws']['sku']} {money(gpu['aws']['usd_hour'])}/hr",
        f"{gpu['azure']['sku']} {money(gpu['azure']['usd_hour'])}/hr",
        f"{gpu['gcp']['sku']} {money(gpu['gcp']['usd_hour'])}/hr",
    ]) + " |")
    for disk in report["disks"]:
        cells = [f"{disk['disk']} {disk['media'].upper()} {disk['gib']} GiB ({disk['used_pct']}% used) {disk['mount']}"]
        for provider in providers:
            item = disk["products"][provider]
            cells.append(f"{item['sku']} {money(item['usd_hour'])}/hr")
        add("| " + " | ".join(cells) + " |")
    add("| " + " | ".join(
        ["**Powered on, this hour**"] + [f"**{money(cap[p])}**" for p in providers]
    ) + " |")
    add("| " + " | ".join(
        ["Same shape, 730-hour month"] + [f"{money(cap[p] * prices['hours_per_month'])}" for p in providers]
    ) + " |")
    add("| " + " | ".join(
        ["Measured use of that capacity"] + [f"{money(measured[p])}" for p in providers]
    ) + " |")
    add("")
    add(report["gpu_note"])
    add("")
    add(f"Cheapest place to rent this shape on list price: {names[cheapest]} at {money(cap[cheapest])}/hr.")
    if report["disks"]:
        biggest = max(report["disks"], key=lambda disk: disk["products"]["aws"]["usd_hour"])
        add(f"Largest line: {biggest['disk']} {biggest['model']}, {biggest['gib']} GiB {biggest['media'].upper()} at {biggest['used_pct']}% used. A cloud disk bills the provisioned size, so the empty space is still on the invoice.")
    idle = {p: cap[p] - measured[p] for p in providers}
    add("Idle capacity (powered-on price minus measured CPU, memory, GPU busy, and disk used): "
        + ", ".join(f"{names[p]} {money(idle[p])}" for p in providers) + ".")
    if report.get("previous_capacity_usd_hour"):
        prev = report["previous_capacity_usd_hour"]
        add("Capacity bill versus " + report.get("previous_hour", "the previous report") + ": "
            + ", ".join(f"{names[p]} {money(cap[p] - prev.get(p, cap[p]))}" for p in providers) + ".")
    add("")
    add("## Containers")
    add("")
    add("Measured is this container's share of the node (the larger of its CPU share and its memory share) times the node price. Provisioned is the smallest step of that node that would hold it, one vCPU and 4 GiB, and it is what the replacement bill counts. Sidecars (metrics, logs, dashboards, the collector) have no provisioned price: a cloud bill folds them into the node.")
    add("")
    add("| Container | State | CPU | Memory | AWS | Azure | GCP |")
    add("| --- | --- | --- | --- | --- | --- | --- |")
    ordered = sorted(report["containers"], key=lambda line: (line["state"] != "running", -line["products"]["aws"]["usd_hour_provisioned"], -line["cpu_cores"]))
    for line in ordered:
        mem = mem_text(line["mem_bytes"])
        cpu = f"{line['cpu_cores']:.2f}" if line["state"] == "running" else "—"
        cells = [f"{line['name']}", line["state"], cpu, mem]
        for provider in providers:
            item = line["products"][provider]
            if line["state"] != "running":
                cells.append(f"{item['solution']} $0")
            elif item["usd_hour_provisioned"]:
                cells.append(f"{item['solution']} {money(item['usd_hour_provisioned'])}/hr")
            else:
                cells.append(f"{item['solution']} measured {money(item['usd_hour_measured'])}")
        add("| " + " | ".join(cells) + " |")
    add("")
    add("## Host services")
    add("")
    add("These run on the host, not as a container. Their memory is a measured share of the node. They are not a second instance.")
    add("")
    add("| Unit | Memory | AWS | Azure | GCP |")
    add("| --- | --- | --- | --- | --- |")
    for line in report["host_units"]:
        cells = [line["unit"], mem_text(line["mem_bytes"])]
        for provider in providers:
            item = line["products"][provider]
            cells.append(f"{item['solution']} {money(item['usd_hour_measured'])}")
        add("| " + " | ".join(cells) + " |")
    add("")
    add("## Replacement bill")
    add("")
    add("Running primary services only, plus nothing for sidecars. Ollama takes the GPU instance. This replaces the capacity bill; it does not add to it. Disks stay on the capacity bill because every cloud bills them separately and the services share them.")
    add("")
    add("| | AWS | Azure | GCP |")
    add("| --- | --- | --- | --- |")
    add("| " + " | ".join(["**Replacement, this hour**"] + [f"**{money(repl[p])}**" for p in providers]) + " |")
    add("| " + " | ".join(["Same services, 730-hour month"] + [money(repl[p] * prices["hours_per_month"]) for p in providers]) + " |")
    add("")
    add(render_models(report, prices))
    return "\n".join(lines) + "\n"


def render_models(report: dict, prices: dict) -> str:
    models = report.get("models") or {}
    card = prices["tokens"]
    prompt = models.get("prompt_tokens") or 0
    completion = models.get("completion_tokens") or 0
    loaded = ", ".join(models.get("loaded") or []) or "none loaded at report time"
    lines = ["## Local models", ""]
    add = lines.append
    add(card["note"])
    add("")
    if not models.get("source"):
        add("Ollama's request log was not readable, so this hour has no token count.")
        add("")
        return "\n".join(lines)
    add(f"Ollama log, last hour. Loaded now: {loaded}. The log does not name the model on each call, so every call in the hour is one pool.")
    add(f"{models.get('calls', 0)} generations. Prompt {prompt:,} tokens, completion {completion:,} tokens, {models.get('eval_seconds', 0)} seconds of evaluation.")
    add(card["kwh_note"])
    add(f"Electricity for those seconds at {models.get('gpu_watts', 0):.0f} W: {models.get('kwh', 0):.4f} kWh, {money(models.get('local_usd') or 0)}.")
    add("That electricity is the marginal cost of the tokens. The GPU instance on the capacity bill is the cost of leaving the card powered on, and it is not added again here.")
    add("")
    add("| Same tokens priced as | Anthropic | OpenAI | xAI |")
    add("| --- | --- | --- | --- |")
    for group, label in (("peers", "Peer of an 8B model"), ("coding", "Coding model")):
        cells = [label]
        for vendor in ("anthropic", "openai", "xai"):
            rate = models[group][vendor]
            cells.append(f"{rate['model']} {money(rate['usd'])}")
        add("| " + " | ".join(cells) + " |")
    add("")
    add(f"Local electricity this hour: {money(models.get('local_usd') or 0)}.")
    add("")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
