#!/usr/bin/env node
// The UX audit's history from a terminal (`tools/dash ux history [N] [--base URL]`): one line per run,
// oldest first — when, what it walked, its counts, its norm verdicts, and what changed since the run
// before it with the same key. The fleet MCP tool `ux_history` reads the same file.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { UX_HOME } from './audit.mjs';

/** The runs of a history file's text, oldest first; a torn line (an interrupted write) is skipped. */
export function parseHistory(text) {
  return text.split('\n').filter(Boolean).flatMap((line) => {
    try { return [JSON.parse(line)]; } catch { return []; }
  });
}

/** Each run with what changed since the previous run of the same key: `new` and `fixed` finding signatures. */
export function withChanges(runs) {
  const last = new Map();
  return runs.map((r) => {
    const before = last.get(r.key);
    last.set(r.key, r);
    if (!before) return { ...r, new: null, fixed: null };
    const now = new Set(r.signatures ?? []);
    const then = new Set(before.signatures ?? []);
    return { ...r, new: [...now].filter((s) => !then.has(s)), fixed: [...then].filter((s) => !now.has(s)) };
  });
}

export function line(r) {
  const verdicts = Object.values(r.norms ?? {});
  const v = (k) => verdicts.filter((x) => x === k).length;
  const change = r.new == null ? 'first run' : `${r.new.length} new, ${r.fixed.length} fixed`;
  const routes = Array.isArray(r.routes) ? r.routes.join(',') : r.routes;
  return `${r.at.slice(0, 19)}  ${r.base}  ${r.viewport}  ${routes}  ${r.counts.total} findings (${r.counts.crit} crit, ${r.counts.warn} warn)  norms ${v('pass')} pass · ${v('warn')} warn · ${v('fail')} fail · ${v('unverified')} unverified  ${change}`;
}

if (process.argv[1]?.endsWith('history.mjs')) {
  const path = join(UX_HOME, 'history.jsonl');
  const n = Number(process.argv.find((a) => /^\d+$/.test(a)) ?? 10);
  const i = process.argv.indexOf('--base');
  const base = i > -1 ? process.argv[i + 1] : '';
  if (!existsSync(path)) {
    process.stdout.write(`no UX audit has run yet (${path}): tools/dash ux audit\n`);
  } else {
    const runs = withChanges(parseHistory(readFileSync(path, 'utf8'))).filter((r) => !base || r.base.startsWith(base));
    for (const r of runs.slice(-n)) process.stdout.write(`${line(r)}\n`);
  }
}
