---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/jev/value

> The hub's side of `jevv`, the advisory value layer (constitution § 35, ADR 0036): what each agent loop achieved over a period and what one accepted result cost ([docs/JEV.md](../../../docs/JEV.md#what-each-loop-is-worth)).

## Conventions

- Reads committed records and the local lake, and writes nothing. An unknown is named and is never zero (§ 35.4).
- Passes `mypy --strict` with no ignores (`tools/test_jev_typed.py`).

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `__init__.py` | file | Package marker | required |
| `evaluate.py` | file | `loop-evaluation/v1`: outcomes from `tools/fleetcore/learn.py` joined with the spend in `_data/ai_usage.yml` and its git history; the document the CLI and `GET /api/jevv/loops` serve | required |

## Placement

- A new source of outcomes or spend → `evaluate.py`, with a case in `tools/test_jev_value.py`. A rule about what counts as an outcome → `tools/fleetcore/learn.py`, so every surface agrees.
- The vendored valuation library → `_vendor/jevv/` with its `VENDOR.json` (§ 35.3), a row here in the same pull request.

## Forbidden

- No import of a network client, `tools/jev/typed/` or any other module that can call a model (§ 35.7).
- No valuation arithmetic: it is written once, in the `jevv` library (§ 35.2).
- No write to a switch, a label, a budget, a queue or the Fleet project (§ 35.1).
