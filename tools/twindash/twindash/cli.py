"""twindash — one machine definition, two UIs (terminal and Grafana) showing the same boards.

From the workstation (MACHINE = machines/<MACHINE>.toml or a path):
  twindash deploy MACHINE [--sync-only]   copy the package + machine file over ssh, then `up` there
  twindash tui MACHINE [--rebuild|--kill]   attach the terminal UI (tmux on the machine: boards, then live tools)
  twindash tui MACHINE --local [BOARD] the boards rendered here, through the tunnel (no tmux, no native tools)
  twindash web MACHINE [BOARD]         open the Grafana boards here, through the tunnel
  twindash tunnel MACHINE [up|down|status]   ssh -L for grafana, prometheus and the exporter at port + offset
  twindash render MACHINE [--out DIR]  write the stack files (compose, prometheus.yml, unit, Grafana JSON) locally
  twindash check MACHINE               validate the machine file and the boards' queries

On the machine (the deployed machine.toml, or --config PATH):
  twindash up | down | status | logs [service|exporter] | purge     the stack
  twindash exporter [--once | --feed NAME]                          the collector (a systemd user service)
  twindash session [--rebuild | --kill]                             the terminal UI's tmux session
  twindash board [BOARD] [--once [--width N] [--plain]]             one board in this terminal
  twindash health                                                   the verdicts; exit status = the worst
  twindash btop [gpu|net]                                           btop with the machine's profiles
  twindash triage [top|status|alerts|show|selftest|install|...]   journal patterns, alert rules, LLM verdicts
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from . import config

REPO = Path(__file__).resolve().parent.parent
WORKSTATION = {"deploy", "tui", "web", "tunnel", "render", "check"}


def usage() -> int:
    print(__doc__.strip(), file=sys.stderr)
    return 2


def load_named(argv: list[str]) -> tuple[dict, list[str]]:
    if not argv or argv[0].startswith("-"):
        raise SystemExit("which machine? e.g. twindash tui x870e (machines/*.toml)")
    return config.load(config.find(argv[0], REPO)), argv[1:]


def load_local(argv: list[str]) -> tuple[dict, list[str]]:
    path = None
    if "--config" in argv:
        i = argv.index("--config")
        path, argv = argv[i + 1], argv[:i] + argv[i + 2:]
    return config.load(config.find(path)), argv


def ssh(cfg: dict, cmd: str, tty: bool = False) -> int:
    root = cfg["machine"]["root"]
    remote = f"cd {root} && {cmd}"
    args = ["ssh", *(["-t"] if tty else []), cfg["machine"]["ssh"], remote]
    env = dict(os.environ, TERM="xterm-256color") if tty else None   # the machine may lack exotic terminfo
    return subprocess.run(args, env=env).returncode


# ---- workstation -----------------------------------------------------------------------------------------------------
def deploy(cfg: dict, sync_only: bool = False) -> int:
    m = cfg["machine"]
    host, root = m["ssh"], m["root"]
    src = Path(cfg["_path"])
    if subprocess.run(["ssh", host, f"mkdir -p {root}"]).returncode:
        return 1
    rs = ["rsync", "-a", "--delete", "--exclude", "__pycache__", "-e", "ssh"]
    if subprocess.run([*rs, f"{REPO / 'twindash'}/", f"{host}:{root}/twindash/"]).returncode:
        return 1
    assets = [p for p in src.parent.glob(f"{src.stem}.*") if p != src]
    subprocess.run(["rsync", "-a", "-e", "ssh", str(src), f"{host}:{root}/machine.toml"], check=True)
    if assets:
        subprocess.run(["rsync", "-a", "-e", "ssh", *map(str, assets), f"{host}:{root}/"], check=True)
    print(f"synced the package and {src.name} to {host}:{root}")
    if sync_only:
        return 0
    rc = ssh(cfg, f"{m['python']} -m twindash up")
    print(f"\nterminal UI: twindash tui {m['name']}   (after changes: --rebuild)\n"
          f"web UI:      twindash web {m['name']}")
    return rc


def tunnel_ports(cfg: dict) -> list[tuple[str, int]]:
    out = [("exporter", cfg["exporter"]["port"])]
    if cfg["prometheus"]["deploy"]:
        out.append(("prometheus", cfg["prometheus"]["port"]))
    if cfg["grafana"]["deploy"]:
        out.append(("grafana", cfg["grafana"]["port"]))
    return out


def listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def tunnel(cfg: dict, action: str = "up") -> int:
    m = cfg["machine"]
    sock = os.path.expanduser(f"~/.ssh/cm-twindash-{m['name']}")
    check = subprocess.run(["ssh", "-S", sock, "-O", "check", m["ssh"]], capture_output=True).returncode == 0
    off = m["tunnel_offset"]
    if action == "down":
        return subprocess.run(["ssh", "-S", sock, "-O", "exit", m["ssh"]]).returncode if check else 0
    if action == "status":
        print(f"tunnel to {m['ssh']}: {'up' if check else 'down'}")
        for name, port in tunnel_ports(cfg):
            print(f"  {name:<11} localhost:{port + off:<6} → {m['ssh']} 127.0.0.1:{port}  "
                  f"{'answering' if listening(port + off) else 'not answering'}")
        return 0 if check else 1
    if check:
        return 0
    fwd = []
    for name, port in tunnel_ports(cfg):
        if listening(port + off):   # another tunnel (e.g. `xe tunnel`) already brings it here
            continue
        fwd += ["-L", f"{port + off}:127.0.0.1:{port}"]
    if not fwd:
        return 0
    if os.path.exists(sock):
        os.unlink(sock)   # a stale socket would make ssh run without control
    rc = subprocess.run(["ssh", "-fN", "-M", "-S", sock, "-o", "ControlPersist=no", "-o", "ExitOnForwardFailure=yes",
                         "-o", "ServerAliveInterval=30", *fwd, m["ssh"]]).returncode
    for _ in range(20):
        if all(listening(p + off) for _, p in tunnel_ports(cfg)):
            break
        time.sleep(0.2)
    return rc


def tui(cfg: dict, argv: list[str]) -> int:
    if "--local" in argv:
        if tunnel(cfg):
            return 1
        from . import tui as tui_mod
        return tui_mod.main(cfg, argv)
    flags = " ".join(a for a in argv if a in ("--rebuild", "--kill"))
    try:
        size = os.get_terminal_size()
        env = f"COLUMNS={size.columns} LINES={size.lines} "
    except OSError:
        env = ""
    return ssh(cfg, f"{env}{cfg['machine']['python']} -m twindash session {flags}".strip(), tty="--kill" not in argv)


def web(cfg: dict, argv: list[str]) -> int:
    if tunnel(cfg):
        return 1
    from . import boards
    keys = [b.key for b in boards.build(cfg)]
    key = argv[0] if argv and argv[0] in keys else keys[0]
    url = f"http://localhost:{cfg['grafana']['port'] + cfg['machine']['tunnel_offset']}/d/{cfg['machine']['prefix']}-{key}"
    print(url)
    webbrowser.open(url)
    return 0


def render(cfg: dict, argv: list[str]) -> int:
    from . import stack
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else REPO / "build" / cfg["machine"]["name"]
    print(stack.render(cfg, out))
    return 0


def check(cfg: dict) -> int:
    from . import boards, grafana
    bs = boards.build(cfg)
    problems = grafana.check(bs)
    for p in problems:
        print("✗", p)
    counts = grafana.panel_count(bs)
    print(f"{cfg['machine']['name']}: {len(bs)} boards, {sum(counts.values())} panels "
          f"({', '.join(f'{k} {v}' for k, v in counts.items())}); {len(cfg['apps'])} app probes")
    return 1 if problems else 0


# ---- machine ----------------------------------------------------------------------------------------------------------
def health(cfg: dict) -> int:
    import json
    import urllib.request
    from .util import COLOR, WORD, paint
    url = f"http://127.0.0.1:{cfg['exporter']['port']}/api/live/checks"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            data = json.load(r)
    except OSError as e:
        print(f"exporter not answering on {url}: {e}", file=sys.stderr)
        return 2
    rows = data.get("rows") or []
    print(paint("1", data.get("title", "")) + "  " + time.strftime("%H:%M:%S"))
    w = max([len(r["check"]) for r in rows] + [6])
    for r in rows:
        lv = r.get("level", 0)
        print(f"{paint(COLOR[lv], WORD[lv])} {r['check']:<{w}} {r['text']}")
    worst = max([r.get("level", 0) for r in rows] + [0])
    print(f"\noverall {paint(COLOR[worst], WORD[worst])}")
    return worst


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    sys.stdout.reconfigure(line_buffering=True)   # keep our lines in order with the subprocesses' output
    if not argv or argv[0] in ("-h", "--help", "help"):
        return usage()
    cmd, rest = argv[0], argv[1:]
    if cmd in WORKSTATION:
        cfg, rest = load_named(rest)
        if cmd == "deploy":
            return deploy(cfg, "--sync-only" in rest)
        if cmd == "tui":
            return tui(cfg, rest)
        if cmd == "web":
            return web(cfg, rest)
        if cmd == "tunnel":
            return tunnel(cfg, rest[0] if rest else "up")
        if cmd == "render":
            return render(cfg, rest)
        return check(cfg)
    cfg, rest = load_local(rest)
    if cmd in ("up", "down", "status", "logs", "purge"):
        from . import stack
        return {"up": stack.up, "down": stack.down, "status": stack.status, "purge": stack.purge}[cmd](cfg) \
            if cmd != "logs" else stack.logs(cfg, rest[0] if rest else "")
    if cmd == "exporter":
        from . import exporter
        return exporter.main(cfg, rest)
    if cmd == "session":
        from . import session
        return session.main(cfg, rest)
    if cmd == "board":
        from . import tui as tui_mod
        return tui_mod.main(cfg, rest)
    if cmd == "btop":
        from . import session
        return session.btop(cfg, rest)
    if cmd == "health":
        return health(cfg)
    if cmd == "triage":
        from .triage import cli as triage_cli
        return triage_cli.main(cfg, rest)
    print(f"unknown command {cmd!r}\n", file=sys.stderr)
    return usage()

