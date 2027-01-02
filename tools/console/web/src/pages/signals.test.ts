// What the Overview and the Nodes page may claim from their inputs: a reading that is missing, undated
// or old is unknown and keeps its date, a cut list says so, and a node's states stay apart.
import { describe, expect, it } from 'vitest';
import type { FleetNode } from '../api/types';
import {
  asOf,
  attentionCount,
  budgetVerdict,
  dayCost,
  daysBetween,
  engineUnavailable,
  fleetHealth,
  healthInputs,
  inputState,
  judgedAgo,
  measuredCapacity,
  nodeView,
  readingNote,
  readingsAtCap,
  recordedVerdict,
  scanLabel,
  scheduleStates,
  signalVerdict,
  sweepGap,
  wireVerdict,
} from './signals';

const HOMES = { harness_registry: { op: 'harnesses-offline' }, ai_usage: { op: 'ai-usage' }, issue_pipeline: { op: 'issues' }, engagements: {} };

describe('signalVerdict', () => {
  it('names the stale regenerated signals and keeps a hand-kept one apart, as on 2026-12-02', () => {
    const v = signalVerdict({
      harness_registry: { present: true, age_days: 9.9 },
      ai_usage: { present: true, age_days: 9.9 },
      issue_pipeline: { present: true, age_days: 1.8 },
      engagements: { present: true, age_days: 132 },
    }, HOMES);
    expect(v.stale.map((x) => x.key)).toEqual(['harness_registry', 'ai_usage']);
    expect(v.regenerated).toBe(3);
    expect(v.handKept).toEqual([{ key: 'engagements', age: 132 }]);
    expect(v.tone).toBe('crit'); // past a week
  });

  it('warns between three days and a week, and is good when every regenerated signal is fresh', () => {
    expect(signalVerdict({ ai_usage: { present: true, age_days: 4 } }, HOMES).tone).toBe('warn');
    const fresh = signalVerdict({ ai_usage: { present: true, age_days: 0.2 }, engagements: { present: true, age_days: 400 } }, HOMES);
    expect(fresh.tone).toBe('good');
    expect(fresh.fresh).toBe(1);
    expect(fresh.stale).toEqual([]);
  });

  it('is critical when a signal is missing, and says nothing it never measured', () => {
    expect(signalVerdict({ ai_usage: { present: false } }, HOMES)).toMatchObject({ missing: ['ai_usage'], tone: 'crit' });
    expect(signalVerdict({}, HOMES)).toMatchObject({ regenerated: 0, tone: 'info' });
    expect(signalVerdict({ ai_usage: { present: true, age_days: null } }, HOMES)).toMatchObject({
      regenerated: 0,
      undated: ['ai_usage'],
      tone: 'warn',
    });
  });
});

describe('judgedAgo', () => {
  it('reports an age only past a day', () => {
    expect(judgedAgo(9.9)).toBe(9.9);
    expect(judgedAgo(0.5)).toBeNull();
    expect(judgedAgo(undefined)).toBeNull();
  });
});

describe('inputState and asOf', () => {
  it('tells current, stale, undated and missing apart', () => {
    expect(inputState({ present: true, age_days: 3 })).toBe('current');
    expect(inputState({ present: true, age_days: 3.1 })).toBe('stale');
    expect(inputState({ present: true, age_days: 9 }, 10)).toBe('current');
    expect(inputState({ present: true, age_days: null })).toBe('undated');
    expect(inputState({ present: false })).toBe('missing');
    expect(inputState(undefined)).toBe('missing');
  });

  it('dates a reading and adds its age once it is past a day', () => {
    expect(asOf({ present: true, generated_at: '2026-12-19 06:04 UTC', age_days: 12.1 })).toBe(
      '2026-12-19, 12d old'
    );
    expect(asOf({ present: true, generated_at: '2026-12-31 07:41 UTC', age_days: 0 })).toBe(
      '2026-12-31'
    );
    expect(asOf({ present: true, generated_at: null, age_days: null })).toBe('undated');
    expect(asOf(undefined)).toBe('missing');
  });

  it('measures the days between the stamps the generators write', () => {
    expect(daysBetween('2026-12-19 06:00 UTC', '2026-12-31 18:00 UTC')).toBe(12.5);
    expect(daysBetween('2026-12-19', '2026-12-20T00:00:00Z')).toBe(1);
    expect(daysBetween(undefined, '2026-12-31 18:00 UTC')).toBeNull();
  });
});

describe('fleetHealth', () => {
  it('counts green out of the scored repos only', () => {
    expect(
      fleetHealth({ scored: 34, unscored: 11, totals: { repos_red: 9, repos_amber: 19 } })
    ).toMatchObject({ scored: 34, unscored: 11, green: 6, tone: 'crit', label: '9 red' });
    expect(fleetHealth({ scored: 34, totals: { repos_red: 0, repos_amber: 0 } })).toMatchObject({
      green: 34,
      tone: 'good',
      label: 'all green',
    });
  });

  it('is unknown without a scored count, and never all green', () => {
    expect(fleetHealth({ totals: { repos_red: 0, repos_amber: 0 } })).toMatchObject({
      green: null,
      tone: 'info',
      label: 'unknown',
    });
    expect(fleetHealth({ totals: {} })).toMatchObject({
      red: null,
      amber: null,
      green: null,
      label: 'unknown',
    });
    expect(fleetHealth({ scored: 0, totals: { repos_red: 0, repos_amber: 0 } }).label).toBe(
      'unknown'
    );
    expect(fleetHealth({ totals: { repos_red: 9, repos_amber: 19 } })).toMatchObject({
      green: null,
      label: '9 red',
    });
  });

  it('gives no green count when the counts contradict each other', () => {
    expect(fleetHealth({ scored: 5, totals: { repos_red: 4, repos_amber: 3 } }).green).toBeNull();
  });
});

describe('budgetVerdict', () => {
  const now = '2026-12-31 08:00 UTC';
  const current = { present: true, generated_at: '2026-12-31 05:39 UTC', age_days: 0.1 };
  const old = { present: true, generated_at: '2026-12-19 05:39 UTC', age_days: 12.1 };
  const over = { projected_monthly: 301.96, budget_monthly: 200 };

  it('judges a current projection against its ceiling', () => {
    expect(budgetVerdict(over, current, now)).toEqual({ state: 'over', over: true, why: null });
    expect(budgetVerdict({ projected_monthly: 120, budget_monthly: 200 }, current, now).state).toBe(
      'within'
    );
    expect(recordedVerdict(budgetVerdict(over, current, now), current)).toBeNull();
  });

  it('keeps the Actions estimate separate when the billing meter is unavailable', () => {
    const v = budgetVerdict({ ...over, source: 'proxy' }, current, now);
    expect(v.state).toBe('unknown');
    expect(recordedVerdict(v, current)).toBeNull();
  });

  it('is unknown on old data, and dates the breach that data recorded', () => {
    const v = budgetVerdict(over, old, now);
    expect(v).toMatchObject({ state: 'unknown', over: true, why: 'the usage data is 12d old' });
    expect(recordedVerdict(v, old)).toBe('over the ceiling on 2026-12-19');
  });

  it('is unknown once the month has turned, however recent the data', () => {
    const v = budgetVerdict(over, current, '2027-01-01 02:00 UTC');
    expect(v).toMatchObject({ state: 'unknown', why: 'the usage data is from 2026-12' });
    expect(recordedVerdict(v, current)).toBe('over the ceiling on 2026-12-31');
  });

  it('is unknown with a figure, a file or a date missing', () => {
    expect(budgetVerdict({}, current, now)).toMatchObject({ state: 'unknown', over: null });
    expect(budgetVerdict({ projected_monthly: 10, budget_monthly: null }, current, now).state).toBe(
      'unknown'
    );
    expect(budgetVerdict(over, { present: false }, now).state).toBe('unknown');
    expect(budgetVerdict(over, undefined, now).state).toBe('unknown');
    expect(budgetVerdict(over, { present: true, age_days: null }, now).state).toBe('unknown');
  });
});

describe('dayCost and sweepGap', () => {
  it('counts a day as the budget does, and leaves a day with no figures out', () => {
    expect(dayCost({ cost_usd: 1, est_cost_usd: 2, accounted_usd: 3.5 })).toBe(3.5);
    expect(dayCost({ cost_usd: 1, est_cost_usd: 2 })).toBe(3);
    expect(dayCost({ cost_usd: 1 })).toBe(1);
    expect(dayCost({ accounted_usd: 0, cost_usd: 4 })).toBe(0);
    expect(dayCost({})).toBeNull();
  });

  it('says what a truncated sweep left out', () => {
    expect(
      sweepGap({ coverage: { truncated: true, runs_missed: 67, truncated_repos: ['a', 'b'] } })
    ).toBe('incomplete sweep: 67 run(s) left out in 2 repo(s)');
    expect(sweepGap({ coverage: { truncated: true } })).toBe(
      'incomplete sweep: some runs left out'
    );
    expect(sweepGap({ coverage: { truncated: false, runs_missed: 0 } })).toBeNull();
    expect(sweepGap({ coverage: null })).toBeNull();
    expect(sweepGap(undefined)).toBeNull();
  });
});

describe('attentionCount and readingsAtCap', () => {
  it('prefers the full total, and calls a full list without one a floor', () => {
    expect(attentionCount(20, 57, 20)).toEqual({ headline: '57', partial: true });
    expect(attentionCount(20, 20, 20)).toEqual({ headline: '20', partial: false });
    expect(attentionCount(20, undefined, 20)).toEqual({ headline: '20+', partial: true });
    expect(attentionCount(4, undefined, 20)).toEqual({ headline: '4', partial: false });
    expect(attentionCount(undefined, undefined, 20).headline).toBe('—');
  });

  it('reports the dated readings at the cap, which can have days missing between them', () => {
    const points = [
      { at: '2026-12-01', attention: 20 },
      { at: '2026-12-02', attention: 12 },
      { at: '2026-12-10', attention: 20 },
      { at: '2026-12-12', attention: null },
      { at: '2026-12-19', attention: 20 },
    ];
    expect(readingsAtCap(points, 20)).toEqual({ n: 2, from: '2026-12-10', to: '2026-12-19' });
    expect(readingsAtCap(points.slice(0, 2), 20)).toBeNull();
    expect(readingsAtCap([], 20)).toBeNull();
  });
});

describe('scanLabel and scheduleStates', () => {
  it('dates the scan, and says when a rebuild reused it', () => {
    const scan = { mode: 'live', scanned_at: '2026-12-19 06:04 UTC' };
    expect(scanLabel({ scan }, '2026-12-19 09:00 UTC')).toBe('repos scanned 2026-12-19');
    expect(
      scanLabel(
        { generated_at: '2026-12-31 07:00 UTC', scan: { ...scan, mode: 'reused' } },
        '2026-12-31 08:00 UTC'
      )
    ).toBe('repos scanned 2026-12-19, 12d ago, reused by the 2026-12-31 rebuild');
    expect(scanLabel({}, '2026-12-31 08:00 UTC')).toBe('scan date not recorded');
  });

  it('lists the live states a scan read, zero included, and nothing for an older scan', () => {
    expect(
      scheduleStates({ active_scheduled: 40, disabled_scheduled: 0, unknown_scheduled: 5 })
    ).toBe('40 active, 0 disabled, 5 unknown');
    expect(scheduleStates({ disabled_scheduled: 3 })).toBe('3 disabled');
    expect(scheduleStates({})).toBeNull();
  });
});

describe('the health inputs', () => {
  const fresh = { present: true, age_days: 0.5 };
  const sources = {
    actions_usage: fresh,
    fleet_triage: fresh,
    issue_pipeline: fresh,
    token_rotation: fresh,
    conformance: fresh,
    ai_usage: fresh,
  };
  const wire = (id: string, tripped = false) => ({ id, tripped, summary: '' });
  const scorecard = { oldest_credential_age_days: { value: 42 } };

  it('names the old, undated and missing ones, each against its own limit', () => {
    expect(healthInputs(sources)).toEqual([]);
    expect(
      healthInputs({
        ...sources,
        conformance: { present: true, age_days: 41.6 },
        token_rotation: { present: true, age_days: null },
      })
    ).toEqual(['token_rotation undated', 'conformance 42d old']);
    expect(
      healthInputs({
        ...sources,
        token_rotation: { present: true, age_days: 9 },
        conformance: { present: true, age_days: 13 },
      })
    ).toEqual([]);
    expect(
      healthInputs({
        actions_usage: fresh,
        fleet_triage: fresh,
        issue_pipeline: fresh,
        ai_usage: fresh,
      })
    ).toEqual(['token_rotation missing', 'conformance missing']);
    expect(
      readingNote('standing_failures', {
        fleet_triage: { present: true, age_days: 2, limit_days: 1 },
      })
    ).toBe('fleet_triage 2.0d old');
    expect(healthInputs(undefined)).toBeNull();
  });

  it('marks a metric by the input behind it', () => {
    const late = { ...sources, token_rotation: { present: true, age_days: 17 } };
    expect(readingNote('oldest_credential_age_days', late)).toBe('token_rotation 17d old');
    expect(readingNote('completion_rate_pct', late)).toBeNull();
    expect(readingNote('a_metric_with_no_known_input', late)).toBeNull();
  });

  it('calls a quiet wire ok only with a current input and a value', () => {
    expect(wireVerdict(wire('credential-overdue'), { scorecard, sources })).toEqual({
      state: 'ok',
      note: null,
    });
    expect(
      wireVerdict(wire('credential-overdue'), {
        scorecard,
        sources: { ...sources, token_rotation: { present: true, age_days: 17 } },
      }).state
    ).toBe('unknown');
    expect(
      wireVerdict(wire('credential-overdue'), {
        scorecard: { oldest_credential_age_days: { value: null } },
        sources,
      })
    ).toEqual({ state: 'unknown', note: 'no reading' });
    expect(wireVerdict(wire('credential-overdue'), {}).state).toBe('unknown');
    expect(wireVerdict({ ...wire('cost-spike'), measured: false }, { sources }).state).toBe(
      'unknown'
    );
  });

  it('keeps a tripped wire tripped, with a note when its input is old', () => {
    expect(
      wireVerdict(wire('cost-spike', true), {
        sources: { ...sources, actions_usage: { present: true, age_days: 12 } },
      })
    ).toEqual({ state: 'tripped', note: 'actions_usage 12d old' });
  });
});

describe('nodeView', () => {
  const edge: Pick<FleetNode, 'status' | 'role' | 'docker_error' | 'capacity'> = {
    status: 'up',
    role: 'edge',
    docker_error: null,
    capacity: { via: 'engine', cpus: 8, mem_total: 2 ** 33 },
  };

  it('keeps deployment, probing and reachability apart', () => {
    expect(nodeView(edge).label).toBe('up');
    expect(nodeView({ ...edge, status: 'off', role: 'workload', capacity: null }).label).toBe(
      'deployment disabled'
    );
    expect(nodeView({ ...edge, status: 'unprobed', capacity: null }).label).toBe('not probed');
    expect(nodeView({ ...edge, status: 'unknown', capacity: null }).label).toBe('no answer');
  });

  it('names an unavailable engine on a machine that answered', () => {
    expect(
      nodeView({ ...edge, docker_error: 'Cannot connect to the Docker daemon' })
    ).toMatchObject({ tone: 'warn', label: 'engine unavailable' });
    expect(engineUnavailable({ ...edge, capacity: null })).toBe(true);
    expect(engineUnavailable({ ...edge, role: 'workload', capacity: null })).toBe(false);
  });

  it('reads 0 CPUs as no measurement', () => {
    const zero = {
      ...edge,
      capacity: { via: 'engine' as const, cpus: 0, mem_total: 0, containers_running: 0 },
    };
    expect(measuredCapacity(zero)).toBeNull();
    expect(engineUnavailable(zero)).toBe(true);
    expect(measuredCapacity(edge)).toBe(edge.capacity);
  });
});
