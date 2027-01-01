import type { StateDoc } from '../api/types';
import { to } from '../lib/links';

export const views = ['Review', 'Manage', 'Observe', 'Track', 'Capacity', 'Test', 'Evaluate'] as const;
export type View = typeof views[number];

export function factoryView(value: string | null): View {
  return views.find(v => v.toLowerCase() === value) ?? 'Review';
}

type Destination = [label: string, path: string, description: string];
export const destinations: Record<View, Destination[]> = {
  Review: [
    ['Inbox', to.inbox(), 'Investigate flagged issues and workflow failures.'],
    ['PR queue', to.prs(), 'Review evidence, holds and merge decisions.'],
    ['Harness gaps', to.harnesses('gaps'), 'Inspect missing controls by repository.'],
  ],
  Manage: [
    ['GitHub Projects', to.ghProjects({ view: 'board' }), 'Select Fleet #14 to review board fields and changes.'],
    ['Switches', to.switches(), 'Inspect configured controls and their scope.'],
    ['Operations', to.ops(), 'Review available actions and confirmation requirements.'],
    ['Nodes', to.nodes(), 'Check workload placement and capacity.'],
    ['Containers', to.containers(), 'Inspect services and environments.'],
    ['Architecture', to.project('arch'), 'Open the architecture studio repository in the fleet.'],
  ],
  Observe: [
    ['Agent sessions', to.agentSessions(), 'Follow agent activity and tool calls.'],
    ['Traces', to.observe('traces'), 'Inspect runs and spans.'],
    ['Logs', to.observe('logs'), 'Investigate execution failures.'],
    ['Metrics', to.observe('metrics'), 'Compare operational trends.'],
    ['Costs', to.costs(), 'Review spend and Actions usage.'],
    ['Jobs', to.jobs(), 'Open job output and diagnostics.'],
  ],
  Track: [
    ['Work board', to.work({ view: 'flow' }), 'Follow intake through implementation and review.'],
    ['Roadmap', to.roadmap(), 'Trace planned work by project.'],
    ['Features', to.features(), 'Find feature IDs and requirements.'],
    ['Releases', to.releases(), 'Follow release readiness and delivery.'],
  ],
  Capacity: [], // Capacity renders its own source links beside the figures.
  Test: [
    ['Workflows', to.workflows(), 'Inspect workflow definitions and checks.'],
    ['Dependency graph', to.graphTool('check'), 'Check the relationships between fleet assets.'],
    ['Job history', to.jobs(), 'Review completed checks and their logs.'],
  ],
  Evaluate: [
    ['Health', to.health(), 'Compare the scorecard with its thresholds.'],
    ['Learning', to.learning(), 'Review outcomes across loops.'],
    ['Refine', to.refine(), 'Inspect proposed lessons and their evidence.'],
  ],
};

export const checks = {
  Test: [
    ['tests', 'Control-plane fixtures'], ['drift', 'Drift report'],
    ['schema-lint', 'Schema checks'], ['workflows-lint', 'Workflow lint'],
  ],
  Evaluate: [
    ['observe-evaluate', 'Phoenix evaluation'], ['refine-surface', 'Harness surface'],
    ['refine-library-check', 'Experience library'],
  ],
} as const;

export function checkPath(id: string) {
  return to.op(id, id === 'observe-evaluate' ? { dry_run: true, days: 1 } : undefined);
}


const valid = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0;

export function factorySignals(s: Pick<StateDoc, 'pipeline' | 'health' | 'harnesses'>) {
  const stages = s.pipeline?.totals?.stages as Record<string, unknown> | undefined;
  const { blocked, hold } = stages ?? {};
  const h = s.harnesses;
  const graded = h?.catalog?.graded ?? h?.totals?.harnesses_graded;
  const met = h?.catalog?.conformant ?? h?.totals?.harnesses_conformant;
  const wires = s.health?.trip_wires;
  return [
    { label: 'Blocked or held', count: valid(blocked) && valid(hold) ? blocked + hold : null,
      date: s.pipeline?.generated_at, path: to.work({ view: 'flow' }) },
    { label: 'Workflow gaps', count: valid(graded) && graded > 0 && valid(met) && met <= graded ? graded - met : null,
      date: h?.generated_at, path: to.harnesses('gaps') },
    { label: 'Tripped signals', count: wires?.length ? wires.filter(w => w.tripped).length : null,
      date: s.health?.generated_at, path: to.health() },
  ];
}
