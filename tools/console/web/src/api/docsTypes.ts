// The hub's documentation, as the Docs page reads it (tools/console/hub_docs.py,
// schema hub-docs/v1). Kept apart from types.ts, which is held under a size
// ledger (_data/architecture.yml).
//
//   GET /api/docs             every document, grouped by folder, and the images they may show
//   GET /api/docs/<address>   one document with its Markdown; the address is its path without .md
//
// Both are in the public snapshot too (snapshot.py hub_documents), so the page
// reads the same documents from a console and from GitHub Pages.

/** One document as the index lists it. */
export interface DocMeta {
  /** The path without `.md`: the page is /documentation/<address>. */
  address: string;
  /** The repository path, e.g. docs/HARNESS-OPS.md. */
  path: string;
  title: string;
  /** Its own summary line (front-matter description, or the `>` under its H1), as plain text. */
  summary: string;
  words: number;
}

/** A folder of documents, titled by its README when it has one. */
export interface DocGroup {
  /** '' for the repository root, else the folder with a trailing slash (docs/adr/). */
  dir: string;
  title: string;
  summary: string;
  /** The address of the folder's README, when it has one. */
  readme: string | null;
  docs: DocMeta[];
}

export interface DocsIndex {
  schema: 'hub-docs/v1';
  repo: string;
  roots: string[];
  count: number;
  groups: DocGroup[];
  /** Image files under the doc roots, by repository path: served at /doc-assets/<path>. */
  images: string[];
  /** [width, height] of each image whose header says it, so its room is kept before it loads. */
  image_sizes: Record<string, [number, number]>;
}

export interface HubDoc extends DocMeta {
  schema: 'hub-docs/v1';
  repo: string;
  dir: string;
  markdown: string;
}
