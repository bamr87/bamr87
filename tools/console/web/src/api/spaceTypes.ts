// What GET /api/space and /api/space/{repo} answer (tools/fleetcore/space.py; docs/SPACE-MAP.md).

export type SpaceKind = 'docs' | 'code' | 'image' | 'data' | 'media' | 'binary' | 'other';
export type SpaceMeasure = 'bytes' | 'files' | 'lines';
export type SpaceLevel = 'warn' | 'error' | 'info';

export type SpaceCount = Record<SpaceMeasure, number>;
export type SpaceKinds = Partial<Record<SpaceKind, SpaceCount>>;

export interface SpaceKindInfo {
  id: SpaceKind;
  label: string;
  holds: string;
}

export interface SpaceRule {
  family: 'bloat' | 'organize';
  title: string;
  why: string;
  fix: string;
  /** One of § 41's own limits; the rest is what the map points out. */
  law: boolean;
}

export interface SpaceLimits {
  committed_file_kb: number;
  image_kb: number;
  keep: string[];
  levels: Record<string, string>;
  review: Record<string, number>;
  /** The reason this repository has values of its own; empty when it has none. */
  override: string;
}

interface SpaceRepoHead {
  name: string;
  nwo: string;
  category: string;
  status: string;
  /** Where the checkout is, from the hub's root. */
  path: string;
  branch: string;
  hub: boolean;
}

export interface SpaceAbsent extends SpaceRepoHead {
  available: false;
  reason: string;
}

export interface SpaceRepoFacts extends SpaceRepoHead, SpaceCount {
  available: true;
  head: string;
  committed_at: string | null;
  kinds: SpaceKinds;
  history_bytes: number;
  commits: number;
  shallow: boolean;
  review: { files: number; bytes: number };
  /** Why § 41 does not apply here ("archived"), or empty. */
  exempt: string;
}

export interface SpaceFleetRow extends SpaceRepoFacts {
  /** `once`: the files this finding names and no earlier one does, so the sum over the findings is `review`. */
  findings: Record<
    string,
    { count: number; bytes: number; level: SpaceLevel; once: { files: number; bytes: number } }
  >;
}

export interface SpaceShared {
  files: number;
  extra: number;
  groups: { repos: string[]; files: number; extra: number; example: string }[];
  items: { bytes: number; extra: number; where: { repo: string; path: string }[] }[];
}

export interface SpaceFleetDoc {
  schema: string;
  read_at: string;
  kinds: SpaceKindInfo[];
  rules: Record<string, SpaceRule>;
  limits: SpaceLimits;
  repos: SpaceFleetRow[];
  absent: SpaceAbsent[];
  totals: SpaceCount & {
    history_bytes: number;
    repos: number;
    kinds: SpaceKinds;
    review: { files: number; bytes: number };
  };
  shared: SpaceShared;
}

export interface SpaceItem {
  path: string;
  bytes: number;
  lines?: number;
  files?: number;
  folder?: boolean;
  levels?: number;
  times?: number;
  others?: string[];
}

export interface SpaceFinding {
  rule: string;
  family: 'bloat' | 'organize';
  level: SpaceLevel;
  count: number;
  bytes: number;
  items: SpaceItem[];
}

/** path, bytes, kind, lines (null: not text), last commit (epoch seconds, null in a shallow clone), commits. */
export type SpaceFileRow = [string, number, SpaceKind, number | null, number | null, number];

interface SpaceRepoShared {
  schema: string;
  kinds_order: SpaceKindInfo[];
  rules: Record<string, SpaceRule>;
  limits: SpaceLimits;
}

export type SpaceRepoDoc = SpaceRepoShared &
  (
    | SpaceAbsent
    | (SpaceRepoFacts & {
        findings: SpaceFinding[];
        file_columns: string[];
        files_table: SpaceFileRow[];
      })
  );
