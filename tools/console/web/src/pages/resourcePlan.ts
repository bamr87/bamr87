import type { Requirement } from './capacityView';

export interface OrderResult {
  id: string;
  needed: number;
  feasible: number;
  remaining: number;
  status: 'full' | 'partial' | 'deferred' | 'unknown';
  limiting: string[];
  unknown: string[];
}
export interface ResourcePlan {
  schema: 'fleet-capacity/v1';
  advisoryOnly: true;
  rows: { resource: string; balance: number | null; demand: number; allocated: number; remaining: number | null; shortfall: number | null }[];
  orders: OrderResult[];
}

export function scenario(resources: Requirement[], quantity: number, second: number | null, rates: number[]) {
  const make = (id: string, count: number, units: number[]) => ({
    id, quantity: count, requirements: Object.fromEntries(resources.map((r, i) => [r.resource, units[i]])),
  });
  const orders = [make('A', quantity, resources.map(r => r.perJob))];
  if (second !== null) orders.push(make('B', second, rates));
  return {
    schema: 'fleet-capacity/v1', period: 'week',
    resources: resources.map(({ perJob: _, ...pool }) => pool), orders,
  };
}
