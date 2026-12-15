"""The terminal UI on the machine: a tmux session (its own socket, so the machine's other tmux is untouched) with
a window per board — the same boards, in the same order, as the Grafana dashboards — then the native live tools
from [terminal.native]: btop profiles, amdgpu_top, nethogs, whatever the machine has.

  session            attach, building it first if it isn't running (without a tty it only builds)
  session --rebuild  kill and rebuild: after a deploy, or when the terminal changed size a lot
  session --kill     stop it (the boards and tools stop with it)
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from . import boards as boards_mod
from .config import expand
from .stack import build_dir
from .util import CACHE


def tmux_conf(cfg: dict, windows: list[str]) -> str:
    name = cfg["machine"]["name"]
    keys = "\n".join(f"bind-key -n F{i} select-window -t :{i}" for i in range(1, min(12, len(windows)) + 1))
    n_boards = len(boards_mod.build(cfg))
    return f"""# twindash terminal UI for {name} — generated; its own tmux server (socket "{cfg['terminal']['socket']}").
set -g default-terminal "tmux-256color"
set -ga terminal-overrides ",xterm-256color:Tc"
set -g mouse on
set -g remain-on-exit on
set -g window-size latest
set -g base-index 1
set -g pane-base-index 0
set -g renumber-windows off
set -g pane-border-status top
set -g pane-border-format " #{{pane_title}} "
set -g pane-active-border-style "fg=cyan"
set -g status-style "bg=colour236,fg=colour250"
set -g status-left " #[bold]{name}#[nobold] twindash  "
set -g status-left-length 30
set -g status-justify left
set -g window-status-format " #I #W "
set -g window-status-current-format "#[bold,fg=cyan] #I #W "
set -g window-status-separator ""
set -g status-right " F1-F{n_boards} boards · F{n_boards + 1}+ live tools · Ctrl-b z zoom · Ctrl-b d detach · %H:%M:%S "
set -g status-right-length 90
set -g status-interval 1
set -g set-titles on
set -g set-titles-string "{name} twindash"
# window hotkeys without the prefix (the boards, btop, amdgpu_top and nethogs don't use the F-keys)
{keys}
"""


def me(cfg: dict) -> str:
    return f"{cfg['machine']['python']} -m twindash"


def pane_cmd(cfg: dict, cmd: str) -> str:
    conf = f"--config {cfg['_path']}"
    if cmd.startswith("@btop"):
        profile = cmd[len("@btop-"):] if cmd.startswith("@btop-") else ""
        return f"{me(cfg)} btop {profile} {conf}".replace("  ", " ")
    first, _, rest = cmd.partition(" ")
    return f"{expand(first)} {rest}".strip()


def native_windows(cfg: dict) -> list[dict]:
    out = []
    for w in cfg["terminal"]["native"]:
        req = w.get("requires")
        if req and not Path(expand(req)).exists():
            continue
        if any(p.startswith("@btop") for p in w["panes"]) and not cfg["terminal"]["btop"]["enabled"]:
            continue
        out.append(w)
    return out


def build(cfg: dict, tm: list[str], cols: int, rows: int) -> None:
    root = str(Path(cfg["_path"]).resolve().parent)
    sess = cfg["terminal"]["session"]
    boards = boards_mod.build(cfg)
    natives = native_windows(cfg)
    names = [b.key for b in boards] + [w["name"] for w in natives]
    conf = build_dir(cfg) / "tmux.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(tmux_conf(cfg, names))
    t = lambda *a: subprocess.run([*tm, "-f", str(conf), *a], capture_output=True, text=True)  # noqa: E731
    board = lambda key: f"{me(cfg)} board {key} --config {cfg['_path']}"  # noqa: E731
    first = boards[0]
    t("new-session", "-d", "-s", sess, "-n", first.key, "-x", str(cols), "-y", str(rows), "-c", root, board(first.key))
    t("set-environment", "-g", "LANG", "C.UTF-8")
    t("select-pane", "-t", f"{sess}:1.0", "-T", f"{first.title} — the same board as Grafana's /d/{first.uid}")
    w = 2
    for b in boards[1:]:
        t("new-window", "-d", "-t", f"{sess}:{w}", "-n", b.key, "-c", root, board(b.key))
        t("select-pane", "-t", f"{sess}:{w}.0", "-T", f"{b.title} — the same board as Grafana's /d/{b.uid}")
        w += 1
    wide = cols >= 2 * rows + 40
    for nw in natives:
        panes, titles = nw["panes"], nw.get("titles", [])
        t("new-window", "-d", "-t", f"{sess}:{w}", "-n", nw["name"], "-c", root, pane_cmd(cfg, panes[0]))
        t("select-pane", "-t", f"{sess}:{w}.0", "-T", titles[0] if titles else panes[0])
        for i, p in enumerate(panes[1:], 1):
            r = t("split-window", "-P", "-F", "#{pane_id}", "-h" if wide else "-v", "-l", "45%" if wide else "40%",
                  "-t", f"{sess}:{w}.0", "-c", root, pane_cmd(cfg, p))
            pid = r.stdout.strip()
            if pid:
                t("select-pane", "-t", pid, "-T", titles[i] if i < len(titles) else p)
        t("select-pane", "-t", f"{sess}:{w}.0")
        w += 1
    t("select-window", "-t", f"{sess}:1")


def main(cfg: dict, argv: list[str]) -> int:
    os.environ.update(LANG="C.UTF-8", LC_ALL="C.UTF-8")   # btop refuses to start without UTF-8
    tm = ["tmux", "-u", "-L", cfg["terminal"]["socket"]]
    sess = cfg["terminal"]["session"]
    if "--kill" in argv or "--rebuild" in argv:
        subprocess.run([*tm, "kill-server"], capture_output=True)
        if "--kill" in argv:
            return 0
    if subprocess.run([*tm, "has-session", "-t", sess], capture_output=True).returncode != 0:
        cols, rows = int(os.environ.get("COLUMNS") or 200), int(os.environ.get("LINES") or 50)
        for k in ("COLUMNS", "LINES"):   # or every pane inherits the whole terminal's size
            os.environ.pop(k, None)
        build(cfg, tm, cols, rows)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return 0
    os.execvp(tm[0], [*tm, "attach", "-t", sess])
    return 0


# ---- btop, with the machine's config and profiles --------------------------------------------------------------------
GPU_PRESETS = ("cpu:0:default,gpu0:0:default,gpu1:0:default gpu0:0:default,gpu1:0:default gpu0:0:default "
               "cpu:0:default,gpu0:0:default,gpu1:0:default,proc:0:default")


def btop(cfg: dict, argv: list[str]) -> int:
    """btop [gpu|net]: main profile, the GPU profile (the CPU box graphs GPU utilization over GPU power, a box per
    GPU) or the network profile (the net box alone)."""
    b = cfg["terminal"]["btop"]
    profile = argv[0] if argv and argv[0] in ("gpu", "net") else ""
    src = Path(cfg["_path"]).resolve().parent / b["conf"] if b["conf"] else None
    text = src.read_text() if src and src.exists() else ""
    lib = Path(expand(b["lib_path"])) / "librocm_smi64.so" if b["lib_path"] else None
    has_lib = bool(lib and lib.exists())

    def put(key: str, value: str) -> None:
        nonlocal text
        line = f"{key} = {value}"
        text, n = re.subn(rf"^{key} = .*$", line, text, flags=re.M)
        if not n:
            text += line + "\n"

    put("save_config_on_exit", "false")
    if cfg["host"]["nic"] and "net_iface" not in text:
        put("net_iface", f'"{cfg["host"]["nic"]}"')
    if profile == "gpu":
        put("shown_boxes", '"cpu gpu0 gpu1"')
        put("presets", f'"{GPU_PRESETS}"')
        put("cpu_graph_upper", '"gpu-totals"')
        put("cpu_graph_lower", '"gpu-pwr-totals"')
        put("show_gpu_info", '"On"')
        put("update_ms", "1000")
    elif profile == "net":
        put("shown_boxes", '"net"')
        put("update_ms", "1000")
    elif has_lib and b["gpu"]:
        put("shown_boxes", '"cpu gpu0 mem net proc"')
    CACHE.mkdir(parents=True, exist_ok=True)
    conf = CACHE / f"btop-{profile or 'main'}.conf"
    conf.write_text(text)
    os.environ.update(LANG="C.UTF-8", LC_ALL="C.UTF-8")
    err = os.open(str(CACHE / "btop.stderr"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(err, 2)
    binary = b["bin"]
    if has_lib and b["loader"]:
        # a btop with file capabilities runs in secure-execution mode and ignores LD_LIBRARY_PATH; starting it through
        # the loader drops the capabilities and --library-path finds the GPU library
        os.execv(b["loader"], [b["loader"], "--library-path", expand(b["lib_path"]), binary, "-c", str(conf)])
    os.execvp(binary, [binary, "-c", str(conf)])
    return 0
