// The hub's documentation, as the Docs page reads it (tools/console/hub_docs.py,
// schema hub-docs/v1). Kept apart from types.ts, which is held under a size
// ledger (_data/architecture.yml).
//
//   GET /api/docs             every document, grouped by folder and section, the images they may show,
//                             and the state of the generated API reference
//   GET /api/docs/<address>   one document: a written one's Markdown, or a page Sphinx built as HTML
//
// Both are in the public snapshot too (snapshot.py hub_documents), so the page
// reads the same documents from a console and from GitHub Pages.

/** Markdown (a written document, or the HTTP reference generated from OpenAPI) or HTML (a page Sphinx built). */
export type DocFormat = 'markdown' | 'html';

/** One document as the index lists it. */
export interface DocMeta {
  /** A written document's path without `.md` (a leading dot spelled `_`), or api/…: the page is /documentation/<address>. */
  address: string;
  /** The repository file it is, or for a generated page the source it documents (docs/HARNESS-OPS.md, tools/fleetcore/apps.py). */
  path: string;
  title: string;
  /** Its own summary line (front-matter description, or the `>` under its H1; a module's docstring), as plain text. */
  summary: string;
  words: number;
  format: DocFormat;
}

/** A folder of documents, titled by its overview (its README, or the generated page named like it) when it has one. */
export interface DocGroup {
  /** '' for the repository root, else the folder with a trailing slash (docs/adr/, api/python/tools/). */
  dir: string;
  /** Which kind of documentation it is (DocsIndex.sections). */
  section: string;
  title: string;
  summary: string;
  /** The address of the folder's overview, when it has one. */
  readme: string | null;
  docs: DocMeta[];
}

export interface DocSection {
  name: string;
  count: number;
}

export interface ReferenceState {
  python:
    | { present: false; hint: string }
    | {
        present: true;
        built_at: string;
        commit: string;
        sphinx: string;
        autoapi: string;
        modules: number;
        pages: number;
        warnings: number;
      };
  http: { present: boolean; source: string };
}

export interface DocsIndex {
  schema: 'hub-docs/v1';
  repo: string;
  roots: string[];
  count: number;
  sections: DocSection[];
  groups: DocGroup[];
  /** Image files a written document shows, by repository path: served at /doc-assets/<path>. */
  images: string[];
  /** [width, height] of each image whose header says it, so its room is kept before it loads. */
  image_sizes: Record<string, [number, number]>;
  reference: ReferenceState;
}

export interface HubDoc extends DocMeta {
  schema: 'hub-docs/v1';
  repo: string;
  dir: string;
  section: string;
  /** The document's text when `format` is markdown. */
  markdown?: string;
  /** The page's body when `format` is html: Sphinx's output, its links already the Docs page's routes. */
  html?: string;
}
