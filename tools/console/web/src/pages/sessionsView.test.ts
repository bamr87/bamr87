// sessionsView.ts holds what the Agent sessions pages say: a card shows only what the store has (no zero
// or name stands in for a missing one), groups put the session that needs a person first and count cost
// over the transcripts that were read, and no link points at a loopback address.
import { describe, expect, it } from 'vitest';
import type { ObserveRef, ObserveSession, ObserveSubagent } from '../api/observeTypes';
import {
  agentLabel,
  costOf,
  dashboardHref,
  foldQuiet,
  groupSessions,
  matches,
  pick,
  plain,
  promptText,
  pullsHref,
  quietLabel,
  refAlso,
  refGroups,
  refName,
  sessionFacts,
  splitLive,
  subagentFacts,
  subagentName,
  traceless,
  unused,
} from './sessionsView';

const session = (more: Partial<ObserveSession> = {}): ObserveSession => ({
  id: 'b1b2b3b4-0000',
  id_short: 'b1b2b3b4',
  title: 'fix the adapter',
  slug: '',
  project: 'bamr87',
  repo: 'bamr87',
  branch: 'fix/x',
  worktree: 'x',
  host: 'xe',
  agent_class: 'claude-code',
  runtime: 'Claude Code',
  model: 'claude-opus-5-6',
  models: ['claude-opus-5-6', 'claude-haiku-5-5'],
  state: 'working',
  time_in_state_s: 240,
  doing: 'Bash: ls',
  started_at: 1_797_000_000_000,
  duration_s: 3600,
  last_activity: 10,
  prompts: 2,
  tool_calls: 5,
  failures: 1,
  denials: 0,
  subagent_count: 1,
  files_edited: 3,
  commits: ['1a2b3c4'],
  usage_available: true,
  tokens: 41_310,
  input_tokens: 41_000,
  output_tokens: 310,
  cache_hit_rate: 0.914,
  cost_usd: 22.63,
  url: '/activity/live/b1b2b3b4-0000',
  ...more,
});
const subagent = (more: Partial<ObserveSubagent> = {}): ObserveSubagent => ({
  id: 'a1a2a3a4a5',
  main: false,
  stored: true,
  name: null,
  description: null,
  agent_type: null,
  model: null,
  usage_available: false,
  input_tokens: null,
  output_tokens: null,
  cost_usd: null,
  duration_s: null,
  tool_calls: null,
  ...more,
});
const table = (rows: { label: string; value: string }[]) =>
  Object.fromEntries(rows.map((r) => [r.label, r.value]));

describe('a session card', () => {
  it('says what, where, how far and how much', () => {
    expect(table(sessionFacts(session()))).toMatchObject({
      State: 'working for 4m',
      Now: 'Bash: ls',
      Repo: 'bamr87',
      Branch: 'fix/x',
      Worktree: 'x',
      Host: 'xe',
      Runtime: 'Claude Code',
      Duration: '60m',
      Prompts: '2',
      'Tool calls': '5',
      Failures: '1',
      Denials: '0',
      Subagents: '1',
      'Files edited': '3',
      Commits: '1a2b3c4',
      'Cache hit rate': '91%',
      Cost: '$22.63 API-equivalent (estimate)',
      Models: 'claude-opus-5-6, claude-haiku-5-5',
    });
  });

  it('leaves out what the store does not have, and says why there is no cost', () => {
    const got = table(
      sessionFacts(
        session({
          branch: '',
          worktree: '',
          files_edited: null,
          commits: null,
          model: '',
          models: undefined,
          usage_available: false,
          usage_reason: 'transcript file not found',
          tokens: null,
          input_tokens: undefined,
          output_tokens: undefined,
          cache_hit_rate: undefined,
          cost_usd: null,
        })
      )
    );
    for (const label of [
      'Branch',
      'Worktree',
      'Files edited',
      'Commits',
      'Models',
      'Tokens',
      'Cache hit rate',
      'Cost',
      'Project',
    ])
      expect(got).not.toHaveProperty(label);
    expect(got['Tokens and cost']).toBe('not read: transcript file not found');
  });

  it('names the last action once the session is quiet, and the project only when it is not the repo', () => {
    const got = table(sessionFacts(session({ state: 'idle', project: 'deck' })));
    expect(got).toMatchObject({ 'Last action': 'Bash: ls', Project: 'deck' });
    expect(got).not.toHaveProperty('Now');
  });
});

describe('a subagent card', () => {
  it('shows the fields the store returned', () => {
    const a = subagent({
      name: 'reviewer',
      description: 'Review the diff',
      agent_type: 'Explore',
      model: 'claude-haiku-5-5',
      cost_usd: 0.63,
      tool_calls: 9,
    });
    expect(subagentName(a)).toBe('reviewer');
    expect(table(subagentFacts(a, 'fix the adapter'))).toEqual({
      Description: 'Review the diff',
      Type: 'Explore',
      Model: 'claude-haiku-5-5',
      'Started by': 'fix the adapter',
      'Tool calls': '9',
      Cost: '$0.63 API-equivalent (estimate)',
    });
  });

  it('shows start, end, failures and the last message when its events had them', () => {
    const a = subagent({
      started_at: '2026-12-24T09:00:00-07:00',
      ended_at: '2026-12-24T09:05:00-07:00',
      duration_s: 300,
      failures: 0,
      last_message: 'Found two callers.',
    });
    const got = table(subagentFacts(a, 'parent'));
    expect(Object.keys(got)).toEqual([
      'Started by',
      'Started',
      'Ended',
      'Duration',
      'Failures',
      'Last message',
    ]);
    expect(got).toMatchObject({ Failures: '0', 'Last message': 'Found two callers.' });
  });

  it('never makes up a name or a zero', () => {
    expect(subagentName(subagent())).toBeNull();
    expect(subagentFacts(subagent(), 'parent')).toEqual([{ label: 'Started by', value: 'parent' }]);
  });
});

describe('groups', () => {
  const rows = [
    session({ id: '1', repo: 'a', state: 'idle', last_activity: 50 }),
    session({ id: '2', repo: '', state: 'working', last_activity: 5 }),
    session({
      id: '3',
      repo: 'a',
      state: 'needs_you',
      last_activity: 1,
      usage_available: false,
      cost_usd: null,
    }),
  ];

  it('puts the group that needs a person first, and the urgent session first in it', () => {
    const groups = groupSessions(rows, 'repo');
    expect(groups.map((g) => [g.label, g.rows.map((r) => r.id)])).toEqual([
      ['a', ['3', '1']],
      ['No repo (a home or temp directory)', ['2']],
    ]);
    expect(groups[0]!.states).toEqual([
      { state: 'needs_you', n: 1 },
      { state: 'idle', n: 1 },
    ]);
  });

  it('counts cost over the transcripts that were read, and null when none was', () => {
    expect(costOf(rows)).toEqual({ cost: 45.26, read: 2 });
    expect(costOf([rows[2]!])).toEqual({ cost: null, read: 0 });
  });

  it('filters on the title, the place, the runtime and the state', () => {
    for (const q of ['ADAPTER', 'fix/x', 'claude code', 'working', 'haiku', ' '])
      expect(matches(session(), q)).toBe(true);
    expect(matches(session(), 'nothing like this')).toBe(false);
  });
});

describe('links', () => {
  it('drops an agents-observe address only the node itself can open', () => {
    for (const url of [
      'http://localhost:14981/#/p/s',
      'http://127.0.0.1:4981/#/p/s',
      'http://[::1]:4981/',
      'javascript:alert(1)',
      'not a url',
      undefined,
    ])
      expect(dashboardHref(url)).toBeNull();
    expect(dashboardHref('https://observe.example.net/#/p/s')).toBe(
      'https://observe.example.net/#/p/s'
    );
  });

  it('opens a loopback address only from a console on the same machine', () => {
    const phoenix = 'http://127.0.0.1:6006/redirects/sessions/a1';
    expect(dashboardHref(phoenix, 'console.example.net')).toBeNull();
    expect(dashboardHref(phoenix, 'localhost')).toBe(phoenix);
    expect(dashboardHref(null, 'localhost')).toBeNull();
  });

  it('groups what a session touched by what it did, and names an issue as one', () => {
    const ref = (number: number, more: Partial<ObserveRef>): ObserveRef => ({
      repo: 'acme/hub',
      number,
      kind: 'pull',
      how: 'read',
      did: ['read'],
      url: '',
      ...more,
    });
    const groups = refGroups([ref(1, {}), ref(2, { how: 'opened' }), ref(3, { kind: 'issues' })]);
    expect(groups.map((g) => [g.label, g.refs.map(refName)])).toEqual([
      ['Opened', ['hub#2']],
      ['Only read', ['hub#1', 'hub issue #3']],
    ]);
    expect(refGroups([])).toEqual([]);
    expect(refAlso(ref(2, { how: 'opened', did: ['opened', 'merged', 'read'] }))).toBe('merged');
    expect(refAlso(ref(2, { how: 'merged', did: ['merged'] }))).toBeNull();
  });

  it('looks for pull requests only from a branch that can have one', () => {
    expect(pullsHref('bamr87/bamr87', 'fix/x')).toBe(
      'https://github.com/bamr87/bamr87/pulls?q=is%3Apr%20head%3Afix%2Fx'
    );
    for (const branch of ['', 'main', 'HEAD'])
      expect(pullsHref('bamr87/bamr87', branch)).toBeNull();
    expect(pullsHref(undefined, 'fix/x')).toBeNull();
  });
});

describe('what the map keeps in front', () => {
  const blank = { prompts: 0, tool_calls: 0, subagent_count: 0, cost_usd: null };
  const ids = (rows: ObserveSession[]) => rows.map((r) => r.id);

  it('keeps an open ask in front even when nothing else was recorded, and folds a window nobody used', () => {
    const rows = [
      session({ id: 'ask', state: 'needs_you', ...blank }),
      session({ id: 'busy', state: 'working' }),
      session({ id: 'turn', state: 'waiting' }),
      session({ id: 'opened', state: 'waiting', ...blank }),
      session({ id: 'over', state: 'ended' }),
    ];
    const { live, quiet } = splitLive(rows);
    expect(ids(live)).toEqual(['ask', 'busy', 'turn']);
    expect(ids(quiet)).toEqual(['opened', 'over']);
  });

  it('shows the last three quiet sessions that did something, and folds older ones before the never used', () => {
    const over = (n: number) => session({ id: `s${n}`, state: 'ended', last_activity: n });
    const opened = session({ id: 'opened', state: 'idle', last_activity: 99, ...blank });
    const { recent, rest } = foldQuiet([opened, over(1), over(5), over(3), over(4), over(2)]);
    expect(ids(recent)).toEqual(['s5', 's4', 's3']);
    expect(ids(rest)).toEqual(['s2', 's1', 'opened']);
    expect(quietLabel(rest)).toBe('2 ended, 1 never used');
  });

  it('never folds a single session behind a button as tall as its line', () => {
    const rows = [1, 2, 3, 4].map((n) =>
      session({ id: `s${n}`, state: 'ended', last_activity: n })
    );
    expect(foldQuiet(rows).rest).toEqual([]);
  });

  it('counts spend as use: a transcript can be read when the hooks were not', () => {
    expect(unused(session({ ...blank, cost_usd: 10.06 }))).toBe(false);
    expect(unused(session(blank))).toBe(true);
  });
});

describe('words from the harness', () => {
  it('drops the tag a summary is wrapped in and leaves other text alone', () => {
    expect(plain('<summary>\nTask 1 is done')).toBe('Task 1 is done');
    expect(plain('a < b')).toBe('a < b');
    expect(plain('')).toBeNull();
    expect(plain(null)).toBeNull();
  });

  it('names a prompt the harness sent instead of quoting its markup', () => {
    expect(promptText('<task-notification> <task-id>b1</task-id>')).toEqual({
      text: 'sent by the harness: task notification',
      harness: true,
    });
    expect(promptText('Another Claude session sent a message: <agent-message from="a1">')).toEqual({
      text: 'sent by another Claude session',
      harness: true,
    });
    for (const said of [
      '<ide_opened_file>The user opened a file',
      'This session is being continued from a previous conversation that ran out',
      '[Image: original 1335x8647, displayed at 398x2576]',
    ])
      expect(promptText(said).harness).toBe(true);
    expect(promptText('merge the lint PRs')).toEqual({
      text: 'merge the lint PRs',
      harness: false,
    });
  });

  it('leaves the type and model out of a name made from the task', () => {
    const description = 'Review the diff of the export page';
    for (const name of [`${description} (Explore, Haiku 5.5)`, 'Review the diff… (Explore)']) {
      const a = subagent({ name, description });
      expect(subagentName(a)).toBe(description);
      expect(table(subagentFacts(a, null)).Description).toBeUndefined();
    }
    expect(subagentName(subagent({ name: 'watcher (night)', description }))).toBe(
      'watcher (night)'
    );
    expect(subagentName(subagent({ name: 'It is sound. (Opus 5.5)' }))).toBe(
      'It is sound. (Opus 5.5)'
    );
  });

  it('calls a subagent traceless only when it left nothing to show', () => {
    expect(traceless(subagent({ tool_calls: 0, model: 'claude-opus-5-6' }))).toBe(true);
    // The name tools/observe_enrich.py gives Claude Code's own calls does not bring them back.
    expect(traceless(subagent({ name: 'side call · yes, open the PR (Haiku 5.5)' }))).toBe(true);
    expect(traceless(subagent({ name: 'side call', cost_usd: 0.1 }))).toBe(false);
    for (const kept of [
      { name: 'watcher' },
      { agent_type: 'Explore' },
      { tool_calls: 3 },
      { cost_usd: 0.4 },
      { parent: 'a1' },
      { main: true },
    ])
      expect(traceless(subagent(kept))).toBe(false);
  });

  it('gives every agent in the tree something to be called', () => {
    expect(agentLabel(subagent({ main: true }))).toBe('Main agent');
    expect(agentLabel(subagent({ description: 'Find it' }))).toBe('Find it');
    expect(agentLabel(subagent())).toBe('No name recorded');
  });
});

it('takes a search parameter only from its choices', () => {
  expect(pick('table', ['map', 'table'], 'map')).toBe('table');
  expect(pick('<b>', ['map', 'table'], 'map')).toBe('map');
  expect(pick(null, ['map', 'table'], 'map')).toBe('map');
});
