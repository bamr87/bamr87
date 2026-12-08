#!/usr/bin/env python3
"""Live Docker inventory from the container hosts, matched onto registry rows.

The registry stays `_data/projects.yml`. This only attaches running-container
state. `DASH_DOCKER_HOST` is a comma-separated list of endpoints: `local` is
this machine's current Docker context (where `tools/dash up` runs the shared
core), anything else is passed to `docker -H` (`ssh://forge`, the LAN host —
docs/FORGE-HOST.md). Bind-mount compose files must be started ON the host that
runs them; the Mac talks to forge's daemon over SSH, it does not mount /Users
into forge.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from .fleet import AppRow

LOCAL = "local"
# UPS-OPS-17 (docs/specs/OPERATIONS.md) labels every compose service with
# com.bamr87.fleet.project; `bamr87.project` is the label docs/FORGE-HOST.md
# recommended before the standard existed. An explicit label is authoritative:
# a labelled container whose project is not in the registry (the hub's own
# services say `bamr87`) is attributed to nothing rather than guessed at.
PROJECT_LABELS = ("com.bamr87.fleet.project", "bamr87.project")


@dataclass
class Container:
    name: str
    state: str
    status: str
    project: str = ""
    ports: str = ""
    labels: dict[str, str] = field(default_factory=dict)
    host: str = LOCAL
    owner: str | None = None  # registry row name, set by attach()

    @property
    def running(self) -> bool:
        return self.state.lower() == "running"

    @property
    def fleet_project(self) -> str:
        return next((self.labels[k] for k in PROJECT_LABELS if self.labels.get(k)), "")


DEFAULT_HOSTS = "local,ssh://forge"  # this Mac's Docker + the forge host (docs/FORGE-HOST.md)


def docker_hosts() -> list[str]:
    """DASH_DOCKER_HOST as a list. Unset means DEFAULT_HOSTS for every surface
    (it used to be applied by tui/run.sh alone, so the console and the MCP
    server polled nothing); an empty string still turns polling off."""
    raw = os.environ.get("DASH_DOCKER_HOST", DEFAULT_HOSTS)
    hosts: list[str] = []
    for h in raw.split(","):
        h = h.strip()
        if h and h not in hosts:
            hosts.append(h)
    return hosts


def docker_host() -> str:
    """First configured endpoint ('' when none) — kept for single-host callers."""
    hosts = docker_hosts()
    return hosts[0] if hosts else ""


def host_label(host: str) -> str:
    if host == LOCAL:
        return LOCAL
    return host.split("://", 1)[-1] or host


def _parse_labels(raw) -> dict[str, str]:
    """Docker prints labels as `k=v,k=v`; Podman's `ps --format '{{json .}}'` as an object."""
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    out: dict[str, str] = {}
    for part in (raw or "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _ago(seconds: float) -> str:
    """Docker's wording for an age: `3 minutes`, `About an hour`, `2 days`."""
    s = max(0, int(seconds))
    for unit, size in (("week", 604800), ("day", 86400), ("hour", 3600), ("minute", 60)):
        n = s // size
        if n >= 2:
            return f"{n} {unit}s"
        if n == 1:
            return "About an hour" if unit == "hour" else f"1 {unit}" if unit != "minute" else "About a minute"
    return "Less than a second" if s < 1 else f"{s} seconds"


def _ports(raw) -> str:
    """Docker prints `0.0.0.0:3000->3000/tcp, …`; Podman a list of objects (with a `range`)."""
    if not isinstance(raw, list):
        return str(raw or "")
    out = []
    for p in raw:
        if not isinstance(p, dict):
            continue
        cport, hport, n = p.get("container_port"), p.get("host_port"), int(p.get("range") or 1)
        proto = p.get("protocol") or "tcp"
        ip = p.get("host_ip") or "0.0.0.0"
        if n > 1 and cport is not None and hport is not None:
            out.append(f"{ip}:{hport}-{int(hport) + n - 1}->{cport}-{int(cport) + n - 1}/{proto}")
        elif hport:
            out.append(f"{ip}:{hport}->{cport}/{proto}")
        elif cport is not None:
            out.append(f"{cport}/{proto}")
    return ", ".join(out)


def _status(row: dict, now: float | None = None) -> str:
    """Docker fills `Status` (`Up 2 hours`, `Exited (0) 3 days ago`); Podman's JSON leaves it
    empty and gives `StartedAt` / `ExitedAt` / `ExitCode`, so the same words are made here."""
    if row.get("Status"):
        return str(row["Status"])
    state, now = str(row.get("State") or ""), now if now is not None else time.time()
    started, exited = row.get("StartedAt"), row.get("ExitedAt")
    if state == "running" and isinstance(started, (int, float)) and started > 0:
        return f"Up {_ago(now - started)}"
    if state == "exited":
        code = row.get("ExitCode", 0)
        when = f" {_ago(now - exited)} ago" if isinstance(exited, (int, float)) and exited > 0 else ""
        return f"Exited ({code}){when}"
    return state.capitalize()


def _command(host: str) -> list[str]:
    base = ["docker"] if host == LOCAL else ["docker", "-H", host]
    return [*base, "ps", "-a", "--format", "{{json .}}"]


# What `docker desktop status` says while Resource Saver has shut the VM down
# (`stopped`) or the engine is paused by hand. Either way nothing is running.
ASLEEP = ("stopped", "paused")
# Docker Desktop's own sockets: ~/.docker/run (macOS), ~/.docker/desktop (Linux)
# and its named pipe (Windows).
DESKTOP_ENDPOINT = re.compile(r"/\.docker/(run|desktop)/|dockerDesktop")


def _endpoint_is_desktop(timeout: int) -> bool:
    """Whether a plain `docker` talks to Docker Desktop. `context inspect` reads
    the CLI's config (DOCKER_HOST and DOCKER_CONTEXT included) and asks no
    engine. /var/run/docker.sock is a link to whichever engine claimed it."""
    r = subprocess.run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], capture_output=True,
                       text=True, timeout=timeout, stdin=subprocess.DEVNULL, start_new_session=True)
    endpoint = r.stdout.strip() if r.returncode == 0 else ""
    if endpoint.startswith("unix://"):
        endpoint = os.path.realpath(endpoint[len("unix://"):])
    return bool(DESKTOP_ENDPOINT.search(endpoint))


def desktop_asleep(host: str, timeout: int = 8) -> str | None:
    """Docker Desktop's state when its engine is asleep, else None. On the Mac
    edge (ADR 0023) Docker runs only while a dev stack does, and Resource Saver
    shuts the VM down once the last container stops; any `docker ps` or `docker
    info` starts it again (2 GB), so a console page left open would keep it up
    all day. `docker desktop status` asks the app, not the engine, so it never
    wakes it. Only the local endpoint can be Docker Desktop; anything else, a
    `docker` without the desktop plugin (Linux, devenv), or one whose context or
    DOCKER_HOST is another engine (colima, OrbStack, a remote), which may well be
    running while Desktop sleeps, answers None."""
    if host != LOCAL:
        return None
    try:
        r = subprocess.run(["docker", "desktop", "status", "--format", "json"], capture_output=True,
                           text=True, timeout=timeout, stdin=subprocess.DEVNULL, start_new_session=True)
        state = str(json.loads(r.stdout).get("Status") or "").lower() if r.returncode == 0 else ""
        return state if state in ASLEEP and _endpoint_is_desktop(timeout) else None
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, AttributeError):
        return None


def list_containers(host: str, timeout: int = 8) -> tuple[list[Container], str | None]:
    """Return (containers, error). error is set when docker is unreachable.
    An asleep Docker Desktop has nothing running and is not woken to say so."""
    if not host:
        return [], None
    if desktop_asleep(host, timeout):
        return [], None
    try:
        # start_new_session: no controlling terminal, so an ssh:// host that
        # wants a password or a host-key answer fails fast instead of drawing
        # its prompt over the TUI and reading the user's keys.
        r = subprocess.run(_command(host), capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], str(exc)
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "docker ps failed").strip()
        return [], err[-400:]
    label = host_label(host)
    boxes: list[Container] = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        labels = _parse_labels(row.get("Labels") or "")
        names = row.get("Names") or ""
        name = str(names[0] if isinstance(names, list) and names else names or "").lstrip("/")
        boxes.append(
            Container(
                name=name,
                state=row.get("State") or "",
                status=_status(row),
                project=labels.get("com.docker.compose.project") or "",
                ports=_ports(row.get("Ports")),
                labels=labels,
                host=label,
            )
        )
    return boxes, None


def engine_info(host: str, timeout: int = 8) -> tuple[dict | None, str | None]:
    """(capacity, error) of one Docker engine from `docker info`: its CPUs,
    memory and running containers. On the Mac this is the Docker VM, the edge's
    real ceiling (docs/PLATFORM.md); the Nodes page and `dash node status` show
    it. Read-only, fixed argv, time-limited, like list_containers. An asleep
    Docker Desktop has no VM to measure and is not woken for it."""
    if not host or desktop_asleep(host, timeout):
        return None, None
    base = ["docker"] if host == LOCAL else ["docker", "-H", host]
    try:
        r = subprocess.run([*base, "info", "--format", "{{json .}}"], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    if r.returncode != 0:
        return None, (r.stderr or r.stdout or "docker info failed").strip()[-400:]
    try:
        try:
            info = json.loads(r.stdout)                     # one document (Docker; Podman, indented or not)
        except json.JSONDecodeError:
            info = json.loads(r.stdout.strip().splitlines()[-1])   # a warning printed before it
        if "NCPU" not in info and isinstance(info.get("host"), dict):   # Podman's `info` answer
            pod_host, store = info["host"], (info.get("store") or {}).get("containerStore") or {}
            return {"via": "engine", "cpus": int(pod_host["cpus"]), "mem_total": int(pod_host["memTotal"]),
                    "containers_running": int(store.get("running") or 0),
                    "server_version": str((info.get("version") or {}).get("Version") or "")}, None
        return {"via": "engine", "cpus": int(info["NCPU"]), "mem_total": int(info["MemTotal"]),
                "containers_running": int(info.get("ContainersRunning") or 0),
                "server_version": str(info.get("ServerVersion") or "")}, None
    except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return None, f"docker info: unreadable answer ({type(exc).__name__})"


def list_all(hosts: list[str], timeout: int = 8) -> tuple[list[Container], dict[str, str]]:
    """Every host's containers, and an error per host that could not be reached."""
    boxes: list[Container] = []
    errors: dict[str, str] = {}
    for h in hosts:
        found, err = list_containers(h, timeout=timeout)
        boxes.extend(found)
        if err:
            errors[host_label(h)] = err
    return boxes, errors


def _keys(row: AppRow, min_len: int = 1) -> set[str]:
    keys = {row.name.lower()}
    if row.submodule_path:
        keys.add(Path(row.submodule_path).name.lower())
    return {k for k in keys if len(k) >= min_len}


def _strength(c: Container, key: str) -> int:
    """How strongly container `c` claims to belong to a project named `key`."""
    name, proj = c.name.lower(), c.project.lower()
    if proj == key:
        return 3
    if name == key:
        return 2
    if name.startswith((key + "-", key + "_")):
        return 1
    return 0


def owner(c: Container, rows: list[AppRow]) -> AppRow | None:
    """The single registry row a container belongs to.

    Strongest evidence wins, then the LONGEST key: `cv-builder-pro-web-1`
    prefix-matches both `cv` and `cv-builder-pro`, and only the second is right
    (the registry has several such pairs: zer0-pages / zer0-pages-remote).
    """
    explicit = c.fleet_project.lower()
    if explicit:
        return next((r for r in rows if explicit in _keys(r)), None)
    best: tuple[int, int] = (0, 0)
    hit: AppRow | None = None
    for r in rows:
        # Heuristics need two characters (the registry has `cv`); a prefix
        # match also needs the separator, so `cv-app-1` but never `cvs-1`.
        for k in _keys(r, min_len=2):
            score = (_strength(c, k), len(k))
            if score[0] and score > best:
                best, hit = score, r
    return hit


def match_container(row: AppRow, containers: list[Container]) -> Container | None:
    """The best container for one row (running first) — among those it owns."""
    mine = [c for c in containers if owner(c, [row]) is row]
    mine.sort(key=lambda c: (not c.running, c.name))
    return mine[0] if mine else None


def attach(rows: list[AppRow], containers: list[Container]) -> None:
    by_row: dict[str, list[Container]] = {}
    for c in containers:
        r = owner(c, rows)
        c.owner = r.name if r else None
        if r:
            by_row.setdefault(r.name, []).append(c)
    for row in rows:
        mine = sorted(by_row.get(row.name, []), key=lambda c: (not c.running, c.name))
        hit = mine[0] if mine else None
        row.docker_name = hit.name if hit else None
        row.docker_status = hit.status if hit else None
        row.docker_running = bool(hit and hit.running)
        row.docker_up = sum(1 for c in mine if c.running)
        row.docker_total = len(mine)
