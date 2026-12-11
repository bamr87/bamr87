"""The one loader of `_data/fleet.yml` (ADR 0021 decision 3, ADR 0016 decision 6).

It reads through `yamlio` (one parse per version of the file) and `instance.py`
(the framework's defaults under the instance's overlay, ADR 0011), and it knows
which of those files each value came from. Validation happens when asked for,
never on load: a reader gets the file's values exactly as YAML reads them.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml

from .. import instance, yamlio
from . import schema

ABSENT = object()
DEFAULT, FRAMEWORK, OVERLAY, MERGED = "model default", "framework file", "instance overlay", "framework file + instance overlay"


@dataclass(frozen=True)
class Problem:
    level: str      # error: the value is wrong · warn: no model knows the key
    path: str       # the dotted key, as fleet.yml spells it
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


def dig(node: Any, key: str) -> Any:
    """The value at a dotted key, or ABSENT."""
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return ABSENT
        node = node[part]
    return node


class Settings:
    """`fleet.yml` as one instance sees it: values, where each came from, and what is wrong with them."""

    def __init__(self, values: dict, layers: list[tuple[str, dict]], unreadable: tuple[Problem, ...] = ()):
        self.values = values
        self._layers = layers           # (source name, document), lowest first
        self._unreadable = unreadable   # a file that is absent or does not parse

    def get(self, key: str, default: Any = ABSENT) -> Any:
        """The value at a dotted key: the file's, else `default`, else the model's default, else None."""
        value = dig(self.values, key)
        if value is not ABSENT:
            return value
        if default is not ABSENT:
            return default
        return (schema.find(key) or {}).get("default")

    def source(self, key: str) -> str | None:
        """Which file a value came from, `model default` when none sets it, None when nothing does."""
        named = [(name, value) for name, doc in self._layers if (value := dig(doc, key)) is not ABSENT]
        if not named:
            return DEFAULT if "default" in (schema.find(key) or {}) else None
        if len(named) > 1:
            (_, under), (_, over) = named[-2:]
            if isinstance(under, dict) and isinstance(over, dict):
                return MERGED
            if over is None:             # an empty key in an overlay does not unset the default
                return named[-2][0]
        return named[-1][0]

    @cached_property
    def _checked(self) -> tuple[Any, list[Problem]]:
        from . import models  # noqa: PLC0415 - only validation needs pydantic

        return models.check(self.values)

    def typed(self):
        """The values as `models.FleetSettings`. Raises ValueError naming the first problem when they are invalid."""
        model, problems = self._checked
        if model is None:
            raise ValueError(str(problems[0]))
        return model

    def problems(self) -> list[Problem]:
        """Every unreadable file, invalid value and unknown key, errors first."""
        if self._unreadable:
            return list(self._unreadable)
        return sorted(self._checked[1], key=lambda p: (p.level != "error", p.path))


def _read(path: Path) -> tuple[dict, Problem | None]:
    try:
        doc = yamlio.load(path)
    except OSError as e:
        return {}, Problem("error", str(path), f"cannot be read ({e.strerror or e})")
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        return {}, Problem("error", str(path), f"is not valid YAML ({' '.join(str(e).split())})")
    if not isinstance(doc, dict):
        return {}, Problem("error", str(path), "is not a map of settings")
    return doc, None


# The settings file, relative to an instance's root: what a finding, a link or
# a doc names when it sends a person to edit it. Only this package reads it.
FILE = "_data/fleet.yml"


def default(key: str) -> Any:
    """The committed schema's default for a dotted key, None when it declares none: a
    reader's fallback, for one that merges the file's map over the default's."""
    return (schema.find(key) or {}).get("default")


def load(inst: Path | None = None, *, path: Path | None = None) -> Settings:
    """The settings of the instance shown (`FLEET_HOME`, else this checkout), or of the one at `inst`.

    `path` reads that one file as it is, with nothing under it: what an editor
    of the file shows, and what a test points at a fixture."""
    if path is not None:
        doc, problem = _read(Path(path))
        return Settings(doc, [(FRAMEWORK, doc)], (problem,) if problem else ())
    inst = (inst or instance.root()).resolve()
    own, own_problem = _read(inst / FILE)
    if instance.is_framework(inst):
        return Settings(own, [(FRAMEWORK, own)], (own_problem,) if own_problem else ())
    full, full_problem = _read(instance.FRAMEWORK / FILE)
    defaults = instance.framework_defaults(full)
    return Settings(instance.merge(defaults, own), [(FRAMEWORK, defaults), (OVERLAY, own)],
                    tuple(p for p in (full_problem, own_problem) if p))
