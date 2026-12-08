# test

How the hub is proven (kit: `templates/verify/`, standard: [`docs/VERIFICATION.md`](../docs/VERIFICATION.md)).

- [`verify/`](verify/README.md) — the run config, the user scenarios and the Playwright runner.
- [`evals/`](evals/README.md) — the agent eval sets, run by `tools/evals.py` ([`docs/EVALS.md`](../docs/EVALS.md)).
- `evidence/<scenario id>/` — one bundle per user scenario: a screenshot per viewport, `report.json`, and a README saying what each image proves. Linked from `docs/features/features.yml`.

Unit tests for the hub's own tooling live beside the modules (`.github/scripts/dash-gen/test_*.py`, `tools/test_*.py`, `tools/console/test_*.py`), not here. Regenerate evidence with `tools/dash verify`; never hand-edit a screenshot.
