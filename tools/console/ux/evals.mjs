#!/usr/bin/env node
// The UX audit's own evaluation: run the rules over the labelled cases in evals/cases.json and score
// each check — precision (of the times it fired on a labelled case, how often it should have) and
// recall (of the times it should have fired, how often it did) — plus the noise filters and the
// hot-swap lint. `tools/dash ux eval` prints the scorecard; ux.test.mjs holds it at 1.0, so a rule
// change that starts missing a real defect, or flagging a fixed one, fails the build.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { dropRequest, noise } from './audit.mjs';
import { nonComponentExports } from './hmr.mjs';
import { pageFindings } from './rules.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const CASES = join(HERE, 'evals', 'cases.json');
const BASE = 'http://127.0.0.1:5173';

/** A page's facts with every field collect.mjs returns: the case gives only what it is about. */
export function facts(partial = {}) {
  const h1 = partial.h1 ?? [];
  return {
    route: '/', title: '', crumbs: [], h1, mains: 1, images_no_alt: 0, skeletons: 0, boundary: false, textLength: 500,
    headings: h1.map((text) => ({ level: 1, text })),
    ...partial,
    controls: { total: 10, unnamed: [], unnamedCount: 0, radios: [], external: 0, ...(partial.controls ?? {}) },
    scroll: { height: 954, viewport: 954, width: 1335, viewportWidth: 1335, ...(partial.scroll ?? {}) },
  };
}

/** The scorecard of a cases document. `ok` is true when every case, noise row and lint row is right. */
export function score(doc) {
  const checks = {};
  const tally = (id) => (checks[id] ??= { tp: 0, fp: 0, fn: 0 });
  const cases = (doc.cases ?? []).map((c) => {
    const found = new Set(pageFindings(facts(c.facts), c.item ?? {}, c.run ?? {}).map((f) => f.id));
    const missing = (c.expect ?? []).filter((id) => !found.has(id));
    const forbidAll = (c.forbid ?? []).includes('*');
    const unexpected = [...found].filter((id) => (forbidAll ? !(c.expect ?? []).includes(id) : (c.forbid ?? []).includes(id)));
    for (const id of c.expect ?? []) (found.has(id) ? tally(id).tp++ : tally(id).fn++);
    for (const id of unexpected) tally(id).fp++;
    return { id: c.id, ok: !missing.length && !unexpected.length, found: [...found], missing, unexpected };
  });
  for (const t of Object.values(checks)) {
    t.precision = t.tp + t.fp ? t.tp / (t.tp + t.fp) : 1;
    t.recall = t.tp + t.fn ? t.tp / (t.tp + t.fn) : 1;
  }
  const noiseRows = (doc.noise ?? []).map((n) => {
    const dropped = n.kind === 'request' ? dropRequest(n.url, n.error, BASE) : noise(n.text, n.location, BASE);
    return { id: n.id, ok: dropped === n.drop, dropped };
  });
  const hmrRows = (doc.hmr ?? []).map((h) => {
    const got = nonComponentExports(h.source);
    return { id: h.id, ok: JSON.stringify(got) === JSON.stringify(h.reloads), got };
  });
  const all = [...cases, ...noiseRows, ...hmrRows];
  return { ok: all.every((r) => r.ok), passed: all.filter((r) => r.ok).length, total: all.length, cases, checks, noise: noiseRows, hmr: hmrRows };
}

export function scorecard(s) {
  const pct = (x) => `${Math.round(x * 100)}%`;
  const lines = [`UX audit evals: ${s.passed}/${s.total} right`, '', 'check                 tp  fp  fn  precision  recall'];
  for (const [id, t] of Object.entries(s.checks).sort()) {
    lines.push(`${id.padEnd(20)} ${String(t.tp).padStart(3)} ${String(t.fp).padStart(3)} ${String(t.fn).padStart(3)}  ${pct(t.precision).padStart(9)}  ${pct(t.recall).padStart(6)}`);
  }
  for (const r of [...s.cases, ...s.noise, ...s.hmr].filter((x) => !x.ok)) lines.push(`WRONG ${r.id}: ${JSON.stringify(r)}`);
  return `${lines.join('\n')}\n`;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const s = score(JSON.parse(readFileSync(CASES, 'utf8')));
  process.stdout.write(scorecard(s));
  process.exit(s.ok ? 0 : 1);
}
