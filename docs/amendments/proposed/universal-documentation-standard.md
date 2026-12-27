<!-- kit: governance v0.1.0 -->

# NEW — Universal documentation standard: pandoc-forge is the core documentation repo for the fleet

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-26
- **Proposed by:** Grok Bot, at Amr's request on 2026-12-26: "I need another epic and amendment surrounding documentation. it should be self explanatory, but it needs to be enforced, reviewed, optimized, embedded, chunked, indexed, automated, aligned, complete, accurate, extensible, embedded, informative, MCP enabled, universal, convertible, versioned, audit-able, governing, consistent, referenced, etc." He then directed: "make pandoc the main/core repo for this".
- **Ratified by:**
- **Affects:** constitution § 40 (new); PRD and feature ids: none
- **Supersedes:** none (extends § 14, § 16.3 and § 24 and the UPS-DOC rules in [`docs/specs/DOCS.md`](../../specs/DOCS.md); revives the closed, unmerged proposal [PR #1348](https://github.com/bamr87/bamr87/pull/1348) inside this standard)
- **Related:** epic [#1453](https://github.com/bamr87/bamr87/issues/1453) (project plan and phased backlog DOC-01 to DOC-25); epic [#1415](https://github.com/bamr87/bamr87/issues/1415) (dynamic, illustrated documentation and context integrity) and its draft [PR #1416](https://github.com/bamr87/bamr87/pull/1416); pandoc-forge epic [#1333](https://github.com/bamr87/bamr87/issues/1333) (closed as not planned); [#1450](https://github.com/bamr87/bamr87/issues/1450) and [PR #1451](https://github.com/bamr87/bamr87/pull/1451) (zer0-mistakes master theme repo, § 38); draft [PR #1452](https://github.com/bamr87/bamr87/pull/1452) (demo foundation, § 39); constitution § 8, § 10.8, § 14, § 15, § 16, § 24, § 25, § 26, § 36.4, § 36.6

## Context

The fleet already has documentation rules, but no single home for the documentation framework and no rule that makes documentation retrievable by agents with citations:

- [`docs/specs/DOCS.md`](../../specs/DOCS.md) (UPS-DOC) says each fact has one home, every document has one H1 and a one-sentence summary, `docs/README.md` is a generated index, and derivable reference is generated. § 14 publishes every repo's docs on GitHub Pages with the zer0 theme. § 16.3 asks for `llms.txt`. § 24 asks for visuals in guides.
- [bamr87/pandoc-forge](https://github.com/bamr87/pandoc-forge) (MIT) was built on 2026-12-16 as the universal, pluggable document I/O layer: pandoc profiles (`generic`, `jekyll-zer0`, `django-docs`, `harness-docs`, `slides-revealjs`, `print-pdf-typst`), Lua filters, a plugin manifest with a JSON Schema, a core library, a CLI, a GitHub Action and a VS Code extension. Its governance amendment, PR #1348, was closed unmerged in the 2026-12-18 backlog reset, and pandoc-forge is not a hub submodule today.
- [#1415](https://github.com/bamr87/bamr87/issues/1415) asks for generated, dynamic, illustrated documentation and automated context-integrity checks, reusing the `bamr87/README` context engine. Its draft PR #1416 changes no files. No amendment for it exists.
- There is no repository named `bamr87/pandoc`. The pandoc repository is `bamr87/pandoc-forge`, so this record names `bamr87/pandoc-forge` as the core repo Amr asked for.

## Build, align, and reuse review (§ 10.8)

Internal reuse comes first. Licenses were read from GitHub on 2026-12-26.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| [bamr87/pandoc-forge](https://github.com/bamr87/pandoc-forge): profiles, Lua filters, plugin API, core, CLI, Action, VS Code extension, golden tests | MIT | Reuse and extend | Already the fleet's pandoc layer. It becomes the core documentation repo. No new repository (§ 22, § 36.6). |
| [Pandoc](https://github.com/jgm/pandoc) | GPL-2.0 | Adopt (external process) | Reads and writes Markdown, HTML, PDF, DOCX, EPUB, slides and a JSON AST. pandoc-forge calls it as a separate process and does not vendor it. |
| YAML front matter and [JSON Schema](https://json-schema.org/) | specifications | Adopt | Machine-validated document metadata: id, title, description, type, version, status, owner, source, PRD and feature references, last verified commit. |
| Hub UPS-DOC rules, `tools/docs_index.py`, `tools/link_check.py`, `tools/guides_visual_lint.py`, `tools/governance_lint.py`, and `markdownlint` in the lint kit | hub | Reuse | Existing documentation rules and checks. The shared CI kit wraps them. |
| `bamr87/README` context engine, freshness report, docs survey and MCP server | fleet | Reuse and align | The existing aggregated fleet corpus and documentation review. |
| [markdownlint](https://github.com/DavidAnson/markdownlint) | MIT | Adopt | Already in the lint kit (§ 36.5). |
| [lychee](https://github.com/lycheeverse/lychee) | Apache-2.0 | Adopt | Link checking, beside the hub's `tools/link_check.py`. |
| [Mermaid](https://github.com/mermaid-js/mermaid) | MIT | Adopt | Inline diagrams; pandoc-forge already passes Mermaid through. |
| [mingrammer/diagrams](https://github.com/mingrammer/diagrams) | MIT | Adopt | Architecture diagrams rendered to SVG in CI from checked-in sources (starred in the Shoot for the Stars catalog). |
| [llms.txt](https://llmstxt.org/) | proposal | Align | § 16.3 already requires `llms.txt`; add generated `llms-full.txt`. |
| Existing XE Qdrant and Elasticsearch | Apache-2.0 / Elastic license | Reuse | Hybrid vector and keyword index with no new datastore on XE. |
| Model Context Protocol | specification | Align | A read-only Docs MCP server, registered under § 25. |
| `bamr87/arch` pattern: one contract in git, CLI and read-only MCP on one core, generated-file guards, drift | MIT | Align | The integration model for the core repo. |
| `bamr87/zer0-mistakes` theme, tokens and consumer manifest (`_data/consumers.yml`) | MIT | Align and reuse | Styling for rendered docs (§ 14), and the pinned-consumer pattern for rollout. |
| A new documentation repository or a second docs platform | — | Build: rejected | § 36.6 (one home per concern) and the § 22 repository cap. |

Custom code still needed: the front-matter schema and taxonomy, the doc-id and cross-reference registry, the deterministic chunker, the index feed, the read-only Docs MCP server, and the glue that runs the existing checks as one kit. All of it lives in pandoc-forge or the hub's shared workflows.

## Amendment

Add constitution § 40:

> ## 40. Universal documentation standard
>
> _(amendment `universal-documentation-standard`)_
>
> 1. **One home** — `bamr87/pandoc-forge` is the core documentation framework repository for the fleet, as `bamr87/zer0-mistakes` is the master theme repo for UI/UX and `bamr87/arch` is the core repo for architecture. It owns the canonical document contract (the document taxonomy, the front-matter schema, stable document ids and the cross-reference registry), the Pandoc profiles, Lua filters and templates, the chunker, the index feed, the read-only Docs MCP server and the shared documentation CI kit. Every other repository writes documentation that follows that contract and consumes the kit at a pinned version. A repository may extend the contract and does not fork it.
> 2. **Universal source and conversion contract** — the source of every document is Markdown with YAML front matter that validates against the pandoc-forge front-matter schema. Each document has one H1, a one-sentence summary, a document type from the taxonomy, and declared references to the source files, PRD requirements, feature ids, constitution sections and ADRs it depends on (`docs/specs/DOCS.md`, UPS-DOC). Pandoc profiles convert the same source to HTML, PDF, DOCX, EPUB, slides, Jekyll pages on the zer0 theme, plain text and `llms.txt` / `llms-full.txt`. Diagrams are code: Mermaid inline, and `mingrammer/diagrams` or Mermaid sources rendered in CI. Rendered output uses the `bamr87/zer0-mistakes` theme and tokens (§ 14). New formats, filters, templates and checks are added through the pandoc-forge plugin manifest, each with a golden test. Pandoc runs as an external process and is not vendored.
> 3. **AI-native indexing and MCP contract** — a deterministic, heading-aware chunker splits documents along the Pandoc AST, so the same commit gives the same chunks. Every chunk records its repository, path, commit SHA, document version and section anchor. Chunks are embedded with local models on XE and indexed in the existing XE Qdrant and Elasticsearch stores, with no new datastore. `llms.txt` and `llms-full.txt` are generated for discovery (§ 16.3). A read-only Docs MCP server, registered under § 25 and reached only through the harness console or loopback, returns versioned chunks with those citations. Documents excluded from the public site (`site: exclude`, § 14.2) and secrets are never indexed or served.
> 4. **Enforcement, review, versioning and auditability** — a shared CI kit checks Markdown style (`markdownlint`), links (`tools/link_check.py`, lychee), front-matter schema, broken cross-references, generated-reference staleness, source changes whose documents were not updated or re-verified, required documents for the repository type, and guide visuals (`tools/guides_visual_lint.py`, § 24). Pull requests that change documentation are reviewed against a documentation checklist under § 12 and § 19. Git history is the version record and the audit trail: front matter records the document version and the last verified commit, and the index records the commit it was built from. Checks are warn-only for a repository until that repository's adoption pull request lands, then a hard failure for that repository.
> 5. **Governance alignment** — this standard converges the dynamic, illustrated documentation and context-integrity requirements of epic [#1415](https://github.com/bamr87/bamr87/issues/1415) and the pandoc-forge document I/O layer (epic [#1333](https://github.com/bamr87/bamr87/issues/1333), closed proposal PR #1348) under one standard and one core repository. It keeps § 8 (amendments), § 10.8 (build, align, and reuse), § 14, § 15, § 16, § 24 and § 25 as they are, and it follows § 38 (the zer0-mistakes design system) for rendered styling once § 38 is ratified.
> 6. **Rollout** — Claude Code implements this after ratification (§ 26), following the epic [#1453](https://github.com/bamr87/bamr87/issues/1453): the contract and schema, conversion profiles and templates, chunking, indexing and the Docs MCP server, the CI kit, and fleet rollout. This amendment's pull request adds none of them. Nothing on the maintainer's machines or on XE changes until he approves that deploy (§ 10.5).

Section numbering: § 34 stays unused (reserved by the draft Django amendment, per amendment 0042). § 38 is claimed by open PR #1451 (UI/UX design system), and § 39 is claimed by open draft PR #1452 (demo foundation). § 40 is the next free section that collides with neither. If #1451 or #1452 closes unmerged, the section can be renumbered before this pull request is merged.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-26. Following the `build-align-reuse` precedent (#1437), `ai-contributor-attribution` (#1447) and `ui-ux-design-system` (#1451), this pull request adds the slug `universal-documentation-standard` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision. If he would rather wait for the freeze to end, the pull request can stay open or be closed and refiled after 2027-01-31.

## Consequences

- Documentation has one framework home, `bamr87/pandoc-forge`, for every repository and framework.
- Documents share one source contract and convert to every published format from that source.
- Agents retrieve documentation as cited, versioned chunks through a read-only MCP server over the existing XE index.
- Documentation checks, review, versioning and audit use git and CI that the fleet already runs.
- #1415 and the pandoc-forge work are converged, not duplicated. Closing or re-scoping #1415 and draft PR #1416 is Amr's call.
- Follow-up, after ratification and executed by Claude Code (§ 26): epic #1453, phases 0 to 4. This pull request does not change pandoc-forge, workflows, indexes, MCP servers or labels.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
