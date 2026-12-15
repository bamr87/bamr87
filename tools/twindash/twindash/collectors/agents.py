"""Agents: what the AI agents on this machine are doing — the agents board's data.

  processes  every agent process here, from /proc ([agents].processes: Claude Code's CLI, the VS Code extension's copy,
             headless `claude -p` runs): where it works, CPU, memory, age
  activity   Agents Observe's API ([agents].observe), polled every few seconds: the sessions its Claude Code hooks
             report (this machine's, and other machines' that send to it) and their events, folded into one stream —
             prompts, tool calls (running → ok/failed, what they were given and what came back), subagents, permission
             requests, stops. Counted per event and per tool for Prometheus.
  ollama     the local models loaded and their VRAM (/api/ps)
  judgments  twindash triage's recent LLM verdicts (its /api/verdicts), each linked to its Phoenix trace

Rows carry a `url` into Agents Observe's session view or Phoenix's trace, as the viewer's browser reaches them
([agents].dashboard, [agents].phoenix): Grafana makes the cell a link, the terminal leaves it out."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import Counter, deque
from pathlib import Path
from urllib.parse import quote

from ..util import jget, log_error, read

HZ = os.sysconf("SC_CLK_TCK")
HOME = str(Path.home())
# hook event → the stream's word for it, and its level (0 ok, 1 wants attention, 2 failed). Tool calls are one row
# each (PreToolUse, then PostToolUse / PostToolUseFailure fill in the outcome); events not listed are only counted.
SHOWN = {"UserPromptSubmit": ("prompt", 0), "PreToolUse": ("tool", 0), "PermissionRequest": ("permission", 1),
         "PermissionDenied": ("denied", 1), "Notification": ("notification", 1), "Elicitation": ("question", 1),
         "SubagentStart": ("subagent", 0), "SubagentStop": ("subagent done", 0), "Stop": ("stop", 0),
         "StopFailure": ("stop failed", 2), "SessionStart": ("session start", 0), "SessionEnd": ("session end", 0),
         "PreCompact": ("compact", 0), "TaskCreated": ("task", 0)}
WAITING = {"Notification", "PermissionRequest", "Elicitation"}     # the agent is waiting for its person
IDLE_AFTER = 300
JUDGED = 86400                                                    # judgments listed: the last day


def line(v, n: int = 300) -> str:
    """One line of at most n characters from whatever a payload holds."""
    if v is None:
        return ""
    if not isinstance(v, str):
        v = json.dumps(v, ensure_ascii=False, default=str)
    v = re.sub(r"\s+", " ", v).strip()
    return v if len(v) <= n else v[: n - 1] + "…"


def given(ti) -> str:
    """What a tool call was given, the field that says the most first."""
    if not isinstance(ti, dict):
        return line(ti)
    for k in ("command", "file_path", "notebook_path", "url", "query", "pattern", "description", "skill", "subject",
              "prompt"):
        if ti.get(k):
            s = str(ti[k])
            if k == "pattern" and ti.get("path"):
                s += f"  in {ti['path']}"
            if k == "description" and ti.get("subagent_type"):
                s = f"{ti['subagent_type']}: {s}"
            return line(s)
    return line(ti)


def outcome(r) -> str:
    """What came back from a tool call."""
    if isinstance(r, dict):
        if r.get("stderr") and not r.get("stdout"):
            return line(r["stderr"])
        for k in ("stdout", "error", "content", "result", "output", "message", "filePath", "file", "type"):
            if r.get(k):
                v = r[k]
                if isinstance(v, dict):   # Read: {"file": {"filePath", "content", …}}: what it read, not where
                    v = v.get("content") or v.get("filePath") or v
                return line(v)
        return line(r)
    if isinstance(r, list):
        return line(" ".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in r))
    return line(r)


def tool_label(name: str) -> str:
    """Bounded label for Prometheus: an MCP tool counts under its server."""
    if name.startswith("mcp__"):
        return "mcp:" + name.split("__")[1]
    return name or "?"


def ago(s: float) -> str:
    return f"{s:.0f}s" if s < 90 else f"{s / 60:.0f}m" if s < 5400 else f"{s / 3600:.1f}h" if s < 172800 else f"{s / 86400:.0f}d"


class Agents(threading.Thread):
    def __init__(self, cfg: dict) -> None:
        super().__init__(daemon=True)
        a = cfg["agents"]
        self.a, self.name = a, cfg["machine"]["name"]
        self.names = set(a["processes"])
        self.hosts = dict(a["hosts"])
        self.lock = threading.Lock()
        self.t0 = time.time()                             # events before this are shown but not counted
        self.procs: list[dict] = []
        self.cpu_prev: dict[int, tuple[float, float]] = {}
        self.sessions: dict[str, dict] = {}               # id → the API's session + what we derived
        self.seen: dict[str, float] = {}                  # session id → newest event timestamp (ms) fetched
        self.rows: deque = deque(maxlen=int(a["keep"]))   # the stream, oldest first
        self.calls: dict[str, dict] = {}                  # tool_use_id → its row, until the outcome arrives
        self.subagents: dict[str, str] = {}               # agent id → its type
        self.events: Counter = Counter()                  # (event, host) → n
        self.tools: Counter = Counter()                   # (tool, host) → n
        self.failures: Counter = Counter()
        self.models: list[dict] = []
        self.judgments: list[dict] = []
        self.observe_up: bool | None = None
        self.error = ""
        tr = cfg.get("triage") or {}
        self.triage = f"http://{tr.get('listen', '127.0.0.1')}:{tr.get('port', 9107)}" if a["triage"] else ""

    def run(self) -> None:
        while True:
            t = time.monotonic()
            for fn in (self.scan, self.observe, self.ollama, self.judged):
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    log_error(f"agents {fn.__name__}")
            time.sleep(max(1.0, float(self.a["every"]) - (time.monotonic() - t)))

    # ---- processes -----------------------------------------------------------------------------------------
    def scan(self) -> None:
        now = time.time()
        btime = next((float(ln.split()[1]) for ln in read("/proc/stat").splitlines() if ln.startswith("btime")), 0.0)
        out, cpu = [], {}
        for d in Path("/proc").iterdir():
            if not d.name.isdigit() or read(d / "comm") not in self.names:
                continue
            try:
                argv = [x.decode(errors="replace") for x in (d / "cmdline").read_bytes().split(b"\0") if x]
                exe = os.readlink(d / "exe")
                cwd = os.readlink(d / "cwd")
                st = read(d / "stat").rsplit(")", 1)[1].split()
            except (OSError, IndexError):
                continue
            if not argv or os.path.basename(argv[0]) not in self.names:
                continue   # the same binary as a helper (Claude Code runs its search as `ugrep`)
            pid = int(d.name)
            ticks = (int(st[11]) + int(st[12])) / HZ
            prev = self.cpu_prev.get(pid)
            cpu[pid] = (ticks, now)
            rss = next((int(ln.split()[1]) * 1024 for ln in read(d / "status").splitlines() if ln.startswith("VmRSS")), 0)
            kind = ("vscode" if "vscode" in exe else "headless" if {"-p", "--print"} & set(argv) else "cli")
            out.append({"pid": str(pid), "ppid": st[1], "process": read(d / "comm"), "kind": kind,
                        "project": cwd.replace(HOME, "~", 1), "memory": rss,
                        "cpu": round(100 * (ticks - prev[0]) / (now - prev[1]), 1) if prev and now > prev[1] else None,
                        "age": ago(now - (btime + int(st[19]) / HZ)), "started": btime + int(st[19]) / HZ,
                        "args": line(" ".join(argv[1:]), 160)})
        pids = {r["pid"] for r in out}
        out = [r for r in out if r["ppid"] not in pids]
        out.sort(key=lambda r: -r["started"])
        with self.lock:
            self.procs, self.cpu_prev = out, cpu

    # ---- Agents Observe --------------------------------------------------------------------------------------
    def host_of(self, s: dict) -> str:
        path = s.get("transcriptPath") or s.get("startCwd") or ""
        for prefix, host in self.hosts.items():
            if path.startswith(prefix):
                return host
        return self.name if not path or path.startswith(HOME) else "other"

    def url(self, s: dict) -> str:
        base = self.a["dashboard"].rstrip("/")
        return f"{base}/#/{quote(s.get('projectSlug') or '_', safe='')}/{quote(s['id'], safe='')}" if base else ""

    def observe(self) -> None:
        api = self.a["observe"].rstrip("/")
        if not api:
            return
        now = time.time()
        recent = jget(f"{api}/sessions/recent?limit=100&since={int((now - float(self.a['window'])) * 1000)}", timeout=4)
        if not isinstance(recent, list):
            self.observe_up, self.error = False, f"Agents Observe not answering at {api}"
            return
        self.observe_up, self.error = True, ""
        for s in recent:
            sid = s["id"]
            have = self.seen.get(sid)
            if have is not None and (s.get("lastActivity") or 0) <= have:
                self.sessions[sid].update(s)
                continue
            if have is None:   # first sight: its latest events, not its whole history
                n = int(s.get("eventCount") or 0)
                evs = jget(f"{api}/sessions/{quote(sid, safe='')}/events?limit=60&offset={max(0, n - 60)}", timeout=6)
            else:
                evs = jget(f"{api}/sessions/{quote(sid, safe='')}/events?since={int(have)}", timeout=6)
            if not isinstance(evs, list):
                continue
            info = self.sessions.setdefault(sid, {"tools": 0, "prompts": 0, "running": 0, "last_event": "", "doing": ""})
            info.update(s, host=self.host_of(s))
            for e in sorted(evs, key=lambda e: (e.get("timestamp") or 0, e.get("id") or 0)):
                self.fold(info, e)
            self.seen[sid] = max([have or 0] + [e.get("timestamp") or 0 for e in evs])
        # forget sessions that left the window
        keep = {s["id"] for s in recent}
        for sid in [k for k in self.sessions if k not in keep]:
            self.sessions.pop(sid, None)
            self.seen.pop(sid, None)
        if len(self.calls) > 2000:
            live = {id(r) for r in self.rows}
            self.calls = {k: r for k, r in self.calls.items() if id(r) in live}

    def fold(self, info: dict, e: dict) -> None:
        """One hook event into the session's summary, the counters and the stream."""
        hook, p = e.get("hookName") or "", e.get("payload") or {}
        if not isinstance(p, dict):
            p = {}
        ts = (e.get("timestamp") or 0) / 1000
        host = info["host"]
        if ts >= self.t0:
            self.events[(hook, host)] += 1
        tool = p.get("tool_name") or ""
        agent = e.get("agentId") or ""
        if hook == "SubagentStart" and p.get("agent_id"):
            self.subagents[p["agent_id"]] = p.get("agent_type") or "subagent"
        sub = "" if not agent or agent == info["id"] else self.subagents.get(agent, "subagent")
        if hook in ("PostToolUse", "PostToolUseFailure"):
            row = self.calls.pop(p.get("tool_use_id") or "", None)
            failed = hook == "PostToolUseFailure"
            if failed and ts >= self.t0:
                self.failures[(tool_label(tool), host)] += 1
            if row:
                row.update(status="failed" if failed else "ok", level=2 if failed else 0,
                           result=line(p.get("error")) if failed else outcome(p.get("tool_response")),
                           seconds=round(ts - row["ts"], 1))
                info["running"] = max(0, info["running"] - 1)
            return
        if hook in WAITING or hook in ("Stop", "SessionStart", "UserPromptSubmit", "PreToolUse", "SessionEnd"):
            info["last_event"] = hook
        if hook not in SHOWN:
            return
        word, lv = SHOWN[hook]
        what = ""
        if hook == "UserPromptSubmit":
            what = line(p.get("prompt"))
            info["prompts"] += 1
        elif hook in ("PreToolUse", "PermissionRequest", "PermissionDenied"):
            what = given(p.get("tool_input"))
        elif hook in ("Notification", "Elicitation"):
            what = line(p.get("message"))
        elif hook in ("SubagentStart", "SubagentStop"):
            what = line(p.get("agent_type") or p.get("description") or "")
        elif hook in ("Stop", "StopFailure"):
            what = line(p.get("last_assistant_message") or p.get("error") or "")
        elif hook == "SessionStart":
            what = " · ".join(x for x in (p.get("source"), p.get("model")) if isinstance(x, str))
        elif hook == "SessionEnd":
            what = line(p.get("reason"))
        elif hook == "PreCompact":
            what = line(p.get("trigger"))
        elif hook == "TaskCreated":
            what = line(p.get("subject") or p.get("description") or p.get("task"))
        row = {"ts": ts, "time": time.strftime("%H:%M:%S", time.localtime(ts)), "host": host,
               "project": info.get("projectSlug") or info.get("projectName") or "", "session": info["id"][:8],
               "agent": sub, "event": word, "tool": tool, "what": what, "status": "", "result": "", "seconds": None,
               "level": lv, "url": self.url(info)}
        if hook == "PreToolUse":
            row["status"] = "running"
            info["tools"] += 1
            info["running"] += 1
            if p.get("tool_use_id"):
                self.calls[p["tool_use_id"]] = row
            if ts >= self.t0:
                self.tools[(tool_label(tool), host)] += 1
        info["doing"] = f"{tool}: {what}" if tool else f"{word}: {what}" if what else word
        with self.lock:
            self.rows.append(row)

    # ---- the local LLM and its judgments -------------------------------------------------------------------
    def ollama(self) -> None:
        url = self.a["ollama"].rstrip("/")
        if not url:
            return
        ps = jget(f"{url}/api/ps", timeout=2)
        self.models = [{"model": m.get("name") or m.get("model"), "vram": m.get("size_vram"), "size": m.get("size"),
                        "until": m.get("expires_at", "")[11:19]} for m in (ps or {}).get("models") or []]

    def judged(self) -> None:
        if not self.triage:
            return
        rows = jget(f"{self.triage}/api/verdicts?since={JUDGED}&limit=100", timeout=3)
        if not isinstance(rows, list):
            self.judgments = []
            return
        base = self.a["phoenix"].rstrip("/")
        out = [{"ts": r["verdict_at"], "time": time.strftime("%m-%d %H:%M", time.localtime(r["verdict_at"])),
                "ident": r.get("ident") or "", "verdict": r.get("verdict") or "", "confidence": r.get("confidence"),
                "title": r.get("title") or "", "model": r.get("verdict_model") or "", "why": r.get("verdict_reason") or "",
                "url": f"{base}/redirects/traces/{r['verdict_trace']}" if base and r.get("verdict_trace") else ""}
               for r in rows if r.get("verdict_at")]
        self.judgments = out

    # ---- what the exporter serves --------------------------------------------------------------------------
    def state(self, s: dict, now: float) -> tuple[str, int]:
        """(state, level for the dot): working, needs you, waiting (its turn is over), idle, ended."""
        if s.get("status") == "ended":
            return "ended", -1
        if s.get("last_event") in WAITING:
            return "needs you", 1
        quiet = now - (s.get("lastActivity") or 0) / 1000
        if s.get("running") or (quiet < 120 and s.get("last_event") not in ("Stop", "SessionEnd")):
            return "working", 0
        return ("waiting" if quiet < IDLE_AFTER else "idle"), -1

    def session_rows(self) -> list[dict]:
        now = time.time()
        out = []
        for s in list(self.sessions.values()):   # a snapshot: the poller adds and drops sessions meanwhile
            st, lv = self.state(s, now)
            out.append({"level": lv, "state": st, "host": s.get("host", ""), "project": s.get("projectSlug") or "",
                        "session": s["id"][:8], "agents": s.get("agentCount"), "events": s.get("eventCount"),
                        "prompts": s.get("prompts", 0), "tools": s.get("tools", 0), "running": s.get("running", 0),
                        "last": ago(now - (s.get("lastActivity") or 0) / 1000), "doing": s.get("doing", ""),
                        "at": s.get("lastActivity") or 0, "url": self.url(s)})
        order = {"needs you": 0, "working": 1, "waiting": 2, "idle": 3, "ended": 4}
        out.sort(key=lambda r: (order[r["state"]], -r["at"]))
        return out

    def stream(self) -> list[dict]:
        with self.lock:
            rows = sorted((dict(r) for r in self.rows), key=lambda r: -r["ts"])   # sessions arrive in any order
        now = time.time()
        for r in rows:
            if r["status"] == "running":
                r["seconds"] = round(max(0.0, now - r["ts"]), 1)
            r.pop("ts", None)
        return rows

    def proc_rows(self) -> list[dict]:
        with self.lock:
            rows = [dict(r) for r in self.procs]
        for r in rows:
            r.pop("started", None)
            r.pop("ppid", None)
        return rows

    def summary(self) -> tuple[int, str]:
        with self.lock:
            procs = list(self.procs)
        kinds = Counter(p["kind"] for p in procs)
        states = Counter(self.state(s, time.time())[0] for s in list(self.sessions.values()))
        text = f"{len(procs)} agent processes" + (f" ({', '.join(f'{n} {k}' for k, n in kinds.most_common())})" if procs else "")
        if self.a["observe"]:
            if self.observe_up is False:
                return 1, text + f" · {self.error}"
            text += " · sessions: " + (", ".join(f"{n} {k}" for k, n in states.most_common() if k != "ended") or "none active")
        if self.models:
            text += " · ollama: " + ", ".join(m["model"] for m in self.models)
        return (1 if states.get("needs you") else 0), text
