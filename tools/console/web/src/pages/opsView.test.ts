// opsView.ts decides what the Operations page says before anyone presses Run: what an operation can do is
// never understated, no operation falls off the list, a card leads with a sentence and not a command, and
// running something again never carries its Apply over.
import { describe, expect, it } from 'vitest';
import type { Job, Op } from '../api/types';
import {
  GROUPS,
  detailed,
  effectOf,
  lastRunText,
  lastRuns,
  listed,
  matches,
  recentRuns,
  settingsOf,
  summary,
  titleUnder,
  type Filters,
} from './opsView';

const op = (id: string, more: Partial<Op> = {}): Op => ({
  id,
  title: id,
  group: 'observe',
  desc: '',
  needs_token: false,
  params: [],
  remote_write: false,
  confirm: null,
  unavailable: null,
  ...more,
});
const job = (of: string, started: string | null, more: Partial<Job> = {}): Job => ({
  id: `${of}-${started}`,
  op: of,
  title: of,
  argv: [],
  status: 'succeeded',
  started,
  ...more,
});
const ALL: Filters = { q: '', group: '', asks: 'all', runnable: false };
const ids = (list: { op: Op }[]) => list.map((r) => r.op.id);

describe('what an operation can do', () => {
  it('names the effect its confirm guards', () => {
    expect(effectOf(op('drift'))).toBe('none');
    expect(effectOf(op('deploy-gaps', { remote_write: true, confirm: 'write' }))).toBe('writes');
    expect(effectOf(op('loop-run', { remote_write: true, confirm: 'spend' }))).toBe('spends');
    expect(effectOf(op('observe-reset', { remote_write: true, confirm: 'write' }))).toBe('deletes');
  });

  it('a remote operation with no stated confirm still counts as a write', () => {
    expect(effectOf(op('new-one', { remote_write: true }))).toBe('writes');
  });
});

describe('the sentence a card leads with', () => {
  it('drops the command a description opens with', () => {
    expect(
      summary("tools/dash keys — each Console workspace's key found in .env. Never a key value.")
    ).toBe("Each Console workspace's key found in .env.");
    expect(
      summary('tools/dash uplift scan (docs/UPLIFT.md): the last uplift.days of every repo. More.')
    ).toBe('The last uplift.days of every repo.');
    expect(summary('tools/dash pm <view> (docs/PM.md). `review` reads every open issue.')).toBe(
      'Review reads every open issue.'
    );
    expect(summary('docker compose --profile elk up -d — Elasticsearch and Kibana.')).toBe(
      'Elasticsearch and Kibana.'
    );
  });

  it('keeps a description that is a sentence, without its doc reference', () => {
    expect(summary("The hub's own six-layer health (docs/HARNESS.md).")).toBe(
      "The hub's own six-layer health."
    );
    expect(summary('Hub-first propagation — DRY RUN unless apply.')).toBe(
      'Hub-first propagation — dry run unless apply.'
    );
  });

  it('leaves a command, a file and a key spelled as they are', () => {
    expect(summary('`gh workflow run <workflow>.yml` for the allowlisted workflows.')).toBe(
      'gh workflow run <workflow>.yml for the allowlisted workflows.'
    );
    expect(summary('fleet.yml `variables:` → every repo.')).toBe(
      'fleet.yml variables: → every repo.'
    );
  });

  it('is empty only for an empty description', () => {
    expect(summary('')).toBe('');
    expect(summary('`tools/dash status`.')).toBe('tools/dash status.');
  });
});

describe('where an operation is listed', () => {
  it('lists every operation once, whatever its id or group', () => {
    const ops = [
      op('triage'),
      op('keys-status'),
      op('brand-new'),
      op('drift', { group: 'verify' }),
      op('x', { group: 'unheard-of' }),
    ];
    const seen = listed(ops).flatMap((g) => g.topics.flatMap((t) => t.ops.map((o) => o.id)));
    expect(seen.sort()).toEqual(ops.map((o) => o.id).sort());
    expect(listed(ops).at(-1)).toMatchObject({ id: 'unheard-of', count: 1 });
  });

  it('reads Observe by topic, and an unknown id as fleet health', () => {
    const [observe] = listed([op('prs'), op('brand-new'), op('observe-up'), op('secrets-plan')]);
    expect(observe.topics.map((t) => [t.label, t.ops[0].id])).toEqual([
      ['Fleet health', 'brand-new'],
      ['Decisions, pull requests and releases', 'prs'],
      ['Credentials', 'secrets-plan'],
      ['Telemetry stack', 'observe-up'],
    ]);
  });

  it('drops the words the heading already says, and only those', () => {
    expect(titleUnder(op('lake-status', { group: 'lake', title: 'Lake: status' }))).toBe('Status');
    expect(titleUnder(op('dev-up', { title: 'Dev stack: start one project' }))).toBe(
      'Start one project'
    );
    expect(
      titleUnder(op('observe-verify', { group: 'verify', title: 'Observe: re-render ILM' }))
    ).toBe('Observe: re-render ILM');
    expect(titleUnder(op('prs', { title: 'PR queue: read GitHub now' }))).toBe(
      'PR queue: read GitHub now'
    );
  });

  it('has a heading for each group once', () => {
    expect(new Set(GROUPS.map((g) => g.id)).size).toBe(GROUPS.length);
  });
});

describe('filters', () => {
  const push = op('secrets-push', {
    group: 'deploy',
    title: 'Push .env secrets',
    desc: 'writes the hub first',
    remote_write: true,
    confirm: 'write',
  });

  it('finds words in any order, in the id, the title, the description, the group or the topic', () => {
    expect(matches(push, { ...ALL, q: 'hub push' })).toBe(true);
    expect(matches(push, { ...ALL, q: 'DEPLOY secrets ' })).toBe(true);
    expect(matches(op('keys-verify'), { ...ALL, q: 'credentials' })).toBe(true);
    expect(matches(push, { ...ALL, q: 'push lake' })).toBe(false);
  });

  it('splits what asks first from what starts at once', () => {
    expect([matches(push, { ...ALL, asks: 'yes' }), matches(push, { ...ALL, asks: 'no' })]).toEqual(
      [true, false]
    );
    expect([
      matches(op('drift'), { ...ALL, asks: 'yes' }),
      matches(op('drift'), { ...ALL, asks: 'no' }),
    ]).toEqual([false, true]);
  });

  it('hides what cannot run here only when asked', () => {
    const blocked = op('dev-up', { unavailable: 'no compose plugin' });
    expect([matches(blocked, ALL), matches(blocked, { ...ALL, runnable: true })]).toEqual([
      true,
      false,
    ]);
  });

  it('describes operations once the list is narrowed, not before', () => {
    expect([ALL, { ...ALL, q: ' ' }, { ...ALL, runnable: true }].map(detailed)).toEqual([
      false,
      false,
      false,
    ]);
    expect(
      [
        { ...ALL, q: 'x' },
        { ...ALL, group: 'lake' },
        { ...ALL, asks: 'yes' as const },
      ].map(detailed)
    ).toEqual([true, true, true]);
  });
});

describe('running one again', () => {
  const now = Date.parse('2026-12-26T12:00:00Z');

  it('keeps the newest job of each operation, newest first', () => {
    const last = lastRuns([
      job('drift', '2026-12-20T00:00:00Z'),
      job('drift', '2026-12-25T00:00:00Z'),
      job('health', '2026-12-24T00:00:00Z'),
    ]);
    expect(last.get('drift')?.started).toBe('2026-12-25T00:00:00Z');
    expect(ids(recentRuns([op('health'), op('drift'), op('never-run')], last))).toEqual([
      'drift',
      'health',
    ]);
  });

  it('leaves out a reviewed plan and a conversation', () => {
    const last = lastRuns([
      job('prs-act', '2026-12-25T00:00:00Z'),
      job('assist', '2026-12-25T00:00:00Z'),
    ]);
    expect(
      recentRuns(
        [
          op('prs-act', { params: ['plan_id', 'apply'] }),
          op('assist', { params: ['question', 'conversation'] }),
        ],
        last
      )
    ).toEqual([]);
  });

  it('never carries Apply over', () => {
    expect(
      settingsOf(job('deploy-gaps', null, { params: { apply: true, artifacts: 'claude' } }))
    ).toEqual({ artifacts: 'claude' });
    expect(settingsOf(job('drift', null))).toEqual({});
  });

  it('says how the last run ended and when', () => {
    expect(lastRunText(job('a', '2026-12-21T12:00:00Z'), now)).toBe('ran 5d ago');
    expect(lastRunText(job('a', '2026-12-26T11:50:00Z', { status: 'failed' }), now)).toBe(
      'failed 10m ago'
    );
    expect(lastRunText(job('a', '2026-12-26T11:59:00Z', { status: 'running' }), now)).toBe(
      'running now'
    );
    expect(lastRunText(job('a', null), now)).toBe('ran');
  });
});
