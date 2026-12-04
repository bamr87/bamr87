#!/usr/bin/env node
// The UX walk: open every page an app declares and USE it the way a person browsing would — select each
// tab, open and close each disclosure, type into each filter — headless, or headed on the desktop at a
// pace a person can follow. The audit (audit.mjs) reads each page and never touches it; the walk is its
// functional half: did every page load, did any of its own requests fail, did a script throw, did an
// error boundary show, and did every control it touched respond.
//
// It changes nothing. It never presses a plain button, submits a form, presses Enter, follows a link off
// the page, or touches anything inside a dialog, the nav or the header; a control whose name says it acts
// (apply, run, start, delete…) is skipped even when its role looks harmless. So the only requests it
// causes are the GETs a page makes when a tab or a filter changes.
//
// Repeatable: report.json and summary.md under the harness's cache, one line per run in
// walk-history.jsonl. Which control to touch next is one function (`policy`), so a local model choosing
// from the page's accessibility snapshot can replace the fixed order (roadmap: local-llm-ui-explorer).
//
//   node tools/console/ux/walk.mjs [--base URL] [--only /a,/b] [--apps] [--headed] [--slow MS]
//        [--controls N] [--viewport desktop|mobile] [--out DIR] [--shots] [--json] [--no-history]
//
// --base      the app to walk (default http://127.0.0.1:4001, the console).
// --only      these routes instead of every nav page.
// --apps      also every repo the console's app portal lists, at /apps/<id> (GET /api/apps).
// --headed    a visible browser on the desktop, with a badge saying what the walk is doing.
// --slow      milliseconds between actions (default 0 headless, 350 headed).
// --controls  at most this many controls per page (default 12).
// Exit code: 0 when every page loaded clean, 1 when one did not, 2 when the walk itself could not run.
import { spawnSync } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  DEFAULT_CONTRACT, UX_HOME, VIEWPORTS, dropRequest, isLoopback, loadContract, navFromApp, navFromSource, noise, ours, playwright,
} from './audit.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..', '..');
const CONSOLE_SRC = join(REPO, 'tools', 'console', 'web', 'src');
export const SCHEMA_WALK = 'ux-walk/v1';

/** A control whose accessible name says it acts on something: never touched, whatever its role. */
export const ACTS = /\b(apply|run|start|stop|restart|delete|remove|merge|confirm|save|submit|dispatch|file|send|post|publish|deploy|rebuild|kill|clear|reset|flip|upgrade|install|create|approve|revoke|cancel|sync|push|pull|close|archive|disable|enable|toggle on|toggle off|sign (in|out)|log ?out|pair|attach)\b/i;
/** What a page shows when it broke rather than rendered. */
export const BROKEN = /something went wrong|unexpected application error|failed to load|error loading|cannot read propert|is not a function|chunk ?load ?error/i;

/**
 * Whether the walk may touch a control. Only three kinds are read-only by construction: a tab (it shows a
 * panel), a disclosure (it shows or hides content in place) and a filter field (it narrows a list); and
 * only outside a dialog, the nav and the header, and only when its name does not say it acts.
 */
export function isSafeControl({ kind, label = '', inDialog = false, inChrome = false }) {
  if (!['tab', 'disclosure', 'filter'].includes(kind)) return false;
  if (inDialog || inChrome) return false;
  return !ACTS.test(label);
}

/** The deterministic policy: tabs first, then disclosures, then one filter; at most `max`. */
export function policy(candidates, max) {
  const order = { tab: 0, disclosure: 1, filter: 2 };
  const safe = candidates.filter(isSafeControl);
  const filters = safe.filter((c) => c.kind === 'filter').slice(0, 1);
  return [...safe.filter((c) => c.kind !== 'filter'), ...filters]
    .sort((a, b) => order[a.kind] - order[b.kind] || a.index - b.index).slice(0, max);
}

/** The routes to walk: the nav's (or `only`), then each app's page, each once, never the never-open ones. */
export function routesFor(nav, { only = [], apps = [], never = ['/terminal'] } = {}) {
  const items = nav.flatMap((s) => s.items.map((i) => ({ ...i, section: s.label })));
  const base = only.length ? only.map((to) => items.find((i) => i.to === to) ?? { label: to, to, section: '' }) : items;
  const appRoutes = apps.map((a) => ({ label: a.name || a.id, to: `/apps/${encodeURIComponent(a.id)}`, section: 'Apps' }));
  const seen = new Set();
  return [...base, ...appRoutes].filter((r) => r.to && !never.includes(r.to) && !seen.has(r.to) && seen.add(r.to));
}

/**
 * One page's verdict. Critical: it did not load, a script threw, or it shows an error boundary. A warning: one
 * of its own requests failed, or a control it touched did not respond. ok means no critical problem.
 */
export function pageVerdict(rec) {
  const crit = [];
  const warn = [];
  if (rec.error) crit.push(`did not load: ${rec.error}`);
  if (rec.broken) crit.push(`shows an error: "${rec.broken}"`);
  for (const e of rec.pageErrors ?? []) crit.push(`script error: ${e}`);
  for (const f of rec.failed ?? []) warn.push(`request ${f.status || 'failed'} ${f.url}`);
  for (const c of rec.controls ?? []) if (!c.ok) warn.push(`${c.kind} "${c.label}" ${c.why}`);
  return { ok: crit.length === 0, crit, warn };
}

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i > -1 && process.argv[i + 1] && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : fallback;
}
const flag = (name) => process.argv.includes(name);

function gitHead() {
  const g = spawnSync('git', ['-C', REPO, 'rev-parse', '--short', 'HEAD'], { encoding: 'utf8' });
  return g.status === 0 ? g.stdout.trim() : null;
}

/** Mark every candidate control on the page (data-walk-id) and describe it; runs inside the page. */
function collectCandidates() {
  // Ids from an earlier pass would now name two elements; each pass marks afresh.
  document.querySelectorAll('[data-walk-id]').forEach((el) => el.removeAttribute('data-walk-id'));
  const out = [];
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
  };
  const name = (el) => (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 60);
  const where = (el) => ({
    inDialog: !!el.closest('[role=dialog],[role=alertdialog],dialog'),
    inChrome: !!el.closest('nav,header,[role=navigation],[role=banner]'),
  });
  const add = (el, kind) => {
    if (!visible(el) || el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    const id = String(out.length);
    el.setAttribute('data-walk-id', id);
    out.push({ id, index: out.length, kind, label: name(el), ...where(el) });
  };
  document.querySelectorAll('[role=tab]:not([aria-selected=true])').forEach((el) => add(el, 'tab'));
  document.querySelectorAll('button[aria-expanded=false]:not([role=combobox]):not([aria-haspopup=menu]):not([aria-haspopup=listbox]):not([aria-haspopup=dialog])').forEach((el) => add(el, 'disclosure'));
  document.querySelectorAll('input[type=search],[role=searchbox],input[placeholder*="ilter" i],input[placeholder*="earch" i]').forEach((el) => add(el, 'filter'));
  return out;
}

async function badge(page, text) {
  await page.evaluate((t) => {
    let b = document.getElementById('__ux_walk_badge');
    if (!b) {
      b = document.createElement('div');
      b.id = '__ux_walk_badge';
      b.style.cssText = 'position:fixed;bottom:12px;right:12px;z-index:2147483647;pointer-events:none;'
        + 'background:#111;color:#fff;font:12px/1.4 system-ui,sans-serif;padding:6px 10px;border-radius:6px;opacity:.85;max-width:46vw';
      document.documentElement.appendChild(b);
    }
    b.textContent = t;
  }, text).catch(() => {});
}

/** Touch one control and say whether it responded the way its kind should. */
async function exercise(page, c, settle) {
  const el = page.locator(`[data-walk-id="${c.id}"]`);
  const rec = { kind: c.kind, label: c.label, ok: false };
  try {
    if (c.kind === 'tab') {
      await el.click({ timeout: 4000 });
      await page.waitForTimeout(settle);
      rec.ok = (await el.getAttribute('aria-selected')) === 'true';
      if (!rec.ok) rec.why = 'was clicked but did not become selected';
    } else if (c.kind === 'disclosure') {
      await el.click({ timeout: 4000 });
      await page.waitForTimeout(settle);
      const opened = (await el.getAttribute('aria-expanded')) === 'true';
      if (opened) await el.click({ timeout: 4000 }).catch(() => {}); // put it back as it was
      rec.ok = opened;
      if (!rec.ok) rec.why = 'was clicked but did not expand';
    } else if (c.kind === 'filter') {
      await el.fill('a', { timeout: 4000 });
      await page.waitForTimeout(settle);
      await el.fill('', { timeout: 4000 });
      rec.ok = true;
    }
  } catch (e) {
    rec.why = `could not be used: ${String(e).split('\n')[0].slice(0, 120)}`;
  }
  return rec;
}

async function main() {
  const base = arg('--base', 'http://127.0.0.1:4001').replace(/\/$/, '');
  const headed = flag('--headed');
  const slow = Number(arg('--slow', headed ? '350' : '0'));
  const maxControls = Number(arg('--controls', '12'));
  const viewportName = arg('--viewport', 'desktop');
  const viewport = VIEWPORTS[viewportName] ?? VIEWPORTS.desktop;
  const settle = Math.max(300, slow);
  const only = (arg('--only', '') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const contract = loadContract(arg('--contract', DEFAULT_CONTRACT));
  const never = contract.never_open ?? ['/terminal'];
  const out = arg('--out', join(UX_HOME, 'walk', new Date().toISOString().replace(/[:.]/g, '-')));
  mkdirSync(out, { recursive: true });

  const started = Date.now();
  const { chromium } = await playwright();
  const launch = { headless: !headed, slowMo: slow };
  if (process.env.FLEET_UX_CHROMIUM) launch.executablePath = process.env.FLEET_UX_CHROMIUM;
  const browser = await chromium.launch(launch);
  const pages = [];
  let nav = [];
  let apps = [];
  try {
    const context = await browser.newContext({ viewport });
    const page = await context.newPage();
    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded', timeout: 20000 });
    try {
      nav = await navFromApp(page);
    } catch {
      nav = isLoopback(base) && existsSync(join(CONSOLE_SRC, 'nav.ts')) ? navFromSource(readFileSync(join(CONSOLE_SRC, 'nav.ts'), 'utf8')) : [];
    }
    if (flag('--apps')) {
      const r = await page.request.get(`${base}/api/apps`).catch(() => null);
      apps = r && r.ok() ? ((await r.json()).repos ?? []) : [];
    }
    const routes = routesFor(nav, { only, apps, never });

    for (const [n, item] of routes.entries()) {
      const rec = { route: item.to, label: item.label, section: item.section, pageErrors: [], consoleErrors: [], failed: [], controls: [] };
      const onConsole = (m) => { if (m.type() === 'error' && !noise(m.text(), m.location()?.url ?? '', base)) rec.consoleErrors.push(m.text().slice(0, 200)); };
      const onError = (e) => rec.pageErrors.push(String(e).slice(0, 200));
      const onResponse = (r) => { if (ours(r.url(), base) && r.status() >= 400) rec.failed.push({ url: r.url().slice(base.length), status: r.status() }); };
      const onFailed = (r) => { if (!dropRequest(r.url(), r.failure()?.errorText ?? '', base)) rec.failed.push({ url: r.url().slice(base.length), status: 0 }); };
      page.on('console', onConsole); page.on('pageerror', onError); page.on('response', onResponse); page.on('requestfailed', onFailed);
      const t0 = Date.now();
      const where = `walk ${n + 1}/${routes.length} · ${item.section ? `${item.section} › ` : ''}${item.label}`;
      try {
        await page.goto(`${base}${item.to}`, { waitUntil: 'domcontentloaded', timeout: 20000 });
        await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
        rec.loadMs = Date.now() - t0;
        if (headed) await badge(page, where);
        const text = await page.locator('main').first().innerText({ timeout: 3000 }).catch(() => page.locator('body').innerText());
        rec.broken = BROKEN.exec(text)?.[0] ?? null;
        rec.heading = (await page.locator('main h1, main h2, h1').first().textContent({ timeout: 2000 }).catch(() => '') || '').trim().slice(0, 80);
        // Re-read the controls after every action: a tab or a disclosure re-renders
        // the page, and a control React re-mounts has lost its data-walk-id (the
        // first headed run timed out on /work's filter and /voices' cards that way).
        const done = new Set();
        const key = (c) => `${c.kind}|${c.label}`;
        let first = true;
        while (rec.controls.length < maxControls) {
          const candidates = await page.evaluate(collectCandidates);
          if (first) { rec.skipped = candidates.length - policy(candidates, Infinity).length; first = false; }
          const typed = rec.controls.some((c) => c.kind === 'filter'); // one filter per page, as the policy says
          const next = policy(candidates.filter((c) => !done.has(key(c)) && !(typed && c.kind === 'filter')), 1)[0];
          if (!next) break;
          done.add(key(next));
          if (headed) await badge(page, `${where} · ${next.kind} "${next.label}"`);
          rec.controls.push(await exercise(page, next, settle));
        }
        if (flag('--shots') || headed) await page.screenshot({ path: join(out, `${String(n + 1).padStart(3, '0')}${item.to.replace(/\W+/g, '_')}.png`) }).catch(() => {});
      } catch (e) {
        rec.error = String(e).split('\n')[0].slice(0, 200);
      } finally {
        page.off('console', onConsole); page.off('pageerror', onError); page.off('response', onResponse); page.off('requestfailed', onFailed);
      }
      rec.ms = Date.now() - t0;
      Object.assign(rec, pageVerdict(rec));
      pages.push(rec);
      const touched = rec.controls.length ? ` · ${rec.controls.filter((c) => c.ok).length}/${rec.controls.length} controls` : '';
      process.stderr.write(`${rec.ok ? (rec.warn.length ? '!' : '✓') : '✗'} ${item.to}${touched} · ${rec.ms}ms${rec.crit[0] ? ` — ${rec.crit[0]}` : rec.warn[0] ? ` — ${rec.warn[0]}` : ''}\n`);
    }
  } finally {
    await browser.close();
  }

  const counts = { pages: pages.length, ok: pages.filter((p) => p.ok).length, crit: pages.filter((p) => !p.ok).length,
    warn: pages.filter((p) => p.ok && p.warn.length).length, controls: pages.reduce((s, p) => s + p.controls.length, 0),
    controls_ok: pages.reduce((s, p) => s + p.controls.filter((c) => c.ok).length, 0) };
  const report = { schema: SCHEMA_WALK, base, generated: new Date().toISOString(), headed, viewport: { name: viewportName, ...viewport },
    git: gitHead(), out, counts, ms: Date.now() - started, pages };
  writeFileSync(join(out, 'report.json'), `${JSON.stringify(report, null, 2)}\n`);
  const rows = pages.map((p) => `| ${p.ok ? (p.warn.length ? '!' : '✓') : '✗'} | \`${p.route}\` | ${p.loadMs ?? '—'} | ${p.controls.filter((c) => c.ok).length}/${p.controls.length} | ${[...p.crit, ...p.warn].slice(0, 2).join('; ').replace(/\\/g, '\\\\').replace(/\|/g, '\\|') || ''} |`);
  const summary = [`# UX walk — ${base}`, '',
    `${counts.ok}/${counts.pages} pages clean of critical problems, ${counts.warn} with warnings; ${counts.controls_ok}/${counts.controls} controls responded (${Math.round(report.ms / 1000)}s, ${headed ? 'headed' : 'headless'}).`, '',
    '| | page | load ms | controls | problems |', '| --- | --- | --- | --- | --- |', ...rows, ''].join('\n');
  writeFileSync(join(out, 'summary.md'), summary);
  if (!flag('--no-history')) {
    mkdirSync(UX_HOME, { recursive: true });
    appendFileSync(join(UX_HOME, 'walk-history.jsonl'), `${JSON.stringify({ at: report.generated, base, git: report.git, headed,
      routes: only.length ? only : (apps.length ? 'nav+apps' : 'nav'), counts, ms: report.ms, report: join(out, 'report.json'),
      failing: pages.filter((p) => !p.ok).map((p) => p.route) })}\n`);
  }
  if (flag('--json')) process.stdout.write(`${JSON.stringify(report)}\n`);
  else process.stdout.write(`${summary}\nreport: ${join(out, 'report.json')}\n`);
  return counts.crit ? 1 : 0;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  main().then((code) => process.exit(code), (e) => { process.stderr.write(`ux walk: ${e?.stack ?? e}\n`); process.exit(2); });
}
