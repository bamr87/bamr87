// The rules the Agent sessions pages apply to /api/agents/observe/*: what a card says about a session or
// a subagent (a fact the store does not have is left out, never shown as a zero or a guess), how sessions
// group, and which links go somewhere for the person reading.
import type {
  ObserveRef,
  ObserveSession,
  ObserveSubagent,
  RefHow,
  SessionState,
} from '../api/observeTypes';
import type { Fact } from '../components/FactCard';
import type { Tone } from '../theme';
import { fmt, seconds, sharePct, usd, when } from '../lib/format';

export const COST_NOTE = 'API-equivalent (estimate)';
export const WINDOWS = ['1h', '24h', '7d', '30d'] as const;

/** A search parameter's value when it is one of the choices, or the fallback. */
export const pick = <T extends string>(value: string | null, of: readonly T[], fallback: T): T =>
  of.includes(value as T) ? (value as T) : fallback;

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

/** A message without the tag some agents wrap their last words in (a conversation summary starts <summary>). */
export const plain = (said: string | null | undefined): string | null =>
  said?.replace(/^\s*(<\/?(summary|analysis|result)>\s*)+/i, '').trim() || null;

/**
 * What the store calls a subagent, or null: a name is never made up from its id. tools/observe_enrich.py names one
 * `<its task> (<type>, <model>)` for agents-observe's own dashboard; here type and model have their own place.
 */
export function subagentName(a: ObserveSubagent): string | null {
  const task = / \([^()]*\)$/.test(a.name ?? '') && a.name!.replace(/…? \([^()]*\)$/, '');
  return (
    (task && a.description?.startsWith(task) && a.description) || a.name || a.description || null
  );
}

/** The name tools/observe_enrich.py gives Claude Code's own calls: suggestions, summaries, progress lines. */
const SIDE_CALL = /^side call\b/;

/** A subagent that left only its stop: no call, no spend, and no name but the one a side call is given. */
export const traceless = (a: ObserveSubagent): boolean => {
  const name = subagentName(a);
  const unnamed = !name || SIDE_CALL.test(name);
  return !a.main && !a.parent && unnamed && !a.agent_type && !a.tool_calls && !a.cost_usd;
};

/** A prompt as a person reads it. One the harness sent (<task-notification>…) is named, not quoted. */
export function promptText(text: string): { text: string; harness: boolean } {
  if (/^\s*Another Claude session sent a message\b/.test(text))
    return { text: 'sent by another Claude session', harness: true };
  if (/^\s*This session is being continued from a previous conversation\b/.test(text))
    return {
      text: 'the summary the session went on from when its context was full',
      harness: true,
    };
  if (/^\s*\[Image: original \d/.test(text))
    return { text: 'sent by the harness: the size of an image', harness: true };
  const tag = /^\s*<([a-z][a-z_-]*)>/i.exec(text)?.[1];
  return tag
    ? { text: `sent by the harness: ${tag.replace(/[-_]/g, ' ')}`, harness: true }
    : { text, harness: false };
}

/** What an agent of a session is called where every row needs a name. */
export const agentLabel = (a: ObserveSubagent): string =>
  a.main ? 'Main agent' : (subagentName(a) ?? 'No name recorded');

export function subagentFacts(a: ObserveSubagent, startedBy: string | null): Fact[] {
  return facts([
    ['Description', a.description !== subagentName(a) && a.description],
    ['Type', a.agent_type],
    ['Model', a.model, true],
    ['Started by', startedBy],
    ['Started', a.started_at ? when(a.started_at) : null],
    ['Ended', a.ended_at ? when(a.ended_at) : null],
    ['Duration', span(a.duration_s)],
    ['Tool calls', count(a.tool_calls)],
    ['Failures', count(a.failures)],
    ['Last message', plain(a.last_message)],
    ['Tokens', tokens(a)],
    ['Cost', known(a.cost_usd) && `${usd(a.cost_usd)} ${COST_NOTE}`],
  ]);
}

const HOW: { how: RefHow; label: string }[] = [
  { how: 'opened', label: 'Opened' },
  { how: 'merged', label: 'Merged' },
  { how: 'changed', label: 'Changed' },
  { how: 'read', label: 'Only read' },
];
/** A session's pull requests and issues by what it did to them, the strongest first. */
export const refGroups = (refs: ObserveRef[]) =>
  HOW.map((h) => ({ ...h, refs: refs.filter((r) => r.how === h.how) })).filter(
    (g) => g.refs.length
  );
/** A pull request this session both opened and merged says so where it is listed as opened. */
export const refAlso = (r: ObserveRef): string | null =>
  r.how !== 'merged' && r.did.includes('merged') ? 'merged' : null;
/** "hub#1442", or "hub issue #12": the two share one numbering, so only an issue needs its kind said. */
export const refName = (r: ObserveRef): string =>
  `${r.repo.split('/')[1]}${r.kind === 'issues' ? ' issue ' : ''}#${r.number}`;

export const GROUPS = ['repo', 'state', 'host', 'runtime', 'model', 'branch'] as const;
export type GroupBy = (typeof GROUPS)[number];
export const MISSING: Record<GroupBy, string> = {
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

/** Opened and never used: no prompt, no call, nothing spent. An editor window that starts an agent leaves one. */
export const unused = (s: ObserveSession): boolean =>
  !s.prompts && !s.tool_calls && !s.subagent_count && !s.cost_usd;

/** The sessions still in play, and the rest: ended, idle, or never used. */
export function splitLive(rows: ObserveSession[]): {
  live: ObserveSession[];
  quiet: ObserveSession[];
} {
  const live = (s: ObserveSession) =>
    s.state === 'needs_you' || (!unused(s) && (s.state === 'working' || s.state === 'waiting'));
  return { live: rows.filter(live), quiet: rows.filter((s) => !live(s)) };
}

const RECENT = 3;
/** The last few quiet sessions that did something, newest first, and the rest: older ones, then the never used. */
export function foldQuiet(rows: ObserveSession[]): {
  recent: ObserveSession[];
  rest: ObserveSession[];
} {
  const used = rows
    .filter((s) => !unused(s))
    .sort((a, b) => (b.last_activity ?? 0) - (a.last_activity ?? 0));
  // One line more is no longer than the button that would hide it.
  const keep = used.length === RECENT + 1 ? RECENT + 1 : RECENT;
  return { recent: used.slice(0, keep), rest: [...used.slice(keep), ...rows.filter(unused)] };
}

/** What a folded list holds: "6 ended, 2 idle, 3 never used". */
export function quietLabel(rows: ObserveSession[]): string {
  const used = rows.filter((s) => !unused(s));
  const none = rows.length - used.length;
  return [
    ...STATES.map((state) => {
      const n = used.filter((s) => s.state === state).length;
      return n ? `${fmt(n)} ${stateLabel(state)}` : '';
    }),
    none ? `${fmt(none)} never used` : '',
  ]
    .filter(Boolean)
    .join(', ');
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

const LOOPBACK = /^(localhost|.*\.localhost|127\..*|0\.0\.0\.0|\[::1?\])$/i;

/** A page of another local service, unless it is a loopback address and this console (`here`) is not on one:
 * a loopback address opens only on the node itself. */
export function dashboardHref(url: string | null | undefined, here = ''): string | null {
  if (!url || !URL.canParse(url)) return null;
  const { protocol, hostname } = new URL(url);
  if (protocol !== 'https:' && protocol !== 'http:') return null;
  return LOOPBACK.test(hostname) && !LOOPBACK.test(here) ? null : url;
}

/** The pull requests opened from this branch. A default branch or a detached head has none to look for. */
export function pullsHref(nwo: string | undefined, branch: string): string | null {
  if (!nwo || !branch || ['main', 'master', 'HEAD'].includes(branch)) return null;
  return `https://github.com/${nwo}/pulls?q=${encodeURIComponent(`is:pr head:${branch}`)}`;
}
