"""The journal at a priority and worse (warning by default): one `journalctl -f`, the last N entries kept as rows
for the journal feed, lines counted per priority for the exporter (only lines logged after it started, so a restart
doesn't replay the backlog into the counter)."""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from collections import deque

PRIORITIES = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]
FIELDS = "MESSAGE,PRIORITY,SYSLOG_IDENTIFIER,_COMM,_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT,__REALTIME_TIMESTAMP,CONTAINER_NAME"


class Journal(threading.Thread):
    def __init__(self, cfg: dict) -> None:
        super().__init__(daemon=True)
        j = cfg["journal"]
        self.keep = int(j.get("keep") or 300)
        self.priority = j.get("priority") or "warning"
        self.exclude_ids = set(j.get("exclude_ids") or [])
        self.exclude = re.compile(j["exclude"]) if j.get("exclude") else None
        # A container's stdout/stderr reaches journald through conmon with stderr at "err" whatever it says (Prometheus'
        # INFO lines included); the containers board already counts each container's log and error lines.
        self.containers = bool(j.get("containers"))
        self.rows: deque = deque(maxlen=self.keep)
        self.counts: dict[str, int] = {p: 0 for p in PRIORITIES[: PRIORITIES.index(self.priority) + 1]
                                       } if self.priority in PRIORITIES else {}
        self.lock = threading.Lock()
        self.started = time.time()
        self.error = ""

    def run(self) -> None:
        backlog = self.keep
        while True:
            cmd = ["journalctl", "-f", "-n", str(backlog), "-p", self.priority, "-a", "-q", "-o", "json",
                   f"--output-fields={FIELDS}"]
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                self.error = f"journalctl: {e}"
                return
            for raw in p.stdout or []:
                try:
                    self.entry(json.loads(raw))
                except (ValueError, TypeError, KeyError):
                    continue
            p.wait()
            backlog = 0      # following again after journald restarted: the backlog is already here
            time.sleep(10)

    def entry(self, e: dict) -> None:
        if not self.containers and (e.get("CONTAINER_NAME") or e.get("_COMM") == "conmon"):
            return
        ident = e.get("SYSLOG_IDENTIFIER") or e.get("_COMM") or ""
        if ident in self.exclude_ids:
            return
        msg = e.get("MESSAGE")
        if isinstance(msg, list):   # binary messages come as byte arrays
            msg = bytes(msg).decode(errors="replace")
        msg = (msg or "").replace("\x1b", "")
        if self.exclude and self.exclude.search(msg):
            return
        unit = ident or e.get("_SYSTEMD_UNIT") or e.get("_SYSTEMD_USER_UNIT") or "?"
        try:
            prio = int(e.get("PRIORITY", 6))
        except ValueError:
            prio = 6
        ts = int(e.get("__REALTIME_TIMESTAMP", 0)) / 1e6
        name = PRIORITIES[prio] if 0 <= prio < len(PRIORITIES) else str(prio)
        with self.lock:
            self.rows.append({"time": time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "", "unit": unit,
                              "priority": name, "level": 2 if prio <= 3 else 1, "message": msg})
            if ts >= self.started:
                self.counts[name] = self.counts.get(name, 0) + 1

    def feed(self) -> list[dict]:
        with self.lock:
            return list(reversed(self.rows))
