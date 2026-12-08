// The rules the Graph page and the Agents page's Lineage tab apply to the fleet
// graph (/api/graph, fleetcore/graph.py, docs/FLEET-GRAPH.md): nodes grouped by
// kind, a node's edges as rows, the check's findings grouped by rule and
// severity. Kept as lists and tables: there is no graph drawing. Nothing here
// fetches or renders.
import type { GraphCheck, GraphCheckFinding, GraphNodeRef, GraphShow, GraphWalkNode, JsonValue, Severity } from '../api/orchestrationTypes';
import { formatValue } from './agentsView';

export const MIN_SEARCH = 2;
export const DEPTHS = [1, 2, 3, 4, 5, 6] as const;

/** A search fires from two characters on. */
export const searchReady = (text: string): boolean => text.trim().length >= MIN_SEARCH;

/** A find is asked for two characters or more, or for a kind alone (every node of that kind, by id). */
export const findReady = (text: string, kind: string): boolean => searchReady(text) || Boolean(kind);

/** A walk depth kept inside what the API takes (1–6). */
export const clampDepth = (n: unknown): number => {
  const v = typeof n === 'number' ? n : Number.parseInt(String(n ?? ''), 10);
  return Number.isFinite(v) ? Math.min(6, Math.max(1, Math.round(v))) : 3;
};

/** Nodes grouped by kind, kinds in name order, each group in the order it came (the walk's own: depth first). */
export function groupByKind<T extends GraphNodeRef>(nodes: T[]): { kind: string; nodes: T[] }[] {
  const groups = new Map<string, T[]>();
  for (const n of nodes) {
    const g = groups.get(n.kind);
    if (g) g.push(n);
    else groups.set(n.kind, [n]);
  }
  return [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([kind, list]) => ({ kind, nodes: list }));
}

/** How a walked node was reached: the relation and how many hops out ("uses · depth 2"). */
export const viaText = (n: Pick<GraphWalkNode, 'via' | 'depth'>): string => `${n.via.rel} · depth ${n.depth}`;

export interface EdgeRow {
  dir: 'out' | 'in';
  rel: string;
  count: number;
  nodes: GraphNodeRef[];
}

/** A node's edges as rows: outgoing first, then incoming, each by relation name. */
export function edgeRows(show: Pick<GraphShow, 'out' | 'in'>): EdgeRow[] {
  const side = (dir: 'out' | 'in') =>
    Object.entries(show[dir] ?? {}).sort((a, b) => a[0].localeCompare(b[0])).map(([rel, e]) => ({ dir, rel, count: e.count, nodes: e.nodes }));
  return [...side('out'), ...side('in')];
}

/** A node's attributes as [name, value] rows in one line each. */
export function attrRows(attrs: Record<string, JsonValue> | undefined): [string, string][] {
  return Object.entries(attrs ?? {}).map(([k, v]) => [k, formatValue(v)]);
}

export interface CheckGroup {
  rule: string;
  severity: Severity;
  means: string | null;
  fix: string | null;
  findings: GraphCheckFinding[];
}

const ORDER: Severity[] = ['error', 'warn', 'info'];

/** The check's findings grouped by rule, errors first, then warnings, then the surface-parity notes (info). */
export function groupCheck(doc: Pick<GraphCheck, 'findings' | 'rules'>): CheckGroup[] {
  const rules = new Map((doc.rules ?? []).map((r) => [r.id, r]));
  const groups = new Map<string, CheckGroup>();
  for (const f of doc.findings) {
    let g = groups.get(f.rule);
    if (!g) {
      const r = rules.get(f.rule);
      g = { rule: f.rule, severity: f.severity, means: r?.means ?? null, fix: r?.fix ?? null, findings: [] };
      groups.set(f.rule, g);
    }
    g.findings.push(f);
  }
  return [...groups.values()].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) || a.rule.localeCompare(b.rule));
}
