"""twindash triage — on the machine (the deployed machine.toml, or --config PATH):

  triage top [--since 1h] [--priority warning] [--limit 25] [--json]
                                   the journal grouped into patterns, busiest first, with their verdicts
                                   (reads journalctl directly: works without the daemon)
  triage status [--json]           the daemon: reader, queue, LLM state, alert counts
  triage alerts [--after ID] [--since 24h] [--min warn] [--limit 50] [--json]
  triage patterns [--since 1h] [--verdict V] [--limit 30] [--json]   patterns the daemon counted, with verdicts
  triage show FP                   one pattern: samples, rate over the last hour, verdict, alerts
  triage judge FP                  ask for a verdict now (queued first)
  triage mute FP [--days 30] [REASON...] · unmute FP      no verdicts or alerts (except critical) for it
  triage ack [ID|all]
  triage selftest [--llm]          synthetic entries through the rules (and one through the LLM); writes nothing
  triage test-alert                a harmless alert end to end (desktop, events.jsonl, the workstation's poller)
  triage poll [--after ID]         JSON for the workstation's poller: daemon alive + alerts at [triage].notify and worse
  triage install | uninstall       the systemd user unit (twindash-triage.service)
  triage run                       the daemon itself (what the unit runs)"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.parse
from collections import Counter
from pathlib import Path

from ..config import expand
from ..util import http, jget, paint, short, spark, term_size
from . import rank, settings
from .patterns import FIELDS, parse

UNIT = "twindash-triage.service"
PRIORITIES = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]
SEV_COLOR = {"critical": "1;31", "high": "31", "warn": "33", "info": "37", "digest": "36"}
VERDICT_COLOR = {"critical": "1;31", "suspicious": "1;35", "degraded": "33", "benign": "32", "noise": "2"}


def opt(argv: list[str], name: str, default: str = "") -> str:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


def seconds(spec: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([smhdw]?)", spec.strip())
    if not m:
        raise SystemExit(f"not a duration: {spec!r} (e.g. 30m, 6h, 2d)")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[m.group(2)]


def since_arg(spec: str) -> str:
    """'1h' → '-3600s' for journalctl; anything else (today, a date) passes through."""
    return f"-{int(seconds(spec))}s" if re.fullmatch(r"\d+(?:\.\d+)?\s*[smhdw]?", spec.strip()) else spec


def api(t: dict, path: str, method: str = "GET", params: dict | None = None):
    url = f"http://{t['listen']}:{t['port']}{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    if method == "POST":
        st, raw, _ = http(url, timeout=10, body={})
        return json.loads(raw) if st == 200 else None
    return jget(url, timeout=5)


def store(t: dict):
    from .store import Store
    return Store(t["db"], readonly=True)


def when(ts: float | None) -> str:
    if not ts:
        return ""
    lt = time.localtime(ts)
    return time.strftime("%H:%M:%S" if time.time() - ts < 86400 else "%m-%d %H:%M", lt)


def verdict_cell(p: dict) -> str:
    v = p.get("verdict") or ""
    if p.get("muted_until") and p["muted_until"] > time.time():
        return paint("2", "muted")
    return paint(VERDICT_COLOR.get(v, "2"), v or "—")


# ---- top: the journal, grouped -----------------------------------------------------------------------------------
def top(t: dict, argv: list[str]) -> int:
    since = opt(argv, "--since", "1h")
    prio = opt(argv, "--priority")
    limit = int(opt(argv, "--limit", "25"))
    cmd = ["journalctl", "--since", since_arg(since), "-q", "-a", "-o", "json", f"--output-fields={FIELDS}", "--no-pager"]
    if prio:
        cmd += ["-p", prio]
    groups: dict[str, dict] = {}
    n, first, last = 0, None, None
    prios: Counter = Counter()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        for raw in p.stdout or []:
            try:
                ev = parse(json.loads(raw))
            except (ValueError, TypeError):
                continue
            n += 1
            first = first or ev["ts"]
            last = ev["ts"]
            prios[ev["prio"]] += 1
            g = groups.get(ev["fp"])
            if not g:
                g = groups[ev["fp"]] = {"fp": ev["fp"], "ident": ev["ident"], "unit": ev["unit"], "template": ev["template"],
                                        "priority": ev["prio"], "count": 0, "first": ev["ts"], "sample": ev["msg"]}
            g["count"] += 1
            g["last"] = ev["ts"]
            g["priority"] = min(g["priority"], ev["prio"])
    known = {}
    if Path(t["db"]).exists():
        known = store(t).patterns()
    rows = sorted(groups.values(), key=lambda g: (-g["count"], g["priority"]))
    for g in rows:
        k = known.get(g["fp"]) or {}
        g.update({x: k.get(x) for x in ("verdict", "confidence", "title", "action", "muted_until")})
        g["new"] = not k
    if "--json" in argv:
        print(json.dumps({"entries": n, "since": first, "until": last, "patterns": len(rows), "rows": rows[:limit]},
                         ensure_ascii=False, indent=1))
        return 0
    span = max(60.0, (last or 0) - (first or 0))
    mix = ", ".join(f"{PRIORITIES[k]} {v}" for k, v in sorted(prios.items()) if 0 <= k < 8)
    print(paint("1", f"journal since {since}: {n} entries, {n / span * 60:.0f}/min, {len(rows)} patterns") + f"   ({mix})")
    if known:
        print(f"verdicts from {t['db']} · new = not counted by the daemon yet")
    w = term_size().columns
    print(paint("2", f"{'count':>6} {'/min':>5} {'prio':<7} {'verdict':<10} {'fp':<12} {'who':<22} pattern"))
    for g in rows[:limit]:
        pr = PRIORITIES[g["priority"]] if 0 <= g["priority"] < 8 else str(g["priority"])
        pcol = "31" if g["priority"] <= 3 else "33" if g["priority"] == 4 else "0"
        line = (f"{g['count']:>6} {g['count'] / span * 60:>5.1f} {paint(pcol, f'{pr:<7}')} "
                f"{verdict_cell(g) + ' ' * max(0, 10 - len(g.get('verdict') or '—'))} {g['fp']:<12} "
                f"{short(g['ident'], 22):<22} {g['template']}")
        print(line[: w + 20] if len(line) > w + 20 else line)
    if len(rows) > limit:
        rest = sum(g["count"] for g in rows[limit:])
        print(paint("2", f"{rest:>6} more in {len(rows) - limit} other patterns (--limit)"))
    return 0


# ---- daemon views -----------------------------------------------------------------------------------------------
def status(t: dict, argv: list[str]) -> int:
    s = api(t, "/api/status")
    act = subprocess.run(["systemctl", "--user", "is-active", UNIT], capture_output=True, text=True).stdout.strip()
    if "--json" in argv:
        print(json.dumps(s or {"unit": act}, indent=1, default=list))
        return 0 if s else 1
    if not s:
        print(f"{UNIT}: {act or 'not installed'}; {t['listen']}:{t['port']} not answering (twindash triage install)")
        return 1
    print(paint("1", f"triage up {s['uptime']}") + f" · {s['reader']}")
    e = s["entries"]
    print(f"  journal   {s['per_minute']}/min last minute · {sum(e.values())} read since start "
          f"({', '.join(f'{k} {v}' for k, v in sorted(e.items(), key=lambda kv: PRIORITIES.index(kv[0])))})")
    print(f"  patterns  {s['patterns']} known · {s['new_patterns']} new since start")
    llm = s["llm"]
    print(f"  llm       {llm['model']}: {llm['state']} · {llm['ok']} verdicts, {llm['errors']} errors, "
          f"{llm['seconds']} s" + (f" · last error: {llm['last_error']}" if llm["last_error"] else ""))
    print(f"  queue     {s['queue_len']}" + (": " + ", ".join(f"{q['ident']} ({'+'.join(q['reasons'])})"
                                                           for q in s["queue"][:6]) if s["queue"] else ""))
    print(f"  alerts    {', '.join(f'{k} {v}' for k, v in s['alerts'].items()) or 'none'} since start · notify ≥ {s['notify']}")
    if s.get("elk"):
        el = s["elk"]
        print(f"  elk       {el['url']}: {el['sent']} sent, {el['buffer']} buffered, {el['dropped']} dropped"
              + (f" · {el['error']}" if el["error"] else ""))
    return 0


def alerts(t: dict, argv: list[str]) -> int:
    after = int(opt(argv, "--after", "0") or 0)
    since = time.time() - seconds(opt(argv, "--since", "24h")) if not after else 0
    rows = store(t).alerts(after=after, since=since, min_rank=max(0, rank(opt(argv, "--min", "warn"))),
                           limit=int(opt(argv, "--limit", "50")))
    if "--json" in argv:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    if not rows:
        print("no alerts" + (f" after #{after}" if after else f" in the last {opt(argv, '--since', '24h')}"))
        return 0
    w = term_size().columns
    for a in rows:
        sev = a["severity"]
        print(f"#{a['id']:<5} {when(a['ts']):<11} {paint(SEV_COLOR.get(sev, '0'), f'{sev:<8}')} "
              f"{paint('2', (a['rule'] or a['source'] or '')[:20]):<20} {a['title']}"[: w + 30])
        v = (a.get("detail") or {}).get("verdict")
        if v:
            print(paint("2", f"       {v.get('verdict')} ({v.get('confidence')}): {v.get('explanation', '')}")[: w + 10])
            if v.get("action") and v["action"] != "none":
                print(paint("2", f"       → {v['action']}")[: w + 10])
    return 0


def patterns(t: dict, argv: list[str]) -> int:
    rows = store(t).window(time.time() - seconds(opt(argv, "--since", "1h")))
    if opt(argv, "--verdict"):
        rows = [r for r in rows if r.get("verdict") == opt(argv, "--verdict")]
    rows = rows[: int(opt(argv, "--limit", "30"))]
    if "--json" in argv:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    w = term_size().columns
    for r in rows:
        print(f"{r['n']:>6} {verdict_cell(r)}{' ' * max(0, 10 - len(r.get('verdict') or '—'))} {r['fp']} "
              f"{short(r['ident'], 20):<20} {r['template']}"[: w + 20])
    return 0


def show(t: dict, argv: list[str]) -> int:
    if not argv:
        raise SystemExit("which pattern? twindash triage show FP (from top/patterns/alerts)")
    st = store(t)
    p = st.pattern(argv[0])
    if not p:
        print(f"no pattern {argv[0]!r} in {t['db']}")
        return 1
    prio = PRIORITIES[p["priority"]] if 0 <= (p["priority"] or 0) < 8 else p["priority"]
    print(paint("1", f"{p['fp']}  {p['ident']}") + (f"  ({p['unit']})" if p.get("unit") else "") + f"  worst: {prio}")
    print(f"  pattern   {p['template']}")
    print(f"  seen      {p['total']} times, first {when(p['first_seen'])}, last {when(p['last_seen'])}")
    rate = st.rate(p["fp"], 60)
    print(f"  last hour {spark(rate, 60, 1)}  {sum(rate)} ({max(rate)}/min peak)")
    if p.get("muted_until") and p["muted_until"] > time.time():
        print(f"  muted     until {when(p['muted_until'])}" + (f": {p['mute_reason']}" if p.get("mute_reason") else ""))
    if p.get("verdict"):
        print(f"  verdict   {paint(VERDICT_COLOR.get(p['verdict'], '0'), p['verdict'])} ({p['confidence']}, "
              f"{p['verdict_model']}, {when(p['verdict_at'])}, {p['verdict_reason']}): {p['title']}")
        print(f"            {p['explanation']}")
        print(f"  action    {p['action']}")
    print("  samples")
    for s in p["samples"][-5:]:
        print(f"    {s[:300]}")
    rows = [a for a in st.alerts(since=0, limit=500) if a["fp"] == p["fp"]][-5:]
    if rows:
        print("  alerts")
        for a in rows:
            print(f"    #{a['id']} {when(a['ts'])} {a['severity']} {a['title']}")
    return 0


def poll(t: dict, argv: list[str]) -> int:
    """One JSON answer for the workstation's poller: is the daemon alive, and the alerts it should show."""
    after = int(opt(argv, "--after", "0") or 0)
    s = api(t, "/api/status")
    st = store(t)
    rows = st.alerts(after=after, since=0, min_rank=max(0, rank(t["notify"])), limit=50) if after >= 0 else []
    with st.lock:
        top = st.db.execute("SELECT max(id) FROM alerts").fetchone()[0] or 0
    print(json.dumps({"daemon": bool(s), "llm": (s or {}).get("llm", {}).get("state"), "max_id": top,
                      "alerts": rows}, ensure_ascii=False))
    return 0


def post(t: dict, path: str, params: dict, ok: str) -> int:
    r = api(t, path, "POST", params)
    if r is None:
        print(f"daemon not answering on {t['listen']}:{t['port']} (twindash triage status)", file=sys.stderr)
        return 1
    print(r.get("message") or ok)
    return 0 if r.get("ok", True) else 1


# ---- selftest ---------------------------------------------------------------------------------------------------------
SAMPLES = [
    ("sshd-session", "sshd-session", 6, "Failed password for invalid user admin from 45.135.232.19 port 51234 ssh2", 3),
    ("sshd-session", "sshd-session", 6, "Failed password for deck from 192.168.4.20 port 50111 ssh2", 6),
    ("sshd-session", "sshd-session", 6, "Accepted publickey for deck from 192.168.4.99 port 50200 ssh2: ED25519 SHA256:x", 1),
    ("sshd", "logger", 6, "Failed password for invalid user root from 45.135.232.19 port 1 ssh2", 5),
    ("sudo", "sudo", 2, "    deck : 3 incorrect password attempts ; TTY=pts/1 ; PWD=/home/deck ; USER=root ; COMMAND=/usr/bin/true", 1),
    ("sudo", "sudo", 5, "    deck : TTY=pts/1 ; PWD=/home/deck ; USER=root ; COMMAND=/usr/bin/firewall-cmd --add-port=8080/tcp", 1),
    ("kernel", "kernel", 3, "amdgpu 0000:03:00.0: amdgpu: ring gfx_0.0.0 timeout, signaled seq=184467, emitted seq=184469", 1),
    ("kernel", "kernel", 3, "nvme nvme0: I/O 123 QID 4 timeout, aborting", 1),
    ("kernel", "kernel", 3, "Buffer I/O error on dev loop3, logical block 0, async page read", 1),
    ("kernel", "kernel", 3, "Out of memory: Killed process 4242 (node) total-vm:9000000kB", 1),
    ("podman", "podman", 6, "2026-12-06 22:31:02.1 -0700 MST m=+0.1 container died 5f7cedb072b7 (image=docker.io/library/python:3.14-slim, name=fleet-mcp-1, x=y)", 60),
    ("systemd", "systemd", 3, "ollama.service: Main process exited, code=exited, status=1/FAILURE", 1),
    ("sshd-session", "sshd-session", 3, "error: connect_to 127.0.0.1 port 4318: failed.", 25),
    ("kdeconnectd", "kdeconnectd", 4, "LanLinkProvider/newTcpConnection: Host timed out without sending any identity. QHostAddress(\"::1\")", 3),
]


def selftest(cfg: dict, t: dict, argv: list[str]) -> int:
    from .rules import Engine, compile_rules
    seen: set = set()

    def remember(kind: str, value: str) -> bool:
        known = (kind, value) in seen
        seen.add((kind, value))
        return known

    eng = Engine(compile_rules(t["rules"]), float(t["cooldown"]), remember)
    now = time.time()
    fired = 0
    for ident, comm, prio, msg, times in SAMPLES:
        got = []
        for i in range(times):
            ev = parse({"MESSAGE": msg, "SYSLOG_IDENTIFIER": ident, "_COMM": comm, "PRIORITY": str(prio),
                        "__REALTIME_TIMESTAMP": str(int((now + i) * 1e6))})
            got += eng.check(ev)
        fired += len(got)
        label = f"{ident}{'' if comm == ident or comm.startswith(ident) else f' (via {comm})'} ×{times}"
        print(paint("1", f"{label}: ") + short(parse({"MESSAGE": msg, "SYSLOG_IDENTIFIER": ident})["template"], 110))
        for h in got:
            print(f"    → {paint(SEV_COLOR.get(h['severity'], '0'), h['severity']):<8} {h['rule']}: {h['title']}")
        if not got:
            print(paint("2", "    → no alert"))
    print(f"\n{fired} alerts from {len(SAMPLES)} sample patterns, {len(eng.rules)} rules")
    if "--llm" in argv:
        from .llm import LLM
        m = cfg["machine"]
        llm = LLM(t, f"Machine: {m['name']} — {m.get('description', '')}\n{t['context'].strip()}")
        if not llm.ready():
            print(f"llm: {llm.state}")
            return 1
        v = llm.judge("Source: sshd-session, worst priority: info\nPattern: Failed password for invalid user <word> "
                      "from <ip> port <n> ssh<n>\nSamples:\n  Failed password for invalid user admin from 45.135.232.19 "
                      "port 51234 ssh2\nCounts: 41 in the last 10 min, never seen before\nWhy you are asked: rule "
                      "ssh-auth-failures fired (critical): a public address")
        print(f"llm ({v['model']}, {v['seconds']} s): {v['verdict']} {v['confidence']} — {v['title']}\n    {v['explanation']}\n    → {v['action']}")
    return 0


# ---- install -----------------------------------------------------------------------------------------------------------
def unit(cfg: dict, t: dict) -> str:
    root = Path(cfg["_path"]).resolve().parent
    return f"""[Unit]
Description=twindash triage for {cfg['machine']['name']}: journal patterns, alert rules, local-LLM verdicts ({t['listen']}:{t['port']})
After=default.target

[Service]
ExecStart={cfg['machine']['python']} -m twindash triage run --config {cfg['_path']}
WorkingDirectory={root}
Environment=LANG=C.UTF-8 PYTHONUNBUFFERED=1 PATH={expand('~/.local/bin')}:/usr/local/bin:/usr/bin:/bin
Restart=always
RestartSec=10
Nice=10

[Install]
WantedBy=default.target
"""


def install(cfg: dict, t: dict) -> int:
    udir = Path(expand("~/.config/systemd/user"))
    udir.mkdir(parents=True, exist_ok=True)
    (udir / UNIT).write_text(unit(cfg, t))
    for args in (["daemon-reload"], ["enable", UNIT], ["restart", UNIT]):
        r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
        if r.returncode:
            print(r.stderr.strip(), file=sys.stderr)
            return 1
    for _ in range(30):
        if api(t, "/api/status"):
            break
        time.sleep(0.5)
    return status(t, [])


def uninstall() -> int:
    subprocess.run(["systemctl", "--user", "disable", "--now", UNIT], capture_output=True)
    p = Path(expand("~/.config/systemd/user")) / UNIT
    if p.exists():
        p.unlink()
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    print(f"removed {UNIT} (the database stays)")
    return 0


def main(cfg: dict, argv: list[str]) -> int:
    t = settings(cfg)
    cmd, rest = (argv[0], argv[1:]) if argv else ("status", [])
    if cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if cmd == "run":
        from .daemon import run
        return run(cfg)
    if cmd == "top":
        return top(t, rest)
    if cmd == "status":
        return status(t, rest)
    if cmd == "alerts":
        return alerts(t, rest)
    if cmd == "patterns":
        return patterns(t, rest)
    if cmd == "show":
        return show(t, rest)
    if cmd == "judge" and rest:
        return post(t, "/api/judge", {"fp": rest[0]}, "queued")
    if cmd == "mute" and rest:
        reason = " ".join(a for a in rest[1:] if a != "--days" and a != opt(rest, "--days"))
        return post(t, "/api/mute", {"fp": rest[0], "days": opt(rest, "--days", "30"), "reason": reason}, "muted")
    if cmd == "unmute" and rest:
        return post(t, "/api/mute", {"fp": rest[0], "days": "0"}, "unmuted")
    if cmd == "ack":
        return post(t, "/api/ack", {"id": rest[0] if rest else "all"}, "acknowledged")
    if cmd == "poll":
        return poll(t, rest)
    if cmd == "selftest":
        return selftest(cfg, t, rest)
    if cmd == "test-alert":
        return post(t, "/api/test-alert", {}, "sent")
    if cmd == "install":
        return install(cfg, t)
    if cmd == "uninstall":
        return uninstall()
    print(__doc__.strip(), file=sys.stderr)
    return 2
