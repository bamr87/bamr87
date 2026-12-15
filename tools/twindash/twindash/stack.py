"""The machine side of the web UI: renders the stack's files from the machine definition (compose project with
Prometheus, Grafana and node_exporter, all on the host network bound to loopback; Prometheus' scrape config;
Grafana's provisioning and dashboards; the exporter's systemd user unit) and runs it: up, down, status, logs.

Adoption: a machine that already runs such a stack keeps its history by naming the same compose project and
container prefix (the volumes are <project>_prometheus and <project>_grafana); [exporter] replaces = [...]
stops and disables the units the twindash exporter takes over from."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import boards, grafana
from .config import expand

UNIT = "twindash-exporter.service"


def build_dir(cfg: dict) -> Path:
    return Path(cfg["_path"]).resolve().parent / "build"


def compose(cfg: dict) -> str:
    m, pr, gf, ne, st = cfg["machine"], cfg["prometheus"], cfg["grafana"], cfg["node_exporter"], cfg["stack"]
    pre = st["container_prefix"]
    off = m["tunnel_offset"]
    plugins = ",".join(gf["plugins"])
    svcs = []
    if pr["deploy"]:
        svcs.append(f"""  prometheus:
    image: {pr['image']}
    container_name: {pre}prometheus
    network_mode: host
    command:
      - --config.file=/etc/prometheus/prometheus.yml
      - --storage.tsdb.path=/prometheus
      - --storage.tsdb.retention.time={pr['retention']}
      - --storage.tsdb.retention.size={pr['retention_size']}
      - --web.listen-address={pr['listen']}:{pr['port']}
      - --web.enable-lifecycle
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - prometheus:/prometheus
    restart: unless-stopped
""")
    if gf["deploy"]:
        anon = ("""      GF_AUTH_ANONYMOUS_ENABLED: "true"
      GF_AUTH_ANONYMOUS_ORG_ROLE: Admin
      GF_AUTH_DISABLE_LOGIN_FORM: "true"
      GF_AUTH_BASIC_ENABLED: "false"
""" if gf["anonymous"] else "")
        svcs.append(f"""  grafana:
    image: {gf['image']}
    container_name: {pre}grafana
    network_mode: host
    environment:
      GF_SERVER_HTTP_ADDR: {gf['listen']}
      GF_SERVER_HTTP_PORT: "{gf['port']}"
      GF_SERVER_ROOT_URL: http://localhost:{gf['port'] + off}/
{anon}      GF_USERS_DEFAULT_THEME: {gf['theme']}
      GF_ANALYTICS_REPORTING_ENABLED: "false"
      GF_ANALYTICS_CHECK_FOR_UPDATES: "false"
      GF_NEWS_NEWS_FEED_ENABLED: "false"
      GF_PLUGINS_PREINSTALL_SYNC: "{plugins}"
      GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH: /etc/dashboards/{(cfg.get('boards') or boards.ORDER)[0]}.json
      GF_DASHBOARDS_MIN_REFRESH_INTERVAL: 5s
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning:ro
      - ./grafana/dashboards:/etc/dashboards:ro
      - grafana:/var/lib/grafana
    restart: unless-stopped
""")
    if ne["deploy"]:
        args = "".join(f"      - {a}\n" for a in ne["args"])
        svcs.append(f"""  node-exporter:
    image: {ne['image']}
    container_name: {pre}node-exporter
    network_mode: host
    pid: host
    command:
      - --path.rootfs=/host
      - --web.listen-address={ne['listen']}:{ne['port']}
{args}      - '--collector.filesystem.mount-points-exclude={ne['exclude_mounts']}'
    volumes:
      - /:/host:ro,rslave
    restart: unless-stopped
""")
    vols = "".join(f"  {v}:\n" for v, on in (("prometheus", pr["deploy"]), ("grafana", gf["deploy"])) if on)
    return (f"# twindash stack for {m['name']} — generated from {Path(cfg['_path']).name}; edit that, not this.\n"
            f"name: {st['project']}\n\nservices:\n" + "\n".join(svcs) + ("\nvolumes:\n" + vols if vols else ""))


def prometheus_yml(cfg: dict) -> str:
    m, pr = cfg["machine"], cfg["prometheus"]
    jobs = [(m["prefix"], f"{cfg['exporter']['listen']}:{cfg['exporter']['port']}", pr["scrape"],
             "the twindash exporter: containers, apps, GPUs, network, checks"),
            ("node", f"{cfg['node_exporter']['listen']}:{cfg['node_exporter']['port']}", pr["scrape"], "node_exporter"),
            ("prometheus", f"127.0.0.1:{pr['port']}", pr["scrape_other"], "this Prometheus")]
    jobs += [(e["job"], e["target"], e.get("scrape", pr["scrape_other"]), e.get("note", ""), e) for e in pr["extra"]]
    out = [f"# twindash Prometheus for {m['name']} — generated from {Path(cfg['_path']).name}",
           "global:", f"  scrape_interval: {pr['scrape_other']}", "  evaluation_interval: 30s",
           "  external_labels:", f"    host: {m['name']}", "", "scrape_configs:"]
    for job, target, every, note, *more in jobs:
        out += [f"  - job_name: {job}" + (f"     # {note}" if note else ""), f"    scrape_interval: {every}",
                f'    static_configs: [{{ targets: ["{target}"] }}]']
        e = more[0] if more else {}
        if e.get("path"):                 # e.g. /federate, with params {"match[]" = [...]}: series from another Prometheus
            out.append(f"    metrics_path: {e['path']}")
        if e.get("params"):
            out.append(f"    params: {json.dumps(e['params'])}")
        if e.get("honor_labels"):
            out.append("    honor_labels: true")
    return "\n".join(out) + "\n"


def unit(cfg: dict) -> str:
    root = Path(cfg["_path"]).resolve().parent
    return f"""[Unit]
Description=twindash exporter for {cfg['machine']['name']}: host, GPU, container, app and network metrics + live feeds on {cfg['exporter']['listen']}:{cfg['exporter']['port']}
After=network.target podman.socket

[Service]
ExecStart={cfg['machine']['python']} -m twindash exporter --config {cfg['_path']}
WorkingDirectory={root}
Environment=LANG=C.UTF-8 PYTHONUNBUFFERED=1 PATH={expand('~/.local/bin')}:/usr/local/bin:/usr/bin:/bin
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def render(cfg: dict, out: Path | None = None) -> Path:
    out = out or build_dir(cfg)
    files = {"compose.yml": compose(cfg), "prometheus.yml": prometheus_yml(cfg), UNIT: unit(cfg)}
    files.update({f"grafana/{k}": v for k, v in grafana.files(cfg, boards.build(cfg)).items()})
    for name in list((out / "grafana" / "dashboards").glob("*.json")) if (out / "grafana" / "dashboards").exists() else []:
        if f"grafana/dashboards/{name.name}" not in files:
            name.unlink()   # a board that no longer exists
    for rel, text in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists() or p.read_text() != text:
            p.write_text(text)
    return out


# ---- running it (on the machine) ---------------------------------------------------------------------------------
def env(cfg: dict) -> dict:
    e = dict(os.environ)
    e["PATH"] = expand("~/.local/bin") + ":" + e.get("PATH", "/usr/bin")
    if cfg["stack"]["runtime"] == "podman":
        rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        e["DOCKER_HOST"] = f"unix://{rt}/podman/podman.sock"
    return e


def dc(cfg: dict, *args: str, check: bool = False) -> int:
    d = build_dir(cfg)
    cmd = [expand(cfg["stack"]["compose"]), "-p", cfg["stack"]["project"], "-f", str(d / "compose.yml"), *args]
    return subprocess.run(cmd, env=env(cfg), cwd=d, check=check).returncode


def systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def up(cfg: dict) -> int:
    d = render(cfg)
    udir = Path(expand("~/.config/systemd/user"))
    udir.mkdir(parents=True, exist_ok=True)
    shutil.copy(d / UNIT, udir / UNIT)
    for old in cfg["exporter"].get("replaces", []):
        if systemctl("is-enabled", old).stdout.strip() in ("enabled", "static") or systemctl("is-active", old).stdout.strip() == "active":
            print(f"stopping and disabling {old} (twindash's exporter takes its port)")
            systemctl("disable", "--now", old)
    systemctl("daemon-reload")
    systemctl("enable", UNIT)
    r = systemctl("restart", UNIT)
    if r.returncode:
        print(r.stderr, file=sys.stderr)
    if dc(cfg, "up", "-d", "--remove-orphans"):
        return 1
    pr, gf, ex = cfg["prometheus"], cfg["grafana"], cfg["exporter"]
    checks = [f"http://127.0.0.1:{ex['port']}/api/info"]
    if pr["deploy"]:
        checks.append(f"http://127.0.0.1:{pr['port']}/-/ready")
    if gf["deploy"]:
        checks.append(f"http://127.0.0.1:{gf['port']}/api/health")
    print("waiting for " + ", ".join(c.split("/", 3)[2] for c in checks), end="", flush=True)
    for _ in range(90):
        if all(ok(c) for c in checks):
            break
        print(".", end="", flush=True)
        time.sleep(1)
    print()
    if pr["deploy"]:
        try:   # pick up a changed prometheus.yml without a restart
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{pr['port']}/-/reload", method="POST"), timeout=5)
        except OSError:
            pass
    return status(cfg)


def down(cfg: dict) -> int:
    dc(cfg, "down")
    systemctl("disable", "--now", UNIT)
    return 0


def status(cfg: dict) -> int:
    pr, gf, ex, m = cfg["prometheus"], cfg["grafana"], cfg["exporter"], cfg["machine"]
    act = systemctl("is-active", UNIT).stdout.strip()
    n = 0
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{ex['port']}/metrics", timeout=5) as r:
            n = sum(1 for ln in r.read().decode().splitlines() if ln.startswith(m["prefix"] + "_"))
    except OSError:
        pass
    print(f"── exporter ({UNIT}): {act}, {n} {m['prefix']}_ series on {ex['listen']}:{ex['port']}")
    print("── containers:")
    dc(cfg, "ps", "--format", "table {{.Name}}\t{{.Status}}")
    if pr["deploy"]:
        print("── prometheus targets:")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{pr['port']}/api/v1/targets", timeout=5) as r:
                for t in json.load(r)["data"]["activeTargets"]:
                    print(f"   {t['labels']['job']:<18} {t['health']:<6} every {t.get('scrapeInterval', '?'):<4} {t['lastError']}")
        except OSError:
            print("   not answering")
    if gf["deploy"]:
        print(f"── grafana (127.0.0.1:{gf['port']}; workstation: http://localhost:{gf['port'] + m['tunnel_offset']} via the tunnel):")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{gf['port']}/api/search?type=dash-db", timeout=5) as r:
                for d in json.load(r):
                    print(f"   {d['title']:<34} /d/{d['uid']}")
            with urllib.request.urlopen(f"http://127.0.0.1:{gf['port']}/api/plugins?type=datasource", timeout=5) as r:
                have = {p["id"] for p in json.load(r)}
            for p in gf["plugins"]:
                print(f"   plugin {p}: {'installed' if p in have else 'MISSING (live tables stay empty)'}")
        except OSError:
            print("   not answering")
    return 0 if act == "active" else 1


def logs(cfg: dict, svc: str = "") -> int:
    if svc in ("exporter", UNIT):
        return subprocess.run(["journalctl", "--user", "-u", UNIT, "-f", "-n", "100"]).returncode
    return dc(cfg, "logs", "-f", "--tail", "100", *([svc] if svc else []))


def purge(cfg: dict) -> int:
    a = input(f"delete the {cfg['stack']['project']} volumes (all history)? [y/N] ")
    if a.strip() != "y":
        return 1
    dc(cfg, "down", "-v")
    systemctl("disable", "--now", UNIT)
    return 0
