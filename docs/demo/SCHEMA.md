---
schema: "0.1"
coverage: listed
---

# SCHEMA — docs/demo

> The hub's end-to-end demo (constitution § 39, [docs/DEMO.md](../DEMO.md)): the manifest that tells it, and the tour and pictures its sandbox recording leaves. The record itself is `_data/demo.json`, which the site reads.

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `demo.yml` | file | The manifest: the foundations the hub is built on and the story, in chapters and scenes. The one file here that is written by hand | required |
| `README.md` | file | The tour: the whole recording as one document (`tools/dash demo render --write`) | required, generated |
| `media/` | dir | The recording's pictures, one per screenshot step and viewport, named by scenario (`tools/dash demo run --write`) | generated |

## Placement

- New foundation or scene → `demo.yml`, then record it: `tools/dash demo run --only <scene> --write`.
- New user scenario → `test/verify/scenarios/<slug>.yml`; the demo walks it by its `feature:` without a line here.

## Forbidden

- No hand edit of `README.md` or `media/`, and no picture that a scene did not take.
