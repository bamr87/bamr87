"""The triage database (SQLite, WAL so the CLI reads while the daemon writes): patterns with their verdicts and
mutes, per-minute counts, alerts, keys seen before (ssh login sources) and the daemon's state (journal cursor)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS patterns (
  fp TEXT PRIMARY KEY, ident TEXT, unit TEXT, template TEXT, priority INTEGER,
  first_seen REAL, last_seen REAL, total INTEGER, samples TEXT,
  verdict TEXT, confidence REAL, category TEXT, title TEXT, explanation TEXT, action TEXT,
  verdict_at REAL, verdict_model TEXT, verdict_total INTEGER, verdict_reason TEXT,
  muted_until REAL, mute_reason TEXT, verdict_trace TEXT);
CREATE TABLE IF NOT EXISTS minutes (fp TEXT, minute INTEGER, n INTEGER, PRIMARY KEY (fp, minute)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS minutes_by_minute ON minutes (minute);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY, ts REAL, severity TEXT, source TEXT, rule TEXT, category TEXT, fp TEXT, key TEXT,
  title TEXT, detail TEXT, acked INTEGER DEFAULT 0, digested INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS alerts_by_fp ON alerts (fp, ts);
CREATE TABLE IF NOT EXISTS seen (kind TEXT, value TEXT, first_seen REAL, PRIMARY KEY (kind, value)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT);
"""
VERDICT = ("verdict", "confidence", "category", "title", "explanation", "action", "verdict_at", "verdict_model",
           "verdict_total", "verdict_reason", "verdict_trace")
ADDED = {"patterns": {"verdict_trace": "TEXT"}}   # columns newer than a database: added on open


class Store:
    def __init__(self, path: str, readonly: bool = False) -> None:
        p = Path(path)
        if readonly:
            if not p.exists():
                raise SystemExit(f"no triage database at {p} — is the daemon installed? (twindash triage install)")
            self.db = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10, check_same_thread=False)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(p, timeout=30, check_same_thread=False)
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            for table, cols in ADDED.items():
                have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
                for col, kind in cols.items():
                    if col not in have:
                        self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()

    # ---- state ------------------------------------------------------------------------------------------------
    def get(self, k: str, default: str = "") -> str:
        with self.lock:
            r = self.db.execute("SELECT v FROM state WHERE k = ?", (k,)).fetchone()
        return r[0] if r else default

    def put(self, k: str, v: str) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO state (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", (k, v))

    def seen(self, kind: str, value: str) -> bool:
        """Was this value seen before? Records it either way."""
        with self.lock, self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO seen (kind, value, first_seen) VALUES (?, ?, ?)",
                                  (kind, value, time.time()))
        return cur.rowcount == 0

    # ---- patterns ---------------------------------------------------------------------------------------------
    def patterns(self) -> dict[str, dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM patterns").fetchall()
        out = {}
        for r in rows:
            d = dict(r)
            d["samples"] = json.loads(d["samples"] or "[]")
            out[d["fp"]] = d
        return out

    def pattern(self, fp: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM patterns WHERE fp = ? OR fp LIKE ?", (fp, fp + "%")).fetchone()
        if not r:
            return None
        d = dict(r)
        d["samples"] = json.loads(d["samples"] or "[]")
        return d

    def flush(self, pats: list[dict], minutes: dict[tuple[str, int], int]) -> None:
        with self.lock, self.db:
            self.db.executemany(
                "INSERT INTO patterns (fp, ident, unit, template, priority, first_seen, last_seen, total, samples) "
                "VALUES (:fp, :ident, :unit, :template, :priority, :first_seen, :last_seen, :total, :samples_json) "
                "ON CONFLICT (fp) DO UPDATE SET unit = excluded.unit, priority = min(priority, excluded.priority), "
                "last_seen = excluded.last_seen, total = excluded.total, samples = excluded.samples",
                [{**p, "samples_json": json.dumps(p["samples"], ensure_ascii=False)} for p in pats])
            self.db.executemany(
                "INSERT INTO minutes (fp, minute, n) VALUES (?, ?, ?) ON CONFLICT (fp, minute) DO UPDATE SET n = n + excluded.n",
                [(fp, m, n) for (fp, m), n in minutes.items()])

    def set_verdict(self, fp: str, v: dict) -> None:
        with self.lock, self.db:
            self.db.execute(f"UPDATE patterns SET {', '.join(f'{k} = :{k}' for k in VERDICT)} WHERE fp = :fp",
                            {**{k: v.get(k) for k in VERDICT}, "fp": fp})

    def mute(self, fp: str, until: float | None, reason: str = "") -> int:
        with self.lock, self.db:
            return self.db.execute("UPDATE patterns SET muted_until = ?, mute_reason = ? WHERE fp = ? OR fp LIKE ?",
                                   (until, reason or None, fp, fp + "%")).rowcount

    def rate(self, fp: str, minutes: int = 60) -> list[int]:
        """Per-minute counts, oldest first, ending with the current minute."""
        now = int(time.time() // 60)
        with self.lock:
            rows = dict(self.db.execute("SELECT minute, n FROM minutes WHERE fp = ? AND minute > ?",
                                        (fp, now - minutes)).fetchall())
        return [rows.get(m, 0) for m in range(now - minutes + 1, now + 1)]

    def window(self, since: float) -> list[dict]:
        """Patterns with their counts since a time, busiest first."""
        with self.lock:
            rows = self.db.execute(
                "SELECT p.*, sum(m.n) AS n FROM minutes m JOIN patterns p USING (fp) WHERE m.minute >= ? "
                "GROUP BY m.fp ORDER BY n DESC", (int(since // 60),)).fetchall()
        return [dict(r) for r in rows]

    def verdicts(self, since: float, limit: int = 100) -> list[dict]:
        """Patterns judged since a time, newest verdict first."""
        with self.lock:
            rows = self.db.execute("SELECT * FROM patterns WHERE verdict_at >= ? ORDER BY verdict_at DESC LIMIT ?",
                                   (since, limit)).fetchall()
        return [dict(r) for r in rows]

    # ---- alerts -----------------------------------------------------------------------------------------------
    def add_alert(self, a: dict) -> int:
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO alerts (ts, severity, source, rule, category, fp, key, title, detail) "
                "VALUES (:ts, :severity, :source, :rule, :category, :fp, :key, :title, :detail)",
                {**{k: a.get(k) for k in ("ts", "severity", "source", "rule", "category", "fp", "key", "title")},
                 "detail": json.dumps(a.get("detail") or {}, ensure_ascii=False)})
        return int(cur.lastrowid or 0)

    def update_alert(self, aid: int, detail: dict) -> None:
        with self.lock, self.db:
            r = self.db.execute("SELECT detail FROM alerts WHERE id = ?", (aid,)).fetchone()
            if r:
                d = {**json.loads(r[0] or "{}"), **detail}
                self.db.execute("UPDATE alerts SET detail = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), aid))

    def alerts(self, after: int = 0, since: float = 0, min_rank: int = 0, limit: int = 200) -> list[dict]:
        from . import SEVERITIES
        sevs = SEVERITIES[min_rank:] + ["digest"]
        with self.lock:
            rows = self.db.execute(
                f"SELECT * FROM alerts WHERE id > ? AND ts >= ? AND severity IN ({','.join('?' * len(sevs))}) "
                "ORDER BY id DESC LIMIT ?", (after, since, *sevs, limit)).fetchall()
        out = []
        for r in reversed(rows):
            d = dict(r)
            d["detail"] = json.loads(d["detail"] or "{}")
            out.append(d)
        return out

    def last_alert(self, fp: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM alerts WHERE fp = ? ORDER BY ts DESC LIMIT 1", (fp,)).fetchone()
        return dict(r) if r else None

    def undigested(self, severity: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM alerts WHERE severity = ? AND digested = 0 ORDER BY id",
                                   (severity,)).fetchall()
        return [dict(r) for r in rows]

    def mark_digested(self, ids: list[int]) -> None:
        with self.lock, self.db:
            self.db.executemany("UPDATE alerts SET digested = 1 WHERE id = ?", [(i,) for i in ids])

    def ack(self, aid: int | None) -> int:
        with self.lock, self.db:
            if aid is None:
                return self.db.execute("UPDATE alerts SET acked = 1 WHERE acked = 0").rowcount
            return self.db.execute("UPDATE alerts SET acked = 1 WHERE id = ?", (aid,)).rowcount

    def prune(self, keep_days: int) -> None:
        now = time.time()
        with self.lock, self.db:
            self.db.execute("DELETE FROM minutes WHERE minute < ?", (int((now - keep_days * 86400) // 60),))
            self.db.execute("DELETE FROM patterns WHERE last_seen < ?", (now - 90 * 86400,))
            # one-off chatter (a test container's output, a single info line): not worth keeping past 3 days
            self.db.execute("DELETE FROM patterns WHERE priority >= 5 AND total <= 2 AND verdict IS NULL "
                            "AND last_seen < ?", (now - 3 * 86400,))
            self.db.execute("DELETE FROM alerts WHERE ts < ?", (now - 365 * 86400,))
