"""The generated JSON Schema of `_data/fleet.yml`: written from the models, read by everything else.

`schemas/settings/fleet.schema.json` is committed, and drift check (u) holds it
equal to `models.py`. Readers use the file, not the models, so the console's
field list (`sections()`), `dash config explain` and the editor's completion
need no pydantic. Only `generate()` imports the models.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from .. import yamlio

HUB = Path(__file__).resolve().parents[3]
SCHEMA_PATH = HUB / "schemas" / "settings" / "fleet.schema.json"

# What a one-line text setting may hold, by kind. The models validate with
# these and the console's editor checks a new value with the same ones.
PATTERNS = {
    "cron": r"^[\d*/,\-]{1,24}( +[\dA-Za-z*/,\-]{1,24}){4}$",
    "version": r"^[0-9][0-9A-Za-z.+\-]{0,31}$",
    "value": r"^[A-Za-z0-9._/@:+\- ]{1,120}$",
}


def generate() -> dict:
    """The schema the models describe now. Needs pydantic."""
    from .models import FleetSettings  # noqa: PLC0415 - the one import that needs pydantic

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": "Generated from tools/fleetcore/settings/models.py. Never edit it: tools/dash config schema --write",
        **_untitled(FleetSettings.model_json_schema()),
    }


def _untitled(node: Any, names: bool = False) -> Any:
    """Drop the titles pydantic derives from field and class names; a section's own title stays.

    `names` is True inside `properties` and `$defs`, where a key is a setting's
    or a model's name and never a keyword."""
    if isinstance(node, list):
        return [_untitled(v) for v in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "title" and not names and "x-docs" not in node:
            continue
        out[key] = _untitled(value, names=not names and key in ("properties", "$defs"))
    return out


def render(doc: dict) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def committed(path: Path = SCHEMA_PATH) -> dict:
    """The committed schema, parsed once per version of the file. Treat it as read-only."""
    return yamlio.cached(("settings-schema", str(path)), [path],
                         lambda: json.loads(Path(path).read_text(encoding="utf-8")))


def resolve(doc: dict, node: dict) -> dict:
    """A schema node with its `$ref` followed; keywords beside the reference win."""
    ref = node.get("$ref")
    if not ref:
        return node
    target: Any = doc
    for part in ref.removeprefix("#/").split("/"):
        target = target[part]
    return {**resolve(doc, target), **{k: v for k, v in node.items() if k != "$ref"}}


def find(key: str, doc: dict | None = None) -> dict | None:
    """The schema node a dotted key names, or None when no model covers it."""
    doc = doc or committed()
    node = doc
    for part in key.split("."):
        props = node.get("properties") or {}
        extra = node.get("additionalProperties")
        if part in props:
            node = resolve(doc, props[part])
        elif isinstance(extra, dict) and extra:
            node = resolve(doc, extra)
        else:
            return None
    return node


def _console_fields(doc: dict, node: dict, prefix: str = "") -> Iterator[tuple[str, dict]]:
    for name, child in (node.get("properties") or {}).items():
        child = resolve(doc, child)
        if child.get("x-edit") == "console":
            yield f"{prefix}{name}", {"kind": child["x-kind"], "help": child.get("description", ""),
                                      "choices": list(child["enum"]) if child.get("enum") else None}
        else:
            yield from _console_fields(doc, child, f"{prefix}{name}.")


def sections(doc: dict | None = None) -> list[dict]:
    """The sections the console may edit, in file order, each with its allowlist of fields.

    A field is on the list only when its model marks it `x-edit: console`."""
    doc = doc or committed()
    out = []
    for key, node in doc["properties"].items():
        node = resolve(doc, node)
        fields = dict(_console_fields(doc, node))
        if fields:
            out.append({"key": key, "title": node["title"], "doc": node["x-docs"],
                        "blurb": node["description"], "fields": fields})
    return out
