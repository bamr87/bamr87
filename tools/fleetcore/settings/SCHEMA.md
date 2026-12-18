---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/fleetcore/settings

> Every setting of `_data/fleet.yml` declared once as a typed model, the one loader that reads the file, and the JSON Schema generated from the models (ADR 0021, docs/SETTINGS.md).

## Conventions

- Only `models.py` imports pydantic. Everything that reads a value or lists a field works with PyYAML alone, from the committed schema.
- A model's default is what the reader falls back to when the key is absent, not a copy of the file's value.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `__init__.py` | file | The package's interface: `load()`, `Settings`, `Problem`, `sections()`, `PATTERNS` | required |
| `models.py` | file | One pydantic model per section: type, default, help, limits, and whether the console may edit it (`x-edit`); `check()` validates and names each problem by its field path | required |
| `load.py` | file | `load()`: the file through `yamlio`, the framework's defaults under the instance's overlay through `instance.py`, and which of them each value came from; `FILE`, the file's path from an instance's root, for what names it to a person | required |
| `schema.py` | file | The generated schema written from the models, and everything read back from it: the console's sections and one setting's declaration | required |
| `__main__.py` | file | `tools/dash config validate`, `schema` and `explain` | required |

## Placement

- A new setting → a field in its section's model, then `tools/dash config schema --write`; the console offers it only when the model marks it `x-edit: console` (add it to the table in `tools/test_fleetcore_settings.py`).
- A section of `fleet.yml` with no model yet → a model in `models.py` and a field on `FleetSettings`.
- A setting read from the environment → `runtime.py` (ADR 0021 S2), not here yet.

## Forbidden

- No write to `_data/fleet.yml`. `schema --write` writes the generated schema and nothing else.
- No secret value: `fleet.yml` names credentials and never holds one.
