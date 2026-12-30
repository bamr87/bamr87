#!/usr/bin/env python3
"""Run this hub's `tools/dash` on another fleet node (ADR 0023, decision 3).

    python3 -m fleetcore.noderun <node> -- <dash arguments...>

`tools/dash node run x870e -- up` is `ssh x870e 'cd <checkout> && tools/dash up'`:
a compose file and its bind mounts are always resolved on the machine that runs
the containers, so `DOCKER_HOST` is never pointed at a node. What runs there is
the NODE's checkout (`nodes.hosts.<node>.checkout`), not this working tree: push
and pull before expecting an edit to show.

While `dev logs <project>` follows a stack on a node, the stack's allocated ports
(_data/ports.yml) are forwarded to this machine's loopback, so its URLs and its
debugpy ports answer here as if it ran here; they close when the command ends. For
the core (`dev logs hub <service>`) only the named services are forwarded: the
link already carries the rest. A port something here already holds is left out and
named, never taken over.

This is separate from nodes.py, which only reads: the command given here may start
or stop containers, so a node is always named, by the caller or by DASH_DEV_NODE
(tools/dash, `cmd_dev`). `enabled:` is about where hub services are PLACED and does
not gate it. On the edge, or on the named node itself (its `hostname:`), there is no
SSH: the same command runs directly, so one editor entry works on both machines.
"""
from __future__ import annotations

import os
import shlex
import socket
import sys
from pathlib import Path

import yaml

from . import nodes

ROOT = nodes.ROOT
PORTS_YML = ROOT / "_data" / "ports.yml"
USAGE = "usage: tools/dash node run <node> -- <dash arguments...>"
# One connection of its own: a forward asked of a shared master would outlive this
# command, and a forward that cannot be made must fail it rather than be missing.
SSH = ["ssh", "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "ConnectTimeout=10",
       "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3", "-o", "ExitOnForwardFailure=yes"]
# ssh drops the environment. These switches of a project's compose file are the only
# variables that go with a command: never a credential, the node has its own .env.
CARRY = ("DEBUGPY_ENABLE",)


def stack_ports(args: list[str], registry: dict) -> list[tuple[str, int]]:
    """(label, port) to carry here while `args` runs: a followed stack's allocations."""
    if not follows(args):
        return []
    names, skip = [], False
    for a in args[2:]:
        if a == "--":
            break
        if skip or a.startswith("-"):
            skip = a == "--profile"
            continue
        names.append(a)
    if not names:
        return []
    project, wanted = names[0], set(names[1:])
    spec = (registry.get("projects") or {}).get("bamr87" if project == "hub" else project) or {}
    out: list[tuple[str, int]] = []
    for name, alloc in (spec.get("services") or {}).items():
        if alloc.get("served_by") or (project == "hub" and name not in wanted):
            continue
        out.append((name, int(alloc["port"])))
        if alloc.get("livereload"):
            out.append((f"{name} livereload", int(alloc["livereload"])))
    if project != "hub":
        out += [(f"{name} debugpy", int(a["port"])) for name, a in (spec.get("debug") or {}).items()]
        out += [(name, int(p)) for name, ports in (spec.get("unique") or {}).items() for p in ports]
    return out


def here(model: nodes.Model, host: nodes.Host) -> bool:
    """Is `host` the machine this runs on? The edge is whatever is no other node."""
    this = socket.gethostname().split(".")[0].lower()
    named = {h.name for h in model.hosts.values() if this and str(h.raw.get("hostname") or "").lower() == this}
    return host.name in named or (host.name == model.edge and not named - {model.edge})


def held(port: int) -> bool:
    """Does something on this machine already answer on 127.0.0.1:<port>?"""
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def remote_command(checkout: str, args: list[str], banner: str = "") -> str:
    """The one string ssh hands the node's shell. A login shell, because a node's
    `docker` can be a wrapper on the profile's PATH only (rootless Podman's
    ~/.local/bin/docker on SteamOS, docs/CONTAINERS.md#podman)."""
    home, rest = checkout.startswith("~/"), checkout[2:]
    where = f'"$HOME"/{shlex.quote(rest)}' if home else shlex.quote(checkout)
    say = f"printf '%s\\n' {shlex.quote(banner)} && " if banner else ""
    carried = "".join(f"export {k}={shlex.quote(os.environ[k])} && " for k in CARRY if os.environ.get(k))
    return "bash -lc " + shlex.quote(f"cd {where} && {carried}{say}exec tools/dash {shlex.join(args)}")


def follows(args: list[str]) -> bool:
    return args[:2] == ["dev", "logs"] and "--once" not in args


def banner_for(wanted: list[tuple[str, int]]) -> str:
    """The line an editor task waits for before it attaches a debugger. It names every
    port of the stack that answers here, whoever holds it, so it appears on the node
    itself and beside a second session too."""
    return "ports held on 127.0.0.1: " + " · ".join(f"{n} {p}" for n, p in wanted) if wanted else ""


def ssh_argv(host: nodes.Host, args: list[str], ports: list[tuple[str, int]], tty: bool, banner: str = "") -> list[str]:
    # The node prints the banner once the session is open, so after the forwards are.
    # A followed log gets a terminal even when this side has none: without one the node
    # has nothing to hang up, and `logs -f` runs on there after this command has ended.
    argv = SSH + (["-tt"] if follows(args) else ["-t"] if tty else [])
    for _, port in ports:
        argv += ["-L", f"127.0.0.1:{port}:127.0.0.1:{port}"]
    return argv + [str(host.ssh), remote_command(str(host.checkout), args, banner)]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3 or argv[1] != "--":
        print(USAGE, file=sys.stderr)
        return 2
    name, args = argv[0], argv[2:]
    model = nodes.load_model()
    host = model.hosts.get(name)
    if host is None:
        print(f"node run: no node '{name}' in _data/fleet.yml nodes.hosts (have: {', '.join(model.hosts)})", file=sys.stderr)
        return 2
    wanted = stack_ports(args, yaml.safe_load(PORTS_YML.read_text(encoding="utf-8")) or {})
    if here(model, host):
        if wanted:
            print(banner_for(wanted))
        sys.stdout.flush()
        # The default node must not send the command straight back out again.
        os.environ.pop("DASH_DEV_NODE", None)
        dash = str(ROOT / "tools" / "dash")
        os.execv(dash, [dash, *args])
    if not host.ssh or not host.checkout:
        print(f"node run: '{name}' cannot be reached from here: nodes.hosts.{name} has no `ssh:` and `checkout:`", file=sys.stderr)
        return 2
    ports = []
    for label, port in wanted:
        if held(port):
            print(f"  {label} :{port} is already held on this machine, not forwarded", file=sys.stderr)
        else:
            ports.append((label, port))
    print(f"→ {name}: tools/dash {shlex.join(args)}", file=sys.stderr, flush=True)
    os.execvp("ssh", ssh_argv(host, args, ports, sys.stdin.isatty() and sys.stdout.isatty(), banner_for(wanted)))


if __name__ == "__main__":
    raise SystemExit(main())
