#!/usr/bin/env node
// =============================================================================
// verify/runner.mjs — execute USER SCENARIOS into EVIDENCE with Playwright
// =============================================================================
// kit: verify v__KIT_VERSION__ (seeded from bamr87/bamr87 templates/verify/)
//
// Reads verify/verify.yml (where the app runs) and verify/scenarios/*.yml (what
// a user does), drives a real Chromium through each scenario at each viewport,
// and writes an evidence bundle per scenario:
//
//   <evidence_dir>/<scenario id>/<viewport>-<name>.png   screenshots
//   <evidence_dir>/<scenario id>/report.json             every step, timings,
//                                                        console errors, evals
//   <evidence_dir>/<scenario id>/README.md               scaffold (only if absent)
//   <evidence_dir>/report.json                           the aggregate
//
// The same YAML is what the verification agent reads as its acceptance script,
// so a scenario is both a regression test and an explanation of the feature —
// and, with --demo, the script of a narrated video of the feature (demo/).
//
// Dependencies (dev): @playwright/test, yaml — `npm i -D @playwright/test yaml`
// then `npx playwright install --with-deps chromium`. --demo also wants ffmpeg
// (with libx264) to finish the video; nothing else.
//
// Usage:
//   node verify/runner.mjs [--base URL] [--config verify/verify.yml]
//                          [--scenarios DIR] [--out DIR] [--only <id>[,<id>]]
//                          [--feature <FEATURE-ID>] [--headed] [--no-fail]
//                          [--stamp --by agent|human|ci --run <url>] [--list]
//                          [--start [--keep-sandbox]] [--demo [--demo-out DIR]]
//
//   --stamp   after a run, write `verified: {date, by, run}` into
//             features/features.yml for every feature whose scenarios ALL
//             passed (comments preserved). This is how "verified" reaches the
//             fleet features index without anyone hand-editing YAML.
//   --list    print scenario ids, titles, and feature ids (JSON) and exit.
//   --out     where bundles are written (default verify.yml evidence_dir, else
//             test/evidence). report.json paths are always repo-relative: a
//             bundle written outside the checkout records
//             <evidence_dir>/<scenario>/<file>, where it lands once copied in.
//   --start   start the app itself in a SANDBOX (verify.yml `sandbox:`): a free
//             port, a fresh temp dir, an environment with every token, secret
//             and key removed, and a browser that reaches nothing but the app.
//   --demo    play the scenarios (verify.yml `demo:` order) as one narrated,
//             recorded walkthrough and render it to video (demo/director.mjs).
//             Every step still runs and is checked; the exit code says so.
//
// Exit code: 1 when any scenario failed (0 with --no-fail). Never throws on a
// single bad step — every step is recorded as ok/failed with its error so a
// bundle is always written; a report that says "step 3 failed: locator not
// visible" is the useful result, a crashed runner is not.
// =============================================================================
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import net from 'node:net';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';
import YAML from 'yaml';

// --------------------------------------------------------------------------- args
const argv = process.argv.slice(2);
const flag = (name, dflt) => {
  const i = argv.indexOf(name);
  if (i < 0) return dflt;
  const v = argv[i + 1];
  return v === undefined || v.startsWith('--') ? true : v;
};
const has = (name) => argv.includes(name);

const CONFIG_PATH = flag('--config', 'verify/verify.yml');
const cfg = fs.existsSync(CONFIG_PATH) ? YAML.parse(fs.readFileSync(CONFIG_PATH, 'utf8')) || {} : {};
const app = cfg.app || {};
const sandbox = cfg.sandbox || {};
let BASE = String(flag('--base', process.env.BASE_URL || app.url || 'http://127.0.0.1:4000')).replace(/\/$/, '');
const SCEN_DIR = flag('--scenarios', cfg.scenarios || 'verify/scenarios');
const OUT_DIR = flag('--out', cfg.evidence_dir || 'test/evidence');
const FEATURES_PATH = cfg.features || 'features/features.yml';
// report.json records every screenshot path repo-relative, never relative to
// wherever --out pointed. A bundle written outside the checkout (a session
// scratchpad, /tmp) is recorded where it belongs once copied in:
// <evidence_dir>/<scenario>/<file>. A path.relative() of an outside file would
// otherwise commit "../../private/tmp/..." into test/evidence (bamr87/bamr87#979).
const EVIDENCE_DIR = String(cfg.evidence_dir || 'test/evidence').replace(/^\.\//, '').replace(/\/$/, '');
const repoPath = (file) => {
  const rel = path.relative(process.cwd(), path.resolve(file));
  if (rel && rel !== '..' && !rel.startsWith(`..${path.sep}`) && !path.isAbsolute(rel)) return rel.split(path.sep).join('/');
  return [EVIDENCE_DIR, path.basename(path.dirname(file)), path.basename(file)].join('/');
};
const ONLY = flag('--only', '') ? String(flag('--only', '')).split(',').map((s) => s.trim()).filter(Boolean) : [];
const FEATURE = flag('--feature', '');
const HEADED = has('--headed');
const NO_FAIL = has('--no-fail');
const STAMP = has('--stamp');
const START = has('--start');
const DEMO = has('--demo');
const BY = flag('--by', process.env.GITHUB_ACTIONS ? 'ci' : 'human');
const RUN_URL = flag('--run', process.env.GITHUB_SERVER_URL && process.env.GITHUB_RUN_ID
  ? `${process.env.GITHUB_SERVER_URL}/${process.env.GITHUB_REPOSITORY}/actions/runs/${process.env.GITHUB_RUN_ID}` : '');
const VIEWPORTS = Object.assign(
  { desktop: { width: 1280, height: 800 }, tablet: { width: 768, height: 1024 }, mobile: { width: 390, height: 844 } },
  cfg.viewports || {},
);

// --------------------------------------------------------------------------- scenarios
function loadScenarios() {
  if (!fs.existsSync(SCEN_DIR)) return [];
  return fs.readdirSync(SCEN_DIR)
    .filter((f) => /\.ya?ml$/.test(f))
    .sort()
    .map((f) => {
      const p = path.join(SCEN_DIR, f);
      let s;
      try { s = YAML.parse(fs.readFileSync(p, 'utf8')) || {}; } catch (e) { s = { id: f.replace(/\.ya?ml$/, ''), parse_error: String(e) }; }
      s.id = s.id || f.replace(/\.ya?ml$/, '');
      s.path = p;
      s.features = [].concat(s.feature || s.features || []).map(String);
      return s;
    })
    .filter((s) => (ONLY.length ? ONLY.includes(s.id) : true))
    .filter((s) => (FEATURE ? s.features.includes(String(FEATURE)) : true));
}

const scenarios = loadScenarios();
if (has('--list')) {
  console.log(JSON.stringify(scenarios.map((s) => ({ id: s.id, title: s.title || '', features: s.features, path: s.path })), null, 2));
  process.exit(0);
}
if (!scenarios.length) {
  console.log(`no scenarios in ${SCEN_DIR}${ONLY.length ? ` matching ${ONLY.join(',')}` : ''}`);
  process.exit(0);
}

// --------------------------------------------------------------------------- helpers
const now = () => new Date().toISOString();
const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const asViewport = (v) => (typeof v === 'string' ? { name: v, ...(VIEWPORTS[v] || VIEWPORTS.desktop) } : { name: v.name || `${v.width}x${v.height}`, ...v });
const firstLoc = (ui, sel) => ui.locator(String(sel)).first();
const selectorOf = (arg) => (arg && typeof arg === 'object' ? arg.selector : arg);
const dig = (obj, dotted) => String(dotted || '').split('.').filter(Boolean)
  .reduce((v, k) => (v == null ? undefined : k === 'length' && (Array.isArray(v) || typeof v === 'string') ? v.length : v[k]), obj);

async function waitReady(url, timeoutS) {
  const deadline = Date.now() + timeoutS * 1000;
  let last = '';
  while (Date.now() < deadline) {
    try {
      const r = await fetch(url, { redirect: 'follow' });
      if (r.status < 500) return true;
      last = `HTTP ${r.status}`;
    } catch (e) { last = e.code || e.message; }
    await new Promise((r) => setTimeout(r, 1000));
  }
  console.error(`app not ready at ${url} after ${timeoutS}s (${last})`);
  return false;
}

// ---- templating: a scenario can quote what the app itself says, so narration
// and checks never drift from the data. {{api:/path|dotted.field}} reads the
// app's JSON (cached per run); {{base}} is the app's URL. A value that cannot be
// read renders "?" and is recorded as a warning on the step.
const apiCache = new Map();
async function apiGet(p) {
  if (!apiCache.has(p)) apiCache.set(p, fetch(BASE + p).then(async (r) => ({ status: r.status, body: await r.json().catch(() => null) })).catch((e) => ({ status: 0, error: String(e.message || e) })));
  return apiCache.get(p);
}
const fmt = (v) => (typeof v === 'number' && Number.isInteger(v) ? v.toLocaleString('en-US') : v);
async function resolveText(s, warn) {
  if (typeof s !== 'string' || !s.includes('{{')) return s;
  let out = s.replace(/\{\{\s*base\s*\}\}/g, BASE);
  for (const m of [...out.matchAll(/\{\{\s*api:([^|}]+)\|([^}]+?)\s*\}\}/g)]) {
    const r = await apiGet(m[1].trim());
    const v = dig(r.body, m[2].trim());
    if (v === undefined) warn(`${m[0]}: no value (HTTP ${r.status || r.error})`);
    out = out.replace(m[0], v === undefined ? '?' : String(fmt(v)));
  }
  return out;
}
async function resolve(value, warn = () => {}) {
  if (typeof value === 'string') return resolveText(value, warn);
  if (Array.isArray(value)) return Promise.all(value.map((v) => resolve(v, warn)));
  if (value && typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = await resolve(v, warn);
    return out;
  }
  return value;
}

// ---- actors: the same steps run fast and headless (test) or acted on camera (demo)
const DEMO_ONLY = new Set(['caption', 'say', 'tool', 'prompt', 'ring', 'hold', 'card', 'chapter', 'done']);
function testActor(page) {
  return {
    ui: page,
    async goto(url) { const resp = await page.goto(url, { waitUntil: 'load' }); await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {}); return resp ? resp.status() : null; },
    click: (arg) => firstLoc(page, selectorOf(arg)).click({ timeout: Number(arg?.timeout_ms || 10000) }),
    fill: (sel, v) => firstLoc(page, sel).fill(String(v ?? ''), { timeout: 10000 }),
    press: (key) => page.keyboard.press(key),
    type: (text, delay) => page.keyboard.type(text, { delay: Number(delay || 0) }),
    select: (sel, v) => firstLoc(page, sel).selectOption(String(v), { timeout: 10000 }),
    hover: (arg) => firstLoc(page, selectorOf(arg)).hover({ timeout: 10000 }),
    async scroll(arg) {
      if (arg && arg.to) { await firstLoc(page, arg.to).scrollIntoViewIfNeeded({ timeout: 10000 }); return; }
      await page.evaluate(([y, by]) => { const el = document.scrollingElement || document.documentElement; el.scrollTo({ top: by == null ? Number(y || 0) : el.scrollTop + Number(by), behavior: 'instant' }); }, [arg?.y, arg?.by]);
    },
    screenshot: (file, full) => page.screenshot({ path: file, fullPage: !!full }),
    sleep: (ms) => page.waitForTimeout(ms),
    demo: async () => {},
  };
}

// One step → { step, ok, ms, error? , value? }
async function runStep(actor, step, ctx) {
  const [kind] = Object.keys(step);
  const t0 = Date.now();
  const rec = { step: kind, arg: step[kind], ok: true };
  const warn = (w) => (rec.warnings = rec.warnings || []).push(w);
  try {
    const arg = await resolve(step[kind], warn);
    const ui = actor.ui;
    if (DEMO_ONLY.has(kind)) {
      rec.demo_only = true;
      await actor.demo(kind, arg, ctx);
    } else switch (kind) {
      case 'goto': {
        const target = /^https?:/.test(arg) ? arg : BASE + (String(arg).startsWith('/') ? arg : `/${arg}`);
        ctx.lastStatus = await actor.goto(target);
        break;
      }
      case 'click': {
        // optional: true — click when present (a collapsed section header, a dismissible notice), else skip
        if (arg && typeof arg === 'object' && arg.optional) {
          const loc = firstLoc(ui, arg.selector);
          if (!(await loc.isVisible().catch(() => false))) { rec.skipped_optional = true; break; }
        }
        await actor.click(arg);
        break;
      }
      case 'fill': await actor.fill(arg.selector, arg.value); break;
      case 'press': await actor.press(String(arg)); break;
      case 'type': await actor.type(String(typeof arg === 'object' ? arg.text : arg), typeof arg === 'object' ? arg.delay_ms : undefined); break;
      case 'select': await actor.select(arg.selector, arg.value); break;
      case 'hover': await actor.hover(arg); break;
      case 'scroll': await actor.scroll(arg); break;
      case 'wait': {
        if (arg.ms) await actor.sleep(Number(arg.ms));
        else if (arg.selector) await firstLoc(ui, arg.selector).waitFor({ state: 'visible', timeout: Number(arg.timeout_ms || 15000) });
        else if (arg.url) await ui.waitForURL((u) => u.href.includes(String(arg.url)), { timeout: Number(arg.timeout_ms || 15000) });
        break;
      }
      case 'expect': {
        if ('visible' in arg) await firstLoc(ui, arg.visible).waitFor({ state: 'visible', timeout: 10000 });
        if ('hidden' in arg) await firstLoc(ui, arg.hidden).waitFor({ state: 'hidden', timeout: 10000 });
        if ('text' in arg) {
          const deadline = Date.now() + Number(arg.timeout_ms || 0);
          let body = '';
          do { body = await ui.evaluate(() => document.body?.innerText || ''); if (body.includes(String(arg.text))) break; await new Promise((r) => setTimeout(r, 250)); } while (Date.now() < deadline);
          if (!body.includes(String(arg.text))) throw new Error(`page text does not contain ${JSON.stringify(arg.text)}`);
        }
        if ('title' in arg) {
          const t = await ui.title();
          if (!t.includes(String(arg.title))) throw new Error(`title ${JSON.stringify(t)} does not contain ${JSON.stringify(arg.title)}`);
        }
        if ('url' in arg && !ui.url().includes(String(arg.url))) throw new Error(`url ${ui.url()} does not contain ${JSON.stringify(arg.url)}`);
        if ('count' in arg) {
          const n = await ui.locator(String(arg.count.selector)).count();
          if (arg.count.min !== undefined && n < arg.count.min) throw new Error(`${arg.count.selector}: ${n} < min ${arg.count.min}`);
          if (arg.count.max !== undefined && n > arg.count.max) throw new Error(`${arg.count.selector}: ${n} > max ${arg.count.max}`);
          rec.value = n;
        }
        if (arg.no_console_errors && ctx.consoleErrors.length) throw new Error(`console errors: ${ctx.consoleErrors.slice(0, 3).join(' | ')}`);
        if (arg.no_horizontal_scroll) {
          const m = await ui.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
          rec.value = m;
          if (m.sw > m.cw + 1) throw new Error(`horizontal overflow: scrollWidth ${m.sw} > clientWidth ${m.cw}`);
        }
        if ('status' in arg && ctx.lastStatus !== Number(arg.status)) throw new Error(`status ${ctx.lastStatus} != ${arg.status}`);
        if ('api' in arg) {
          // { api: { get: /path, status: 200, has: dotted.field, min: n } } — the app's own data behind the page
          const a = arg.api; const r = await apiGet(String(a.get));
          rec.value = { status: r.status, value: a.has ? dig(r.body, a.has) : undefined };
          if (r.status !== Number(a.status ?? 200)) throw new Error(`GET ${a.get}: HTTP ${r.status || r.error} != ${a.status ?? 200}`);
          if (a.has && rec.value.value === undefined) throw new Error(`GET ${a.get}: no ${a.has}`);
          if (a.min !== undefined && !(Number(rec.value.value) >= Number(a.min))) throw new Error(`GET ${a.get}: ${a.has} = ${rec.value.value} < ${a.min}`);
        }
        break;
      }
      case 'screenshot': {
        const name = typeof arg === 'object' ? arg.name : arg;
        const file = path.join(ctx.outDir, `${ctx.viewport.name}-${slug(name)}.png`);
        await actor.screenshot(file, step.full_page || arg?.full_page);
        rec.file = repoPath(file);
        ctx.screenshots.push(rec.file);
        break;
      }
      case 'eval': {
        const value = await ui.evaluate(String(arg.script || arg));
        rec.value = value;
        if (arg.name) ctx.evals[arg.name] = value;
        break;
      }
      default: throw new Error(`unknown step kind ${JSON.stringify(kind)}`);
    }
  } catch (e) {
    rec.ok = false;
    rec.error = String(e.message || e).split('\n')[0].slice(0, 300);
  }
  rec.ms = Date.now() - t0;
  return rec;
}

// --------------------------------------------------------------------------- sandbox
// The browser side: with `sandbox.network: local` it reaches the app's own
// origin and loopback only (plus `allow_hosts`). Every other request is
// refused and counted per host in the report; an image gets a neutral
// placeholder so a page does not show broken-image icons.
const PLACEHOLDER = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#2a2f3a"/></svg>';
const isLocalHost = (h) => h === 'localhost' || h === '::1' || h === '[::1]' || /^127\./.test(h);
async function applyNetworkPolicy(context, blocked, extraHosts = []) {
  if (sandbox.network !== 'local') return;
  const allow = new Set([new URL(BASE).host, ...[].concat(sandbox.allow_hosts || []), ...extraHosts].map(String));
  await context.route('**/*', (route) => {
    let u;
    try { u = new URL(route.request().url()); } catch { return route.fallback(); }
    if (!/^https?:$/.test(u.protocol) || isLocalHost(u.hostname) || allow.has(u.host) || allow.has(u.hostname)) return route.fallback();
    blocked[u.host] = (blocked[u.host] || 0) + 1;
    if (route.request().resourceType() === 'image') return route.fulfill({ status: 200, contentType: 'image/svg+xml', body: PLACEHOLDER });
    return route.abort('blockedbyclient');
  });
}

// The process side: --start runs the app with a scrubbed environment in a
// fresh temp dir on a free port, and stops it (and its children) on exit.
const SECRET_NAME = /TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|CREDENTIAL|_KEY$/i;
function freePort() {
  return new Promise((res, rej) => { const s = net.createServer(); s.unref(); s.on('error', rej); s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => res(port)); }); });
}
function staticServer(dir, port) {
  const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.xml': 'application/xml', '.txt': 'text/plain' };
  const root = path.resolve(dir);
  const srv = http.createServer((req, res) => {
    let p = path.join(root, decodeURIComponent(new URL(req.url, 'http://x').pathname));
    if (!p.startsWith(root)) { res.writeHead(403).end(); return; }
    if (fs.existsSync(p) && fs.statSync(p).isDirectory()) p = path.join(p, 'index.html');
    if (!fs.existsSync(p) && fs.existsSync(`${p}.html`)) p = `${p}.html`;
    if (!fs.existsSync(p)) { const nf = path.join(root, '404.html'); res.writeHead(404, { 'content-type': types['.html'] }).end(fs.existsSync(nf) ? fs.readFileSync(nf) : 'not found'); return; }
    res.writeHead(200, { 'content-type': types[path.extname(p)] || 'application/octet-stream' }).end(fs.readFileSync(p));
  });
  srv.listen(port, '127.0.0.1');
  return srv;
}
async function startSandbox() {
  const port = await freePort();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'verify-sandbox-'));
  const vars = { PORT: String(port), SANDBOX: dir, ROOT: process.cwd() };
  const sub = (s) => String(s ?? '').replace(/\$\{(PORT|SANDBOX|ROOT)\}/g, (_, k) => vars[k]);
  const unset = new Set([].concat(sandbox.env_unset || []));
  const keep = new Set([].concat(sandbox.env_keep || []));
  const env = {};
  for (const [k, v] of Object.entries(process.env)) if (keep.has(k) || (!unset.has(k) && !SECRET_NAME.test(k))) env[k] = v;
  // path_deny: hide these executables (an AI CLI, a cloud CLI) from the app. A PATH entry that holds one is
  // replaced by a shadow dir in the sandbox that links everything else it holds, so the app keeps its
  // toolchain (node and python often share /opt/homebrew/bin with the denied CLI) and cannot find the rest.
  const deny = new Set([].concat(sandbox.path_deny || []));
  if (deny.size) {
    env.PATH = String(env.PATH || '').split(path.delimiter).map((d, i) => {
      if (![...deny].some((exe) => fs.existsSync(path.join(d, exe)))) return d;
      const shadow = path.join(dir, 'path', String(i));
      fs.mkdirSync(shadow, { recursive: true });
      for (const f of fs.readdirSync(d)) if (!deny.has(f)) { try { fs.symlinkSync(path.join(d, f), path.join(shadow, f)); } catch { /* unreadable entry */ } }
      return shadow;
    }).join(path.delimiter);
  }
  for (const [k, v] of Object.entries(sandbox.env || {})) {
    env[k] = sub(v);
    if (String(v).startsWith('${SANDBOX}')) fs.mkdirSync(path.extname(env[k]) ? path.dirname(env[k]) : env[k], { recursive: true });
  }
  Object.assign(env, { VERIFY_SANDBOX: dir, PORT: String(port) });
  BASE = sub(app.url || `http://127.0.0.1:${port}`).replace(/\/$/, '');
  const log = path.join(dir, 'app.log');
  const sh = (cmd, label) => {
    console.log(`sandbox ${label}: ${cmd}`);
    const r = spawnSync(cmd, { shell: true, env, stdio: 'inherit', cwd: process.cwd() });
    if (r.status !== 0) throw new Error(`sandbox ${label} failed (exit ${r.status})`);
  };
  if (sandbox.setup) sh(sub(sandbox.setup), 'setup');
  if (app.build) sh(sub(app.build), 'build');
  let child = null; let srv = null;
  if (app.start) {
    const fd = fs.openSync(log, 'a');
    child = spawn(sub(app.start), { shell: true, env, cwd: process.cwd(), detached: true, stdio: ['ignore', fd, fd] });
  } else if (app.static_dir) {
    srv = staticServer(app.static_dir, port);
  }
  const stop = () => {
    if (child && child.pid) { try { process.kill(-child.pid, 'SIGTERM'); } catch { /* already gone */ } }
    if (srv) srv.close();
    if (!has('--keep-sandbox')) fs.rmSync(dir, { recursive: true, force: true });
  };
  process.on('exit', stop);
  for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => process.exit(130));
  console.log(`sandbox: ${BASE} · state ${dir}${child ? ` · log ${log}` : ''} · network ${sandbox.network || 'open'}`);
  return { dir, port, log, network: sandbox.network || 'open' };
}

// --------------------------------------------------------------------------- redaction
// verify.yml `redact:` (regexes): text that matches is blurred in every screenshot, test and demo alike
// (spend figures, personal data), so a committed evidence bundle never shows it.
const REDACT = [].concat(cfg.redact || []);
const redactScript = (patterns) => `(() => {
  const red = ${JSON.stringify(patterns)}.map((r) => new RegExp(r));
  const css = '[data-verify-redact]{filter:blur(6px)!important}';
  const addCss = () => { const s = document.createElement('style'); s.textContent = css; (document.head || document.documentElement).appendChild(s); };
  if (document.head) addCss(); else document.addEventListener('DOMContentLoaded', addCss);
  const scan = (root) => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let n;
    while ((n = w.nextNode())) if (red.some((r) => r.test(n.textContent)) && n.parentElement && !n.parentElement.closest('code,pre,textarea,input')) n.parentElement.setAttribute('data-verify-redact', '');
  };
  let queued = false;
  const obs = new MutationObserver(() => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; scan(document.body); }); });
  const go = () => { scan(document.body); obs.observe(document.body, { childList: true, subtree: true, characterData: true }); };
  if (document.body) go(); else document.addEventListener('DOMContentLoaded', go);
})();`;

// --------------------------------------------------------------------------- test mode
async function runScenario(browser, s, blocked) {
  const outDir = path.join(OUT_DIR, slug(s.id));
  fs.mkdirSync(outDir, { recursive: true });
  const result = { id: s.id, title: s.title || '', features: s.features, path: s.path, started: now(), viewports: [], ok: true };
  if (s.parse_error) {
    result.ok = false; result.error = s.parse_error;
    return finish(result, outDir, s);
  }
  const ignore = [].concat(s.ignore_console || []).map((r) => new RegExp(r));
  for (const vp of (s.viewports || ['desktop']).map(asViewport)) {
    const context = await browser.newContext({ viewport: { width: vp.width, height: vp.height }, deviceScaleFactor: 1 });
    await applyNetworkPolicy(context, blocked);
    if (REDACT.length) await context.addInitScript(redactScript(REDACT));
    const page = await context.newPage();
    const ctx = { viewport: vp, outDir, consoleErrors: [], screenshots: [], evals: {}, lastStatus: null };
    page.on('console', (m) => { if (m.type() === 'error' && !ignore.some((r) => r.test(m.text()))) ctx.consoleErrors.push(m.text().slice(0, 200)); });
    page.on('pageerror', (e) => { if (!ignore.some((r) => r.test(String(e)))) ctx.consoleErrors.push(`pageerror: ${String(e).slice(0, 200)}`); });
    const actor = testActor(page);
    const steps = [];
    let failed = false;
    // `start:` is where the scenario begins. A test run opens it first, so every scenario stands alone;
    // a demo opens it only for its first scene and otherwise carries on from the scene before.
    for (const step of [...(s.start ? [{ goto: s.start }] : []), ...(s.steps || [])]) {
      if (failed && !s.continue_on_failure) { steps.push({ step: Object.keys(step)[0], arg: step[Object.keys(step)[0]], ok: false, skipped: true }); continue; }
      const rec = await runStep(actor, step, ctx);
      steps.push(rec);
      if (!rec.ok) {
        failed = true;
        // A failure screenshot is the single most useful artifact for the next reader.
        const file = path.join(outDir, `${vp.name}-FAILED-step${steps.length}.png`);
        await page.screenshot({ path: file, fullPage: false }).then(() => { rec.screenshot = repoPath(file); ctx.screenshots.push(rec.screenshot); }).catch(() => {});
      }
    }
    result.viewports.push({ name: vp.name, width: vp.width, height: vp.height, ok: !failed, steps, console_errors: ctx.consoleErrors, screenshots: ctx.screenshots, evals: ctx.evals, final_url: page.url() });
    if (failed) result.ok = false;
    await context.close();
  }
  return finish(result, outDir, s);
}

function finish(result, outDir, s) {
  result.finished = now();
  result.base = BASE;
  fs.writeFileSync(path.join(outDir, 'report.json'), JSON.stringify(result, null, 2));
  const readme = path.join(outDir, 'README.md');
  if (!fs.existsSync(readme)) {
    fs.writeFileSync(readme, [
      `# ${s.title || s.id} — evidence`,
      '',
      `> **Feature:** ${s.features.map((f) => `\`${f}\``).join(', ') || '_none linked_'} · **Scenario:** \`${s.path}\` · **Generated by:** \`node verify/runner.mjs --only ${s.id}\` against \`${BASE}\` on ${result.finished.slice(0, 10)}`,
      '',
      s.description ? s.description : 'TODO: one paragraph — what the user can do and what these images prove.',
      '',
      '## What each image shows',
      '',
      '| Image | Viewport | What to look at |',
      '| --- | --- | --- |',
      ...result.viewports.flatMap((v) => v.screenshots.map((f) => `| \`${path.basename(f)}\` | ${v.width}×${v.height} | TODO |`)),
      '',
      'Raw data: [`report.json`](report.json).',
      '',
    ].join('\n'));
  }
  const mark = result.ok ? 'PASS' : 'FAIL';
  console.log(`${mark}  ${s.id}${s.title ? ` — ${s.title}` : ''}  (${result.viewports.length} viewport${result.viewports.length === 1 ? '' : 's'}) → ${outDir}/`);
  for (const v of result.viewports) for (const st of v.steps) if (!st.ok && !st.skipped) console.log(`       ✗ ${v.name}: ${st.step} ${JSON.stringify(st.arg)} — ${st.error}`);
  return result;
}

// Stamp `verified:` onto features whose scenarios all passed, preserving
// comments (yaml's Document API), so the fleet index can show WHEN and BY WHOM.
function stampFeatures(results) {
  if (!fs.existsSync(FEATURES_PATH)) { console.log(`--stamp: ${FEATURES_PATH} not found`); return; }
  const byFeature = new Map();
  for (const r of results) for (const f of r.features) byFeature.set(f, (byFeature.get(f) ?? true) && r.ok);
  const doc = YAML.parseDocument(fs.readFileSync(FEATURES_PATH, 'utf8'));
  if (doc.errors.length) {
    // Never rewrite a file the parser could not round-trip: report and skip.
    console.log(`--stamp: ${FEATURES_PATH} has ${doc.errors.length} YAML error(s); not stamping:`);
    for (const e of doc.errors) console.log(`  ${e.code} ${String(e.message).split('\n')[0]}`);
    return;
  }
  const feats = doc.get('features');
  if (!feats || !feats.items) return;
  let n = 0;
  for (const item of feats.items) {
    const id = String(item.get('id'));
    if (!byFeature.has(id) || !byFeature.get(id)) continue;
    const v = doc.createNode({ date: now().slice(0, 10), by: BY, ...(RUN_URL ? { run: RUN_URL } : {}) });
    item.set('verified', v);
    n += 1;
  }
  fs.writeFileSync(FEATURES_PATH, doc.toString({ lineWidth: 0 }));
  console.log(`--stamp: verified ${n} feature(s) in ${FEATURES_PATH} (by ${BY})`);
}

// --------------------------------------------------------------------------- main
let sandboxInfo = null;
if (START) {
  try { sandboxInfo = await startSandbox(); } catch (e) { console.error(String(e.message || e)); process.exit(NO_FAIL ? 0 : 1); }
} else if (/\$\{PORT\}/.test(BASE)) {
  console.error(`${CONFIG_PATH} serves the app on a sandbox port: run with --start, or give --base`);
  process.exit(NO_FAIL ? 0 : 1);
}
const readyUrl = BASE + (String(app.ready || '/').startsWith('/') ? String(app.ready || '/') : `/${app.ready}`);
if (!(await waitReady(readyUrl, Number(app.timeout_s || 120)))) {
  if (sandboxInfo) console.error(`sandbox app log: ${sandboxInfo.log}\n${fs.existsSync(sandboxInfo.log) ? fs.readFileSync(sandboxInfo.log, 'utf8').split('\n').slice(-20).join('\n') : ''}`);
  process.exit(NO_FAIL ? 0 : 1);
}
const blocked = {};

if (DEMO) {
  // The demo modules live beside the runner (verify/demo/); a repo seeded before
  // kit 0.4.0 has none, and says so instead of failing on an import.
  const director = path.join(path.dirname(fileURLToPath(import.meta.url)), 'demo', 'director.mjs');
  if (!fs.existsSync(director)) { console.error(`--demo needs ${path.relative(process.cwd(), director)} (verify kit 0.4.0+): tools/fanout.sh --kit verify --upgrade`); process.exit(NO_FAIL ? 0 : 1); }
  const { runDemo } = await import(pathToFileURL(director).href);
  const out = await runDemo({ chromium, cfg, base: () => BASE, scenarios, runStep, resolve, applyNetworkPolicy: (c, extra) => applyNetworkPolicy(c, blocked, extra), headed: HEADED, outDir: flag('--demo-out', ''), configPath: CONFIG_PATH, sandbox: sandboxInfo, blocked });
  process.exit(out.ok || NO_FAIL ? 0 : 1);
}

let browser;
try {
  browser = await chromium.launch({ headless: !HEADED, executablePath: process.env.VERIFY_CHROMIUM || undefined });
} catch (e) {
  // A missing browser is the single most common first-run failure; say what
  // to do instead of dumping a stack trace.
  console.error(`cannot launch Chromium: ${String(e.message || e).split('\n')[0]}`);
  console.error('run: npx playwright install --with-deps chromium');
  process.exit(NO_FAIL ? 0 : 1);
}
const results = [];
try {
  for (const s of scenarios) results.push(await runScenario(browser, s, blocked));
} finally {
  await browser.close();
}
fs.mkdirSync(OUT_DIR, { recursive: true });
// A partial run (--only / --feature) merges into the existing aggregate by
// scenario id, so re-running one scenario never erases the others' results.
const aggPath = path.join(OUT_DIR, 'report.json');
let previous = [];
if ((ONLY.length || FEATURE) && fs.existsSync(aggPath)) {
  try { previous = (JSON.parse(fs.readFileSync(aggPath, 'utf8')).scenarios || []).filter((s) => !results.some((r) => r.id === s.id)); } catch { previous = []; }
}
const rows = [...previous, ...results.map((r) => ({ id: r.id, title: r.title, features: r.features, ok: r.ok, dir: path.posix.dirname(repoPath(path.join(OUT_DIR, slug(r.id), 'report.json'))), screenshots: r.viewports.flatMap((v) => v.screenshots) }))]
  .sort((a, b) => a.id.localeCompare(b.id));
const aggregate = {
  schema: 'verify-report/v1', base: BASE, generated: now(), by: BY, run: RUN_URL || null,
  total: rows.length, passed: rows.filter((r) => r.ok).length, failed: rows.filter((r) => !r.ok).length,
  ...(sandboxInfo ? { sandbox: { network: sandboxInfo.network, blocked_requests: blocked } } : {}),
  scenarios: rows,
};
fs.writeFileSync(aggPath, JSON.stringify(aggregate, null, 2));
console.log(`\n${aggregate.passed}/${aggregate.total} scenario(s) passed → ${aggPath}`);
if (Object.keys(blocked).length) console.log(`sandbox refused requests to: ${Object.entries(blocked).map(([h, n]) => `${h} (${n})`).join(', ')}`);
if (STAMP) stampFeatures(results);
process.exit(results.some((r) => !r.ok) && !NO_FAIL ? 1 : 0);
