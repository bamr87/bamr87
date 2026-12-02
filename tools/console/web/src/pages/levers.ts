// What acting on an attention finding means, apart from the Overview's components: a page file
// that exports only components is one Vite's Fast Refresh can swap in place, so editing the
// Overview no longer reloads the tab (and ends a paired assistant session with it).
import type { Attention } from '../api/types';
import { to } from '../lib/links';

/** What acting on a finding means: an operation, or the page that owns the lever. */
export function leverFor(a: Attention): { op?: string; params?: Record<string, unknown>; page?: string; label: string } | null {
  if (a.kind === 'coverage-gap' && /oauth/i.test(a.summary)) return { op: 'secrets-plan', label: 'Plan rotation' };
  // A standard-gap finding is one lever's whole group: the kit upgrade is an
  // operation, every other lever is worked from the rebuild plan.
  if (a.kind === 'standard-gap') {
    return a.lever === 'kit-upgrade'
      ? { op: 'deploy-gaps', params: { upgrade: true }, label: 'Upgrade seeds (dry run)' }
      : { page: `${to.harnesses()}?lever=${a.lever ?? ''}`, label: 'Open the rebuild plan' };
  }
  switch (a.kind) {
    case 'coverage-gap': return { op: 'deploy-gaps', label: 'Deploy kit (dry run)' };
    case 'kit-drift':
    case 'auth-drift': return { op: 'deploy-gaps', params: { upgrade: true }, label: 'Upgrade seeds (dry run)' };
    case 'harness-failing': return { op: 'remediate', label: 'Build fix queue' };
    case 'budget-breach': return { page: to.config('harnesses'), label: 'Budget settings' };
    case 'cost-trend': return { page: to.costs(), label: 'Open costs' };
    case 'throughput-fleet':
    case 'throughput-repo':
    case 'schedule-collision': return { page: a.repo ? to.schedules(a.repo) : to.schedules(), label: 'Open schedules' };
    default: return null;
  }
}

/** One key per lever, so the findings one run (or one page) works sit together. */
export function leverKey(a: Attention): string {
  const l = leverFor(a);
  if (!l) return `hand:${a.kind}`;
  // Page levers group by what the button says (each row still opens its own plan); operations by what they run.
  return l.op ? `op:${l.op}:${JSON.stringify(l.params ?? {})}` : `page:${l.label}`;
}
