import { describe, expect, it } from 'vitest';
import { judgedAgo, signalVerdict } from './signals';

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
    expect(signalVerdict({ ai_usage: { present: true, age_days: null } }, HOMES).regenerated).toBe(0);
  });
});

describe('judgedAgo', () => {
  it('reports an age only past a day', () => {
    expect(judgedAgo(9.9)).toBe(9.9);
    expect(judgedAgo(0.5)).toBeNull();
    expect(judgedAgo(undefined)).toBeNull();
  });
});
