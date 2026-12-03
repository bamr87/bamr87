// What the PR queue page shows and offers, as plain functions (no React): which
// rows a group holds, what its button says and why it is off, what a row still
// needs before it merges, and which questions wait for an answer. The model is
// the server's (tools/fleetcore/prqueue.py, prdecide.py); nothing here decides
// who moves a pull request.
import type { PrAction, PrDecision, PrGroup, PrHygiene, PrQueue, PrReadinessItem, PrRow, PrWho } from '../api/types';

export const WHO_LABEL: Record<PrWho, string> = { amr: 'Amr', agent: 'An agent', loop: 'A loop', author: 'The author' };
export const WHO_COLOR: Record<PrWho, string> = { amr: 'grape', agent: 'cyan', loop: 'gray', author: 'gray' };
/** A plan holds at most this many pull requests (§ 11.5; pr_queue.max_targets). */
export const PLAN_CAP = 50;
export const VIEWS = ['decide', 'all', 'plans'] as const;
export type View = (typeof VIEWS)[number];

export const asView = (v: string | null): View => (VIEWS.includes(v as View) ? (v as View) : 'decide');

export function byKey(rows: PrRow[]): Map<string, PrRow> {
  return new Map(rows.map((r) => [r.key, r]));
}

/** The rows a list of keys names, in that order; a key the queue no longer holds is left out. */
export function rowsOf(keys: string[], rows: Map<string, PrRow>): PrRow[] {
  return keys.map((k) => rows.get(k)).filter((r): r is PrRow => Boolean(r));
}

/** `owner/repo#7` as `repo#7`: the owner is noise on a page of one fleet. */
export const shortKey = (key: string) => key.slice(key.indexOf('/') + 1);

export function ageText(days: number | undefined | null): string {
  if (days === undefined || days === null) return '';
  return days <= 0 ? 'today' : days === 1 ? '1 day' : `${days} days`;
}

/** What is still to do before this pull request merges, the maintainer's own hold left out. */
export function leftItems(r: PrRow): PrReadinessItem[] {
  return (r.readiness?.items ?? []).filter((i) => i.state === 'todo');
}

export function openQuestions(rows: PrRow[]): { row: PrRow; decision: PrDecision }[] {
  return rows.flatMap((row) => (row.decisions ?? []).filter((d) => d.open).map((decision) => ({ row, decision })));
}

const VERB: Record<string, (n: number) => string> = {
  ready: (n) => `mark ${n} ready`,
  'update-branch': (n) => `update ${n} from their base`,
  rerun: (n) => `re-run checks on ${n}`,
  comment: (n) => `refresh ${n} comment${n === 1 ? '' : 's'}`,
  'needs-amr': (n) => `label ${n} needs-amr`,
  agent: (n) => `an agent fix for ${n}`,
};

export interface Offer {
  /** The bulk action's id. */
  action: string;
  label: string;
  /** The keys the plan would hold: the first PLAN_CAP of them. */
  keys: string[];
  /** How many more there are than one plan holds. */
  over: number;
  /** Why the button is off; absent when it can be planned. */
  blocked?: string;
  /** An agent may apply this plan without a confirm (standing approval is on for it). */
  standing: boolean;
  spend: boolean;
}

/** The button a group, a part of it or a hygiene line offers: what it plans, for which pull requests, and
 * why it is off when it is. Null when the group has no bulk action (a merge is the maintainer's, on
 * GitHub; an answer is given question by question). */
export function offerFor(act: string | null | undefined, keys: string[], doc: Pick<PrQueue, 'actions' | 'switches'>,
  rows: Map<string, PrRow>): Offer | null {
  if (!act || !VERB[act]) return null;
  const action: PrAction | undefined = doc.actions.find((a) => a.id === act);
  if (!action) return null;
  const applicable = keys.filter((k) => rows.get(k)?.applies.includes(act));
  const picked = applicable.slice(0, PLAN_CAP);
  const offer: Offer = {
    action: act, label: `Plan: ${VERB[act](picked.length)}`, keys: picked, over: applicable.length - picked.length,
    standing: Boolean(action.standing), spend: action.spend,
  };
  if (!picked.length) offer.blocked = 'nothing here it applies to';
  else if (!action.enabled) offer.blocked = action.why;
  return offer;
}

export function groupOffer(g: PrGroup, doc: Pick<PrQueue, 'actions' | 'switches'>, rows: Map<string, PrRow>): Offer | null {
  return offerFor(g.act, g.keys, doc, rows);
}

export function hygieneOffer(h: PrHygiene, doc: Pick<PrQueue, 'actions' | 'switches'>, rows: Map<string, PrRow>): Offer | null {
  return offerFor(h.act, h.keys, doc, rows);
}

/** One line on standing approval, for the page header. */
export function standingText(doc: Pick<PrQueue, 'standing'>): string {
  const s = doc.standing;
  if (!s) return '';
  return s.enabled
    ? `Standing approval is on: an agent may apply ${s.actions.join(', ')} without your confirm, at most ${s.per_hour} ops an hour, each one audited.`
    : 'Standing approval is off: every apply waits for your confirm.';
}

/** The filters the table reads from the address bar, applied to the rows. */
export interface Filters { who: string; kind: string; gate: string; batch: string; repo: string; group: string; flag: string; verdict: string; q: string }

export function filterRows(rows: PrRow[], f: Filters): PrRow[] {
  const needle = f.q.trim().toLowerCase();
  return rows.filter((r) => (f.who === 'all' || !f.who || r.next.who === f.who)
    && (!f.kind || r.kinds.includes(f.kind))
    && (f.gate === 'all' || !f.gate || r.gate.gated === (f.gate === 'gated'))
    && (!f.batch || r.head === f.batch)
    && (!f.repo || r.repo === f.repo)
    && (!f.group || r.group === f.group)
    && (!f.flag || (r.flags ?? []).includes(f.flag))
    && (!f.verdict || r.readiness?.verdict === f.verdict)
    && (!needle || [r.key, r.title, r.author, r.head, r.next.action, r.gate.reason, ...(r.labels ?? [])]
      .some((v) => String(v ?? '').toLowerCase().includes(needle))));
}

/** The answer a question shows once it has one. */
export function answerText(d: PrDecision): string {
  if (!d.decided) return '';
  const option = d.options.find((o) => o.key === d.decided?.choice);
  const how = d.decided.via === 'checkbox' ? 'ticked on GitHub' : [d.decided.by, d.decided.at].filter(Boolean).join(', ');
  return `${d.decided.choice}${option ? `. ${option.text}` : ''}${how ? ` (${how})` : ''}`;
}

/** Drafts whose checks pass and that merge cleanly: the draft flag, and what the author still owes, is all that holds them. */
export function greenDrafts(rows: PrRow[]): PrRow[] {
  return rows.filter((r) => r.draft && r.checks.state === 'green');
}

/**
 * What the author still owes on a pull request besides the draft flag: an unticked task, a title that says it is
 * unfinished. The readiness items name the first; the row's next step names the second. On 2026-12-02 the Fleet
 * Pulse fix (#1057) sat green in this group for a day with one unticked task nobody saw from the Decide view.
 */
export function owedByAuthor(r: PrRow): string[] {
  const items = r.readiness.items.filter((i) => i.state === 'todo' && i.key !== 'state' && i.who === 'author').map((i) => i.text);
  return items.length ? items : r.next.who === 'author' && r.next.why ? [r.next.why] : [];
}

/**
 * The green drafts a "mark ready" plan may offer: those held by checklist items the author can tick, not those
 * whose title says the work is unfinished ("[WIP]", "(draft, step 1 of 2)"), which the queue reads from the title
 * and reports as the row's next step instead of a readiness item. The plan is still only a plan: the maintainer
 * confirms it, and reads what each one owes beside it.
 */
export function readyCandidates(rows: PrRow[]): PrRow[] {
  return greenDrafts(rows).filter((r) => r.readiness.items.some((i) => i.state === 'todo' && i.key !== 'state') || r.next.who !== 'author');
}
