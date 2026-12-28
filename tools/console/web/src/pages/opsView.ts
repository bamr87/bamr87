// What the Operations page says about each operation, apart from how it is drawn: what running one can do,
// the plain sentence a card leads with, where it is listed, and what a filter keeps. Pure, so opsView.test.ts
// holds it, and in its own module, so an edit to the page is hot-swapped (tools/console/ux/hmr.mjs).
import type { Job, Op } from '../api/types';
import { seconds } from '../lib/format';

/** What the confirm dialog of an operation guards; `none` starts without asking. */
export type Effect = 'none' | 'writes' | 'spends' | 'deletes';

export function effectOf(o: Pick<Op, 'id' | 'remote_write' | 'confirm'>): Effect {
  if (!o.remote_write) return 'none';
  // Its confirm guards the local indices, not GitHub (JobRunner.remoteWrite names it for the same reason).
  if (o.id === 'observe-reset') return 'deletes';
  return o.confirm === 'spend' ? 'spends' : 'writes';
}

export const EFFECT: Record<
  Exclude<Effect, 'none'>,
  { label: string; color: string; says: string }
> = {
  writes: { label: 'can write', color: 'yellow', says: 'Can write to GitHub. It asks you first.' },
  spends: {
    label: 'spends budget',
    color: 'yellow',
    says: 'Spends Claude budget. It asks you first.',
  },
  deletes: {
    label: 'deletes data',
    color: 'red',
    says: 'Deletes data that cannot be restored. It asks you first.',
  },
};

interface GroupDef {
  id: string;
  label: string;
  says: string;
}

/** The server's groups (core.OPS), in the order the page lists them. */
export const GROUPS: GroupDef[] = [
  { id: 'observe', label: 'Observe', says: 'read the fleet and refresh its signals' },
  { id: 'plan', label: 'Plan', says: 'build queues and briefs, and act on them' },
  { id: 'verify', label: 'Verify', says: 'gates and tests' },
  { id: 'lake', label: 'Lake', says: 'the local data lake and its traces' },
  { id: 'content', label: 'Content', says: 'the content sites and the voices' },
  {
    id: 'deploy',
    label: 'Deploy',
    says: 'send changes to the fleet: a dry run unless you tick apply',
  },
  { id: 'refine', label: 'Refine', says: 'the harness itself, and the assistant' },
];

// Observe holds nearly half the list, so it is read by topic. The first pattern an id matches wins, and an
// id none matches is fleet health: a new operation is always listed somewhere.
const FLEET_HEALTH = 'Fleet health';
const OBSERVE_TOPICS: [string, RegExp | null][] = [
  [FLEET_HEALTH, null],
  ['Harnesses and loops', /^(harness|gaps$|agents$|switches$|learn-)/],
  ['Decisions, pull requests and releases', /^(decisions|prs|pm$|releases)/],
  ['Credentials', /^(keys-|secrets-|ai-auth)/],
  ['Telemetry stack', /^observe-/],
  ['Dev stacks', /^dev-/],
  ['Open-source radar', /^stars-/],
];

function topicOf(o: Op): string | null {
  if (o.group !== 'observe') return null;
  return OBSERVE_TOPICS.find(([, re]) => re?.test(o.id))?.[0] ?? FLEET_HEALTH;
}

// A sentence starts with a capital; a file or a key (fleet.yml, pr_queue) keeps its own spelling.
const capital = (s: string) =>
  /^[a-z][a-z-]*(?![\w./])/.test(s) ? s[0].toUpperCase() + s.slice(1) : s;

/** The title under its own heading: "Lake: status" listed under Lake reads "Status". */
export function titleUnder(o: Op): string {
  const m = o.title.match(/^([^:]+): (.+)$/);
  if (!m) return o.title;
  const prefix = m[1].toLowerCase();
  const said =
    prefix === o.group || (o.group === 'observe' && (prefix === 'dev stack' || prefix === 'stars'));
  return said ? capital(m[2]) : o.title;
}

/**
 * The first plain sentence of a description. Many open with the command they run ("tools/dash keys — each
 * workspace's key…"), which pushed what the operation is for past the two lines a card has. The operation's
 * own page keeps the whole text.
 */
export function summary(desc: string): string {
  const plain = desc
    .replace(/`/g, '')
    .replace(/^(?:tools\/|dash-gen |docker compose ).{0,90}?(?: — |: |\)\. )/, '')
    .replace(/\s*\(docs\/[^)]*\)/g, '');
  const end = plain.search(/\.\s+(?=[A-Z])/);
  const first = (end < 0 ? plain : plain.slice(0, end + 1))
    .replace(/\bDRY RUN\b/g, 'dry run')
    .replace(/:\.$/, '.')
    .trim();
  // A description that is itself a command is left as typed.
  return desc.startsWith('`') ? first : capital(first);
}

export type Asks = 'all' | 'no' | 'yes';

export interface Filters {
  q: string;
  group: string;
  asks: Asks;
  /** Leave out what this console cannot run. */
  runnable: boolean;
}

export function matches(o: Op, f: Filters): boolean {
  if (f.group && o.group !== f.group) return false;
  if (f.asks !== 'all' && (effectOf(o) === 'none') !== (f.asks === 'no')) return false;
  if (f.runnable && o.unavailable) return false;
  const text = [o.id, o.title, o.desc, o.group, topicOf(o) ?? ''].join(' ').toLowerCase();
  return f.q
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word));
}

/** Whether the list is narrowed enough to say what each operation does; the whole list is an index of titles. */
export const detailed = (f: Filters): boolean => Boolean(f.q.trim() || f.group || f.asks !== 'all');

export interface Listed extends GroupDef {
  count: number;
  topics: { label: string | null; ops: Op[] }[];
}

/** The operations under their headings, empty ones left out. A group the page has no words for is listed last under its own name. */
export function listed(ops: Op[]): Listed[] {
  const known = new Set(GROUPS.map((g) => g.id));
  const extra = [...new Set(ops.map((o) => o.group))].filter((g) => !known.has(g));
  return [...GROUPS, ...extra.map((id) => ({ id, label: capital(id), says: '' }))].flatMap((g) => {
    const mine = ops.filter((o) => o.group === g.id);
    if (!mine.length) return [];
    const labels = g.id === 'observe' ? OBSERVE_TOPICS.map(([label]) => label) : [null];
    const topics = labels.map((label) => ({
      label,
      ops: mine.filter((o) => topicOf(o) === label),
    }));
    return [{ ...g, count: mine.length, topics: topics.filter((t) => t.ops.length) }];
  });
}

const at = (j: Job) => j.started ?? j.created ?? '';

/** Each operation's newest job. */
export function lastRuns(jobs: Job[]): Map<string, Job> {
  const out = new Map<string, Job>();
  for (const j of jobs) {
    const seen = out.get(j.op);
    if (!seen || at(j) > at(seen)) out.set(j.op, j);
  }
  return out;
}

/** The operations run last, newest first. One that applies a reviewed plan or continues a conversation is not a thing to run again. */
export function recentRuns(ops: Op[], last: Map<string, Job>, limit = 3): { op: Op; job: Job }[] {
  return ops
    .flatMap((op) => {
      const job = last.get(op.id);
      return job && !op.params.some((p) => p === 'plan_id' || p === 'conversation')
        ? [{ op, job }]
        : [];
    })
    .sort((a, b) => at(b.job).localeCompare(at(a.job)))
    .slice(0, limit);
}

/** The settings a run had, to open the form with. Apply is never carried over: a write is asked for each time. */
export function settingsOf(job: Job): Record<string, unknown> {
  return Object.fromEntries(Object.entries(job.params ?? {}).filter(([k]) => k !== 'apply'));
}

/** "5d ago" for a run, or null when it has no readable time. */
export function ranAgo(job: Job, now: number): string | null {
  const t = Date.parse(at(job));
  return Number.isNaN(t) ? null : `${seconds(Math.max(0, (now - t) / 1000))} ago`;
}

/** A card's words for the last run: "ran 5d ago", "failed 2h ago", "running now". */
export function lastRunText(job: Job, now: number): string {
  if (job.status === 'running' || job.status === 'queued') return `${job.status} now`;
  const word = job.status === 'succeeded' ? 'ran' : job.status;
  return [word, ranAgo(job, now)].filter(Boolean).join(' ');
}
