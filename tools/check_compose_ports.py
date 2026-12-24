#!/usr/bin/env python3
# ============================================================================
# File:          tools/check_compose_ports.py
# Purpose:       Guard: every port the hub's compose files publish binds
#                127.0.0.1 (UPS-REPO-34). The observability plane runs with its
#                own security off, so the bind address is its only lock
#                (docs/OBSERVABILITY.md).
# Usage:         python3 tools/check_compose_ports.py [ROOT]
#                exit 0 = every port is on loopback or in a declared LAN overlay
# Dependencies:  PyYAML. No Docker: check-drift.sh (n) runs it offline.
# Origin:        bamr87/fleet-observe scripts/check_compose.py (docs/CONSOLIDATION.md)
# ============================================================================
"""Why not the harmonizer: tools/docker_harmonize.py rule T1 rewrites a literal
host port ("9090:9090") and leaves every other form alone, because it edits
repositories it does not own. An address of 0.0.0.0, a LAN address, or a
"${PORT:-9090}:9090" with no address at all passes it, and each one opens the
port to the network. This script only judges, so it can be strict."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

LOOPBACK = "127.0.0.1"

# An overlay that opens ports on purpose, and why. It stays listed only while it
# does: an entry that no longer opens anything fails the check.
LAN_OVERLAYS = {
    "compose/forge.yml": "the node overlay for a headless host, reached over the LAN (docs/PLATFORM.md)",
}


class _ComposeLoader(yaml.SafeLoader):
    """SafeLoader plus Compose's merge tags (`!override`, `!reset`), read as the plain value they tag."""


def _untagged(loader: yaml.SafeLoader, _suffix: str, node: yaml.Node) -> object:
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    return loader.construct_scalar(node)


_ComposeLoader.add_multi_constructor("!", _untagged)


def on_loopback(port: object) -> bool:
    """Whether one `ports:` entry, in either of Compose's forms, binds 127.0.0.1 and nothing else."""
    if isinstance(port, dict):
        return port.get("host_ip") == LOOPBACK
    # Literally this address: "${BIND:-127.0.0.1}:…" is one .env line away from the network.
    return isinstance(port, str) and port.startswith(f"{LOOPBACK}:")


def exposed(path: Path) -> list[str]:
    """`service: port` for every port the file publishes beyond loopback."""
    doc = yaml.load(path.read_text(encoding="utf-8"), Loader=_ComposeLoader) or {}  # noqa: S506 — a SafeLoader
    return [
        f"{name}: {port}"
        for name, service in sorted((doc.get("services") or {}).items())
        for port in (service or {}).get("ports") or []
        if not on_loopback(port)
    ]


def check(root: Path, lan_overlays: dict[str, str]) -> tuple[list[str], list[str]]:
    """(failures, notes) for docker-compose.yml, compose/*.yml and compose/overrides/*.yml under `root`."""
    failures: list[str] = []
    notes: list[str] = []
    files = [root / "docker-compose.yml", *sorted((root / "compose").rglob("*.yml"))]
    for path in files:
        rel = path.relative_to(root).as_posix()
        found = exposed(path)
        if rel not in lan_overlays:
            failures += [f"{rel}: {f} is not bound to {LOOPBACK}" for f in found]
        elif found:
            notes.append(f"{rel}: {len(found)} port(s) open by design: {lan_overlays[rel]}")
    for rel in lan_overlays:
        if not (root / rel).is_file() or not exposed(root / rel):
            failures.append(f"{rel} opens no port any more: remove it from LAN_OVERLAYS")
    return failures, notes


def main(argv: list[str]) -> int:
    root = Path(argv[0]).resolve() if argv else Path(__file__).resolve().parent.parent
    failures, notes = check(root, LAN_OVERLAYS)
    for note in notes:
        print(note)
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    if not failures:
        print(f"ok: every other port the compose files publish is bound to {LOOPBACK}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
