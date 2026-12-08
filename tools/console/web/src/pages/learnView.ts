// The rules the Learning page and the Agents page's Learning tab apply to the
// outcome-learning document (/api/learn, fleetcore/learn.py, docs/LEARNING.md):
// how an estimate and a backlog read, which tone each advice gets, and which
// loop of the index a learning key belongs to. Shadow only: nothing here, or on
// the pages, steers a loop. Nothing here fetches or renders.
import type { LearnEstimate, LearnPressure, LearnReplay, LoopRecord } from '../api/orchestrationTypes';
import type { Tone } from '../components/ui';

/** The fleetcore advice for a loop's backlog → the tone it is shown in. */
export function adviceTone(advice: string | null | undefined): Tone {
  if (advice === 'file') return 'good';
  if (advice === 'slow') return 'warn';
  if (advice === 'hold') return 'crit';
  return 'info';
}

/** What each advice means, in the words of docs/LEARNING.md. */
export function adviceText(advice: string | null | undefined): string {
  switch (advice) {
    case 'file': return 'file: the backlog lands within the slow limit';
    case 'slow': return 'slow: the backlog takes longer than the slow limit to land';
    case 'hold': return 'hold: the backlog would take longer than the hold limit, or nothing landed lately';
    case 'unread': return 'unread: closed outputs whose outcome the lake has not stored yet';
    default: return advice ?? '—';
  }
}

/** A share 0–1 as a whole percent; null is "—". */
export const share = (x: number | null | undefined): string => (x == null || Number.isNaN(x) ? '—' : `${Math.round(100 * x)}%`);

/** An estimate as "mean [low–high]" in percent: "55% [22–86%]" (the interval carries one % sign). */
export function estimateText(e: Pick<LearnEstimate, 'mean' | 'low' | 'high'> | null | undefined): string {
  if (!e) return '—';
  return `${share(e.mean)} [${Math.round(100 * e.low)}–${share(e.high)}]`;
}

/** A backlog in weeks, with its open count: "33 open · 132 wk"; no landing rate reads "no landings". */
export function backlogText(p: LearnPressure | null | undefined): string {
  if (!p) return '—';
  const weeks = p.weeks == null ? (p.open ? 'no landings' : '0 wk') : `${p.weeks} wk`;
  return `${p.open} open · ${weeks}`;
}

/** The replay's skill as a signed number, with its verdict. */
export function skillText(r: LearnReplay | null | undefined): string {
  if (!r) return '—';
  const skill = r.skill == null ? 'n/a' : `${r.skill > 0 ? '+' : ''}${r.skill.toFixed(2)}`;
  return `skill ${skill} · ${r.verdict}`;
}

/**
 * Each learning key → the loop of the index that files it (LoopRecord.learning.keys).
 * One key belongs to one loop; if the index claims it twice (an error finding there),
 * the first loop wins.
 */
export function keyToLoop(loops: LoopRecord[] | undefined): Map<string, { id: string; title: string }> {
  const out = new Map<string, { id: string; title: string }>();
  for (const l of loops ?? []) for (const k of l.learning.keys) if (!out.has(k)) out.set(k, { id: l.id, title: l.title });
  return out;
}

/** The slots the plan is asked for, kept inside what the page offers (1–20). */
export const clampSlots = (n: unknown): number => {
  const v = typeof n === 'number' ? n : Number.parseInt(String(n ?? ''), 10);
  return Number.isFinite(v) ? Math.min(20, Math.max(1, Math.round(v))) : 5;
};

/** The lake's path as the page shows it: only its file name (the rest is the operator's machine). */
export const lakeName = (path: string | null | undefined): string => (path ? path.split(/[\\/]/).pop() || 'local lake' : 'local lake');
