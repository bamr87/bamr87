"""Where alerts go on the machine: events.jsonl (one JSON object per line — alerts, verdicts, daemon events; the
timeline the monitoring plan's agents read) and the desktop (freedesktop notifications over the session bus, which
Plasma shows in Desktop Mode; in Game Mode nobody listens and the call just fails). The workstation pulls alerts
from the database itself (`twindash triage alerts --after ID --json`)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from pathlib import Path

ICON = {"critical": "dialog-error", "high": "dialog-warning", "warn": "dialog-information", "digest": "dialog-information"}
URGENCY = {"critical": 2, "high": 1}


class Notifier:
    def __init__(self, events: str) -> None:
        self.events = Path(events)
        self.events.parent.mkdir(parents=True, exist_ok=True)
        self.host = socket.gethostname()

    def event(self, kind: str, **fields) -> None:
        line = {"ts": round(time.time(), 3), "time": time.strftime("%FT%T%z"), "host": self.host,
                "source": "triage", "kind": kind, **fields}
        try:
            with self.events.open("a") as f:
                f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass

    def desktop(self, severity: str, title: str, body: str) -> bool:
        summary = f"{severity.upper()}: {title}"[:120]
        try:
            import dbus   # the system python's dbus-python; absent elsewhere → gdbus below
            bus = dbus.SessionBus()
            obj = bus.get_object("org.freedesktop.Notifications", "/org/freedesktop/Notifications")
            dbus.Interface(obj, "org.freedesktop.Notifications").Notify(
                "twindash triage", 0, ICON.get(severity, "dialog-information"), summary, body[:400], [],
                {"urgency": dbus.Byte(URGENCY.get(severity, 0))}, 0 if severity == "critical" else -1)
            return True
        except Exception:  # noqa: BLE001 — no session bus (Game Mode, ssh), no notification server
            pass
        try:
            env = dict(os.environ)
            env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/bus")
            r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                                "--object-path", "/org/freedesktop/Notifications",
                                "--method", "org.freedesktop.Notifications.Notify", "twindash triage", "0",
                                ICON.get(severity, "dialog-information"), summary, body[:400], "[]",
                                f"{{'urgency': <byte {URGENCY.get(severity, 0)}>}}", "-1"],
                               capture_output=True, timeout=5, env=env)
            return r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
