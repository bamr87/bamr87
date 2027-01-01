// The Overview's verdict on its own inputs. A committed signal that an operation regenerates
// (lib/links SOURCE_HOME `op`) is expected to stay fresh, so its age is news; one nothing
// regenerates (the engagements file, kept by hand) is listed apart, so its age cannot hide the
// day the regenerated ones stopped. On 2026-12-02 the tile read "132d oldest input: engagements"
// while five signals Fleet Pulse writes had been 9.9 days old for a week.
// The rest of the file is what each Overview block may claim from its input: a figure that is
// missing, undated or old reads as unknown, and keeps its date. The node states are here too,
// shared by the Overview's line and the Nodes page.
import type {
  Dict,
  FleetNode,
  HistoryPoint,
  NodeCapacity,
  NodeState,
  ScoreMetric,
  SourceMeta,
  Trend,
  TripWire,
} from '../api/types';
import type { Tone } from '../components/ui';
import { age, fmt } from '../lib/format';

/** Older than this, a regenerated signal is stale: the Freshness timeline's warn line. */
export const STALE_DAYS = 3;
/** Older than this, it is critical: a week of a daily signal missed. */
export const CRIT_DAYS = 7;

export interface SignalAge { key: string; age: number }

export interface SignalVerdict {
  /** Signals the state document expects and does not have. */
  missing: string[];
  undated: string[];
  /** Regenerated signals older than STALE_DAYS, oldest first. */
  stale: SignalAge[];
  /** How many present, dated signals an operation regenerates. */
  regenerated: number;
  /** Of those, how many were regenerated within a day. */
  fresh: number;
  /** Present signals no operation regenerates, oldest first. */
  handKept: SignalAge[];
  tone: Tone;
}

export function signalVerdict(sources: Dict<SourceMeta>, homes: Record<string, { op?: string }>): SignalVerdict {
  const entries = Object.entries(sources);
  const missing = entries.filter(([, v]) => !v.present).map(([k]) => k);
  const undated = entries.filter(([, v]) => v.present && v.age_days == null).map(([k]) => k);
  const dated = entries
    .filter(([, v]) => v.present && v.age_days != null)
    .map(([key, v]) => ({ key, age: v.age_days as number }))
    .sort((a, b) => b.age - a.age);
  const regen = dated.filter((d) => homes[d.key]?.op);
  const handKept = dated.filter((d) => !homes[d.key]?.op);
  const stale = regen.filter((d) => d.age > STALE_DAYS);
  const fresh = regen.filter((d) => d.age <= 1).length;
  const tone: Tone =
    missing.length || (stale[0]?.age ?? 0) > CRIT_DAYS
      ? 'crit'
      : stale.length || undated.length
        ? 'warn'
        : regen.length
          ? 'good'
          : 'info';
  return { missing, undated, stale, regenerated: regen.length, fresh, handKept, tone };
}

/** How old a judgement made from the signals is, when it is old enough to say so (null when it is current). */
export function judgedAgo(ageDays: number | null | undefined): number | null {
  return ageDays != null && ageDays > 1 ? ageDays : null;
}

type Meta = SourceMeta | null | undefined;
type Stamp = string | null | undefined;

export type InputState = 'current' | 'stale' | 'undated' | 'missing';

/** Whether a reading may be presented as today's. */
export function inputState(m: Meta, limit = STALE_DAYS): InputState {
  if (!m?.present) return 'missing';
  if (m.age_days == null) return 'undated';
  return m.age_days > limit ? 'stale' : 'current';
}

/** The day in a signal's stamp: "2026-12-19 06:04 UTC" → "2026-12-19". */
export const dayOf = (stamp: Stamp): string | null =>
  /^\d{4}-\d{2}-\d{2}/.exec(stamp ?? '')?.[0] ?? null;
/** …and its month, "2026-12". */
export const monthOf = (stamp: Stamp): string | null => dayOf(stamp)?.slice(0, 7) ?? null;

/** When an input was written, in words: "2026-12-19, 12d old"; the age is left out while it is under a day. */
export function asOf(m: Meta): string {
  if (!m?.present) return 'missing';
  const old = judgedAgo(m.age_days);
  const parts = [dayOf(m.generated_at), old == null ? null : `${age(old)} old`].filter(
    (x) => x != null
  );
  return parts.join(', ') || (m.age_days == null ? 'undated' : 'under a day old');
}

function stampMs(stamp: Stamp): number | null {
  const t = Date.parse((stamp ?? '').replace(/^(\S+) (\d{2}:\d{2}) UTC$/, '$1T$2:00Z'));
  return Number.isNaN(t) ? null : t;
}

/** Days from one stamp to another, or null when either cannot be read. */
export function daysBetween(from: Stamp, to: Stamp): number | null {
  const a = stampMs(from);
  const b = stampMs(to);
  return a == null || b == null ? null : (b - a) / 86_400_000;
}

export interface FleetHealth {
  scored: number | null;
  unscored: number | null;
  red: number | null;
  amber: number | null;
  green: number | null;
  tone: Tone;
  label: string;
}

/** Repos by health. Green is what is left of the scored repos, so a snapshot without a scored count has no green count. */
export function fleetHealth(t: {
  scored?: number | null;
  unscored?: number | null;
  totals?: Dict<number>;
}): FleetHealth {
  const red = t.totals?.repos_red ?? null;
  const amber = t.totals?.repos_amber ?? null;
  const scored = t.scored ?? null;
  const rest = scored && red != null && amber != null ? scored - red - amber : null;
  const green = rest != null && rest >= 0 ? rest : null;
  const [tone, label]: [Tone, string] = red
    ? ['crit', `${red} red`]
    : red === 0 && amber
      ? ['warn', `${amber} amber`]
      : green
        ? ['good', 'all green']
        : ['info', 'unknown'];
  return { scored, unscored: t.unscored ?? null, red, amber, green, tone, label };
}

export interface BudgetVerdict {
  state: 'over' | 'within' | 'unknown';
  /** What the recorded figures say, whatever their age; null when one is missing. */
  over: boolean | null;
  /** Why the state is unknown. */
  why: string | null;
}

/** A projected month against its ceiling. It is a verdict on this month, so it needs usage data that is recent and from this month. */
export function budgetVerdict(trend: Trend, source: Meta, now: Stamp): BudgetVerdict {
  const { projected_monthly: projected, budget_monthly: ceiling } = trend;
  const over = projected == null || ceiling == null ? null : projected > ceiling;
  const input = inputState(source);
  const month = monthOf(source?.generated_at);
  const why =
    input === 'missing'
      ? 'the usage data is missing'
      : projected == null
        ? 'there is no projection'
        : ceiling == null
          ? 'no ceiling is set'
          : input === 'undated'
            ? 'the usage data has no date'
            : trend.source === 'proxy'
              ? 'billing unavailable · job-minute estimate only'
              : input === 'stale'
                ? `the usage data is ${age(source?.age_days)} old`
                : month !== monthOf(now)
                  ? `the usage data is from ${month ?? 'an unknown month'}`
                  : null;
  if (trend.source === 'proxy') return { state: 'unknown', over: null, why };
  return { state: why != null || over == null ? 'unknown' : over ? 'over' : 'within', over, why };
}

/** What an unknown budget's figures said when they were recorded, so an old breach keeps its date. */
export function recordedVerdict(v: BudgetVerdict, source: Meta): string | null {
  if (v.state !== 'unknown' || v.over == null) return null;
  const day = dayOf(source?.generated_at);
  return `${v.over ? 'over' : 'within'} the ceiling ${day ? `on ${day}` : 'when last recorded'}`;
}

/** One day of Claude spend: measured plus estimated, as the budget counts it (harness_registry.py ai_day_cost). */
export function dayCost(d: {
  cost_usd?: number | null;
  est_cost_usd?: number | null;
  accounted_usd?: number | null;
}): number | null {
  if (d.accounted_usd != null) return d.accounted_usd;
  return d.cost_usd == null && d.est_cost_usd == null
    ? null
    : (d.cost_usd ?? 0) + (d.est_cost_usd ?? 0);
}

/** What a usage sweep left out, from its `coverage` summary; null when it read everything or does not say. */
export function sweepGap(
  usage: { window_days?: number | null; coverage?: unknown } | null | undefined
): string | null {
  const cov = usage?.coverage;
  if (typeof cov !== 'object' || cov === null) return null;
  const { truncated, runs_missed, truncated_repos } = cov as Dict;
  const missed = typeof runs_missed === 'number' ? runs_missed : 0;
  if (truncated !== true && !missed) return null;
  const repos = Array.isArray(truncated_repos) ? truncated_repos.length : 0;
  return `incomplete sweep: ${missed ? `${fmt(missed)} run(s)` : 'some runs'} left out${repos ? ` in ${repos} repo(s)` : ''}`;
}

/** The attention headline. The list is cut at `cap`, so without a total a full list is a floor: "20+". */
export function attentionCount(
  shown: number | null | undefined,
  total: number | null | undefined,
  cap: number
): { headline: string; partial: boolean } {
  if (shown == null) return { headline: fmt(null), partial: false };
  if (total != null) return { headline: fmt(Math.max(total, shown)), partial: total > shown };
  return shown >= cap
    ? { headline: `${shown}+`, partial: true }
    : { headline: fmt(shown), partial: false };
}

/** The latest run of readings at the cap, with its dates. A reading is a day the registry was committed, and days can be missing between two. */
export function readingsAtCap(
  points: Pick<HistoryPoint, 'at' | 'attention'>[],
  cap: number
): { n: number; from: string; to: string } | null {
  const read = points.filter((p) => p.attention != null);
  let n = 0;
  while (n < read.length && (read[read.length - 1 - n].attention ?? 0) >= cap) n += 1;
  return n ? { n, from: read[read.length - n].at, to: read[read.length - 1].at } : null;
}

/** When the repos were last scanned. An offline rebuild stamps the inventory today and reuses an older scan. */
export function scanLabel(
  hr: { generated_at?: string; scan?: { mode?: string; scanned_at?: string | null } },
  now: Stamp
): string {
  const day = dayOf(hr.scan?.scanned_at);
  if (!day) return 'scan date not recorded';
  const old = judgedAgo(daysBetween(hr.scan?.scanned_at, now));
  const reused =
    hr.scan?.mode === 'reused'
      ? `, reused by the ${dayOf(hr.generated_at) ?? 'latest'} rebuild`
      : '';
  return `repos scanned ${day}${old == null ? '' : `, ${age(old)} ago`}${reused}`;
}

/** The live state of the configured schedules, when the scan read it. */
export function scheduleStates(tp: {
  active_scheduled?: number | null;
  disabled_scheduled?: number | null;
  unknown_scheduled?: number | null;
}): string | null {
  const counts: [string, number | null | undefined][] = [
    ['active', tp.active_scheduled],
    ['disabled', tp.disabled_scheduled],
    ['unknown', tp.unknown_scheduled],
  ];
  return (
    counts
      .filter(([, n]) => n != null)
      .map(([word, n]) => `${fmt(n)} ${word}`)
      .join(', ') || null
  );
}

/** Age limits of the health inputs written weekly (fleet.yml `harness.sources` slo_days); the rest use STALE_DAYS. */
const HEALTH_LIMIT: Dict<number | undefined> = { token_rotation: 10, conformance: 14 };
/** The inputs a health verdict reads; one absent from its record is missing. */
const HEALTH_SOURCES = [
  'actions_usage',
  'fleet_triage',
  'issue_pipeline',
  'token_rotation',
  'conformance',
  'ai_usage',
];
/** The input behind each metric and trip wire (dash-gen harness.py). */
const HEALTH_INPUT: Dict<string | undefined> = {
  completion_rate_pct: 'actions_usage',
  effectiveness_pct: 'actions_usage',
  waste_hours: 'actions_usage',
  cost_min_per_verified_run: 'actions_usage',
  standing_failures: 'fleet_triage',
  repos_red: 'fleet_triage',
  escalations_open: 'issue_pipeline',
  agent_prs_open: 'issue_pipeline',
  oldest_credential_age_days: 'token_rotation',
  'pass-rate-floor': 'actions_usage',
  'waste-ceiling': 'actions_usage',
  'cost-spike': 'actions_usage',
  'standing-failures': 'fleet_triage',
  'credential-overdue': 'token_rotation',
};
/** The metric that holds a wire's reading: with no value there, a quiet wire measured nothing. */
const WIRE_METRIC: Dict<string | undefined> = {
  'pass-rate-floor': 'completion_rate_pct',
  'waste-ceiling': 'waste_hours',
  'standing-failures': 'standing_failures',
  'credential-overdue': 'oldest_credential_age_days',
};

type HealthSources = Dict<SourceMeta> | undefined;

function inputNote(key: string, sources: HealthSources): string | null {
  const m = sources?.[key];
  const state = inputState(m, m?.limit_days ?? HEALTH_LIMIT[key]);
  return state === 'current'
    ? null
    : `${key} ${state === 'stale' ? `${age(m?.age_days)} old` : state}`;
}

/** The health inputs that are old, undated or missing, each in words; null when the verdict recorded no inputs at all. */
export function healthInputs(sources: HealthSources): string[] | null {
  if (!sources) return null;
  return [...new Set([...HEALTH_SOURCES, ...Object.keys(sources)])]
    .map((k) => inputNote(k, sources))
    .filter((x) => x != null);
}

/** Why a metric's or a wire's reading cannot pass for a current one, or null when it can. */
export function readingNote(id: string, sources: HealthSources): string | null {
  const key = HEALTH_INPUT[id];
  return key ? inputNote(key, sources) : null;
}

/** A trip wire's state. A quiet wire is ok only when it had a current input and a value to judge. */
export function wireVerdict(
  w: TripWire,
  health: { scorecard?: Dict<ScoreMetric>; sources?: Dict<SourceMeta> }
): { state: 'tripped' | 'ok' | 'unknown'; note: string | null } {
  const metric = WIRE_METRIC[w.id];
  const note =
    readingNote(w.id, health.sources) ??
    (w.measured === false || (metric && health.scorecard?.[metric]?.value == null)
      ? 'no reading'
      : null);
  return { state: w.tripped ? 'tripped' : note ? 'unknown' : 'ok', note };
}

type NodeReading = Pick<FleetNode, 'status' | 'role' | 'docker_error' | 'capacity'>;
export interface NodeView {
  tone: Tone;
  label: string;
  title: string;
}

const NODE_VIEW: Record<NodeState | 'engine', NodeView> = {
  up: { tone: 'good', label: 'up', title: 'reached within the probe time limit' },
  engine: {
    tone: 'warn',
    label: 'engine unavailable',
    title:
      'the machine is reachable and its Docker engine could not be read: stopped, asleep, or out of reach of this console',
  },
  unknown: {
    tone: 'warn',
    label: 'no answer',
    title: 'probed, with no answer within the time limit; the machine may be off or unreachable',
  },
  off: {
    tone: 'info',
    label: 'deployment disabled',
    title:
      'enabled: false in _data/fleet.yml, so the hub deploys nothing here and never probes it; its power state is not read',
  },
  unprobed: {
    tone: 'info',
    label: 'not probed',
    title: 'deployment is enabled; reachability is read on the operator’s machine',
  },
};

/** A capacity reading, when there is one: an engine that is down can still answer `docker info` with 0 CPUs. */
export const measuredCapacity = (n: Pick<FleetNode, 'capacity'>): NodeCapacity | null =>
  n.capacity && n.capacity.cpus > 0 ? n.capacity : null;

/** A reachable node whose Docker engine gave no reading. The edge has no SSH probe, so its engine is its only capacity source. */
export function engineUnavailable(n: NodeReading): boolean {
  if (n.status !== 'up') return false;
  const fromEngine = n.role === 'edge' || n.capacity?.via === 'engine';
  return Boolean(n.docker_error) || (fromEngine && !measuredCapacity(n));
}

/** What a node's state says, with deployment, reachability and the Docker engine told apart. */
export const nodeView = (n: NodeReading): NodeView =>
  NODE_VIEW[engineUnavailable(n) ? 'engine' : n.status] ?? NODE_VIEW.unknown;
