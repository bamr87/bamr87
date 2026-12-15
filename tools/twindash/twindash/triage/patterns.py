"""Patterns: a journal entry → who logged it, its template and a fingerprint.

The template is the message with the parts that change between occurrences replaced: times, UUIDs, hex ids, IP and
MAC addresses, long random tokens, numbers. Numbers that name *what* went wrong stay: a port below the ephemeral
range ("connect_to 127.0.0.1 port 4318" and "port 4002" are two problems), exit statuses, signals, error codes.

Who logged it: SYSLOG_IDENTIFIER (else the command), or the container name for a container's output. Container
output reaches journald through conmon with stderr at "err" whatever the line says, so its priority is read from the
words in the line instead. Units are folded the same way (transient health-check units, session-N.scope, template
instances), since they only label the pattern."""
from __future__ import annotations

import hashlib
import re

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]")
UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
STAMP = re.compile(r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?(?: [+-]\d{4})?(?: [A-Z]{3,5}\b)?")
CLOCK = re.compile(r"\b\d\d?:\d\d:\d\d(?:[.,]\d+)?\b")
MAC = re.compile(r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b")
PCI = re.compile(r"\b[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]\b")
IP4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
IP6 = re.compile(r"(?<![\w:.])(?=[0-9a-fA-F]*:[0-9a-fA-F]*:)[0-9a-fA-F:]{3,}(?:%[\w.-]+)?(?![\w:])")
HEX = re.compile(r"\b(?:0x[0-9a-fA-F]+|(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{8,}|\d{16,})\b")
# random ids: 20+ chars mixing upper, lower and digits (Elasticsearch index uuids are 22); paths and words rarely do
TOKEN = re.compile(r"(?<![\w+=-])(?=[\w+=-]*\d)(?=[\w+=-]*[a-z])(?=[\w+=-]*[A-Z])[\w+=-]{20,}")
NUM = re.compile(r"\d+(?:[.,]\d+)*")
KEEP = re.compile(r"(?:\bport[ =:]|\bstatus[ =:]|\bcode[ =:]|\bexit code |\bsignal |\berrno[ =:]|\bHTTP/\d\.\d\"? |\bsig=|\berror )$", re.I)
RUNS = re.compile(r"<n>(?:[.:,_/-]<n>)+")
SPACE = re.compile(r"\s+")
# podman events list every label of the container, in a different order each time: keep what identifies it
PODMAN_EVENT = re.compile(r"^(?P<head>.*?\b(?:container|pod) [a-z_]+ [0-9a-f]{12,64}) \((?P<body>.*)\)$")
EVENT_KEEP = ("image", "name", "health_status")
AUTO_NAME = re.compile(r"[a-z]+_[a-z]+")   # podman run without --name: adjective_scientist

UNITS = [
    (re.compile(r"^[0-9a-f]{64}-[0-9a-f]+\.(service|timer)$"), r"healthcheck.\1"),   # podman's transient health checks
    (re.compile(r"^libpod-(conmon-)?[0-9a-f]{64}\.scope$"), r"libpod-\1container.scope"),
    (re.compile(r"^session-\d+\.scope$"), "session.scope"),
    (re.compile(r"-\d+\.scope$"), ".scope"),
    (re.compile(r"@[^.@]*\.(service|socket|timer|mount)$"), r"@.\1"),
]
CONTAINER_LEVEL = re.compile(r"(?i)\b(panic|fatal|critical|crit|emerg|alert)\b|\b(error|err|exception|traceback|failed)\b|\b(warn|warning)\b")


def _num(m: re.Match) -> str:
    k = KEEP.search(m.string, max(0, m.start() - 14), m.start())
    if not k:
        return "<n>"
    if k.group(0).lower().startswith("port") and int(m.group(0).split(".")[0].split(",")[0] or 0) >= 32768:
        return "<n>"    # an ephemeral (client) port: every connection has its own
    return m.group(0)


def template(msg: str) -> str:
    s = ANSI.sub("", msg)
    if (m := PODMAN_EVENT.match(s)):
        kv = dict(part.split("=", 1) for part in m.group("body").split(", ") if "=" in part)
        s = m.group("head") + " (" + ", ".join(f"{k}={kv[k]}" for k in EVENT_KEEP if k in kv) + ")"
    s = UUID.sub("<uuid>", s)
    s = STAMP.sub("<ts>", s)
    s = CLOCK.sub("<time>", s)
    s = MAC.sub("<mac>", s)
    s = PCI.sub("<pci>", s)
    s = IP4.sub("<ip>", s)
    s = IP6.sub("<ip>", s)      # placeholders hold no digits: numbers are folded last
    s = HEX.sub("<hex>", s)
    s = TOKEN.sub("<id>", s)
    s = NUM.sub(_num, s)
    s = RUNS.sub("<n>", s)
    return SPACE.sub(" ", s).strip()[:400]


def unit_name(unit: str) -> str:
    for rx, repl in UNITS:
        unit = rx.sub(repl, unit)
    return unit


def container_name(name: str) -> str:
    if AUTO_NAME.fullmatch(name):
        return "podman-run"   # one source for all unnamed one-off containers
    return re.sub(r"[0-9a-f]{12,}|\d+", "<n>", name)


def text(v) -> str:
    """journalctl -o json gives binary fields as byte arrays."""
    if isinstance(v, list):
        return bytes(v).decode(errors="replace")
    return v if isinstance(v, str) else ("" if v is None else str(v))


def parse(e: dict) -> dict:
    """One journalctl -o json object → the fields triage uses."""
    msg = text(e.get("MESSAGE"))
    container = text(e.get("CONTAINER_NAME"))
    ident = container_name(container) if container else (text(e.get("SYSLOG_IDENTIFIER")) or text(e.get("_COMM")) or "?")
    try:
        prio = int(text(e.get("PRIORITY")) or 6)
    except ValueError:
        prio = 6
    if container:
        m = CONTAINER_LEVEL.search(msg)
        prio = 6 if not m else (2 if m.group(1) else 3 if m.group(2) else 4)
    tmpl = template(msg)
    return {
        "ts": int(text(e.get("__REALTIME_TIMESTAMP")) or 0) / 1e6,
        "cursor": text(e.get("__CURSOR")),
        "msg": ANSI.sub("", msg)[:2000],
        "prio": prio,
        "ident": ident,
        "comm": text(e.get("_COMM")),
        "unit": unit_name(text(e.get("_SYSTEMD_USER_UNIT")) or text(e.get("_SYSTEMD_UNIT"))),
        "container": container,
        "template": tmpl,
        "fp": fingerprint(ident, tmpl),
    }


def fingerprint(ident: str, tmpl: str) -> str:
    return hashlib.sha1(f"{ident}\x1f{tmpl}".encode()).hexdigest()[:12]


FIELDS = ("MESSAGE,PRIORITY,SYSLOG_IDENTIFIER,_COMM,_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT,CONTAINER_NAME,"
          "__REALTIME_TIMESTAMP,__CURSOR")
