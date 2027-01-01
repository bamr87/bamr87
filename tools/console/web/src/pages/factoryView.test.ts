import { describe, expect, it } from 'vitest';
import type { StateDoc } from '../api/types';
import { checkPath, checks, destinations, factorySignals, factoryView, views } from './factoryView';

describe('Overview factory navigation', () => {
  it('supports direct links and falls back to review', () => {
    for (const name of views) {
      expect(factoryView(name.toLowerCase())).toBe(name);
      if (name === 'Capacity') continue;
      expect(destinations[name].length).toBeGreaterThan(0);
      for (const [, path] of destinations[name]) expect(path).toMatch(/^\/[a-z]/);
    }
    expect(factoryView(null)).toBe('Review');
    expect(factoryView('unknown')).toBe('Review');
  });
  it('only navigates to operation forms and presets evaluation to a one-day dry run', () => {
    for (const [op] of [...checks.Test, ...checks.Evaluate]) {
      const url = new URL(checkPath(op), 'https://example.test');
      expect(url.pathname).toBe('/ops/' + op);
      expect(JSON.parse(url.searchParams.get('params') ?? '{}')).toEqual(
        op === 'observe-evaluate' ? { dry_run: true, days: 1 } : {},
      );
    }
  });
});

describe('Factory evidence', () => {
  const doc: Pick<StateDoc, 'pipeline' | 'health' | 'harnesses'> = {
    pipeline: { totals: { stages: { blocked: 51, hold: 19 } }, generated_at: 'Dec 31' },
    health: { trip_wires: [{ id: 'a', summary: 'a', tripped: false }] },
    harnesses: { totals: { harnesses_graded: 117, harnesses_conformant: 88 }, generated_at: 'Dec 19' },
  };
  it('keeps source times separate and preserves measured zeros', () => {
    expect(factorySignals(doc).map(x => [x.count, x.date])).toEqual([[70, 'Dec 31'], [29, 'Dec 19'], [0, undefined]]);
  });
  it('distinguishes absent, partial and inconsistent inputs from good results', () => {
    for (const stages of [undefined, { blocked: 0 }, { blocked: '1', hold: 2 }, { blocked: -1, hold: 2 }]) {
      expect(factorySignals({ pipeline: { totals: { stages } }, health: { trip_wires: [] },
        harnesses: { catalog: { graded: 3, conformant: 4 } } }).map(x => x.count)).toEqual([null, null, null]);
    }
  });
});
