// The release notes' document (/api/releases; tools/fleetcore/releasenotes.py `release-notes/v1`,
// tools/console/release_notes.py, docs/RELEASE-NOTES.md). It lives here, and not in types.ts, because
// types.ts is held to its size (docs/ARCHITECTURE.md); types.ts re-exports it. Every text in it was read
// from GitHub or written by the reviewer: data, never markup.

export type ReleaseBump = 'initial' | 'patch' | 'minor' | 'major';
export type ReleaseVerdict = 'ship' | 'check' | 'hold';
export type ReleaseRisk = 'low' | 'medium' | 'high';
export type ReviewState = 'none' | 'stale' | 'current';

/** The pull request behind a change, as it was read. */
export interface ReleaseChangePr {
  number: number;
  title?: string;
  url?: string;
  author?: string;
  labels?: string[];
  additions?: number;
  deletions?: number;
  files?: number;
  merged_at?: string;
  body?: string;
}
/** The commit behind a change, and its pull request when it has one. */
export interface ReleaseChange {
  headline?: string;
  additions?: number;
  deletions?: number;
  files?: number;
  pr?: ReleaseChangePr;
}
/** One changelog entry. `id` is what the review cites: the short sha, else `#N`, else `eN`. */
export interface ReleaseEntry {
  id: string;
  kind: string;
  text: string;
  scope?: string | null;
  sha?: string | null;
  prs: number[];
  change?: ReleaseChange;
  commit_url?: string;
  pr_url?: string;
  pr?: number;
  /** The same entry appeared this many times; `also` holds the other ids. */
  repeat?: number;
  also?: string[];
}
export interface ReleaseSection {
  title: string;
  kind: string;
  items: ReleaseEntry[];
}
export interface ReleaseComponent {
  name: string | null;
  version: string | null;
  previous: string | null;
  date: string | null;
  compare_url: string | null;
  sections: ReleaseSection[];
  bump: ReleaseBump | null;
  implied: string;
  ok: boolean;
  note: string | null;
}
export interface ReleaseReview {
  summary: string;
  highlights: { title: string; text: string; refs: string[] }[];
  risks: { text: string; refs: string[] }[];
  audience?: string;
  risk: ReleaseRisk;
  version: { ok: boolean; note?: string };
  verdict: ReleaseVerdict;
  why?: string;
  model: string;
  at: string;
  basis?: string;
  version_reviewed?: string;
  dropped?: number;
  cost_usd?: number;
}
export interface Release {
  key: string;
  repo: string;
  number: number;
  url: string;
  title: string;
  head_sha?: string;
  updated_at?: string;
  age_days?: number;
  checks?: string;
  gate?: string;
  next?: string;
  draft?: boolean;
  version: string | null;
  previous: string | null;
  date: string | null;
  compare_url: string | null;
  bump: ReleaseBump | null;
  implied: string | null;
  components: ReleaseComponent[];
  flags: string[];
  counts: {
    entries: number;
    read: number;
    no_pr: number;
    user_facing: number;
    kinds: Record<string, number>;
    readable?: number;
  };
  basis?: string;
  read_at?: string | null;
  unread?: boolean;
  review_state: ReviewState;
  review?: ReleaseReview | null;
  markdown: string;
}
export interface ReleaseRun {
  at: string;
  key: string;
  version?: string | null;
  model: string;
  cost_usd?: number | null;
  turns?: number | null;
  outcome?: string | null;
  verdict?: ReleaseVerdict;
  error?: string;
}
export interface ReleaseNotes {
  /** The PR queue's status (fresh, partial, stale, unavailable, …), made partial when a changelog is old. */
  schema: 'release-notes/v1';
  generated_at: string;
  status: string;
  complete: boolean;
  releases: Release[];
  matched: number;
  counts: {
    releases: number;
    repos: number;
    entries: number;
    user_facing: number;
    breaking: number;
    flagged: number;
    reviews: Record<ReviewState, number>;
    verdicts: Record<ReleaseVerdict, number>;
  };
  review: {
    enabled: boolean;
    model: string;
    budget_usd: number;
    max_per_run: number;
    cost_label: string;
  };
  /** What each flag means, from the model. */
  flags: Record<string, string>;
  read: { wanted: number; read: number; stale: number; ttl_s: number };
  warnings: string[];
  errors: { stage?: string; kind: string; message: string }[];
  runs: ReleaseRun[];
  budget_s: number;
  elapsed_s: number;
}
