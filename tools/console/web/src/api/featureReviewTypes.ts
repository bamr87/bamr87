// The weekly feature review's document (/api/features/review; tools/console/feature_review_api.py,
// tools/feature_review/, ADR 0030). Re-exported from types.ts.

export type FrKind = 'validate' | 'critique' | 'suggest' | 'library' | 'harmonize' | 'spec';
export type FrRole = 'validator' | 'matcher' | 'critic' | 'librarian' | 'harmonizer';
export type FrAction = 'approve' | 'modify' | 'hold' | 'dismiss';
export type FrStatus =
  'new' | 'open' | 'held' | 'approved' | 'applied' | 'dismissed' | 'resolved' | 'expired';

export interface FrDecision {
  action: FrAction;
  at: string;
  by: string;
  week: string;
  note?: string;
  edits?: Record<string, string>;
  applied?: { at: string; files: string[] };
  history?: { action: string; at: string; by?: string; note?: string }[];
}

export interface FrItem {
  id?: string;
  detail: string;
}

export interface FrRow {
  key: string;
  kind: FrKind;
  role: FrRole;
  rule?: string;
  repo: string;
  nwo?: string | null;
  title: string;
  detail?: string;
  proposal?: string;
  items?: FrItem[];
  more?: number;
  subject?: Record<string, unknown>;
  evidence?: string[];
  acceptance?: string[];
  severity: 'high' | 'medium' | 'low';
  priority: string;
  effort: string;
  edit?: { file: string; feature: string; field: string; from: unknown; to: string } | null;
  spec?: { change: string; requirement?: string | null; text: string; features: string[] } | null;
  first_seen: string;
  last_seen: string;
  weeks_seen?: number;
  state: string;
  status: FrStatus;
  decision?: FrDecision | null;
}

export interface FrRoleStats {
  raised: number;
  pending: number;
  approved: number;
  dismissed: number;
  held: number;
  acceptance_pct: number | null;
  false_signal_pct: number | null;
  cost_usd: number;
  approved_per_usd: number | null;
}

export interface FrSummary {
  week: string;
  generated_at: string;
  pending: number;
  by_status: Partial<Record<FrStatus, number>>;
  by_kind: Record<string, { pending: number; total: number }>;
  by_repo: Record<string, number>;
  roles: Record<string, FrRoleStats>;
  last_run: {
    at?: string;
    week?: string;
    scheduled?: boolean;
    cost_usd?: number;
    repos?: number;
    sessions_planned?: number;
    sessions_run?: number;
    counts?: Record<string, number>;
  };
  cost_label: string;
}

export interface FrCluster {
  id: string;
  repos: string[];
  terms: string[];
  size: number;
  kit: boolean;
  members: { repo: string; id: string; title: string; status: string; sim: number }[];
}

export interface FrRun {
  at: string;
  week: string;
  scheduled: boolean;
  repos: number;
  features: number;
  sessions_planned: number;
  sessions_run: number;
  cost_usd: number;
  counts: Record<string, number>;
  notes?: string[];
  sessions?: {
    role: string;
    item: string;
    cost_usd: number | null;
    outcome?: string;
    found: number;
    error?: string;
  }[];
}

export interface FeatureReviewDoc {
  present: boolean;
  writable: boolean;
  week: string | null;
  generated_at: string | null;
  summary: FrSummary | Record<string, never>;
  rows: FrRow[];
  clusters: FrCluster[];
  capabilities: { capability: string; ecosystem: string; libraries: Record<string, string[]> }[];
  runs: FrRun[];
  skipped: { repo: string; reason: string }[];
  actions: FrAction[];
  priorities: string[];
  efforts: string[];
  config: {
    weekday: number;
    run_usd: number;
    monthly_usd: number;
    ai: boolean;
    models: Record<string, string | null>;
  };
  commands: Record<string, string>;
}

export interface FrApplyStep {
  key: string;
  path: string;
  what: 'roadmap' | 'feature';
  text: string;
}
