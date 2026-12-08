// The Overview's verdict on its own inputs. A committed signal that an operation regenerates
// (lib/links SOURCE_HOME `op`) is expected to stay fresh, so its age is news; one nothing
// regenerates (the engagements file, kept by hand) is listed apart, so its age cannot hide the
// day the regenerated ones stopped. On 2026-12-02 the tile read "132d oldest input: engagements"
// while five signals Fleet Pulse writes had been 9.9 days old for a week.
import type { Dict, SourceMeta } from '../api/types';
import type { Tone } from '../components/ui';

/** Older than this, a regenerated signal is stale: the Freshness timeline's warn line. */
export const STALE_DAYS = 3;
/** Older than this, it is critical: a week of a daily signal missed. */
export const CRIT_DAYS = 7;

export interface SignalAge { key: string; age: number }

export interface SignalVerdict {
  /** Signals the state document expects and does not have. */
  missing: string[];
  /** Regenerated signals older than STALE_DAYS, oldest first. */
  stale: SignalAge[];
  /** How many present, dated signals an operation regenerates. */
  regenerated: number;
  /** Of those, how many were regenerated within a day. */
  fresh: number;
  /** Present signals no operation regenerates, oldest first. */
  handKept: SignalAge[];
  tone: Tone;
}

export function signalVerdict(sources: Dict<SourceMeta>, homes: Record<string, { op?: string }>): SignalVerdict {
  const entries = Object.entries(sources);
  const missing = entries.filter(([, v]) => !v.present).map(([k]) => k);
  const dated = entries
    .filter(([, v]) => v.present && v.age_days != null)
    .map(([key, v]) => ({ key, age: v.age_days as number }))
    .sort((a, b) => b.age - a.age);
  const regen = dated.filter((d) => homes[d.key]?.op);
  const handKept = dated.filter((d) => !homes[d.key]?.op);
  const stale = regen.filter((d) => d.age > STALE_DAYS);
  const fresh = regen.filter((d) => d.age <= 1).length;
  const tone: Tone = missing.length || (stale[0]?.age ?? 0) > CRIT_DAYS ? 'crit' : stale.length ? 'warn' : regen.length ? 'good' : 'info';
  return { missing, stale, regenerated: regen.length, fresh, handKept, tone };
}

/** How old a judgement made from the signals is, when it is old enough to say so (null when it is current). */
export function judgedAgo(ageDays: number | null | undefined): number | null {
  return ageDays != null && ageDays > 1 ? ageDays : null;
}
