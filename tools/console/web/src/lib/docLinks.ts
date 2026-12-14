// Where a link or an image inside a hub document goes, when the document is
// read in the page instead of on GitHub (the Docs page, tools/console/hub_docs.py).
//
// A document's links are written for GitHub: relative to the file, or to the
// repository root when they start with '/'. Each one is resolved to a
// repository path and then sent where the reader can follow it:
//
//   another document of the set   → its page here (/documentation/<address>#anchor)
//   a folder with a README listed → that README's page
//   an archify diagram            → the diagram file the site ships (/diagrams/<name>)
//   an image of the set           → the copy the site ships (/doc-assets/<path>)
//   anything else in the repo     → the file on GitHub (blob, or tree for a folder)
//   '#anchor'                     → a heading of this document (the Markdown component)
//   an absolute URL               → left alone (it opens in a new tab)
//
// Pure: no React, no fetch, so the rules are unit-tested (docLinks.test.ts).

export const DOCS_ROUTE = '/documentation';
const HUB = 'bamr87/bamr87';
const ORIGIN = 'https://repo.invalid/';
const IMAGE_RX = /\.(png|jpe?g|gif|svg|webp)$/i;

/**
 * docs/HARNESS-OPS.md → docs/HARNESS-OPS, .github/agents/x.md → _github/agents/x: a written document's address
 * (tools/console/hub_docs.py `address` is the same rule; a leading dot becomes `_` because the Pages upload
 * drops hidden folders).
 */
export const docAddress = (path: string): string => spellDots(path.replace(/\.md$/i, ''));

/** A leading dot in a folder or file name spelled `_`: the Pages upload drops hidden folders. */
const spellDots = (path: string): string =>
  path
    .split('/')
    .map((s) => (s.startsWith('.') && s !== '.' && s !== '..' ? `_${s.slice(1)}` : s))
    .join('/');

/** An image's URL under doc-assets/ (hub_docs.py asset_url_path is the same rule). */
export const assetUrlPath = (path: string): string => `doc-assets/${spellDots(path)}`;

/** An address → its page, each segment encoded. */
export const docRoute = (address: string, hash = ''): string =>
  `${DOCS_ROUTE}/${address.split('/').map(encodeURIComponent).join('/')}${hash}`;

/** The address in a page's path (the router's splat after /documentation/), or '' for the index. A repository path pasted in works too. */
export const addressOf = (splat: string): string =>
  docAddress(
    splat
      .replace(/^\/+|\/+$/g, '')
      .split('/')
      .map((s) => {
        try {
          return decodeURIComponent(s);
        } catch {
          return s;
        }
      })
      .join('/')
  );

/** A file of the hub on GitHub. A folder gets the tree view. */
export const githubUrl = (path: string, hash = '', folder = false): string =>
  `https://github.com/${HUB}/${folder ? 'tree' : 'blob'}/main/${path}${hash}`;

export interface DocContext {
  /** The repository path of the document the link is in (docs/SDLC.md). */
  from: string;
  /** Every address of the set. */
  addresses: ReadonlySet<string>;
  /** A folder ('docs/adr/') → the address of its README, for the folders that have one listed. */
  readmes: ReadonlyMap<string, string>;
  /** The image files the site ships, by repository path. */
  images: ReadonlySet<string>;
  /** [width, height] of an image, where known: set on the <img> so the page does not shift when it loads. */
  sizes?: ReadonlyMap<string, readonly [number, number]>;
  /** A file the site ships (the build's base path is added): asset() in the page. */
  asset: (path: string) => string;
}

export type Resolved =
  | { kind: 'doc'; to: string }
  | { kind: 'file'; url: string }
  | { kind: 'github'; url: string }
  | { kind: 'anchor'; id: string }
  | { kind: 'external' };

/** A relative or root-relative reference → [repository path, '#hash', ends with '/'], or null when it leaves the repository. */
export function repoPath(ref: string, from: string): [string, string, boolean] | null {
  if (/^[a-z][a-z0-9+.-]*:/i.test(ref) || ref.startsWith('//')) return null;
  let url: URL;
  try {
    url = new URL(ref, ORIGIN + from);
  } catch {
    return null;
  }
  if (url.origin !== new URL(ORIGIN).origin) return null;
  let path = url.pathname.slice(1);
  try {
    path = decodeURIComponent(path);
  } catch {
    /* keep it encoded */
  }
  return [path, url.hash, path === '' || path.endsWith('/')];
}

export function resolveLink(href: string, ctx: DocContext): Resolved {
  if (href.startsWith('#')) return { kind: 'anchor', id: decodeHash(href) };
  // A generated page links by the Docs page's own routes (the API reference: hub_docs, api_reference.py).
  if (href === DOCS_ROUTE || href.startsWith(`${DOCS_ROUTE}/`) || href.startsWith(`${DOCS_ROUTE}#`))
    return { kind: 'doc', to: href };
  const hit = repoPath(href, ctx.from);
  if (!hit) return { kind: 'external' };
  const [path, hash, folder] = hit;
  if (/\.md$/i.test(path) && ctx.addresses.has(docAddress(path))) {
    // A link to the document itself, anchor or not, stays on this page.
    if (path === ctx.from)
      return hash
        ? { kind: 'anchor', id: decodeHash(hash) }
        : { kind: 'doc', to: docRoute(docAddress(path)) };
    return { kind: 'doc', to: docRoute(docAddress(path), hash) };
  }
  const dir = path === '' ? '' : `${path.replace(/\/+$/, '')}/`;
  const readme = ctx.readmes.get(dir);
  if (readme && (folder || !/\.[A-Za-z0-9]+$/.test(path)))
    return { kind: 'doc', to: docRoute(readme, hash) };
  if (/^docs\/diagrams\/[a-z0-9-]+\.[a-z]+\.html$/.test(path))
    return { kind: 'file', url: ctx.asset(`diagrams/${path.slice('docs/diagrams/'.length)}`) };
  if (IMAGE_RX.test(path) && ctx.images.has(path))
    return { kind: 'file', url: ctx.asset(assetUrlPath(path)) };
  return { kind: 'github', url: githubUrl(path, hash, folder) };
}

/** An <img src> → the copy the site ships, or the file on GitHub to link to instead (the page loads images from its own origin only). */
export function resolveImage(
  src: string,
  ctx: DocContext
): { src: string; width?: number; height?: number } | { href: string | null } {
  const hit = repoPath(src, ctx.from);
  if (!hit) return { href: /^https?:\/\//i.test(src) ? src : null };
  const [path] = hit;
  if (!ctx.images.has(path)) return { href: githubUrl(path) };
  const size = ctx.sizes?.get(path);
  return size
    ? { src: ctx.asset(assetUrlPath(path)), width: size[0], height: size[1] }
    : { src: ctx.asset(assetUrlPath(path)) };
}

function decodeHash(hash: string): string {
  const raw = hash.replace(/^#/, '');
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

/**
 * A heading's anchor, the way GitHub makes it, so a link written for GitHub
 * (constitution.md#1-mission) lands on the same heading here: lower case, every
 * character that is not a letter, a number, a space, '-' or '_' dropped, each
 * space a '-'. `seen` numbers the repeats (-1, -2) as GitHub does.
 */
export function headingSlug(text: string, seen?: Map<string, number>): string {
  const base = text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}\s_-]/gu, '')
    .replace(/\s/g, '-');
  if (!seen) return base;
  const n = seen.get(base) ?? 0;
  seen.set(base, n + 1);
  return n ? `${base}-${n}` : base;
}

/** Read time at 200 words a minute, at least one. */
export const readMinutes = (words: number): number => Math.max(1, Math.round(words / 200));
