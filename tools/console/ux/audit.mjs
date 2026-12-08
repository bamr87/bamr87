#!/usr/bin/env node
// The UX audit: walk every page an app's nav declares in a headless browser, read each one as facts
// (collect.mjs), judge them (rules.mjs) against the fleet's UX contract (docs/specs/FRONTEND.contract.yml),
// score each norm and user story, and keep a history so every run says what got better or worse.
// It navigates and never clicks, types or submits, so it changes nothing; the app behind the page
// only answers the GET requests each page makes. It is the first step of a UX session (README.md):
// the work list in one call, instead of one long page outline per page in an agent's context.
//
//   node tools/console/ux/audit.mjs [--base URL] [--only /a,/b] [--viewport desktop|assistant|mobile|all]
//        [--contract FILE] [--source DIR] [--out DIR] [--shots] [--json] [--settle MS] [--no-history]
//
// --base      the page to audit: a dev server (default http://127.0.0.1:5173), a console, or any site.
// --only      these routes instead of every nav page.
// --viewport  one layout, or `all`: each page at the desktop's width, with the docked assistant's 400px taken from
//             it, and at a phone's. The second and third are judged only on what a width can break.
// --shots     a picture of each page in each layout, whole and not just its first screen, and gallery.html to look
//             through them.
// --contract  the contract, .yml (read through python3 + PyYAML) or .json; default docs/specs/FRONTEND.contract.yml.
// --source    a React source tree to run the hot-swap lint over (default: the console's, when the base
//             is a dev server serving it).
// --out       where report.json and summary.md go (default: the user cache, never the repository).
// Exit code: 0 with no critical finding, 1 with one, 2 when the audit itself could not run.
import { spawnSync } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { collectFacts } from './collect.mjs';
import { hmrReport } from './hmr.mjs';
import {
  CHECKS, LAYOUT_MIN_PAGES, SCHEMA, WIDTH_CHECKS, evaluate, gallery, layoutFindings, markdown, options, pageFindings, rank, signature, siteFindings, sourceFindings, tagNorms, tally, trend,
} from './rules.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..', '..');
// Not XDG_CACHE_HOME: a sandbox (Flatpak) rewrites it, and the MCP tools that read this history must find it (mcp_layer/ux_tools.py).
export const UX_HOME = process.env.FLEET_UX_HOME || join(process.env.HOME || homedir(), '.cache', 'fleet-ux');
/** `panel` is the width a docked side panel takes from the page (Mantine's AppShell aside: the console's assistant). */
export const VIEWPORTS = { desktop: { width: 1335, height: 954 }, assistant: { width: 1335, height: 954, panel: 400 }, mobile: { width: 390, height: 844 } };
/** The layouts a `--viewport` value stands for, the first of them judged in full. */
export const layoutsFor = (name) => (name === 'all' ? Object.keys(VIEWPORTS) : [VIEWPORTS[name] ? name : 'desktop']);
export const DEFAULT_CONTRACT = join(REPO, 'docs', 'specs', 'FRONTEND.contract.yml');
const CONSOLE_SRC = join(REPO, 'tools', 'console', 'web', 'src');

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i > -1 && process.argv[i + 1] && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : fallback;
}
const flag = (name) => process.argv.includes(name);

/** playwright-core from this checkout if it has one, else from the harness's own install (`dash ux setup`). */
export async function playwright() {
  try {
    return await import('playwright-core');
  } catch {
    return createRequire(join(UX_HOME, 'package.json'))('playwright-core');
  }
}

/** The contract as an object: JSON as is, YAML through python3 + PyYAML (the hub's own toolchain). {} when it cannot be read. */
export function loadContract(path) {
  if (!path) return {};
  if (!existsSync(path)) {
    process.stderr.write(`ux audit: no contract at ${path}; judging with the default limits and no norms\n`);
    return {};
  }
  if (path.endsWith('.json')) return JSON.parse(readFileSync(path, 'utf8'));
  const py = spawnSync(process.env.PYTHON || 'python3', ['-c', 'import json,sys,yaml; json.dump(yaml.safe_load(open(sys.argv[1])), sys.stdout)', path], { encoding: 'utf8' });
  if (py.status !== 0) {
    process.stderr.write(`ux audit: could not read ${path} (${(py.stderr || '').trim().split('\n').pop()}); judging with the default limits and no norms\n`);
    return {};
  }
  return JSON.parse(py.stdout);
}

/** The nav as the running app declares it: a Vite dev server serves src/nav.ts as a module. */
export async function navFromApp(page) {
  return page.evaluate(async () => {
    const m = await import('/src/nav.ts');
    return m.NAV.map((s) => ({ label: s.label, items: s.items.map((i) => ({ label: i.label, to: i.to })) }));
  });
}

/** The nav read from the console's source when the base is a built page (no /src to import). */
export function navFromSource(source) {
  const sections = [];
  const helpers = { 'to.home()': '/', 'to.switches()': '/switches', 'to.desktop()': '/desktop' };
  // A section is `label: '…', items: [` on one line or several (`Overview` is written on one line).
  const heads = [...source.matchAll(/\{\s*label:\s*'([^']+)',\s*items:\s*\[/g)];
  heads.forEach((h, i) => {
    const block = source.slice(h.index + h[0].length, i + 1 < heads.length ? heads[i + 1].index : undefined);
    const items = [...block.matchAll(/\{\s*label:\s*'([^']+)',\s*to:\s*('([^']+)'|to\.\w+\(\))/g)]
      .map((m) => ({ label: m[1], to: m[3] ?? helpers[m[2]] ?? '' })).filter((x) => x.to);
    if (items.length) sections.push({ label: h[1], items });
  });
  return sections;
}

/** Any other site's nav: the same-origin links of its header and nav landmarks, in order. */
async function navFromLinks(page, base) {
  const items = await page.evaluate((origin) => {
    const seen = new Set();
    return [...document.querySelectorAll('nav a[href], header a[href], [role=navigation] a[href]')]
      .map((a) => ({ label: (a.getAttribute('aria-label') || a.textContent || '').replace(/\s+/g, ' ').trim(), href: a.href }))
      .filter((a) => a.href.startsWith(origin) && a.label)
      .map((a) => ({ label: a.label, to: new URL(a.href).pathname }))
      .filter((a) => (seen.has(a.to) ? false : seen.add(a.to)));
  }, new URL(base).origin);
  return items.length ? [{ label: 'Site', items }] : [];
}

/**
 * Whether a base is a plain-http server on this machine, judged on the parsed host: a prefix test took
 * `http://127.0.0.1.evil.test` and `http://localhost@evil.test` for local (the AI review of #1069).
 */
export function isLoopback(base) {
  try {
    const u = new URL(base);
    return u.protocol === 'http:' && !u.username && !u.password && ['127.0.0.1', 'localhost', '[::1]'].includes(u.hostname);
  } catch {
    return false;
  }
}

/** A request of the app under audit, not of the dev server's own machinery (/@vite, /src, /node_modules). */
export function ours(url, base) {
  if (!url.startsWith(base)) return false;
  return !/^\/(@|src\/|node_modules\/)/.test(url.slice(base.length));
}

/** A failed request that is not the page's failure: the dev server's own, another origin's, or one the walker
 * cancelled itself by moving on (ERR_ABORTED: a stream, a slow read). The first run reported four of these as critical. */
export function dropRequest(url, errorText, base) {
  return !ours(url, base) || /ERR_ABORTED/.test(errorText);
}

/**
 * Console errors that are the environment's, not the page's: the dev server's client inside a sandboxed
 * frame (origin null), and whatever another origin logs — a resource the page probes on purpose (the Apps
 * page asks each fleet app's local port whether it is up) or a framed tool's own policy (Kibana's CSP).
 */
export function noise(text, location, base) {
  if (/@vite\/client|@react-refresh|\/src\/main\.tsx/.test(text)) return true;
  // A load that failed where the dev server keeps its own machinery (/@vite/client, /src/main.tsx, /@react-refresh,
  // which Vite injects into the Health page's sandboxed diagram frame) is the dev server's, never the page's.
  if (/^Failed to load resource/.test(text) && location.startsWith(base) && !ours(location, base)) return true;
  // Anything another origin logs — a probe's refused connection, a framed third-party page's own CSP — is not this page's.
  if (location && /^https?:/.test(location) && !location.startsWith(base)) return true;
  return false;
}

function gitHead() {
  const g = spawnSync('git', ['-C', REPO, 'rev-parse', '--short', 'HEAD'], { encoding: 'utf8' });
  return g.status === 0 ? g.stdout.trim() : null;
}

/**
 * Give the page one layout. The assistant's is the space it takes, set as the variable the shell itself sets when
 * the dock opens: the audit never clicks, and opening the dock would share the page with a session.
 */
async function applyLayout(page, name) {
  const { panel, ...size } = VIEWPORTS[name];
  await page.setViewportSize(size);
  await page.evaluate((w) => {
    document.getElementById('ux-panel')?.remove();
    if (!w) return;
    const style = document.createElement('style');
    style.id = 'ux-panel';
    style.textContent = `:root, .mantine-AppShell-root { --app-shell-aside-offset: ${w}px !important; }`;
    document.head.append(style);
  }, panel ?? 0);
}

/** The last history entry with the same key (base, viewport, routes), or null. */
export function previousRun(historyText, key) {
  const lines = historyText.split('\n').filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    try {
      const e = JSON.parse(lines[i]);
      if (e.key === key) return e;
    } catch { /* a torn line from an interrupted write is skipped, not fatal */ }
  }
  return null;
}

async function main() {
  const base = arg('--base', 'http://127.0.0.1:5173').replace(/\/$/, '');
  const viewportName = arg('--viewport', 'desktop');
  const layouts = layoutsFor(viewportName);
  const { panel: _, ...viewport } = VIEWPORTS[layouts[0]];
  const settle = Number(arg('--settle', '500'));
  const only = (arg('--only', '') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const contractPath = arg('--contract', DEFAULT_CONTRACT);
  const contract = loadContract(contractPath);
  const opts = options(contract);
  const never = contract.never_open ?? ['/terminal'];
  const out = arg('--out', join(UX_HOME, 'audit', new Date().toISOString().replace(/[:.]/g, '-')));
  mkdirSync(out, { recursive: true });

  const started = Date.now();
  const { chromium } = await playwright();
  const browser = await chromium.launch(process.env.FLEET_UX_CHROMIUM ? { executablePath: process.env.FLEET_UX_CHROMIUM } : {});
  const pages = [];
  let nav = [];
  let navFrom = 'app';
  try {
    const context = await browser.newContext({ viewport });
    const page = await context.newPage();
    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    try {
      nav = await navFromApp(page);
    } catch {
      const local = isLoopback(base) && existsSync(join(CONSOLE_SRC, 'nav.ts'));
      nav = local ? navFromSource(readFileSync(join(CONSOLE_SRC, 'nav.ts'), 'utf8')) : [];
      navFrom = local ? 'source' : 'links';
      if (!nav.length) {
        await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
        nav = await navFromLinks(page, base);
      }
    }
    const items = nav.flatMap((s) => s.items.map((i) => ({ ...i, section: s.label })));
    const targets = (only.length ? only.map((to) => items.find((i) => i.to === to) ?? { label: '', to, section: '' }) : items)
      .filter((i) => !never.includes(i.to));

    // Leave the visit that read the nav: what its page still logs must not count against the first one judged.
    await page.goto('about:blank');
    for (const item of targets) {
      const run = { consoleErrors: [], failed: [] };
      const onConsole = (m) => { if (m.type() === 'error' && !noise(m.text(), m.location()?.url ?? '', base)) run.consoleErrors.push(m.text().slice(0, 200)); };
      const onError = (e) => run.consoleErrors.push(String(e).slice(0, 200));
      const onResponse = (r) => { if (ours(r.url(), base) && r.status() >= 400) run.failed.push({ url: r.url().slice(base.length), status: r.status() }); };
      const onFailed = (r) => { if (!dropRequest(r.url(), r.failure()?.errorText ?? '', base)) run.failed.push({ url: r.url().slice(base.length), status: 0 }); };
      page.on('console', onConsole); page.on('pageerror', onError); page.on('response', onResponse); page.on('requestfailed', onFailed);
      const t0 = Date.now();
      try {
        await page.goto(`${base}${item.to}`, { waitUntil: 'domcontentloaded', timeout: 20000 });
        await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
        await page.waitForTimeout(settle);
        run.ms = Date.now() - t0;
        const rec = { route: item.to, label: item.label, section: item.section, ms: run.ms, findings: [], shots: {} };
        for (const name of layouts) {
          if (name !== 'desktop') {
            await applyLayout(page, name);
            await page.waitForTimeout(250);
          }
          const facts = await page.evaluate(collectFacts);
          if (name === layouts[0]) {
            rec.facts = facts;
            rec.findings.push(...pageFindings(facts, item, run, opts));
          } else {
            rec.findings.push(...pageFindings(facts, item, {}, opts).filter((f) => WIDTH_CHECKS.includes(f.id) && !rec.findings.some((g) => g.id === f.id))
              .map((f) => ({ ...f, title: `${f.title} (${name})`, layout: name })));
          }
          if (flag('--shots')) {
            rec.shots[name] = `${item.to.replace(/\W+/g, '_')}-${name}.png`;
            await page.screenshot({ path: join(out, rec.shots[name]), fullPage: true });
          }
        }
        pages.push(rec);
        if (layouts.length > 1) await applyLayout(page, layouts[0]);
      } catch (e) {
        pages.push({ route: item.to, label: item.label, section: item.section, ms: Date.now() - t0, error: String(e).slice(0, 300),
          findings: [{ id: 'unreachable', category: 'navigation', severity: 'crit', page: item.to, title: 'The page did not load', detail: String(e).slice(0, 300) }] });
      } finally {
        page.off('console', onConsole); page.off('pageerror', onError); page.off('response', onResponse); page.off('requestfailed', onFailed);
      }
    }
  } finally {
    await browser.close();
  }

  // The hot-swap lint runs where the source is known: the console's own when its dev server is the base.
  const source = arg('--source', navFrom === 'app' && existsSync(CONSOLE_SRC) ? CONSOLE_SRC : '');
  const hmr = source ? hmrReport(source) : null;
  const ran = new Set([...(pages.length ? CHECKS.page : []), ...(nav.length ? CHECKS.site : []),
    ...(pages.filter((p) => p.facts).length >= LAYOUT_MIN_PAGES ? CHECKS.layout : []), ...(hmr ? CHECKS.source : [])]);
  const findings = rank(tagNorms([...siteFindings(nav, opts), ...layoutFindings(pages, opts), ...pages.flatMap((p) => p.findings), ...sourceFindings(hmr ?? [])], contract));
  const evaluation = contract.norms ? evaluate(contract, findings, ran) : null;

  const key = `${base}|${viewportName}|${only.join(',') || 'nav'}`;
  const historyPath = join(UX_HOME, 'history.jsonl');
  const previous = existsSync(historyPath) ? previousRun(readFileSync(historyPath, 'utf8'), key) : null;
  const report = {
    schema: SCHEMA, base, generated: new Date().toISOString(), viewport: { name: viewportName, ...viewport }, layouts, out, git: gitHead(),
    contract: contract.schema ? { schema: contract.schema, path: contractPath } : null,
    nav_from: navFrom, nav, pages, findings, counts: tally(findings), evaluation, trend: trend(previous, findings), ms: Date.now() - started,
  };
  writeFileSync(join(out, 'report.json'), `${JSON.stringify(report, null, 2)}\n`);
  writeFileSync(join(out, 'summary.md'), markdown(report));
  if (flag('--shots')) writeFileSync(join(out, 'gallery.html'), gallery(report));
  if (!flag('--no-history')) {
    const entry = {
      at: report.generated, key, base, viewport: viewportName, routes: only.length ? only : 'nav', pages: pages.length, git: report.git,
      counts: report.counts, ms: report.ms, report: join(out, 'report.json'), signatures: findings.map(signature),
      norms: Object.fromEntries((evaluation?.norms ?? []).map((n) => [n.id, n.verdict])),
      stories: Object.fromEntries((evaluation?.stories ?? []).map((s) => [s.id, s.verdict])),
    };
    mkdirSync(UX_HOME, { recursive: true });
    appendFileSync(historyPath, `${JSON.stringify(entry)}\n`);
  }
  if (flag('--json')) process.stdout.write(`${JSON.stringify(report)}\n`);
  else process.stdout.write(`${markdown(report)}\nreport: ${join(out, 'report.json')}\n${flag('--shots') ? `gallery: ${join(out, 'gallery.html')}\n` : ''}`);
  return report.counts.crit ? 1 : 0;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  main().then((code) => process.exit(code), (e) => { process.stderr.write(`ux audit: ${e?.stack ?? e}\n`); process.exit(2); });
}
