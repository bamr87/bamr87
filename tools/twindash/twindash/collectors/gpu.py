"""GPUs: every DRM card with VRAM, from sysfs (busy %, VRAM, GTT, power, fan, clocks, temperatures — no ROCm or
vendor tools needed), and per process from /proc/<pid>/fdinfo: the DRM clients' VRAM, GTT and engine time.

fdinfo is only readable for our own processes (and our rootless containers'); other users' are skipped. To keep a
scan cheap, only fds whose link points into /dev/dri are read."""
from __future__ import annotations

import os
import re
from pathlib import Path

from ..util import Counter, num, read, temps

UNIT = {"": 1, "B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}


def size(v: str) -> int | None:
    m = re.match(r"\s*(\d+)\s*(\w*)", v)
    return int(m.group(1)) * UNIT.get(m.group(2), 1) if m else None


class Gpus:
    def __init__(self, cfg: dict) -> None:
        g = cfg["gpu"]
        self.names: dict[str, str] = g.get("names") or {}
        self.igpu_max = g.get("igpu_vram_max", 4 * 2**30)
        self.procs_on = g.get("processes", True)
        self.cards: list[dict] = []
        self.procs: list[dict] = []                  # one row per (pid, gpu): the gpu_procs feed
        self.by_pdev: dict[str, str] = {}             # PCI address → gpu name
        self.ctr = Counter()
        # engine time summed per (gpu, process name), from the per-pid deltas: a process that exits must not make
        # the counter go down, and one that starts counts from its first nanosecond
        self.engine_total: dict[tuple[str, str, str], float] = {}
        self.engine_prev: dict[tuple[int, str, str], int] = {}
        self.scanned = False

    def sample(self) -> None:
        cards = []
        by_pdev = {}
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
            if "-" in card.name:
                continue
            dev = card / "device"
            total = num(dev / "mem_info_vram_total")
            if not total:
                continue
            real = dev.resolve()
            hw = next((h for h in Path("/sys/class/hwmon").glob("hwmon*")
                       if (h / "device").exists() and (h / "device").resolve() == real), None)
            did = read(dev / "device")
            name = self.names.get(did) or ("iGPU" if total <= self.igpu_max else f"{card.name} {did}")
            by_pdev[real.name] = name
            power = (num(hw / "power1_average", 1e6) or num(hw / "power1_input", 1e6)) if hw else None
            cards.append({"gpu": name, "card": card.name, "busy": num(dev / "gpu_busy_percent"),
                          "vram_used": num(dev / "mem_info_vram_used"), "vram_total": total,
                          "gtt_used": num(dev / "mem_info_gtt_used"), "temps": temps(hw), "power": power,
                          "fan": num(hw / "fan1_input") if hw else None,
                          "sclk": num(hw / "freq1_input", 1e6) if hw else None,
                          "mclk": num(hw / "freq2_input", 1e6) if hw else None})
        # the discrete card first: the biggest VRAM
        self.cards = sorted(cards, key=lambda c: -(c["vram_total"] or 0))
        self.by_pdev = by_pdev
        if self.procs_on:
            self.processes()

    def processes(self) -> None:
        clients: dict[tuple[str, str], tuple[int, str, dict]] = {}   # (pdev, client id) → (pid, comm, fields)
        me = os.getpid()
        for p in os.listdir("/proc"):
            if not p.isdigit() or int(p) == me:
                continue
            try:
                fds = os.listdir(f"/proc/{p}/fd")
            except OSError:      # another user's process, or gone
                continue
            for fd in fds:
                try:
                    if not os.readlink(f"/proc/{p}/fd/{fd}").startswith("/dev/dri/"):
                        continue
                    text = Path(f"/proc/{p}/fdinfo/{fd}").read_text()
                except OSError:
                    continue
                f = {}
                for line in text.splitlines():
                    k, sep, v = line.partition(":")
                    if sep and k.startswith(("drm-", "amd-")):
                        f[k] = v.strip()
                if "drm-driver" not in f or "drm-client-id" not in f:
                    continue
                key = (f.get("drm-pdev", ""), f["drm-client-id"])
                if key not in clients:   # a client shared by fds (dup, fork) counts once
                    clients[key] = (int(p), read(f"/proc/{p}/comm"), f)
        per: dict[tuple[int, str], dict] = {}
        for (pdev, _), (pid, comm, f) in clients.items():
            gpu = self.by_pdev.get(pdev, pdev)
            r = per.setdefault((pid, gpu), {"process": comm, "pid": pid, "gpu": gpu, "vram": 0, "gtt": 0,
                                            "gfx_ns": 0, "compute_ns": 0})
            vram = f.get("drm-memory-vram") or f.get("drm-resident-vram") or f.get("drm-total-vram")
            gtt = f.get("drm-memory-gtt") or f.get("drm-resident-gtt") or f.get("drm-total-gtt")
            r["vram"] += size(vram or "") or 0
            r["gtt"] += size(gtt or "") or 0
            for eng in ("gfx", "compute"):
                ns = f.get(f"drm-engine-{eng}")
                if ns:
                    r[f"{eng}_ns"] += size(ns.removesuffix("ns").strip()) or 0
        rows, live, live_ctr = [], set(), set()
        for (pid, gpu), r in per.items():
            for eng in ("gfx", "compute"):
                key = (pid, gpu, eng)
                live.add(key)
                ns = r.pop(f"{eng}_ns")
                ck = f"{pid}\x1f{gpu}\x1f{eng}"
                live_ctr.add(ck)
                busy = self.ctr.rate(ck, ns)
                r[eng] = None if busy is None else min(100.0, busy / 1e7)   # ns per s → %
                prev = self.engine_prev.get(key)
                if prev is not None:
                    d = max(0, ns - prev)
                elif self.scanned:   # a client that appeared since the last scan: all of its time is new
                    d = ns
                else:                # the first scan: start the counters from here
                    d = 0
                self.engine_prev[key] = ns
                tk = (gpu, r["process"], eng)
                self.engine_total[tk] = self.engine_total.get(tk, 0.0) + d / 1e9
            rows.append(r)
        for key in [k for k in self.engine_prev if k not in live]:
            del self.engine_prev[key]
        for k in [k for k in self.ctr.prev if k not in live_ctr]:
            del self.ctr.prev[k]
        self.scanned = True
        self.procs = sorted(rows, key=lambda r: (-r["vram"], -r["gtt"], r["process"]))

    def by_process(self) -> dict[tuple[str, str], dict]:
        """(gpu, process name) → summed vram and gtt (running processes) and engine seconds, for the metrics."""
        out: dict[tuple[str, str], dict] = {}
        for r in list(self.procs):
            t = out.setdefault((r["gpu"], r["process"]), {})
            t["vram"] = t.get("vram", 0) + r["vram"]
            t["gtt"] = t.get("gtt", 0) + r["gtt"]
        for (gpu, proc, eng), secs in list(self.engine_total.items()):   # gone processes keep their counters
            out.setdefault((gpu, proc), {})[f"{eng}_seconds"] = secs
        return out
