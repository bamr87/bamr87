// The Graph page's overview, as rules with no drawing in them (GraphOverview.tsx
// and GraphFlow.tsx draw; docs/prd/GRAPH-MODULE.md § Overview): what the graph
// holds by family and kind, how the kinds connect as a flow a Sankey diagram can
// carry, and the headline tiles. Everything is read from the summary document.
import type { GraphSummary, SeverityTally } from '../api/orchestrationTypes';
import type { Tone } from '../theme';
import { linkRows, type KindLinkRow } from './graphView';

/** Kinds no family claims are listed last, under this name. */
export const OTHER = 'other';

export interface KindRow {
  kind: string;
  count: number;
  /** What the kind is, in the model's words. */
  means: string;
  /** Its bar, 0–100: the count against the largest kind's, so every bar reads on one scale. */
  bar: number;
}

export interface FamilyRow {
  family: string;
  count: number;
  /** Its share of every node, 0–100. */
  share: number;
  /** Most nodes first. */
  kinds: KindRow[];
}

/** The graph's nodes by family, in the model's family order, and by kind inside each; an empty family is left out. */
export function composition(
  s: Pick<GraphSummary, 'by_kind' | 'kinds' | 'families' | 'family_order' | 'nodes'>
): FamilyRow[] {
  const families = s.families ?? {};
  const top = Math.max(1, ...Object.values(s.by_kind));
  const total = Math.max(1, s.nodes);
  const byFamily = new Map<string, KindRow[]>();
  for (const [kind, count] of Object.entries(s.by_kind)) {
    const fam = families[kind] ?? OTHER;
    const rows = byFamily.get(fam) ?? [];
    rows.push({ kind, count, means: s.kinds?.[kind] ?? '', bar: (100 * count) / top });
    byFamily.set(fam, rows);
  }
  const order = [...new Set([...(s.family_order ?? []), ...byFamily.keys()])].filter(
    (f) => f !== OTHER
  );
  if (byFamily.has(OTHER)) order.push(OTHER);
  return order
    .filter((f) => byFamily.has(f))
    .map((family) => {
      const kinds = byFamily
        .get(family)!
        .sort((a, b) => b.count - a.count || a.kind.localeCompare(b.kind));
      const count = kinds.reduce((n, k) => n + k.count, 0);
      return { family, count, share: (100 * count) / total, kinds };
    });
}

/** A share as people read one: whole percent, and "<1%" for what rounds to nothing. */
export const shareText = (share: number): string =>
  share <= 0 ? '0%' : share < 0.5 ? '<1%' : `${Math.round(share)}%`;

export interface FlowNode {
  /** The kind: the name the diagram prints. */
  name: string;
  family: string;
  /** How many nodes of the kind. */
  count: number;
}

export interface FlowLink {
  /** Indexes into `nodes`, as Recharts' Sankey takes them. */
  source: number;
  target: number;
  /** How many edges run from the one kind to the other. */
  value: number;
  from: string;
  to: string;
  rels: KindLinkRow['rels'];
}

export interface Flow {
  nodes: FlowNode[];
  links: FlowLink[];
  /** Pairs a flow cannot carry: a kind's edges to itself, and a pair that would close a loop. The table has them. */
  left: KindLinkRow[];
  /** Kinds of the families shown that no carried pair touches. */
  alone: string[];
}

/**
 * How the kinds connect, as a flow: one link per ordered pair of kinds, as wide
 * as its edges. A Sankey diagram cannot draw a loop, so pairs are taken largest
 * first and one that would close a loop is left for the table, with every kind's
 * edges to itself. Families in `hide` are left out with their links.
 */
export function flow(
  s: Pick<GraphSummary, 'by_kind' | 'kind_links' | 'families' | 'family_order'>,
  hide: ReadonlySet<string> = new Set()
): Flow {
  const families = s.families ?? {};
  const famOf = (kind: string) => families[kind] ?? OTHER;
  const shown = (kind: string) => !hide.has(famOf(kind));
  const next = new Map<string, Set<string>>();
  const reaches = (from: string, to: string): boolean => {
    const seen = new Set([from]);
    const queue = [from];
    while (queue.length) {
      const cur = queue.pop()!;
      if (cur === to) return true;
      for (const n of next.get(cur) ?? [])
        if (!seen.has(n)) {
          seen.add(n);
          queue.push(n);
        }
    }
    return false;
  };
  const kept: KindLinkRow[] = [];
  const left: KindLinkRow[] = [];
  for (const row of linkRows(s)) {
    if (!shown(row.from) || !shown(row.to)) continue;
    if (row.from === row.to || reaches(row.to, row.from)) {
      left.push(row);
      continue;
    }
    kept.push(row);
    next.set(row.from, (next.get(row.from) ?? new Set()).add(row.to));
  }
  const order = s.family_order ?? [];
  const rank = (kind: string) => {
    const i = order.indexOf(famOf(kind));
    return i < 0 ? order.length : i;
  };
  const touched = new Set(kept.flatMap((r) => [r.from, r.to]));
  const kinds = [...touched].sort(
    (a, b) => rank(a) - rank(b) || (s.by_kind[b] ?? 0) - (s.by_kind[a] ?? 0) || a.localeCompare(b)
  );
  const index = new Map(kinds.map((k, i) => [k, i]));
  return {
    nodes: kinds.map((k) => ({ name: k, family: famOf(k), count: s.by_kind[k] ?? 0 })),
    links: kept.map((r) => ({
      source: index.get(r.from)!,
      target: index.get(r.to)!,
      value: r.count,
      from: r.from,
      to: r.to,
      rels: r.rels,
    })),
    left,
    alone: Object.keys(s.by_kind)
      .filter((k) => shown(k) && !touched.has(k))
      .sort(),
  };
}

/** Whether a link touches the kind a reader points at; with none pointed at, every link does. */
export const touches = (l: Pick<FlowLink, 'from' | 'to'>, kind: string | null): boolean =>
  !kind || l.from === kind || l.to === kind;

const count = (n: number, one: string, many = `${one}s`): string =>
  `${n.toLocaleString()} ${n === 1 ? one : many}`;

export interface Headline {
  label: string;
  /** Short enough to stay on one line of a narrow tile: a number, or one word. */
  value: string;
  sub: string;
  tone: Tone;
}

/** The check, as one tile: the worst severity it found leads, the rest follow. */
export function checkHeadline(t: SeverityTally | undefined): Headline {
  if (!t)
    return { label: 'Check', value: 'not run', sub: 'the check did not answer', tone: 'info' };
  const notes = t.info ? count(t.info, 'note') : 'no notes';
  if (t.error)
    return {
      label: t.error === 1 ? 'Check error' : 'Check errors',
      value: t.error.toLocaleString(),
      sub: `${count(t.warn, 'warning')} · ${notes}`,
      tone: 'crit',
    };
  if (t.warn)
    return {
      label: t.warn === 1 ? 'Check warning' : 'Check warnings',
      value: t.warn.toLocaleString(),
      sub: `no errors · ${notes}`,
      tone: 'warn',
    };
  return { label: 'Check', value: 'clean', sub: `no errors or warnings · ${notes}`, tone: 'good' };
}

/** The inputs the graph was built from, as one tile: how many read, and how many did not. */
export function inputsHeadline(inputs: GraphSummary['inputs']): Headline {
  const bad = inputs.filter((i) => !i.present || i.problem).length;
  return bad
    ? {
        label: 'Inputs read',
        value: `${inputs.length - bad} of ${inputs.length}`,
        sub: `${count(bad, 'input')} did not read`,
        tone: 'warn',
      }
    : { label: 'Inputs read', value: String(inputs.length), sub: 'every one read', tone: 'good' };
}
