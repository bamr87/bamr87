// What the PR queue page shows and offers, as plain functions (no React): which
// rows a group holds, what its button says and why it is off, what a row still
// needs before it merges, and which questions wait for an answer. The model is
// the server's (tools/fleetcore/prqueue.py, prdecide.py); nothing here decides
// who moves a pull request.
import type {
  PrAction,
  PrDecision,
  PrGroup,
  PrHygiene,
  PrQueue,
  PrReadinessItem,
  PrRow,
  PrTier,
  PrWho,
} from '../api/types';

export const WHO_LABEL: Record<PrWho, string> = { amr: 'Amr', agent: 'An agent', loop: 'A loop', author: 'The author' };
export const WHO_COLOR: Record<PrWho, string> = { amr: 'grape', agent: 'cyan', loop: 'gray', author: 'gray' };
/** A plan holds at most this many pull requests (§ 11.5; pr_queue.max_targets). */
export const PLAN_CAP = 50;
export const VIEWS = ['decide', 'all', 'deps', 'plans'] as const;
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
  merge: (n) => `merge batch of ${n}`,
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
  // A merge plan is a preview and the script the maintainer runs himself; it is never applied here, so the
  // switch that keeps the console from merging does not keep him from planning one.
  else if (!action.enabled && act !== 'merge') offer.blocked = action.why;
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

/** The filters the table reads from the address bar, applied to the rows. `prio` is a tier; `rel` a pull request
 * whose ties are shown (it and everything it is tied to). */
export interface Filters {
  who: string;
  kind: string;
  gate: string;
  batch: string;
  repo: string;
  group: string;
  flag: string;
  verdict: string;
  q: string;
  prio?: string;
  rel?: string;
}

export function filterRows(rows: PrRow[], f: Filters): PrRow[] {
  const needle = f.q.trim().toLowerCase();
  const related = f.rel ? relatedKeys(f.rel, byKey(rows)) : null;
  return rows.filter(
    (r) =>
      (f.who === 'all' || !f.who || r.next.who === f.who) &&
      (!f.prio || r.priority?.tier === f.prio) &&
      (!related || related.has(r.key)) &&
      (!f.kind || r.kinds.includes(f.kind)) &&
      (f.gate === 'all' || !f.gate || r.gate.gated === (f.gate === 'gated')) &&
      (!f.batch || r.head === f.batch) &&
      (!f.repo || r.repo === f.repo) &&
      (!f.group || r.group === f.group) &&
      (!f.flag || (r.flags ?? []).includes(f.flag)) &&
      (!f.verdict || r.readiness?.verdict === f.verdict) &&
      (!needle ||
        [r.key, r.title, r.author, r.head, r.next.action, r.gate.reason, ...(r.labels ?? [])].some(
          (v) =>
            String(v ?? '')
              .toLowerCase()
              .includes(needle)
        ))
  );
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

// --- Priority, dependencies and the merge batch (tools/fleetcore/prdeps.py) ---------------------------------

export const TIERS: PrTier[] = ['P0', 'P1', 'P2', 'P3'];
export const TIER_COLOR: Record<PrTier, string> = {
  P0: 'red',
  P1: 'orange',
  P2: 'blue',
  P3: 'gray',
};
export const TIER_LABEL: Record<PrTier, string> = {
  P0: 'P0 · now',
  P1: 'P1 · soon',
  P2: 'P2 · normal',
  P3: 'P3 · later',
};

/** Highest priority first; then the server's own order (who moves it, gated first), which a stable sort keeps. */
export function byPriority(rows: PrRow[]): PrRow[] {
  return [...rows].sort((a, b) => (b.priority?.score ?? 0) - (a.priority?.score ?? 0));
}

/** A pull request and everything tied to it: what it builds on, what builds on it, what shares its files. */
export function relatedKeys(key: string, rows: Map<string, PrRow>): Set<string> {
  const out = new Set<string>([key]);
  const d = rows.get(key)?.deps;
  for (const e of [...(d?.after ?? []), ...(d?.blocks ?? []), ...(d?.overlaps ?? [])])
    out.add(e.key);
  return out;
}

export interface Tie {
  label: string;
  title: string;
  kind: 'after' | 'blocks' | 'overlaps' | 'outside';
}

/** A row's ties as short labels, the strongest first: what it waits on, what waits on it, what it overlaps. */
export function tiesOf(r: PrRow): Tie[] {
  const d = r.deps;
  if (!d) return [];
  const out: Tie[] = [];
  const after = d.after ?? [];
  if (after.length) {
    out.push({
      kind: 'after',
      label: after.length === 1 ? `after ${shortKey(after[0].key)}` : `after ${after.length}`,
      title: after
        .map(
          (e) =>
            `${e.why === 'stacked' ? 'Builds on' : 'Says it depends on'} ${e.key}: merge that first`
        )
        .join('\n'),
    });
  }
  const outside = (d.external ?? []).filter((e) => e.open);
  if (outside.length) {
    out.push({
      kind: 'outside',
      label: `waits on ${shortKey(outside[0].key)}${outside.length > 1 ? ` +${outside.length - 1}` : ''}`,
      title: outside
        .map((e) => `Waits on ${e.key} (${e.why}), open and outside the queue`)
        .join('\n'),
    });
  }
  const blocks = d.blocks ?? [];
  if (blocks.length) {
    out.push({
      kind: 'blocks',
      label: `blocks ${blocks.length}`,
      title: blocks
        .map((e) => `${e.key} ${e.why === 'stacked' ? 'builds on it' : 'says it depends on it'}`)
        .join('\n'),
    });
  }
  const overlaps = d.overlaps ?? [];
  if (overlaps.length) {
    out.push({
      kind: 'overlaps',
      label: `overlaps ${overlaps.length}`,
      title:
        overlaps
          .map((e) => `Shares ${e.shared} file(s) with ${e.key}: ${e.paths.join(', ')}`)
          .join('\n') + '\nThe second to merge may conflict: read it again after the first.',
    });
  }
  return out;
}

export const GROUP_BY = ['none', 'priority', 'decision', 'repo', 'who', 'cluster'] as const;
export type GroupBy = (typeof GROUP_BY)[number];
export const asGroupBy = (v: string | null): GroupBy =>
  GROUP_BY.includes(v as GroupBy) ? (v as GroupBy) : 'none';

export interface RowGroup {
  id: string;
  title: string;
  rows: PrRow[];
}

/** The table's rows in sections: by tier, by decision group (the server's order), by repo, by who moves them,
 * or by dependency cluster (each in its merge order, then the rows tied to nothing). */
export function groupRows(
  rows: PrRow[],
  by: GroupBy,
  doc: Pick<PrQueue, 'groups' | 'clusters'>
): RowGroup[] {
  if (by === 'none') return [{ id: 'all', title: '', rows }];
  const sections = new Map<string, RowGroup>();
  const put = (id: string, title: string, r: PrRow) => {
    if (!sections.has(id)) sections.set(id, { id, title, rows: [] });
    sections.get(id)!.rows.push(r);
  };
  if (by === 'priority') {
    for (const t of TIERS) sections.set(t, { id: t, title: TIER_LABEL[t], rows: [] });
    for (const r of rows) put(r.priority?.tier ?? 'P3', TIER_LABEL[r.priority?.tier ?? 'P3'], r);
  } else if (by === 'decision') {
    for (const g of doc.groups) sections.set(g.id, { id: g.id, title: g.title, rows: [] });
    for (const r of rows) put(r.group, r.group, r);
  } else if (by === 'repo') {
    for (const r of [...rows].sort((a, b) => a.repo.localeCompare(b.repo))) put(r.repo, r.repo, r);
  } else if (by === 'who') {
    for (const w of ['amr', 'agent', 'loop', 'author'] as PrWho[])
      sections.set(w, { id: w, title: WHO_LABEL[w], rows: [] });
    for (const r of rows) put(r.next.who, WHO_LABEL[r.next.who], r);
  } else {
    const shown = new Map(rows.map((r) => [r.key, r]));
    for (const c of doc.clusters ?? []) {
      const members = c.keys.map((k) => shown.get(k)).filter((r): r is PrRow => Boolean(r));
      if (members.length)
        sections.set(c.id, {
          id: c.id,
          title: `${c.repos.join(', ')} · ${c.keys.length} tied`,
          rows: members,
        });
    }
    for (const r of rows) if (!r.deps?.cluster) put('untied', 'Tied to nothing', r);
  }
  return [...sections.values()].filter((g) => g.rows.length);
}

/**
 * The rows a merge batch can hold, by the queue's last read (the plan reads GitHub again):
 * green and mergeable, and not waiting on an open pull request the batch leaves out, which
 * the plan would hold back anyway. A wait passes down a chain: what builds on a held one is held.
 */
export function mergeable(rows: PrRow[]): PrRow[] {
  let kept = rows.filter(
    (r) => r.applies.includes('merge') && !(r.deps?.external ?? []).some((e) => e.open)
  );
  for (;;) {
    const keys = new Set(kept.map((r) => r.key));
    const next = kept.filter((r) => (r.deps?.after ?? []).every((t) => keys.has(t.key)));
    if (next.length === kept.length) return kept;
    kept = next;
  }
}
