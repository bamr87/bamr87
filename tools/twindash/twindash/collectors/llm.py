"""Ollama's work, whoever asked for it: every request with its client, model, tokens, speed and wait, from what the
server already writes to its log. Nothing is put between the clients and Ollama, and no prompt or answer is read.

  log      [GIN] lines (endpoint, status, duration) and the runner's slot lines (tokens, timings): OllamaLog.line,
           fed by the log tailers
  model    the log names it only when it loads; otherwise /api/ps does, by moving a model's expires_at when a
           request on it ends
  client   Ollama logs an address, and everything on the host has the same one: a socket to its port whose last send
           is when the request began (or last receive, when it ended) says which process, and its cgroup which service
           or container (Sockets). A container on Ollama's own network is known by its address.

A request that fits none is "unknown" (its client opened and closed between two ticks), one that could be either of
two models "several", one refused before it reached a model "none": a guess would look like a measurement."""
from __future__ import annotations

import os
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from ..util import jget, log_error, read, run

WORK = {"/api/generate", "/api/chat", "/api/embed", "/api/embeddings", "/v1/chat/completions", "/v1/completions",
        "/v1/embeddings", "/v1/messages", "/v1/responses"}   # the endpoints that run a model
NEAR = 0.025        # s: how close a socket's last send or receive must be to the request's start or end …
NEAR_LONG = 1.5     # … for one over a minute, whose duration the log gives in whole seconds
LOOK = 0.5          # s: between two looks at the sockets; a request shorter than this can be missed
BURST = 2.0         # s: requests this close, over a connection that sent again after they began, are one program's
KEEP = 900          # s: sockets' sends and receives remembered, for a request that is still running
STALE = 3600        # s: a slot this old lost its end (the runner died)
BORN = 15           # s: a new series reads 0 this long, or rate() and increase() would miss what it starts with
SHELLS = re.compile(r"^(python[\d.]*|node|bun|deno|ruby|java|sh|bash)$")


class Task:
    """One slot's run of a model; a request is one task, an embedding request one per text."""

    def __init__(self, at: float) -> None:
        self.at = at
        self.prompt = self.output = 0
        self.cached: int | None = None
        self.evaluated: int | None = None
        self.gen_seconds = 0.0


class OllamaLog:
    """The request-log parser: totals and the last request for the app probe, and each request for LLM."""
    GIN = re.compile(rb'\[GIN\] \S+ - \S+ \| (\d{3}) \| +((?:\d+h)?(?:\d+m(?!s))?(?:[\d.]+(?:\xc2\xb5s|ms|s))?) \| +(\S+) \| (\w+) +"([^"?]+)')
    PART = re.compile(rb"([\d.]+)(\xc2\xb5s|ms|h|m|s)")
    UNIT = {b"\xc2\xb5s": 1e-6, b"ms": 1e-3, b"s": 1.0, b"m": 60.0, b"h": 3600.0}
    SLOT = re.compile(rb"slot +\S+: id +(\d+) \| task +(\d+) \| +(.*)")
    TIMING = re.compile(rb"^(prompt eval|eval) time\s*=\s*([\d.]+) ms /\s*(\d+) (?:tokens|runs).*?([\d.]+) tokens per second")
    PROMPT = re.compile(rb"^new prompt.*task\.n_tokens = (\d+)")
    CACHED = re.compile(rb"^cached n_tokens = (\d+)")
    STAMP = re.compile(rb"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)$")
    LOADED = re.compile(rb'msg="template selection" model=(?:registry\.ollama\.ai/)?(?:library/)?(\S+)')
    NOISE = {"/api/ps", "/api/tags", "/api/version", "/"}

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.req = self.err = 0
        self.secs = 0.0
        self.last = ""
        self.gen_tps: float | None = None
        self.prompt_tps: float | None = None
        self.gen_at = 0.0
        self.running: dict[tuple[int, int], Task] = {}
        self.done: list[Task] = []
        self.loads: deque[tuple[float, str]] = deque(maxlen=20)      # (when, model)
        self.ended: list[dict] = []        # finished requests, until Server.tick takes them

    @classmethod
    def when(cls, stamp: bytes) -> float:
        """When the line was written, by the runtime's own stamp: the tailer reads it up to a tick later."""
        m = cls.STAMP.match(stamp)
        if not m:
            return time.time()
        zone = m.group(3).decode().replace("Z", "+00:00")
        return datetime.fromisoformat(m.group(1).decode() + zone).timestamp() + float(m.group(2) or 0)

    def line(self, msg: bytes, stamp: bytes = b"") -> None:
        m = self.SLOT.search(msg)
        if m:
            self.slot((int(m.group(1)), int(m.group(2))), m.group(3), self.when(stamp))
            return
        if m := self.LOADED.search(msg):
            self.loads.append((self.when(stamp), m.group(1).decode(errors="replace")))
            return
        m = self.GIN.search(msg)
        if not m:
            return
        status, path = int(m.group(1)), m.group(5).decode(errors="replace")
        if path in self.NOISE:
            return
        took = sum(float(n) * self.UNIT[u] for n, u in self.PART.findall(m.group(2)))
        end = self.when(stamp)
        with self.lock:
            self.req += 1
            self.err += status >= 400
            self.secs += took
            self.last = f"{m.group(4).decode()} {path} {status} {took:.1f}s"
            if path in WORK:
                self.ended.append({"start": end - took, "end": end, "took": took, "status": status, "endpoint": path,
                                   "ip": m.group(3).decode(), "tasks": self.done,
                                   "loaded": [n for at, n in self.loads if end - took <= at <= end]})
                self.done = []

    def slot(self, key: tuple[int, int], text: bytes, at: float) -> None:
        with self.lock:
            if text.startswith(b"processing task"):
                self.running[key] = Task(at)
                return
            t = self.running.get(key)
            if t is None:      # it began before we did
                return
            if m := self.PROMPT.search(text):
                t.prompt = int(m.group(1))
            elif m := self.CACHED.search(text):
                if t.cached is None:      # said again for every batch of a long prompt, then with the batches before it
                    t.cached = int(m.group(1))
            elif m := self.TIMING.search(text):
                if m.group(1) == b"eval":
                    t.output, t.gen_seconds = int(m.group(3)), float(m.group(2)) / 1000
                    self.gen_tps, self.gen_at = float(m.group(4)), time.monotonic()
                else:
                    t.evaluated, self.prompt_tps = int(m.group(3)), float(m.group(4))
            elif text.startswith(b"stop processing"):
                self.done.append(self.running.pop(key))


def sockets(port: int, owners: bool) -> list[dict]:
    """The host's client sockets to a local port: when each last sent and received and, if asked, whose it is."""
    rows: list[dict] = []
    began = time.time()
    out = run(["ss", "-tinpH" if owners else "-tinH", "state", "established", f"dport = :{port}"])
    now = (began + time.time()) / 2
    for ln in out.splitlines():
        if ln[:1] not in (" ", "\t"):
            f = ln.split()
            who = re.search(r'\("([^"]+)",pid=(\d+)', ln)
            if len(f) >= 4:
                rows.append({"local": f[2], "peer": f[3], "proc": who.group(1) if who else "", "pid": int(who.group(2)) if who else 0})
        elif rows:
            for kind, ago, count in (("sent", "lastsnd", "bytes_sent"), ("received", "lastrcv", "bytes_received")):
                m = re.search(rf"\b{ago}:(\d+)", ln) if re.search(rf"\b{count}:[1-9]", ln) else None    # never: from its birth
                rows[-1][kind] = now - int(m.group(1)) / 1000 if m else None
    return [r for r in rows if r["peer"].startswith(("127.", "[::1]"))]


def client_name(pid: int, proc: str, containers: dict[str, str]) -> str:
    """The container or the systemd service a process belongs to, else the script an interpreter runs, else its name."""
    cgroup = read(f"/proc/{pid}/cgroup")
    if m := re.search(r"(?:libpod|docker)-([0-9a-f]{12,64})", cgroup):
        return containers.get(m.group(1)[:12], "a container")
    unit = cgroup.strip().rsplit("/", 1)[-1]
    if unit.endswith(".service") and not unit.startswith(("user@", "app-")):
        return unit.removesuffix(".service")
    if SHELLS.match(proc):
        args = [a for a in read(f"/proc/{pid}/cmdline").split("\0")[1:] if a]
        for i, a in enumerate(args):
            if a == "-m" and i + 1 < len(args):
                return args[i + 1]
            if a in ("-c", "-e"):
                break
            if not a.startswith("-"):
                return Path(a).name
    return proc


def addresses(pid: int) -> set[str]:
    """The IPv4 addresses of a process's network namespace; none for the host's own."""
    try:
        if not pid or os.readlink(f"/proc/{pid}/ns/net") == os.readlink("/proc/self/ns/net"):
            return set()
    except OSError:
        return set()
    found, last = set(), ""
    for ln in read(f"/proc/{pid}/net/fib_trie").splitlines():
        if m := re.search(r"\|-- ([\d.]+)", ln):
            last = m.group(1)
        elif "host LOCAL" in ln and not last.startswith("127."):
            found.add(last)
    return found


class Server:
    """One Ollama container across its restarts, so that its totals carry on."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.log = OllamaLog()
        self.up = False
        self.models: list[dict] = []
        self.expires: dict[str, str] | None = None
        self.moved: list[str] = []               # the models the latest finished requests ran on
        self.port = 0
        self.lock = threading.Lock()             # seen: the socket watcher writes it, the tick reads it
        self.seen: dict[tuple, tuple[float, str]] = {}   # (socket, "sent"|"received", when) → (when, client)
        self.owners: dict[str, str] = {}         # an open socket's local address → client
        self.spoke: dict[str, float] = {}        # a socket's local address → when it last sent
        self.last: dict[str, tuple[float, str, str]] = {}   # endpoint → (end, client, socket) of its latest request
        self.containers: dict[str, str] = {}
        self.ips: dict[str, str] = {}
        self.ips_at = 0.0
        self.recent: deque[dict] = deque(maxlen=200)
        self.totals: dict[tuple, float] = {}     # (metric, ((label, value), …)) → total
        self.born: dict[tuple, float] = {}

    # ---- who and what ----------------------------------------------------------------------------------------
    def poll(self, base: str) -> dict[str, str]:
        """The models loaded now; returns name → expires_at as it was at the last poll."""
        ps = jget(f"{base}/api/ps", timeout=1)
        self.up = ps is not None
        self.models = (ps or {}).get("models") or []
        now = {m["name"]: m.get("expires_at", "") for m in self.models}
        before, self.expires = now if self.expires is None else self.expires, now
        return before

    def look(self) -> None:
        """Who has a socket to this server and when it last spoke; whose it is costs more, so once per socket."""
        if not self.port:
            return
        rows = sockets(self.port, owners=False)
        if any(r["local"] not in self.owners for r in rows):
            rows = sockets(self.port, owners=True)
            self.owners = {r["local"]: self.owners.get(r["local"]) or ("" if r["pid"] == os.getpid() else
                           client_name(r["pid"], r["proc"], self.containers)) for r in rows if r["pid"]}
        now = time.time()
        with self.lock:
            for r in rows:
                for kind in ("sent", "received"):
                    if (who := self.owners.get(r["local"])) and r.get(kind) is not None:
                        self.seen[(r["local"], kind, round(r[kind], 1))] = (r[kind], who)
            self.seen = {k: v for k, v in self.seen.items() if now - v[0] < KEEP}
            self.spoke |= {r["local"]: r["sent"] for r in rows if r.get("sent")}      # a closed one's stays: it was busy until then
            self.spoke = {k: v for k, v in self.spoke.items() if now - v < KEEP}

    def client(self, r: dict, own: int, pids: dict[str, int]) -> str:
        if r["ip"] not in self.ips and time.time() - self.ips_at > 60:
            self.ips_at = time.time()
            self.ips = {ip: name for name, pid in pids.items() for ip in addresses(pid)}
            self.ips.update({ip: "" for ip in addresses(own)})      # Ollama's own address: forwarded from the host
        if name := self.ips.get(r["ip"]):
            return name
        near = NEAR if r["took"] < 60 else NEAR_LONG
        with self.lock:
            gap, key = min(((abs(at - (r["start"] if k[1] == "sent" else r["end"])), k) for k, (at, _) in self.seen.items()),
                           default=(9e9, None))
            if key and gap < near:
                # what this socket did during the request is this request's: the next one may be someone else's
                who, sock = self.seen[key][1], key[0]
                self.seen = {k: v for k, v in self.seen.items()
                             if k[0] != sock or not r["start"] - near < v[0] < r["end"] + near}
            else:      # in a burst most requests fall between two looks: the last one's, if its connection went on
                end, who, sock = self.last.get(r["endpoint"], (0.0, "", ""))
                if not (0 <= r["start"] - end + near < BURST and self.spoke.get(sock, 0.0) >= r["start"] - near):
                    return "unknown"
        self.last[r["endpoint"]] = (r["end"], who, sock)
        return who

    def model(self, r: dict, before: dict[str, str]) -> str:
        if r["status"] >= 400 and not r["tasks"]:
            return "none"      # refused before a model saw it: not pulled, too long, no memory for it
        now = self.expires or {}
        moved = [n for n, e in before.items() if now.get(n) != e]      # a request ended on it, or it was unloaded since
        # none moved: the poll before this one came between the request's end and its log line, and used the move up
        for names in (r["loaded"], moved, [n for n in self.moved if n in now], list(now)):
            if len(names) > 1:
                names = [n for n in names if ("embed" in n) == ("embed" in r["endpoint"])] or names
            if names:
                return names[0] if len(set(names)) == 1 else "several"
        return "unknown"

    # ---- each tick -------------------------------------------------------------------------------------------
    def tick(self, base: str, port: int, containers: dict[str, str], own: int, pids: dict[str, int]) -> None:
        self.port, self.containers = port, containers
        with self.log.lock:      # before the poll: a request in here has moved its model's expires_at
            ended, self.log.ended = self.log.ended, []
        before = self.poll(base)
        with self.log.lock:
            for key, t in list(self.log.running.items()):
                if not self.models or time.time() - t.at > STALE:
                    del self.log.running[key]
        for r in ended:
            self.count(r, self.client(r, own, pids), self.model(r, before))
        if moved := [n for n, e in (self.expires or {}).items() if before.get(n) != e]:
            self.moved = moved

    def count(self, r: dict, client: str, model: str) -> None:
        tasks: list[Task] = r["tasks"]
        cached = sum(t.cached or 0 for t in tasks)
        prompt = sum(t.evaluated if t.evaluated is not None else max(0, t.prompt - (t.cached or 0)) for t in tasks)
        output, gen = sum(t.output for t in tasks), sum(t.gen_seconds for t in tasks)
        waited = max(0.0, min(t.at for t in tasks) - r["start"]) if tasks else None
        self.recent.appendleft({
            "at": r["end"], "client": client, "model": model, "endpoint": r["endpoint"], "status": r["status"],
            "took": r["took"], "waited": waited, "prompt": prompt, "cached": cached, "output": output,
            "tps": output / gen if gen else None})
        who = {"client": client, "model": model}
        self.add("requests_total", 1, endpoint=r["endpoint"], **who)
        self.add("requests_failed_total", int(r["status"] >= 400), endpoint=r["endpoint"], **who)
        self.add("request_seconds_total", r["took"], **who)
        self.add("wait_seconds_total", waited or 0, **who)
        self.add("generate_seconds_total", gen, **who)
        for kind, n in (("prompt", prompt), ("cached", cached), ("output", output)):
            self.add("tokens_total", n, kind=kind, **who)

    def add(self, metric: str, n: float, **labels: str) -> None:
        key = (metric, tuple(sorted(labels.items())))
        self.born.setdefault(key, time.monotonic())
        self.totals[key] = self.totals.get(key, 0.0) + n

    # ---- what the exporter serves ----------------------------------------------------------------------------
    def metrics(self) -> list[tuple[str, float, dict]]:
        now, lb = time.monotonic(), {"server": self.name}
        out = [("up", int(self.up), lb), ("requests_running", len(self.log.running), lb), ("models_loaded", len(self.models), lb)]
        out += [("model_vram_bytes", m.get("size_vram") or 0, {**lb, "model": m["name"]}) for m in self.models]
        for (metric, labels), n in list(self.totals.items()):
            out.append((metric, n if now - self.born[(metric, labels)] > BORN else 0, {**lb, **dict(labels)}))
        return out

    def total(self, metric: str, **want: str) -> float:
        return sum(n for (name, labels), n in list(self.totals.items())
                   if name == metric and want.items() <= dict(labels).items())

    def model_rows(self) -> list[dict]:
        rows = []
        for m in self.models:
            d, size, vram = m.get("details") or {}, m.get("size") or 0, m.get("size_vram") or 0
            try:
                left = datetime.fromisoformat(m.get("expires_at", "")).timestamp() - time.time()
            except ValueError:
                left = None
            rows.append({"server": self.name, "model": m["name"], "params": d.get("parameter_size") or "",
                         "quant": d.get("quantization_level") or "", "context": m.get("context_length"), "vram": vram,
                         "gpu_pct": 100 * vram / size if size else None, "unloads": max(0, left) if left is not None else None,
                         "requests": int(self.total("requests_total", model=m["name"])),
                         "output": int(self.total("tokens_total", model=m["name"], kind="output"))})
        return rows

    def request_rows(self) -> list[dict]:
        clock = lambda t: time.strftime("%H:%M:%S", time.localtime(t))  # noqa: E731
        with self.log.lock:
            now = [{"at": t.at, "state": "running", "level": 0, "time": clock(t.at), "server": self.name,
                    "took": time.time() - t.at, "prompt": t.prompt - (t.cached or 0), "cached": t.cached}
                   for t in self.log.running.values()]
        return now + [{**r, "state": "failed" if r["status"] >= 400 else "ok", "level": 2 if r["status"] >= 400 else 0,
                       "time": clock(r["at"]), "server": self.name} for r in list(self.recent)]


class LLM(threading.Thread):
    """Every Ollama the machine file probes; the thread watches the sockets to them."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.servers: dict[str, Server] = {}

    def run(self) -> None:
        while True:
            try:
                for s in list(self.servers.values()):
                    s.look()
            except Exception:  # noqa: BLE001 — one odd line must not end the watch
                log_error("llm sockets")
                time.sleep(30)
            time.sleep(LOOK)

    def server(self, name: str) -> Server:
        return self.servers.setdefault(name, Server(name))

    def metrics(self) -> list[tuple[str, float, dict]]:
        return [row for s in list(self.servers.values()) for row in s.metrics()]

    def model_rows(self) -> list[dict]:
        return [row for s in list(self.servers.values()) for row in s.model_rows()]

    def request_rows(self) -> list[dict]:
        rows = [row for s in list(self.servers.values()) for row in s.request_rows()]
        return sorted(rows, key=lambda r: (r["state"] != "running", -r["at"]))[:100]
