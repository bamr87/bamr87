### Added

- The settings models (ADR 0021 S1): twelve sections of `_data/fleet.yml` declared once in `tools/fleetcore/settings/`, one loader that says which file each value came from, and `tools/dash config validate`, `explain <key>` and `schema`. `schemas/settings/fleet.schema.json` is generated from them, gives VS Code completion on `fleet.yml`, and is held fresh by drift check (u).
- `tools/architecture.py` counts the modules that read `_data/fleet.yml` past that loader; a new one fails the check.

### Changed

- The console's Config page builds its sections and fields from the models instead of a hand-kept list. What it shows and accepts is unchanged.
- `pydantic` is a declared dependency of dash-gen.
