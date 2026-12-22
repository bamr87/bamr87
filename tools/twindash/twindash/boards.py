"""The boards, defined once for both UIs and shaped by the machine file: GPU rows only with GPUs, a row per
application kind that has probes, the uplink by name, mounts and disks from [host]. Metric names carry the
machine's prefix (xe_host_cpu_percent on x870e)."""
from __future__ import annotations

import re

from .spec import LEVELS, PCT, RI, TEMP, YELLOW, Board, Col

ORDER = ["overview", "machine", "storage", "gpu", "containers", "network", "agents", "llm"]
DOT = {"0": ("●", "green"), "1": ("●", YELLOW), "2": ("●", "red"), "-1": ("○", "text")}
FULL = [(85.0, YELLOW), (95.0, "red")]
DAY = 86400


def filesystem_cols(compact: bool = False) -> list[Col]:
    cols = [Col(key="level", header="", map=DOT, width=30), Col(key="mount", width=120)]
    if not compact:
        cols += [Col(key="disk", width=80, wide=90), Col(key="fstype", header="fs", width=60, wide=110)]
    cols += [Col(key="size", unit="bytes", width=80), Col(key="free", unit="bytes", width=80)]
    if not compact:
        cols.append(Col(key="used", unit="bytes", width=80, wide=100))
    cols.append(Col(key="pct", header="use%", bar=True, level="level", steps=FULL, width=160))
    if not compact:
        cols += [Col(key="inodes_pct", header="inodes", unit="percent", width=70, wide=120), Col(key="note", wide=130)]
    return cols


class Ctx:
    """What the board functions need from the machine file."""

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        m = cfg["machine"]
        self.name, self.p = m["name"], m["prefix"]
        nic = cfg["host"]["nic"]
        self.nic = nic or "uplink"
        self.nic_sel = f'device="{nic}"' if nic else 'device=~"en.*|eth.*|wl.*"'
        self.gpu = cfg["gpu"]["enabled"]
        self.kinds = {a["kind"] for a in cfg["apps"]}
        self.http_apps = [a["name"] for a in cfg["apps"] if a["kind"] == "http"]
        self.mounts = [mt["path"] for mt in cfg["host"]["mounts"]]
        self.mount_re = "|".join(re.escape(mt) for mt in self.mounts) or "/"
        self.mount_notes = "; ".join(f"{mt['path']}: {mt['note']}" for mt in cfg["host"]["mounts"] if mt.get("note"))
        self.disks = cfg["host"]["disks"]
        self.steam = cfg["steam"]["enabled"]
        self.tags = (self.name,)

    def m(self, name: str) -> str:
        return f"{self.p}_{name}"

    def board(self, key: str, title: str, **kw) -> Board:
        return Board(key, f"{self.p}-{key}", f"{self.name} · {title}", tags=self.tags, **kw)


def right(name_re: str, unit: str = "") -> dict:
    return {"right": name_re, "right_unit": unit}


# ---- overview: the state of the machine at a glance (the terminal's first window) ---------------------------
def overview(c: Ctx) -> Board:
    b = c.board("overview", "overview", refresh="10s", time_from="now-3h")
    m, nic = c.m, c.nic_sel
    b.row("now")
    b.stat("CPU", f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle"}}{RI})))', "percent", steps=PCT, decimals=0)
    b.stat("memory", "100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)", "percent",
           steps=PCT, decimals=0)
    if c.gpu:
        b.stat("GPU", m("gpu_busy_percent") + '{gpu!="iGPU"}', "percent", steps=PCT, decimals=0)
        b.stat("VRAM", f'100 * {m("gpu_vram_used_bytes")}{{gpu!="iGPU"}} / {m("gpu_vram_total_bytes")}{{gpu!="iGPU"}}',
               "percent", steps=PCT, decimals=0)
    ct = c.cfg["host"]["cpu_temp"]
    b.stat("CPU temp", f'{m("host_temp_celsius")}{{sensor="{ct["sensor"]}"}}', "celsius", decimals=0,
           steps=[(ct["warn"], YELLOW), (ct["crit"], "red")])
    b.stat(f"{c.nic} in", f"rate(node_network_receive_bytes_total{{{nic}}}{RI})", "Bps")
    b.stat(f"{c.nic} out", f"rate(node_network_transmit_bytes_total{{{nic}}}{RI})", "Bps")
    b.stat("not ok", f"count({m('check_level')} > 0) or vector(0)", graph=False, steps=[(1, YELLOW)],
           desc="health checks at warn or crit", w=3 if c.gpu else 9)

    if c.cfg["storage"]["enabled"]:
        b.row("capacity")
        targets = [("100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)", "memory"),
                   ("100 * (1 - node_memory_SwapFree_bytes / node_memory_SwapTotal_bytes)", "swap")]
        if c.gpu:
            targets.append((f'100 * {m("gpu_vram_used_bytes")} / {m("gpu_vram_total_bytes")}', "{{gpu}} VRAM"))
        targets.append((m("storage_filesystem_used_percent"), "{{mount}}"))
        b.bars("used of capacity", targets, w=10, h=8, steps=FULL, decimals=0,
               desc="memory, swap, VRAM and every filesystem, as a share of what there is")
        b.live("filesystems", "filesystems", filesystem_cols(compact=True), w=14, h=8,
               desc="every block-backed filesystem once; thresholds from the machine file")

    b.row("health")
    b.live("verdicts", "checks", [Col(key="level", header="", map=LEVELS, width=60), Col(key="check", width=80),
                                  Col(key="text", header="")],
           style="verdicts", w=11, h=13, desc="the exporter's checks, thresholds from the machine file")
    b.live("containers", "containers",
           [Col(key="level", header="", map=DOT, width=30), Col(key="name", header="container", width=190),
            Col(key="cpu", header="cpu", unit="percent", width=60), Col(key="mem", header="mem", unit="bytes", width=70),
            Col(key="app_level", header="", map=DOT, width=30), Col(key="app_short", header="app", level="app_level")],
           w=13, h=13, desc="cpu: % of one core · app: the service's own status endpoint")

    b.row("last hours")
    b.ts("CPU · memory", [(f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle"}}{RI})))', "cpu"),
                          ("100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)", "memory")],
         "percent", w=8, max=100, fill=8)
    if c.gpu:
        b.ts("GPU busy · VRAM", [(m("gpu_busy_percent"), "{{gpu}} busy"),
                                 (f'100 * {m("gpu_vram_used_bytes")} / {m("gpu_vram_total_bytes")}', "{{gpu}} vram")],
             "percent", w=8, max=100, fill=8)
    b.ts(f"{c.nic} (received above, sent below)",
         [(f"rate(node_network_receive_bytes_total{{{nic}}}{RI})", "received"),
          (f"rate(node_network_transmit_bytes_total{{{nic}}}{RI})", "sent")], "Bps", w=8 if c.gpu else 16,
         min=None, mirror="sent")

    b.row("journal")
    b.live("journal (warning and worse)", "journal",
           [Col(key="time", width=80), Col(key="priority", level="level", width=80), Col(key="unit", width=180),
            Col(key="message", header="")], style="log", w=24, h=9)
    return b


# ---- machine: CPU, memory, GPU summary, storage, network, thermals -----------------------------------------
def machine(c: Ctx) -> Board:
    b = c.board("machine", "machine")
    m, nic = c.m, c.nic_sel
    lw, lc = c.cfg["host"]["load_per_cpu"]
    threads = 'count(node_cpu_seconds_total{mode="idle"})'
    b.row("now")
    b.stat("CPU", f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle"}}{RI})))', "percent", steps=PCT, decimals=0)
    b.stat("load / thread", f"node_load1 / scalar({threads})", decimals=2, steps=[(lw, YELLOW), (lc, "red")],
           desc="1-minute load average per hardware thread")
    b.stat("memory", "100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)", "percent", steps=PCT, decimals=0)
    b.stat("swap", "node_memory_SwapTotal_bytes - node_memory_SwapFree_bytes", "bytes", steps=[(8e9, YELLOW), (20e9, "red")])
    if c.gpu:
        g = c.cfg["gpu"]
        b.stat("GPU", m("gpu_busy_percent") + '{gpu!="iGPU"}', "percent", steps=PCT, decimals=0)
        b.stat("VRAM", f'100 * {m("gpu_vram_used_bytes")}{{gpu!="iGPU"}} / {m("gpu_vram_total_bytes")}{{gpu!="iGPU"}}',
               "percent", steps=PCT, decimals=0)
        b.stat("GPU hot spot", f'{m("gpu_temp_celsius")}{{gpu!="iGPU",sensor="junction"}}', "celsius", decimals=0,
               steps=[(g["hot"][0] - 5, YELLOW), (g["hot"][1], "red")])
        b.stat("GPU power", m("gpu_power_watts") + '{gpu!="iGPU"}', "watt", decimals=0,
               steps=[(g["power"][0], YELLOW), (g["power"][1], "red")])
    ct = c.cfg["host"]["cpu_temp"]
    b.stat("CPU temp", f'{m("host_temp_celsius")}{{sensor="{ct["sensor"]}"}}', "celsius", decimals=0,
           steps=[(ct["warn"], YELLOW), (ct["crit"], "red")])
    b.stat("containers", f'count({m("container_info")}{{state="running"}}) or vector(0)', graph=False, desc="running")
    b.stat("failed units", m("host_failed_units"), graph=False, steps=[(1, "red")])
    b.stat("uptime", m("host_uptime_seconds"), "dtdurations", graph=False, decimals=0)

    b.row("cpu")
    b.ts("busy", [(f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle"}}{RI})))', "all threads")],
         "percent", w=8, max=100)
    b.ts("by mode", [(f'100 * sum by (mode) (rate(node_cpu_seconds_total{{mode!="idle"}}{RI})) / scalar({threads})',
                      "{{mode}}")], "percent", w=8, stack=True)
    b.ts("per thread", [(f'100 * (1 - rate(node_cpu_seconds_total{{mode="idle"}}{RI}))', "cpu{{cpu}}")],
         "percent", w=8, max=100, legend="hidden", fill=0)
    b.ts("load", [("node_load1", "1m"), ("node_load5", "5m"), ("node_load15", "15m")], w=8, fill=4)
    b.ts("pressure (some tasks stalled)", [(f"100 * rate(node_pressure_cpu_waiting_seconds_total{RI})", "cpu"),
                                           (f"100 * rate(node_pressure_memory_waiting_seconds_total{RI})", "memory"),
                                           (f"100 * rate(node_pressure_io_waiting_seconds_total{RI})", "io")],
         "percent", w=8, desc="PSI: share of time at least one task waited for the resource")
    b.ts("processes", [("node_procs_running", "running"), ("node_procs_blocked", "blocked on I/O"),
                       (f"rate(node_forks_total{RI})", "forks/s")], w=8, fill=4)

    b.row("memory")
    b.ts("memory", [("node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes", "used"),
                    ("node_memory_Cached_bytes", "page cache"), ("node_memory_MemAvailable_bytes", "available")],
         "bytes", w=12)
    b.ts("swap", [("node_memory_SwapTotal_bytes - node_memory_SwapFree_bytes", "used"),
                  ("node_memory_SwapTotal_bytes", "total")], "bytes", w=6, fill=6)
    b.ts("dirty / writeback", [("node_memory_Dirty_bytes", "dirty"), ("node_memory_Writeback_bytes", "writeback")],
         "bytes", w=6, fill=6)

    b.row("storage")
    b.ts("filesystem used", [(f'100 * (1 - node_filesystem_avail_bytes{{mountpoint=~"{c.mount_re}"}} / '
                              f'node_filesystem_size_bytes{{mountpoint=~"{c.mount_re}"}})', "{{mountpoint}}")],
         "percent", w=8, max=100, fill=0, desc=c.mount_notes)
    b.ts("disk throughput", [(f'rate(node_disk_read_bytes_total{{device=~"{c.disks}"}}{RI})', "{{device}} read"),
                             (f'rate(node_disk_written_bytes_total{{device=~"{c.disks}"}}{RI})', "{{device}} write")],
         "Bps", w=8, min=None, mirror=".* write")
    b.ts("disk busy", [(f'100 * rate(node_disk_io_time_seconds_total{{device=~"{c.disks}"}}{RI})', "{{device}}")],
         "percent", w=8, max=100, fill=0)

    b.row("network")
    b.ts(f"{c.nic} throughput (in above, out below)",
         [(f"rate(node_network_receive_bytes_total{{{nic}}}{RI})", "in"),
          (f"rate(node_network_transmit_bytes_total{{{nic}}}{RI})", "out")], "Bps", w=12, min=None, mirror="out")
    b.ts("connections", [("node_netstat_Tcp_CurrEstab", "tcp established"), ("node_sockstat_TCP_tw", "time-wait")],
         w=6, fill=4)
    b.ts(f"{c.nic} errors / drops", [(f"rate(node_network_receive_errs_total{{{nic}}}{RI})", "rx errors"),
                                     (f"rate(node_network_receive_drop_total{{{nic}}}{RI})", "rx drops"),
                                     (f"rate(node_network_transmit_errs_total{{{nic}}}{RI})", "tx errors")], w=6, fill=4)

    if c.cfg["crashes"]["enabled"]:
        b.row("crashes")
        b.live("crashes, newest first", "crashes",
               [Col(key="level", header="", map=DOT, width=30), Col(key="time", width=120), Col(key="process", width=130),
                Col(key="pid", width=80, wide=90), Col(key="signal", width=80), Col(key="core", width=90),
                Col(key="cmdline", header="command")],
               w=16, h=9, desc="every process that died with a core-dumping signal (systemd-coredump); a program in "
                               "a loop is marked — that is what wore the NVMe 2026-11-30 to 12-03")
        b.ts("crashes per hour", [(f"increase({m('crashes_total')}[$__interval]) > 0", "{{process}}")], w=8, h=9,
             bars=True, interval="1h", time_from="7d", stack=True)

    b.row("thermals")
    b.ts("CPU and disks", [(m("host_temp_celsius"), "{{sensor}}")], "celsius", w=12, fill=4)
    b.ts("everything hwmon reports", [("node_hwmon_temp_celsius", "{{chip}} {{sensor}}")], "celsius", w=12, fill=0,
         legend="hidden")
    return b


# ---- storage: capacity, growth, what holds it, the drives' health and I/O ---------------------------------
def storage(c: Ctx) -> Board | None:
    st = c.cfg["storage"]
    if not st["enabled"]:
        return None
    b = c.board("storage", "storage", time_from="now-7d", refresh="1m")
    m = c.m
    size, used, avail = m("storage_filesystem_size_bytes"), m("storage_filesystem_used_bytes"), m("storage_filesystem_avail_bytes")
    nd = f'mountpoint=~"{c.mount_re}"'       # node_exporter's view of the configured mounts: it has the longer history
    fill = f"node_filesystem_avail_bytes{{{nd}}} / (-deriv(node_filesystem_avail_bytes{{{nd}}}[1d]) > 0)"
    soon = [(7.0 * DAY, YELLOW), (30.0 * DAY, "green")]
    dev = f'device=~"{c.disks}"'
    b.row("capacity")
    b.stat("capacity", f"sum({size})", "bytes", w=4, graph=False, desc="every block-backed filesystem, once")
    b.stat("used", f"sum({used})", "bytes", w=4)
    b.stat("free", f"sum({avail})", "bytes", w=4)
    b.stat("first to fill", f"min({fill})", "dtdurations", w=4, graph=False, base="red", steps=soon,
           desc="free space over the last day's net growth, for the filesystem that runs out first; no data = nothing is filling")
    b.stat("filesystems not ok", f"count({m('storage_filesystem_level')} > 0) or vector(0)", w=4, graph=False,
           steps=[(1, YELLOW)])
    b.stat("drives not ok", f"count({m('storage_disk_level')} > 0) or vector(0)", w=4, graph=False, steps=[(1, "red")],
           desc="SMART: failing, critical warnings, bad sectors, media errors, wear or temperature past the thresholds")

    b.row("filesystems")
    b.bars("used", [(m("storage_filesystem_used_percent"), "{{mount}}")], w=8, h=8, steps=FULL, decimals=0)
    b.live("filesystems", "filesystems", filesystem_cols(), w=16, h=8,
           desc="every block-backed filesystem once (bind mounts folded); thresholds from [host].mounts, else [storage].default")

    b.row("where the space goes")
    b.live("biggest directories", "space",
           [Col(key="item", header="path", width=260), Col(key="size", unit="bytes", width=80),
            Col(key="pct", header="of fs", bar=True, steps=[(50.0, YELLOW), (80.0, "red")], width=150),
            Col(key="mount", header="on", width=110, wide=100), Col(key="note")],
           w=12 if c.steam else 24, h=18,
           desc="du of the [storage].scan roots (idle I/O priority, hourly) and the container runtime's own accounting")
    if c.steam:
        b.live("Steam games by size", "games",
               [Col(key="game", width=260), Col(key="size", unit="bytes", width=80), Col(key="mount", header="on", width=110),
                Col(key="last_played", header="last played", width=110)],
               w=12, h=18, desc="SizeOnDisk from every library's appmanifests")

    b.row("growth")
    b.ts("free space", [(f"node_filesystem_avail_bytes{{{nd}}}", "{{mountpoint}}")], "bytes", w=8, fill=0)
    b.ts("used up per day (last 30 days)", [(f"-delta(node_filesystem_avail_bytes{{{nd}}}[$__interval])", "{{mountpoint}}")],
         "bytes", w=8, bars=True, interval="1d", time_from="30d", min=None, desc="below zero = space freed that day")
    b.bars("time until full", [(fill, "{{mountpoint}}")], "dtdurations", w=8, h=8, max=365.0 * DAY, base="red", steps=soon,
           desc="at the last day's net growth; filesystems that aren't filling have no bar")
    b.ts("biggest directories over time", [(f'topk(12, {m("storage_path_bytes")}{{depth="1"}})', "{{path}}")], "bytes",
         w=12, h=9, legend="right", fill=0)
    if c.cfg["containers"]["enabled"]:
        b.ts("container storage", [(m("storage_containers_bytes"), "{{kind}}"),
                                   (m("storage_containers_reclaimable_bytes"), "{{kind}} reclaimable")], "bytes", w=12, h=9, fill=4)
    if c.steam:
        b.ts("Steam libraries", [(m("steam_library_bytes"), "{{library}}"), (m("steam_games_installed"), "{{library}} games")],
             "bytes", w=12, h=9, fill=8, **right(".* games", "short"))

    b.row("drives")
    b.live("drives (SMART through udisks2)", "disks",
           [Col(key="level", header="", map=DOT, width=30), Col(key="disk", width=80), Col(key="model", width=200),
            Col(key="kind", width=90), Col(key="size", unit="bytes", width=80), Col(key="mounts", width=170, wide=150),
            Col(key="temp", unit="celsius", width=60), Col(key="hours", header="hours on", unit="short", width=80),
            Col(key="wear", header="worn", unit="percent", width=60), Col(key="written", unit="bytes", width=90, wide=140),
            Col(key="write_per_day", header="writes/day", unit="bytes", width=90),
            Col(key="budget_ratio", header="× budget", unit="short", width=70), Col(key="health")],
           w=24, h=5, desc="udisks2 reads SMART as root and serves it to the logged-in user: no sudo needed")
    b.ts("writes per day vs endurance budget", [(f"86400 * rate(node_disk_written_bytes_total{{{dev}}}[1h])", "{{device}} at the last hour's rate"),
                                                 (m("storage_disk_write_budget_bytes_per_day"), "{{disk}} budget")],
         "bytes", w=8, fill=0, desc="writing above the budget line wears the drive faster than its warranty assumes")
    b.ts("drive temperatures", [(m("storage_disk_temp_celsius"), "{{disk}}")], "celsius", w=8, fill=0)
    b.ts("written / read per day (last 30 days)", [(f"increase(node_disk_written_bytes_total{{{dev}}}[$__interval])", "{{device}} written"),
                                                    (f"increase(node_disk_read_bytes_total{{{dev}}}[$__interval])", "{{device}} read")],
         "bytes", w=8, bars=True, interval="1d", time_from="30d", min=None, mirror=".* read")
    b.bars("rated life used", [(m("storage_disk_wear_percent"), "{{disk}}")], w=8, h=8, steps=[(80.0, YELLOW), (95.0, "red")],
           desc="NVMe percent used; SATA SSD 100 - endurance remaining; HDDs don't report one")

    b.row("i/o")
    b.ts("throughput (read above, write below)", [(f"rate(node_disk_read_bytes_total{{{dev}}}{RI})", "{{device}} read"),
                                                  (f"rate(node_disk_written_bytes_total{{{dev}}}{RI})", "{{device}} write")],
         "Bps", w=6, min=None, mirror=".* write")
    b.ts("operations / s", [(f"rate(node_disk_reads_completed_total{{{dev}}}{RI})", "{{device}} reads"),
                            (f"rate(node_disk_writes_completed_total{{{dev}}}{RI})", "{{device}} writes")], "ops", w=6, fill=0)
    b.ts("latency per operation", [(f"1000 * rate(node_disk_read_time_seconds_total{{{dev}}}{RI}) / rate(node_disk_reads_completed_total{{{dev}}}{RI})",
                                    "{{device}} read"),
                                   (f"1000 * rate(node_disk_write_time_seconds_total{{{dev}}}{RI}) / rate(node_disk_writes_completed_total{{{dev}}}{RI})",
                                    "{{device}} write")], "ms", w=6, fill=0,
         desc="average time a request spent queued and served; an HDD's tens of ms are normal, an NVMe's should be well under 1")
    b.ts("busy · queue depth", [(f"100 * rate(node_disk_io_time_seconds_total{{{dev}}}{RI})", "{{device}} busy %"),
                                (f"rate(node_disk_io_time_weighted_seconds_total{{{dev}}}{RI})", "{{device}} queue")],
         "percent", w=6, fill=0, **right(".* queue", "short"))
    return b


# ---- gpu: every card's sensors, and who uses them -----------------------------------------------------------
def gpu(c: Ctx) -> Board | None:
    if not c.gpu:
        return None
    b = c.board("gpu", "gpu", refresh="10s", time_from="now-3h")
    m, g = c.m, c.cfg["gpu"]
    d = '{gpu!="iGPU"}'
    b.row("now")
    b.stat("busy", m("gpu_busy_percent") + d, "percent", steps=PCT, decimals=0)
    b.stat("VRAM used", m("gpu_vram_used_bytes") + d, "bytes")
    b.stat("VRAM", f'100 * {m("gpu_vram_used_bytes")}{d} / {m("gpu_vram_total_bytes")}{d}', "percent",
           steps=[(g["vram"][0] - 15, YELLOW), (g["vram"][0], "red")], decimals=0)
    b.stat("power", m("gpu_power_watts") + d, "watt", decimals=0, steps=[(g["power"][0], YELLOW), (g["power"][1], "red")])
    b.stat("hot spot", f'{m("gpu_temp_celsius")}{{gpu!="iGPU",sensor="junction"}}', "celsius", decimals=0,
           steps=[(g["hot"][0] - 5, YELLOW), (g["hot"][1], "red")])
    b.stat("memory temp", f'{m("gpu_temp_celsius")}{{gpu!="iGPU",sensor="mem"}}', "celsius", decimals=0, steps=TEMP)
    b.stat("fan", m("gpu_fan_rpm") + d, "rotrpm", decimals=0)
    b.stat("core clock", m("gpu_sclk_mhz") + d, "mhz", decimals=0)

    b.row("cards")
    b.live("every card", "gpus",
           [Col(key="level", header="", map=DOT, width=30), Col(key="gpu", width=110), Col(key="card", width=60, wide=110),
            Col(key="busy", unit="percent", width=60), Col(key="vram_used", header="vram", unit="bytes", width=80),
            Col(key="vram_total", header="of", unit="bytes", width=70), Col(key="gtt_used", header="gtt", unit="bytes", width=70, wide=100),
            Col(key="power", unit="watt", width=60), Col(key="temp_edge", header="edge", unit="celsius", width=60),
            Col(key="temp_hot", header="hot", unit="celsius", width=60), Col(key="temp_mem", header="mem", unit="celsius", width=60, wide=100),
            Col(key="fan", unit="rotrpm", width=70, wide=110), Col(key="sclk", header="sclk", unit="mhz", width=70, wide=120),
            Col(key="mclk", header="mclk", unit="mhz", width=70, wide=120)],
           w=24, h=5, desc="sysfs of every DRM card with VRAM (no ROCm needed)")

    b.row("over time")
    b.ts("busy", [(m("gpu_busy_percent"), "{{gpu}}")], "percent", w=8, max=100)
    b.ts("VRAM · GTT", [(m("gpu_vram_used_bytes"), "{{gpu}} vram"), (m("gpu_gtt_used_bytes"), "{{gpu}} gtt")], "bytes", w=8)
    b.ts("power · fan", [(m("gpu_power_watts") + d, "watts"), (m("gpu_fan_rpm") + d, "fan rpm")], w=8, fill=4,
         **right("fan rpm", "rotrpm"))
    b.ts("temperatures", [(m("gpu_temp_celsius"), "{{gpu}} {{sensor}}")], "celsius", w=12, fill=4)
    b.ts("clocks", [(m("gpu_sclk_mhz") + d, "core"), (m("gpu_mclk_mhz") + d, "memory")], "mhz", w=12, fill=4)

    if g["processes"]:
        b.row("processes")
        b.live("processes on the GPUs", "gpu_procs",
               [Col(key="process", width=160), Col(key="pid", width=70), Col(key="gpu", width=100),
                Col(key="vram", unit="bytes", width=80), Col(key="gtt", unit="bytes", width=80),
                Col(key="gfx", header="gfx %", unit="percent", width=70), Col(key="compute", header="compute %", unit="percent", width=90)],
               w=10, h=10, desc="from /proc/<pid>/fdinfo: the machine user's own processes (root's are not readable)")
        b.ts("VRAM per process", [(f'topk(8, sum by (process) ({m("gpu_process_vram_bytes")}))', "{{process}}")],
             "bytes", w=7, h=10, stack=True, fill=30)
        b.ts("GFX busy per process", [(f'topk(8, 100 * sum by (process) (rate({m("gpu_process_gfx_seconds_total")}{RI})))',
                                       "{{process}}"), (f'topk(8, 100 * sum by (process) (rate({m("gpu_process_compute_seconds_total")}{RI}))) > 0',
                                                        "{{process}} compute")],
             "percent", w=7, h=10, fill=4)
        b.ts("VRAM per container", [(f'{m("container_vram_bytes")} > 0', "{{container}}")], "bytes", w=12, fill=6,
             desc="dmem cgroup: GPU memory charged to each container")
        if "ollama" in c.kinds:
            b.ts("ollama models · VRAM", [(m("app_ollama_models_loaded"), "models loaded"),
                                          (m("app_ollama_vram_bytes"), "vram")], w=12, fill=4, **right("vram", "bytes"))
    return b


# ---- containers & apps ---------------------------------------------------------------------------------------
def containers(c: Ctx) -> Board:
    b = c.board("containers", "containers & apps")
    m = c.m
    cpu = f"rate({m('container_cpu_seconds_total')}{RI})"
    b.row("now")
    b.stat("running", f'count({m("container_info")}{{state="running"}}) or vector(0)', graph=False)
    b.stat("not ok", f'count({m("container_health")} > 0) or vector(0)', graph=False, steps=[(1, YELLOW), (2, "red")],
           desc="containers whose health is warn or crit")
    b.stat("CPU, all", f"100 * sum({cpu})", "percent", decimals=0, desc="% of one core", steps=[(800, YELLOW), (2400, "red")])
    b.stat("memory", f"sum({m('container_memory_bytes')})", "bytes")
    b.stat("VRAM in containers", f"sum({m('container_vram_bytes')})", "bytes")
    b.stat("log errors / min", f"60 * sum(rate({m('container_log_errors_total')}[5m]))", decimals=1,
           steps=[(1, YELLOW), (10, "red")])
    b.stat("network in", f"sum(rate({m('container_network_receive_bytes_total')}{RI}))", "Bps")
    b.stat("network out", f"sum(rate({m('container_network_transmit_bytes_total')}{RI}))", "Bps")

    b.row("every container")
    b.live("containers", "containers",
           [Col(key="level", header="", map=DOT, width=30), Col(key="name", header="container", width=190),
            Col(key="project", width=100, wide=150), Col(key="cpu", unit="percent", width=60),
            Col(key="mem", unit="bytes", width=70), Col(key="rx", header="net ↓", unit="Bps", width=75, wide=100),
            Col(key="tx", header="net ↑", unit="Bps", width=75, wide=100), Col(key="log", header="log/s", width=60, wide=120),
            Col(key="err", header="err/s", width=60, wide=120), Col(key="pids", width=50, wide=150),
            Col(key="vram", unit="bytes", width=70, wide=150), Col(key="app_level", header="", map=DOT, width=30),
            Col(key="app", level="app_level")],
           w=24, h=16, desc="cpu: % of one core · mem: rss+cache−inactive · log: lines/s from the container's log · "
                            "app: the service's own status endpoint, probed every few seconds")

    b.row("resources per container")
    b.ts("CPU (% of one core)", [(f"100 * {cpu}", "{{container}}")], "percent", w=12, h=10, stack=True, legend="right")
    b.ts("memory", [(m("container_memory_bytes"), "{{container}}")], "bytes", w=12, h=10, stack=True, legend="right")
    b.ts("network (in above, out below)", [(f"rate({m('container_network_receive_bytes_total')}{RI})", "{{container}} in"),
                                           (f"rate({m('container_network_transmit_bytes_total')}{RI})", "{{container}} out")],
         "Bps", w=12, min=None, legend="hidden", mirror=".* out")
    b.ts("log lines / s", [(f"rate({m('container_log_lines_total')}{RI})", "{{container}}")], w=6, stack=True, legend="hidden")
    b.ts("error lines / s", [(f"rate({m('container_log_errors_total')}{RI})", "{{container}}")], w=6, stack=True, legend="hidden")
    b.ts("pids", [(m("container_pids"), "{{container}}")], w=12, legend="hidden", fill=0)
    b.ts("health (0 ok · 1 warn · 2 crit)", [(m("container_health"), "{{container}}")], w=12, fill=0, legend="hidden", max=2)

    a = lambda name: m(f"app_{name}")  # noqa: E731
    if "postgres" in c.kinds:
        b.row("postgres")
        b.ts("transactions / s", [(f"rate({a('postgres_xact_commit_total')}{RI})", "{{container}} commits"),
                                  (f"rate({a('postgres_xact_rollback_total')}{RI})", "{{container}} rollbacks")], "ops", w=6)
        b.ts("connections", [(a("postgres_connections"), "{{container}}"),
                             (a("postgres_connections_active"), "{{container}} active")], w=6, fill=4)
        b.ts("buffer cache hit", [(f"100 * rate({a('postgres_blocks_hit_total')}{RI}) / (rate({a('postgres_blocks_hit_total')}"
                                   f"{RI}) + rate({a('postgres_blocks_read_total')}{RI}))", "{{container}}")],
             "percent", w=6, max=100, fill=0)
        b.ts("rows written / s · size", [(f"rate({a('postgres_tuples_written_total')}{RI})", "{{container}} rows/s"),
                                         (a("postgres_size_bytes"), "{{container}} size")], w=6, fill=4,
             **right(".* size", "bytes"))
    if "redis" in c.kinds:
        b.row("redis")
        b.ts("ops / s", [(a("redis_ops_per_second"), "{{container}}")], "ops", w=6)
        b.ts("clients", [(a("redis_clients"), "{{container}}")], w=6, fill=4)
        b.ts("memory", [(a("redis_memory_bytes"), "{{container}}")], "bytes", w=6, fill=4)
        b.ts("keyspace hit rate", [(f"100 * rate({a('redis_keyspace_hits_total')}{RI}) / (rate({a('redis_keyspace_hits_total')}"
                                    f"{RI}) + rate({a('redis_keyspace_misses_total')}{RI}))", "{{container}}")],
             "percent", w=6, max=100, fill=0)
    if "elasticsearch" in c.kinds or "logstash" in c.kinds:
        b.row("elastic")
        if "elasticsearch" in c.kinds:
            b.ts("indexing · search", [(f"rate({a('elasticsearch_index_total')}{RI})", "docs indexed/s"),
                                       (f"rate({a('elasticsearch_query_total')}{RI})", "queries/s")], "ops", w=6)
            b.ts("documents · store", [(a("elasticsearch_docs"), "docs"), (a("elasticsearch_store_bytes"), "store")],
                 w=6, fill=4, **right("store", "bytes"))
        if "logstash" in c.kinds:
            b.ts("logstash events / s", [(f"rate({a('logstash_events_in_total')}{RI})", "in"),
                                         (f"rate({a('logstash_events_out_total')}{RI})", "out")], "ops", w=6)
            b.ts("JVM heap · GC", [(a("elasticsearch_heap_percent"), "elasticsearch heap %"),
                                   (a("logstash_heap_percent"), "logstash heap %"),
                                   (f"100 * (rate({a('logstash_gc_old_seconds_total')}{RI}) + rate({a('logstash_gc_young_seconds_total')}{RI}))",
                                    "logstash % of time in GC")], "percent", w=6, max=100, fill=4,
                 desc="a JVM stuck near 100% heap collects constantly (logstash with a 256 MB heap: 40% of a core)")
    if "ollama" in c.kinds:
        b.row("ollama")
        b.ts("requests / s", [(f"rate({a('ollama_requests_total')}{RI})", "requests"),
                              (f"rate({a('ollama_requests_failed_total')}{RI})", "failed")], "reqps", w=8)
        b.ts("tokens / s (last generation)", [(a("ollama_generate_tokens_per_second"), "generate"),
                                              (a("ollama_prompt_tokens_per_second"), "prompt")], w=8, fill=4)
        b.ts("models loaded · VRAM", [(a("ollama_models_loaded"), "loaded"), (a("ollama_vram_bytes"), "vram")], w=8, fill=4,
             **right("vram", "bytes"))
    obs = [k for k in ("prometheus", "grafana", "kibana", "qdrant", "phoenix", "langgraph") if k in c.kinds]
    if obs:
        b.row("observability and AI services")
        if "prometheus" in c.kinds:
            b.ts("prometheus samples / s", [(f"rate({a('prometheus_samples_appended_total')}{RI})", "{{container}}")], w=8, fill=4)
        if "grafana" in c.kinds or "kibana" in c.kinds:
            b.ts("grafana · kibana requests / s", [(f"rate({a('grafana_http_requests_total')}{RI})", "{{container}}"),
                                                    (a("kibana_requests_per_second"), "kibana")], "reqps", w=8, fill=4)
        if "qdrant" in c.kinds:
            b.ts("qdrant vectors", [(a("qdrant_vectors"), "{{container}}")], w=8, fill=4)
        if "phoenix" in c.kinds:
            b.ts("phoenix traces", [(a("phoenix_traces"), "total"), (f"60 * rate({a('phoenix_traces')}[5m])", "new / min")],
                 w=8, fill=4, **right("new / min"))
        if "langgraph" in c.kinds:
            b.ts("langgraph", [(a("langgraph_threads"), "threads"), (a("langgraph_assistants"), "assistants")], w=8, fill=4)
    if c.http_apps or obs:
        lat = [(f"1000 * {a(n + '_health_seconds')}", n) for n in c.http_apps]
        lat += [(f"1000 * {a(k + '_health_seconds')}", k) for k in ("langgraph", "phoenix") if k in c.kinds]
        if "kibana" in c.kinds:
            lat.append((a("kibana_response_avg_ms"), "kibana avg"))
        b.ts("endpoint latency", lat, "ms", w=8, fill=0)
    return b


# ---- network ---------------------------------------------------------------------------------------------------
def network(c: Ctx) -> Board | None:
    if not c.cfg["net"]["enabled"]:
        return None
    b = c.board("network", "network")
    m = c.m
    rx, tx = f"node_network_receive_bytes_total{{{c.nic_sel}}}", f"node_network_transmit_bytes_total{{{c.nic_sel}}}"
    ping = '{probe!="dns lookup"}'

    def rtt(sel: str, window: str = RI) -> str:   # average answered round trip from the exporter's running sums
        return (f"rate({m('net_probe_rtt_seconds_total')}{sel}{window}) / (rate({m('net_probe_sent_total')}{sel}{window})"
                f" - rate({m('net_probe_lost_total')}{sel}{window}))")

    def loss(sel: str, window: str = RI) -> str:
        return f"100 * rate({m('net_probe_lost_total')}{sel}{window}) / rate({m('net_probe_sent_total')}{sel}{window})"

    b.row("now")
    b.stat(f"{c.nic} in", f"rate({rx}{RI})", "Bps", w=4)
    b.stat(f"{c.nic} out", f"rate({tx}{RI})", "Bps", w=4)
    b.stat("received, last 24h", f"increase({rx}[24h])", "bytes", w=4, graph=False)
    b.stat("sent, last 24h", f"increase({tx}[24h])", "bytes", w=4, graph=False)
    b.stat(f"{c.nic} link", f"8 * node_network_speed_bytes{{{c.nic_sel}}}", "bps", w=4, graph=False,
           steps=[(1e9, YELLOW), (2.4e9, "green")], base="red", desc="negotiated speed")
    b.stat("TCP established", "node_netstat_Tcp_CurrEstab", w=4)
    b.stat("gateway round trip", rtt('{probe="gateway"}', "[5m]"), "s", w=4, decimals=1,
           steps=[(0.02, YELLOW), (0.1, "red")], desc="ICMP echo every few seconds, average over 5 minutes")
    b.stat("internet round trip", rtt('{probe="internet v4"}', "[5m]"), "s", w=4, decimals=0,
           steps=[(0.08, YELLOW), (0.2, "red")], desc="average over 5 minutes")
    b.stat("internet loss", loss('{probe="internet v4"}', "[5m]"), "percent", w=4, decimals=1,
           steps=[(1, YELLOW), (5, "red")], desc="share of echoes unanswered within 1 s, last 5 minutes")
    b.stat("TCP retransmits", "100 * rate(node_netstat_Tcp_RetransSegs[5m]) / rate(node_netstat_Tcp_OutSegs[5m])", "percent",
           w=4, decimals=2, steps=[(1, YELLOW), (3, "red")], desc="share of sent segments that were resends, last 5 minutes")
    b.stat("LAN-reachable ports", f'sum({m("net_listeners")}{{firewall!="blocked"}})', w=4, graph=False,
           desc="listening sockets the firewall lets LAN traffic reach (the exposure table lists them)")
    b.stat("firewall", m("net_firewalld_running"), w=4, graph=False, base="red", steps=[(1, "green")],
           mappings={"1": ("running", "green"), "0": ("NOT RUNNING", "red")})

    b.row("interfaces and latency")
    b.live("interfaces", "interfaces",
           [Col(key="level", header="", map=DOT, width=30), Col(key="name", header="interface", width=90),
            Col(key="link", width=170), Col(key="rx", header="↓", unit="Bps", width=80), Col(key="tx", header="↑", unit="Bps", width=80),
            Col(key="errs", width=60, wide=100), Col(key="drops", width=60, wide=100),
            Col(key="rx_total", header="↓ since boot", unit="bytes", width=100, wide=110),
            Col(key="tx_total", header="↑ since boot", unit="bytes", width=100, wide=110)],
           w=14, h=10, desc="the host's interfaces, then the containers' side: pasta (their way out) and each bridge")
    b.live("latency", "latency",
           [Col(key="level", header="", map=DOT, width=30), Col(key="probe", width=100), Col(key="target", width=150),
            Col(key="now_ms", header="now", unit="ms", width=70), Col(key="avg_ms", header="avg 1m", unit="ms", width=70),
            Col(key="loss_pct", header="loss", unit="percent", width=60)],
           w=10, h=10, desc="ICMP echo through unprivileged ping sockets, and a name lookup")

    b.row("throughput")
    b.ts(f"{c.nic} (received above, sent below)", [(f"rate({rx}{RI})", "received"), (f"rate({tx}{RI})", "sent")], "Bps",
         w=16, h=9, min=None, mirror="sent")
    b.ts(f"{c.nic} per day (last 30 days)", [(f"increase({rx}[$__interval])", "received"),
                                             (f"increase({tx}[$__interval])", "sent")],
         "bytes", w=8, h=9, min=None, bars=True, interval="1d", time_from="30d", mirror="sent",
         desc="days end at midnight UTC")
    b.ts("every interface (in + out)", [(f'sum by (device) (rate(node_network_receive_bytes_total{{device!~"veth.*"}}{RI}) + '
                                         f'rate(node_network_transmit_bytes_total{{device!~"veth.*"}}{RI}))', "{{device}}")],
         "Bps", w=8, fill=4, desc="lo is the machine's own services talking to each other")
    b.ts(f"{c.nic} packets / s", [(f"rate(node_network_receive_packets_total{{{c.nic_sel}}}{RI})", "received"),
                                  (f"rate(node_network_transmit_packets_total{{{c.nic_sel}}}{RI})", "sent")],
         "pps", w=8, min=None, mirror="sent")
    b.ts("containers' side (in above, out below)",
         [(f"rate({m('net_podman_receive_bytes_total')}{RI})", "{{network}} in"),
          (f"rate({m('net_podman_transmit_bytes_total')}{RI})", "{{network}} out")], "Bps", w=8, min=None, mirror=".* out",
         desc="pasta = everything containers exchange with the host and the LAN; a bridge = into that network's containers")

    b.row("latency over time")
    b.ts("round trip", [(rtt(ping) + f" * on (probe) group_left (target) {m('net_probe_info')}", "{{probe}} {{target}}")],
         "s", w=12, fill=0, legend="right", desc="average per step")
    b.ts("packet loss", [(loss(ping), "{{probe}}")], "percent", w=6, max=100, fill=20)
    b.ts("worst round trip per minute", [(m("net_probe_rtt_max_seconds") + ping, "{{probe}}")], "s", w=6, fill=0)
    b.ts("name lookups", [(rtt('{probe="dns lookup"}'), "lookup time"),
                          (f'60 * rate({m("net_probe_lost_total")}{{probe="dns lookup"}}{RI})', "failures / min")],
         "s", w=8, fill=4, **right("failures / min", "short"),
         desc=f"getaddrinfo({c.cfg['net']['lookup']}) every few seconds; mostly cached, so a jump means trouble upstream")
    b.ts("LAN neighbors (ARP/NDP)", [(m("net_neighbors"), "{{state}}")], w=8, fill=4)
    b.ts("ICMP / s", [(f"rate(node_netstat_Icmp_InMsgs{RI})", "v4 in"), (f"rate(node_netstat_Icmp_OutMsgs{RI})", "v4 out"),
                      (f"rate(node_netstat_Icmp6_InMsgs{RI})", "v6 in"), (f"rate(node_netstat_Icmp6_OutMsgs{RI})", "v6 out")],
         w=8, fill=0)

    b.row("tcp and udp")
    b.live("tcp · udp now", "tcp", [Col(key="proto", header="", width=50), Col(key="text", header="")], w=24, h=4,
           desc="sockets by state, opens, failures, retransmits, resets, listen-queue drops, conntrack fill")
    b.ts("established connections by peer", [(m("net_connections"), "{{scope}}")], w=8, stack=True, fill=30,
         desc="loopback = the machine's services and tools; lan = private, link-local or the machine's own prefixes")
    b.ts("socket states", [("node_netstat_Tcp_CurrEstab", "established"), ("node_sockstat_TCP_tw", "time-wait"),
                           ("node_sockstat_TCP_orphan", "orphaned"), ("node_sockstat_TCP_inuse + node_sockstat_TCP6_inuse", "in use")],
         w=8, fill=4)
    b.ts("connections / s", [(f"rate(node_netstat_Tcp_ActiveOpens{RI})", "opened out"),
                             (f"rate(node_netstat_Tcp_PassiveOpens{RI})", "accepted in"),
                             (f"rate({m('net_tcp_attempt_fails_total')}{RI})", "failed connects"),
                             (f"rate({m('net_tcp_estab_resets_total')}{RI})", "established reset"),
                             (f"rate(node_netstat_Tcp_OutRsts{RI})", "resets sent")], w=8, fill=0)
    b.ts("retransmits", [(f"100 * rate(node_netstat_Tcp_RetransSegs{RI}) / rate(node_netstat_Tcp_OutSegs{RI})", "% of segments sent"),
                         (f"rate(node_netstat_TcpExt_TCPTimeouts{RI})", "timeouts / s"),
                         (f"rate(node_netstat_TcpExt_TCPSynRetrans{RI})", "SYN resends / s")], "percent", w=6, fill=4,
         **right(".*/ s", "short"))
    b.ts("drops / s", [(f"rate(node_netstat_TcpExt_ListenOverflows{RI})", "listen queue full"),
                       (f"rate(node_netstat_TcpExt_ListenDrops{RI})", "listen drops"),
                       (f"rate(node_netstat_TcpExt_TCPRcvQDrop{RI})", "receive queue"),
                       (f"sum(rate(node_softnet_dropped_total{RI}))", "softnet backlog"),
                       (f"sum(rate(node_softnet_times_squeezed_total{RI}))", "softnet squeezed")], w=6, fill=0,
         desc="all of these should sit at zero; listen-queue drops mean a service is not accepting fast enough")
    b.ts("udp / s", [(f"rate(node_netstat_Udp_InDatagrams{RI}) + rate(node_netstat_Udp6_InDatagrams{RI})", "in"),
                     (f"rate(node_netstat_Udp_OutDatagrams{RI}) + rate(node_netstat_Udp6_OutDatagrams{RI})", "out"),
                     (f"rate(node_netstat_Udp_NoPorts{RI}) + rate(node_netstat_Udp6_NoPorts{RI})", "to closed ports"),
                     (f"rate(node_netstat_Udp_RcvbufErrors{RI}) + rate(node_netstat_Udp_SndbufErrors{RI})", "buffer errors")],
         w=6, fill=0)
    b.ts("conntrack", [("node_nf_conntrack_entries", "entries"), (f"rate(node_nf_conntrack_stat_drop{RI})", "drops / s")],
         w=6, fill=4, **right("drops / s"), desc="the firewall's connection table; a full table drops new connections")

    b.row("who is talking")
    b.live("connections off the machine, busiest first", "connections",
           [Col(key="peer", width=260), Col(key="service", width=130), Col(key="rx", header="↓", unit="Bps", width=80),
            Col(key="tx", header="↑", unit="Bps", width=80), Col(key="rtt_ms", header="rtt", unit="ms", width=70, wide=90),
            Col(key="scope", width=70, wide=110), Col(key="process")],
           w=14, h=10, desc="TCP peers by throughput: per-socket byte counters from tcp_info (ss -ti)")
    b.live("services over loopback", "loopback",
           [Col(key="service", width=150), Col(key="port", width=60), Col(key="conns", width=60),
            Col(key="rx", header="in", unit="Bps", width=80), Col(key="tx", header="out", unit="Bps", width=80)],
           w=10, h=10, desc="the server end of every TCP connection on loopback, per listening port")
    b.ts("off the machine, per process (received above, sent below)",
         [(f"rate({m('net_process_receive_bytes_total')}{RI}) > 0", "{{process}} · {{scope}} ↓"),
          (f"rate({m('net_process_transmit_bytes_total')}{RI}) > 0", "{{process}} · {{scope}} ↑")], "Bps", w=12, h=10,
         min=None, legend="right", mirror=".*↑", desc="TCP only, from each socket's tcp_info byte counters")
    b.ts("loopback services (requests above, responses below)",
         [(f"rate({m('net_service_receive_bytes_total')}{RI}) > 0", "{{service}} :{{port}} ↓"),
          (f"rate({m('net_service_transmit_bytes_total')}{RI}) > 0", "{{service}} :{{port}} ↑")], "Bps", w=12, h=10,
         min=None, legend="right", mirror=".*↑")
    b.ts("containers, busiest 10", [(f"topk(10, rate({m('container_network_receive_bytes_total')}{RI}) + "
                                     f"rate({m('container_network_transmit_bytes_total')}{RI}))", "{{container}}")],
         "Bps", w=24, stack=True, legend="right", desc="in + out of each container's own netns (host-network ones left out)")

    b.row("exposure")
    b.live("listening beyond loopback", "listeners",
           [Col(key="level", header="", map=DOT, width=30), Col(key="port", width=60), Col(key="proto", width=70),
            Col(key="owner", width=220), Col(key="addrs", width=120, wide=110),
            Col(key="firewall", width=130, map={"open": ("open to the LAN", "orange"), "source-limited": ("open to a subnet", "blue"),
                                                "blocked": ("blocked", "green"), "no firewall": ("NO FIREWALL", "red")}),
            Col(key="why", header="allowed by")],
           w=14, h=13, desc="every socket bound beyond loopback, its owner and what the firewall does with LAN traffic to it")
    b.ts("LAN-facing listeners", [(m("net_listeners"), "{{firewall}}"), (m("net_loopback_listeners"), "loopback only")],
         w=10, h=13, fill=4, **right("loopback only"), desc="a step up in 'open' means a new port became reachable from the LAN")

    b.row("interface health")
    b.ts("errors / s", [(f'sum by (device) (rate(node_network_receive_errs_total{{device!~"veth.*"}}{RI}) + '
                         f'rate(node_network_transmit_errs_total{{device!~"veth.*"}}{RI}))', "{{device}}")], w=8, fill=0)
    b.ts("drops / s", [(f'rate(node_network_receive_drop_total{{device!~"veth.*"}}{RI})', "{{device}} in"),
                       (f'rate(node_network_transmit_drop_total{{device!~"veth.*"}}{RI})', "{{device}} out")], w=8, fill=0)
    b.ts("link speed · carrier changes", [('8 * node_network_speed_bytes{device=~"en.*|wl.*"} > 0', "{{device}} speed"),
                                          (f'increase(node_network_carrier_changes_total{{device=~"en.*|wl.*"}}{RI}) > 0',
                                           "{{device}} link changes")],
         "bps", w=8, fill=0, **right(".*link changes", "short"))
    return b


# ---- agents: what the AI agents are doing right now, and what it costs -------------------------------------------
STATE = {"working": ("working", "green"), "needs you": ("needs you", YELLOW), "waiting": ("waiting", "blue"),
         "idle": ("idle", "text"), "ended": ("ended", "text")}
EVENT = {"prompt": ("prompt", "blue"), "permission": ("permission", YELLOW), "denied": ("denied", "orange"),
         "notification": ("notification", YELLOW), "question": ("question", YELLOW), "stop failed": ("stop failed", "red"),
         "subagent": ("subagent", "purple"), "subagent done": ("subagent done", "purple")}
STATUS = {"running": ("running", "blue"), "ok": ("ok", "green"), "failed": ("failed", "red")}
VERDICT = {"noise": ("noise", "text"), "benign": ("benign", "green"), "degraded": ("degraded", YELLOW),
           "suspicious": ("suspicious", "orange"), "critical": ("critical", "red")}


def agents(c: Ctx) -> Board | None:
    a = c.cfg["agents"]
    if not a["enabled"]:
        return None
    b = c.board("agents", "agents", refresh="5s", time_from="now-3h")
    m = c.m
    tokens = "claude_code_token_usage_tokens_total"
    cc = "[2m]"   # Claude Code's series come federated every 30 s: $__rate_interval (≈4× this Prometheus's 5 s) is too short
    b.row("now")
    b.stat("agents", f"sum({m('agents_processes')})", decimals=0, desc="Claude Code processes on the machine: "
           "the CLI, the VS Code extension's, headless runs")
    if a["observe"]:
        b.stat("working", f'{m("agents_sessions")}{{state="working"}}', decimals=0,
               desc="sessions with a tool running or activity in the last 2 minutes (Agents Observe)")
        b.stat("needs you", f'{m("agents_sessions")}{{state="needs you"}}', decimals=0, steps=[(1, YELLOW)],
               desc="sessions whose last event asks their person something: a permission, a notification, a question")
        b.stat("calls / min", f"60 * sum(rate({m('agents_tool_calls_total')}{RI})) or vector(0)", decimals=1,
               desc="tool calls per minute, all sessions")
        b.stat("failed, 1h", f"sum(increase({m('agents_tool_failures_total')}[1h])) or vector(0)", decimals=0,
               steps=[(1, YELLOW), (20, "red")], desc="tool calls that failed in the last hour")
    if a["otel"]:
        b.stat("out tok/min", f'60 * sum(rate({tokens}{{type="output"}}{cc})) or vector(0)', decimals=0,
               desc="output tokens per minute: Claude Code's own OTel metrics, every machine that exports to the collector")
        b.stat("cost 24h", "sum(increase(claude_code_cost_usage_USD_total[24h])) or vector(0)", "currencyUSD",
               decimals=2, desc="Claude Code's cost estimate (API list prices; a subscription is billed differently)")
    if a["ollama"]:
        b.stat("LLM VRAM", f"sum({m('agents_llm_vram_bytes')}) or vector(0)", "bytes", graph=False,
               mappings={"0": ("idle", "text")}, desc="VRAM the models Ollama has loaded hold")
    stats = b.rows[-1].panels   # one line of stats, however many the machine file turned on
    for i, s in enumerate(stats):
        s.w = 24 // len(stats) + (1 if i < 24 % len(stats) else 0)

    if a["observe"]:
        b.row("sessions · the stream")
        b.live("sessions, the ones that need you first", "agent_sessions",
               [Col(key="level", header="", map=DOT, width=30), Col(key="state", map=STATE, width=90),
                Col(key="host", width=70, wide=100), Col(key="project", width=130), Col(key="session", link="url", width=90),
                Col(key="prompts", width=70, wide=120), Col(key="tools", width=60), Col(key="running", header="now", width=50),
                Col(key="events", width=70, wide=140), Col(key="last", width=60), Col(key="doing", header="last event")],
               w=24, h=8, desc="Agents Observe's sessions with activity in the last hour; the session opens in its dashboard")
        b.live("every prompt, tool call, subagent and stop, newest first", "agent_events",
               [Col(key="level", header="", map=DOT, width=30), Col(key="time", width=80),
                Col(key="host", width=60, wide=120), Col(key="project", width=110, wide=90),
                Col(key="session", link="url", width=80, wide=140), Col(key="agent", width=90, wide=160),
                Col(key="event", map=EVENT, width=110), Col(key="tool", width=90), Col(key="what", header="given"),
                Col(key="status", map=STATUS, width=70), Col(key="seconds", header="took", unit="s", width=80),
                Col(key="result", header="came back", wide=150)],
               w=24, h=16, desc="the hook events Claude Code reports: what each tool call was given and what came back "
                                "(full payloads: the session link)")

    b.row("rates")
    if a["observe"]:
        b.ts("hook events / min", [(f"60 * sum by (event) (rate({m('agents_events_total')}{RI})) > 0", "{{event}}")],
             w=8, stack=True, legend="right")
        b.ts("tool calls / min", [(f"60 * sum by (tool) (rate({m('agents_tool_calls_total')}{RI})) > 0", "{{tool}}"),
                                  (f"60 * sum(rate({m('agents_tool_failures_total')}{RI})) > 0", "failed")],
             w=8, stack=True, legend="right", **right("failed"))
    if a["otel"]:
        b.ts("tokens / min", [(f"60 * sum by (type) (rate({tokens}{cc})) > 0", "{{type}}")], w=8, stack=True,
             legend="right", desc="input, output, cache read, cache creation (Claude Code OTel)")
        b.ts("cost / hour by model", [(f"3600 * sum by (model) (rate(claude_code_cost_usage_USD_total{cc})) > 0", "{{model}}")],
             "currencyUSD", w=8, stack=True, legend="right")
    b.ts("agent CPU", [(f"{m('agents_process_cpu_percent')} > 0", "{{kind}}")], "percent", w=8, stack=True,
         desc="% of one core, all agent processes of a kind")
    b.ts("agent memory", [(m("agents_process_memory_bytes"), "{{kind}}")], "bytes", w=8, stack=True)

    b.row("processes · the local LLM")
    b.live("agent processes", "agent_procs",
           [Col(key="pid", width=70), Col(key="kind", width=80), Col(key="project", width=160),
            Col(key="cpu", unit="percent", width=70), Col(key="memory", unit="bytes", width=80), Col(key="age", width=60),
            Col(key="args", header="arguments", wide=110)], w=12, h=9)
    if a["triage"]:
        b.live("triage judgments by the local LLM, last day", "agent_judgments",
               [Col(key="time", width=90), Col(key="verdict", map=VERDICT, link="url", width=90),
                Col(key="confidence", header="conf", width=50), Col(key="ident", header="source", width=120),
                Col(key="title", header="what it said")],
               w=12, h=9, desc="each verdict opens its trace in Phoenix: the prompt, the model's answer, tokens, timings")
    if a["ollama"]:
        b.ts("local LLM", [(f"{m('agents_llm_vram_bytes')}", "{{model}} VRAM"),
                           (f"60 * sum(rate({m('triage_llm_calls_total')}{RI}))", "triage calls / min")],
             "bytes", w=12, h=7, **right("triage.*", "short"), desc="models Ollama holds in VRAM, and triage's calls to it")
        b.ts("local LLM tokens / min", [(f"60 * sum by (kind) (rate({m('triage_llm_tokens_total')}{RI}))", "{{kind}}")],
             w=12, h=7, stack=True)
    return b


# ---- llm: what the local models are doing, for whom, and how fast ------------------------------------------------
REQUEST = {"running": ("running", "blue"), "ok": ("ok", "green"), "failed": ("failed", "red")}


def llm(c: Ctx) -> Board | None:
    if "ollama" not in c.kinds:
        return None
    b = c.board("llm", "local LLM", refresh="5s", time_from="now-3h")
    m = c.m
    tokens, reqs, gen = m("llm_tokens_total"), m("llm_requests_total"), m("llm_generate_seconds_total")
    b.row("now")
    b.stat("Ollama", f"max({m('llm_up')}) or vector(0)", graph=False, decimals=0,
           mappings={"1": ("up", "green"), "0": ("off", YELLOW)}, desc="off = every program that needs a local model fails or waits")
    b.stat("working on", f"sum({m('llm_requests_running')})", decimals=0, mappings={"0": ("idle", "text")},
           desc="requests a model is running now; one still waiting for its model to load is not in it")
    b.stat("models loaded", f"sum({m('llm_models_loaded')})", decimals=0, graph=False)
    b.stat("VRAM held", f"sum({m('llm_model_vram_bytes')}) or vector(0)", "bytes", mappings={"0": ("none", "text")},
           desc="by the loaded models; Ollama lets go after its keep-alive")
    b.stat("requests, 1h", f"sum(increase({reqs}[1h])) or vector(0)", decimals=0)
    b.stat("output tok/s", f"sum(increase({tokens}{{kind=\"output\"}}[10m])) / sum(increase({gen}[10m]) > 0) or vector(0)", decimals=0,
           mappings={"0": ("idle", "text")},
           desc="how fast the models wrote in the last 10 minutes, counting only the time they were writing")
    b.stat("tokens, 24h", f"sum(increase({tokens}{{kind!=\"cached\"}}[24h])) or vector(0)", decimals=1,
           desc="prompt tokens read and output tokens written, all models")
    b.stat("failed, 24h", f"sum(increase({m('llm_requests_failed_total')}[24h])) or vector(0)", decimals=0,
           steps=[(1, YELLOW), (20, "red")])

    b.row("requests")
    b.live("every request, newest first", "llm_requests",
           [Col(key="state", map=REQUEST, width=80), Col(key="time", width=80), Col(key="client", header="asked by", width=170),
            Col(key="model", width=190), Col(key="endpoint", width=150, wide=130), Col(key="took", unit="s", width=80),
            Col(key="waited", unit="s", width=80), Col(key="prompt", header="prompt tok", width=90),
            Col(key="cached", header="reused", width=80, wide=110), Col(key="output", header="output tok", width=90),
            Col(key="tps", header="tok/s", unit="short", width=70), Col(key="status", header="http", width=60, wide=120)],
           w=24, h=12, desc="from Ollama's log; no prompt or answer is read. waited = loading the model, or another request first. "
                            "unknown = asked by a program that came and went within half a second; none = refused before it reached a model")

    b.row("models")
    b.live("loaded now", "llm_models",
           [Col(key="model", width=190), Col(key="params", width=70, wide=90), Col(key="quant", width=90, wide=100),
            Col(key="context", width=80), Col(key="vram", unit="bytes", width=80),
            Col(key="gpu_pct", header="on the GPU", unit="percent", width=90),
            Col(key="unloads", header="unloads in", unit="s", width=90), Col(key="requests", width=80), Col(key="output", header="output tok", width=90)],
           w=12, h=7, desc="requests and tokens since the exporter started. Below 100% on the GPU the rest runs on the CPU, much slower")
    b.ts("VRAM by model", [(m("llm_model_vram_bytes"), "{{model}}")], "bytes", w=12, h=7, stack=True, legend="right")

    b.row("who and how much")
    b.ts("requests / min by client", [(f"60 * sum by (client) (rate({reqs}{RI})) > 0", "{{client}}")], w=8, stack=True)
    b.ts("requests / min by model", [(f"60 * sum by (model) (rate({reqs}{RI})) > 0", "{{model}}")], w=8, stack=True)
    b.ts("tokens / min", [(f"60 * sum by (kind) (rate({tokens}{RI})) > 0", "{{kind}}")], w=8, stack=True,
         desc="prompt = read, cached = reused from the prompt before, output = written")
    b.ts("tokens per hour by client", [(f'sum by (client) (increase({tokens}{{kind!="cached"}}[$__interval])) > 0', "{{client}}")],
         w=24, stack=True, bars=True, interval="1h", time_from="24h", legend="right")

    b.row("how fast")
    b.ts("output tokens / s by model", [(f'sum by (model) (rate({tokens}{{kind="output"}}{RI})) / (sum by (model) (rate({gen}{RI})) > 0)',
                                         "{{model}}")], w=8, fill=4, desc="while writing: a drop means the GPU is shared, or part of a model is on the CPU")
    b.ts("seconds per request", [(f"sum(rate({m('llm_request_seconds_total')}{RI})) / (sum(rate({reqs}{RI})) > 0)", "to the answer"),
                                 (f"sum(rate({m('llm_wait_seconds_total')}{RI})) / (sum(rate({reqs}{RI})) > 0)", "of that, waiting")],
         "s", w=8, fill=4)
    if c.gpu:
        b.ts("GPU busy · power", [(m("gpu_busy_percent") + '{gpu!="iGPU"}', "busy %"), (m("gpu_power_watts") + '{gpu!="iGPU"}', "watts")],
             "percent", w=8, fill=4, **right("watts", "watt"))
    return b


BUILDERS = {"overview": overview, "machine": machine, "storage": storage, "gpu": gpu, "containers": containers,
            "network": network, "agents": agents, "llm": llm}


def build(cfg: dict) -> list[Board]:
    c = Ctx(cfg)
    keys = cfg.get("boards") or ORDER
    out = []
    for k in keys:
        if k not in BUILDERS:
            raise SystemExit(f"unknown board {k!r}: one of {', '.join(BUILDERS)}")
        board = BUILDERS[k](c)
        if board is not None:
            out.append(board)
    return out
