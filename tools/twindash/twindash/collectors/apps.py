"""Applications: each container that matches a [[apps]] entry of the machine file gets that kind's probe, every
slow tick, against the service's own status endpoint on 127.0.0.1 — postgres (psql in the container), redis
(RESP), elasticsearch, kibana, logstash, prometheus, grafana, qdrant, phoenix, langgraph, ollama (/api/ps + its
request log), or a plain http check.

Matching: the first entry whose given globs (container, service = the compose service, image) all match.
Target: the entry's url, else 127.0.0.1 at the host port the container publishes for `port` (the kind's usual
container port by default), else `port` itself (host-network containers).
Metric keys are "<name>_<metric>", name defaulting to the kind: postgres_xact_commit_total, console_http_status."""
from __future__ import annotations

import fnmatch
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from ..config import APP_KINDS
from ..util import CRIT, OK, WARN, Counter, http, human, jget, mem, prom_sum, rate, run
from .containers import Ctr, Inventory


class App:
    """A probe's verdict: text for the feeds plus the raw numbers for the exporter (keys ending in _total are counters)."""
    __slots__ = ("short", "long", "level", "metrics", "up")

    def __init__(self, short: str, long: str = "", level: int = OK, metrics: dict | None = None, up: bool = True) -> None:
        self.short, self.long, self.level, self.up = short, long or short, level, up
        self.metrics = {k: float(v) for k, v in (metrics or {}).items() if v is not None}


class Ollama:
    """Request-log parser (fed by the log tailers): request rate, failures, latency, last request, tokens/s."""
    GIN = re.compile(rb'\[GIN\] \S+ - \S+ \| (\d{3}) \| +([\d.]+)(\xc2\xb5s|ms|s|m) \| +\S+ \| (\w+) +"([^"?]+)')
    TIMING = re.compile(rb'(prompt eval|eval) time\s*=\s*([\d.]+) ms /\s*(\d+) (?:tokens|runs).*?([\d.]+) tokens per second')
    NOISE = {"/api/ps", "/api/tags", "/api/version", "/"}
    UNIT = {b"\xc2\xb5s": 1e-6, b"ms": 1e-3, b"s": 1.0, b"m": 60.0}

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.req = self.err = 0
        self.secs = 0.0
        self.last = ""
        self.gen_tps: float | None = None
        self.prompt_tps: float | None = None
        self.gen_at = 0.0

    def line(self, msg: bytes) -> None:
        m = self.GIN.search(msg)
        if m:
            path = m.group(5).decode(errors="replace")
            if path in self.NOISE:
                return
            dur = float(m.group(2)) * self.UNIT[m.group(3)]
            with self.lock:
                self.req += 1
                self.err += int(m.group(1)) >= 400
                self.secs += dur
                self.last = f"{m.group(4).decode()} {path} {m.group(1).decode()} {dur:.1f}s"
            return
        m = self.TIMING.search(msg)
        if m:
            with self.lock:
                if m.group(1) == b"eval":
                    self.gen_tps, self.gen_at = float(m.group(4)), time.monotonic()
                else:
                    self.prompt_tps = float(m.group(4))


def metric_name(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", s)


class Probes:
    def __init__(self, inv: Inventory, cfg: dict) -> None:
        self.inv = inv
        self.entries: list[dict] = cfg.get("apps") or []
        self.runtime = inv.runtime
        self.ctr = Counter()
        self.hooks: dict[str, object] = {}         # container id → log-line hook (the tailers call it)
        self.ollamas: dict[str, Ollama] = {}
        self.matched: dict[str, dict] = {}          # container id → its [[apps]] entry
        self.apps: dict[str, App] = {}
        self.pool = ThreadPoolExecutor(max_workers=8)

    def match(self, c: Ctr) -> dict | None:
        for e in self.entries:
            globs = [(e.get(k), v) for k, v in (("container", c.name), ("service", c.service), ("image", c.image))]
            given = [(g, v) for g, v in globs if g]
            if given and all(fnmatch.fnmatchcase(v, g) for g, v in given):
                return e
        return None

    def attach(self) -> None:
        """Match the inventory against the entries; called after every inventory refresh, before the probes."""
        ctrs = list(self.inv.ctrs.values())
        matched = {}
        for c in ctrs:
            e = self.match(c)
            if e:
                matched[c.id] = e
                if e["kind"] == "ollama" and c.id not in self.ollamas:
                    self.ollamas[c.id] = Ollama()
                    self.hooks[c.id] = self.ollamas[c.id].line
        self.matched = matched
        for cid in [k for k in self.hooks if k not in matched]:
            del self.hooks[cid]
            self.ollamas.pop(cid, None)
        for cid in [k for k in self.apps if k not in matched]:
            del self.apps[cid]

    def refresh(self) -> None:
        self.attach()
        jobs = {}
        for c in list(self.inv.ctrs.values()):
            e = self.matched.get(c.id)
            if e and c.state == "running":
                jobs[c.id] = self.pool.submit(self.safe, getattr(self, "p_" + e["kind"]), c, e)
        for cid, fut in jobs.items():
            try:
                res = fut.result(timeout=6)
            except Exception:  # noqa: BLE001 — a hung probe must not take the others down
                res = App("probe timed out", level=WARN)
            if res is not None:
                self.apps[cid] = res

    @staticmethod
    def safe(fn, c: Ctr, e: dict) -> App | None:
        try:
            return fn(c, e)
        except Exception as ex:  # noqa: BLE001
            return App(f"probe error: {type(ex).__name__}", f"probe error: {ex}"[:120], WARN)

    # -- where a probe goes ------------------------------------------------------------------------------
    @staticmethod
    def target(c: Ctr, e: dict) -> tuple[str, int]:
        """(base url, port) for this container."""
        if e.get("url"):
            u = urlparse(e["url"])
            return e["url"].rstrip("/"), u.port or (443 if u.scheme == "https" else 80)
        want = int(e.get("port") or APP_KINDS[e["kind"]]["port"])
        port = c.ports.get(want, want)
        return f"http://127.0.0.1:{port}", port

    def k(self, c: Ctr, key: str) -> str:
        return f"{c.id[:12]}.{key}"   # counter keys per container: two redis containers, two prometheuses

    # -- one probe per kind: App(short for narrow panes, long for wide ones, level, metrics) ----------------
    def p_postgres(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        user = e.get("user") or self.inv.env.get(c.id, {}).get("POSTGRES_USER", "postgres")
        sql = ("select sum(xact_commit), sum(xact_rollback), sum(blks_hit), sum(blks_read), "
               "sum(tup_inserted+tup_updated+tup_deleted), "
               "(select count(*) from pg_stat_activity where backend_type='client backend'), "
               "(select count(*) from pg_stat_activity where backend_type='client backend' and state='active'), "
               "(select count(*) from pg_database where not datistemplate), "
               "(select sum(pg_database_size(oid)) from pg_database) from pg_stat_database")
        out = run([self.runtime, "exec", c.name, "psql", "-U", user, "-d", "postgres", "-tAXq", "-F", "|", "-c", sql], 6)
        f = out.strip().split("|")
        if len(f) != 9:
            return App("psql failed", f"psql -U {user} failed: {out.strip()[:80] or 'no output'}", WARN, up=False)
        v = [float(x) if x else 0.0 for x in f]
        r = lambda key, val: self.ctr.rate(self.k(c, key), val)  # noqa: E731
        tps, rb = r("commit", v[0]), r("rollback", v[1])
        hit_r, read_r = r("hit", v[2]), r("read", v[3])
        writes = r("tup", v[4])
        cache = (f"{100 * hit_r / (hit_r + read_r):.1f}%"
                 if hit_r is not None and read_r is not None and hit_r + read_r > 0 else "—")
        conns, active, dbs, size = int(v[5]), int(v[6]), int(v[7]), v[8]
        return App(f"tps {human(tps)} · {conns} conn",
                   f"tps {human(tps)}" + (f" (rb {human(rb)}/s)" if rb else "") + f" · {conns} conn, {active} active"
                   f" · writes {human(writes)}/s · cache {cache} · {dbs} dbs {mem(size)}",
                   WARN if conns >= 80 else OK,
                   {f"{n}_xact_commit_total": v[0], f"{n}_xact_rollback_total": v[1],
                    f"{n}_blocks_hit_total": v[2], f"{n}_blocks_read_total": v[3],
                    f"{n}_tuples_written_total": v[4], f"{n}_connections": conns,
                    f"{n}_connections_active": active, f"{n}_databases": dbs, f"{n}_size_bytes": size})

    def p_redis(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        _, port = self.target(c, e)
        host = urlparse(e["url"]).hostname if e.get("url") else "127.0.0.1"
        try:
            s = socket.create_connection((host, port), timeout=2)
        except OSError:
            return App(f"not answering :{port}", level=CRIT, up=False)
        with s:
            s.sendall(b"INFO stats\r\nINFO clients\r\nINFO memory\r\nINFO keyspace\r\n")
            f = s.makefile("rb")
            info: dict[str, str] = {}
            for _ in range(4):
                head = f.readline()
                if not head.startswith(b"$"):
                    return App("redis: " + head.decode(errors="replace").strip()[:40], level=WARN)
                body = f.read(int(head[1:]) + 2)
                for ln in body.decode(errors="replace").splitlines():
                    if ":" in ln and not ln.startswith("#"):
                        key, _, val = ln.partition(":")
                        info[key] = val
        ops = float(info.get("instantaneous_ops_per_sec", 0))
        clients = info.get("connected_clients", "?")
        used = float(info.get("used_memory", 0))
        keys = sum(int(m.group(1)) for v in info.values() if (m := re.match(r"keys=(\d+)", v)))
        hits, misses = float(info.get("keyspace_hits", 0)), float(info.get("keyspace_misses", 0))
        hit = f"{100 * hits / (hits + misses):.0f}%" if hits + misses else "—"
        net_in = self.ctr.rate(self.k(c, "in"), float(info.get("total_net_input_bytes", 0)))
        return App(f"{ops:g} ops/s · {clients} cli",
                   f"{ops:g} ops/s · {clients} clients · {keys} keys · {mem(used)} used · hit {hit} · in {rate(net_in)}",
                   OK, {f"{n}_ops_per_second": ops, f"{n}_clients": float(clients) if clients.isdigit() else None,
                        f"{n}_keys": keys, f"{n}_memory_bytes": used,
                        f"{n}_commands_total": info.get("total_commands_processed"),
                        f"{n}_keyspace_hits_total": hits, f"{n}_keyspace_misses_total": misses,
                        f"{n}_net_input_bytes_total": info.get("total_net_input_bytes")})

    def p_elasticsearch(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        h = jget(f"{base}/_cluster/health")
        if not h:
            return App(f"not answering :{port}", level=CRIT, up=False)
        st = jget(f"{base}/_nodes/stats/indices,jvm?filter_path=nodes.*.indices.docs.count,"
                  "nodes.*.indices.indexing.index_total,nodes.*.indices.search.query_total,"
                  "nodes.*.jvm.mem.heap_used_percent,nodes.*.indices.store.size_in_bytes") or {}
        node = next(iter((st.get("nodes") or {}).values()), {})
        idx = node.get("indices", {})
        heap = node.get("jvm", {}).get("mem", {}).get("heap_used_percent")
        ir = self.ctr.rate(self.k(c, "index"), idx.get("indexing", {}).get("index_total"))
        qr = self.ctr.rate(self.k(c, "query"), idx.get("search", {}).get("query_total"))
        status = h.get("status", "?")
        lv = {"green": OK, "yellow": WARN}.get(status, CRIT)
        if heap is not None and heap >= 90:
            lv = max(lv, WARN)
        return App(f"{status} · idx {human(ir)}/s",
                   f"{status} · {h.get('active_shards')} shards · {human(idx.get('docs', {}).get('count'))} docs "
                   f"{mem(idx.get('store', {}).get('size_in_bytes'))} · idx {human(ir)}/s · q {human(qr)}/s"
                   + (f" · heap {heap}%" if heap is not None else ""), lv,
                   {f"{n}_status": lv, f"{n}_active_shards": h.get("active_shards"),
                    f"{n}_docs": idx.get("docs", {}).get("count"),
                    f"{n}_store_bytes": idx.get("store", {}).get("size_in_bytes"),
                    f"{n}_index_total": idx.get("indexing", {}).get("index_total"),
                    f"{n}_query_total": idx.get("search", {}).get("query_total"),
                    f"{n}_heap_percent": heap})

    def p_kibana(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        st = jget(f"{base}/api/status")
        if not st:
            return App(f"not answering :{port}", level=CRIT, up=False)
        lvl = st.get("status", {}).get("overall", {}).get("level", "?")
        s = jget(f"{base}/api/stats?extended=true") or {}
        req = s.get("requests", {}).get("total", 0) / 5.0          # Kibana's ops interval is 5 s
        avg = s.get("response_times", {}).get("avg_ms", 0)
        heap = s.get("process", {}).get("memory", {}).get("heap", {}).get("used_bytes")
        util_ = s.get("process", {}).get("event_loop_utilization", {}).get("utilization")
        lv = OK if lvl == "available" else WARN if lvl == "degraded" else CRIT
        return App(f"{lvl} · {human(req)} req/s",
                   f"{lvl} · {human(req)} req/s · avg {avg:.0f} ms · heap {mem(heap)}"
                   + (f" · loop {100 * util_:.1f}%" if util_ is not None else ""), lv,
                   {f"{n}_status": lv, f"{n}_requests_per_second": req, f"{n}_response_avg_ms": avg,
                    f"{n}_heap_bytes": heap, f"{n}_event_loop_utilization": util_})

    def p_logstash(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        s = jget(f"{base}/_node/stats/events,jvm")
        if not s:
            return App(f"not answering :{port}", level=CRIT, up=False)
        ev = s.get("events", {})
        i, o = self.ctr.rate(self.k(c, "in"), ev.get("in")), self.ctr.rate(self.k(c, "out"), ev.get("out"))
        status = s.get("status", "?")
        lv = {"green": OK, "yellow": WARN}.get(status, CRIT)
        jvm = s.get("jvm", {})
        heap = jvm.get("mem", {}).get("heap_used_percent")
        gc = jvm.get("gc", {}).get("collectors", {})
        old_n, old_ms = gc.get("old", {}).get("collection_count"), gc.get("old", {}).get("collection_time_in_millis")
        young_n, young_ms = gc.get("young", {}).get("collection_count"), gc.get("young", {}).get("collection_time_in_millis")
        old_rate = self.ctr.rate(self.k(c, "gc.old"), old_n)
        gc_pct = self.ctr.rate(self.k(c, "gc.ms"), (old_ms or 0) + (young_ms or 0))   # ms of GC per s = ‰ of wall time
        gc_s = ""
        if gc_pct is not None:
            gc_s = f" · gc {gc_pct / 10:.0f}% of time, old {human(old_rate)}/s"
            if gc_pct >= 100 or (heap or 0) >= 90:
                lv = max(lv, WARN)
        return App(f"{status} · {human(o)} ev/s" + (f" · gc {gc_pct / 10:.0f}%" if gc_pct else ""),
                   f"{status} · in {human(i)}/s out {human(o)}/s · {human(ev.get('out'))} events total · "
                   f"{s.get('pipeline', {}).get('workers', '?')} workers"
                   + (f" · heap {heap}%" if heap is not None else "") + gc_s, lv,
                   {f"{n}_status": lv, f"{n}_events_in_total": ev.get("in"),
                    f"{n}_events_out_total": ev.get("out"), f"{n}_events_filtered_total": ev.get("filtered"),
                    f"{n}_heap_percent": heap, f"{n}_heap_used_bytes": jvm.get("mem", {}).get("heap_used_in_bytes"),
                    f"{n}_heap_max_bytes": jvm.get("mem", {}).get("heap_max_in_bytes"),
                    f"{n}_gc_old_total": old_n, f"{n}_gc_old_seconds_total": None if old_ms is None else old_ms / 1000,
                    f"{n}_gc_young_total": young_n,
                    f"{n}_gc_young_seconds_total": None if young_ms is None else young_ms / 1000})

    def p_prometheus(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        t = jget(f"{base}/api/v1/targets")
        if not t:
            return App(f"not answering :{port}", level=CRIT, up=False)
        targets = t.get("data", {}).get("activeTargets", [])
        up = sum(1 for x in targets if x.get("health") == "up")
        st, raw, _ = http(f"{base}/metrics")
        text = raw.decode(errors="replace") if st == 200 else ""
        appended = prom_sum(text, "prometheus_tsdb_head_samples_appended_total")
        http_req = prom_sum(text, "prometheus_http_requests_total", skip='handler="/metrics"')
        smp = self.ctr.rate(self.k(c, "samples"), appended)
        q = self.ctr.rate(self.k(c, "q"), http_req)
        series = prom_sum(text, "prometheus_tsdb_head_series")
        down = [x.get("labels", {}).get("job", "?") for x in targets if x.get("health") != "up"]
        return App(f"{up}/{len(targets)} up · {human(smp)} smp/s",
                   f"{up}/{len(targets)} targets up" + (f" (down: {', '.join(down)})" if down else "") +
                   f" · {human(series)} series · {human(smp)} samples/s · {human(q)} http/s", WARN if down else OK,
                   {f"{n}_targets_up": up, f"{n}_targets": len(targets), f"{n}_head_series": series,
                    f"{n}_samples_appended_total": appended, f"{n}_http_requests_total": http_req})

    def p_grafana(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        h = jget(f"{base}/api/health")
        if not h:
            return App(f"not answering :{port}", level=CRIT, up=False)
        st, raw, _ = http(f"{base}/metrics")
        text = raw.decode(errors="replace") if st == 200 else ""
        reqs = prom_sum(text, "grafana_http_request_duration_seconds_count", skip='handler="/api/health"')
        dsq = prom_sum(text, "grafana_datasource_request_total")
        req = self.ctr.rate(self.k(c, "req"), reqs)
        ds = self.ctr.rate(self.k(c, "ds"), dsq)
        e5 = prom_sum(text, 'grafana_api_response_status_total{code="500"}') or 0
        alerts = prom_sum(text, "grafana_alerting_active_alerts") or 0
        db = h.get("database", "?")
        lv = OK if db == "ok" else CRIT
        return App(f"{db} · {human(req)} req/s",
                   f"db {db} v{h.get('version', '?')} · {human(req)} req/s · ds queries {human(ds)}/s"
                   f" · {alerts:g} alerts firing · api 5xx {e5:g}", WARN if alerts else lv,
                   {f"{n}_status": lv, f"{n}_alerts_firing": alerts, f"{n}_api_5xx_total": e5,
                    f"{n}_http_requests_total": reqs, f"{n}_datasource_requests_total": dsq})

    def p_qdrant(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        st, raw, _ = http(f"{base}/metrics")
        if st != 200:
            return App(f"not answering :{port}", level=CRIT, up=False)
        text = raw.decode(errors="replace")
        coll, vec = prom_sum(text, "collections_total") or 0, prom_sum(text, "collections_vector_total")
        rest_t = prom_sum(text, "rest_responses_total")
        grpc_t = prom_sum(text, "grpc_responses_total") or 0   # no series until a gRPC call
        rest = self.ctr.rate(self.k(c, "rest"), rest_t)
        grpc = self.ctr.rate(self.k(c, "grpc"), grpc_t)
        return App(f"{coll:g} coll · {human(vec)} vec",
                   f"{coll:g} collections · {human(vec)} vectors · rest {human(rest)}/s · grpc {human(grpc)}/s",
                   OK, {f"{n}_collections": coll, f"{n}_vectors": vec,
                        f"{n}_rest_responses_total": rest_t, f"{n}_grpc_responses_total": grpc_t})

    def p_phoenix(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        st, _, dt = http(f"{base}/healthz")
        if st != 200:
            return App(f"not answering :{port}", level=CRIT, up=False)
        g = jget(f"{base}/graphql", 3, {"query": "{ projects { edges { node { name traceCount } } } }"}) or {}
        nodes = [x["node"] for x in (g.get("data") or {}).get("projects", {}).get("edges", [])]
        total = sum(x.get("traceCount", 0) for x in nodes)
        tr = self.ctr.rate(self.k(c, "traces"), total)
        top = max(nodes, key=lambda x: x.get("traceCount", 0), default=None)
        return App(f"{human(total)} traces · +{human(tr)}/s",
                   f"ok {dt * 1000:.0f} ms · {human(total)} traces in {len(nodes)} projects · +{human(tr)}/s"
                   + (f" · top {top['name']} ({top['traceCount']})" if top else ""),
                   OK, {f"{n}_traces": total, f"{n}_projects": len(nodes), f"{n}_health_seconds": dt})

    def p_langgraph(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        st, _, dt = http(f"{base}/ok")
        if st != 200:
            return App(f"not answering :{port}", level=CRIT, up=False)
        info = jget(f"{base}/info") or {}
        threads = jget(f"{base}/threads/search", 3, {"limit": 1000}) or []
        assistants = jget(f"{base}/assistants/search", 3, {"limit": 100}) or []
        th = f"{len(threads)}{'+' if len(threads) >= 1000 else ''}"
        return App(f"ok · {len(assistants)} asst · {th} thr",
                   f"ok {dt * 1000:.0f} ms · v{info.get('version', '?')} · {len(assistants)} assistants"
                   + (f" ({', '.join(a.get('name', '?') for a in assistants[:4])})" if assistants else "")
                   + f" · {th} threads",
                   OK, {f"{n}_threads": len(threads), f"{n}_assistants": len(assistants), f"{n}_health_seconds": dt})

    def p_http(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        st, _, dt = http(base + e.get("path", "/"))
        if not st:
            if e.get("idle"):
                return App(f":{port} idle", e["idle"], OK, {f"{n}_http_status": 0}, up=False)
            return App(f"not answering :{port}", level=CRIT, metrics={f"{n}_http_status": 0}, up=False)
        lv = OK if st < 500 else (WARN if e.get("idle") else CRIT)
        return App(f"http {st} {dt * 1000:.0f} ms", level=lv,
                   metrics={f"{n}_http_status": st, f"{n}_health_seconds": dt})

    def p_ollama(self, c: Ctr, e: dict) -> App:
        n = metric_name(e["name"])
        base, port = self.target(c, e)
        ps = jget(f"{base}/api/ps")
        if ps is None:
            return App(f"not answering :{port}", level=CRIT, up=False)
        models = ps.get("models", [])
        loaded = ", ".join(f"{m['name']} ({mem(m.get('size_vram') or 0)} vram)" for m in models)
        tags = jget(f"{base}/api/tags") or {}
        o = self.ollamas.get(c.id) or Ollama()
        with o.lock:
            req = self.ctr.rate(self.k(c, "req"), o.req)
            total, err, secs = o.req, o.err, o.secs
            avg = o.secs / o.req if o.req else None
            last, gen, prompt, gen_at = o.last, o.gen_tps, o.prompt_tps, o.gen_at
        recent = gen is not None and time.monotonic() - gen_at < 300
        short = ((f"{len(models)} loaded" if models else "idle") + f" · {human(req)} req/s"
                 + (f" · {gen:.0f} tok/s" if recent else ""))
        long = ((loaded or "no model loaded") + f" · {len(tags.get('models', []))} pulled · {human(req)} req/s"
                + (f" (avg {avg:.1f}s, {err} failed)" if avg is not None else "")
                + ((f" · gen {gen:.0f} tok/s" + (f", prompt {prompt:.0f} tok/s" if prompt else "")) if recent else "")
                + (f" · last {last}" if last else ""))
        return App(short, long, OK,
                   {f"{n}_models_loaded": len(models), f"{n}_vram_bytes": sum(m.get("size_vram") or 0 for m in models),
                    f"{n}_models_pulled": len(tags.get("models", [])), f"{n}_requests_total": total,
                    f"{n}_requests_failed_total": err, f"{n}_request_seconds_total": secs,
                    f"{n}_generate_tokens_per_second": gen if recent else 0,
                    f"{n}_prompt_tokens_per_second": prompt if recent and prompt else 0})
