---
schema: "0.1"
coverage: listed
---

# SCHEMA — docs

> Operator documentation for the dash machinery — how the hub, gates, and fleet workflows are meant to be run.

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `*.md` | pattern | One UPPERCASE-TOPIC.md per concern; README.md is the index | required |
| `agentic-patterns/` | dir | Fleet map of Gulli's *Agentic Design Patterns* — one evidence-rated `patterns/NN-slug.md` page per chapter + `patterns.json` index | |
| `adr/` | dir | Architecture Decision Records — `NNNN-slug.md` + a README index (UPS-WORK-04, decision D2); the hub's `.github/sdlc.yml` names it as `adr_path` | required |
| `amendments/` | dir | Constitution amendment log — append-only `NNNN-slug.md` records (Status, Date, Ratified by, Affects) + README index; `constitution.md` changes only through it (UPS-WORK-16, templates/governance/) | required |
| `assets/` | dir | Static assets for docs; assets/guides holds visual evidence for tutorials and setup docs (constitution section 24) | |
| `changelog.d/` | dir | Pending changelog entries — one Keep a Changelog fragment per file, folded into `CHANGELOG.md` at merge (amendment 0002) | |
| `consolidation.d/` | dir | One permanent record per repository added, absorbed or retired, `YYYY-MM-DD-<slug>.md`; the story is in `CONSOLIDATION.md` | |
| `diagrams/` | dir | Harness + loop illustrations: archify JSON IR and the delivered HTML (tools/render-diagrams.sh) | required |
| `features/` | dir | The hub's own feature index (`features/v1`): what the dash does for a user, where it lives, what proves it — aggregated fleet-wide by `dash features fleet` (docs/VERIFICATION.md) | required |
| `demo/` | dir | The hub's end-to-end demo (constitution § 39, DEMO.md): the manifest `demo.yml`, and the tour and pictures its sandbox recording leaves; the record is `_data/demo.json` | required |
| `prd/` | dir | Sub-PRDs — one `TOPIC.md` per feature area that needs more detail than the root `PRD.md`; requirement ids stay owned by the root `PRD.md` (Draft/proposed until shipped) | |
| `research/` | dir | Dated research reports from Researcher — `YYYY-MM-DD-slug.md` reviews, source packs, briefs and deep dives, with a README index | |
| `specs/` | dir | The Universal Project Standard: requirement specs every fleet repo is built to (twin: `_data/specs.yml`, generated) | required |

## Placement

- New machinery doc → `UPPERCASE-TOPIC.md` here; project-specific docs live in the project's own repo.
- New research report → `research/YYYY-MM-DD-slug.md`, plus a row in `research/README.md`.
- New fleet-wide requirement → a row in `specs/<AREA>.md`; new dash surface → `features/features.d/<slug>.yml`; public-interface change → `changelog.d/<slug>.md`; repository added, absorbed or retired → `consolidation.d/YYYY-MM-DD-<slug>.md`; new harness diagram → `diagrams/<name>.<type>.json`. Each folder's own `SCHEMA.md` has the rule.
