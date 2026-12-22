"""Containers, live: per container from cgroup v2 and /proc (no runtime call per tick) — CPU (% of one core),
memory, VRAM (dmem), pids, rx/tx of the container's own netns, log lines/s and error lines/s (k8s-file and
json-file logs tailed directly; journald logs through one `journalctl -f`). The runtime (podman or docker) is
asked only for the inventory, every few seconds.

podman is the tested path (rootless, x870e). docker is best effort: its ps/inspect formats are normalised to
podman's shape here, and its log files are usually root's, so log rates need read access to them."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from ..util import CRIT, OK, WARN, read, run

HIST = 120           # samples kept per series
LOG_CAP = 1 << 20    # bytes of appended log read per container per tick
ERR_RE = re.compile(rb"(?i)\b(error|exception|fatal|panic|traceback|critical|crit)\b")
LOG_LOCK = threading.Lock()
PORT_RE = re.compile(r"(?:(.*):)?(\d+)(?:-(\d+))?->(\d+)(?:-(\d+))?/(\w+)")
try:
    HOST_NETNS = os.readlink("/proc/self/ns/net")
except OSError:
    HOST_NETNS = ""


# ---- the runtime: podman's JSON, docker's normalised to it ------------------------------------------------
def ps(runtime: str, all_: bool = True) -> list[dict] | None:
    """Containers as podman's `ps --format json` shapes them: Id, Names [..], Labels {..}, State, Status, ExitCode,
    Pid, Image, Ports [{host_ip, host_port, container_port, range, protocol}]. None = the runtime call failed."""
    if runtime == "docker":
        return docker_ps(all_)
    raw = run([runtime, "ps", *(["-a"] if all_ else []), "--format", "json"])
    try:
        return json.loads(raw) if raw.strip() else []
    except json.JSONDecodeError:
        return None


def docker_ps(all_: bool) -> list[dict] | None:
    try:
        p = subprocess.run(["docker", "ps", *(["-a"] if all_ else []), "--no-trunc", "--format", "{{json .}}"],
                           capture_output=True, text=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode:
        return None
    out = []
    for line in p.stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        labels = {}
        for kv in (d.get("Labels") or "").split(","):
            k, sep, v = kv.partition("=")
            if sep:
                labels[k] = v
        status = d.get("Status") or ""
        m = re.match(r"Exited \((\d+)\)", status)
        ports = []
        for spec in (d.get("Ports") or "").split(", "):
            m2 = PORT_RE.fullmatch(spec.strip())
            if m2:
                hp, hp2, cp = int(m2.group(2)), m2.group(3), int(m2.group(4))
                ports.append({"host_ip": m2.group(1) or "", "host_port": hp, "container_port": cp,
                              "range": (int(hp2) - hp + 1) if hp2 else 1, "protocol": m2.group(6)})
        out.append({"Id": d.get("ID", ""), "Names": (d.get("Names") or "").split(","), "Labels": labels,
                    "State": d.get("State", ""), "Status": status, "ExitCode": int(m.group(1)) if m else 0,
                    "Pid": 0, "Image": d.get("Image", ""), "Ports": ports})
    running = [c["Id"] for c in out if c["State"] == "running"]
    if running:   # docker ps has no pid: one inspect for all the running ones
        by_id = {c["Id"]: c for c in out}
        for line in run(["docker", "inspect", "--format", "{{.Id}} {{.State.Pid}}", *running]).splitlines():
            f = line.split()
            if len(f) == 2 and f[0] in by_id and f[1].isdigit():
                by_id[f[0]]["Pid"] = int(f[1])
    return out


def port_map(ports: list[dict] | None) -> dict[int, int]:
    """container port → host port, tcp."""
    out: dict[int, int] = {}
    for p in ports or []:
        if (p.get("protocol") or "tcp") != "tcp" or not p.get("host_port"):
            continue
        for i in range(p.get("range") or 1):
            out.setdefault(int(p["container_port"]) + i, int(p["host_port"]) + i)
    return out


# ---- containers ---------------------------------------------------------------------------------------
class Ctr:
    def __init__(self, info: dict) -> None:
        self.id: str = info["Id"]
        self.hist = {"cpu": deque(maxlen=HIST), "net": deque(maxlen=HIST), "log": deque(maxlen=HIST)}
        self.cpu_prev: tuple[float, int] | None = None
        self.net_prev: tuple[float, int, int] | None = None
        self.log_pos: int | None = None
        self.log_lines = 0          # the tailers increment these under LOG_LOCK
        self.log_errs = 0
        self.log_prev: tuple[float, int, int] | None = None
        self.cgroup: Path | None = None
        self.mem_max: float | None = None
        self.log_type = self.log_path = ""
        self.cur: dict = {}       # rates and gauges for the feeds
        self.raw: dict = {}       # the underlying totals, for the exporter's counters
        self.update(info)

    def update(self, info: dict) -> None:
        labels = info.get("Labels") or {}
        self.name: str = (info.get("Names") or [self.id[:12]])[0]
        self.project: str = labels.get("com.docker.compose.project", "")
        self.service: str = labels.get("com.docker.compose.service", self.name)
        self.image: str = info.get("Image", "")
        self.state: str = info.get("State", "")
        self.status: str = info.get("Status", "")
        self.exit_code: int = info.get("ExitCode") or 0
        self.pid: int = info.get("Pid") or 0
        self.ports: dict[int, int] = port_map(info.get("Ports"))

    def health(self) -> int:
        if "unhealthy" in self.status:
            return CRIT
        if self.state == "running":
            return WARN if "starting" in self.status else OK
        return CRIT if self.state == "exited" and self.exit_code else WARN

    # every tick
    def sample(self, hooks: dict) -> None:
        cur: dict = {}
        raw: dict = {}
        if self.state != "running" or not self.cgroup:
            self.cur, self.raw = cur, raw
            for h in self.hist.values():
                h.append(None)
            return
        now = time.monotonic()
        try:
            usage = int(read(self.cgroup / "cpu.stat").split("\n", 1)[0].split()[1])
            raw["cpu_seconds"] = usage / 1e6
            prev, self.cpu_prev = self.cpu_prev, (now, usage)
            if prev and now > prev[0] and usage >= prev[1]:   # lower = the container restarted: no rate this tick
                cur["cpu"] = (usage - prev[1]) / (now - prev[0]) / 1e4
        except (IndexError, ValueError):
            pass
        try:
            current = int(read(self.cgroup / "memory.current"))
            inactive = 0
            for line in read(self.cgroup / "memory.stat").splitlines():
                if line.startswith("inactive_file "):
                    inactive = int(line.split()[1])
                    break
            cur["mem"] = max(0, current - inactive)
            cur["mem_pct"] = 100 * cur["mem"] / self.mem_max if self.mem_max else None
        except ValueError:
            pass
        try:
            cur["pids"] = int(read(self.cgroup / "pids.current"))
        except ValueError:
            pass
        vram = 0
        for line in read(self.cgroup / "dmem.current").splitlines():
            f = line.split()
            if len(f) == 2 and f[0].endswith("/vram") and f[1].isdigit():
                vram += int(f[1])
        cur["vram"] = vram
        try:
            host_net = os.readlink(f"/proc/{self.pid}/ns/net") == HOST_NETNS
        except OSError:
            host_net = False
        rx = tx = None
        if host_net:   # network_mode host: its netns counters are the whole box's
            cur["host_net"] = True
        elif dev := read(f"/proc/{self.pid}/net/dev"):
            rx = tx = 0
            for line in dev.splitlines()[2:]:
                name, _, rest = line.partition(":")
                f = rest.split()
                if name.strip() != "lo" and len(f) >= 9:
                    rx += int(f[0])
                    tx += int(f[8])
            prev, self.net_prev = self.net_prev, (now, rx, tx)
            if prev and now > prev[0] and rx >= prev[1] and tx >= prev[2]:   # lower = a new netns (restart)
                cur["rx"], cur["tx"] = (rx - prev[1]) / (now - prev[0]), (tx - prev[2]) / (now - prev[0])
        else:   # the pid from the last inventory is gone: the container is restarting
            self.net_prev = None
        self.tail_file(hooks.get(self.id))
        with LOG_LOCK:
            lines, errs = self.log_lines, self.log_errs
        prev, self.log_prev = self.log_prev, (now, lines, errs)
        if prev and now > prev[0]:
            cur["log"] = (lines - prev[1]) / (now - prev[0])
            cur["err"] = (errs - prev[2]) / (now - prev[0])
        raw.update(memory_bytes=cur.get("mem"), vram_bytes=vram, pids=cur.get("pids"), net_rx_bytes=rx, net_tx_bytes=tx,
                   log_lines=lines, log_errors=errs)
        self.cur, self.raw = cur, raw
        self.hist["cpu"].append(cur.get("cpu"))
        self.hist["net"].append(None if "rx" not in cur else cur["rx"] + cur["tx"])
        self.hist["log"].append(cur.get("log"))

    def tail_file(self, hook) -> None:
        """k8s-file / json-file logs: count the lines appended since the last tick (and feed the app's hook)."""
        if self.log_type not in ("k8s-file", "json-file") or not self.log_path:
            return
        try:
            size = os.stat(self.log_path).st_size
        except OSError:
            return
        if self.log_pos is None or size < self.log_pos:   # first sight, or the file was rotated
            self.log_pos = size
            return
        if size == self.log_pos:
            return
        try:
            with open(self.log_path, "rb") as f:
                f.seek(self.log_pos)
                chunk = f.read(min(LOG_CAP, size - self.log_pos))
        except OSError:
            return
        self.log_pos += len(chunk)
        lines = chunk.split(b"\n")
        n_lines = len(lines) - 1
        n_errs = sum(1 for ln in lines if ERR_RE.search(ln))
        if hook:
            for ln in lines:
                if self.log_type == "json-file":   # docker: {"log": "...", "stream": ..., "time": ...}
                    try:
                        entry = json.loads(ln)
                    except ValueError:
                        continue
                    hook(entry.get("log", "").encode(errors="replace"), entry.get("time", "").encode())
                    continue
                parts = ln.split(b" ", 3)   # k8s-file: "<ts> <stdout|stderr> <P|F> <message>"
                if len(parts) == 4:
                    hook(parts[3], parts[0])
        with LOG_LOCK:
            self.log_lines += n_lines
            self.log_errs += n_errs


class Inventory:
    """`<runtime> ps` + inspect, refreshed every slow tick; Ctr objects (and their history) persist across refreshes."""

    def __init__(self, runtime: str = "podman") -> None:
        self.runtime = runtime
        self.ctrs: dict[str, Ctr] = {}
        self.env: dict[str, dict[str, str]] = {}   # container id -> the few env vars the probes need
        self.error = ""

    def refresh(self) -> None:
        infos = ps(self.runtime)
        if infos is None:
            self.error = f"{self.runtime} ps failed"
            return
        self.error = ""
        new: dict[str, Ctr] = {}
        fresh: list[Ctr] = []
        for info in infos:
            c = self.ctrs.get(info["Id"])
            if c:
                was, pid = c.state, c.pid
                c.update(info)
                if c.state == "running" and (was != "running" or not c.cgroup or c.pid != pid):
                    fresh.append(c)
            else:
                c = Ctr(info)
                if c.state == "running":
                    fresh.append(c)
            new[c.id] = c
        if fresh:
            self.inspect(fresh)
        self.ctrs = new
        self.env = {k: v for k, v in self.env.items() if k in new}

    def inspect(self, ctrs: list[Ctr]) -> None:
        # Env values can hold tabs and newlines (the postgres image's do), so: fields \x1f, env entries \x1e,
        # records \x1d — not tabs and lines.
        if self.runtime == "docker":
            fmt = ('{{.Id}}\x1f{{.State.Pid}}\x1f{{.HostConfig.LogConfig.Type}}\x1f{{.LogPath}}\x1f'
                   '{{range .Config.Env}}{{.}}\x1e{{end}}\x1d')
        else:
            fmt = ('{{.Id}}\x1f{{.State.CgroupPath}}\x1f{{.HostConfig.LogConfig.Type}}\x1f{{.HostConfig.LogConfig.Path}}\x1f'
                   '{{range .Config.Env}}{{.}}\x1e{{end}}\x1d')
        by_id = {c.id: c for c in ctrs}
        for rec in run([self.runtime, "inspect", "--format", fmt, *by_id]).split("\x1d"):
            f = rec.strip("\n").split("\x1f")
            if len(f) < 5 or f[0] not in by_id:
                continue
            c = by_id[f[0]]
            if self.runtime == "docker":   # the cgroup from the init process: "0::/system.slice/docker-<id>.scope"
                cg_path = next((ln[3:] for ln in read(f"/proc/{f[1]}/cgroup").splitlines() if ln.startswith("0::")), "")
            else:
                cg_path = f[1]
            cg = Path("/sys/fs/cgroup" + cg_path) if cg_path else None
            c.cgroup = cg if cg and (cg / "cpu.stat").exists() else None
            c.log_type, c.log_path = f[2], f[3]
            c.log_pos = None
            c.cpu_prev = c.net_prev = None
            mx = read(c.cgroup / "memory.max") if c.cgroup else ""
            c.mem_max = float(mx) if mx.isdigit() else None
            env = dict(kv.split("=", 1) for kv in f[4].split("\x1e") if "=" in kv)
            self.env[c.id] = {k: v for k, v in env.items() if k in ("POSTGRES_USER", "POSTGRES_DB")}

    def sorted(self) -> list[Ctr]:
        return sorted(self.ctrs.values(), key=lambda c: (c.project == "", c.project, c.state != "running", c.name))


class JournalTail(threading.Thread):
    """One `journalctl -f` for every journald-logged container: counts lines and error lines per container name."""

    def __init__(self, inv: Inventory, hooks: dict) -> None:
        super().__init__(daemon=True)
        self.inv, self.hooks = inv, hooks

    def run(self) -> None:
        comm = "dockerd" if self.inv.runtime == "docker" else "conmon"
        cmd = ["journalctl", "-f", "-n", "0", "-a", "-q", "-o", "json",
               "--output-fields=CONTAINER_NAME,MESSAGE", f"_COMM={comm}"]
        while True:
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                return
            for raw in p.stdout or []:
                try:
                    e = json.loads(raw)
                except ValueError:
                    continue
                name, msg = e.get("CONTAINER_NAME"), e.get("MESSAGE")
                if not name:
                    continue
                msg_b = msg.encode(errors="replace") if isinstance(msg, str) else bytes(msg) if isinstance(msg, list) else b""
                c = next((c for c in list(self.inv.ctrs.values()) if c.name == name), None)
                if c is None:
                    continue
                hook = self.hooks.get(c.id)
                if hook:
                    hook(msg_b)
                with LOG_LOCK:
                    c.log_lines += 1
                    if ERR_RE.search(msg_b):
                        c.log_errs += 1
            p.wait()
            time.sleep(10)   # journalctl went away (journald restarted): follow again
