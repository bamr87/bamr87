// The Writing page's model: this site's own posts and the writing index
// (_data/writing.yml) as one set of shelves — one per publication, each with
// its featured piece — and one list of pieces, newest first. Pure, so the page
// only draws it (writingView.test.ts).
import type { SitePostMeta, WritingIndex, WritingMember } from '../api/types';

/** The shelf of this site's own posts. */
export const HUB = 'this-site';

export interface Piece {
  key: string;
  source: string;
  title: string;
  date: string | null;
  excerpt: string;
  minutes: number;
  /** A route inside the site (`internal`) or the article's own address. */
  href: string;
  internal: boolean;
  /** False: the source is published nowhere, so the link is the file on GitHub. */
  live: boolean;
  /** Where the link opens, as a reader names it: "this site", a host, or GitHub. */
  where: string;
  tags: string[];
  draft: boolean;
  member?: string;
}

export interface Shelf {
  id: string;
  label: string;
  owner: string;
  kind: string;
  blurb: string;
  home: string | null;
  repo: string | null;
  /** Everything the publication has published, not only what the index samples. */
  total: number;
  /** This site's unpublished posts, which only the local console lists. */
  drafts?: number;
  latest: string | null;
  featured: Piece | null;
  members: WritingMember[];
  error?: string;
}

export interface WritingModel {
  shelves: Shelf[];
  pieces: Piece[];
  /** Articles published across every shelf. */
  total: number;
  /** The GitHub accounts the publications live under, this site's first. */
  owners: string[];
  /** Articles found at more than one address and listed once. */
  copies: number;
}

export const minutesOf = (words: number) => Math.max(1, Math.round(words / 200));

export function whereOf(url: string): string {
  try {
    const host = new URL(url).hostname.replace(/^www\./, '');
    return host === 'github.com' ? 'GitHub' : host;
  } catch {
    return url;
  }
}

/** Newest first; an undated piece after every dated one. */
const byDate = (a: Piece, b: Piece) => (b.date ?? '').localeCompare(a.date ?? '');

export function writingModel(
  posts: SitePostMeta[],
  index: WritingIndex | null | undefined,
  hub: { label: string; owner: string; blurb: string },
  postHref: (slug: string) => string,
): WritingModel {
  const own: Piece[] = posts.map((p) => ({
    key: `${HUB}:${p.slug}`, source: HUB, title: p.title, date: p.date || null, excerpt: p.excerpt,
    minutes: minutesOf(p.words), href: postHref(p.slug), internal: true, live: true, where: 'this site',
    tags: p.tags, draft: p.draft,
  }));
  const published = own.filter((p) => !p.draft);
  const flagged = posts.findIndex((p) => p.featured && !p.draft);
  const hubShelf: Shelf = {
    id: HUB, label: hub.label, owner: hub.owner, kind: 'notes', blurb: hub.blurb, home: null, repo: null,
    total: published.length, drafts: own.length - published.length, latest: published[0]?.date ?? null,
    featured: (flagged >= 0 ? own[flagged] : published[0]) ?? own[0] ?? null, members: [],
  };

  const pieces: Piece[] = (index?.articles ?? []).map((a) => ({
    key: a.id, source: a.source, title: a.title, date: a.date ?? null, excerpt: a.excerpt ?? '',
    minutes: minutesOf(a.words), href: a.url, internal: false, live: a.live, where: whereOf(a.url),
    tags: a.tags ?? [], draft: false, member: a.member,
  }));
  const byKey = new Map(pieces.map((p) => [p.key, p]));
  const shelves: Shelf[] = [hubShelf, ...(index?.sources ?? []).map((s) => ({
    id: s.id, label: s.label, owner: s.owner, kind: s.kind, blurb: s.blurb, home: s.home, repo: s.repo,
    total: s.articles, latest: s.latest, featured: (s.featured && byKey.get(s.featured)) || null,
    members: s.members ?? [], error: s.error,
  }))].filter((s) => s.total > 0 || s.featured);

  return {
    shelves,
    pieces: [...own, ...pieces].sort(byDate),
    total: shelves.reduce((n, s) => n + s.total, 0),
    owners: [...new Set(shelves.map((s) => s.owner).filter(Boolean))],
    copies: index?.duplicates?.length ?? 0,
  };
}

/** The pieces one publication filter and one search leave. */
export function filterPieces(pieces: Piece[], source: string | null, q: string): Piece[] {
  const needle = q.trim().toLowerCase();
  return pieces.filter((p) => (!source || p.source === source)
    && (!needle || `${p.title} ${p.excerpt} ${p.tags.join(' ')} ${p.member ?? ''}`.toLowerCase().includes(needle)));
}
