---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/tests

> localloop's offline tests, run by `python3 -m unittest` here and by `tools/test_localloop.py` in the hub's CI.

## Conventions

- No model server, no container, no network, under a second: a fake model and the fixture site stand in.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `__init__.py` | file | Makes the tests a package for discovery | required |
| `test_*.py` | pattern | Tests for one part each: the engine, a task, the screen |  |
| `fixtures/` | dir | A small stand-in for the lifehacker site; its layout mirrors the site's, not this pyramid | terminal |

## Placement

- New test → `test_<part>.py`; new fixture page → under `fixtures/site/`, laid out as on the site.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No test that needs the real lab or a model; those belong in a task's `selftest`.
