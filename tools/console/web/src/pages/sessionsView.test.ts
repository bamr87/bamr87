// sessionsView.ts holds what the Agent sessions pages say: a card shows only what the store has (no zero
// or name stands in for a missing one), groups put the session that needs a person first and count cost
// over the transcripts that were read, and no link points at a loopback address.
import { describe, expect, it } from 'vitest';
import type { ObserveSession, ObserveSubagent } from '../api/observeTypes';
import {
  costOf,
  dashboardHref,
  groupSessions,
  matches,
  pullsHref,
  sessionFacts,
  subagentFacts,
  subagentName,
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
      'Parent session': 'fix the adapter',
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
      'Parent session',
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
    expect(subagentFacts(subagent(), 'parent')).toEqual([
      { label: 'Parent session', value: 'parent' },
    ]);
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

  it('looks for pull requests only from a branch that can have one', () => {
    expect(pullsHref('bamr87/bamr87', 'fix/x')).toBe(
      'https://github.com/bamr87/bamr87/pulls?q=is%3Apr%20head%3Afix%2Fx'
    );
    for (const branch of ['', 'main', 'HEAD'])
      expect(pullsHref('bamr87/bamr87', branch)).toBeNull();
    expect(pullsHref(undefined, 'fix/x')).toBeNull();
  });
});
