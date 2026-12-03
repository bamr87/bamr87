// The rules the Agents pages apply to the loop index (/api/orchestration), apart
// from the pages so they hot-swap and the rules are tested on their own: which
// loops a filter keeps, which findings a loop carries and how loud they are,
// where the copies of a cron disagree, and how a setting's value reads in one
// line. Nothing here fetches or renders.
import type { JsonValue, LoopRecord, LoopSetting, OrchFinding, OrchestrationIndex, Severity } from '../api/orchestrationTypes';
import type { Tone } from '../components/ui';

export const SEVERITIES: Severity[] = ['error', 'warn', 'info'];
export const KINDS = ['scheduled', 'event', 'mention', 'dispatch', 'local'] as const;

/** The finding rules that say two copies of a cron disagree. */
export const CRON_RULES = new Set(['cron-drift', 'switch-cron-drift', 'schedule-undeclared']);
/** The finding rules that say a switch's records disagree: two recorded states, or a projected flip never recorded. */
export const SWITCH_RULES = new Set(['switch-two-states', 'switch-unrecorded']);

export interface LoopFilter {
  /** 'all' or one loop kind. */
  kind: string;
  aiOnly: boolean;
  withFindings: boolean;
  q: string;
}

export const NO_FILTER: LoopFilter = { kind: 'all', aiOnly: false, withFindings: false, q: '' };

/** A model field (one, several, or none) as a list. */
export const modelList = (model: string | string[] | null | undefined): string[] =>
  model == null ? [] : (Array.isArray(model) ? model : [model]).filter((m) => m !== '');

/** Every model a loop's agents run, de-duplicated, in the loop's own order first. */
export function loopModels(loop: LoopRecord): string[] {
  const out = [...loop.models];
  for (const a of loop.agents) for (const m of modelList(a.model)) if (!out.includes(m)) out.push(m);
  return out;
}

/** What the search box reads for a loop: its id and title, the models, each switch's key and name. */
export function haystack(loop: LoopRecord): string {
  return [
    loop.id, loop.title, loop.workflow ?? '', loop.entry ?? '',
    ...loopModels(loop),
    ...loop.switches.flatMap((s) => [s.key, s.name ?? '']),
  ].join(' ').toLowerCase();
}

/** A finding that counts as one (an info is a note, not a finding, for the "with findings" filter). */
const loud = (f: OrchFinding) => f.severity === 'error' || f.severity === 'warn';

export function filterLoops(loops: LoopRecord[], f: LoopFilter): LoopRecord[] {
  const needle = f.q.trim().toLowerCase();
  return loops.filter((l) =>
    (f.kind === 'all' || l.kind === f.kind)
    && (!f.aiOnly || l.ai)
    && (!f.withFindings || l.findings.some(loud))
    && (!needle || haystack(l).includes(needle)));
}

/** A finding's severity → the tone it is shown in. */
export const severityTone = (s: Severity): Tone => (s === 'error' ? 'crit' : s === 'warn' ? 'warn' : 'info');

export function severityCounts(findings: OrchFinding[]): Record<Severity, number> {
  const out: Record<Severity, number> = { error: 0, warn: 0, info: 0 };
  for (const f of findings) out[f.severity] = (out[f.severity] ?? 0) + 1;
  return out;
}

/** What marks a row of the index: a cron that disagrees with its copies, a switch with two records. */
export function loopFlags(loop: LoopRecord): { cronDrift: OrchFinding[]; twoStates: OrchFinding[] } {
  return {
    cronDrift: loop.findings.filter((f) => CRON_RULES.has(f.rule) && f.severity !== 'info'),
    twoStates: loop.findings.filter((f) => SWITCH_RULES.has(f.rule)),
  };
}

/** The switch keys a switch finding names (`switches.loops.<key> …` or `variables.<name>`). */
export function twoStateKeys(loop: LoopRecord): Set<string> {
  const keys = new Set<string>();
  for (const f of loopFlags(loop).twoStates) {
    const hit = loop.switches.find((s) => f.message.includes(`switches.loops.${s.key} `) || (s.name && f.path === `variables.${s.name}`));
    if (hit) keys.add(hit.key);
  }
  return keys;
}

const order = (s: Severity) => SEVERITIES.indexOf(s);
const findingKey = (f: OrchFinding) => [f.severity, f.rule, f.loop ?? '', f.path ?? '', f.message].join('\u0000');

/**
 * Every finding of the index once: the top-level list (global and per loop) and
 * any a loop carries that the list does not, errors first, then by loop and rule.
 */
export function allFindings(doc: Pick<OrchestrationIndex, 'findings' | 'loops'>): OrchFinding[] {
  const seen = new Map<string, OrchFinding>();
  for (const f of [...doc.findings, ...doc.loops.flatMap((l) => l.findings)]) {
    const k = findingKey(f);
    if (!seen.has(k)) seen.set(k, f);
  }
  return [...seen.values()].sort((a, b) =>
    order(a.severity) - order(b.severity) || (a.loop ?? '').localeCompare(b.loop ?? '') || a.rule.localeCompare(b.rule));
}

/** Errors and warnings to show; infos to keep behind a toggle. */
export function splitFindings(list: OrchFinding[]): { loud: OrchFinding[]; info: OrchFinding[] } {
  return { loud: list.filter(loud), info: list.filter((f) => !loud(f)) };
}

export interface CronCopy {
  /** Where this copy lives. */
  where: string;
  cron: string;
  /** It disagrees with the contract. */
  mismatch: boolean;
}

/**
 * Every copy of a loop's cron: the contract (fleet.yml `schedule:`), each cron
 * the workflow runs, and each cron a switch restates — each marked when it
 * disagrees with the contract. A workflow's crons disagree when the contract
 * is not among them (a workflow may run more than one).
 */
export function cronCopies(loop: LoopRecord): CronCopy[] {
  const s = loop.schedule;
  const contract = s.contract;
  const out: CronCopy[] = [];
  if (contract) out.push({ where: `schedule.${s.key ?? '?'}`, cron: contract, mismatch: false });
  const wf = s.workflow ?? [];
  const wfDrift = Boolean(contract) && wf.length > 0 && !wf.includes(contract!);
  for (const c of wf) out.push({ where: loop.workflow ?? 'workflow', cron: c, mismatch: wfDrift && c !== contract });
  for (const sw of loop.switches) {
    if (sw.cron) out.push({ where: `switches.loops.${sw.key}.cron`, cron: sw.cron, mismatch: Boolean(contract) && sw.cron !== contract });
  }
  return out;
}

/** The loop's cron for the index row: the contract, else the workflow's first, else null. */
export const mainCron = (loop: LoopRecord): string | null => loop.schedule.contract ?? loop.schedule.workflow?.[0] ?? null;

/** A setting's value in one line: lists joined, booleans as on/off, an object as its compact JSON. */
export function formatValue(v: JsonValue | undefined): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? 'on' : 'off';
  if (typeof v === 'number' || typeof v === 'string') return String(v);
  if (Array.isArray(v)) return v.length ? v.map((x) => (x !== null && typeof x === 'object' ? JSON.stringify(x) : formatValue(x))).join(', ') : '[]';
  return JSON.stringify(v);
}

/** The Config page section a setting path belongs to: its first segment. */
export const configSection = (path: string): string => path.split('.', 1)[0];

export function filterSettings(rows: LoopSetting[], q: string): LoopSetting[] {
  const needle = q.trim().toLowerCase();
  if (!needle) return rows;
  return rows.filter((r) => `${r.path} ${formatValue(r.value)} ${r.source}`.toLowerCase().includes(needle));
}

export function settingsTally(rows: LoopSetting[]): { total: number; editable: number } {
  return { total: rows.length, editable: rows.filter((r) => r.editable).length };
}

/** The legacy Loops-page id a link may carry → the canonical loop id (the index's `id`). */
export function canonicalId(loops: LoopRecord[], id: string): string | null {
  return loops.find((l) => l.id === id)?.id ?? loops.find((l) => l.console?.id === id)?.id ?? null;
}

/** A dollar cap as the pages show it: "$8" or "$1.50"; null is "—". */
export function cap(usd: number | null | undefined): string {
  if (usd == null) return '—';
  return Number.isInteger(usd) ? `$${usd}` : `$${usd.toFixed(2)}`;
}

/** The gate of a switch in a few words: the variable it reads, the fleet.yml key, or that it has none. */
export function gateLabel(gate: string, name: string | null): string {
  if (gate === 'repo_variable') return `vars.${name ?? '?'}`;
  if (gate === 'fleet_config') return name ?? 'fleet.yml';
  if (gate === 'none') return 'no switch';
  return name ? `${gate}: ${name}` : gate;
}
