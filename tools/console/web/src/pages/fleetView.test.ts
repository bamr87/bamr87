// fleetView.ts holds what the Agent fleet page says about a summary: no cost where no transcript was read,
// no rate without calls, every tool listed whether or not it was timed, and lanes that add up.
import { describe, expect, it } from 'vitest';
import type { ObserveDay, ObserveFlow, ObserveGroup, ObserveSummary } from '../api/observeTypes';
import {
  allSteps,
  costBefore,
  dayColumns,
  dayRows,
  fleetRows,
  ms,
  RANGE,
  rangeAt,
  rateOf,
  ratePct,
  restOf,
  short,
  toolRows,
} from './fleetView';

const group = (more: Partial<ObserveGroup> = {}): ObserveGroup => ({
  sessions: 1,
  working: 0,
  prompts: 1,
  tool_calls: 10,
  failures: 0,
  denials: 0,
  tokens: 0,
  cost_usd: 0,
  transcripts_read: 0,
  transcripts_missing: 1,
  steps: [0, 0, 0],
  ...more,
});
const cells = { start: '', start_ms: 0, bucket_s: 1800, buckets: 3 };
const doc = (more: Partial<ObserveSummary>): ObserveSummary => ({
  available: true,
  as_of: '',
  newest_event_age_s: 1,
  timeline: cells,
  ...more,
});

describe('groups', () => {
  const rows = fleetRows(
    doc({
      groups: {
        quiet: group(),
        '(none)': group({ steps: [1, 0, 0] }),
        bamr87: group({ steps: [0, 4, 5], cost_usd: 3, tokens: 9, transcripts_read: 1 }),
        side: group({ sessions: 0, cost_usd: 0.4, tokens: 7, transcripts_missing: 0 }),
      },
    }),
    'repo'
  );
  const by = Object.fromEntries(rows.map((r) => [r.key, r]));

  it('puts the busiest first and gives the nameless one a name and no link', () => {
    expect(rows.map((r) => r.key)).toEqual(['bamr87', '(none)', 'quiet', 'side']);
    expect(by['(none)']).toMatchObject({ label: 'No repo (a home or temp directory)', find: null });
    expect(by.bamr87).toMatchObject({ label: 'bamr87', find: 'bamr87', total: 9 });
  });

  it('has no cost where no transcript was read, and keeps the spend of a model that led no session', () => {
    expect(by.quiet).toMatchObject({ cost_usd: null, tokens: null });
    expect(by.side).toMatchObject({ cost_usd: 0.4, tokens: 7 });
  });

  it('adds every lane up, cell by cell', () => {
    expect(allSteps(rows, cells)).toEqual([1, 4, 5]);
  });

  it('reads a state as its label, which is what the sessions page filters by', () => {
    const [row] = fleetRows(doc({ groups: { needs_you: group() } }), 'state');
    expect(row).toMatchObject({ label: 'needs you', find: 'needs you' });
  });
});

describe('tools', () => {
  const flow = {
    slow_tools: [
      { tool: 'Bash', calls: 9, p50_ms: 57, p95_ms: 30_000, max_ms: 1, total_s: 90 },
      { tool: 'Agent', calls: 1, p50_ms: 257, p95_ms: 38_000, max_ms: 1, total_s: 120 },
    ],
  } as unknown as ObserveFlow;
  const summary = doc({
    tool_calls_by_tool: { Read: 40, Bash: 9, Agent: 1 },
    failures_by_tool: { Bash: 2 },
    denials_by_tool: { Write: 1 },
  });

  it('ranks by total time, then by calls, and keeps a tool that was only ever refused', () => {
    expect(toolRows(summary, flow).map((r) => r.tool)).toEqual(['Agent', 'Bash', 'Read', 'Write']);
  });

  it('says a tool has no timing rather than 0 ms, before the flow answers too', () => {
    const read = toolRows(summary, flow).find((r) => r.tool === 'Read');
    expect(read).toMatchObject({ calls: 40, p50_ms: null, p95_ms: null, total_s: null });
    expect(toolRows(summary, undefined).every((r) => r.total_s === null)).toBe(true);
  });
});

describe('numbers', () => {
  it('has a rate only when there were calls, and tells small rates apart', () => {
    expect(rateOf(0, 0)).toBeNull();
    expect(ratePct(null)).toBe('—');
    expect([0, 0.0159, 0.0216, 0.12, 1].map(ratePct)).toEqual([
      '0%',
      '1.6%',
      '2.2%',
      '12%',
      '100%',
    ]);
  });

  it('reads milliseconds at a glance', () => {
    expect([57, 5430, 30_047, 140_953, null].map(ms)).toEqual([
      '57 ms',
      '5.4 s',
      '30 s',
      '2.3 min',
      '—',
    ]);
  });

  it('shortens a count that would widen its column, and keeps a missing one a dash', () => {
    expect(short(999)).toBe('999');
    expect(short(26_817_520)).toMatch(/^26[.,]8/);
    expect(short(null)).toBe('—');
  });

  it('keeps every call time on the axis', () => {
    expect(rangeAt(RANGE.from)).toBe(0);
    expect(rangeAt(RANGE.to)).toBe(100);
    expect(rangeAt(1)).toBe(0);
    expect(rangeAt(9_000_000)).toBe(100);
    expect(rangeAt(1000)).toBeGreaterThan(rangeAt(100));
  });
});

describe('days', () => {
  const day = (d: string, groups: Record<string, number>): ObserveDay => ({
    day: d,
    prompts: 1,
    unpriced_prompts: 0,
    cost_usd: Object.values(groups).reduce((a, b) => a + b, 0),
    groups,
  });
  const summary = doc({
    as_of: '2026-12-25T14:00:00-07:00',
    timeline: { ...cells, start: '2026-12-22T12:00:00-07:00' },
    cost_usd: 20,
    days: [day('2026-12-23', { a: 5, b: 1 }), day('2026-12-25', { a: 1, c: 3, d: 2 })],
  });

  it('draws the days nobody asked anything as empty ones', () => {
    expect(dayRows(summary).map((d) => [d.day.slice(5), d.cost_usd])).toEqual([
      ['12-22', 0],
      ['12-23', 6],
      ['12-24', 0],
      ['12-25', 6],
    ]);
    expect(dayRows(doc({}))).toEqual([]);
  });

  it('names the dearest groups and adds the others up', () => {
    const rows = dayRows(summary);
    const named = dayColumns(rows, 2);
    expect(named).toEqual(['a', 'c']);
    expect(rows.map((d) => restOf(d, named))).toEqual([0, 1, 0, 2]);
  });

  it('says what was spent before the window, unless it is only rounding', () => {
    expect(costBefore(summary)).toBe(8);
    expect(costBefore({ ...summary, cost_usd: 12.01 })).toBe(0);
  });
});
