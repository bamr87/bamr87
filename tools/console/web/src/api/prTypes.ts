// The PR queue's documents (/api/prs, /api/prs/detail, /api/prs/plans; tools/fleetcore/prqueue.py and
// prdecide.py, tools/console/pr_detail.py, docs/PR-QUEUE.md). They live here, and not in types.ts,
// because types.ts is held to its size (docs/ARCHITECTURE.md); types.ts re-exports them.
import type { Dict } from './types';

export type PrWho = 'amr' | 'agent' | 'loop' | 'author';
export type PrCheckState = 'failing' | 'action_required' | 'cancelled' | 'pending' | 'green' | 'skipped' | 'none';
export type PrVerdict = 'ready' | 'waiting' | 'not-ready';
export type PrItemState = 'done' | 'todo' | 'wait' | 'held' | 'note';
export interface PrCheckRun {
  name: string; workflow?: string; kind: 'check' | 'status'; state: PrCheckState; conclusion?: string; status?: string;
  url?: string; run_id?: number; superseded?: number; at?: string; earlier?: boolean;
}
/** One thing that is, or is not, left before a pull request merges (ADR 0012). */
export interface PrReadinessItem { key: string; state: PrItemState; text: string; who?: PrWho; act?: string }
export interface PrReadiness { verdict: PrVerdict; left: number; merge?: 'maintainer' | 'agent' | 'second-read' | null; items: PrReadinessItem[] }
/** A question asked of the maintainer, kept as one comment on the pull request (prdecide.py). Its text is
 * data read from GitHub. */
export interface PrDecision {
  id: string; question: string; options: { key: string; text: string; chosen: boolean }[]; open: boolean;
  suggested?: string; suggested_why?: string; context?: string; asked_by?: string; asked_at?: string;
  decided?: { choice: string; by?: string; at?: string; note?: string; via?: string }; problem?: string;
  comment_id?: number; url?: string; updated_at?: string;
}
export interface PrRow {
  key: string; repo: string; number: number; title: string; url: string; author: string; bot: boolean; draft: boolean;
  private: boolean; labels: string[]; age_days?: number; idle_days?: number; head?: string; base?: string; head_sha?: string;
  mergeable?: string; merge_state?: string; review?: string; files?: number;
  checks: { state: PrCheckState; rollup?: string | null; total: number; superseded: number; failing: string[]; cancelled: string[];
    pending: string[]; action_required: string[]; green: number; skipped: number; false_red: boolean; unread?: boolean };
  check_runs: PrCheckRun[];
  kinds: string[]; batch?: string;
  gate: { gated: boolean; reason: string };
  merge_method?: string | null;
  agent_merge: { ok: boolean; why: string };
  next: { who: PrWho; action: string; why: string; act?: string; command?: string };
  triage?: { next_action?: string; question?: string; commands?: string[]; who_hint?: string; url?: string; updated_at?: string };
  read: boolean; review_threads?: number; applies: string[];
  /** Where what the pull request says about itself disagrees with the queue's reading. */
  flags?: string[];
  label?: { state: 'labelled' | 'missing' | 'not-needed'; repo_has_label?: boolean };
  comment?: { state: 'none' | 'current' | 'stale'; why?: string[] };
  tasks?: { total: number; done: number; open: number; options: number; items: string[]; ci_open?: boolean };
  readiness: PrReadiness;
  decisions?: PrDecision[];
  /** The one decision group the row belongs to (PrGroup.id). */
  group: string;
}
export interface PrAction {
  id: string; title: string; op: string; writes: string; governed: string; enabled: boolean; why: string; spend: boolean;
  /** It can be undone and neither merges, closes nor spends. */
  reversible?: boolean;
  /** An agent may apply it without the maintainer's confirm on the plan, now. */
  standing?: boolean;
}
export interface PrBatch { head: string; count: number; repos: number; green: number; gated: number; draft: number; keys: string[] }
export interface PrGroupPart { id: string; title: string; count: number; keys: string[] }
/** The rows that take one decision: who moves them, the bulk action that does, and its parts. */
export interface PrGroup {
  id: string; title: string; who: PrWho; act?: string | null; hint: string; count: number; keys: string[]; parts: PrGroupPart[];
  standing: boolean;
}
export interface PrHygiene {
  id: string; title: string; act: string; count: number; keys: string[]; standing: boolean; hint: string;
  blocked?: { count: number; repos: string[]; why: string };
}
/** Standing approval: the reversible actions an agent may apply without a confirm per plan. */
export interface PrStanding { enabled: boolean; actions: string[]; per_hour: number; why: string }
export interface PrQueue {
  schema: string; generated_at: string; status: string; complete: boolean; rows: PrRow[]; batches: PrBatch[];
  groups: PrGroup[]; hygiene: PrHygiene[]; standing: PrStanding;
  counts: { total: number; who: Record<PrWho, number>; kinds: Dict<number>; gated: number; ungated: number; checks: Dict<number>;
    false_red: number; agent_mergeable: number; unread: number; triaged: number; flags?: Dict<number>; readiness?: Dict<number>;
    decisions?: { open: number; total: number }; groups?: Dict<number>; repos_without_gate_label?: number };
  actions: PrAction[];
  index: { status?: string; source?: string; age_s?: number | null; read_at?: string | null; ttl_s?: number };
  detail: { wanted: number; read: number; stale: number; ttl_s: number };
  elapsed_s: number; budget_s: number; matched: number; outside_registry: string[];
  warnings: string[]; errors: { stage?: string; kind?: string; message?: string }[]; hint?: string | null;
  switches: { merge: boolean; close: boolean; agent: boolean; github_writes: boolean; standing?: boolean };
}
export interface PrPlanItem {
  key: string; repo: string; number: number; title?: string; url?: string; head_sha?: string; do: boolean; skip?: string;
  preview?: string; warnings: string[]; next?: PrRow['next']; gate?: PrRow['gate'];
}
export interface PrPlan {
  schema: string; plan_id: string; action: string; title: string; op: string; params: Dict<unknown>; created_at: string;
  enabled: boolean; why: string; governed: string; writes: string; items: PrPlanItem[]; counts: { do: number; skip: number };
  ceiling_usd?: number; cost_label?: string; warning?: string;
  /** Who proposed it (an agent's label) and why; absent when a person made it on the page. */
  proposed_by?: string; rationale?: string;
  standing?: { ok: boolean; why: string };
}

// --- One pull request in full (/api/prs/detail) -------------------------------
export interface PrFile { path: string; additions?: number; deletions?: number; change?: string; gated?: string }
export interface PrThread {
  path?: string; line?: number; resolved: boolean; outdated: boolean; author?: string; body?: string; truncated?: boolean;
  url?: string; at?: string;
}
export interface PrReview {
  author?: string; state?: string; kind: 'ai-review' | 'review'; at?: string; url?: string; body?: string; truncated?: boolean;
  on_head: boolean;
}
export interface PrDetail {
  schema: string; read_at: string; key: string; state?: string; row: PrRow; body: string; body_truncated: boolean;
  size: { additions?: number; deletions?: number; files?: number };
  files: PrFile[]; files_truncated: boolean; threads: PrThread[]; threads_open: number; reviews: PrReview[];
  ai_review?: PrReview | null; summary?: { body: string; truncated?: boolean; url?: string; updated_at?: string } | null;
  commands: Dict<string>;
}

// --- The plans (/api/prs/plans) -----------------------------------------------
export interface PrPlanSummary {
  plan_id: string; action: string; title: string; op: string; state: 'pending' | 'applied' | 'stale'; created_at: string;
  counts: { do: number; skip: number }; enabled?: boolean; proposed_by?: string; rationale?: string;
  standing?: { ok: boolean; why: string }; keys?: string[]; params?: Dict<unknown>;
  result?: { applied_at?: string; actor?: string; standing?: boolean; ok?: number; failed?: number };
}
export interface PrAuditLine {
  at: string; plan_id: string; action: string; key: string; ok: boolean; result?: string; actor?: string; standing?: boolean;
  wrote?: string | null; head_sha?: string;
}
export interface PrPlans {
  schema: string; state: string; plans: PrPlanSummary[]; counts: { pending: number; applied: number; stale: number };
  standing: PrStanding; standing_used: number; audit: PrAuditLine[];
}
