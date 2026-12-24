// The model plane page's view logic (GET /api/model-plane, fleet-model-plane-view/v1), kept pure so
// modelPlaneView.test.ts proves it without a browser. The document is the plane's own `model-plane json`
// with the account's collections and the models a runtime advertises but cannot load
// (tools/fleetcore/modelplane.py); every field may be missing, so each reader tolerates that.
import type { Tone } from '../theme';

export interface PlaneModel {
  id: string;
  capability?: string;
  repo?: string;
  revision?: string;
  runtime?: string;
  sets?: string[];
  status?: string;
  bytes?: number;
  disk?: string;
  served?: boolean | null;
  loaded?: boolean | null;
  fit?: string;
  vram_gb?: number | null;
  consumers?: string[];
  harness?: string | null;
}

export interface PlaneRepo {
  repo: string;
  state?: string;
  specializations?: string[];
  roles?: number;
  bound?: number;
  next?: string;
}

export interface PlaneRuntime {
  status?: string;
  kind?: string;
  answering?: boolean | null;
  served?: string[];
}

export interface PlaneFinding {
  level?: string;
  rule?: string;
  message?: string;
}

export interface CollectionItem {
  repo: string;
  models?: string[];
  roles?: string[];
  note?: string;
}

export interface PlaneCollection {
  specialization: string;
  title?: string;
  description?: string;
  private?: boolean;
  slug?: string | null;
  url?: string | null;
  count?: number;
  items?: CollectionItem[];
}

export interface Unloadable {
  runtime: string;
  model: string;
  disk?: string;
  bytes?: number;
}

export interface PlaneStatus {
  schema?: string;
  node?: string;
  store?: { hf_home?: string; exists?: boolean; free_bytes?: number; floor_bytes?: number };
  gpu?: { vram_gb?: number; budget_gb?: number; resident_gb?: number };
  runtimes?: Record<string, PlaneRuntime>;
  models?: PlaneModel[];
  repos?: PlaneRepo[];
  findings?: PlaneFinding[];
  summary?: {
    models?: number;
    bytes?: number;
    bytes_on_disk?: number;
    present?: number;
    errors?: number;
    repos?: Record<string, number>;
  };
}

export interface PlaneDoc {
  schema?: string;
  available?: boolean;
  reason?: string;
  read_at?: string;
  source?: { repo?: string; path?: string; commit?: string | null; probed?: boolean };
  plane?: PlaneStatus;
  account?: { user?: string | null; collections?: PlaneCollection[]; reason?: string | null };
  unloadable?: Unloadable[];
}

export const TABS = ['overview', 'models', 'repos', 'runtimes', 'account'] as const;
export type Tab = (typeof TABS)[number];
export const isTab = (v: string | null | undefined): v is Tab =>
  !!v && (TABS as readonly string[]).includes(v);

/** The profile states in the order the plane moves a repo through them (docs/HUGGINGFACE.md). */
export const STATES = ['aligned', 'env', 'change', 'conflict', 'optional'] as const;
export const STATE_HINT: Record<string, string> = {
  aligned: 'uses the plane for every role it names',
  env: 'needs only the variables tools/dash hf env prints for it',
  change: 'needs a code change in its own repository',
  conflict: 'cannot run beside the plane on the node yet',
  optional: 'could use the plane; nothing asks it to',
};

const GB = 1e9;
/** Bytes as gigabytes with one decimal, the unit the plane prints; under 0.1 GB, two significant digits,
 *  so a 6 MB model does not read as nothing. */
export const gb = (bytes: number | null | undefined): string => {
  if (typeof bytes !== 'number') return '—';
  const g = bytes / GB;
  return g > 0 && g < 0.1 ? g.toPrecision(2) : g.toFixed(1);
};
/** The same, as a number for a bar. */
export const gbValue = (bytes: number | null | undefined): number => {
  if (typeof bytes !== 'number') return 0;
  const g = bytes / GB;
  return g > 0 && g < 0.1 ? Number(g.toPrecision(2)) : Math.round(g * 10) / 10;
};

/** A terabyte figure for free space, which runs to thousands of gigabytes. */
export function space(bytes: number | null | undefined): string {
  if (typeof bytes !== 'number') return '—';
  return bytes >= 1e12 ? `${(bytes / 1e12).toFixed(1)} TB` : `${(bytes / GB).toFixed(1)} GB`;
}

export const stateTone = (state: string | undefined): Tone =>
  state === 'aligned'
    ? 'good'
    : state === 'conflict'
      ? 'crit'
      : state === 'env' || state === 'change'
        ? 'warn'
        : 'info';

export const diskTone = (disk: string | undefined): Tone =>
  disk === 'present' ? 'good' : disk === 'partial' ? 'warn' : 'info';

export const findingTone = (level: string | undefined): Tone =>
  level === 'error' ? 'crit' : level === 'warn' || level === 'warning' ? 'warn' : 'info';

/** A runtime's tone: a server that is installed and silent is the one problem; a library or a plan is neutral. */
export function runtimeTone(rt: PlaneRuntime | undefined): Tone {
  if (!rt) return 'info';
  if (rt.answering === true) return 'good';
  if (rt.answering === false && rt.status === 'active') return 'crit';
  return 'info';
}

/** The servers among the runtimes (a library or a batch image is never asked). */
export function servers(doc: PlaneStatus | undefined): Array<[string, PlaneRuntime]> {
  return Object.entries(doc?.runtimes ?? {}).filter(([, rt]) => rt?.kind === 'server');
}

/** The Hub page of a model at its pinned revision, or the repository when the pin is not a commit. */
export function hubUrl(m: Pick<PlaneModel, 'repo' | 'revision'>): string | null {
  if (!m.repo) return null;
  const base = `https://huggingface.co/${m.repo}`;
  return m.revision && /^[0-9a-f]{40}$/.test(m.revision) ? `${base}/tree/${m.revision}` : base;
}

export interface SetRow {
  set: string;
  gb: number;
  disk_gb: number;
  models: number;
  bytes: number;
  [key: string]: unknown;
}

/** Each set's size in the catalog and on disk, largest first: what a pull of that set would fetch. */
export function setRows(models: PlaneModel[] | undefined): SetRow[] {
  const by = new Map<string, { bytes: number; disk: number; models: number }>();
  for (const m of models ?? []) {
    for (const s of m.sets ?? []) {
      const row = by.get(s) ?? { bytes: 0, disk: 0, models: 0 };
      row.bytes += m.bytes ?? 0;
      if (m.disk === 'present') row.disk += m.bytes ?? 0;
      row.models += 1;
      by.set(s, row);
    }
  }
  return [...by.entries()]
    .map(([set, r]) => ({
      set,
      gb: gbValue(r.bytes),
      disk_gb: gbValue(r.disk),
      models: r.models,
      bytes: r.bytes,
    }))
    .sort((a, b) => b.gb - a.gb || a.set.localeCompare(b.set));
}

export interface StateRow {
  state: string;
  count: number;
  [key: string]: unknown;
}

/** Repos per profile state, in the plane's own order, every state shown (a zero is an answer). */
export function stateRows(repos: PlaneRepo[] | undefined): StateRow[] {
  const counts = new Map<string, number>();
  for (const r of repos ?? [])
    counts.set(r.state ?? 'unknown', (counts.get(r.state ?? 'unknown') ?? 0) + 1);
  const known: StateRow[] = STATES.map((state) => ({ state, count: counts.get(state) ?? 0 }));
  const other = [...counts.entries()]
    .filter(([s]) => !(STATES as readonly string[]).includes(s))
    .map(([state, count]) => ({ state, count }));
  return [...known, ...other];
}

export interface ModelFilter {
  capability?: string;
  runtime?: string;
  set?: string;
  disk?: string;
  q?: string;
}

export function filterModels(models: PlaneModel[] | undefined, f: ModelFilter): PlaneModel[] {
  const needle = (f.q ?? '').trim().toLowerCase();
  return (models ?? []).filter(
    (m) =>
      (!f.capability || m.capability === f.capability) &&
      (!f.runtime || m.runtime === f.runtime) &&
      (!f.set || (m.sets ?? []).includes(f.set)) &&
      (!f.disk || m.disk === f.disk) &&
      (!needle ||
        `${m.id} ${m.repo ?? ''} ${(m.consumers ?? []).join(' ')}`.toLowerCase().includes(needle))
  );
}

/** The distinct values of one field, sorted, for a filter's options. */
export function options(
  models: PlaneModel[] | undefined,
  pick: (m: PlaneModel) => string[] | string | undefined
): string[] {
  const out = new Set<string>();
  for (const m of models ?? []) {
    const v = pick(m);
    for (const x of Array.isArray(v) ? v : v ? [v] : []) out.add(x);
  }
  return [...out].sort();
}

export interface Headline {
  present: number;
  models: number;
  bytesOnDisk: number;
  bytes: number;
  answering: number;
  servers: number;
  silent: string[];
  aligned: number;
  repos: number;
  attention: number;
}

/** The four numbers the page opens with. */
export function headline(doc: PlaneDoc): Headline {
  const p = doc.plane ?? {};
  const s = p.summary ?? {};
  const srv = servers(p);
  const repos = p.repos ?? [];
  return {
    present: s.present ?? (p.models ?? []).filter((m) => m.disk === 'present').length,
    models: s.models ?? (p.models ?? []).length,
    bytesOnDisk: s.bytes_on_disk ?? 0,
    bytes: s.bytes ?? 0,
    answering: srv.filter(([, rt]) => rt.answering === true).length,
    servers: srv.length,
    silent: srv
      .filter(([, rt]) => rt.answering === false && rt.status === 'active')
      .map(([name]) => name),
    aligned: repos.filter((r) => r.state === 'aligned').length,
    repos: repos.length,
    attention: (p.findings ?? []).length + (doc.unloadable ?? []).length,
  };
}

/** A profile score as the plane records it: a number to three places, else what was recorded. */
/** What a set's bar adds after its GB: a set under 0.1 GB in MB too (the bar prints one decimal), and its
 *  share on disk. */
export function setExtra(r: Pick<SetRow, 'gb' | 'disk_gb' | 'bytes'>): string {
  const small = r.bytes > 0 && r.gb < 0.1 ? ` (${(r.bytes / 1e6).toFixed(1)} MB)` : '';
  return ` GB${small} · ${r.disk_gb} on disk`;
}

export function score(v: unknown): string {
  if (typeof v === 'number') return v.toFixed(3);
  if (v && typeof v === 'object' && 'value' in (v as Record<string, unknown>))
    return score((v as Record<string, unknown>).value);
  return v == null ? '—' : String(v);
}
