"""Everything network, live. Stdlib only, no root.

  interfaces    state, link, ↓/↑ now, errors/drops, totals since boot — the host's NICs, then the rootless-podman
                side: pasta (the containers' way out) and each container bridge
  latency       ICMP echo to the gateway, the DNS server and the internet over v4 and v6 (unprivileged ping
                sockets) and a name lookup: rtt now / average, loss over the last minute
  tcp, udp      sockets by state, connection opens, retransmits, resets, listen-queue drops, conntrack fill
  exposure      every socket listening beyond loopback, who owns it and whether the firewall lets the LAN in;
                then the loopback-only ports by name
  connections   TCP peers off the machine by throughput: per-socket byte counters from tcp_info (ss -ti)
  loopback      the machine's own services by traffic: their server-side sockets on 127.0.0.1, per port
  containers    each container's own netns counters (host-network ones excluded)
ss names the process only for our own sockets; root's are named by their systemd unit (ss -e's cgroup).
The feed_* methods shape all of it into the exporter's live rows.
"""
from __future__ import annotations

import ipaddress
import json
import os
import pwd
import queue
import re
import shutil
import socket
import struct
import threading
import time
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path

from ..util import CRIT, OK, WARN, Counter, read, run
from .containers import ps

FIREWALL = 60.0      # firewalld's zone and service definitions
LOSS_WINDOW = 30     # echoes the loss % and average are taken over (a minute at 2 s)
HIST = 120
# Forwarders that own a published port's socket on the host: the container behind it is the better name.
FORWARDERS = {"rootlessport", "pasta", "pasta.avx2", "passt", "passt.avx2", "conmon", "docker-proxy"}
# A container's own sockets (host network, quadlets) sit in its libpod cgroup: the id names it.
LIBPOD_RE = re.compile(r"(?:libpod-(?:payload-|conmon-)?|docker-)([0-9a-f]{64})")


def netns(pid: int | str) -> str:
    try:
        return os.readlink(f"/proc/{pid}/ns/net")
    except OSError:
        return ""


HOST_NS = netns("self")


def dev_counters(path: str) -> dict[str, list[int]]:
    """/proc/<pid>/net/dev → {iface: [rx bytes, packets, errs, drop, …, tx bytes (8), packets, errs (10), drop (11), …]}."""
    out = {}
    for line in read(path).splitlines()[2:]:
        name, _, rest = line.partition(":")
        f = rest.split()
        if len(f) >= 16:
            out[name.strip()] = [int(x) for x in f[:16]]
    return out


def split_addr(s: str) -> tuple[str, int]:
    host, _, port = s.rpartition(":")
    host = host.strip("[]").split("%")[0]
    if host.startswith("::ffff:"):
        host = host[7:]
    return host, int(port) if port.isdigit() else 0


def ip(host: str):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def is_loop(host: str) -> bool:
    a = ip(host)
    return bool(a and a.is_loopback)


def snmp(path: str) -> dict[str, dict[str, int]]:
    """/proc/net/snmp and /proc/net/netstat: header line, value line, per protocol."""
    out: dict[str, dict[str, int]] = {}
    lines = read(path).splitlines()
    for head, vals in zip(lines[::2], lines[1::2]):
        k, _, names = head.partition(":")
        _, _, nums = vals.partition(":")
        try:
            out[k] = dict(zip(names.split(), (int(x) for x in nums.split())))
        except ValueError:
            pass
    return out


def users(field: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'\("([^"]+)",pid=', field)))


def ephemeral() -> tuple[int, int]:
    """The kernel's ephemeral port range: listeners in it are editors', language servers', games' — not services."""
    f = read("/proc/sys/net/ipv4/ip_local_port_range").split()
    return (int(f[0]), int(f[1])) if len(f) == 2 else (32768, 60999)


def ranges(ports: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for p in sorted(set(ports)):
        if out and p == out[-1][1] + 1:
            out[-1] = (out[-1][0], p)
        else:
            out.append((p, p))
    return out


def icmp_echo(host: str, timeout: float = 1.0) -> float | None:
    """Round trip in ms through an unprivileged ping socket (net.ipv4.ping_group_range must cover us), None on loss."""
    v6 = ":" in host
    fam, proto, req, rep = ((socket.AF_INET6, socket.IPPROTO_ICMPV6, 128, 129) if v6
                            else (socket.AF_INET, socket.IPPROTO_ICMP, 8, 0))
    seq = int(time.monotonic() * 1000) & 0xFFFF
    try:
        with socket.socket(fam, socket.SOCK_DGRAM, proto) as s:
            # the kernel fills in the identifier and the checksum on these sockets
            s.sendto(struct.pack("!BBHHH", req, 0, 0, 0, seq) + b"twindash", (host, 0))
            t0 = time.monotonic()
            end = t0 + timeout
            while (left := end - time.monotonic()) > 0:
                s.settimeout(left)
                data = s.recv(1500)
                if len(data) >= 8 and data[0] == rep and struct.unpack("!H", data[6:8])[0] == seq:
                    return (time.monotonic() - t0) * 1000
    except OSError:
        pass
    return None


class Probe(threading.Thread):
    """Runs fn(target) every `every` seconds; keeps the last results (None = lost / failed) and running totals."""

    def __init__(self, label: str, fn, every: float) -> None:
        super().__init__(daemon=True)
        self.label, self.fn, self.every = label, fn, every
        self.target = ""
        self.hist: deque = deque(maxlen=HIST)
        self.sent = self.lost = 0      # running totals, for the exporter's counters
        self.rtt_sum = 0.0             # seconds, over the answered ones

    def run(self) -> None:
        while True:
            t = time.monotonic()
            target = self.target
            if target:
                v = self.fn(target)
                self.hist.append(v)
                self.sent += 1
                if v is None:
                    self.lost += 1
                else:
                    self.rtt_sum += v / 1000
            time.sleep(max(0.2, self.every - (time.monotonic() - t)))

    def stats(self) -> tuple[float | None, float | None, float | None]:
        """(last rtt, average rtt, loss %) over the window."""
        w = list(self.hist)[-LOSS_WINDOW:]
        if not w:
            return None, None, None
        ok = [v for v in w if v is not None]
        return w[-1], (sum(ok) / len(ok) if ok else None), 100 * (len(w) - len(ok)) / len(w)


def lookup(name: str) -> float | None:
    t = time.monotonic()
    try:
        socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return None
    return (time.monotonic() - t) * 1000


class Names(threading.Thread):
    """Reverse DNS for peers, off the sampling thread (resolved answers LAN names over mDNS/LLMNR)."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.cache: dict[str, str] = {}
        self.q: queue.Queue[str] = queue.Queue()

    def get(self, addr: str) -> str:
        if addr not in self.cache:
            if len(self.cache) > 4000:
                self.cache.clear()
            self.cache[addr] = ""
            self.q.put(addr)
        return self.cache[addr]

    def run(self) -> None:
        while True:
            addr = self.q.get()
            try:
                self.cache[addr] = socket.gethostbyaddr(addr)[0]
            except OSError:
                pass


# ---- the slow layer: what exists ------------------------------------------------------------------------
class Inventory:
    def __init__(self, cfg: dict) -> None:
        n = cfg["net"]
        self.runtime = cfg["containers"]["runtime"] if cfg["containers"].get("enabled", True) else ""
        self.ports = {int(k): v for k, v in (n.get("ports") or {}).items()}
        mode = n.get("firewall", "auto")
        self.fw_mode = ("firewalld" if shutil.which("firewall-cmd") else "none") if mode == "auto" else mode
        self.default_if = ""
        self.gateway = ""
        self.v6_default = False
        self.addrs: dict[str, list[str]] = {}
        self.nets: list = []                         # the prefixes those addresses sit in
        self.dns: list[str] = []
        self.listen: list[dict] = []                 # one row per (proto, port) bound beyond loopback
        self.loop_listen: dict[int, str] = {}        # tcp port on 127.0.0.1/::1 → name
        self.ctr_ports: dict[int, str] = {}          # host port → container name
        self.ctr_ids: dict[str, str] = {}            # container id → name
        self.ctrs: list[tuple[str, int]] = []        # (names, pid) per container netns, host-network ones left out
        self.rootless_pid = 0
        self.bridges: dict[str, tuple[str, str]] = {}   # bridge iface → (network, subnet)
        self.neigh = (0, 0)                          # LAN neighbours: (reachable, known)
        self.fw: dict = {"state": "?"}
        self.fw_at = -FIREWALL

    def refresh(self) -> None:
        self.routes()
        self.ip_addrs()
        self.resolvers()
        if self.runtime:
            self.containers()
        self.listeners()
        states = [line.rsplit(None, 1)[-1] for line in run(["ip", "neigh", "show"]).splitlines() if " lladdr " in line]
        self.neigh = (sum(s in ("REACHABLE", "DELAY", "PROBE") for s in states), len(states))
        if time.monotonic() - self.fw_at >= FIREWALL:
            self.fw = firewall(self.default_if) if self.fw_mode == "firewalld" else {"state": "none"}
            self.fw_at = time.monotonic()

    def routes(self) -> None:
        for line in read("/proc/net/route").splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                self.default_if = f[0]
                self.gateway = socket.inet_ntoa(struct.pack("<I", int(f[2], 16)))
                break
        else:
            self.default_if = self.gateway = ""
        self.v6_default = any(line.startswith("0" * 32 + " 00 ") and not line.rstrip().endswith(" lo")
                              for line in read("/proc/net/ipv6_route").splitlines())

    def ip_addrs(self) -> None:
        try:
            data = json.loads(run(["ip", "-j", "addr", "show"]) or "[]")
        except ValueError:
            return
        self.addrs = {d["ifname"]: [f"{a['local']}/{a['prefixlen']}" for a in d.get("addr_info", [])
                                    if a.get("scope") == "global"] for d in data}
        self.nets = [ipaddress.ip_network(a, strict=False) for name, addrs in self.addrs.items() if name != "lo"
                     for a in addrs]

    def resolvers(self) -> None:
        out = run(["resolvectl", "dns", self.default_if]) if self.default_if and shutil.which("resolvectl") else ""
        self.dns = out.split(":", 1)[1].split() if ":" in out else []
        if not self.dns:
            self.dns = [line.split()[1] for line in read("/etc/resolv.conf").splitlines()
                        if line.startswith("nameserver ") and len(line.split()) > 1]

    def containers(self) -> None:
        infos = ps(self.runtime, all_=False) or []
        ports: dict[int, str] = {}
        by_ns: dict[str, list] = {}
        self.ctr_ids = {c["Id"]: c["Names"][0] for c in infos}
        for c in infos:
            name, pid = c["Names"][0], c.get("Pid") or 0
            for p in c.get("Ports") or []:
                for i in range(p.get("range") or 1):
                    ports[p["host_port"] + i] = name
            ns = netns(pid) if pid else ""
            if ns and ns != HOST_NS:   # a host-network container's counters are the whole machine's
                by_ns.setdefault(ns, [[], pid])[0].append(name)
        self.ctr_ports = ports
        # pods and network_mode: service share a netns — counted once, under all their names
        self.ctrs = [(" + ".join(sorted(names, key=lambda n: n.endswith("-infra"))), pid)
                     for names, pid in by_ns.values()]
        if self.runtime != "podman":   # docker's bridges live in the host netns: the host's interfaces cover them
            return
        # The rootless netns (bridges, veths, pasta's tap) holds aardvark-dns; its pid is the way in.
        if not self.rootless_pid or netns(self.rootless_pid) in ("", HOST_NS):
            self.rootless_pid = 0
            for p in Path("/proc").iterdir():
                if p.name.isdigit() and read(p / "comm") == "aardvark-dns" and netns(p.name) not in ("", HOST_NS):
                    self.rootless_pid = int(p.name)
                    break
        try:
            nets = json.loads(run(["podman", "network", "ls", "--format", "json"]) or "[]")
        except ValueError:
            nets = []
        self.bridges = {n["network_interface"]: (n["name"], ",".join(s["subnet"] for s in n.get("subnets") or []))
                        for n in nets if n.get("network_interface")}

    def listeners(self) -> None:
        rows: dict[tuple[str, int], dict] = {}
        loop: dict[int, str] = {}
        for line in run(["ss", "-tulnpeH"]).splitlines():
            f = line.split()
            if len(f) < 5:
                continue
            proto, (host, port) = f[0], split_addr(f[4])
            procs = users(line)
            m = re.search(r"\buid:(\d+)", line)
            uid = int(m.group(1)) if m else 0
            m = re.search(r"\bcgroup:(\S+)", line)
            cg = m.group(1) if m else ""
            unit = cg.rsplit("/", 1)[-1].removesuffix(".service") if cg.startswith("/system.slice/") else ""
            ctr = self.ctr_ids.get(m.group(1), "") if (m := LIBPOD_RE.search(cg)) else ""
            if is_loop(host):
                if proto == "tcp" and not loop.get(port):
                    loop[port] = self.name(port, procs) or ctr or unit
                continue
            r = rows.setdefault((proto, port), {"proto": proto, "port": port, "addrs": [], "owners": []})
            r["addrs"].append(host)
            owner = ctr or (", ".join(procs) if procs else unit or (user(uid) if uid else "root"))
            if procs and unit and unit not in owner:
                owner += f" ({unit})"
            if owner not in r["owners"]:
                r["owners"].append(owner)
        self.loop_listen = loop
        self.listen = sorted(rows.values(), key=lambda r: (r["port"], r["proto"]))

    def name(self, port: int, procs: list[str] | None = None) -> str:
        procs = [p for p in procs or [] if p not in FORWARDERS]
        return self.ctr_ports.get(port) or self.ports.get(port) or (procs[0] if procs else "")


def user(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return f"uid {uid}"


def firewall(iface: str) -> dict:
    """firewalld's runtime view of the zone on `iface`: what the LAN may reach. Queries work without sudo."""
    if run(["firewall-cmd", "--state"]).strip() != "running":
        return {"state": "not running"}
    zone = ""
    cur = ""
    for line in run(["firewall-cmd", "--get-active-zones"]).splitlines():
        if not line.startswith((" ", "\t")):
            cur = line.split()[0] if line.split() else ""
        elif line.strip().startswith("interfaces:") and iface in line.split()[1:]:
            zone = cur
    zone = zone or run(["firewall-cmd", "--get-default-zone"]).strip()
    info: dict[str, list[str]] = {}
    key = ""
    for line in run(["firewall-cmd", f"--zone={zone}", "--list-all"]).splitlines()[1:]:
        k, sep, v = line.strip().partition(":")
        if sep and line.startswith("  "):
            key = k
            info[key] = v.split() if key != "rich rules" else []
        elif key == "rich rules" and line.strip():
            info[key].append(line.strip())
    allow: list[tuple[str, int, int, str, str]] = []    # (proto, lo, hi, source or "", why)
    for svc in info.get("services", []):
        for proto, lo, hi in service_ports(svc):
            allow.append((proto, lo, hi, "", svc))
    for p in info.get("ports", []):
        allow += [(proto, lo, hi, "", "port") for proto, lo, hi in parse_ports(p)]
    for rule in info.get("rich rules", []):
        if not rule.rstrip().endswith("accept"):
            continue
        src = re.search(r'source address="([^"]+)"', rule)
        src_s = src.group(1) if src else ""
        m = re.search(r'port port="([\d-]+)" protocol="(\w+)"', rule)
        if m:
            allow += [(proto, lo, hi, src_s, "rich rule") for proto, lo, hi in parse_ports(f"{m.group(1)}/{m.group(2)}")]
        m = re.search(r'service name="([^"]+)"', rule)
        if m:
            allow += [(proto, lo, hi, src_s, f"rich rule {m.group(1)}") for proto, lo, hi in service_ports(m.group(1))]
    target = (info.get("target") or ["default"])[0]
    return {"state": "running", "zone": zone, "target": target, "allow": allow,
            "services": info.get("services", [])}


def parse_ports(spec: str) -> list[tuple[str, int, int]]:
    port, _, proto = spec.partition("/")
    lo, _, hi = port.partition("-")
    try:
        return [(proto, int(lo), int(hi or lo))]
    except ValueError:
        return []


def service_ports(svc: str) -> list[tuple[str, int, int]]:
    for d in ("/etc/firewalld/services", "/usr/lib/firewalld/services"):
        try:
            root = ET.parse(f"{d}/{svc}.xml").getroot()
        except (OSError, ET.ParseError):
            continue
        return [x for p in root.findall("port") for x in parse_ports(f"{p.get('port')}/{p.get('protocol')}")]
    for line in run(["firewall-cmd", f"--info-service={svc}"]).splitlines():
        if line.strip().startswith("ports:"):
            return [x for spec in line.split()[1:] for x in parse_ports(spec)]
    return []


def exposure(fw: dict, proto: str, port: int) -> tuple[int, str, str, str]:
    """(level, text, verdict, via): verdict is open | source-limited | blocked | no firewall."""
    if fw.get("state") == "none":
        return WARN, "reachable: no firewall configured", "no firewall", ""
    if fw.get("state") != "running":
        return WARN, "reachable: firewalld " + fw.get("state", "?"), "no firewall", ""
    if fw["target"] == "ACCEPT":
        return WARN, f"open: zone {fw['zone']} accepts everything", "open", f"zone {fw['zone']}"
    hits = [a for a in fw["allow"] if a[0] == proto and a[1] <= port <= a[2]]
    if any(not a[3] for a in hits):
        via = ", ".join(dict.fromkeys(a[4] for a in hits if not a[3]))
        return OK, f"open to the LAN ({via})", "open", via
    if hits:
        src = ", ".join(dict.fromkeys(a[3] for a in hits))
        return OK, f"open to {src} (rich rule)", "source-limited", src
    return -1, "blocked by firewalld", "blocked", ""


# ---- the fast layer: counters every tick -------------------------------------------------------------
class Net:
    def __init__(self, cfg: dict) -> None:
        n = cfg["net"]
        self.internet = list(n.get("internet") or [])
        self.lookup_name = n.get("lookup") or ""
        self.remote = {int(k): v for k, v in (n.get("remote") or {}).items()}
        every = float(n.get("ping_every") or 2.0)
        self.slow_every = float(cfg["exporter"].get("net_slow") or 30.0)
        self.inv = Inventory(cfg)
        self.inv.refresh()
        self.ctr = Counter()
        self.hist: dict[str, deque] = {}
        self.errs: dict[str, deque] = {}       # per iface: errors+drops totals, to flag fresh ones
        self.conn_prev: dict[tuple[str, str], tuple[int, int]] = {}
        self.conn_at = 0.0
        # Bytes moved, summed from the per-socket deltas (the exporter's counters): a socket that closes between
        # ticks loses its last interval, one that opens counts from its first byte.
        self.svc_bytes: dict[int, list[float]] = {}               # loopback service port → [received, sent]
        self.proc_bytes: dict[tuple[str, str], list[float]] = {}  # (process, lan|internet) → [received, sent]
        self.names = Names()
        self.names.start()
        self.probes = {k: Probe(label, icmp_echo, every) for k, label in
                       (("gw", "gateway"), ("dns", "dns server"), ("v4", "internet v4"), ("v6", "internet v6"))}
        self.probes["lookup"] = Probe("dns lookup", lookup, every=max(10.0, every))
        self.point_probes()
        for p in self.probes.values():
            p.start()
        self.cur: dict = {}
        self.live: set[str] = set()    # history and counter keys touched this tick

    def point_probes(self) -> None:
        inv = self.inv
        self.probes["gw"].target = inv.gateway
        dns = next((d for d in inv.dns if ":" not in d and not is_loop(d)), "")
        self.probes["dns"].target = dns if dns != inv.gateway else ""
        v4 = next((a for a in self.internet if ":" not in a), "")
        v6 = next((a for a in self.internet if ":" in a), "")
        self.probes["v4"].target = v4 if inv.gateway else ""
        self.probes["v6"].target = v6 if inv.v6_default else ""
        self.probes["lookup"].target = self.lookup_name

    def slow(self) -> None:
        self.inv.refresh()
        self.point_probes()

    def series(self, key: str, v: float | None) -> deque:
        self.live.add(key)
        h = self.hist.setdefault(key, deque(maxlen=HIST))
        h.append(v)
        return h

    def rates(self, key: str, rx: int, tx: int) -> tuple[float | None, float | None]:
        """Both rates or neither: a counter that went down (a restarted container's new netns, a recreated
        bridge) gives no rate for that tick, and half a pair would be a wrong total."""
        self.live.update((f"{key}:rx", f"{key}:tx"))
        r, t = self.ctr.rate(f"{key}:rx", rx), self.ctr.rate(f"{key}:tx", tx)
        return (r, t) if r is not None and t is not None else (None, None)

    def tick(self) -> None:
        cur: dict = {"ifaces": [], "ctr_nets": [], "ctrs": []}
        self.live = set()
        dev = dev_counters("/proc/net/dev")
        for name in sorted(dev, key=lambda n: (n != self.inv.default_if, n != "lo", n)):
            c = dev[name]
            rx, tx = self.rates(f"if:{name}", c[0], c[8])
            e = self.errs.setdefault(name, deque(maxlen=LOSS_WINDOW))
            e.append(c[2] + c[3] + c[10] + c[11])
            sysd = Path("/sys/class/net") / name
            cur["ifaces"].append({
                "name": name, "rx": rx, "tx": tx, "rx_total": c[0], "tx_total": c[8],
                "errs": c[2] + c[10], "drops": c[3] + c[11], "fresh_errs": e[-1] - e[0],
                "oper": read(sysd / "operstate"), "carrier": read(sysd / "carrier") == "1",
                "speed": read(sysd / "speed"), "duplex": read(sysd / "duplex"), "mtu": read(sysd / "mtu"),
                "wifi": (sysd / "wireless").exists(),
                "hist": self.series(f"if:{name}", None if rx is None else rx + tx)})
        # the rootless netns, from the containers' side: pasta's tap brings the outside in, bridges face containers
        if self.inv.rootless_pid:
            for name, c in dev_counters(f"/proc/{self.inv.rootless_pid}/net/dev").items():
                if name == "lo" or name.startswith("veth"):
                    continue
                bridge = self.inv.bridges.get(name)
                if not bridge and name.startswith("podman"):
                    continue
                down, up = (c[8], c[0]) if bridge else (c[0], c[8])
                rx, tx = self.rates(f"ns:{self.inv.rootless_pid}:{name}", down, up)
                cur["ctr_nets"].append({"name": bridge[0] if bridge else "pasta", "dev": name,
                                        "what": bridge[1] if bridge else "its tap: to host + LAN",
                                        "rx": rx, "tx": tx, "rx_total": down, "tx_total": up,
                                        "hist": self.series(f"ns:{name}", None if rx is None else rx + tx)})
            cur["ctr_nets"].sort(key=lambda r: (r["name"] != "pasta", r["name"]))
        for names, pid in self.inv.ctrs:
            dev = dev_counters(f"/proc/{pid}/net/dev")
            if not dev:    # the pid from the last inventory is gone: restarting, or removed
                continue
            rx = sum(c[0] for name, c in dev.items() if name != "lo")
            tx = sum(c[8] for name, c in dev.items() if name != "lo")
            # by pid: CI containers come back under the same name with a fresh netns and fresh counters
            r, t = self.rates(f"ctr:{pid}", rx, tx)
            cur["ctrs"].append({"name": names, "rx": r, "tx": t,
                                "hist": self.series(f"ctr:{names}", None if r is None else r + t)})
        self.tcp(cur)
        self.conns(cur)
        # Containers, bridges and loopback ports come and go (CI runs every few minutes): forget the gone ones.
        for k in [k for k in self.hist if k not in self.live]:
            del self.hist[k]
        for k in [k for k in self.ctr.prev if k.startswith(("if:", "ns:", "ctr:")) and k not in self.live]:
            del self.ctr.prev[k]
        self.cur = cur

    def tcp(self, cur: dict) -> None:
        s = snmp("/proc/net/snmp")
        x = snmp("/proc/net/netstat").get("TcpExt", {})
        t, u = s.get("Tcp", {}), s.get("Udp", {})
        r = self.ctr.rate
        sock = {}
        for line in read("/proc/net/sockstat").splitlines():
            k, _, v = line.partition(":")
            f = v.split()
            sock[k] = dict(zip(f[::2], f[1::2]))
        out, retr = r("tcp:out", t.get("OutSegs")), r("tcp:retr", t.get("RetransSegs"))
        cur["tcp"] = {
            "estab": t.get("CurrEstab"), "tw": sock.get("TCP", {}).get("tw"), "orphan": sock.get("TCP", {}).get("orphan"),
            "active": r("tcp:active", t.get("ActiveOpens")), "passive": r("tcp:passive", t.get("PassiveOpens")),
            "fails": r("tcp:fails", t.get("AttemptFails")), "rsts": r("tcp:rsts", t.get("OutRsts")),
            "retr_pct": (100 * retr / out) if retr is not None and out else None, "retr": retr,
            "ldrops": r("tcp:ldrops", x.get("ListenDrops")), "inerrs": r("tcp:inerrs", t.get("InErrs")),
            "udp_in": r("udp:in", u.get("InDatagrams")), "udp_out": r("udp:out", u.get("OutDatagrams")),
            "noports": r("udp:noports", u.get("NoPorts")),
            "udp_errs": r("udp:errs", (u.get("RcvbufErrors") or 0) + (u.get("SndbufErrors") or 0)),
            "attempt_fails_total": t.get("AttemptFails"), "estab_resets_total": t.get("EstabResets"),
            "ct": read("/proc/sys/net/netfilter/nf_conntrack_count"),
            "ct_max": read("/proc/sys/net/netfilter/nf_conntrack_max")}
        cur["tcp"]["retr_hist"] = self.series("tcp:retr", cur["tcp"]["retr_pct"])

    def conns(self, cur: dict) -> None:
        """Established TCP sockets with their tcp_info byte counters: rates per socket between ticks."""
        now = time.monotonic()
        dt = now - self.conn_at if self.conn_at else 0
        prev, seen = self.conn_prev, {}
        rows: list[dict] = []
        row: dict | None = None
        for line in run(["ss", "-tinpH", "state", "established"]).splitlines():
            if line[:1] in (" ", "\t"):
                if row is not None:
                    for k in ("bytes_received", "bytes_acked"):
                        m = re.search(rf"\b{k}:(\d+)", line)
                        row[k] = int(m.group(1)) if m else 0
                    m = re.search(r"\brtt:([\d.]+)/", line)
                    row["rtt"] = float(m.group(1)) if m else None
                continue
            f = line.split()
            if len(f) < 4:
                row = None
                continue
            row = {"local": f[2], "peer": f[3], "procs": users(line)}
            rows.append(row)
        lan_ports = {r["port"] for r in self.inv.listen if r["proto"] == "tcp"}
        listen = {p: self.inv.name(p) for p in lan_ports} | self.inv.loop_listen
        off, svc = [], {}
        scopes: dict[str, int] = {}
        for row in rows:
            key = (row["local"], row["peer"])
            rx, tx = row.get("bytes_received", 0), row.get("bytes_acked", 0)
            seen[key] = (rx, tx)
            p = prev.get(key)
            if dt and p:
                d = (max(0, rx - p[0]), max(0, tx - p[1]))
            elif dt:   # opened since the last tick: everything it moved, it moved in this interval
                d = (rx, tx)
            else:
                d = None
            row["rx"], row["tx"] = (d[0] / dt, d[1] / dt) if d else (None, None)
            (lh, lp), (ph, pp) = split_addr(row["local"]), split_addr(row["peer"])
            row.update(lhost=lh, lport=lp, phost=ph, pport=pp, scope=self.scope(ph))
            scopes[row["scope"]] = scopes.get(row["scope"], 0) + 1
            if row["scope"] == "loopback":
                if is_loop(lh) and lp in listen:     # the service's end of a loopback connection
                    s = svc.setdefault(lp, {"port": lp, "name": listen[lp], "n": 0, "rx": 0.0, "tx": 0.0})
                    s["n"] += 1
                    s["rx"] += row["rx"] or 0
                    s["tx"] += row["tx"] or 0
                    if d:
                        tot = self.svc_bytes.setdefault(lp, [0.0, 0.0])
                        tot[0], tot[1] = tot[0] + d[0], tot[1] + d[1]
                continue
            row["inbound"] = lp in lan_ports
            procs = ["containers (pasta)" if x in FORWARDERS else x for x in row["procs"]]
            row["owner"] = ", ".join(dict.fromkeys(procs)) or (self.inv.name(lp) if row["inbound"] else "") or "not ours"
            if d:
                tot = self.proc_bytes.setdefault((row["owner"], row["scope"]), [0.0, 0.0])
                tot[0], tot[1] = tot[0] + d[0], tot[1] + d[1]
            off.append(row)
        self.conn_prev, self.conn_at = seen, now
        cur["scopes"] = scopes
        for s in svc.values():
            s["hist"] = self.series(f"svc:{s['port']}", s["rx"] + s["tx"] if dt else None)
        cur["off"] = sorted(off, key=lambda r: -((r["rx"] or 0) + (r["tx"] or 0)))
        cur["svc"] = sorted(svc.values(), key=lambda s: (-(s["rx"] + s["tx"]), -s["n"], s["port"]))
        cur["n_estab"] = len(rows)

    def scope(self, host: str) -> str:
        """loopback, lan (private, link-local, or inside one of the machine's own prefixes) or internet."""
        a = ip(host)
        if a is None:
            return "internet"
        if a.is_loopback:
            return "loopback"
        if a.is_private or a.is_link_local or any(a in n for n in self.inv.nets if n.version == a.version):
            return "lan"
        return "internet"

    # ---- the live feeds: the same content the old panes drew, as rows ---------------------------------
    def title(self) -> str:
        inv, fw = self.inv, self.inv.fw
        reach, known = inv.neigh
        addr = (inv.addrs.get(inv.default_if) or ["no address"])[0]
        return (f"{inv.default_if or 'no default route'} {addr} · gw {inv.gateway or '—'} · "
                f"dns {', '.join(inv.dns[:2]) or '—'} · firewall {fw.get('zone') or fw.get('state')} · "
                f"{reach}/{known} LAN neighbors up")

    def feed_interfaces(self) -> list[dict]:
        rows = []
        for i in self.cur.get("ifaces", []):
            up = i["oper"] == "up" or (i["name"] == "lo" and i["oper"] == "unknown")
            if i["name"] == "lo":
                link = "loopback (services)"
            elif i["wifi"]:
                q = next((ln.split()[2].rstrip(".") for ln in read("/proc/net/wireless").splitlines()[2:]
                          if ln.split()[0].rstrip(":") == i["name"]), "")
                link = f"wifi{' quality ' + q + '/70' if q and up else ', disconnected'}"
            elif not i["carrier"]:
                link = "no carrier"
            else:
                sp = int(i["speed"]) if i["speed"].lstrip("-").isdigit() else -1
                link = (f"{sp / 1000:g} Gb/s" if sp >= 1000 else f"{sp} Mb/s" if sp > 0 else "up") + \
                       (f" {i['duplex']}" if i["duplex"] in ("full", "half") else "") + f" mtu {i['mtu']}"
            lv = OK if up else CRIT if i["name"] == self.inv.default_if else -1
            if i["duplex"] == "half":
                lv = WARN
            rows.append({"name": i["name"], "kind": "host", "link": link, "level": lv,
                         "rx": i["rx"] if up else None, "tx": i["tx"] if up else None,
                         "errs": i["errs"], "drops": i["drops"], "rx_total": i["rx_total"], "tx_total": i["tx_total"]})
        for n in self.cur.get("ctr_nets", []):
            rows.append({"name": n["name"], "kind": "containers", "link": n["what"], "level": OK,
                         "rx": n["rx"], "tx": n["tx"], "errs": None, "drops": None,
                         "rx_total": n["rx_total"], "tx_total": n["tx_total"]})
        return rows

    def feed_latency(self) -> list[dict]:
        rows = []
        for key, p in self.probes.items():
            if not p.target:
                continue
            last, avg, loss = p.stats()
            if loss is None:
                lv = OK
            else:
                lv = CRIT if loss >= 100 and len(p.hist) >= 3 else WARN if loss > 0 else OK
                slow_at = {"gw": 10, "dns": 30, "lookup": 200}.get(key, 150)
                if avg is not None and avg > slow_at:
                    lv = max(lv, WARN)
            rows.append({"probe": p.label, "target": p.target, "now_ms": last, "avg_ms": avg, "loss_pct": loss,
                         "level": lv})
        return rows

    def feed_listeners(self) -> tuple[list[dict], str, str]:
        """(rows, the loopback-only summary, the exposure title)."""
        fw, inv = self.inv.fw, self.inv
        if fw.get("state") == "running":
            title = (f"firewalld zone {fw['zone']} on {inv.default_if} · target {fw['target']}"
                     + (" (anything not allowed is rejected)" if fw["target"] in ("default", "REJECT", "DROP") else ""))
        else:
            title = f"firewall: {fw.get('state')}"
        merged: list[dict] = []
        for r in inv.listen:            # tcp and udp on the same port and owners: one row, "tcp+udp"
            m = merged[-1] if merged else None
            if m and m["port"] == r["port"] and m["owners"] == r["owners"]:
                m["proto"] += "+" + r["proto"]
                m["addrs"] = m["addrs"] + r["addrs"]
            else:
                merged.append(dict(r))
        rows = []
        for r in merged:
            levels = [exposure(fw, p, r["port"]) for p in r["proto"].split("+")]
            lv, why, verdict, _ = max(levels, key=lambda x: x[0])
            owner = ", ".join(r["owners"])
            name = inv.ports.get(r["port"], "")
            what = f"{name}: {owner}" if name and name not in owner else owner
            addrs = " ".join(dict.fromkeys("*" if a in ("*", "0.0.0.0", "::") else a for a in r["addrs"]))
            rows.append({"port": r["port"], "proto": r["proto"], "owner": what, "addrs": addrs, "firewall": verdict,
                         "why": why, "level": lv})
        lo_e, hi_e = ephemeral()
        by_name: dict[str, list[int]] = {}
        eph: dict[str, int] = {}
        for port, name in list(inv.loop_listen.items()):
            if lo_e <= port <= hi_e and port not in inv.ctr_ports:
                eph[name or "?"] = eph.get(name or "?", 0) + 1
            else:
                by_name.setdefault(name or "?", []).append(port)
        parts = []
        for name, ports in sorted(by_name.items(), key=lambda kv: min(kv[1])):
            ps_ = ",".join(f"{a}" if a == b else f"{a}-{b}" for a, b in ranges(ports))
            parts.append(f"{ps_} {name}")
        if eph:
            parts.append(f"{sum(eph.values())} ephemeral ports: " +
                         ", ".join(f"{n} {k}" for k, n in sorted(eph.items(), key=lambda kv: -kv[1])))
        return rows, " · ".join(parts), title

    def feed_connections(self) -> tuple[list[dict], str, str]:
        """(busy rows busiest first, the idle summary, a title)."""
        off = self.cur.get("off", [])
        rows, idle = [], {}
        for r in off:
            proc = r["owner"]
            if (r["rx"] or 0) + (r["tx"] or 0) <= 0:
                idle[proc] = idle.get(proc, 0) + 1
                continue
            name = self.names.get(r["phost"])
            peer = f"{name} {r['phost']}" if name else r["phost"]
            if r["inbound"]:
                service = f"← {self.inv.name(r['lport']) or 'port'} :{r['lport']}"
            else:
                service = f"→ :{r['pport']}"
                if r["pport"] in self.remote:
                    service = "→ " + self.remote[r["pport"]]
                elif r["pport"] < 1024:
                    try:
                        service = "→ " + socket.getservbyport(r["pport"], "tcp")
                    except OSError:
                        pass
            rows.append({"peer": peer, "service": service, "rx": r["rx"], "tx": r["tx"], "rtt_ms": r.get("rtt"),
                         "process": proc, "scope": r["scope"]})
        idle_s = (f"+ {sum(idle.values())} idle: " + " · ".join(
            f"{p} {n}" for p, n in sorted(idle.items(), key=lambda kv: -kv[1]))) if idle else ""
        return rows, idle_s, f"{len(off)} of {self.cur.get('n_estab', 0)} established tcp off the machine"

    def feed_loopback(self) -> list[dict]:
        return [{"service": s["name"] or "?", "port": s["port"], "conns": s["n"], "rx": s["rx"], "tx": s["tx"]}
                for s in self.cur.get("svc", [])]

    def feed_tcp(self) -> list[dict]:
        t = self.cur.get("tcp")
        if not t:
            return []

        def r(v: float | None) -> str:
            return "…" if v is None else f"{v:.1f}" if v < 100 else f"{v:.0f}"

        retr = t["retr_pct"]
        ct, ct_max = t["ct"], t["ct_max"]
        ct_s = f"conntrack {ct}/{int(ct_max) // 1000}K" if ct.isdigit() and ct_max.isdigit() else ""
        tcp = " · ".join(x for x in (
            f"{t['estab']} established", f"{t['tw']} time-wait", f"{t['orphan']} orphaned",
            f"opens {r(t['active'])}/s out {r(t['passive'])}/s in", f"failed {r(t['fails'])}/s",
            f"retrans {'…' if retr is None else f'{retr:.2f}%'}", f"resets sent {r(t['rsts'])}/s",
            f"listen drops {r(t['ldrops'])}/s", ct_s) if x)
        udp = (f"{r(t['udp_in'])}/s in · {r(t['udp_out'])}/s out · to closed ports {r(t['noports'])}/s · "
               f"buffer errors {r(t['udp_errs'])}/s")
        lv_tcp = WARN if (retr is not None and retr >= 2) or t["ldrops"] or \
            (ct.isdigit() and ct_max.isdigit() and int(ct) > 0.8 * int(ct_max)) else OK
        return [{"proto": "tcp", "text": tcp, "level": lv_tcp}, {"proto": "udp", "text": udp, "level": OK}]

    def feed_containers(self) -> list[dict]:
        return [{"name": c["name"], "rx": c["rx"], "tx": c["tx"]}
                for c in sorted(self.cur.get("ctrs", []), key=lambda c: -((c["rx"] or 0) + (c["tx"] or 0)))]

