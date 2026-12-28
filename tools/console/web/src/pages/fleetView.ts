// The rules the Agent fleet page applies to /api/agents/observe/summary and /flow: a group with no readable
// transcript has no cost rather than $0, a rate needs calls to be a rate of, and a tool the store has no
// timings for says so.
import type {
  ObserveCells,
  ObserveDay,
  ObserveFlow,
  ObserveGroup,
  ObserveSummary,
  SessionState,
} from '../api/observeTypes';
import { dash } from '../lib/format';
import { MISSING, stateLabel, type GroupBy } from './sessionsView';

export interface FleetRow extends Omit<ObserveGroup, 'cost_usd' | 'tokens' | 'steps'> {
  key: string;
  label: string;
  /** What finds these sessions on the Agent sessions page; null for the group that has no name. */
  find: string | null;
  steps: number[];
  total: number;
  cost_usd: number | null;
  tokens: number | null;
}

/** A count too long for a column → "26.8M". The exact one belongs in a title. */
export const short = (n: number | null | undefined): string =>
  n == null ? dash : n.toLocaleString(undefined, { notation: 'compact', maximumFractionDigits: 1 });

const NONE = '(none)';

/** The groups of a summary, busiest first. */
export function fleetRows(doc: ObserveSummary, by: GroupBy): FleetRow[] {
  return Object.entries(doc.groups ?? {})
    .map(([key, g]) => {
      const steps = g.steps ?? Array<number>(doc.timeline?.buckets ?? 0).fill(0);
      const label =
        key === NONE ? MISSING[by] : by === 'state' ? stateLabel(key as SessionState) : key;
      return {
        ...g,
        key,
        label,
        find: key === NONE ? null : label,
        steps,
        total: steps.reduce((a, b) => a + b, 0),
        // By model, a side model has spend and no session of its own, so spend alone is also a reading.
        cost_usd: g.transcripts_read || g.cost_usd ? g.cost_usd : null,
        tokens: g.transcripts_read || g.tokens ? g.tokens : null,
      };
    })
    .sort(
      (a, b) =>
        b.total - a.total || b.sessions - a.sessions || (b.cost_usd ?? 0) - (a.cost_usd ?? 0)
    );
}

/** The share of calls that failed; null when there were none. */
export const rateOf = (part: number, calls: number): number | null => (calls ? part / calls : null);

/** A share of calls: one decimal under 10%, so 2.1% and 1.6% do not both read 2%. */
export function ratePct(rate: number | null): string {
  if (rate === null) return '—';
  const p = 100 * rate;
  return p > 0 && p < 10 ? `${p.toFixed(1)}%` : `${Math.round(p)}%`;
}

export interface ToolRow {
  tool: string;
  calls: number;
  failures: number;
  denials: number;
  p50_ms: number | null;
  p95_ms: number | null;
  total_s: number | null;
}

/** Every tool that was called, the ones that took the most time first. Only the slowest have timings. */
export function toolRows(summary: ObserveSummary, flow: ObserveFlow | undefined): ToolRow[] {
  const timed = new Map((flow?.slow_tools ?? []).map((t) => [t.tool, t]));
  const names = new Set([
    ...Object.keys(summary.tool_calls_by_tool ?? {}),
    ...Object.keys(summary.failures_by_tool ?? {}),
    ...Object.keys(summary.denials_by_tool ?? {}),
  ]);
  return [...names]
    .map((tool) => ({
      tool,
      calls: summary.tool_calls_by_tool?.[tool] ?? 0,
      failures: summary.failures_by_tool?.[tool] ?? 0,
      denials: summary.denials_by_tool?.[tool] ?? 0,
      p50_ms: timed.get(tool)?.p50_ms ?? null,
      p95_ms: timed.get(tool)?.p95_ms ?? null,
      total_s: timed.get(tool)?.total_s ?? null,
    }))
    .sort((a, b) => (b.total_s ?? -1) - (a.total_s ?? -1) || b.calls - a.calls);
}

/** Milliseconds, at a glance: 57 ms, 5.4 s, 2.3 min. */
export function ms(v: number | null): string {
  if (v === null) return '—';
  if (v < 1000) return `${Math.round(v)} ms`;
  if (v < 60_000) return `${(v / 1000).toFixed(v < 10_000 ? 1 : 0)} s`;
  return `${(v / 60_000).toFixed(1)} min`;
}

/** The time axis every tool shares: a log scale from 10 ms to 10 min, as a percentage from its left end. */
export const RANGE = { from: 10, to: 600_000 };
export const RANGE_TICKS = [
  { ms: 100, label: '0.1 s' },
  { ms: 1000, label: '1 s' },
  { ms: 10_000, label: '10 s' },
  { ms: 100_000, label: '100 s' },
];
export const rangeAt = (v: number): number => {
  const span = Math.log10(RANGE.to / RANGE.from);
  return Math.min(
    100,
    Math.max(0, (100 * Math.log10(Math.max(v, RANGE.from) / RANGE.from)) / span)
  );
};

/** Every group's steps as one lane. */
export const allSteps = (rows: FleetRow[], cells: ObserveCells): number[] =>
  Array.from({ length: cells.buckets }, (_, i) => rows.reduce((n, r) => n + (r.steps[i] ?? 0), 0));

/** The days of a window, oldest first, with an empty one for each day nobody asked anything. */
export function dayRows(doc: ObserveSummary): ObserveDay[] {
  const known = new Map((doc.days ?? []).map((d) => [d.day, d]));
  const from = doc.timeline?.start.slice(0, 10) ?? doc.days?.[0]?.day;
  const last = doc.as_of.slice(0, 10);
  const rows: ObserveDay[] = [];
  for (
    let at = Date.parse(`${from}T00:00:00Z`);
    at <= Date.parse(`${last}T00:00:00Z`);
    at += 86_400_000
  ) {
    const day = new Date(at).toISOString().slice(0, 10);
    rows.push(known.get(day) ?? { day, prompts: 0, unpriced_prompts: 0, cost_usd: 0, groups: {} });
  }
  return rows;
}

/** The groups that cost the most over all the days, dearest first: the columns of the day table. */
export function dayColumns(days: ObserveDay[], most = 4): string[] {
  const total = new Map<string, number>();
  for (const d of days)
    for (const [k, v] of Object.entries(d.groups)) total.set(k, (total.get(k) ?? 0) + v);
  return [...total]
    .sort((a, b) => b[1] - a[1])
    .slice(0, most)
    .map(([k]) => k);
}

/** What a day cost outside the named groups. */
export const restOf = (d: ObserveDay, columns: string[]): number =>
  Math.max(0, d.cost_usd - columns.reduce((n, k) => n + (d.groups[k] ?? 0), 0));

/** What the window's sessions spent before the window began: their cost is for the whole transcript. */
export function costBefore(doc: ObserveSummary): number {
  const before = (doc.cost_usd ?? 0) - (doc.days ?? []).reduce((n, d) => n + d.cost_usd, 0);
  return before >= 0.01 * Math.max(1, doc.days?.length ?? 0) ? before : 0;
}
