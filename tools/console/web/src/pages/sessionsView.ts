// The rules the Agent sessions pages apply to /api/agents/observe/*: what a card says about a session or
// a subagent (a fact the store does not have is left out, never shown as a zero or a guess), how sessions
// group, and which links go somewhere for the person reading.
import type { ObserveSession, ObserveSubagent, SessionState } from '../api/observeTypes';
import type { Fact } from '../components/FactCard';
import type { Tone } from '../theme';
import { fmt, seconds, sharePct, usd, when } from '../lib/format';

export const COST_NOTE = 'API-equivalent (estimate)';
export const WINDOWS = ['1h', '24h', '7d', '30d'] as const;

export const STATES: SessionState[] = ['needs_you', 'working', 'waiting', 'idle', 'ended'];
const STATE: Record<SessionState, { label: string; tone: Tone }> = {
  needs_you: { label: 'needs you', tone: 'warn' },
  working: { label: 'working', tone: 'good' },
  waiting: { label: 'waiting', tone: 'info' },
  idle: { label: 'idle', tone: 'info' },
  ended: { label: 'ended', tone: 'info' },
};
export const stateLabel = (s: SessionState): string => STATE[s]?.label ?? String(s);
export const stateTone = (s: SessionState): Tone => STATE[s]?.tone ?? 'info';

const known = (v: unknown): boolean => v !== null && v !== undefined && v !== '';
/** The facts that have a value, in order. */
const facts = (
  rows: [label: string, value: string | null | undefined | false, mono?: boolean][]
): Fact[] =>
  rows.flatMap(([label, value, mono]) =>
    value ? [{ label, value, ...(mono ? { mono } : {}) }] : []
  );
const count = (v: number | null | undefined): string | null => (known(v) ? fmt(v) : null);
const span = (v: number | null | undefined): string | null => (known(v) ? seconds(v) : null);

const tokens = (
  x: { input_tokens?: number | null; output_tokens?: number | null },
  total?: number | null
): string | null => {
  const parts = [
    known(x.input_tokens) && `${fmt(x.input_tokens)} in`,
    known(x.output_tokens) && `${fmt(x.output_tokens)} out`,
  ].filter(Boolean);
  if (!known(total)) return parts.join(', ') || null;
  return `${fmt(total)}${parts.length ? ` (${parts.join(', ')})` : ''}`;
};

export const modelsOf = (s: ObserveSession): string[] =>
  s.models?.length ? s.models : s.model ? [s.model] : [];

export function sessionFacts(s: ObserveSession): Fact[] {
  const live = s.state === 'working' || s.state === 'needs_you';
  return facts([
    [
      'State',
      `${stateLabel(s.state)}${known(s.time_in_state_s) ? ` for ${seconds(s.time_in_state_s)}` : ''}`,
    ],
    [live ? 'Now' : 'Last action', s.doing],
    ['Repo', s.repo],
    ['Project', s.project !== s.repo && s.project],
    ['Branch', s.branch, true],
    ['Worktree', s.worktree, true],
    ['Host', s.host],
    ['Runtime', s.runtime],
    ['Agent class', s.agent_class, true],
    ['Started', s.started_at ? when(new Date(s.started_at).toISOString()) : null],
    ['Duration', span(s.duration_s)],
    ['Prompts', count(s.prompts)],
    ['Tool calls', count(s.tool_calls)],
    ['Failures', count(s.failures)],
    ['Denials', count(s.denials)],
    ['Subagents', count(s.subagent_count)],
    ['Files edited', count(s.files_edited)],
    ['Commits', s.commits?.length ? s.commits.join(', ') : null, true],
    ['Models', modelsOf(s).join(', '), true],
    ['Tokens', s.usage_available && tokens(s, s.tokens)],
    ['Cache hit rate', known(s.cache_hit_rate) && sharePct(s.cache_hit_rate)],
    ['Cost', s.usage_available && known(s.cost_usd) && `${usd(s.cost_usd)} ${COST_NOTE}`],
    ['Tokens and cost', !s.usage_available && `not read: ${s.usage_reason || 'no transcript'}`],
  ]);
}

/** What the store calls a subagent, or null: a name is never made up from its id. */
export const subagentName = (a: ObserveSubagent): string | null => a.name || a.description || null;

export function subagentFacts(a: ObserveSubagent, parentTitle: string): Fact[] {
  return facts([
    ['Description', a.name && a.description !== a.name && a.description],
    ['Type', a.agent_type],
    ['Model', a.model, true],
    ['Parent session', parentTitle],
    ['Started', a.started_at ? when(a.started_at) : null],
    ['Ended', a.ended_at ? when(a.ended_at) : null],
    ['Duration', span(a.duration_s)],
    ['Tool calls', count(a.tool_calls)],
    ['Failures', count(a.failures)],
    ['Last message', a.last_message],
    ['Tokens', tokens(a)],
    ['Cost', known(a.cost_usd) && `${usd(a.cost_usd)} ${COST_NOTE}`],
  ]);
}

export const GROUPS = ['repo', 'state', 'host', 'runtime', 'model', 'branch'] as const;
export type GroupBy = (typeof GROUPS)[number];
const MISSING: Record<GroupBy, string> = {
  repo: 'No repo (a home or temp directory)',
  state: 'No state',
  host: 'No host',
  runtime: 'No runtime recorded',
  model: 'No model recorded',
  branch: 'No branch recorded',
};

export interface SessionGroup {
  key: string;
  label: string;
  rows: ObserveSession[];
  states: { state: SessionState; n: number }[];
  /** The cost of the sessions whose transcript could be read; null when none could. */
  cost: number | null;
  read: number;
}

const rank = (s: SessionState): number => {
  const i = STATES.indexOf(s);
  return i < 0 ? STATES.length : i;
};
export const costOf = (rows: ObserveSession[]): { cost: number | null; read: number } => {
  const read = rows.filter((r) => r.usage_available && known(r.cost_usd));
  return {
    cost: read.length ? read.reduce((sum, r) => sum + r.cost_usd!, 0) : null,
    read: read.length,
  };
};

/** Groups with the most urgent session first, then the most recent; the same order inside a group. */
export function groupSessions(rows: ObserveSession[], by: GroupBy): SessionGroup[] {
  const groups = new Map<string, ObserveSession[]>();
  for (const r of [...rows].sort(
    (a, b) => rank(a.state) - rank(b.state) || (b.last_activity ?? 0) - (a.last_activity ?? 0)
  )) {
    const key = String(r[by] ?? '');
    groups.set(key, [...(groups.get(key) ?? []), r]);
  }
  return [...groups].map(([key, list]) => ({
    key,
    rows: list,
    ...costOf(list),
    label: !key ? MISSING[by] : by === 'state' ? stateLabel(key as SessionState) : key,
    states: STATES.map((state) => ({
      state,
      n: list.filter((r) => r.state === state).length,
    })).filter((x) => x.n),
  }));
}

export const matches = (s: ObserveSession, q: string): boolean =>
  !q.trim() ||
  [
    s.title,
    s.id,
    s.repo,
    s.project,
    s.branch,
    s.worktree,
    s.host,
    s.runtime,
    stateLabel(s.state),
    ...modelsOf(s),
  ].some((v) =>
    String(v ?? '')
      .toLowerCase()
      .includes(q.trim().toLowerCase())
  );

/** agents-observe's own page for a session, unless it is a loopback address: that opens only on the node itself. */
export function dashboardHref(url: string | undefined): string | null {
  if (!url || !URL.canParse(url)) return null;
  const { protocol, hostname } = new URL(url);
  if (protocol !== 'https:' && protocol !== 'http:') return null;
  return /^(localhost|.*\.localhost|127\..*|0\.0\.0\.0|\[::1?\])$/i.test(hostname) ? null : url;
}

/** The pull requests opened from this branch. A default branch or a detached head has none to look for. */
export function pullsHref(nwo: string | undefined, branch: string): string | null {
  if (!nwo || !branch || ['main', 'master', 'HEAD'].includes(branch)) return null;
  return `https://github.com/${nwo}/pulls?q=${encodeURIComponent(`is:pr head:${branch}`)}`;
}
