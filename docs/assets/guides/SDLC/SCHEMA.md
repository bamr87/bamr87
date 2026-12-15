---
schema: "0.1"
coverage: listed
---

# SCHEMA — SDLC

> Screenshots for the SDLC manual ([`docs/SDLC.md`](../../../SDLC.md)): GitHub pages and Harness Console pages, one viewport-tagged PNG each (constitution section 24).

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `README.md` | file | Caption index: what each image shows, when it was captured and how to take it again | required |
| `github-*--desktop.png` | pattern | A public GitHub page, captured signed out | |
| `console-*--desktop.png` | pattern | A Harness Console page, captured from a read-only review copy | |

## Placement

- New or re-captured image → `<surface>-<page>--<viewport>.png` here, with its row in `README.md` and its reference in `docs/SDLC.md` in the same commit.
- No image shows a token, a secret, a credential or private data.
