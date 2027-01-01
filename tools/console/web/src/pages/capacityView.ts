import type { FleetNode, Trend } from '../api/types';

export const tokenKeys = ['input_tokens', 'output_tokens', 'cache_read_tokens', 'cache_write_tokens'] as const;
type TokenKey = typeof tokenKeys[number];
export interface UsageLedger {
  generated?: string;
  window_days?: number;
  totals?: { ci_unpriced_runs?: number };
  by_repo?: Partial<Record<TokenKey, number>>[];
}
const valid = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v >= 0;

/** A missing counter makes the total unknown, including on partial older snapshots. */
export function reportedTokens(ledger: UsageLedger, key: TokenKey) {
  if (!ledger.by_repo?.length) return null;
  let total = 0;
  for (const row of ledger.by_repo) {
    const value = row[key];
    if (!valid(value) || !Number.isSafeInteger(value)) return null;
    total += value;
  }
  return Number.isSafeInteger(total) ? total : null;
}

export function projection(trend?: Trend) {
  const limit = trend?.budget_monthly;
  const demand = trend?.projected_monthly;
  if (!valid(limit) || !valid(demand)) return null;
  return { limit, demand, balance: limit - demand, load: limit > 0 ? demand / limit * 100 : null };
}

export function available(node: FleetNode) {
  return node.enabled && node.probed && node.status === 'up' && node.reachable === true ? node.capacity : null;
}

export interface Requirement {
  resource: string;
  unit: string;
  supply: number;
  unavailable: number;
  used: number;
  committed: number;
  perJob: number;
  advisory?: boolean;
}

/** Whole jobs on one route, one time bucket. Quantities are entered as whole base units. */
export function batchPlan(quantity: number, requirements: Requirement[]) {
  const whole = (n: number) => Number.isSafeInteger(n) && n >= 0;
  if (!whole(quantity) || !requirements.length) return null;
  const seen = new Set<string>();
  const rows = [];
  for (const r of requirements) {
    const name = r.resource.trim().toLowerCase();
    if (!name || seen.has(name) || !r.unit.trim()) return null;
    seen.add(name);
    const demand = quantity * r.perJob;
    const claims = r.unavailable + r.used + r.committed;
    if (![r.supply, r.unavailable, r.used, r.committed, r.perJob, claims, demand].every(whole)
        || !r.perJob || !whole(claims + demand)) return null;
    const balance = r.supply - claims;
    const free = Math.max(0, balance);
    const jobs = Math.floor(free / r.perJob);
    rows.push({ ...r, demand, balance, jobs, shortfall: Math.max(0, demand - balance) });
  }
  const hard = rows.filter(r => !r.advisory);
  if (!hard.length) return null;
  const feasible = Math.min(quantity, ...hard.map(r => r.jobs));
  const limiting = hard.filter(r => r.jobs === feasible && feasible < quantity).map(r => r.resource);
  return { rows, feasible, remaining: quantity - feasible, limiting };
}
