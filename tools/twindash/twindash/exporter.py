"""The exporter: samples the machine and serves it twice, on <exporter.listen>:<exporter.port>.

  /metrics            Prometheus text format — the history both UIs graph
  /api/live           the feed names
  /api/live/<feed>    one live feed as JSON: {"time", "machine", "rows": [...], …} — the rows both UIs show as
                      tables (Grafana through the Infinity datasource, the terminal over plain HTTP)
  /api/info           machine name, metric prefix, feeds

Metrics (<p> = machine.prefix), all stdlib, no root:
  <p>_host_*        cpu %, load, memory, swap, temperatures, mounts, NIC bytes, uptime, failed units
  <p>_gpu_*         every DRM card: busy %, VRAM, GTT, temperatures, power, fan, clocks (sysfs, no ROCm needed);
                    <p>_gpu_process_* per process name from fdinfo: VRAM, GTT, gfx/compute engine seconds
  <p>_container_*   per container from cgroup v2 and /proc: cpu seconds, memory, VRAM (dmem), pids, its netns bytes,
                    log lines and error lines, state and health
  <p>_app_*         each matched application's own numbers ([[apps]] in the machine file)
  <p>_net_*         what node_exporter can't see: ICMP latency/loss and lookup time, the rootless netns, TCP bytes per
                    loopback service and per process off the machine, connections by scope, every LAN-facing listener
                    with its firewall verdict, LAN neighbours, failed connects and established resets
  <p>_check_level   the health verdicts (0 ok, 1 warn, 2 crit), the same lines the checks feed carries
  <p>_agents_*      AI agents ([agents]): agent processes, sessions by state, hook events and tool calls (Agents Observe),
                    the local LLM's loaded models
  <p>_llm_*         every request the ollama containers served, by client, model and endpoint: requests, tokens, time to
                    answer, time waited, slots running, models in VRAM (collectors/llm.py says how a client is told)
  <p>_journal_lines_total, <p>_steam_*, <p>_exporter_*
node_exporter covers the rest of the host (per-core CPU, PSI, disk I/O, filesystems, interfaces, tcp/udp, conntrack).
"""
from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .collectors.agents import Agents
from .collectors.apps import Probes
from .collectors.containers import Inventory, JournalTail
from .collectors.crashes import Crashes
from .collectors.gpu import Gpus
from .collectors.host import Host
from .collectors.journal import Journal
from .collectors.net import Net, ephemeral, exposure
from .collectors.steam import steam
from .collectors.storage import Storage
from .util import CRIT, OK, WARN, gib, level, log_error, mem, rate, read, temps, hwmon

FEEDS = ("checks", "containers", "gpus", "gpu_procs", "interfaces", "latency", "listeners", "connections",
         "loopback", "tcp", "journal", "filesystems", "disks", "space", "games", "crashes",
         "agent_sessions", "agent_events", "agent_procs", "agent_judgments", "llm_requests", "llm_models")


LLM_HELP = {
    "requests_total": "requests that ran a model, by who asked, model and endpoint",
    "requests_running": "requests a model is working on now",
    "request_seconds_total": "time from request to answer",
    "wait_seconds_total": "of that, before the model began: loading it, or another request first",
    "generate_seconds_total": "time spent writing output; output tokens / this = tokens per second",
    "tokens_total": "prompt (read), cached (reused from the last prompt) and output tokens",
}


class Registry:
    """Collects samples and renders the Prometheus text format; every name gets the machine's prefix."""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.metrics: dict[str, tuple[str, str, list[tuple[dict, float]]]] = {}

    def add(self, name: str, value, labels: dict | None = None, help_: str = "") -> None:
        if value is None:
            return
        try:
            value = float(value)
        except (TypeError, ValueError):
            return
        if math.isnan(value):
            return
        name = f"{self.prefix}_{name}"
        kind = "counter" if name.endswith("_total") else "gauge"
        entry = self.metrics.setdefault(name, (kind, help_, []))
        if help_ and not entry[1]:
            entry = self.metrics[name] = (kind, help_, entry[2])
        entry[2].append((labels or {}, value))

    def render(self) -> str:
        out = []
        for name, (kind, help_, samples) in sorted(self.metrics.items()):
            if help_:
                out.append(f"# HELP {name} {help_}")
            out.append(f"# TYPE {name} {kind}")
            for labels, value in samples:
                lbl = ",".join(f'{k}="{esc(v)}"' for k, v in labels.items())
                out.append(f"{name}{{{lbl}}} {value:g}" if lbl else f"{name} {value:g}")
        return "\n".join(out) + "\n"


def esc(v) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def clean(o):
    """JSON-safe: NaN and infinities become null (the Infinity datasource and browsers reject them)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


class Exporter:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        m, e = cfg["machine"], cfg["exporter"]
        self.name, self.prefix = m["name"], m["prefix"]
        self.fast, self.slow_every, self.net_every = float(e["fast"]), float(e["slow"]), float(e["net_slow"])
        self.errors: dict[str, int] = {}
        self.host = Host(cfg)
        self.errors["host"] = 0
        self.gpus = self.inv = self.probes = self.net = self.journal = None
        if cfg["gpu"].get("enabled"):
            self.gpus = Gpus(cfg)
            self.errors["gpu"] = 0
        if cfg["containers"].get("enabled"):
            self.inv = Inventory(cfg["containers"]["runtime"])
            self.probes = Probes(self.inv, cfg)
            self.errors.update(containers=0, apps=0)
            self.guard("containers", self.inv.refresh)
            self.guard("apps", self.probes.attach)
            if any(e["kind"] == "ollama" for e in self.probes.entries):
                self.probes.llm.start()
            if cfg["containers"].get("logs", True):
                JournalTail(self.inv, self.probes.hooks).start()
        if cfg["net"].get("enabled"):
            self.errors["net"] = 0
            self.net = self.guard("net", Net, cfg)
        if cfg["journal"].get("enabled"):
            self.journal = Journal(cfg)
            self.journal.start()
        self.crashes = None
        if cfg["crashes"].get("enabled"):
            self.crashes = Crashes(cfg)
            self.crashes.start()
        self.agents = None
        if cfg["agents"].get("enabled"):
            self.agents = Agents(cfg)
            self.agents.start()
        self.storage = None
        if cfg["storage"].get("enabled"):
            self.storage = Storage(cfg)
            self.errors["storage"] = 0
            self.guard("storage", self.storage.sample_fs)
        self.steam_on = bool(cfg["steam"].get("enabled"))
        if self.steam_on:
            self.errors["steam"] = 0
        self.steam: dict | None = None
        self.ctrs: list = []          # the containers of the last tick, sorted for the feeds

    def guard(self, name: str, fn, *args):
        """One collector's failure must not stop the others: log it, count it, carry on."""
        try:
            return fn(*args)
        except Exception:  # noqa: BLE001
            log_error(f"exporter {name}")
            self.errors[name] = self.errors.get(name, 0) + 1
            return None

    # -- loops -------------------------------------------------------------------------------------------
    def tick_fast(self) -> None:
        if self.inv:
            self.guard("containers", self.tick_containers)
        self.guard("host", self.host.sample)
        if self.gpus:
            self.guard("gpu", self.gpus.sample)
        if self.net:
            self.guard("net", self.net.tick)
        if self.probes:
            self.guard("llm", self.probes.tick_llm)

    def tick_containers(self) -> None:
        ctrs = self.inv.sorted()
        for c in ctrs:
            c.sample(self.probes.hooks)
        self.ctrs = ctrs

    def tick_slow(self) -> None:
        if self.inv:
            self.guard("containers", self.inv.refresh)
            self.guard("apps", self.probes.refresh)
        self.guard("host", self.host.slow)
        if self.storage:
            self.guard("storage", self.storage.sample_fs)
        if self.steam_on:
            self.steam = self.guard("steam", steam, self.cfg["steam"].get("libraries") or [])

    def fast_loop(self) -> None:
        while True:
            t = time.monotonic()
            self.tick_fast()
            time.sleep(max(1.0, self.fast - (time.monotonic() - t)))

    def slow_loop(self) -> None:
        first = True
        while True:
            t = time.monotonic()
            self.tick_slow()
            # the second probe comes early so the counter-based rates show within seconds, not after `slow`
            time.sleep(max(1.0, (3.0 if first else self.slow_every) - (time.monotonic() - t)))
            first = False

    def net_loop(self) -> None:
        while True:
            time.sleep(self.net_every)
            self.guard("net", self.net.slow)

    def start(self) -> None:
        if self.storage:
            self.storage.start()
        for fn in (self.fast_loop, self.slow_loop) + ((self.net_loop,) if self.net else ()):
            threading.Thread(target=fn, daemon=True).start()

    def warm(self, scan: bool = False) -> None:
        """One sampling window, for --once and --feed: prime the counters and probes, wait, sample again."""
        self.tick_fast()
        self.tick_slow()
        if self.storage:
            for fn in (self.storage.smart, self.storage.containers, self.storage.steam_games) + ((self.storage.scan,) if scan else ()):
                self.guard("storage", fn)
        time.sleep(2.5)
        self.tick_fast()
        self.tick_slow()

    # -- health verdicts ---------------------------------------------------------------------------------
    def checks(self) -> list[tuple[str, str, int, str]]:
        """(check, metric label, level, text), in display order."""
        out: list[tuple[str, str, int, str]] = []
        hc, h = self.cfg["host"], self.host.cur
        if h:
            cpu, ncpu, ld = h["cpu"], h["ncpu"], h["load"]
            ct, t = hc["cpu_temp"], h["temps"]
            sensor = ct.get("sensor", "")
            hot = t.get(sensor) if sensor else None
            gp = ct.get("group_prefix", "")
            grp = "/".join(f"{v:.0f}" for k, v in t.items() if gp and k.startswith(gp))
            gname = (gp[1:] if gp.startswith("T") else gp).lower()
            lw, lc = hc["load_per_cpu"]
            lv = max(level(hot, ct.get("warn", 85), ct.get("crit", 95)), level(ld[0] / ncpu, lw, lc))
            out.append(("cpu", "cpu", lv, (f"{cpu:3.0f}%" if cpu is not None else "  …") +
                        f"  load {ld[0]:.2f} {ld[1]:.2f} {ld[2]:.2f}/{ncpu}" +
                        (f"  {sensor} {hot:.0f}°C" if hot is not None else "") + (f"  {gname} {grp}°C" if grp else "")))

            mi = h["mem"]
            total = mi.get("MemTotal") or 1
            used = total - mi.get("MemAvailable", 0)
            pct = 100 * used / total
            stot = mi.get("SwapTotal", 0)
            sw = stot - mi.get("SwapFree", 0)
            swname = "zram" if Path("/sys/block/zram0").exists() else "swap"
            lv = level(pct, *hc["memory"])
            if stot:
                lv = max(lv, level(100 * sw / stot, *hc["swap"]))
            out.append(("memory", "memory", lv, f"{gib(used)}/{gib(total)} ({pct:.0f}%)" +
                        (f"  {swname} {gib(sw)}/{gib(stot)}" if stot else f"  no {swname}")))

        if self.gpus:
            g = self.cfg["gpu"]
            for c in self.gpus.cards:
                t = c["temps"]
                hot = t.get("junction")
                vram = 100 * c["vram_used"] / c["vram_total"] if c["vram_used"] is not None else None
                tt = "/".join(f"{t[k]:.0f}" for k in ("edge", "junction", "mem") if k in t)
                out.append(("gpu", f"gpu:{c['gpu']}", max(level(hot, *g["hot"]), level(vram, *g["vram"])),
                            f"{c['gpu']} {c['busy'] or 0:.0f}%  vram {gib(c['vram_used'])}/{gib(c['vram_total'])}" +
                            (f"  {tt}°C" if tt else "") +
                            (f"  {c['power']:.0f}W" if c["power"] is not None else "") +
                            (f"  fan {c['fan']:.0f}" if c["fan"] else "")))

        if h:
            for m in hc["mounts"]:
                path = m["path"]
                v = h["mounts"].get(path)
                if v is None:
                    out.append(("disk", f"disk:{path}", CRIT, f"{path} not mounted"))
                    continue
                total, used_b = v
                p = 100 * used_b / total if total else 0
                out.append(("disk", f"disk:{path}", level(p, m.get("warn", 85), m.get("crit", 95)),
                            f"{path:<14} {gib(used_b)}/{gib(total)} {p:.0f}%"))

            dt = hc.get("disk_temp") or {}
            if dt.get("chip"):
                v = h["temps"].get(f"{dt['chip']}/{dt.get('sensor', '')}")
                if v is None:
                    v = temps(hwmon(dt["chip"])).get(dt.get("sensor", ""))
                if v is not None:
                    out.append((dt["chip"], dt["chip"], level(v, dt.get("warn", 70), dt.get("crit", 80)), f"{v:.0f}°C"))

            nic = h["nic"]
            if not nic:
                out.append(("net", "net", CRIT, "no default route"))
            else:
                speed = read(f"/sys/class/net/{nic}/speed")
                up = read(f"/sys/class/net/{nic}/operstate") == "up"
                io = h["nic_rates"].get(nic)
                out.append(("net", "net", OK if up else CRIT,
                            f"{nic} {'up' if up else 'DOWN'}" +
                            (f" {int(speed) / 1000:g} Gb/s" if speed.isdigit() else "") +
                            (f"  ↓ {rate(io[0])}  ↑ {rate(io[1])}" if io else "")))

        if self.storage:
            with self.storage.lock:
                disks = list(self.storage.disks)
            for d in disks:
                wl, wtext, _, _ = self.storage.write_verdict(d["disk"])
                out.append(("drive", f"drive:{d['disk']}", max(d["level"], wl),
                            f"{d['disk']:<8} {d['model'][:22]:<22} {d['summary']}" + (f" · {wtext}" if wtext else "") +
                            (f"  ⚠ {d['health']}" if d["health"] != "ok" else "")))

        if self.steam_on and self.steam is not None:
            st = self.steam
            out.append(("steam", "steam", OK, ("running" if st["client"] else "not running") +
                        (f" · playing {', '.join(st['games'])}" if st["games"] else "")))

        if self.probes:
            for name in self.cfg["checks"].get("apps") or []:
                ids = [cid for cid, e in self.probes.matched.items() if e.get("name") == name]
                if not ids:
                    out.append((name, f"app:{name}", WARN, "no container matched"))
                    continue
                c = self.inv.ctrs.get(ids[0])
                app = self.probes.apps.get(ids[0])
                if c and c.state != "running":
                    out.append((name, f"app:{name}", CRIT, f"{c.name} {c.state}"))
                elif app:
                    out.append((name, f"app:{name}", app.level, app.long))
                else:
                    out.append((name, f"app:{name}", OK, "probing…"))

        if self.inv:
            if self.inv.error:
                out.append(("stack", "stack", WARN, self.inv.error))
            else:
                ctrs = list(self.inv.ctrs.values())
                running = [c for c in ctrs if c.state == "running"]
                sick = sorted(c.name for c in ctrs if "unhealthy" in c.status)
                crashed = sorted(c.name for c in ctrs if c.state == "exited" and c.exit_code)
                out.append(("stack", "stack", WARN if sick or crashed else OK, f"{len(running)}/{len(ctrs)} running" +
                            (f" · unhealthy {', '.join(sick)}" if sick else "") +
                            (f" · crashed {', '.join(crashed)}" if crashed else "")))

        if self.crashes:
            lv, text = self.crashes.verdict()
            out.append(("crashes", "crashes", lv, text))

        if self.agents:
            lv, text = self.agents.summary()
            out.append(("agents", "agents", lv, text))

        if self.cfg["host"].get("units", True):
            failed = self.host.failed
            if failed is None:
                out.append(("units", "units", OK, "checking…"))
            else:
                out.append(("units", "units", WARN if failed else OK, ", ".join(failed) if failed else "no failed units"))
        return out

    # -- live feeds --------------------------------------------------------------------------------------
    def feed(self, name: str) -> dict | None:
        if name not in FEEDS:
            return None
        body: dict = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "machine": self.name, "rows": []}
        fn = getattr(self, f"feed_{name}")
        try:
            fn(body)
        except Exception as e:  # noqa: BLE001
            log_error(f"exporter feed {name}")
            body["error"] = f"{type(e).__name__}: {e}"
        return clean(body)

    def feed_checks(self, body: dict) -> None:
        body["title"] = self.host.header()
        body["rows"] = [{"check": c, "level": lv, "text": t} for c, _, lv, t in self.checks()]

    def feed_containers(self, body: dict) -> None:
        if not self.inv:
            return
        body["error"] = self.inv.error or None
        rows = []
        for c in list(self.ctrs):
            cur = c.cur
            app = self.probes.apps.get(c.id)
            rows.append({"name": c.name, "project": c.project, "service": c.service, "image": c.image,
                         "state": c.state, "status": c.status, "level": c.health(),
                         "cpu": cur.get("cpu"), "mem": cur.get("mem"), "mem_pct": cur.get("mem_pct"),
                         "rx": cur.get("rx"), "tx": cur.get("tx"), "net_note": "host network" if cur.get("host_net") else "",
                         "log": cur.get("log"), "err": cur.get("err"), "pids": cur.get("pids"), "vram": cur.get("vram"),
                         "app": app.long if app else "", "app_short": app.short if app else "",
                         "app_level": app.level if app else None})
        body["rows"] = rows
        running = [r for r in rows if r["state"] == "running"]
        cpu = sum(r["cpu"] or 0 for r in running)
        m = sum(r["mem"] or 0 for r in running)
        rx, tx = sum(r["rx"] or 0 for r in running), sum(r["tx"] or 0 for r in running)
        body["title"] = (f"containers {len(running)}/{len(rows)} running · Σcpu {cpu:.0f}% · Σmem {mem(m)} · "
                         f"↓{rate(rx)} ↑{rate(tx)}")

    def feed_gpus(self, body: dict) -> None:
        if not self.gpus:
            return
        g = self.cfg["gpu"]
        rows = []
        for c in self.gpus.cards:
            t = c["temps"]
            vram = 100 * c["vram_used"] / c["vram_total"] if c["vram_used"] is not None else None
            rows.append({"gpu": c["gpu"], "card": c["card"], "busy": c["busy"], "vram_used": c["vram_used"],
                         "vram_total": c["vram_total"], "vram_pct": vram, "gtt_used": c["gtt_used"],
                         "power": c["power"], "fan": c["fan"], "sclk": c["sclk"], "mclk": c["mclk"],
                         "temp_edge": t.get("edge"), "temp_hot": t.get("junction"), "temp_mem": t.get("mem"),
                         "level": max(level(t.get("junction"), *g["hot"]), level(vram, *g["vram"]))})
        body["rows"] = rows

    def feed_gpu_procs(self, body: dict) -> None:
        if self.gpus:
            body["rows"] = [dict(r) for r in self.gpus.procs]

    def feed_interfaces(self, body: dict) -> None:
        if self.net:
            body["title"] = self.net.title()
            body["rows"] = self.net.feed_interfaces()

    def feed_latency(self, body: dict) -> None:
        if self.net:
            body["rows"] = self.net.feed_latency()

    def feed_listeners(self, body: dict) -> None:
        if self.net:
            body["rows"], body["loopback_only"], body["title"] = self.net.feed_listeners()

    def feed_connections(self, body: dict) -> None:
        if self.net:
            body["rows"], body["idle"], body["title"] = self.net.feed_connections()

    def feed_loopback(self, body: dict) -> None:
        if self.net:
            body["rows"] = self.net.feed_loopback()

    def feed_tcp(self, body: dict) -> None:
        if self.net:
            body["rows"] = self.net.feed_tcp()

    def feed_journal(self, body: dict) -> None:
        if self.journal:
            body["rows"] = self.journal.feed()
            body["error"] = self.journal.error or None

    def feed_filesystems(self, body: dict) -> None:
        if self.storage:
            with self.storage.lock:
                body["rows"] = [dict(r) for r in self.storage.fs]
            tot = sum(r["size"] for r in body["rows"])
            free = sum(r["free"] for r in body["rows"])
            body["title"] = f"{len(body['rows'])} filesystems · {gib(tot)} · {gib(free)} free"

    def feed_disks(self, body: dict) -> None:
        if self.storage:
            with self.storage.lock:
                body["rows"] = [dict(r) for r in self.storage.disks]
            for r in body["rows"]:
                lv, _, per_day, bud = self.storage.write_verdict(r["disk"])
                r.update(write_per_day=per_day, write_budget=bud, budget_ratio=per_day / bud if per_day is not None and bud else None,
                         level=max(r["level"], lv))
            if not body["rows"]:
                body["note"] = "reading SMART…"

    def feed_space(self, body: dict) -> None:
        if self.storage:
            body["rows"], body["note"] = self.storage.space_rows()

    def feed_crashes(self, body: dict) -> None:
        if self.crashes:
            body["rows"] = self.crashes.feed()
            body["note"] = self.crashes.verdict()[1]
            body["error"] = self.crashes.error or None

    def feed_agent_sessions(self, body: dict) -> None:
        if self.agents:
            body["rows"] = self.agents.session_rows()
            body["note"] = self.agents.summary()[1]
            body["error"] = self.agents.error or None

    def feed_agent_events(self, body: dict) -> None:
        if self.agents:
            body["rows"] = self.agents.stream()

    def feed_agent_procs(self, body: dict) -> None:
        if self.agents:
            body["rows"] = self.agents.proc_rows()
            body["models"] = self.agents.models

    def feed_agent_judgments(self, body: dict) -> None:
        if self.agents:
            body["rows"] = list(self.agents.judgments)

    def feed_llm_requests(self, body: dict) -> None:
        if self.probes:
            body["rows"] = self.probes.llm.request_rows()

    def feed_llm_models(self, body: dict) -> None:
        if self.probes:
            body["rows"] = self.probes.llm.model_rows()

    def feed_games(self, body: dict) -> None:
        if self.storage:
            with self.storage.lock:
                games = list(self.storage.games)
            fs = {}
            for g in games:
                f = self.storage.mount_of(g["library"])
                fs[g["library"]] = f["mount"] if f else ""
            body["rows"] = [{**g, "mount": fs.get(g["library"], "")} for g in games]
            total = sum(g["size"] for g in games)
            body["note"] = f"{len(games)} games · {gib(total)} · libraries: " + \
                ", ".join(f"{lib} ({fs[lib] or '?'})" for lib in dict.fromkeys(g["library"] for g in games))

    # -- /metrics ----------------------------------------------------------------------------------------
    def render(self) -> str:
        r = Registry(self.prefix)
        h = self.host.cur
        if h:
            r.add("host_cpu_percent", h["cpu"], help_="host CPU busy, all threads")
            for i, k in enumerate(("1", "5", "15")):
                r.add("host_load", h["load"][i], {"period": k})
            mi = h["mem"]
            r.add("host_memory_total_bytes", mi.get("MemTotal"))
            r.add("host_memory_used_bytes", mi.get("MemTotal", 0) - mi.get("MemAvailable", 0))
            r.add("host_memory_available_bytes", mi.get("MemAvailable"))
            r.add("host_memory_cached_bytes", mi.get("Cached"))
            r.add("host_swap_total_bytes", mi.get("SwapTotal"), help_="zram or swap")
            r.add("host_swap_used_bytes", mi.get("SwapTotal", 0) - mi.get("SwapFree", 0))
            for sensor, v in h["temps"].items():
                r.add("host_temp_celsius", v, {"sensor": sensor})
            for m, v in h["mounts"].items():
                if v:
                    r.add("host_disk_total_bytes", v[0], {"mount": m})
                    r.add("host_disk_used_bytes", v[1], {"mount": m})
            for nic, (rx, tx, state) in h["nics"].items():
                r.add("host_network_receive_bytes_total", rx, {"device": nic})
                r.add("host_network_transmit_bytes_total", tx, {"device": nic})
                r.add("host_network_up", 1 if state == "up" else 0, {"device": nic})
            r.add("host_uptime_seconds", h["uptime"])
            r.add("host_cpu_energy_joules_total", h.get("energy"), {"domain": "package"},
                  "RAPL package energy; rate() = watts (needs a readable energy_uj)")
        if self.host.failed is not None:
            r.add("host_failed_units", len(self.host.failed))
        if self.gpus:
            for g in self.gpus.cards:
                lb = {"gpu": g["gpu"], "card": g["card"]}
                r.add("gpu_busy_percent", g["busy"], lb)
                r.add("gpu_vram_used_bytes", g["vram_used"], lb)
                r.add("gpu_vram_total_bytes", g["vram_total"], lb)
                r.add("gpu_gtt_used_bytes", g["gtt_used"], lb)
                r.add("gpu_power_watts", g["power"], lb)
                r.add("gpu_fan_rpm", g["fan"], lb)
                r.add("gpu_sclk_mhz", g["sclk"], lb)
                r.add("gpu_mclk_mhz", g["mclk"], lb)
                for sensor, v in g["temps"].items():
                    r.add("gpu_temp_celsius", v, {**lb, "sensor": sensor})
            for (gpu, proc), t in self.gpus.by_process().items():
                lb = {"gpu": gpu, "process": proc}
                r.add("gpu_process_vram_bytes", t.get("vram"), lb, "VRAM held by our processes of that name (fdinfo)")
                r.add("gpu_process_gtt_bytes", t.get("gtt"), lb, "GTT (system memory mapped for the GPU)")
                r.add("gpu_process_gfx_seconds_total", t.get("gfx_seconds"), lb, "gfx engine time; rate() = busy share")
                r.add("gpu_process_compute_seconds_total", t.get("compute_seconds"), lb, "compute engine time")
        if self.steam_on and self.steam is not None:
            r.add("steam_running", 1 if self.steam.get("client") else 0)
            r.add("steam_games_running", len(self.steam.get("games") or []))
        if self.probes:
            ollama = [cid for cid, e in self.probes.matched.items() if e["kind"] == "ollama"]
            if any(e["kind"] == "ollama" for e in self.probes.entries):
                r.add("ollama_up", 1 if any((a := self.probes.apps.get(cid)) and a.up for cid in ollama) else 0)
            for name, value, labels in self.probes.llm.metrics():
                r.add(f"llm_{name}", value, labels, LLM_HELP.get(name, ""))
        for c in list(self.inv.ctrs.values()) if self.inv else []:
            lb = {"container": c.name, "project": c.project or "standalone", "service": c.service}
            r.add("container_info", 1, {**lb, "state": c.state, "id": c.id[:12]})
            r.add("container_health", c.health(), lb, "0 ok, 1 warn (starting/stopped), 2 crit (unhealthy/crashed)")
            raw = c.raw
            if not raw:
                continue
            r.add("container_cpu_seconds_total", raw.get("cpu_seconds"), lb, "cgroup cpu.stat usage; rate() = cores")
            r.add("container_memory_bytes", raw.get("memory_bytes"), lb, "memory.current minus inactive file cache")
            r.add("container_memory_limit_bytes", c.mem_max, lb)
            r.add("container_vram_bytes", raw.get("vram_bytes"), lb, "dmem cgroup: GPU memory charged to the container")
            r.add("container_pids", raw.get("pids"), lb)
            r.add("container_network_receive_bytes_total", raw.get("net_rx_bytes"), lb)
            r.add("container_network_transmit_bytes_total", raw.get("net_tx_bytes"), lb)
            r.add("container_log_lines_total", raw.get("log_lines"), lb)
            r.add("container_log_errors_total", raw.get("log_errors"), lb, "log lines matching error/exception/fatal/panic")
            app = self.probes.apps.get(c.id)
            if app:
                r.add("app_level", app.level, lb, "the probe's verdict: 0 ok, 1 warn, 2 crit")
                for k, v in app.metrics.items():
                    r.add(f"app_{k}", v, lb)
        if self.net and self.net.cur:
            self.net_metrics(r)
        if self.storage:
            self.storage_metrics(r)
        for _, label, lv, _ in self.checks():
            r.add("check_level", lv, {"check": label}, "the health verdicts: 0 ok, 1 warn, 2 crit")
        if self.crashes:
            with self.crashes.lock:
                totals = dict(self.crashes.totals)
            for prog, n in totals.items():
                r.add("crashes_total", n, {"process": prog}, "processes that died with a core-dumping signal (systemd-coredump)")
        if self.agents:
            self.agent_metrics(r)
        if self.journal:
            with self.journal.lock:
                counts = dict(self.journal.counts)
            for prio, n in counts.items():
                r.add("journal_lines_total", n, {"priority": prio}, "journal lines at the configured priority and worse")
        for name, n in self.errors.items():
            r.add("exporter_collector_errors_total", n, {"collector": name}, "samples a collector failed (errors.log)")
        r.add("exporter_scrape_timestamp_seconds", h.get("at") if h else None)
        return r.render()

    def agent_metrics(self, r: Registry) -> None:
        a = self.agents
        with a.lock:
            procs = list(a.procs)
        kinds = sorted({p["kind"] for p in procs} | {"cli", "vscode", "headless"})
        for k in kinds:
            mine = [p for p in procs if p["kind"] == k]
            lb = {"kind": k}
            r.add("agents_processes", len(mine), lb, "agent processes ([agents].processes) by kind: cli, vscode, headless")
            r.add("agents_process_cpu_percent", sum(p["cpu"] or 0 for p in mine), lb, "their CPU, % of one core")
            r.add("agents_process_memory_bytes", sum(p["memory"] for p in mine), lb, "their resident memory")
        if a.a["observe"]:
            r.add("agents_observe_up", 1 if a.observe_up else 0, help_="Agents Observe's API answered the last poll")
            states = Counter(row["state"] for row in a.session_rows())
            for st in ("working", "needs you", "waiting", "idle", "ended"):
                r.add("agents_sessions", states.get(st, 0), {"state": st}, "sessions with activity in [agents].window, by state")
            r.add("agents_tools_running", sum(row["running"] for row in a.session_rows()), help_="tool calls started, not finished")
            for (event, host), n in list(a.events.items()):
                r.add("agents_events_total", n, {"event": event, "host": host}, "hook events since the exporter started")
            for (tool, host), n in list(a.tools.items()):
                r.add("agents_tool_calls_total", n, {"tool": tool, "host": host}, "tool calls (PreToolUse) by tool; MCP tools by server")
            for (tool, host), n in list(a.failures.items()):
                r.add("agents_tool_failures_total", n, {"tool": tool, "host": host}, "tool calls that failed (PostToolUseFailure)")
        if a.a["ollama"]:
            r.add("agents_llm_models_loaded", len(a.models), help_="models Ollama has loaded")
            for m in a.models:
                r.add("agents_llm_vram_bytes", m["vram"], {"model": m["model"]}, "VRAM a loaded model holds")

    def storage_metrics(self, r: Registry) -> None:
        st = self.storage
        with st.lock:
            fs, disks, games, ctr = list(st.fs), list(st.disks), list(st.games), list(st.ctr_df)
        for f in fs:
            lb = {"mount": f["mount"], "device": f["device"], "disk": f["disk"], "fstype": f["fstype"]}
            r.add("storage_filesystem_size_bytes", f["size"], lb, "every block-backed filesystem once (bind mounts folded)")
            r.add("storage_filesystem_used_bytes", f["used"], lb)
            r.add("storage_filesystem_avail_bytes", f["free"], lb, "free to unprivileged users (df's Avail)")
            r.add("storage_filesystem_used_percent", f["pct"], lb, "used / (used + avail), as df shows it")
            r.add("storage_filesystem_inodes", f["inodes"], lb)
            r.add("storage_filesystem_inodes_used", f["inodes_used"], lb)
            r.add("storage_filesystem_level", f["level"], {"mount": f["mount"]}, "the threshold verdict: 0 ok, 1 warn, 2 crit")
        for d in disks:
            lb = {"disk": d["disk"]}
            r.add("storage_disk_info", 1, {**lb, "model": d["model"], "kind": d["kind"]})
            r.add("storage_disk_size_bytes", d["size"], lb)
            r.add("storage_disk_level", d["level"], lb, "SMART verdict: 0 ok, 1 warn, 2 crit")
            r.add("storage_disk_temp_celsius", d["temp"], lb, "SMART temperature (udisks2)")
            r.add("storage_disk_power_on_hours", d["hours"], lb)
            r.add("storage_disk_wear_percent", d["wear"], lb, "share of rated life used (NVMe percent used, SATA SSD 100 - endurance)")
            r.add("storage_disk_spare_percent", d["spare"], lb, "NVMe available spare")
            r.add("storage_disk_written_bytes_total", d["written"], lb, "lifetime host writes (NVMe)")
            r.add("storage_disk_read_bytes_total", d["read"], lb, "lifetime host reads (NVMe)")
            r.add("storage_disk_bad_sectors", d["bad"], lb, "bad, reallocated, pending or offline-uncorrectable sectors")
            r.add("storage_disk_media_errors_total", d["media_errors"], lb)
            r.add("storage_disk_unsafe_shutdowns_total", d["unsafe"], lb)
            r.add("storage_disk_write_budget_bytes_per_day", st.budget(d["disk"]), lb,
                  "rated endurance (TBW) spread over the warranty: writing faster than this wears the drive early")
        rows, _ = st.space_rows()
        for row in rows:
            if row["path"] and row["root"] != "containers":
                r.add("storage_path_bytes", row["size"], {"path": row["path"], "root": row["root"], "depth": str(row["depth"])},
                      "du of the [storage].scan roots and their biggest children")
        with st.lock:
            scans = dict(st.paths)
        for root, sc in scans.items():
            r.add("storage_scan_seconds", sc["took"], {"root": root}, "how long the last du of this root took")
            r.add("storage_scan_timestamp_seconds", sc["at"], {"root": root})
        for c in ctr:
            lb = {"kind": c["kind"]}
            r.add("storage_containers_bytes", c["size"], lb, "the container runtime's images / containers / volumes (system df)")
            r.add("storage_containers_reclaimable_bytes", c["reclaimable"], lb, "what a prune would free")
            r.add("storage_containers_count", c["count"], lb)
        libs: dict[str, list[float]] = {}
        for g in games:
            r.add("steam_game_bytes", g["size"], {"game": g["game"], "appid": g["appid"]}, "SizeOnDisk from the appmanifest")
            lib = libs.setdefault(g["library"], [0, 0])
            lib[0], lib[1] = lib[0] + g["size"], lib[1] + 1
        for lib, (n, k) in libs.items():
            r.add("steam_library_bytes", n, {"library": lib})
            r.add("steam_games_installed", k, {"library": lib})

    def net_metrics(self, r: Registry) -> None:
        n, inv = self.net, self.net.inv
        cur = n.cur
        for p in n.probes.values():
            if not p.target:
                continue
            lb = {"probe": p.label}
            r.add("net_probe_info", 1, {**lb, "target": p.target})
            r.add("net_probe_sent_total", p.sent, lb, "ICMP echoes sent (dns lookup: name lookups made)")
            r.add("net_probe_lost_total", p.lost, lb, "echoes unanswered within 1 s (dns lookup: failed lookups)")
            r.add("net_probe_rtt_seconds_total", p.rtt_sum, lb,
                  "sum of answered round trips; rate() / (rate(sent) - rate(lost)) = average")
            w = [v for v in list(p.hist)[-30:] if v is not None]
            r.add("net_probe_rtt_max_seconds", max(w) / 1000 if w else None, lb, "worst round trip in the last minute")
        for c in cur.get("ctr_nets", []):
            lb = {"network": c["name"], "device": c["dev"]}
            r.add("net_podman_receive_bytes_total", c["rx_total"], lb,
                  "rootless netns, as the containers see it: pasta's tap = all traffic from host and LAN, a bridge = into its containers")
            r.add("net_podman_transmit_bytes_total", c["tx_total"], lb)
        t = cur.get("tcp") or {}
        r.add("net_tcp_attempt_fails_total", t.get("attempt_fails_total"), help_="connects that failed (refused, reset while opening)")
        r.add("net_tcp_estab_resets_total", t.get("estab_resets_total"), help_="established connections reset")
        scopes = cur.get("scopes") or {}
        for scope in ("loopback", "lan", "internet"):
            r.add("net_connections", scopes.get(scope, 0), {"scope": scope}, "established TCP sockets by peer")
        lo_e, hi_e = ephemeral()
        svc: dict[tuple[str, str], list[float]] = {}
        for port, (rx, tx) in list(n.svc_bytes.items()):
            # editors' and language servers' listeners come and go on random ports: one series per program
            key = (inv.loop_listen.get(port) or inv.name(port) or "?",
                   "ephemeral" if lo_e <= port <= hi_e and port not in inv.ctr_ports else str(port))
            tot = svc.setdefault(key, [0.0, 0.0])
            tot[0], tot[1] = tot[0] + rx, tot[1] + tx
        for (name, port), (rx, tx) in svc.items():
            lb = {"service": name, "port": port}
            r.add("net_service_receive_bytes_total", rx, lb, "TCP bytes a loopback service received (requests)")
            r.add("net_service_transmit_bytes_total", tx, lb, "TCP bytes it sent back (responses)")
        for (proc, scope), (rx, tx) in list(n.proc_bytes.items()):
            lb = {"process": proc, "scope": scope}
            r.add("net_process_receive_bytes_total", rx, lb, "TCP bytes received from peers off the machine, per process (ss tcp_info)")
            r.add("net_process_transmit_bytes_total", tx, lb)
        fw = inv.fw
        r.add("net_firewalld_running", 1 if fw.get("state") == "running" else 0)
        counts: dict[str, int] = {}
        for row in inv.listen:
            _, _, verdict, via = exposure(fw, row["proto"], row["port"])
            counts[verdict] = counts.get(verdict, 0) + 1
            if verdict == "blocked" and lo_e <= row["port"] <= hi_e:
                continue   # a browser's or game's random UDP port, which the firewall drops: counted, not itemised
            r.add("net_listener", 1, {"proto": row["proto"], "port": str(row["port"]), "owner": ", ".join(row["owners"]),
                                      "firewall": verdict, "via": via},
                  "a socket listening beyond loopback, and what the firewall does with LAN traffic to it")
        for verdict in ("open", "source-limited", "blocked", "no firewall"):
            r.add("net_listeners", counts.get(verdict, 0), {"firewall": verdict})
        r.add("net_loopback_listeners", len(inv.loop_listen), help_="TCP ports bound to loopback only")
        reach, known = inv.neigh
        r.add("net_neighbors", reach, {"state": "reachable"}, "LAN neighbours in the ARP/NDP table")
        r.add("net_neighbors", known, {"state": "known"})


class Handler(BaseHTTPRequestHandler):
    exporter: Exporter

    def do_GET(self) -> None:  # noqa: N802
        ex = self.exporter
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        status = 200
        if path == "/metrics":
            body, ctype = ex.render(), "text/plain; version=0.0.4; charset=utf-8"
        elif path == "/api/live":
            body, ctype = json.dumps({"feeds": list(FEEDS)}), "application/json"
        elif path.startswith("/api/live/"):
            feed = ex.feed(path[len("/api/live/"):])
            if feed is None:
                status, body = 404, json.dumps({"error": "no such feed", "feeds": list(FEEDS)})
            else:
                body = json.dumps(feed, allow_nan=False)
            ctype = "application/json"
        elif path == "/api/info":
            body = json.dumps({"machine": ex.name, "prefix": ex.prefix, "description": ex.cfg["machine"].get("description", ""),
                               "feeds": list(FEEDS), "pid": os.getpid()})
            ctype = "application/json"
        elif path == "/json":   # the old containers-pane JSON, kept for scripts that used it
            body, ctype = json.dumps(ex.feed("containers"), allow_nan=False), "application/json"
        else:
            body, ctype = (f"twindash exporter ({ex.name}): /metrics (Prometheus) · /api/live/<feed> (JSON: "
                           f"{', '.join(FEEDS)}) · /api/info\n"), "text/plain"
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_) -> None:
        pass


def main(cfg: dict, argv: list[str]) -> int:
    """exporter [--port N]   serve forever (the systemd user service)
    exporter --once           one sampling window, then print the scrape and exit
    exporter --feed NAME      one sampling window, then print that live feed's JSON"""
    sys.stdout.reconfigure(encoding="utf-8")
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else int(cfg["exporter"]["port"])
    ex = Exporter(cfg)
    if "--once" in argv or "--feed" in argv:
        ex.warm(scan="space" in argv or "--scan" in argv)
        if "--feed" in argv:
            name = argv[argv.index("--feed") + 1] if argv.index("--feed") + 1 < len(argv) else ""
            feed = ex.feed(name)
            if feed is None:
                print(f"no such feed {name!r}: {', '.join(FEEDS)}", file=sys.stderr)
                return 2
            print(json.dumps(feed, indent=1, ensure_ascii=False, allow_nan=False))
        else:
            sys.stdout.write(ex.render())
        return 0
    ex.start()
    Handler.exporter = ex
    srv = ThreadingHTTPServer((cfg["exporter"]["listen"], port), Handler)
    print(f"twindash exporter ({ex.name}) on http://{cfg['exporter']['listen']}:{port}/metrics", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
