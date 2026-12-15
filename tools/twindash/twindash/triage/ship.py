"""Ships the journal and the verdicts to the fleet's ELK stack through a Logstash http input ([triage.elk].url),
in batches, as JSON arrays (the json codec makes one event per element). The bamr87 hub owns the receiving side
(tools/observability/logstash: the one normalization and redaction pipeline), so documents carry plain fields and a
`dataset` name and Logstash decides the rest.

ELK is a dev stack that is often down (it was, 2026-12-03 → 12-06, unnoticed): a failed post keeps the batch,
retries after a minute, and drops the oldest documents beyond `buffer`, counting what was dropped. Triage never
waits for it."""
from __future__ import annotations

import threading
import time
from collections import deque

from ..util import http


class Shipper(threading.Thread):
    def __init__(self, elk: dict, host: str) -> None:
        super().__init__(daemon=True)
        self.url, self.host = elk["url"], host
        self.batch, self.every = int(elk["batch"]), float(elk["every"])
        self.min_priority = int(elk["min_priority"])
        self.q: deque = deque(maxlen=int(elk["buffer"]))
        self.lock = threading.Lock()
        self.sent = self.dropped = self.failures = 0
        self.ok_at = 0.0
        self.error = ""

    def journal(self, ev: dict) -> None:
        if ev["prio"] > self.min_priority:
            return
        self.put({"@timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ev["ts"])) + f".{int(ev['ts'] * 1000) % 1000:03d}Z",
                  "dataset": "journal", "message": ev["msg"], "host": {"name": self.host},
                  "journal": {"priority": ev["prio"], "identifier": ev["ident"], "unit": ev["unit"],
                              "container": ev["container"] or None, "fingerprint": ev["fp"], "template": ev["template"]}})

    def doc(self, dataset: str, body: dict) -> None:
        self.put({"@timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "dataset": dataset,
                  "host": {"name": self.host}, **body})

    def put(self, d: dict) -> None:
        with self.lock:
            if len(self.q) == self.q.maxlen:
                self.dropped += 1
            self.q.append(d)

    def run(self) -> None:
        while True:
            time.sleep(self.every)
            while True:
                with self.lock:
                    batch = [self.q[i] for i in range(min(self.batch, len(self.q)))]
                if not batch:
                    break
                st, raw, _ = http(self.url, timeout=10, body=batch)   # type: ignore[arg-type]
                if st and st < 300:
                    with self.lock:
                        for _ in batch:
                            if self.q:
                                self.q.popleft()
                    self.sent += len(batch)
                    self.ok_at, self.error = time.time(), ""
                    continue
                self.failures += 1
                self.error = f"{self.url}: {st or 'not answering'} {raw[:120].decode(errors='replace')}".strip()
                time.sleep(60)
                break
