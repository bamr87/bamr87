"""The triage daemon (systemd user unit twindash-triage.service): follows the journal from a saved cursor, so a
restart neither loses nor replays entries; counts patterns; runs the rules on every entry; feeds a priority queue of
patterns to the LLM judge; turns rule hits and verdicts into alerts; serves /metrics and /api/{status,alerts,patterns,verdicts}.

Threads: the reader (journalctl -f), the ticker (every 5 s: write counts to SQLite, floods and bursts, digests,
pruning, stopping an idle Ollama), the judge (one LLM call at a time) and, when [triage.elk].url is set, the shipper.

What gets judged, best first: patterns a rule alerted on (the verdict is attached to that alert), floods, new
patterns at warning or worse, bursts of already-judged ones; when nothing else waits, warning-or-worse patterns that
never got a verdict (the first run's backfill) or whose verdict is stale."""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import urllib.parse
from collections import Counter, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..otlp import Tracer
from ..util import log_error
from . import rank, settings
from .llm import LLM
from .notify import Notifier
from .patterns import FIELDS, fingerprint, parse, template
from .rules import Engine, compile_rules
from .ship import Shipper
from .store import Store

PRIORITIES = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]
FROM_VERDICT = {"critical": "critical", "suspicious": "high", "degraded": "warn"}


def ago(seconds: float) -> str:
    s = max(0, seconds)
    return f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.1f} h" if s < 172800 else f"{s / 86400:.0f} d"


class Triage:
    def __init__(self, cfg: dict) -> None:
        self.cfg, self.t = cfg, settings(cfg)
        self.prefix = cfg["machine"]["prefix"]
        self.store = Store(self.t["db"])
        self.notifier = Notifier(self.t["events"])
        m = cfg["machine"]
        machine = f"Machine: {m['name']} — {m.get('description', '')}"
        if self.t["context"].strip():
            machine += "\n" + self.t["context"].strip()
        self.llm = LLM(self.t, machine, self.store)
        tc = self.t["trace"]
        self.tracer = Tracer(tc["url"], "twindash-triage", tc["project"], {"host.name": m["name"]})
        self.redact = [re.compile(r) for r in self.t["redact"]]
        self.engine = Engine(compile_rules(self.t["rules"]), float(self.t["cooldown"]), self.store.seen)
        self.ship = Shipper(self.t["elk"], self.notifier.host) if self.t["elk"]["url"] else None
        self.lock = threading.RLock()
        self.pats = self.store.patterns()
        self.dirty: set[str] = set()
        self.pending: dict[tuple[str, int], int] = {}         # (fp, minute) → count, not yet in SQLite
        self.mc: dict[str, deque] = {}                         # fp ("" = all) → deque([minute, n]) for 61 minutes
        self.recent: deque = deque(maxlen=20000)               # (ts, fp): what else was logged around a pattern
        self.queue: dict[str, dict] = {}
        self.counts = Counter()
        self.stats = {"new": 0, "alerts": Counter(), "llm_ok": 0, "llm_error": 0, "llm_seconds": 0.0, "llm_last": "",
                      "llm_tokens": Counter()}
        self.streak: dict[str, int] = {}
        self.flood_fired: dict[str, float] = {}
        self.cursor = self.store.get("cursor")
        self.first_run = not self.cursor
        self.started = time.time()
        self.last_digest = float(self.store.get("last_digest") or 0) or self.started
        self.evaluated = int(self.started // 60)
        self.reader_state = "starting"

    # ---- reading -------------------------------------------------------------------------------------------------
    def read(self) -> None:
        while True:
            cmd = ["journalctl", "-f", "-q", "-a", "-o", "json", f"--output-fields={FIELDS}"]
            cmd += [f"--after-cursor={self.cursor}"] if self.cursor else ["--since", self.t["backfill"]]
            t0 = time.time()
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.reader_state = "following" + (" (catching up from the saved cursor)" if self.cursor else " (first run: backfill)")
            for raw in p.stdout or []:
                try:
                    ev = parse(json.loads(raw))
                except (ValueError, TypeError):
                    continue
                try:
                    self.ingest(ev)
                except Exception:  # noqa: BLE001 — one odd entry must not stop the reader
                    log_error("triage ingest")
                self.cursor = ev["cursor"] or self.cursor
            err = (p.stderr.read() if p.stderr else b"").decode(errors="replace").strip()
            p.wait()
            if time.time() - t0 < 5 and self.cursor and err:   # a cursor journald no longer knows
                self.notifier.event("daemon", message=f"journalctl refused the saved cursor ({err[:200]}); resuming 10 min back")
                self.cursor = ""
                self.t["backfill"] = "-10min"
            self.reader_state = f"journalctl exited ({p.returncode}) {err[:120]}; restarting"
            time.sleep(5)

    def ingest(self, ev: dict) -> None:
        if any(rx.search(ev["msg"]) for rx in self.redact):
            for rx in self.redact:
                ev["msg"] = rx.sub("[REDACTED]", ev["msg"])
            ev["template"] = template(ev["msg"])
            ev["fp"] = fingerprint(ev["ident"], ev["template"])
        learning = self.first_run and ev["ts"] < self.started
        fp, ts = ev["fp"], ev["ts"]
        minute = int(ts // 60)
        with self.lock:
            p = self.pats.get(fp)
            new = p is None
            if new:
                p = self.pats[fp] = {"fp": fp, "ident": ev["ident"], "unit": ev["unit"], "template": ev["template"],
                                     "priority": ev["prio"], "first_seen": ts, "last_seen": ts, "total": 0, "samples": [],
                                     "verdict": None, "muted_until": None}
            p["total"] += 1
            p["last_seen"] = max(p["last_seen"] or ts, ts)
            p["priority"] = min(p["priority"], ev["prio"])
            p["unit"] = ev["unit"] or p["unit"]
            if ev["msg"] not in p["samples"]:
                p["samples"] = (p["samples"] + [ev["msg"][:500]])[-5:]
            self.dirty.add(fp)
            self.pending[(fp, minute)] = self.pending.get((fp, minute), 0) + 1
            for key in (fp, ""):
                d = self.mc.setdefault(key, deque())
                if d and d[-1][0] == minute:
                    d[-1][1] += 1
                else:
                    d.append([minute, 1])
                while d and d[0][0] < minute - 60:
                    d.popleft()
            self.recent.append((ts, fp))
            self.counts[PRIORITIES[ev["prio"]] if 0 <= ev["prio"] < 8 else "info"] += 1
        hits = self.engine.check(ev, learning)
        if learning:
            return
        muted = self.muted(p)
        if new:
            self.stats["new"] += 1
            if ev["prio"] <= self.t["new_priority"] and not muted:
                self.enqueue(fp, "new", 2)
        for h in hits:
            self.rule_hit(h, ev, p, muted)
        if self.ship:
            self.ship.journal(ev)

    def find(self, fp: str) -> str:
        """A fingerprint from a unique prefix."""
        with self.lock:
            hits = [k for k in self.pats if k.startswith(fp)] if fp else []
        return hits[0] if len(hits) == 1 else ""

    def muted(self, p: dict) -> bool:
        return bool(p.get("muted_until")) and p["muted_until"] > time.time()

    def fresh(self, p: dict) -> bool:
        r = self.t["retriage"]
        return bool(p.get("verdict")) and time.time() - (p.get("verdict_at") or 0) < r["age"] \
            and p["total"] < max(1, p.get("verdict_total") or 1) * r["growth"]

    # ---- alerts ------------------------------------------------------------------------------------------------
    def rule_hit(self, h: dict, ev: dict, p: dict, muted: bool) -> None:
        if h["severity"] == "info":
            self.notifier.event("rule", rule=h["rule"], key=h["key"], title=h["title"], fp=ev["fp"])
            return
        if muted and h["severity"] != "critical":
            return
        detail = {"count": h["count"], "fields": h["fields"], "ident": ev["ident"], "unit": ev["unit"],
                  "message": ev["msg"][:500], "template": ev["template"]}
        if self.fresh(p):
            detail["verdict"] = {k: p.get(k) for k in ("verdict", "confidence", "title", "explanation", "action")}
        aid = self.emit({"ts": ev["ts"], "severity": h["severity"], "source": "rule", "rule": h["rule"],
                         "category": h["category"], "fp": ev["fp"], "key": h["key"], "title": h["title"], "detail": detail})
        if not self.fresh(p):
            self.enqueue(ev["fp"], f"rule:{h['rule']}", 4 + rank(h["severity"]), alert_id=aid, floor=h["severity"],
                         rule_title=h["title"])

    def emit(self, a: dict) -> int:
        aid = self.store.add_alert(a)
        a["id"] = aid
        self.stats["alerts"][a["severity"]] += 1
        self.notifier.event("alert", **a)
        if a["severity"] == "digest" or rank(a["severity"]) >= rank(self.t["notify"]):
            v = (a.get("detail") or {}).get("verdict") or {}
            body = v.get("explanation") or (a.get("detail") or {}).get("message") or ""
            self.notifier.desktop(a["severity"], a["title"], body)
        if self.ship:
            self.ship.doc("triage", {"event": {"kind": "alert", "severity": a["severity"]},
                                     "triage": {k: a.get(k) for k in ("id", "source", "rule", "category", "fp", "key", "title")},
                                     "message": a["title"]})
        return aid

    def enqueue(self, fp: str, reason: str, score: int, **extra) -> None:
        with self.lock:
            q = self.queue.setdefault(fp, {"score": 0, "reasons": set(), "since": time.time()})
            q["reasons"].add(reason)
            if score >= q["score"]:
                q["score"] = score
                q.update(extra)

    # ---- the ticker ----------------------------------------------------------------------------------------------
    def tick(self) -> None:
        last_prune = 0.0
        while True:
            time.sleep(5)
            try:
                self.flush()
                minute = int(time.time() // 60)
                while self.evaluated < minute - 1:   # each completed minute once
                    self.evaluated += 1
                    self.floods(self.evaluated)
                self.digest()
                if time.time() - last_prune > 3600:
                    self.store.prune(int(self.t["keep_days"]))
                    cut, old = time.time() - 3 * 86400, time.time() - 90 * 86400
                    with self.lock:   # the same as prune() deletes, so memory and the file agree
                        for fp in [k for k, p in self.pats.items() if (p["last_seen"] or 0) < old or
                                   (p["priority"] >= 5 and p["total"] <= 2 and not p.get("verdict") and (p["last_seen"] or 0) < cut)]:
                            del self.pats[fp]
                    last_prune = time.time()
            except Exception:  # noqa: BLE001
                log_error("triage tick")

    def flush(self) -> None:
        with self.lock:
            pats = [{k: self.pats[fp][k] for k in ("fp", "ident", "unit", "template", "priority", "first_seen",
                                                    "last_seen", "total", "samples")} for fp in self.dirty]
            pending, self.pending, self.dirty = self.pending, {}, set()
            cursor = self.cursor
        if pats or pending:
            self.store.flush(pats, pending)
        if cursor:
            self.store.put("cursor", cursor)

    def count_at(self, fp: str, minute: int) -> int:
        for m, n in reversed(self.mc.get(fp) or ()):
            if m == minute:
                return n
            if m < minute:
                break
        return 0

    def floods(self, minute: int) -> None:
        f, b = self.t["flood"], self.t["burst"]
        with self.lock:
            for fp in [k for k, d in self.mc.items() if k and (not d or d[-1][0] < minute - 60)]:
                del self.mc[fp]   # quiet for an hour
            busy = {fp: self.count_at(fp, minute) for fp in self.mc}
        total = busy.pop("", 0)
        for key, n, limit in [("", total, f["total"])] + [(fp, n, f["pattern"]) for fp, n in busy.items()]:
            if n <= limit:
                self.streak.pop(key, None)
                continue
            self.streak[key] = self.streak.get(key, 0) + 1
            if self.streak[key] < f["minutes"] or time.time() - self.flood_fired.get(key, 0) < self.t["cooldown"]:
                continue
            self.flood_fired[key] = time.time()
            if key == "":
                top = sorted(busy.items(), key=lambda kv: -kv[1])[:3]
                names = ", ".join(f"{self.pats[fp]['ident']} {n}" for fp, n in top if fp in self.pats)
                self.emit({"ts": time.time(), "severity": "warn", "source": "flood", "rule": "journal-flood",
                           "category": "system", "fp": top[0][0] if top else "", "key": "",
                           "title": f"journal flood: {n}/min for {self.streak[key]} min (top: {names})",
                           "detail": {"per_minute": n, "top": [{"fp": fp, "n": c} for fp, c in top]}})
            else:
                p = self.pats.get(key) or {}
                if self.muted(p):
                    continue
                self.emit({"ts": time.time(), "severity": "warn", "source": "flood", "rule": "pattern-flood",
                           "category": "system", "fp": key, "key": "",
                           "title": f"{p.get('ident', '?')} floods the journal: {n}/min — {p.get('template', '')[:90]}",
                           "detail": {"per_minute": n, "template": p.get("template"), "ident": p.get("ident")}})
                self.enqueue(key, "flood", 4)
        # bursts: a judged pattern suddenly far above its own last hour
        for fp, n in busy.items():
            p = self.pats.get(fp)
            if not p or not p.get("verdict") or fp in self.queue or n < b["min"] or self.muted(p):
                continue
            with self.lock:
                hour = sum(c for m, c in self.mc.get(fp, ()) if minute - 60 <= m < minute)
            if n >= b["factor"] * max(hour / 60, 0.1) and time.time() - (p.get("verdict_at") or 0) > 3600:
                self.enqueue(fp, "burst", 3)

    def digest(self) -> None:
        if time.time() - self.last_digest < self.t["digest_every"]:
            return
        self.last_digest = time.time()
        self.store.put("last_digest", str(self.last_digest))
        items = self.store.undigested(self.t["digest"])
        if not items:
            return
        hours = self.t["digest_every"] / 3600
        self.emit({"ts": time.time(), "severity": "digest", "source": "digest", "rule": None, "category": "digest",
                   "fp": "", "key": "", "title": f"{len(items)} {self.t['digest']} alert(s) in the last {hours:.0f} h: "
                   + "; ".join(i["title"][:60] for i in items[:3]) + (" …" if len(items) > 3 else ""),
                   "detail": {"alerts": [{"id": i["id"], "title": i["title"], "ts": i["ts"]} for i in items[:50]]}})
        self.store.mark_digested([i["id"] for i in items])

    # ---- judging ---------------------------------------------------------------------------------------------------
    def next_item(self) -> tuple[str, dict] | tuple[None, None]:
        with self.lock:
            if self.queue:
                fp = max(self.queue, key=lambda k: (self.queue[k]["score"], -self.queue[k]["since"]))
                return fp, self.queue.pop(fp)
            # the backlog (never judged, or stale) gets at most half the hourly budget: what happens now gets the rest
            hour = time.time() - 3600
            if sum(1 for c in self.llm.calls if c >= hour) >= self.t["llm"]["max_per_hour"] // 2:
                return None, None
            cut, worst = time.time() - 86400, int(self.t["new_priority"])
            for fp, p in sorted(self.pats.items(), key=lambda kv: (kv[1]["priority"], -kv[1]["total"])):
                if p["priority"] <= worst and (p["last_seen"] or 0) >= cut and not self.muted(p) and not self.fresh(p):
                    return fp, {"score": 0, "reasons": {"stale" if p.get("verdict") else "unjudged"}, "since": time.time()}
        return None, None

    def judge_loop(self) -> None:
        while True:
            try:
                fp, item = self.next_item()
                if not fp:
                    self.llm.idle()
                    time.sleep(5)
                    continue
                if not self.llm.ready():
                    self.enqueue(fp, next(iter(item["reasons"])), item["score"],
                                 **{k: v for k, v in item.items() if k in ("alert_id", "floor", "rule_title")})
                    self.llm.idle()
                    time.sleep(30)
                    continue
                self.judge(fp, item)
            except Exception as e:  # noqa: BLE001
                self.stats["llm_error"] += 1
                self.stats["llm_last"] = f"{type(e).__name__}: {e}"[:300]
                log_error("triage judge")
                time.sleep(30)

    def around(self, p: dict, span: float = 120) -> list[str]:
        lo, hi = (p["last_seen"] or 0) - span, (p["last_seen"] or 0) + span
        with self.lock:
            c = Counter(fp for ts, fp in self.recent if lo <= ts <= hi and fp != p["fp"])
        out = []
        for fp, n in c.most_common(8):
            q = self.pats.get(fp)
            if q:
                out.append(f"  {n}× {q['ident']} ({PRIORITIES[q['priority']] if 0 <= q['priority'] < 8 else q['priority']}): {q['template'][:150]}")
        return out

    def prompt(self, p: dict, item: dict) -> str:
        now = time.time()
        minute = int(now // 60)
        with self.lock:
            d = list(self.mc.get(p["fp"], ()))
        n10 = sum(n for m, n in d if m > minute - 10)
        n60 = sum(n for m, n in d if m > minute - 60)
        prio = PRIORITIES[p["priority"]] if 0 <= p["priority"] < 8 else str(p["priority"])
        lines = [f"Source: {p['ident']}" + (f" (unit {p['unit']})" if p.get("unit") else "") + f", worst priority: {prio}",
                 f"Pattern: {p['template']}", "Samples:"]
        lines += [f"  {s[:300]}" for s in p["samples"][-4:]]
        lines.append(f"Counts: {n10} in the last 10 min, {n60} in the last hour, {p['total']} since first seen "
                     f"{ago(now - (p['first_seen'] or now))} ago (last {ago(now - (p['last_seen'] or now))} ago)")
        why = []
        for r in sorted(item["reasons"]):
            if r.startswith("rule:"):
                why.append(f"rule {r[5:]} fired ({item.get('floor')})" + (f": {item['rule_title']}" if item.get("rule_title") else ""))
            else:
                why.append({"new": "a pattern never seen before on this machine", "flood": "it is flooding the journal",
                            "burst": "it suddenly became much more frequent", "unjudged": "routine review",
                            "stale": "routine re-review"}.get(r, r))
        lines.append("Why you are asked: " + "; ".join(why))
        if p.get("verdict"):
            lines.append(f"Earlier verdict: {p['verdict']} — {p.get('title')}")
        near = self.around(p)
        if near:
            lines.append("Logged within 2 minutes of it (other patterns):")
            lines += near
        return "\n".join(lines)

    def judge(self, fp: str, item: dict) -> None:
        with self.lock:
            p = dict(self.pats[fp])
        reasons = ",".join(sorted(item["reasons"]))
        prompt = self.prompt(p, item)
        # the trace: this judgment (the pattern in, the verdict out) around the Ollama call; session = the pattern
        with self.tracer.span("triage.judge", "CHAIN", {
                "session.id": fp, "input.value": prompt, "input.mime_type": "text/plain", "triage.fp": fp,
                "triage.ident": p["ident"], "triage.template": p["template"], "triage.reasons": reasons,
                "triage.total": p["total"], "host.name": self.cfg["machine"]["name"]}) as span:
            v = self.llm.judge(prompt, span)
            span.set({"output.value": json.dumps({k: v.get(k) for k in ("verdict", "confidence", "category", "title",
                                                                          "explanation", "action")}, ensure_ascii=False),
                      "output.mime_type": "application/json", "triage.verdict": v["verdict"],
                      "triage.confidence": float(v["confidence"])})
        self.stats["llm_ok"] += 1
        self.stats["llm_seconds"] += v["seconds"]
        for kind, n in zip(("prompt", "completion"), v.get("tokens") or ()):
            self.stats["llm_tokens"][kind] += n or 0
        rec = {"verdict": v["verdict"], "confidence": v["confidence"], "category": v.get("category"),
               "title": v["title"], "explanation": v.get("explanation", ""), "action": v.get("action", ""),
               "verdict_at": time.time(), "verdict_model": v["model"], "verdict_total": p["total"], "verdict_reason": reasons,
               "verdict_trace": span.trace_hex if self.tracer.url else None}
        self.store.set_verdict(fp, rec)
        with self.lock:
            self.pats[fp].update(rec)
        self.notifier.event("verdict", fp=fp, ident=p["ident"], template=p["template"], seconds=v["seconds"], **rec)
        if self.ship:
            self.ship.doc("triage", {"event": {"kind": "verdict"}, "message": rec["title"],
                                     "triage": {"fp": fp, "ident": p["ident"], "template": p["template"],
                                                **{k: rec[k] for k in ("verdict", "confidence", "category", "explanation",
                                                                       "action", "verdict_model", "verdict_reason")}}})
        if item.get("alert_id"):
            self.store.update_alert(int(item["alert_id"]), {"verdict": {k: rec[k] for k in
                                                                         ("verdict", "confidence", "title", "explanation", "action")}})
        sev = FROM_VERDICT.get(v["verdict"])
        if not sev or v["confidence"] < self.t["llm"]["confidence"].get(v["verdict"], 0) or self.muted(p):
            return
        floor = item.get("floor")
        if floor and rank(sev) <= rank(floor):
            return   # the rule's alert already says as much (and now carries the verdict)
        last = self.store.last_alert(fp)
        if last and time.time() - last["ts"] < self.t["cooldown"] and rank(sev) <= rank(last["severity"]):
            return
        self.emit({"ts": time.time(), "severity": sev, "source": "llm", "rule": None, "category": rec["category"],
                   "fp": fp, "key": "", "title": f"{rec['title']} ({p['ident']})",
                   "detail": {"verdict": {k: rec[k] for k in ("verdict", "confidence", "title", "explanation", "action")},
                              "ident": p["ident"], "template": p["template"], "samples": p["samples"][-3:],
                              "total": p["total"], "reasons": reasons}})

    # ---- serving ---------------------------------------------------------------------------------------------------
    def status(self) -> dict:
        with self.lock:
            q = sorted(self.queue.items(), key=lambda kv: -kv[1]["score"])[:15]
            queue = [{"fp": fp, "ident": self.pats[fp]["ident"], "reasons": sorted(i["reasons"]), "score": i["score"]}
                     for fp, i in q if fp in self.pats]
            per_min = self.count_at("", int(time.time() // 60) - 1)
            n_pats = len(self.pats)
        out = {"started": self.started, "uptime": ago(time.time() - self.started), "reader": self.reader_state,
               "first_run": self.first_run, "patterns": n_pats, "new_patterns": self.stats["new"],
               "entries": dict(self.counts), "per_minute": per_min, "queue": queue, "queue_len": len(self.queue),
               "alerts": dict(self.stats["alerts"]),
               "llm": {"state": self.llm.state, "model": self.t["llm"]["model"], "ok": self.stats["llm_ok"],
                       "errors": self.stats["llm_error"], "last_error": self.stats["llm_last"],
                       "seconds": round(self.stats["llm_seconds"], 1), "started_ollama": self.llm.started_unit,
                       "tokens": dict(self.stats["llm_tokens"])},
               "notify": self.t["notify"], "rules": [r.name for r in self.engine.rules]}
        if self.ship:
            out["elk"] = {"url": self.ship.url, "sent": self.ship.sent, "dropped": self.ship.dropped,
                          "buffer": len(self.ship.q), "error": self.ship.error}
        if self.tracer.url:
            out["trace"] = {"url": self.tracer.url, "project": self.t["trace"]["project"], "sent": self.tracer.sent,
                            "dropped": self.tracer.dropped, "error": self.tracer.error}
        return out

    def metrics(self) -> str:
        s = self.status()
        p = f"{self.prefix}_triage"
        out = [f"# HELP {p}_entries_total Journal entries read since the daemon started, by priority",
               f"# TYPE {p}_entries_total counter"]
        out += [f'{p}_entries_total{{priority="{k}"}} {v}' for k, v in sorted(s["entries"].items())]
        out += [f"# TYPE {p}_patterns gauge", f"{p}_patterns {s['patterns']}",
                f"# TYPE {p}_new_patterns_total counter", f"{p}_new_patterns_total {s['new_patterns']}",
                f"# TYPE {p}_lines_per_minute gauge", f"{p}_lines_per_minute {s['per_minute']}",
                f"# TYPE {p}_queue gauge", f"{p}_queue {s['queue_len']}",
                f"# TYPE {p}_alerts_total counter"]
        out += [f'{p}_alerts_total{{severity="{k}"}} {v}' for k, v in sorted(s["alerts"].items())]
        out += [f"# TYPE {p}_llm_calls_total counter", f'{p}_llm_calls_total{{result="ok"}} {s["llm"]["ok"]}',
                f'{p}_llm_calls_total{{result="error"}} {s["llm"]["errors"]}',
                f"# TYPE {p}_llm_seconds_total counter", f"{p}_llm_seconds_total {s['llm']['seconds']}",
                f"# TYPE {p}_llm_ready gauge", f"{p}_llm_ready {1 if s['llm']['state'] == 'ready' else 0}",
                f"# TYPE {p}_llm_tokens_total counter"]
        out += [f'{p}_llm_tokens_total{{kind="{k}"}} {v}' for k, v in sorted(s["llm"]["tokens"].items())]
        if "trace" in s:
            out += [f"# TYPE {p}_trace_spans_total counter", f'{p}_trace_spans_total{{result="sent"}} {s["trace"]["sent"]}',
                    f'{p}_trace_spans_total{{result="dropped"}} {s["trace"]["dropped"]}']
        if "elk" in s:
            out += [f"# TYPE {p}_elk_sent_total counter", f"{p}_elk_sent_total {s['elk']['sent']}",
                    f"# TYPE {p}_elk_dropped_total counter", f"{p}_elk_dropped_total {s['elk']['dropped']}",
                    f"# TYPE {p}_elk_buffer gauge", f"{p}_elk_buffer {s['elk']['buffer']}"]
        return "\n".join(out) + "\n"


class Handler(BaseHTTPRequestHandler):
    triage: Triage

    def do_GET(self) -> None:  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        tr = self.triage
        try:
            if u.path == "/metrics":
                body, ctype = tr.metrics().encode(), "text/plain; version=0.0.4"
            elif u.path == "/api/status":
                body, ctype = json.dumps(tr.status(), default=list).encode(), "application/json"
            elif u.path == "/api/alerts":
                rows = tr.store.alerts(after=int(q.get("after", 0)), since=float(q.get("since", 0)),
                                       min_rank=max(0, rank(q.get("min", "info"))), limit=int(q.get("limit", 100)))
                body, ctype = json.dumps(rows, ensure_ascii=False).encode(), "application/json"
            elif u.path == "/api/patterns":
                rows = tr.store.window(time.time() - float(q.get("since", 3600)))[: int(q.get("limit", 50))]
                body, ctype = json.dumps(rows, ensure_ascii=False).encode(), "application/json"
            elif u.path == "/api/verdicts":
                rows = tr.store.verdicts(time.time() - float(q.get("since", 86400)), int(q.get("limit", 100)))
                body, ctype = json.dumps(rows, ensure_ascii=False).encode(), "application/json"
            else:
                self.send_error(404)
                return
        except Exception as e:  # noqa: BLE001
            log_error("triage http")
            self.send_error(500, str(e)[:200])
            return
        self.send_response(200)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 — loopback only: what the CLI asks of the running daemon
        u = urllib.parse.urlparse(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        tr = self.triage
        try:
            if u.path == "/api/judge":
                fp = tr.find(q.get("fp", ""))
                if fp:
                    tr.enqueue(fp, "asked", 9)
                out = {"ok": bool(fp), "message": f"{fp} queued first" if fp else f"no pattern {q.get('fp')!r}"}
            elif u.path == "/api/mute":
                fp = tr.find(q.get("fp", ""))
                days = float(q.get("days", 30))
                until = time.time() + days * 86400 if days > 0 else None
                if fp:
                    with tr.lock:
                        tr.pats[fp]["muted_until"] = until
                    tr.store.mute(fp, until, q.get("reason", ""))
                    tr.queue.pop(fp, None)
                    tr.notifier.event("mute", fp=fp, until=until, reason=q.get("reason", ""))
                out = {"ok": bool(fp), "message": (f"{fp} muted for {days:g} days" if until else f"{fp} unmuted")
                       if fp else f"no pattern {q.get('fp')!r}"}
            elif u.path == "/api/ack":
                n = tr.store.ack(None if q.get("id", "all") == "all" else int(q["id"]))
                out = {"ok": True, "message": f"{n} acknowledged"}
            elif u.path == "/api/test-alert":
                aid = tr.emit({"ts": time.time(), "severity": "high", "source": "test", "rule": "test", "category": "test",
                               "fp": "", "key": "", "title": "twindash triage test alert — nothing is wrong",
                               "detail": {"message": "sent by `twindash triage test-alert`"}})
                out = {"ok": True, "message": f"alert #{aid} sent"}
            else:
                self.send_error(404)
                return
        except (ValueError, KeyError) as e:
            self.send_error(400, str(e)[:200])
            return
        body = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def run(cfg: dict) -> int:
    tr = Triage(cfg)
    t = tr.t
    tr.notifier.event("daemon", message=f"started ({'first run, backfill ' + t['backfill'] if tr.first_run else 'resuming from cursor'}); "
                      f"{len(tr.engine.rules)} rules, model {t['llm']['model']}, ollama {t['llm']['ollama']}")
    for target in (tr.read, tr.tick, tr.judge_loop):
        threading.Thread(target=target, daemon=True).start()
    if tr.ship:
        tr.ship.start()
    Handler.triage = tr
    srv = ThreadingHTTPServer((t["listen"], int(t["port"])), Handler)
    print(f"twindash triage on http://{t['listen']}:{t['port']}/api/status — db {t['db']}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    tr.flush()
    return 0
