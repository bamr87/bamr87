// The release notes page's pure half (Releases.tsx; docs/RELEASE-NOTES.md): the order, the filters and
// the lookups the cards use. Tested in releasesView.test.ts.
import type { Release, ReleaseEntry, ReleaseRun, ReleaseVerdict, ReviewState } from '../api/types';

export const SHOWS = ['all', 'to_review', 'ship', 'check', 'hold', 'flagged'] as const;
export type Show = (typeof SHOWS)[number];
export const asShow = (v: string | null): Show => (SHOWS.includes(v as Show) ? (v as Show) : 'all');
export const SHOW_LABEL: Record<Show, string> = {
  all: 'All',
  to_review: 'To review',
  ship: 'Ship',
  check: 'Check',
  hold: 'Hold',
  flagged: 'Flagged',
};
export const VERDICT_LABEL: Record<ReleaseVerdict, string> = {
  ship: 'Ship it',
  check: 'Check first',
  hold: 'Hold',
};
export const VERDICT_TONE: Record<ReleaseVerdict, 'good' | 'warn' | 'crit'> = {
  ship: 'good',
  check: 'warn',
  hold: 'crit',
};
export const STATE_LABEL: Record<ReviewState, string> = {
  none: 'Not reviewed',
  stale: 'Changed since its review',
  current: 'Reviewed',
};

/** The verdict a release carries now: only a current review's counts. */
export const verdictOf = (r: Release): ReleaseVerdict | null =>
  r.review_state === 'current' && r.review ? r.review.verdict : null;

/** What waits on the maintainer first: a hold, then a check, then what has no current review, then what ships;
 * the oldest release pull request first inside each. */
const RANK: Record<string, number> = { hold: 0, check: 1, unreviewed: 2, ship: 3 };
export function ordered(releases: Release[]): Release[] {
  const rank = (r: Release) => RANK[verdictOf(r) ?? 'unreviewed'];
  return [...releases].sort(
    (a, b) =>
      rank(a) - rank(b) || (b.age_days ?? 0) - (a.age_days ?? 0) || a.key.localeCompare(b.key)
  );
}

export function filtered(releases: Release[], show: Show, q = ''): Release[] {
  const needle = q.trim().toLowerCase();
  return releases.filter((r) => {
    if (needle && !`${r.key} ${r.title} ${r.version ?? ''}`.toLowerCase().includes(needle))
      return false;
    if (show === 'to_review') return r.review_state !== 'current' && r.counts.entries > 0;
    if (show === 'flagged') return r.flags.length > 0;
    if (show === 'ship' || show === 'check' || show === 'hold') return verdictOf(r) === show;
    return true;
  });
}

export function counts(releases: Release[]): Record<Show, number> {
  const out = Object.fromEntries(SHOWS.map((s) => [s, 0])) as Record<Show, number>;
  for (const s of SHOWS) out[s] = filtered(releases, s).length;
  return out;
}

export const entriesOf = (r: Release): ReleaseEntry[] =>
  r.components.flatMap((c) => c.sections.flatMap((s) => s.items));

/** Where a citation in the review points: its entry, and the pull request or commit to open. */
export function refOf(
  r: Release,
  ref: string
): { entry: ReleaseEntry; url: string | null; label: string } | null {
  const entry = entriesOf(r).find((e) => e.id === ref);
  if (!entry) return null;
  return {
    entry,
    url: entry.pr_url ?? entry.commit_url ?? null,
    label: entry.pr ? `#${entry.pr}` : ref,
  };
}

/** "0.4.0 → 0.5.0", or the version alone for a first release. */
export function versionText(r: Release): string {
  if (!r.version) return 'no version';
  return r.previous ? `${r.previous} → ${r.version}` : r.version;
}

/** The size of a change as GitHub counts it: "+120 −4 · 6 files". */
export function sizeText(e: ReleaseEntry): string | null {
  const c = e.change?.pr ?? e.change;
  if (!c || c.files == null) return null;
  return `+${c.additions ?? 0} −${c.deletions ?? 0} · ${c.files} file${c.files === 1 ? '' : 's'}`;
}

/** The review runs' spend, in dollars (API-equivalent, an estimate). */
export const spent = (runs: ReleaseRun[]): number =>
  runs.reduce((t, r) => t + (r.cost_usd ?? 0), 0);

export const shortKey = (key: string) => key.slice(key.indexOf('/') + 1);
