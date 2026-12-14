import { describe, expect, it } from 'vitest';
import type { Release } from '../api/types';
import {
  asShow,
  counts,
  entriesOf,
  filtered,
  ordered,
  refOf,
  sizeText,
  spent,
  verdictOf,
  versionText,
} from './releasesView';

function rel(key: string, over: Partial<Release> = {}): Release {
  return {
    key,
    repo: key.split('#')[0],
    number: Number(key.split('#')[1]),
    url: `https://github.com/${key.replace('#', '/pull/')}`,
    title: 'chore(main): release',
    version: '1.1.0',
    previous: '1.0.0',
    date: null,
    compare_url: null,
    bump: 'minor',
    implied: 'minor',
    components: [
      {
        name: null,
        version: '1.1.0',
        previous: '1.0.0',
        date: null,
        compare_url: null,
        bump: 'minor',
        implied: 'minor',
        ok: true,
        note: null,
        sections: [
          {
            title: 'Features',
            kind: 'feat',
            items: [
              {
                id: 'abc1234',
                kind: 'feat',
                text: 'a dark theme',
                prs: [],
                sha: 'abc1234'.padEnd(40, '0'),
                pr: 12,
                pr_url: 'https://x/pull/12',
                commit_url: 'https://x/commit/abc',
                change: {
                  additions: 9,
                  deletions: 1,
                  files: 2,
                  pr: { number: 12, additions: 120, deletions: 4, files: 6 },
                },
              },
              { id: '#9', kind: 'fix', text: 'a typo', prs: [9], commit_url: undefined },
            ],
          },
        ],
      },
    ],
    flags: [],
    counts: { entries: 2, read: 2, no_pr: 0, user_facing: 2, kinds: { feat: 1, fix: 1 } },
    review_state: 'none',
    review: null,
    markdown: '',
    age_days: 1,
    ...over,
  };
}
const review = (verdict: 'ship' | 'check' | 'hold') => ({
  summary: 's',
  highlights: [],
  risks: [],
  risk: 'low' as const,
  version: { ok: true },
  verdict,
  model: 'm',
  at: 'now',
});

describe('release notes view', () => {
  const ship = rel('o/a#1', { review_state: 'current', review: review('ship') });
  const hold = rel('o/b#2', { review_state: 'current', review: review('hold') });
  const stale = rel('o/c#3', {
    review_state: 'stale',
    review: review('ship'),
    flags: ['repeats'],
    age_days: 9,
  });
  const none = rel('o/d#4');

  it('reads a verdict only from a current review', () => {
    expect(verdictOf(ship)).toBe('ship');
    expect(verdictOf(stale)).toBeNull();
  });

  it('puts what waits on the maintainer first: hold, check, unreviewed (oldest first), ship', () => {
    expect(ordered([ship, none, hold, stale]).map((r) => r.key)).toEqual([
      'o/b#2',
      'o/c#3',
      'o/d#4',
      'o/a#1',
    ]);
  });

  it('filters by what to do and by text, and counts each filter', () => {
    const all = [ship, hold, stale, none];
    expect(filtered(all, 'to_review').map((r) => r.key)).toEqual(['o/c#3', 'o/d#4']);
    expect(filtered(all, 'flagged').map((r) => r.key)).toEqual(['o/c#3']);
    expect(filtered(all, 'hold').map((r) => r.key)).toEqual(['o/b#2']);
    expect(filtered(all, 'all', 'O/A').map((r) => r.key)).toEqual(['o/a#1']);
    expect(
      filtered(
        [rel('o/e#5', { counts: { entries: 0, read: 0, no_pr: 0, user_facing: 0, kinds: {} } })],
        'to_review'
      )
    ).toEqual([]);
    expect(counts(all)).toEqual({ all: 4, to_review: 2, ship: 1, check: 0, hold: 1, flagged: 1 });
    expect(asShow('nope')).toBe('all');
  });

  it('resolves a citation to its change and the link to open', () => {
    expect(refOf(ship, 'abc1234')).toMatchObject({ url: 'https://x/pull/12', label: '#12' });
    expect(refOf(ship, '#9')?.url).toBeNull();
    expect(refOf(ship, 'zzz')).toBeNull();
    expect(entriesOf(ship)).toHaveLength(2);
  });

  it('says the version, the size and the spend in words', () => {
    expect(versionText(ship)).toBe('1.0.0 → 1.1.0');
    expect(versionText(rel('o/f#6', { previous: null }))).toBe('1.1.0');
    expect(versionText(rel('o/g#7', { version: null }))).toBe('no version');
    expect(sizeText(entriesOf(ship)[0])).toBe('+120 −4 · 6 files'); // the pull request's size, not the merge commit's
    expect(sizeText(entriesOf(ship)[1])).toBeNull();
    expect(
      spent([
        { at: '', key: 'k', model: 'm', cost_usd: 0.13 },
        { at: '', key: 'k', model: 'm', cost_usd: null },
      ])
    ).toBeCloseTo(0.13);
  });
});
