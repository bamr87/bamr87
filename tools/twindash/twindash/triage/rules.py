"""Alert parameters: deterministic rules over single journal entries, counted per key within a window.

A rule matches an entry by identifier (`ident`, regex on the pattern's who) and message (`match`, regex on the raw
message; a named group starting with "key" names what is counted, e.g. the source address). `levels` = [[count,
severity], …] within `window` seconds: the highest level reached fires, once per `cooldown` unless it escalates.
Optional:
* `comm` — regex the entry's _COMM must match, so a `logger -t sshd …` can't fake an sshd entry
* `exclude` — regex on the message (or the key) that drops the match
* `public` — levels used instead when the key is a globally routable IP address (this machine is LAN-only)
* `new` — severity when the key has never been seen before (remembered in the database; the first run's backfill
  only learns)
* `severity` "info" records an event without an alert

Override any field, or disable a rule, in the machine file: [triage.rules.ssh-auth-failures] levels = [[10, "high"]]
or enabled = false; a new table name adds a rule."""
from __future__ import annotations

import ipaddress
import re
import time
from collections import deque

from . import rank

SSHD = r"^sshd(-session)?$"

RULES: dict[str, dict] = {
    # ---- security --------------------------------------------------------------------------------------------
    "ssh-auth-failures": {
        "category": "security", "ident": r"^sshd", "comm": SSHD, "window": 600,
        "match": r"(?:Failed \S+ for (?:invalid user )?\S* ?from|Invalid user \S* from|authentication failure;.*rhost=|"
                 r"maximum authentication attempts exceeded for \S+ from|Connection closed by (?:invalid|authenticating) user \S+)"
                 r" ?(?P<key>[0-9a-fA-F.:]+)",
        "levels": [[5, "high"], [30, "critical"]],
        "public": [[1, "critical"]],
        "title": "ssh authentication failures from {key}: {count} in {window}",
    },
    "ssh-login": {
        "category": "security", "ident": r"^sshd", "comm": SSHD, "window": 60,
        "match": r"Accepted (?P<method>\S+) for (?P<user>\S+) from (?P<key>[0-9a-fA-F.:]+)",
        "levels": [[1, "info"]], "new": "warn", "public": [[1, "critical"]],
        "title": "ssh login as {user} ({method}) from {key}",
    },
    "sudo-failure": {
        "category": "security", "ident": r"^sudo$", "window": 600,
        "match": r"(?:^\s*(?P<key>\S+) : (?:\d+ incorrect password attempts?|user NOT in sudoers|command not allowed)|"
                 r"pam_unix\(sudo:auth\): authentication failure;.*\buser=(?P<key_2>\S+))",
        "levels": [[1, "warn"], [3, "high"]],
        "title": "sudo authentication failures for {key}: {count} in {window}",
    },
    "sudo-network-change": {
        "category": "security", "ident": r"^sudo$", "window": 60,
        "match": r"^\s*(?P<key>\S+) : .*COMMAND=(?P<cmd>\S*(?:firewall-cmd|iptables|ip6tables|nft|ufw|sshd_config|authorized_keys)\b.*)",
        "levels": [[1, "high"]],
        "title": "{key} changed network/ssh security with sudo: {cmd}",
    },
    "sudo-used": {
        "category": "security", "ident": r"^sudo$", "window": 60,
        "match": r"^\s*(?P<key>\S+) : .*COMMAND=(?P<cmd>.*)$", "levels": [[1, "info"]],
        "title": "sudo by {key}: {cmd}",
    },
    "polkit-failure": {
        "category": "security", "ident": r"^polkitd$", "window": 600,
        "match": r"(?:Operator of .* FAILED to authenticate|authentication failure)(?P<key>)",
        "levels": [[1, "warn"], [3, "high"]],
        "title": "polkit authentication failures: {count} in {window}",
    },
    "account-change": {
        "category": "security", "window": 60,
        "ident": r"^(useradd|userdel|usermod|groupadd|groupdel|groupmod|passwd|chpasswd|chage|gpasswd|chsh)$",
        "match": r"(?P<key>)", "levels": [[1, "high"]],
        "title": "account change: {message}",
    },
    "kernel-taint": {
        "category": "security", "ident": r"^kernel$", "window": 3600,
        "match": r"(?:module verification failed|loading out-of-tree module taints kernel|Lockdown: .*: (?:unsigned|.*is restricted))(?P<key>)",
        "levels": [[1, "warn"]],
        "title": "kernel: {message}",
    },
    # ---- hardware and kernel ------------------------------------------------------------------------------------
    "gpu-fault": {
        "category": "hardware", "ident": r"^kernel$", "window": 3600,
        "match": r"amdgpu.*(?:ring \S+ timeout|GPU reset|GPU recovery|VM_L2_PROTECTION_FAULT|page fault|GPU fault|"
                 r"failed to (?:initialize|resume|load)|hang)(?P<key>)",
        "levels": [[1, "high"], [3, "critical"]],
        "title": "GPU fault ({count} in {window}): {message}",
    },
    "disk-error": {
        "category": "hardware", "ident": r"^kernel$", "window": 3600,
        "match": r"(?:I/O error|Buffer I/O error|blk_update_request|critical medium error|EXT4-fs (?:error|warning)|"
                 r"BTRFS (?:error|warning|critical)|XFS .*(?:error|corrupt)|nvme\S*: .*(?:timeout|resetting|Abort|I/O \d+ QID)|"
                 r"ata\d+(?:\.\d+)?: (?:failed command|exception|hard resetting link)|SError:)(?P<key>)",
        "exclude": r"dev (?:loop|sr|zram|fd)\d|fuse",
        "levels": [[1, "critical"]],
        "title": "disk error: {message}",
    },
    "machine-check": {
        "category": "hardware", "ident": r"^kernel$", "window": 3600,
        "match": r"(?:Machine check|mce: \[Hardware Error\]|\[Hardware Error\]|EDAC \S+: .*(?:CE|UE) )(?P<key>)",
        "levels": [[1, "critical"]],
        "title": "hardware error: {message}",
    },
    "oom-kill": {
        "category": "system", "ident": r"^(kernel|systemd-oomd)$", "window": 3600,
        "match": r"(?:Out of memory: Killed process \d+ \((?P<key>[^)]+)\)|Killed (?P<key_2>\S+) due to memory)",
        "levels": [[1, "high"], [3, "critical"]],
        "title": "out of memory: killed {key} ({count} in {window})",
    },
    "kernel-bug": {
        "category": "system", "ident": r"^kernel$", "window": 3600,
        "match": r"(?:\bBUG:|\bOops\b|kernel panic|general protection fault, |soft lockup|self-detected stall|"
                 r"blocked for more than \d+ seconds|WARNING: CPU: \d+ PID)(?P<key>)",
        "levels": [[1, "high"], [3, "critical"]],
        "title": "kernel: {message}",
    },
    "segfault": {
        "category": "system", "ident": r"^kernel$", "window": 900,
        "match": r"(?:(?P<key>[^\s\[]+)\[\d+\]: segfault at|traps: (?P<key_2>[^\s\[]+)\[\d+\] (?:general protection|trap))",
        "levels": [[3, "warn"], [10, "high"]],
        "title": "{key} segfaulting: {count} in {window}",
    },
    "thermal": {
        "category": "hardware", "ident": r"^kernel$", "window": 3600,
        "match": r"(?:temperature above threshold|clock throttled|thermal.*(?:critical|shutdown)|Package temperature)(?P<key>)",
        "levels": [[1, "high"]],
        "title": "thermal: {message}",
    },
    "disk-full": {
        "category": "system", "window": 3600,
        "match": r"No space left on device(?P<key>)",
        "levels": [[1, "high"]],
        "title": "no space left on device ({ident})",
    },
    # ---- services ---------------------------------------------------------------------------------------------
    "crash-loop": {
        "category": "service", "ident": r"^systemd-coredump$", "window": 900,
        "match": r"Process \d+ \((?P<key>[^)]+)\) of user \d+ (?:dumped core|terminated abnormally)",
        "levels": [[3, "warn"], [10, "high"]],
        "title": "{key} crashing: {count} core dumps in {window}",
    },
    "container-crash-loop": {
        "category": "service", "ident": r"^podman$", "window": 900,
        "match": r"container died [0-9a-f]+ \(image=[^,]+, name=(?P<key>[^,)]+)",
        "levels": [[10, "warn"], [50, "high"]],
        "title": "container {key} restarting: died {count} times in {window}",
    },
    "unit-failed": {
        "category": "service", "ident": r"^(systemd|init)$", "window": 3600,
        "match": r"^(?P<key>\S+?): (?:Failed with result '[^']+'|Main process exited, code=(?:exited|killed|dumped), status=(?!0/)\S+)",
        "exclude": r"^(?:[0-9a-f]{64}-|app-|run-|dbus-:|drkonqi|systemd-coredump@)",
        "levels": [[1, "warn"], [5, "high"]],
        "title": "unit {key} failed ({count} in {window})",
    },
    "restart-loop": {
        "category": "service", "ident": r"^(systemd|init)$", "window": 900,
        "match": r"^(?P<key>\S+?): (?:Scheduled restart job, restart counter is at \d+|Start request repeated too quickly)",
        "levels": [[5, "warn"], [20, "high"]],
        "title": "unit {key} restart loop: {count} in {window}",
    },
    "ssh-forward-dead": {
        "category": "network", "ident": r"^sshd", "comm": SSHD, "window": 600,
        "match": r"connect_to (?P<host>\S+) port (?P<key>\d+): failed",
        "levels": [[20, "warn"]],
        "title": "an ssh tunnel forwards to {host}:{key}, where nothing listens ({count} failures in {window})",
    },
    "journal-suppressed": {
        "category": "system", "ident": r"^systemd-journald$", "window": 3600,
        "match": r"(?:Suppressed \d+ messages from (?P<key>\S+)|Missed \d+ kernel messages|corrupted or uncleanly shut down)",
        "levels": [[1, "warn"]],
        "title": "journald dropped messages: {message}",
    },
}


def compile_rules(overrides: dict) -> list["Rule"]:
    out = []
    for name in sorted(set(RULES) | set(overrides)):
        spec = {**RULES.get(name, {}), **(overrides.get(name) or {})}
        if spec.get("enabled", True) and spec.get("match"):
            out.append(Rule(name, spec))
    return out


def is_public(key: str) -> bool:
    try:
        return ipaddress.ip_address(key.split("%")[0]).is_global
    except ValueError:
        return False


class Rule:
    def __init__(self, name: str, spec: dict) -> None:
        self.name, self.spec = name, spec
        self.category = spec.get("category", "system")
        self.ident = re.compile(spec["ident"]) if spec.get("ident") else None
        self.comm = re.compile(spec["comm"]) if spec.get("comm") else None
        self.match = re.compile(spec["match"])
        self.exclude = re.compile(spec["exclude"]) if spec.get("exclude") else None
        self.window = float(spec.get("window", 600))
        self.levels = sorted((int(c), s) for c, s in spec.get("levels", [[1, "warn"]]))
        self.public = sorted((int(c), s) for c, s in spec["public"]) if spec.get("public") else None
        self.new = spec.get("new")
        self.title = spec.get("title", name + ": {message}")
        self.cooldown = float(spec.get("cooldown", 0))
        self.hits: dict[str, deque] = {}

    def check(self, ev: dict) -> dict | None:
        """The match's fields when this entry matches, else None."""
        if self.ident and not self.ident.search(ev["ident"]):
            return None
        if self.comm and not self.comm.search(ev["comm"]):
            return None
        m = self.match.search(ev["msg"])
        if not m:
            return None
        groups = {k: v for k, v in m.groupdict().items() if v is not None}
        key = next((v for k, v in sorted(groups.items()) if k.startswith("key")), "")
        if self.exclude and (self.exclude.search(ev["msg"]) or (key and self.exclude.search(key))):
            return None
        return {**groups, "key": key}

    def count(self, key: str, ts: float) -> int:
        q = self.hits.setdefault(key, deque())
        q.append(ts)
        while q and q[0] < ts - self.window:
            q.popleft()
        if len(self.hits) > 5000:   # a scan from many addresses: forget the quiet ones
            self.hits = {k: v for k, v in self.hits.items() if v and v[-1] >= ts - self.window}
        return len(q)

    def level(self, key: str, n: int) -> str | None:
        levels = self.public if self.public and key and is_public(key) else self.levels
        sev = None
        for c, s in levels:
            if n >= c:
                sev = s
        return sev


class Engine:
    """All rules over one entry → the alerts due now (once per cooldown per rule and key, again on escalation)."""

    def __init__(self, rules: list[Rule], cooldown: float, seen) -> None:
        self.rules, self.cooldown, self.seen = rules, cooldown, seen   # seen(kind, value, learn) → bool (known before)
        self.fired: dict[tuple[str, str], tuple[str, float]] = {}

    def check(self, ev: dict, learning: bool = False) -> list[dict]:
        out = []
        for r in self.rules:
            g = r.check(ev)
            if g is None:
                continue
            key = g["key"]
            n = r.count(key, ev["ts"])
            sev = r.level(key, n)
            if r.new and key and not self.seen(r.name, key) and rank(r.new) > rank(sev or ""):
                sev = r.new
            if learning or sev is None:
                continue
            last = self.fired.get((r.name, key))
            cool = r.cooldown or self.cooldown
            if last and rank(sev) <= rank(last[0]) and ev["ts"] - last[1] < cool:
                continue
            self.fired[(r.name, key)] = (sev, ev["ts"])
            win = f"{r.window / 60:.0f} min" if r.window < 7200 else f"{r.window / 3600:.0f} h"
            fields = {**g, "count": n, "window": win, "message": ev["msg"][:160], "ident": ev["ident"]}
            try:
                title = r.title.format(**fields)
            except (KeyError, IndexError, ValueError):
                title = f"{r.name}: {ev['msg'][:120]}"
            out.append({"rule": r.name, "category": r.category, "severity": sev, "key": key, "count": n,
                        "title": title[:200], "fields": {k: v for k, v in g.items() if k != "key"}})
        if len(self.fired) > 20000:
            cut = time.time() - 86400
            self.fired = {k: v for k, v in self.fired.items() if v[1] >= cut}
        return out
