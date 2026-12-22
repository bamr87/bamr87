"""triage — the journal, read continuously, grouped into patterns and judged.

Every journal entry (system and user journals, all priorities) is reduced to a pattern: the message with its
variable parts (numbers, ids, addresses, times) replaced, keyed by the program that logged it. Patterns are counted
per minute in a SQLite file, so "what is this machine saying, how often, since when" is one query instead of an
afternoon of sed | sort | uniq -c. (That is how the x870e review of 2026-12-06 went: a container restarting 63,670
times had filled the 50 MB journal until it held 25 minutes, and nothing said so.)

Two judges:
* rules (rules.py): deterministic alert parameters — hardware and kernel errors, OOM kills, ssh brute force and new
  login sources, sudo failures, account and firewall changes, crash and restart loops, dead tunnels, journal floods.
  They fire at once and set the floor of an alert's severity.
* a local LLM (llm.py, Ollama): every pattern that is new at warning or worse, that a rule hit, or that floods gets a
  verdict (noise · benign · degraded · suspicious · critical) with the likely cause and one next step. Verdicts are
  cached per pattern. Ollama is started on demand (or only used while it is up: `[triage.llm].ollama`) and left alone while a Steam game runs; the rules don't need it.

Alerts at [triage].notify and worse go out at once (SQLite, events.jsonl, the desktop; the workstation pulls them
with `twindash triage alerts --after ID --json`); warnings are collected into a digest every few hours.

Settings: [triage] in the machine file, merged over DEFAULTS below (kept here rather than in config.DEFAULTS so the
package stays self-contained)."""
from __future__ import annotations

from ..config import expand, merge

SEVERITIES = ["info", "warn", "high", "critical"]

DEFAULTS: dict = {
    "enabled": True,
    "db": "~/.local/share/twindash/triage/triage.db",
    "events": "~/.local/share/twindash/events.jsonl",   # one JSON line per alert, verdict and daemon event
    "listen": "127.0.0.1", "port": 9107,     # /metrics and /api/{status,alerts,patterns,verdicts}
    "backfill": "-1h",                        # first run only: journal read before following it, all counted as known
    "notify": "high",                         # alerts at this severity and worse go out at once …
    "digest": "warn",                         # … these wait for the next digest
    "digest_every": 21600,
    "cooldown": 3600,                         # the same alert (rule + key, or pattern) at most once per this, unless it escalates
    "flood": {"total": 1500, "pattern": 300, "minutes": 3},   # entries/min (all, one pattern) held this many minutes
    "burst": {"factor": 10, "min": 20},       # a judged pattern at factor × its hourly rate (and ≥ min/min) is judged again
    "retriage": {"growth": 10, "age": 7 * 86400},   # … and after growing factor × since its verdict, or a week
    "new_priority": 4,                        # new patterns at this priority or worse (warning) get a verdict
    "keep_days": 30,                          # per-minute counts; patterns unseen 90 days and alerts after a year go too
    "redact": [r"sk-ant-[A-Za-z0-9_\-]+", r"github_pat_[A-Za-z0-9_]+", r"gh[pous]_[A-Za-z0-9]{20,}",
               r"AIza[A-Za-z0-9_\-]{20,}", r"(?i)(password|passwd|token|secret)=\S+"],
    "context": "",                            # facts about this machine for the LLM, after [machine].description
    "llm": {
        "url": "http://127.0.0.1:11434",
        "model": "qwen2.5:14b",               # benchmarked 2026-12-06 against qwen3:8b: better at calling noise noise
        "think": False,                       # thinking models: answer directly (10× faster, same verdicts here)
        "ollama": "on-demand",                # on-demand: start the unit when there is work · running: use it only if up · off
        "unit": "ollama.service",
        "stop_idle": 1800,                    # stop the unit again after this long without work (only if triage started it)
        "games": "pause",                     # pause: no LLM calls while a Steam game runs (rules still alert) · ignore
        "timeout": 180, "num_ctx": 4096, "keep_alive": "10m",
        "max_per_hour": 120,
        "confidence": {"suspicious": 0.6, "critical": 0.5},   # below these a verdict is recorded but doesn't alert
    },
    "elk": {"url": "", "min_priority": 6, "batch": 500, "every": 5.0, "buffer": 20000},   # Logstash http input; "" = off
    # each judgment as an OpenInference trace (pattern → the Ollama call: messages, tokens, timings) over OTLP/HTTP,
    # e.g. Phoenix's http://127.0.0.1:6006/v1/traces; "" = off. The pattern's fingerprint is the trace's session.id.
    "trace": {"url": "", "project": "twindash-triage"},
    "rules": {},                              # [triage.rules.<name>]: overrides of rules.RULES, or new rules (same keys)
}


def settings(cfg: dict) -> dict:
    t = merge(DEFAULTS, cfg.get("triage") or {})
    for k in ("db", "events"):
        t[k] = expand(t[k])
    return t


def rank(severity: str) -> int:
    return SEVERITIES.index(severity) if severity in SEVERITIES else -1
