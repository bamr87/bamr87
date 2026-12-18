// prQueueView.ts decides what the PR queue page offers: a group's button plans
// only the pull requests its action applies to and never more than one plan
// holds, it is off with the server's reason when the action is off, an answer
// has no bulk button at all, a merge is a batch to plan (never applied here),
// and the address bar's filters pick rows the way the server's do. Rows sort by
// priority, group into sections, and show what ties them to each other.
import { describe, expect, it } from 'vitest';
import type { PrAction, PrDecision, PrGroup, PrQueue, PrRow } from '../api/types';
import {
  PLAN_CAP,
  ageText,
  answerText,
  asGroupBy,
  asView,
  byKey,
  byPriority,
  filterRows,
  greenDrafts,
  groupOffer,
  groupRows,
  leftItems,
  mergeable,
  offerFor,
  openQuestions,
  owedByAuthor,
  readyCandidates,
  relatedKeys,
  rowsOf,
  shortKey,
  standingText,
  tiesOf,
  type Filters,
} from './prQueueView';

function row(n: number, more: Partial<PrRow> = {}): PrRow {
  return {
    key: `bamr87/app#${n}`, repo: 'bamr87/app', number: n, title: `change ${n}`, url: `https://github.com/bamr87/app/pull/${n}`,
    author: 'bamr87', bot: false, draft: false, private: false, labels: [], kinds: [], read: true, applies: ['comment', 'ask'],
    checks: { state: 'green', total: 1, superseded: 0, failing: [], cancelled: [], pending: [], action_required: [], green: 1, skipped: 0, false_red: false },
    check_runs: [], gate: { gated: false, reason: 'no gate holds it' }, agent_merge: { ok: true, why: 'ok' },
    next: { who: 'agent', action: 'merge it', why: 'ok', act: 'merge' },
    readiness: {
      verdict: 'ready',
      left: 0,
      merge: 'agent',
      items: [{ key: 'ci', state: 'done', text: '1 check passes' }],
    },
    group: 'agent-merge',
    priority: { score: 0, tier: 'P3', why: [] },
    ...more,
  };
}

const action = (id: string, more: Partial<PrAction> = {}): PrAction =>
  ({ id, title: id, op: 'prs-act', writes: 'x', governed: '§ 11.1', enabled: true, why: 'on', spend: false, reversible: true, standing: false, ...more });

const doc = (actions: PrAction[]): Pick<PrQueue, 'actions' | 'switches'> =>
  ({ actions, switches: { merge: false, close: false, agent: true, github_writes: true, standing: false } });

const group = (more: Partial<PrGroup>): PrGroup =>
  ({ id: 'mark-ready', title: 'Green drafts to mark ready', who: 'agent', act: 'ready', hint: '', count: 0, keys: [], parts: [], standing: false, ...more });

const NONE: Filters = { who: 'all', kind: '', gate: 'all', batch: '', repo: '', group: '', flag: '', verdict: '', q: '' };

describe('a group offers one plan', () => {
  const drafts = [1, 2, 3].map((n) => row(n, { draft: true, applies: ['ready', 'comment'], group: 'mark-ready' }));
  const rows = byKey([...drafts, row(4)]);

  it('for the pull requests its action applies to', () => {
    const offer = groupOffer(group({ keys: [...drafts.map((r) => r.key), 'bamr87/app#4', 'bamr87/gone#9'] }), doc([action('ready')]), rows);
    expect(offer).toMatchObject({ action: 'ready', label: 'Plan: mark 3 ready', over: 0, standing: false, spend: false });
    expect(offer?.keys).toEqual(drafts.map((r) => r.key));
    expect(offer?.blocked).toBeUndefined();
  });

  it('holds no more than one plan does, and says how many are left', () => {
    const many = Array.from({ length: PLAN_CAP + 7 }, (_, i) => row(100 + i, { applies: ['needs-amr'] }));
    const offer = offerFor('needs-amr', many.map((r) => r.key), doc([action('needs-amr')]), byKey(many));
    expect(offer?.keys).toHaveLength(PLAN_CAP);
    expect(offer?.over).toBe(7);
    expect(offer?.label).toBe(`Plan: label ${PLAN_CAP} needs-amr`);
  });

  it('is off with the server\'s reason when the action is off, or when nothing applies', () => {
    const off = offerFor('agent', drafts.map((r) => r.key), doc([action('agent', { enabled: false, why: 'off: pr_queue.agent.enabled is false', spend: true })]),
      byKey(drafts.map((r) => ({ ...r, applies: ['agent'] }))));
    expect(off).toMatchObject({ blocked: 'off: pr_queue.agent.enabled is false', spend: true });
    expect(offerFor('ready', ['bamr87/app#4'], doc([action('ready')]), rows)?.blocked).toBe('nothing here it applies to');
  });

  it('says when an agent may apply it without a confirm', () => {
    expect(offerFor('ready', drafts.map((r) => r.key), doc([action('ready', { standing: true })]), rows)?.standing).toBe(true);
  });

  it('never for an answer, or a group with no action', () => {
    const d = doc([action('merge', { enabled: false }), action('decide'), action('ready')]);
    expect(
      groupOffer(group({ id: 'decide', act: null, keys: ['bamr87/app#4'] }), d, rows)
    ).toBeNull();
    expect(offerFor('merge', ['bamr87/app#4'], d, rows)?.blocked).toBe(
      'nothing here it applies to'
    );
    expect(offerFor('decide', ['bamr87/app#4'], d, rows)).toBeNull();
    expect(offerFor('ready', [], doc([]), rows)).toBeNull();
  });
});

describe('rows', () => {
  it('are picked by key in the given order, a closed one left out', () => {
    const rows = byKey([row(1), row(2)]);
    expect(rowsOf(['bamr87/app#2', 'bamr87/app#9', 'bamr87/app#1'], rows).map((r) => r.number)).toEqual([2, 1]);
    expect(shortKey('bamr87/app#2')).toBe('app#2');
    expect(shortKey('bash-365/bash-365.com#101')).toBe('bash-365.com#101');
  });

  it('say what is left before they merge, the held gate aside', () => {
    const r = row(1, { readiness: { verdict: 'not-ready', left: 2, merge: 'maintainer', items: [
      { key: 'ci', state: 'done', text: 'ok' }, { key: 'gate', state: 'held', text: 'held for the maintainer', who: 'amr' },
      { key: 'label', state: 'todo', text: 'no needs-amr label', who: 'agent', act: 'needs-amr' },
      { key: 'threads', state: 'todo', text: '2 unresolved review threads', who: 'author' }, { key: 'review', state: 'note', text: 'no review' }] } });
    expect(leftItems(r).map((i) => i.key)).toEqual(['label', 'threads']);
    expect(leftItems(row(2))).toEqual([]);
  });

  it('filter the way the address bar says', () => {
    const rows = [row(1, { next: { who: 'amr', action: 'review and merge it', why: 'gated', act: 'merge' }, gate: { gated: true, reason: 'it changes .github/x' },
      group: 'decide', kinds: ['release'], flags: ['unlabelled'], readiness: { verdict: 'not-ready', left: 1, items: [] }, labels: ['autorelease: pending'] }),
    row(2, { repo: 'bamr87/other', key: 'bamr87/other#2', head: 'chore/kit' }), row(3)];
    const pick = (f: Partial<Filters>) => filterRows(rows, { ...NONE, ...f }).map((r) => r.number);
    expect(pick({})).toEqual([1, 2, 3]);
    expect(pick({ who: 'amr' })).toEqual([1]);
    expect(pick({ gate: 'ungated' })).toEqual([2, 3]);
    expect(pick({ group: 'decide' })).toEqual([1]);
    expect(pick({ kind: 'release', flag: 'unlabelled', verdict: 'not-ready' })).toEqual([1]);
    expect(pick({ repo: 'bamr87/other' })).toEqual([2]);
    expect(pick({ batch: 'chore/kit' })).toEqual([2]);
    expect(pick({ q: 'AUTORELEASE' })).toEqual([1]);
    expect(pick({ q: '.github/x' })).toEqual([1]);
    expect(pick({ group: 'decide', who: 'agent' })).toEqual([]);
  });
});

describe('questions', () => {
  const asked: PrDecision = { id: 'flag-or-not', question: 'Flag or not?', open: true, suggested: 'A',
    options: [{ key: 'A', text: 'Behind a flag', chosen: false }, { key: 'B', text: 'On for everyone', chosen: false }] };
  const answered: PrDecision = { ...asked, open: false, decided: { choice: 'B', by: 'the maintainer', at: '2026-11-30' } };

  it('that are open are listed with their pull request', () => {
    const found = openQuestions([row(1, { decisions: [asked, answered] }), row(2), row(3, { decisions: [answered] })]);
    expect(found.map((f) => [f.row.number, f.decision.id])).toEqual([[1, 'flag-or-not']]);
  });

  it('show their answer and how it was given', () => {
    expect(answerText(answered)).toBe('B. On for everyone (the maintainer, 2026-11-30)');
    expect(answerText({ ...asked, open: false, decided: { choice: 'A', via: 'checkbox' } })).toBe('A. Behind a flag (ticked on GitHub)');
    expect(answerText(asked)).toBe('');
  });
});

describe('small things', () => {
  it('age reads as words', () => {
    expect([ageText(0), ageText(1), ageText(12), ageText(undefined)]).toEqual(['today', '1 day', '12 days', '']);
  });

  it('an unknown view is the decide view', () => {
    expect([asView('all'), asView('plans'), asView('decide'), asView('nonsense'), asView(null)]).toEqual(['all', 'plans', 'decide', 'decide', 'decide']);
  });

  it('standing approval says what it allows, or that every apply waits', () => {
    expect(standingText({ standing: { enabled: false, actions: ['ready'], per_hour: 200, why: 'off' } })).toBe('Standing approval is off: every apply waits for your confirm.');
    expect(standingText({ standing: { enabled: true, actions: ['ready', 'rerun'], per_hour: 200, why: 'on' } }))
      .toBe('Standing approval is on: an agent may apply ready, rerun without your confirm, at most 200 ops an hour, each one audited.');
  });
});

describe('the author\'s group: green drafts and what they owe', () => {
  const draftItems = (tasks: string[]) => ({
    verdict: 'not-ready' as const, left: 1 + tasks.length, merge: null,
    items: [
      { key: 'ci', state: 'done' as const, text: '15 checks pass' },
      { key: 'state', state: 'todo' as const, text: 'still a draft', who: 'author' as const, act: 'ready' },
      { key: 'gate', state: 'held' as const, text: 'held for the maintainer', who: 'amr' as const },
      ...tasks.map((t) => ({ key: 'tasks', state: 'todo' as const, text: t, who: 'author' as const })),
    ],
  });
  const author = { who: 'author' as const, action: 'finish the draft, then mark it ready', why: 'a green draft that is not finished: its title says so' };
  // #1057 on 2026-12-02: green, one unticked task; #1004: green, "[WIP]" in its title.
  const tasked = row(1057, { draft: true, group: 'author', applies: ['ready'], next: { ...author, why: 'a green draft that is not finished: 1 task(s) in its description are unticked' }, readiness: draftItems(['1 unticked task(s) in the description: Manual verification completed']) });
  const wip = row(1004, { draft: true, title: '[WIP] fix', group: 'author', applies: ['ready'], next: author, readiness: draftItems([]) });
  const red = row(9, { draft: true, group: 'author', applies: ['ready'], checks: { ...row(9).checks, state: 'failing', failing: ['ci'] } });

  it('keeps the drafts whose checks pass', () => {
    expect(greenDrafts([tasked, wip, red, row(3)]).map((r) => r.number)).toEqual([1057, 1004]);
  });

  it('says what the author owes: the unticked tasks, else the reason the queue gave', () => {
    expect(owedByAuthor(tasked)).toEqual(['1 unticked task(s) in the description: Manual verification completed']);
    expect(owedByAuthor(wip)).toEqual(['a green draft that is not finished: its title says so']);
    expect(owedByAuthor(row(3))).toEqual([]);
  });

  it('offers "mark ready" for a draft held by checklist items, never for one whose title says it is unfinished', () => {
    expect(readyCandidates([tasked, wip, red]).map((r) => r.number)).toEqual([1057]);
    const offer = offerFor('ready', readyCandidates([tasked, wip]).map((r) => r.key), doc([action('ready')]), byKey([tasked, wip]));
    expect(offer).toMatchObject({ action: 'ready', keys: ['bamr87/app#1057'], label: 'Plan: mark 1 ready' });
  });
});

describe('a merge batch', () => {
  it('is planned while the console merge stays off, because it is never applied here', () => {
    const d = doc([action('merge', { enabled: false, why: 'off: § 11.2' })]);
    const ready = byKey([row(5, { applies: ['merge'] }), row(6, { applies: ['merge'] }), row(7)]);
    const offer = offerFor('merge', ['bamr87/app#5', 'bamr87/app#6', 'bamr87/app#7'], d, ready);
    expect(offer?.label).toBe('Plan: merge batch of 2');
    expect(offer?.keys).toEqual(['bamr87/app#5', 'bamr87/app#6']);
    expect(offer?.blocked).toBeUndefined();
    expect(mergeable([...ready.values()]).map((r) => r.number)).toEqual([5, 6]);
  });

  it('leaves out what waits on a pull request it leaves out, down the chain, as the plan would', () => {
    const after = (n: number) => ({ after: [{ key: `bamr87/app#${n}`, why: 'stacked' as const }] });
    const draft = row(1);
    const next = row(2, { applies: ['merge'], deps: after(1) });
    const last = row(3, { applies: ['merge'], deps: after(2) });
    const outside = row(4, {
      applies: ['merge'],
      deps: { external: [{ key: 'bamr87/lib#9', why: 'declared', open: true }] },
    });
    const free = row(5, { applies: ['merge'] });
    expect(mergeable([draft, next, last, outside, free]).map((r) => r.number)).toEqual([5]);
    const base = row(1, { applies: ['merge'] });
    expect(mergeable([base, next, last]).map((r) => r.number)).toEqual([1, 2, 3]);
  });
});

describe('priority and ties', () => {
  const a = row(1, {
    priority: { score: 10, tier: 'P3', why: [] },
    deps: { blocks: [{ key: 'bamr87/app#2', why: 'stacked' }], cluster: 'c1' },
  });
  const b = row(2, {
    priority: { score: 40, tier: 'P1', why: [] },
    deps: {
      after: [{ key: 'bamr87/app#1', why: 'stacked' }],
      overlaps: [{ key: 'bamr87/app#3', paths: ['docs/a.md'], shared: 1 }],
      cluster: 'c1',
    },
  });
  const c = row(3, {
    repo: 'bamr87/lib',
    key: 'bamr87/lib#3',
    priority: { score: 60, tier: 'P0', why: [] },
    deps: { overlaps: [{ key: 'bamr87/app#2', paths: ['docs/a.md'], shared: 1 }], cluster: 'c1' },
  });
  const d = row(4, { priority: { score: 20, tier: 'P2', why: [] } });
  const all = [a, b, c, d];

  it('sorts the highest score first', () => {
    expect(byPriority(all).map((r) => r.number)).toEqual([3, 2, 4, 1]);
  });

  it('names what a row waits on, what waits on it and what shares its files', () => {
    expect(tiesOf(b).map((t) => [t.kind, t.label])).toEqual([
      ['after', 'after app#1'],
      ['overlaps', 'overlaps 1'],
    ]);
    expect(tiesOf(a).map((t) => t.label)).toEqual(['blocks 1']);
    expect(tiesOf(d)).toEqual([]);
    expect([...relatedKeys('bamr87/app#2', byKey(all))].sort()).toEqual([
      'bamr87/app#1',
      'bamr87/app#2',
      'bamr87/app#3',
    ]);
  });

  it('filters by tier and by a pull request with its ties', () => {
    const none: Filters = {
      who: 'all',
      kind: '',
      gate: 'all',
      batch: '',
      repo: '',
      group: '',
      flag: '',
      verdict: '',
      q: '',
    };
    expect(filterRows(all, { ...none, prio: 'P0' }).map((r) => r.number)).toEqual([3]);
    expect(filterRows(all, { ...none, rel: 'bamr87/app#1' }).map((r) => r.number)).toEqual([1, 2]);
  });

  it('groups into sections', () => {
    const doc2 = {
      groups: [group({ id: 'agent-merge', title: 'An agent may merge these' })],
      clusters: [
        {
          id: 'c1',
          keys: ['bamr87/app#1', 'bamr87/app#2', 'bamr87/lib#3'],
          repos: ['bamr87/app', 'bamr87/lib'],
          strong: 1,
          overlaps: 1,
          edges: [],
        },
      ],
    };
    expect(groupRows(all, 'priority', doc2).map((g) => [g.id, g.rows.length])).toEqual([
      ['P0', 1],
      ['P1', 1],
      ['P2', 1],
      ['P3', 1],
    ]);
    expect(groupRows(all, 'cluster', doc2).map((g) => [g.id, g.rows.map((r) => r.number)])).toEqual(
      [
        ['c1', [1, 2, 3]],
        ['untied', [4]],
      ]
    );
    expect(groupRows(all, 'repo', doc2).map((g) => g.id)).toEqual(['bamr87/app', 'bamr87/lib']);
    expect(groupRows(all, 'none', doc2)[0].rows).toHaveLength(4);
    expect(asGroupBy('nonsense')).toBe('none');
    expect(asView('deps')).toBe('deps');
  });
});
