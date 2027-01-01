import { describe, expect, it } from 'vitest';
import type { FleetNode } from '../api/types';
import { available, projection, reportedTokens, batchPlan } from './capacityView';

describe('Resource readings', () => {
  it('shows overload without clamping it to 100%', () => {
    const result = projection({ projected_monthly: 301.96, budget_monthly: 200 });
    expect(result?.balance).toBeCloseTo(-101.96);
    expect(result?.load).toBeCloseTo(150.98);
  });
  it('keeps zero supply distinct from absent supply', () => {
    expect(projection({ projected_monthly: 5, budget_monthly: 0 })).toEqual({ limit: 0, demand: 5, balance: -5, load: null });
    expect(projection({ projected_monthly: 5 })).toBeNull();
    expect(projection({ projected_monthly: NaN, budget_monthly: 1 })).toBeNull();
  });
  it('separates token classes and rejects incomplete totals', () => {
    const ledger = { by_repo: [{ input_tokens: 2, cache_read_tokens: 40 }, { input_tokens: 0 }] };
    expect(reportedTokens(ledger, 'input_tokens')).toBe(2);
    expect(reportedTokens(ledger, 'cache_read_tokens')).toBeNull();
    expect(reportedTokens({}, 'input_tokens')).toBeNull();
  });
  it('does not count declared capacity or an old reading from an offline node', () => {
    const node = { enabled: true, probed: true, status: 'up', reachable: true, capacity: { cpus: 4 } } as FleetNode;
    expect(available(node)?.cpus).toBe(4);
    expect(available({ ...node, enabled: false })).toBeNull();
    expect(available({ ...node, reachable: null })).toBeNull();
    expect(available({ ...node, status: 'unknown' })).toBeNull();
    expect(available({ ...node, probed: false })).toBeNull();
  });
});

describe('Weekly finite capacity', () => {
  const gpu = { resource: 'GPU', unit: 'min', supply: 480, unavailable: 50, used: 30, committed: 40, perJob: 24 };
  const tokens = { ...gpu, resource: 'Output', unit: 'tokens', supply: 100120, perJob: 8000 };
  it('nets each deduction once and changes the constraint with supply', () => {
    const plan = batchPlan(20, [gpu, tokens]);
    expect(plan).toMatchObject({ feasible: 12, remaining: 8, limiting: ['Output'] });
    expect(plan?.rows[0]).toMatchObject({ balance: 360, demand: 480, shortfall: 120, jobs: 15 });
    expect(batchPlan(20, [gpu, { ...tokens, supply: 160120 }])?.limiting).toEqual(['GPU']);
  });
  it('shows co-constraints, protects existing overages and leaves review uncapped', () => {
    const review = { ...gpu, resource: 'Review', advisory: true, supply: 0 };
    expect(batchPlan(20, [gpu, review])?.feasible).toBe(15);
    expect(batchPlan(20, [gpu, { ...gpu, resource: 'CI' }])?.limiting).toEqual(['GPU', 'CI']);
    expect(batchPlan(1, [{ ...gpu, supply: 10 }])?.rows[0]).toMatchObject({ balance: -110, jobs: 0, shortfall: 134 });
    expect(batchPlan(0, [gpu])?.limiting).toEqual([]);
  });
  it('rejects ambiguous, blank and unsafe requirements', () => {
    expect(batchPlan(20, [gpu, gpu])).toBeNull();
    for (const perJob of [0, NaN, -2, 0.5, Number.MAX_SAFE_INTEGER]) {
      expect(batchPlan(20, [{ ...gpu, perJob }])).toBeNull();
    }
  });
});
