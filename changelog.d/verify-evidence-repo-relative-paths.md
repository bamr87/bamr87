### Fixed

- `fleet-verify.yml` (through `tools/features_index.py check`): an evidence `report.json` whose `file` or `screenshot(s)` value is absolute or climbs out of the repo is now an error, so a bundle copied in from a scratchpad can no longer commit a machine-local `../…/private/tmp/…` path. Verify kit 0.3.1's `runner.mjs` records such paths as `<evidence_dir>/<id>/<file>` (bamr87/bamr87#979).
