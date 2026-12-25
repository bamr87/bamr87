// What /api/agents/observe/* answers (agents_observe.py): agents-observe's store, folded and redacted.
// A field the store does not have is null or absent, never a zero.

export type SessionState = 'needs_you' | 'working' | 'waiting' | 'idle' | 'ended';

/** The time cells every lane of one answer shares. */
export interface ObserveCells {
  start: string;
  start_ms: number;
  bucket_s: number;
  buckets: number;
}

/** One session on those cells: prompts and tool calls per cell, and the cells an ask was open in. */
export interface ObserveLane {
  steps: number[];
  asked: number[];
}

export interface ObserveSession {
  id: string;
  id_short: string;
  title: string;
  slug: string;
  project: string;
  repo: string;
  branch: string;
  worktree: string;
  host: string;
  agent_class: string;
  runtime: string;
  model: string;
  models?: string[];
  state: SessionState;
  time_in_state_s: number | null;
  doing: string;
  started_at: number | null;
  duration_s: number | null;
  last_activity: number | null;
  prompts: number;
  tool_calls: number;
  failures: number;
  denials: number;
  subagent_count: number;
  files_edited: number | null;
  commits: string[] | null;
  usage_available: boolean;
  usage_reason?: string;
  tokens: number | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  cache_hit_rate?: number | null;
  cost_usd: number | null;
  url: string;
  observe_url?: string;
  lane?: ObserveLane;
}

export interface ObserveSubagent {
  id: string;
  main: boolean;
  stored: boolean;
  name: string | null;
  description: string | null;
  agent_type: string | null;
  agent_class?: string | null;
  model: string | null;
  usage_available: boolean;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  duration_s: number | null;
  tool_calls: number | null;
  /** From the subagent's own hook events: its first event and its SubagentStop. Null without them. */
  started_at?: string | null;
  ended_at?: string | null;
  failures?: number | null;
  /** The redacted, clipped last_assistant_message of its SubagentStop. */
  last_message?: string | null;
  /** The agent that started it; null when the store has no such call. The main agent has none. */
  parent?: string | null;
  /** Its level in the tree: 0 is the main agent. */
  depth?: number;
  /** What it and every agent under it did together; null where a part is unknown. */
  with_children?: { subagents: number; tool_calls: number | null; cost_usd: number | null };
}

export type RefHow = 'opened' | 'merged' | 'changed' | 'read';

/** A pull request or an issue the session acted on, with the strongest thing it did to it. */
export interface ObserveRef {
  repo: string;
  number: number;
  kind: 'pull' | 'issues';
  how: RefHow;
  /** Everything it did to it, `how` first. */
  did: RefHow[];
  url: string;
}

/** What a session belongs to. Each part is an exact match, or it is not there. */
export interface ObserveLinks {
  refs: ObserveRef[];
  refs_omitted: number;
  run: {
    source: string | null;
    loop: string | null;
    step: string | null;
    item: string | null;
    outcome: string | null;
  } | null;
  traces: { available: boolean; count: number | null; url: string | null; reason: string | null };
}

interface Answer {
  available: boolean;
  reason?: string;
  as_of: string;
  newest_event_age_s: number | null;
}

export interface ObserveSessions extends Answer {
  window?: string;
  count?: number;
  truncated?: boolean;
  cost_label?: string;
  sessions?: ObserveSession[];
  timeline?: ObserveCells;
}

/** What one prompt spent. Its cost includes the subagents it started; its tool calls do not. */
export interface ObservePrompt {
  prompt_id: string;
  time: string | null;
  text: string;
  cost_usd: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  duration_s: number | null;
  tool_calls: number | null;
  models: string[];
}

export interface ObserveFailure {
  id: number;
  hook: string;
  tool: string;
  what: string;
  /** What the call set out to do, in its own words when it had some. */
  action: string;
  cause: string;
  result: string;
  status: string;
}

export interface ObserveDetail extends Answer {
  session?: ObserveSession;
  subagents?: ObserveSubagent[];
  delegation?: { subagents: number | null; cost_usd: number | null; share_of_cost: number | null };
  tools?: Record<string, number>;
  failures?: ObserveFailure[];
  usage?: { prompts: ObservePrompt[] | null; prompts_omitted?: number };
  links?: ObserveLinks;
}

/** One group of a summary. Every column adds up to the window's total. */
export interface ObserveGroup {
  sessions: number;
  working: number;
  prompts: number;
  tool_calls: number;
  failures: number;
  denials: number;
  tokens: number;
  cost_usd: number;
  transcripts_read: number;
  transcripts_missing: number;
  median_duration_s?: number;
  steps?: number[];
}

/** What calls failed on, or were refused for, with the last session it happened in. */
export interface ObserveCause {
  tool: string;
  kind: 'failure' | 'denial';
  cause: string;
  count: number;
  sessions: number;
  last_session: string;
  last_at: string | null;
  url: string;
}

/** What the prompts of one Mountain Time day cost, their subagents included. A day without prompts has no row. */
export interface ObserveDay {
  day: string;
  prompts: number;
  unpriced_prompts: number;
  cost_usd: number;
  groups: Record<string, number>;
}

/** What the window's sessions handed to subagents, and the sessions that spent most on them. */
export interface ObserveFanout {
  sessions: number;
  subagents: number;
  cost_usd: number;
  unpriced_sessions: number;
  share_of_cost: number | null;
  top: {
    id: string;
    title: string;
    repo: string;
    subagents: number;
    cost_usd: number | null;
    session_cost_usd: number | null;
    share_of_cost: number | null;
  }[];
}

export interface ObserveSummary extends Answer {
  sessions?: number;
  working?: number;
  prompts?: number;
  tool_calls?: number;
  failures?: number;
  denials?: number;
  tokens?: number;
  cost_usd?: number;
  transcripts_read?: number;
  transcripts_missing?: number;
  sessions_truncated?: boolean;
  coverage?: string;
  tool_calls_by_tool?: Record<string, number>;
  failures_by_tool?: Record<string, number>;
  denials_by_tool?: Record<string, number>;
  causes?: ObserveCause[];
  groups?: Record<string, ObserveGroup>;
  timeline?: ObserveCells;
  days?: ObserveDay[];
  days_split_by?: string;
  delegation?: ObserveFanout;
}

export interface ObserveToolTime {
  tool: string;
  calls: number;
  p50_ms: number;
  p95_ms: number;
  max_ms: number;
  total_s: number;
}

export interface ObserveFlowSession {
  id: string;
  id_short: string;
  title: string;
  repo: string;
  branch: string;
  state: SessionState;
  working_s: number;
  waiting_s: number;
  idle_s: number;
}

export interface ObserveFlow extends Answer {
  time?: Record<'working' | 'waiting' | 'idle', { seconds: number; share: number | null }>;
  waits?: { count: number; p50_s: number | null; p95_s: number | null; max_s: number | null };
  needs_amr_count?: number;
  slow_tools?: ObserveToolTime[];
  orphaned_tool_calls?: number;
  by_session?: ObserveFlowSession[];
  how_time_is_counted?: string;
}
