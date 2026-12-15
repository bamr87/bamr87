"""Crashes: every process that dies with a core-dumping signal, from systemd-coredump's journal entries (one
`journalctl -f`, all priorities, a few lines per crash). Counted per program, so a crash loop — the same program
dying again and again — shows up within minutes. It is what wore the x870e's NVMe from 2026-11-30 to 12-03:
a VS Code language server out of memory every ~2 min, each crash saved as a multi-GB core dump.

Works whatever happens to the dump (stored, truncated by ProcessSizeMax, or skipped for RLIMIT_CORE 0): the
"terminated abnormally" entry is written either way. The last hour is read back at start, so an exporter restart
doesn't hide a loop that is already running."""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from collections import deque

FIELDS = ("MESSAGE,COREDUMP_PID,COREDUMP_COMM,COREDUMP_EXE,COREDUMP_CMDLINE,COREDUMP_SIGNAL_NAME,COREDUMP_UID,"
          "COREDUMP_FILENAME,COREDUMP_USER_UNIT,COREDUMP_UNIT,__REALTIME_TIMESTAMP")
MSG = re.compile(r"Process (\d+) \((.*?)\) of user (\d+) (dumped core|terminated abnormally)")
SIG = re.compile(r"signal (\d+)/(\w+)")


class Crashes(threading.Thread):
    def __init__(self, cfg: dict) -> None:
        super().__init__(daemon=True)
        c = cfg["crashes"]
        self.loop, self.storm = c["loop"], c["storm"]   # [count, seconds]
        self.lock = threading.Lock()
        self.rows: deque = deque(maxlen=500)            # one per crash, newest last
        self.by_pid: dict[str, dict] = {}
        self.totals: dict[str, int] = {}                 # program → crashes seen
        self.error = ""

    def run(self) -> None:
        since = "-1h"
        while True:
            cmd = ["journalctl", "-f", "--since", since, "-q", "-o", "json", f"--output-fields={FIELDS}",
                   "SYSLOG_IDENTIFIER=systemd-coredump"]
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                self.error = f"journalctl: {e}"
                return
            for raw in p.stdout or []:
                try:
                    self.entry(json.loads(raw))
                except (ValueError, TypeError):
                    continue
            p.wait()
            since = "now"
            time.sleep(10)

    def entry(self, e: dict) -> None:
        msg = e.get("MESSAGE")
        if isinstance(msg, list):
            msg = bytes(msg).decode(errors="replace")
        m = MSG.search(msg or "")
        if not m:
            return
        pid = e.get("COREDUMP_PID") or m.group(1)
        ts = int(e.get("__REALTIME_TIMESTAMP", 0)) / 1e6 or time.time()
        with self.lock:
            row = self.by_pid.get(pid)
            if row is None:   # the first entry for this crash ("terminated abnormally …, processing…")
                prog = e.get("COREDUMP_COMM") or m.group(2)
                cmdline = e.get("COREDUMP_CMDLINE") or e.get("COREDUMP_EXE") or ""
                if isinstance(cmdline, list):
                    cmdline = bytes(cmdline).decode(errors="replace")
                row = {"ts": ts, "time": time.strftime("%m-%d %H:%M:%S", time.localtime(ts)), "process": prog,
                       "pid": int(pid) if str(pid).isdigit() else pid, "uid": m.group(3),
                       "signal": e.get("COREDUMP_SIGNAL_NAME") or "", "cmdline": cmdline[:300],
                       "unit": e.get("COREDUMP_USER_UNIT") or e.get("COREDUMP_UNIT") or "", "core": "processing"}
                self.by_pid[pid] = row
                self.rows.append(row)
                self.totals[prog] = self.totals.get(prog, 0) + 1
                if len(self.by_pid) > 1000:
                    self.by_pid = {r["pid"] if isinstance(r["pid"], str) else str(r["pid"]): r for r in self.rows}
            # the details arrive spread over the crash's entries: fill in whatever this one carries
            sig = e.get("COREDUMP_SIGNAL_NAME") or (f"SIG{ms.group(2)}" if (ms := SIG.search(msg or "")) else "")
            if sig and not row["signal"]:
                row["signal"] = sig
            cmdline = e.get("COREDUMP_CMDLINE") or e.get("COREDUMP_EXE")
            if isinstance(cmdline, list):
                cmdline = bytes(cmdline).decode(errors="replace")
            if cmdline and not row["cmdline"]:
                row["cmdline"] = cmdline[:300]
            text = msg or ""
            if "dumped core" in text:
                row["core"] = "stored"
            elif "without generating a coredump" in text:
                row["core"] = "not stored"
            if "truncated" in text:
                row["core"] = "truncated"
            fn = e.get("COREDUMP_FILENAME")
            if fn:
                row["core"] = "stored"

    def recent(self, seconds: float) -> dict[str, list[dict]]:
        """program → its crashes within the last `seconds`."""
        cut = time.time() - seconds
        out: dict[str, list[dict]] = {}
        with self.lock:
            for r in self.rows:
                if r["ts"] >= cut:
                    out.setdefault(r["process"], []).append(r)
        return out

    def verdict(self) -> tuple[int, str]:
        (ln, lw), (sn, sw) = self.loop, self.storm
        storm = {p: rs for p, rs in self.recent(sw).items() if len(rs) >= sn}
        loop = {p: rs for p, rs in self.recent(lw).items() if len(rs) >= ln}
        if storm or loop:
            lv = 2 if storm else 1
            worst = storm or loop
            parts = []
            for prog, rs in sorted(worst.items(), key=lambda kv: -len(kv[1])):
                what = rs[-1]["cmdline"].split(" --")[0].rsplit("/", 1)[-1][:60] if rs[-1]["cmdline"] else ""
                parts.append(f"{prog} ×{len(rs)} in {(sw if storm else lw) // 60:.0f} min" + (f" ({what})" if what and what != prog else ""))
            return lv, "crash loop: " + ", ".join(parts)
        with self.lock:
            last = self.rows[-1] if self.rows else None
        day = sum(len(rs) for rs in self.recent(86400).values())
        if not last:
            return 0, "no crashes since the exporter started (journal: last hour)"
        ago = (time.time() - last["ts"]) / 60
        when = f"{ago:.0f} min ago" if ago < 120 else f"{ago / 60:.0f} h ago"
        return 0, f"{day} in 24 h · last: {last['process']} {when} ({last['core']})"

    def feed(self) -> list[dict]:
        with self.lock:
            rows = [dict(r) for r in reversed(self.rows)]
        counts = {p: len(rs) for p, rs in self.recent(self.loop[1]).items()}
        for r in rows:
            r["level"] = 1 if counts.get(r["process"], 0) >= self.loop[0] else 0
            r.pop("ts", None)
        return rows
