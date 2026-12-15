"""The host itself, from /proc and sysfs every fast tick: CPU busy, load, memory and swap, hwmon temperatures,
mounts, NIC counters, uptime, RAPL energy where readable. Failed systemd units every slow tick."""
from __future__ import annotations

import os
import re
import socket
import time
from pathlib import Path

from ..util import Counter, read, run, temps


class Host:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg["host"]
        self.machine = cfg["machine"]["name"]
        self.nic_re = re.compile(self.cfg["nic_pattern"])
        self.cpu_prev: tuple[int, int] | None = None
        self.nic_ctr = Counter()
        self.cur: dict = {}
        self.failed: list[str] | None = None   # None until the first slow tick
        self.cpu()

    def nic(self) -> str:
        """The uplink: the configured one, else the default route's interface."""
        if self.cfg.get("nic"):
            return self.cfg["nic"]
        for line in read("/proc/net/route").splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                return f[0]
        return ""

    def cpu(self) -> float | None:
        v = [int(x) for x in read("/proc/stat").splitlines()[0].split()[1:9]]
        idle, total = v[3] + v[4], sum(v)
        prev, self.cpu_prev = self.cpu_prev, (idle, total)
        if not prev or total == prev[1]:
            return None
        return 100.0 * (1 - (idle - prev[0]) / (total - prev[1]))

    def temps(self) -> dict[str, float]:
        """hwmon temperatures of the configured chips: the CPU chip's labels as they are (Tctl, Tccd1), the others
        as chip/label (nvme/Composite); a second chip of the same name gets an index (nvme1/Composite)."""
        out: dict[str, float] = {}
        cpu_chip = self.cfg["cpu_temp"].get("chip", "")
        seen: dict[str, int] = {}
        for h in sorted(Path("/sys/class/hwmon").glob("hwmon*"), key=lambda p: int(p.name[5:] or 0)):
            chip = read(h / "name")
            if chip not in self.cfg["temps"]:
                continue
            i = seen.get(chip, 0)
            seen[chip] = i + 1
            tag = chip if i == 0 else f"{chip}{i}"
            for label, v in temps(h).items():
                out[label if chip == cpu_chip and i == 0 else f"{tag}/{label}"] = v
        return out

    def sample(self) -> dict:
        h: dict = {"cpu": self.cpu(), "at": time.time(), "ncpu": os.cpu_count() or 1}
        h["load"] = [float(x) for x in read("/proc/loadavg").split()[:3]]
        h["mem"] = {k: int(v.split()[0]) * 1024 for k, v in
                    (line.split(":", 1) for line in read("/proc/meminfo").splitlines()) if v.split()}
        h["temps"] = self.temps()
        h["mounts"] = {}
        for m in self.cfg["mounts"]:
            path = m["path"]
            try:
                st = os.statvfs(path)
            except OSError:
                h["mounts"][path] = None
                continue
            # an unmounted mount point is a plain directory on its parent: its numbers would be the parent's
            h["mounts"][path] = (st.f_blocks * st.f_frsize, (st.f_blocks - st.f_bfree) * st.f_frsize) \
                if os.path.ismount(path) else None
        nics, rates = {}, {}
        for line in read("/proc/net/dev").splitlines()[2:]:
            name, _, rest = line.partition(":")
            name, f = name.strip(), rest.split()
            if name != "lo" and len(f) >= 9 and self.nic_re.search(name):
                rx, tx = int(f[0]), int(f[8])
                nics[name] = (rx, tx, read(f"/sys/class/net/{name}/operstate"))
                r, t = self.nic_ctr.rate(f"{name}:rx", rx), self.nic_ctr.rate(f"{name}:tx", tx)
                rates[name] = (r, t) if r is not None and t is not None else None
        h["nics"], h["nic_rates"], h["nic"] = nics, rates, self.nic()
        h["uptime"] = float(read("/proc/uptime").split()[0] or 0)
        try:
            h["energy"] = int(read("/sys/class/powercap/intel-rapl:0/energy_uj")) / 1e6   # root-only on most kernels
        except ValueError:
            pass
        self.cur = h
        return h

    def slow(self) -> None:
        if not self.cfg.get("units", True):
            self.failed = []
            return
        out = []
        for scope in ([], ["--user"]):
            for line in run(["systemctl", *scope, "--failed", "--no-legend", "--plain"]).splitlines():
                if line.split():
                    out.append(("user:" if scope else "") + line.split()[0])
        self.failed = out

    def header(self) -> str:
        osr = dict(line.split("=", 1) for line in read("/etc/os-release").splitlines() if "=" in line)
        up = float(read("/proc/uptime").split()[0] or 0)
        d, h, m = int(up // 86400), int(up % 86400 // 3600), int(up % 3600 // 60)
        uptime = (f"{d}d" if d else "") + f"{h}h{m:02d}m"
        host = read("/etc/hostname") or socket.gethostname()
        return (f"{self.machine} · {host} · {osr.get('PRETTY_NAME', '').strip(chr(34))} "
                f"{osr.get('VERSION_ID', '').strip(chr(34))} · {os.uname().release.split('-')[0]} · up {uptime}")

