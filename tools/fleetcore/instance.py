"""Two roots: where the framework is read from, and whose data it shows (ADR 0011 decision 1).

The **framework root** is this checkout: the tools, the standard, the kits.
The **instance root** is the control plane that owns a set of repos: its
registry, its settings overlay, its identity and its snapshots. `FLEET_HOME`
names it (identity.home()); with none, the instance is this checkout and
nothing changes.

A surface that shows an instance reads its data through `data_path()` /
`load()`:

  instance data     everything under `_data/` that is not framework data —
                    `projects.yml`, `profile.yml`, the committed snapshots.
                    Read from the instance ONLY: a file the instance does not
                    have is absent, never borrowed from this checkout, so one
                    owner's console cannot show another owner's fleet.
  framework data    the standard and the catalogs the framework ships
                    (FRAMEWORK_DATA): read from this checkout.
  settings          `_data/fleet.yml`: the framework's defaults with the
                    instance blocks removed, then the instance's own file laid
                    over them (decision 3, defaults plus an overlay). Until
                    phase P3 splits the file, the defaults are this checkout's
                    fleet.yml.

Standard library + PyYAML. Read-only.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from . import identity as fid

FRAMEWORK = Path(__file__).resolve().parents[2]

# What the framework ships under _data/: read from this checkout whichever
# instance is shown. Anything not listed is the instance's.
FRAMEWORK_DATA = frozenset({
    "specs.yml", "standards.yml", "checks.yml", "health_thresholds.yml", "architecture.yml",
    "literal_owners.yml", "skills.yml", "scripts.yml", "templates.yml", "voices",
})

# The settings blocks that belong to an instance (decision 3: the hub, per-repo
# switches, nodes, content sites, API-key workspaces). Under another instance
# they come from its overlay only, never from this checkout's defaults.
OVERLAY_KEYS = ("hub", "switches", "nodes", "content", "api_keys", "variable_overrides", "image_overrides")


def root(env: dict | None = None) -> Path:
    """The instance root: FLEET_HOME, else this checkout."""
    return fid.home(env if env is not None else os.environ).resolve()


def is_framework(inst: Path | None = None) -> bool:
    """True when the instance shown is this checkout itself (today's layout)."""
    return (inst or root()).resolve() == FRAMEWORK


def data_path(name: str, inst: Path | None = None) -> Path:
    """Where `_data/<name>` is read from for the instance shown."""
    inst = (inst or root()).resolve()
    first = name.split("/", 1)[0]
    base = FRAMEWORK if first in FRAMEWORK_DATA else inst
    return base / "_data" / name


def _yaml(path: Path) -> Any:
    if not path.is_file():
        return None
    import yaml
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None


def _merge(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = _merge(base.get(k), v) if k in base else v
        return out
    return over if over is not None else base


def settings(inst: Path | None = None) -> dict:
    """`_data/fleet.yml` as the instance sees it: defaults, then its overlay."""
    inst = (inst or root()).resolve()
    own = _yaml(inst / "_data" / "fleet.yml")
    own = own if isinstance(own, dict) else {}
    if is_framework(inst):
        return own
    defaults = _yaml(FRAMEWORK / "_data" / "fleet.yml")
    defaults = {k: v for k, v in (defaults or {}).items() if k not in OVERLAY_KEYS} if isinstance(defaults, dict) else {}
    return _merge(defaults, own)


def settings_for(data: Path, inst: Path) -> dict:
    """fleet.yml for a surface reading `data` while showing `inst`: merged when `data`
    is that instance's own `_data/`, the file as it is otherwise (this checkout, or
    a test that points a surface at a fixture directory)."""
    data, inst = Path(data), Path(inst).resolve()
    if is_framework(inst) or data.resolve() != inst / "_data":
        doc = _yaml(data / "fleet.yml")
        return doc if isinstance(doc, dict) else {}
    return settings(inst)


def load(name: str, inst: Path | None = None) -> Any:
    """One `_data/` document for the instance shown (fleet.yml merged)."""
    if name == "fleet.yml":
        return settings(inst)
    return _yaml(data_path(name, inst))


def identity(inst: Path | None = None) -> fid.Identity:
    """The instance's identity, from its merged settings (no environment fallback:
    a console shows the same answer wherever it runs, like graph.py)."""
    return fid.from_settings(settings(inst))


def describe(inst: Path | None = None) -> dict:
    """What a surface says about the instance it shows (`/api/instance`)."""
    inst = (inst or root()).resolve()
    ident = identity(inst)
    return {"schema": "fleet-instance/v1", "root": str(inst), "framework": str(FRAMEWORK),
            "is_framework": is_framework(inst), "identity": ident.as_dict(),
            "title": f"{ident.owner or 'fleet'} Harness Console"}


class OtherInstance(PermissionError):
    """An operation that would act on this checkout's fleet while a surface shows another instance."""


# The console operations (tools/console OPS ids) that act on the instance shown.
# One joins when the tool it runs honours FLEET_HOME / --instance (ADR 0011 P2);
# any other would read or write this checkout's fleet from another owner's console.
INSTANCE_OPS: frozenset[str] = frozenset()


def check_operation(op_id: str, inst: Path | None = None, allowed: frozenset[str] = INSTANCE_OPS) -> None:
    """Refuse `op_id` under another instance unless it acts on that instance."""
    inst = (inst or root()).resolve()
    if not is_framework(inst) and op_id not in allowed:
        raise OtherInstance(
            f"'{op_id}' runs tools that read this checkout's fleet, not the instance this console shows "
            f"({inst}); it joins once its tool honours FLEET_HOME (ADR 0011 P2)")
