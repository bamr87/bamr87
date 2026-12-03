// agentsView.ts holds the rules the Agents pages apply to the loop index: a
// filter keeps a loop only when every part of it matches (kind, AI only, with
// errors or warnings, and text in its id, title, models or switches); every
// finding is shown once, errors first; the copies of a cron are each marked
// when they disagree with the contract; a setting's value reads in one line;
// and a Loops-page id resolves to the loop's own id. The fixtures are trimmed
// copies of real /api/orchestration records.
import { describe, expect, it } from 'vitest';
import type { LoopRecord, LoopSetting, OrchFinding } from '../api/orchestrationTypes';
import {
  allFindings, canonicalId, cap, configSection, cronCopies, filterLoops, filterSettings, formatValue, gateLabel, haystack, loopFlags,
  loopModels, mainCron, modelList, NO_FILTER, settingsTally, severityCounts, severityTone, splitFindings, twoStateKeys,
} from './agentsView';

function loop(id: string, more: Partial<LoopRecord> = {}): LoopRecord {
  return {
    id, title: `${id} loop`, kind: 'scheduled', ai: false, workflow: `.github/workflows/${id}.yml`, entry: null, doc: null, blocks: [],
    console: null, schedule: { key: null, contract: null, workflow: [], human: null }, switches: [], agents: [], models: [],
    budget: { call_sites: {}, per_run_usd: null }, learning: { keys: [], mode: 'shadow' }, graph_node: null, findings: [], ...more,
  };
}

const finding = (severity: OrchFinding['severity'], rule: string, loopId: string | null, more: Partial<OrchFinding> = {}): OrchFinding =>
  ({ severity, rule, loop: loopId, path: null, message: `${rule} in ${loopId ?? 'the index'}`, ...more });

const SCOUT = loop('repo-scout', {
  ai: true,
  schedule: { key: 'repo_scout', contract: '37 4 * * *', workflow: ['37 4 * * *'], human: 'daily 04:37 UTC' },
  switches: [{
    key: 'hub/repo-scout', group: 'hub-loops', gate: 'repo_variable', name: 'REPO_SCOUT_ENABLED', semantics: 'opt_in', default: 'off',
    state: 'unverified', verified: false, cron: '37 4 * * *', variable_value: null, flip: 'gh variable set REPO_SCOUT_ENABLED --body true',
  }],
  agents: [{
    id: 'ci:bamr87:repo-scout', kind: 'ci-scheduled', category: 'ci-agent-step', where: '.github/workflows/repo-scout.yml', model: 'claude-sonnet-5-5',
    per_run_usd: 8, trigger: 'schedule', switch: 'hub/repo-scout', kpis: {}, reads: ['registry'], run_record: 'lake', local_entry: null, gaps: [], graph_node: null,
  }],
  models: ['claude-sonnet-5-5'],
  learning: { keys: ['repo-scout'], mode: 'shadow' },
  console: { id: 'repo_scout', outputs: [], ops: ['scout'] },
  findings: [finding('info', 'agent-gaps', 'repo-scout')],
});

const REVIEW = loop('pr-review', {
  kind: 'event', ai: true,
  switches: [
    { key: 'hub/pr-review', group: null, gate: 'repo_variable', name: 'PR_REVIEW_ENABLED', semantics: 'opt_out', default: 'on', state: 'unverified', verified: false, cron: null, variable_value: null, flip: null },
    { key: 'hub/pr-readiness', group: null, gate: 'repo_variable', name: 'PR_READINESS_ENABLED', semantics: 'opt_in', default: 'off', state: 'unverified', verified: false, cron: null, variable_value: 'true', flip: null },
  ],
  findings: [
    finding('warn', 'switch-unrecorded', 'pr-review', {
      path: 'variables.PR_READINESS_ENABLED',
      message: "switches.loops.hub/pr-readiness has not recorded a flip (state unverified), but variables.PR_READINESS_ENABLED projects 'true', which turns it on against its default off",
    }),
    finding('info', 'agent-gaps', 'pr-review'),
  ],
});

const SWEEP = loop('weekly', {
  kind: 'local', ai: true, workflow: null, entry: 'tools/weekly/cli.py', schedule: { key: null, contract: null, workflow: null, human: null },
  agents: [{
    id: 'local:conflict-sweep', kind: 'local-job', category: 'scheduled-local-job', where: null, model: ['claude-haiku-5-5', 'claude-sonnet-5-5'],
    per_run_usd: 1.5, trigger: null, switch: null, kpis: {}, reads: [], run_record: null, local_entry: null, gaps: [], graph_node: null,
  }],
});

const PULSE = loop('fleet-pulse', {
  schedule: { key: 'fleet_pulse', contract: '37 5 * * *', workflow: ['7 5 * * *'], human: 'daily 05:37 UTC' },
  findings: [finding('warn', 'cron-drift', 'fleet-pulse', { message: "schedule.fleet_pulse is '37 5 * * *' but the workflow runs 7 5 * * *" })],
});

const LOOPS = [SCOUT, REVIEW, SWEEP, PULSE];

describe('filterLoops', () => {
  it('keeps every loop with no filter', () => {
    expect(filterLoops(LOOPS, NO_FILTER).map((l) => l.id)).toEqual(['repo-scout', 'pr-review', 'weekly', 'fleet-pulse']);
  });

  it('keeps one kind', () => {
    expect(filterLoops(LOOPS, { ...NO_FILTER, kind: 'event' }).map((l) => l.id)).toEqual(['pr-review']);
    expect(filterLoops(LOOPS, { ...NO_FILTER, kind: 'mention' })).toEqual([]);
  });

  it('keeps only the loops that run a model', () => {
    expect(filterLoops(LOOPS, { ...NO_FILTER, aiOnly: true }).map((l) => l.id)).toEqual(['repo-scout', 'pr-review', 'weekly']);
  });

  it('counts errors and warnings as findings, never a note alone', () => {
    expect(filterLoops(LOOPS, { ...NO_FILTER, withFindings: true }).map((l) => l.id)).toEqual(['pr-review', 'fleet-pulse']);
  });

  it('searches the id, title, models and switches, ignoring case and the space around it', () => {
    expect(filterLoops(LOOPS, { ...NO_FILTER, q: '  SONNET ' }).map((l) => l.id)).toEqual(['repo-scout', 'weekly']);
    expect(filterLoops(LOOPS, { ...NO_FILTER, q: 'PR_READINESS' }).map((l) => l.id)).toEqual(['pr-review']);
    expect(filterLoops(LOOPS, { ...NO_FILTER, q: 'hub/repo-scout' }).map((l) => l.id)).toEqual(['repo-scout']);
  });

  it('needs every part to match', () => {
    expect(filterLoops(LOOPS, { kind: 'scheduled', aiOnly: true, withFindings: true, q: '' })).toEqual([]);
    expect(filterLoops(LOOPS, { kind: 'scheduled', aiOnly: true, withFindings: false, q: 'scout' }).map((l) => l.id)).toEqual(['repo-scout']);
  });

  it('reads the haystack from the loop alone', () => {
    expect(haystack(SCOUT)).toContain('repo_scout_enabled');
    expect(haystack(SCOUT)).toContain('claude-sonnet-5-5');
  });
});

describe('models', () => {
  it('reads one model, several, or none as a list', () => {
    expect(modelList('claude-haiku-5-5')).toEqual(['claude-haiku-5-5']);
    expect(modelList(['a', 'b'])).toEqual(['a', 'b']);
    expect(modelList(null)).toEqual([]);
    expect(modelList('')).toEqual([]);
  });

  it('adds the models only the agents name, once each', () => {
    expect(loopModels(SWEEP)).toEqual(['claude-haiku-5-5', 'claude-sonnet-5-5']);
    expect(loopModels(SCOUT)).toEqual(['claude-sonnet-5-5']);
  });
});

describe('findings', () => {
  it('counts by severity', () => {
    expect(severityCounts(REVIEW.findings)).toEqual({ error: 0, warn: 1, info: 1 });
    expect(severityCounts([])).toEqual({ error: 0, warn: 0, info: 0 });
  });

  it('tones an error crit, a warning warn and a note info', () => {
    expect(['error', 'warn', 'info'].map((s) => severityTone(s as OrchFinding['severity']))).toEqual(['crit', 'warn', 'info']);
  });

  it('shows every finding of the index once, errors first, a loop’s own as well as the list’s', () => {
    const global = finding('error', 'switch-unclaimed', null);
    const onlyOnLoop = finding('warn', 'cron-drift', 'x');
    const doc = { findings: [...REVIEW.findings, global], loops: [REVIEW, loop('x', { findings: [onlyOnLoop] })] };
    const all = allFindings(doc);
    expect(all.map((f) => [f.severity, f.rule, f.loop])).toEqual([
      ['error', 'switch-unclaimed', null],
      ['warn', 'switch-unrecorded', 'pr-review'],
      ['warn', 'cron-drift', 'x'],
      ['info', 'agent-gaps', 'pr-review'],
    ]);
  });

  it('keeps the notes apart from the errors and warnings', () => {
    const { loud, info } = splitFindings(allFindings({ findings: [], loops: LOOPS }));
    expect(loud.map((f) => f.rule)).toEqual(['cron-drift', 'switch-unrecorded']);
    expect(info.map((f) => f.loop)).toEqual(['pr-review', 'repo-scout']);
  });

  it('flags a cron that drifted and a switch with two records', () => {
    expect(loopFlags(PULSE).cronDrift).toHaveLength(1);
    expect(loopFlags(PULSE).twoStates).toHaveLength(0);
    expect(loopFlags(REVIEW).twoStates).toHaveLength(1);
    expect(loopFlags(SCOUT)).toEqual({ cronDrift: [], twoStates: [] });
  });

  it('names the switch a two-records finding is about, not its neighbours', () => {
    expect([...twoStateKeys(REVIEW)]).toEqual(['hub/pr-readiness']);
    expect(twoStateKeys(SCOUT).size).toBe(0);
  });

  it('flags two recorded states the same way as a flip never recorded', () => {
    const recorded = loop('pr-ai-review', {
      switches: [{ ...REVIEW.switches[1], key: 'hub/pr-ai-review', name: 'PR_AI_REVIEW_ENABLED', state: 'off' }],
      findings: [finding('warn', 'switch-two-states', 'pr-ai-review', {
        path: 'variables.PR_AI_REVIEW_ENABLED',
        message: "switches.loops.hub/pr-ai-review records off, but variables.PR_AI_REVIEW_ENABLED projects 'true' (on) — two records of one switch",
      })],
    });
    expect(loopFlags(recorded).twoStates).toHaveLength(1);
    expect([...twoStateKeys(recorded)]).toEqual(['hub/pr-ai-review']);
  });
});

describe('cronCopies', () => {
  it('lists the contract, the workflow’s crons and each switch’s, all agreeing', () => {
    expect(cronCopies(SCOUT)).toEqual([
      { where: 'schedule.repo_scout', cron: '37 4 * * *', mismatch: false },
      { where: '.github/workflows/repo-scout.yml', cron: '37 4 * * *', mismatch: false },
      { where: 'switches.loops.hub/repo-scout.cron', cron: '37 4 * * *', mismatch: false },
    ]);
  });

  it('marks a workflow cron that is not the contract', () => {
    expect(cronCopies(PULSE).filter((c) => c.mismatch).map((c) => c.cron)).toEqual(['7 5 * * *']);
  });

  it('accepts a workflow that runs the contract among other crons', () => {
    const twice = loop('t', { schedule: { key: 't', contract: '7 1 * * *', workflow: ['7 1 * * *', '7 13 * * *'], human: null } });
    expect(cronCopies(twice).some((c) => c.mismatch)).toBe(false);
  });

  it('marks a switch that restates another cron', () => {
    const sw = { ...SCOUT.switches[0], cron: '37 6 * * *' };
    expect(cronCopies({ ...SCOUT, switches: [sw] }).at(-1)).toEqual({ where: 'switches.loops.hub/repo-scout.cron', cron: '37 6 * * *', mismatch: true });
  });

  it('has nothing for a loop with no cron', () => {
    expect(cronCopies(REVIEW)).toEqual([]);
    expect(cronCopies(SWEEP)).toEqual([]);
    expect(mainCron(SWEEP)).toBeNull();
    expect(mainCron(PULSE)).toBe('37 5 * * *');
  });
});

describe('settings', () => {
  const rows: LoopSetting[] = [
    { path: 'schedule.repo_scout', value: '37 4 * * *', source: 'schedule', editable: true, kind: 'cron' },
    { path: 'scout.enabled', value: true, source: 'scout', editable: false, kind: null },
    { path: 'scout.kinds', value: ['feature', 'fix', 'update'], source: 'scout', editable: false, kind: null },
    { path: 'budget.call_sites."repo-scout.yml:scout"', value: 8, source: 'budget', editable: false, kind: null },
  ];

  it('reads a value in one line', () => {
    expect(formatValue(true)).toBe('on');
    expect(formatValue(false)).toBe('off');
    expect(formatValue(8)).toBe('8');
    expect(formatValue('ai-scout')).toBe('ai-scout');
    expect(formatValue(['feature', 'fix'])).toBe('feature, fix');
    expect(formatValue([])).toBe('[]');
    expect(formatValue(null)).toBe('—');
    expect(formatValue({ variable: 'X', loop: 'hub/x' })).toBe('{"variable":"X","loop":"hub/x"}');
    expect(formatValue([{ a: 1 }, 'b'])).toBe('{"a":1}, b');
  });

  it('sends an editable setting to its Config section, the path’s first segment', () => {
    expect(configSection('schedule.repo_scout')).toBe('schedule');
    expect(configSection('budget.call_sites."repo-scout.yml:scout"')).toBe('budget');
    expect(configSection('weekly')).toBe('weekly');
  });

  it('filters by path, value or source', () => {
    expect(filterSettings(rows, '').length).toBe(4);
    expect(filterSettings(rows, 'FIX').map((r) => r.path)).toEqual(['scout.kinds']);
    expect(filterSettings(rows, 'budget').map((r) => r.path)).toEqual(['budget.call_sites."repo-scout.yml:scout"']);
    expect(filterSettings(rows, 'on').map((r) => r.path)).toContain('scout.enabled');
  });

  it('counts the settings and the editable ones', () => {
    expect(settingsTally(rows)).toEqual({ total: 4, editable: 1 });
  });
});

describe('small words', () => {
  it('resolves a Loops-page id to the loop’s own id', () => {
    expect(canonicalId(LOOPS, 'repo-scout')).toBe('repo-scout');
    expect(canonicalId(LOOPS, 'repo_scout')).toBe('repo-scout');
    expect(canonicalId(LOOPS, 'nope')).toBeNull();
  });

  it('writes a cap in whole dollars or cents', () => {
    expect(cap(8)).toBe('$8');
    expect(cap(1.5)).toBe('$1.50');
    expect(cap(0)).toBe('$0');
    expect(cap(null)).toBe('—');
  });

  it('names a gate by what it reads', () => {
    expect(gateLabel('repo_variable', 'REPO_SCOUT_ENABLED')).toBe('vars.REPO_SCOUT_ENABLED');
    expect(gateLabel('fleet_config', 'weekly.enabled')).toBe('weekly.enabled');
    expect(gateLabel('none', null)).toBe('no switch');
  });
});
