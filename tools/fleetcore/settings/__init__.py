"""One settings framework for `_data/fleet.yml` (ADR 0021, docs/SETTINGS.md).

    from fleetcore import settings

    s = settings.load()                  the file as the instance shown sees it
    s.get("remediation.max_candidates")  one value, else the model's default
    s.source("remediation.max_candidates")   where that value came from
    s.problems()                         what is wrong with it, by field path
    s.typed().toolchain.node             the same, as pydantic models
    settings.FILE                        `_data/fleet.yml`: the file a finding sends a person to

Reading needs PyYAML alone. `problems()`, `typed()` and the schema generator
import `models.py`, which needs pydantic; nothing else here does, so a script
on a bare interpreter can still read a value.

    python3 -m fleetcore.settings validate | schema | explain <key>
"""
from __future__ import annotations

from .load import FILE, Problem, Settings, load
from .schema import PATTERNS, sections

__all__ = ["FILE", "PATTERNS", "Problem", "Settings", "load", "sections"]
