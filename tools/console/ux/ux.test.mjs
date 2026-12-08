// The UX harness's tests: `node --test tools/console/ux/ux.test.mjs` (Node's own runner, no dependency). The rules on
// plain objects, the contract held to the rules and to docs/specs/FRONTEND.md, the walker's pure helpers, the
// history, and the labelled evals at a perfect score. ../test_ux_harness.py runs this file in python-tests.
import { strict as assert } from 'node:assert';
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { DEFAULT_CONTRACT, dropRequest, isLoopback, loadContract, navFromSource, noise, ours, playwright, previousRun } from './audit.mjs';
import { CASES, facts, score } from './evals.mjs';
import { line, parseHistory, withChanges } from './history.mjs';
import { isComponentName, nonComponentExports } from './hmr.mjs';
import {
  CHECKS, cell, evaluate, gallery, layoutFindings, markdown, options, pageFindings, rank, sameChoiceLabels, signature, siteFindings, sourceFindings, tagNorms, tally, trend,
} from './rules.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, '..', '..', '..');
const ids = (fs) => fs.map((f) => f.id).sort();

/** The contract as an object, read the way the dash reads it (python3 + PyYAML), or null where that is missing. */
function contract() {
  const py = spawnSync(process.env.PYTHON || 'python3', ['-c', 'import json,sys,yaml; json.dump(yaml.safe_load(open(sys.argv[1])), sys.stdout)', DEFAULT_CONTRACT], { encoding: 'utf8' });
  return py.status === 0 ? JSON.parse(py.stdout) : null;
}

test('a page that says what the nav calls it, in one heading, reports nothing', () => {
  const f = facts({ route: '/switches', h1: ['Switches'] });
  assert.deepEqual(pageFindings(f, { label: 'Switches', section: 'Harnesses' }), []);
});

test('the heading checks: missing, several, another name, a code key, a skipped level', () => {
  assert.deepEqual(ids(pageFindings(facts({ h1: [] }), { label: 'X' })), ['no-h1']);
  assert.deepEqual(ids(pageFindings(facts({ h1: ['A', 'B'] }), { label: 'A' })), ['many-h1']);
  assert.deepEqual(ids(pageFindings(facts({ h1: ['Fleet AI workflows'] }), { label: 'Inventory' })), ['title-mismatch']);
  assert.deepEqual(ids(pageFindings(facts({ h1: ['harnesses: Harnesses'], crumbs: ['Config'] }), { label: 'Config' })), ['code-in-heading']);
  const skip = facts({ h1: ['PR queue'], headings: [{ level: 1, text: 'PR queue' }, { level: 3, text: 'Ready' }] });
  assert.deepEqual(ids(pageFindings(skip, { label: 'PR queue' })), ['heading-skip']);
});

test('a breadcrumb naming the nav page, or a copy section, excuses a heading in other words', () => {
  assert.deepEqual(pageFindings(facts({ h1: ['Harnesses — the contract'], crumbs: ['Config', 'Harnesses'] }), { label: 'Config' }), []);
  assert.deepEqual(pageFindings(facts({ h1: ["Let's Collaborate"] }), { label: 'Contact', section: 'Profile' }), []);
});

test('the contract sets the limits: a page long by its numbers is long, and not by the defaults', () => {
  const tall = facts({ h1: ['Features'], scroll: { height: 954 * 7, viewport: 954 } });
  assert.deepEqual(ids(pageFindings(tall, { label: 'Features' })), ['long-page']);
  assert.deepEqual(pageFindings(tall, { label: 'Features' }, {}, options({ limits: { screens_info: 8, screens_warn: 12 } })), []);
});

test('two unnamed controls offering the same words collide; a control that names itself does not', () => {
  const r = (group, name, groupLabel = '') => ({ group, name, groupLabel });
  assert.deepEqual(sameChoiceLabels([r('a', 'Chart'), r('b', 'Chart'), r('a', 'Table')]), [{ name: 'Chart', groups: ['a', 'b'] }]);
  assert.deepEqual(sameChoiceLabels([r('a', 'Chart', 'cost by day'), r('b', 'Chart', 'minutes by day')]), []);
});

test('a page laid out unlike most of the app is named, and five pages that agree are not', () => {
  const page = (route, layout = {}, section = 'Fleet') => ({ route, section, facts: facts({ route, layout: { h1_size: 22, h1_left: 0, header_gap: 20, h2_sizes: [15], ...layout } }) });
  const same = ['/a', '/b', '/c', '/d', '/e'].map((r) => page(r));
  assert.deepEqual(layoutFindings(same), []);
  const [f, ...more] = layoutFindings([...same, page('/switches', { header_gap: 48 }), page('/about', { h1_size: 40 }, 'Profile'), page('/near', { header_gap: 21 })]);
  assert.deepEqual([f.id, f.page, f.detail, more.length], ['layout-drift', '/switches', 'gap under the page header 48px, usually 20px', 0]);
  assert.deepEqual(layoutFindings([page('/a'), page('/b', { h1_size: 40 })]), [], 'two pages have no majority');
});

test('the gallery escapes what a page says and leads with the pages that have findings', () => {
  const shot = (route) => ({ route, label: route, facts: { route }, shots: { mobile: `${route.slice(1)}.png` } });
  const out = gallery({ base: 'x', generated: 'now', pages: [shot('/ok'), shot('/bad')], findings: [{ page: '/bad', severity: 'warn', title: '<b>', detail: '"q"' }] });
  assert.ok(out.indexOf('bad.png') < out.indexOf('ok.png'));
  assert.ok(out.includes('&lt;b&gt;') && !out.includes('<b><b>'));
});

test('the nav checks: a long section, a label used twice', () => {
  const items = (n) => Array.from({ length: n }, (_, i) => ({ label: `P${i}`, to: `/p${i}` }));
  assert.deepEqual(ids(siteFindings([{ label: 'Fleet', items: items(13) }])), ['section-size']);
  assert.deepEqual(ids(siteFindings([{ label: 'A', items: [{ label: 'Jobs', to: '/a' }] }, { label: 'B', items: [{ label: 'Jobs', to: '/b' }] }])), ['duplicate-label']);
});

test('norms and stories: pass, warn under rollout, fail when it gates, unverified when no check ran', () => {
  const c = {
    norms: [
      { id: 'N1', checks: ['no-h1'], rollout: 'warn' }, { id: 'N2', checks: ['overflow-x'] },
      { id: 'N3', checks: ['hmr-reload'], rollout: 'warn' }, { id: 'N4', checks: ['slow'] },
    ],
    stories: [{ id: 'S1', norms: ['N1', 'N4'] }, { id: 'S2', norms: ['N2'] }, { id: 'S3', norms: ['N3'] }],
  };
  const found = [{ id: 'no-h1', page: '/a' }, { id: 'overflow-x', page: '/b' }];
  const ev = evaluate(c, found, new Set(CHECKS.page));
  assert.deepEqual(ev.norms.map((n) => [n.id, n.verdict]), [['N1', 'warn'], ['N2', 'fail'], ['N3', 'unverified'], ['N4', 'pass']]);
  assert.deepEqual(ev.stories.map((s) => [s.id, s.verdict]), [['S1', 'warn'], ['S2', 'fail'], ['S3', 'unverified']]);
  assert.deepEqual(tagNorms(found, c).map((f) => f.norms), [['N1'], ['N2']]);
});

test('the trend names what is new and what got fixed since the last run with the same key', () => {
  const before = { at: 't0', signatures: ['no-h1@/a', 'dense@/costs'], counts: { total: 2 } };
  const t = trend(before, [{ id: 'dense', page: '/costs' }, { id: 'slow', page: '/live' }]);
  assert.deepEqual([t.new, t.fixed, t.delta.total], [['slow@/live'], ['no-h1@/a'], 0]);
  assert.equal(trend(null, []), null);
  const hist = `${JSON.stringify({ key: 'k1', at: '1' })}\n{torn\n${JSON.stringify({ key: 'k2', at: '2' })}\n${JSON.stringify({ key: 'k1', at: '3' })}\n`;
  assert.equal(previousRun(hist, 'k1').at, '3');
  assert.equal(previousRun(hist, 'k9'), null);
  const runs = withChanges(parseHistory(hist));
  assert.deepEqual(runs.map((r) => r.at), ['1', '2', '3']);
});

test('rank puts the worst first; tally and the report header count every category', () => {
  const fs = [{ id: 'a', severity: 'info', category: 'ui', page: '/', title: 'A' }, { id: 'b', severity: 'crit', category: 'navigation', page: '/', title: 'B | b' },
    { id: 'c', severity: 'warn', category: 'dev', page: 'src: x', title: 'C' }];
  assert.deepEqual(rank(fs).map((f) => f.id), ['b', 'c', 'a']);
  const t = tally(fs);
  assert.deepEqual([t.total, t.crit, t.dev], [3, 1, 1]);
  const md = markdown({ base: 'b', pages: [], viewport: { width: 1, height: 1 }, counts: t, findings: fs, generated: 'now', evaluation: null, trend: null });
  assert.match(md, /\| crit \| navigation \| `\/` \| B \\\| b \|/);
  assert.equal(signature(fs[0]), 'a@/');
  // A backslash is escaped before the pipe, so a title cannot break out of its cell (CodeQL js/incomplete-sanitization).
  assert.equal(cell('a\\|b\nc'), 'a\\\\\\|b c');
  assert.deepEqual(ids(sourceFindings([{ file: 'pages/X.tsx', exports: ['helper'] }])), ['hmr-reload']);
});

test('the walker keeps the page\'s own requests and errors, and drops the environment\'s', () => {
  const base = 'http://127.0.0.1:5173';
  assert.equal(ours(`${base}/api/state`, base), true);
  assert.equal(ours(`${base}/@vite/client`, base), false);
  assert.equal(ours('http://127.0.0.1:4001/api/state', base), false);
  assert.equal(dropRequest(`${base}/api/live/stream`, 'net::ERR_ABORTED', base), true);
  assert.equal(dropRequest(`${base}/api/state`, 'net::ERR_CONNECTION_RESET', base), false);
  assert.equal(noise('Failed to load resource', 'http://127.0.0.1:4100/', base), true);
  assert.equal(noise('In HTML, div cannot be a descendant of p', `${base}/src/pages/Jobs.tsx`, base), false);
});

test('only a plain-http server on this machine counts as local, judged on the parsed host', () => {
  for (const b of ['http://127.0.0.1:5173', 'http://localhost:4001', 'http://[::1]:5173']) assert.equal(isLoopback(b), true, b);
  for (const b of ['http://127.0.0.1.evil.test', 'http://localhost@evil.test', 'http://127.0.0.1:5173@evil.test', 'https://127.0.0.1:5173', 'not a url']) {
    assert.equal(isLoopback(b), false, b);
  }
});

test('a contract path that does not exist is judged with the defaults, not an error', () => {
  assert.deepEqual(loadContract('/nonexistent/FRONTEND.contract.yml'), {});
  assert.deepEqual(loadContract(''), {});
});

test('the nav read from the console\'s source has every section and resolves the link helpers', () => {
  const nav = navFromSource(readFileSync(join(REPO, 'tools', 'console', 'web', 'src', 'nav.ts'), 'utf8'));
  assert.equal(nav.length, 9);
  const all = nav.flatMap((s) => s.items);
  assert.ok(all.length >= 40, `${all.length} items`);
  assert.ok(all.every((i) => i.to.startsWith('/')));
  assert.ok(all.some((i) => i.to === '/switches') && all.some((i) => i.to === '/'));
});

test('the hot-swap lint: helpers, hooks and ALL_CAPS constants reload the tab; components and types do not', () => {
  assert.equal(isComponentName('StatTile'), true);
  assert.equal(isComponentName('KIND_TEXT'), false);
  assert.deepEqual(nonComponentExports('export const KIND_TEXT = 1;\nexport function RepoApp() {}\nexport type T = 1;'), ['KIND_TEXT']);
});

test('the contract names only checks the audit has, stories name only its norms, adopted ids are spec rows', (t) => {
  const c = contract();
  if (!c) return t.skip('python3 with PyYAML is not on this PATH');
  const known = new Set([...CHECKS.page, ...CHECKS.site, ...CHECKS.layout, ...CHECKS.source]);
  const normIds = c.norms.map((n) => n.id);
  assert.equal(new Set(normIds).size, normIds.length, 'norm ids are unique');
  for (const n of c.norms) {
    for (const check of n.checks) assert.ok(known.has(check), `${n.id} names ${check}, which the audit does not have`);
    assert.ok(['adopted', 'proposed'].includes(n.status), `${n.id}: status ${n.status}`);
    assert.equal(n.rollout, 'warn', `${n.id} gates: a contract change the § 33.7 rollout has not made`);
  }
  for (const s of c.stories) for (const id of s.norms) assert.ok(normIds.includes(id), `${s.id} names ${id}, not a norm`);
  const spec = readFileSync(join(REPO, 'docs', 'specs', 'FRONTEND.md'), 'utf8');
  for (const n of c.norms.filter((x) => x.status === 'adopted')) assert.match(spec, new RegExp(`\\| ${n.id} \\|`), `${n.id} is not a row of FRONTEND.md`);
  for (const n of c.norms.filter((x) => x.status === 'proposed')) assert.match(n.id, /^UX-/, `${n.id}: a proposed norm takes a UX-* id until it is a spec row`);
  const every = new Set(c.norms.flatMap((n) => n.checks));
  for (const check of known) assert.ok(every.has(check), `the audit's ${check} belongs to no norm`);
});

test('the labelled evals: every case, noise filter and lint row is right (precision and recall 1.0)', () => {
  const s = score(JSON.parse(readFileSync(CASES, 'utf8')));
  const wrong = [...s.cases, ...s.noise, ...s.hmr].filter((r) => !r.ok);
  assert.deepEqual(wrong, []);
  for (const [id, m] of Object.entries(s.checks)) assert.deepEqual([id, m.precision, m.recall], [id, 1, 1]);
  assert.ok(s.total >= 25, `${s.total} labelled rows`);
});

test('a history line says what changed', () => {
  const r = { at: '2026-12-02T04:16:40.000Z', base: 'b', viewport: 'desktop', routes: ['/jobs'], counts: { total: 3, crit: 0, warn: 1 }, norms: { A: 'pass', B: 'warn' }, new: ['x@/a'], fixed: [] };
  assert.match(line(r), /norms 1 pass · 1 warn · 0 fail · 0 unverified {2}1 new, 0 fixed/);
});

// ---- the walk (walk.mjs): what it may touch, what it walks, how it judges a page ----
import { controlKey, isSafeControl, isWrite, pageVerdict, policy, routesFor } from './walk.mjs';

test('the walk touches only tabs, disclosures and filters, never one that acts', () => {
  assert.equal(isSafeControl({ kind: 'tab', label: 'README' }), true);
  assert.equal(isSafeControl({ kind: 'disclosure', label: 'Details' }), true);
  assert.equal(isSafeControl({ kind: 'filter', label: 'Filter projects' }), true);
  assert.equal(isSafeControl({ kind: 'button', label: 'Details' }), false, 'a plain button can act');
  for (const label of ['Start the stack', 'Apply plan', 'Run loop', 'Delete', 'Merge', 'Stop the stack', 'Dispatch'])
    assert.equal(isSafeControl({ kind: 'disclosure', label }), false, label);
  assert.equal(isSafeControl({ kind: 'tab', label: 'Logs', inDialog: true }), false, 'nothing inside a dialog');
  assert.equal(isSafeControl({ kind: 'disclosure', label: 'PROFILE', inChrome: true }), false, 'not the nav or header');
  const long = `${'Everything this card knows about the repository and its last week of runs, '.repeat(2)}then delete it`;
  assert.equal(isSafeControl({ kind: 'disclosure', label: long.slice(0, 60), name: long }), false, 'an action word past the label the report prints');
  assert.equal(isSafeControl({ kind: 'disclosure', label: '' }), false, 'an unnamed icon button');
  assert.equal(isSafeControl({ kind: 'disclosure', label: 'Details', submits: true }), false, 'a click that submits its form');
  assert.notEqual(controlKey({ kind: 'tab', label: 'Logs', nth: 0 }), controlKey({ kind: 'tab', label: 'Logs', nth: 1 }));
  assert.deepEqual(['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH', 'DELETE'].filter(isWrite), ['POST', 'PUT', 'PATCH', 'DELETE']);
});

test('the policy takes tabs, then disclosures, then one filter, up to the cap', () => {
  const c = [
    { id: '0', index: 0, kind: 'filter', label: 'Search a' }, { id: '1', index: 1, kind: 'disclosure', label: 'More' },
    { id: '2', index: 2, kind: 'tab', label: 'Logs' }, { id: '3', index: 3, kind: 'filter', label: 'Search b' },
    { id: '4', index: 4, kind: 'disclosure', label: 'Apply plan' },
  ];
  assert.deepEqual(policy(c, 10).map((x) => x.id), ['2', '1', '0']);
  assert.deepEqual(policy(c, 1).map((x) => x.id), ['2']);
});

test('the walk visits each route once, adds every app, and never opens a never-open page', () => {
  const nav = [{ label: 'Fleet', items: [{ label: 'Apps', to: '/apps' }, { label: 'Terminal', to: '/terminal' }, { label: 'Apps again', to: '/apps' }] }];
  const r = routesFor(nav, { apps: [{ id: 'kvlite', name: 'kvlite' }, { id: 'zer0-CMS', name: 'zer0-CMS' }], never: ['/terminal'] });
  assert.deepEqual(r.map((x) => x.to), ['/apps', '/apps/kvlite', '/apps/zer0-CMS']);
  assert.deepEqual(routesFor(nav, { only: ['/x'] }).map((x) => x.to), ['/x']);
});

test('a page is critical when it did not load, threw or shows an error; a failed request is a warning', () => {
  assert.equal(pageVerdict({ controls: [], failed: [], pageErrors: [] }).ok, true);
  assert.equal(pageVerdict({ error: 'timeout' }).ok, false);
  assert.equal(pageVerdict({ broken: 'Something went wrong' }).ok, false);
  assert.equal(pageVerdict({ pageErrors: ['TypeError: x is undefined'] }).ok, false);
  const v = pageVerdict({ failed: [{ url: '/api/x', status: 503 }], controls: [{ kind: 'tab', label: 'Logs', ok: false, why: 'did not become selected' }] });
  assert.equal(v.ok, true);
  assert.equal(v.warn.length, 2);
  assert.equal(pageVerdict({ controls: [{ kind: 'tab', label: 'Logs', ok: true, broken: 'Failed to load' }] }).ok, false);
  assert.deepEqual(pageVerdict({ blocked: [{ method: 'POST', url: '/api/x', after: 'tab "Logs"' }] }).crit, ['blocked POST /api/x after tab "Logs"']);
  const framed = pageVerdict({ blocked: [{ method: 'POST', url: 'http://127.0.0.1:3001/api/ds/query', framed: true }] });
  assert.deepEqual([framed.ok, framed.warn], [true, ['blocked POST http://127.0.0.1:3001/api/ds/query in a frame']]);
  assert.deepEqual(pageVerdict({ consoleErrors: ['The above error occurred in <Card>', 'Failed to load resource: 503'] }).warn, ['console error: The above error occurred in <Card>']);
});

// A fixture site walked by a real browser: runs where the harness's Playwright is installed (`dash ux setup`).
const launched = await playwright().then(({ chromium }) => chromium.launch(process.env.FLEET_UX_CHROMIUM ? { executablePath: process.env.FLEET_UX_CHROMIUM } : {})).catch(() => null);
await launched?.close();
const browserTest = (name, fn) => test(name, { skip: launched ? false : 'no Playwright browser here' }, fn);

/** Serve `files` (path → body, or a status number), walk them, and return the exit code, the report and what was written. */
async function walk(files, ...args) { return drive('walk.mjs', files, ...args); }
async function drive(script, files, ...args) {
  const writes = [];
  const server = createServer((q, r) => {
    if (q.method !== 'GET') writes.push(`${q.method} ${q.url}`);
    const body = files[q.url];
    r.writeHead(typeof body === 'string' ? 200 : body ?? 404, { 'content-type': q.url.endsWith('.ts') ? 'text/javascript' : q.url.startsWith('/api/') ? 'application/json' : 'text/html' });
    r.end(typeof body === 'string' ? body : '');
  });
  await new Promise((ok) => { server.listen(0, '127.0.0.1', ok); });
  const child = spawn(process.execPath, [join(HERE, script), '--base', `http://127.0.0.1:${server.address().port}`, '--no-history', '--json',
    '--out', mkdtempSync(join(tmpdir(), 'ux-walk-')), ...args]);
  let out = ''; let err = '';
  child.stdout.on('data', (d) => { out += d; }); child.stderr.on('data', (d) => { err += d; });
  const code = await new Promise((ok) => { child.on('close', ok); });
  server.close();
  return { code, err, writes, report: out ? JSON.parse(out) : null };
}
const NAV = (...to) => `export const NAV = [{ label: 'S', items: ${JSON.stringify(to.map((t) => ({ label: t, to: t })))} }];`;
const DISCLOSE = (text, name = 'Details', js = '') => `<button type=button aria-expanded=false onclick="const o = this.ariaExpanded !== 'true'; this.ariaExpanded = o; this.nextSibling.hidden = !o; ${js}">${name}</button><p hidden>${text}</p>`;

browserTest('the audit sees a crushed name, a spilt one and what only the assistant breaks, and not a box that scrolls', async () => {
  const card = (inner, css = '') => `<div style="border:1px solid;width:120px;${css}">${inner}</div>`;
  const long = 'a_name_with_no_place_to_break_in_it';
  const r = await drive('audit.mjs', {
    '/': '<main><h1>Home</h1></main>',
    '/crushed': `<main><h1>Crushed</h1><div style="width:9px;overflow-wrap:anywhere">default_branch</div></main>`,
    '/spilt': `<main><h1>Spilt</h1>${card(long)}</main>`,
    '/fine': `<main><h1>Fine</h1>${card(long, 'overflow-x:auto')}${card(long, 'overflow-wrap:anywhere;width:200px')}</main>`,
    '/docked': `<main><h1>Docked</h1><div style="border:1px solid;width:calc(700px - var(--app-shell-aside-offset, 0px) * 1.5)"><span style="white-space:nowrap">${long} ${long}</span></div></main>`,
    '/src/nav.ts': NAV('/crushed', '/spilt', '/fine', '/docked'),
  }, '--viewport', 'all', '--contract', '');
  assert.equal(r.code, 0, r.err);
  const seen = Object.fromEntries(r.report.pages.map((p) => [p.route, p.findings.filter((f) => /text/.test(f.id)).map((f) => `${f.id} ${f.layout ?? 'desktop'}`)]));
  assert.deepEqual(seen, { '/crushed': ['crushed-text desktop'], '/spilt': ['text-spill desktop'], '/fine': [], '/docked': ['text-spill assistant'] });
});

browserTest('a walk that has nothing to walk exits 2, not 0', async () => {
  const none = await walk({ '/': '<main>x</main>', '/src/nav.ts': 'export const NAV = [];' });
  assert.equal(none.code, 2, none.err);
  assert.match(none.err, /declares no nav to walk/);
  for (const [apps, said] of [[401, /answered 401/], ['{}', /answered 200 and lists no repo/]]) {
    const r = await walk({ '/': '<main>x</main>', '/src/nav.ts': NAV('/'), '/api/apps': apps }, '--apps');
    assert.equal(r.code, 2, r.err);
    assert.match(r.err, said);
  }
});

browserTest('the walk opens every same-named control and finds the one that breaks the page', async () => {
  const r = await walk({ '/': `<main><h1>Cards</h1>${DISCLOSE('fine')}${DISCLOSE('Something went wrong')}${DISCLOSE('fine')}</main>`, '/src/nav.ts': NAV('/') });
  assert.equal(r.code, 1, r.err);
  assert.equal(r.report.counts.controls, 3);
  assert.deepEqual(r.report.pages[0].controls.map((c) => c.broken ?? null), [null, 'Something went wrong', null]);
  const capped = await walk({ '/': `<main>${DISCLOSE('a')}${DISCLOSE('b')}${DISCLOSE('c')}</main>`, '/src/nav.ts': NAV('/') }, '--controls', '1');
  assert.equal(capped.code, 0, capped.err);
  assert.equal(capped.report.counts.controls_left, 2);
});

browserTest('a write never leaves the browser, and the page that tried one fails', async () => {
  const r = await walk({
    '/': `<main>${DISCLOSE('x', 'Retry', "fetch('/api/retry', { method: 'POST' }).catch(() => {})")}</main>`,
    '/beacon': `<main>${DISCLOSE('x', 'More', "navigator.sendBeacon('/api/beacon', 'x')")}</main>`,
    '/form': '<main><form method=post action=/api/form><button aria-expanded=false>Details</button></form></main>',
    '/src/nav.ts': NAV('/', '/beacon', '/form'),
  });
  assert.equal(r.code, 1, r.err);
  assert.deepEqual(r.writes, []);
  assert.deepEqual(r.report.pages.map((p) => p.crit), [
    ['blocked POST /api/retry after disclosure "Retry"'], ['blocked POST /api/beacon after disclosure "More"'], []]);
  assert.equal(r.report.pages[2].controls.length, 0, 'a submit button was pressed');
});

browserTest('a framed page that throws because its POST was blocked is a warning; the page itself throwing is not', async () => {
  // `localhost` is another origin than the walk's 127.0.0.1, served by the same fixture.
  const frame = "<script>document.write(`<main><iframe src=http://localhost:${location.port}/framed></iframe></main>`)</script>";
  const r = await walk({
    '/': frame,
    '/own': `${frame}<script>setTimeout(() => { throw new Error('ours'); }, 400)</script>`,
    '/framed': "<script>fetch('/api/read', { method: 'POST' }).catch(() => { const e = new Error('theirs'); e.stack = ''; throw e; })</script>",
    '/src/nav.ts': NAV('/', '/own'),
  });
  assert.equal(r.code, 1, r.err);
  assert.deepEqual(r.writes, []);
  const [framed, own] = r.report.pages;
  assert.equal(framed.ok, true, JSON.stringify(framed.crit));
  assert.match(framed.warn.join('; '), /blocked POST http:\/\/localhost:\d+\/api\/read in a frame.*console error: .*/);
  assert.deepEqual(own.crit, ['script error: Error: ours']);
});
