import { describe, expect, it } from 'vitest';
import type { SitePostMeta, WritingIndex } from '../api/types';
import { filterPieces, HUB, minutesOf, whereOf, writingModel } from './writingView';

const post = (slug: string, date: string, extra: Partial<SitePostMeta> = {}): SitePostMeta => ({
  slug, date, title: slug, excerpt: `about ${slug}`, categories: [], tags: [], draft: false, words: 600, ...extra,
});

const INDEX: WritingIndex = {
  schema: 'writing/v1',
  generated: '2026-12-16',
  sources: [
    { id: 'bash-365.com', label: 'BASH', owner: 'bash-365', kind: 'company', blurb: '', home: 'https://www.bash-365.com/',
      repo: 'bash-365/bash-365.com', articles: 39, live: 39, latest: '2026-11-24', featured: 'bash-365.com:a.md' },
    { id: 'year-of-ai', label: 'Year of AI', owner: 'year-of-ai', kind: 'knowledge base', blurb: '', home: 'https://year-of-ai.github.io/',
      repo: 'bamr87/lifehacker.dev', articles: 986, live: 986, latest: '2014-11-12', featured: 'year-of-ai:b.md',
      members: [{ key: '2014', title: 'The Year 2014', articles: 70 }] },
    { id: 'empty', label: 'Empty', owner: 'bamr87', kind: 'blog', blurb: '', home: null, repo: 'bamr87/empty',
      articles: 0, live: 0, latest: null, featured: null },
  ],
  articles: [
    { id: 'bash-365.com:a.md', source: 'bash-365.com', title: 'When change is the enemy', date: '2026-11-20',
      url: 'https://www.bash-365.com/posts/2026/11/20/when-change-is-the-enemy/', live: true, words: 2335, path: 'a.md',
      excerpt: 'Change is the point of engineering', tags: ['erp'] },
    { id: 'year-of-ai:b.md', source: 'year-of-ai', member: '2014', title: 'Rosetta lands', date: '2014-11-12',
      url: 'https://year-of-ai.github.io/2014/news/rosetta/', live: true, words: 928, path: 'b.md' },
    { id: 'irony:c.md', source: 'irony-works', title: 'The Liar', url: 'https://github.com/bamr87/lifehacker.dev/blob/main/c.md',
      live: false, words: 484, path: 'c.md' },
  ],
  duplicates: [{ source: 'bash-365.com', title: 'x', url: 'https://a/', also: ['https://b/'] }],
};

const HUBINFO = { label: 'This site', owner: 'bamr87', blurb: 'Notes' };
const href = (slug: string) => `/blog/${slug}`;

describe('writingModel', () => {
  it('puts this site first, then every source with its featured piece, and drops a source with nothing', () => {
    const m = writingModel([post('newer', '2026-12-01'), post('older', '2026-06-05')], INDEX, HUBINFO, href);
    expect(m.shelves.map((s) => s.id)).toEqual([HUB, 'bash-365.com', 'year-of-ai']);
    expect(m.shelves[0].featured?.href).toBe('/blog/newer');
    expect(m.shelves[1].featured?.title).toBe('When change is the enemy');
    expect(m.shelves[2].members).toHaveLength(1);
    expect(m.total).toBe(2 + 39 + 986);
    expect(m.owners).toEqual(['bamr87', 'bash-365', 'year-of-ai']);
    expect(m.copies).toBe(1);
  });

  it("features the site's flagged post over its newest, and never a draft", () => {
    const posts = [post('draft', '2026-12-10', { draft: true, featured: true }), post('newest', '2026-12-01'),
      post('pinned', '2026-06-05', { featured: true })];
    const m = writingModel(posts, null, HUBINFO, href);
    expect(m.shelves[0].featured?.key).toBe(`${HUB}:pinned`);
    expect(m.shelves[0].total).toBe(2);
    expect(m.shelves[0].drafts).toBe(1);
    const unflagged = writingModel([post('draft', '2026-12-10', { draft: true }), post('newest', '2026-12-01')], null, HUBINFO, href);
    expect(unflagged.shelves[0].featured?.key).toBe(`${HUB}:newest`);
    const onlyDrafts = writingModel([post('draft', '2026-12-10', { draft: true })], null, HUBINFO, href);
    expect([onlyDrafts.shelves[0].total, onlyDrafts.shelves[0].drafts, onlyDrafts.shelves[0].featured?.draft]).toEqual([0, 1, true]);
  });

  it('lists every piece newest first with the undated ones last, linked where each lives', () => {
    const m = writingModel([post('mine', '2026-12-01')], INDEX, HUBINFO, href);
    expect(m.pieces.map((p) => p.key)).toEqual([`${HUB}:mine`, 'bash-365.com:a.md', 'year-of-ai:b.md', 'irony:c.md']);
    const [mine, bash, , liar] = m.pieces;
    expect([mine.internal, mine.where]).toEqual([true, 'this site']);
    expect([bash.internal, bash.where, bash.minutes]).toEqual([false, 'bash-365.com', 12]);
    expect([liar.live, liar.where, liar.date]).toEqual([false, 'GitHub', null]);
  });

  it('works with no index at all: the site alone', () => {
    const m = writingModel([post('only', '2026-12-01')], undefined, HUBINFO, href);
    expect(m.shelves).toHaveLength(1);
    expect(m.pieces).toHaveLength(1);
    expect(m.copies).toBe(0);
  });
});

describe('filterPieces', () => {
  const m = writingModel([post('mine', '2026-12-01')], INDEX, HUBINFO, href);
  it('keeps one publication', () => {
    expect(filterPieces(m.pieces, 'year-of-ai', '').map((p) => p.key)).toEqual(['year-of-ai:b.md']);
  });
  it('searches titles, excerpts, tags and the member site', () => {
    expect(filterPieces(m.pieces, null, 'ERP').map((p) => p.key)).toEqual(['bash-365.com:a.md']);
    expect(filterPieces(m.pieces, null, '2014').map((p) => p.key)).toEqual(['year-of-ai:b.md']);
    expect(filterPieces(m.pieces, 'bash-365.com', 'rosetta')).toEqual([]);
  });
});

describe('helpers', () => {
  it('names a link by its host, GitHub by name, and rounds reading time up to a minute', () => {
    expect(whereOf('https://www.bash-365.com/x')).toBe('bash-365.com');
    expect(whereOf('https://github.com/a/b')).toBe('GitHub');
    expect(minutesOf(50)).toBe(1);
    expect(minutesOf(2335)).toBe(12);
  });
});
