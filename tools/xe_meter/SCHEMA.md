---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/xe_meter

> The hourly xe meter: the x870e node's host, containers and local-model tokens priced like a cloud invoice. Entry point `python3 tools/xe_meter/meter.py`; the console reads it at `GET /api/xe/meter`; doc `docs/OBSERVABILITY.md`.

## Conventions

- Python 3.12, stdlib only, so the host's bare `python3` runs it from a user timer.
- Reports are written to the checkout's gitignored `.fleet/xe-meter/`, never into the tree.
- Every network or subprocess read is best-effort: a missing source empties its part of the report and never fails the hour.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | How to run the meter, what it reads, and its limits | required |
| `__init__.py` | file | Package marker, so the console imports `xe_meter.meter` | required |
| `meter.py` | file | Measure the hour, price it from `prices.json`, write the JSON and Markdown report; `current()` is the console's read | required |
| `prices.json` | file | AWS, Azure, GCP and model-vendor list prices, each with the date it was quoted | required |
| `test_meter.py` | file | Offline tests: the log window, the token count and the price card | required |

## Placement

- A new input or price line goes in `meter.py` and `prices.json`; its test goes in `test_meter.py`.

## Forbidden

- Committing a report, or reading anything from a request log beyond the token timing lines.
