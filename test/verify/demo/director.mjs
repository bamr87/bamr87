// =============================================================================
// verify/demo/director.mjs — play the scenarios as one narrated, recorded demo
// =============================================================================
// kit: verify (seeded from bamr87/bamr87 templates/verify/demo/)
//
// `node verify/runner.mjs --demo` hands over here. The same scenario steps the
// test run checks are acted on camera: the app is framed in a browser window on
// a 1600x900 stage (stage.html, rendered 1920x1080), the cursor glides and
// ripples, typing is visible, every load and fetch is cut from the video
// (recorder.mjs), captions hold long enough to read, and the take is scored
// (music.mjs) and encoded (media.mjs). Steps are still checked: a failed
// expect is reported and fails the run, but the take continues.
//
// verify.yml `demo:` (all optional):
//   name, out, scenarios: [ids in order], peak: <id the score peaks at>,
//   title_card / end_card: {eyebrow, title, subtitle, pills: [html], foot: html},
//   transcript: false | {title, welcome: [html lines], hint, prompt},
//   outro: [steps], start: /path, color_scheme, accent, music: true, crf: 17,
//   frame_init: <js file injected into the app's documents before its scripts>,
//   redact: [regex] (added to verify.yml's top-level `redact:`, which applies to every screenshot), dismiss: [selector], busy: <selector>, busy_when_empty: <selector>,
//   ignore_requests: <regex>, reading_cps: 18, max_frames, max_wall_min
// A scenario's own `demo:` block: {chapter, headline, verb, narration, skip}.
// =============================================================================
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Recorder } from './recorder.mjs';
import { renderScore, planFromTimeline } from './music.mjs';
import * as media from './media.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STAGE = 'http://stage.verify/';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// plain text for captions and the title: drop tags until none is left, then decode the three entities in one pass
const ENTITY = { '&amp;': '&', '&lt;': '<', '&gt;': '>' };
const strip = (html) => {
  let s = String(html || ''), prev;
  do { prev = s; s = s.replace(/<[^>]*>/g, ''); } while (s !== prev);
  return s.replace(/&(?:amp|lt|gt);/g, (m) => ENTITY[m]);
};
const selectorOf = (arg) => (arg && typeof arg === 'object' ? arg.selector : arg);
const DEFAULT_BUSY = '[aria-busy="true"], [data-loading="true"], .mantine-Skeleton-root, .mantine-Loader-root, .skeleton, .spinner';

let topRedact = [];
const redactList = (demo) => [...new Set([...topRedact, ...[].concat(demo.redact || [])])];

/** The script injected into every app document (at document start, before the app's own scripts). */
function appInit(origin, demo, hook) {
  return `(() => {
  if (location.origin !== ${JSON.stringify(origin)}) return;
  ${hook ? `try {\n${hook}\n} catch (e) { console.warn('verify demo frame_init:', e); }` : ''}
  window.__verifyInflight = 0;
  const ignore = new RegExp(${JSON.stringify(demo.ignore_requests || 'stream|poll|events|live|socket|sse')});
  const track = (u) => !ignore.test(String(u && u.url ? u.url : u));
  const of = window.fetch;
  if (of) window.fetch = function (input) {
    if (!track(input)) return of.apply(this, arguments);
    window.__verifyInflight++;
    const p = of.apply(this, arguments);
    p.finally(() => { window.__verifyInflight--; }).catch(() => {});
    return p;
  };
  const XO = XMLHttpRequest.prototype.open, XS = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (m, u) { this.__verifyTrack = track(u); return XO.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function () {
    if (this.__verifyTrack) { window.__verifyInflight++; this.addEventListener('loadend', () => { window.__verifyInflight--; }, { once: true }); }
    return XS.apply(this, arguments);
  };
  const css = 'html::-webkit-scrollbar,body::-webkit-scrollbar{width:0!important;height:0!important}html{scrollbar-width:none}[data-verify-redact]{filter:blur(6px)!important}';
  const addCss = () => { const s = document.createElement('style'); s.textContent = css; (document.head || document.documentElement).appendChild(s); };
  if (document.head) addCss(); else document.addEventListener('DOMContentLoaded', addCss);
  const red = ${JSON.stringify(redactList(demo))}.map((r) => new RegExp(r));
  if (red.length) {
    const scan = (root) => {
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let n;
      while ((n = w.nextNode())) if (red.some((r) => r.test(n.textContent)) && n.parentElement && !n.parentElement.closest('code,pre,textarea,input')) n.parentElement.setAttribute('data-verify-redact', '');
    };
    let queued = false;
    const obs = new MutationObserver(() => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; scan(document.body); }); });
    const go = () => { scan(document.body); obs.observe(document.body, { childList: true, subtree: true, characterData: true }); };
    if (document.body) go(); else document.addEventListener('DOMContentLoaded', go);
  }
  // Click each dismiss target once when it shows, on a timer: never from a
  // MutationObserver, whose click re-fires it forever and freezes the page.
  const dismiss = ${JSON.stringify([].concat(demo.dismiss || []))};
  if (dismiss.length) {
    const done = new WeakSet(); let n = 0;
    const t = setInterval(() => {
      for (const sel of dismiss) { const b = document.querySelector(sel); if (b && !done.has(b) && b.offsetParent !== null) { done.add(b); b.click(); } }
      if (++n > 200) clearInterval(t);
    }, 150);
  }
})();`;
}

export async function runDemo(o) {
  const { chromium, cfg, scenarios, runStep, resolve } = o;
  const demo = cfg.demo || {};
  topRedact = [].concat(cfg.redact || []); // verify.yml `redact:` blurs in the demo as in every screenshot
  const base = o.base();
  const appOrigin = new URL(base).origin;
  const repo = path.basename(process.cwd());
  const home = (p) => String(p).replace(/^~(?=\/|$)/, os.homedir());
  const outDir = path.resolve(home(o.outDir || process.env.VERIFY_DEMO_OUT || demo.out || path.join(os.homedir(), '.cache', 'verify-demo', repo)));
  fs.mkdirSync(outDir, { recursive: true });
  const name = demo.name || `${repo}-demo`;
  const framesDir = path.join(outDir, 'frames');
  const started = new Date().toISOString();

  const order = (demo.scenarios || scenarios.filter((s) => !(s.demo && s.demo.skip)).map((s) => s.id))
    .map((id) => scenarios.find((s) => s.id === id) || { id, missing: true });
  for (const s of order.filter((x) => x.missing)) console.log(`demo: scenario ${s.id} is listed in demo.scenarios but not found (or filtered out)`);
  const plays = order.filter((s) => !s.missing);
  if (!plays.length) { console.log('demo: no scenarios to play'); return { ok: false }; }
  const hook = demo.frame_init ? fs.readFileSync(demo.frame_init, 'utf8') : '';

  // ---- browser + stage. Site isolation and local-network checks are relaxed in
  // this one browser so the stage (a page of its own) can frame the app on loopback.
  const browser = await chromium.launch({
    headless: !o.headed,
    executablePath: process.env.VERIFY_CHROMIUM || undefined,
    args: ['--disable-site-isolation-trials', '--disable-features=IsolateOrigins,site-per-process,LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights',
      '--hide-scrollbars', '--force-color-profile=srgb', '--font-render-hinting=none'],
  });
  const context = await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1.2, colorScheme: demo.color_scheme || 'dark', reducedMotion: 'no-preference' });
  await o.applyNetworkPolicy(context, ['stage.verify']);
  await context.addInitScript(appInit(appOrigin, demo, hook));
  const stageHtml = fs.readFileSync(path.join(HERE, 'stage.html'), 'utf8');
  await context.route((u) => u.href.startsWith(STAGE), (r) => r.fulfill({ contentType: 'text/html; charset=utf-8', body: stageHtml }));
  // The stage frames the app: drop frame-ancestors and X-Frame-Options from the
  // app's documents in this browser only (the app itself is not changed).
  await context.route((u) => u.origin === appOrigin, async (route) => {
    if (route.request().resourceType() !== 'document') return route.fallback();
    try {
      const resp = await route.fetch();
      const headers = { ...resp.headers() };
      if (headers['content-security-policy']) headers['content-security-policy'] = headers['content-security-policy'].split(';').filter((d) => !/^\s*frame-ancestors\b/i.test(d)).join(';');
      delete headers['x-frame-options'];
      return route.fulfill({ response: resp, headers });
    } catch { return route.fallback(); }
  });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 200)); });
  page.on('pageerror', (e) => consoleErrors.push(`pageerror: ${String(e).slice(0, 200)}`));
  await page.goto(STAGE);
  const S = (fn, ...a) => page.evaluate(([f, args]) => window.stage[f](...args), [fn, a]);
  const tr = demo.transcript && typeof demo.transcript === 'object' ? await resolve(demo.transcript) : null;
  await S('setup', { transcript: !!tr, title: tr?.title, welcome: tr?.welcome, hint: tr?.hint, host: new URL(base).host, accent: demo.accent });
  const ui = page.frame({ name: 'app' });

  // ---- the recorder and the waiting it cuts
  const rec = new Recorder(await context.newCDPSession(page), framesDir, {
    maxFrames: Number(process.env.VERIFY_DEMO_MAX_FRAMES || demo.max_frames || 20000),
    maxWallMs: Number(process.env.VERIFY_DEMO_MAX_WALL_MIN || demo.max_wall_min || 30) * 60000,
  });
  const offline = async (fn) => {
    if (!rec.started) return fn();
    rec.pause();
    try { return await fn(); } finally {
      await S('spinShift', rec.pausedFor() * 1000).catch(() => {});
      await rec.resume();
    }
  };
  const busySel = demo.busy || DEFAULT_BUSY;
  const settle = async (timeout = 25000) => {
    const t0 = Date.now(); let quiet = 0;
    await sleep(150);
    while (Date.now() - t0 < timeout && quiet < 3) {
      const busy = await ui.evaluate(([sel, emptySel]) => {
        const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight; };
        const empty = emptySel ? ((document.querySelector(emptySel)?.innerText || '').trim().length < 20 ? 1 : 0) : 0;
        return [...document.querySelectorAll(sel)].filter(vis).length + (window.__verifyInflight > 0 ? 1 : 0) + (document.readyState === 'complete' ? 0 : 1) + empty;
      }, [busySel, demo.busy_when_empty || '']).catch(() => 1);
      quiet = busy ? 0 : quiet + 1;
      await sleep(150);
    }
    if (Date.now() - t0 >= timeout) console.log(`demo: the page was still busy after ${timeout / 1000}s at ${ui.url()}`);
    await sleep(Number(demo.settle_extra_ms ?? 250));
  };
  const syncUrl = async () => { const u = new URL(ui.url()); await S('url', u.pathname + u.search); };

  // ---- the cursor: eased on the stage, stepped through real mouse moves
  let pos = { x: 1000, y: 470 };
  const move = async (x, y, ms) => {
    const dist = Math.hypot(x - pos.x, y - pos.y);
    ms = ms || Math.min(720, Math.max(260, dist * 0.75));
    const steps = Math.max(6, Math.round(ms / 24)); const from = { ...pos };
    const moving = S('move', x, y, ms);
    for (let i = 1; i <= steps; i++) { const e = 1 - (1 - i / steps) ** 3; await page.mouse.move(from.x + (x - from.x) * e, from.y + (y - from.y) * e); await sleep((ms / steps) * 0.8); }
    await moving; pos = { x, y };
  };
  const box = async (loc) => {
    await loc.waitFor({ state: 'visible', timeout: 15000 });
    let b = await loc.boundingBox();
    const r = await page.locator('#app').boundingBox();
    if (b && r && (b.y < r.y + 50 || b.y + b.height > r.y + r.height - 20)) {
      await loc.evaluate((el) => el.scrollIntoView({ block: 'center', behavior: 'smooth' }));
      await sleep(650);
      b = await loc.boundingBox();
    }
    return b;
  };
  const aim = (b, arg) => ({ x: b.x + (arg?.dx ?? Math.min(b.width / 2, 60)), y: b.y + (arg?.dy ?? b.height / 2) });
  const press = async () => { await sleep(90); await S('ripple', pos.x, pos.y); await page.mouse.down(); await sleep(60); await page.mouse.up(); };
  const smoothScroll = (target, ms) => ui.evaluate(([y, by, d]) => new Promise((res) => {
    const el = document.scrollingElement || document.documentElement;
    const y0 = el.scrollTop; const goal = Math.max(0, Math.min(by == null ? Number(y) : y0 + Number(by), el.scrollHeight - innerHeight));
    const t0 = performance.now();
    const step = (t) => { const k = Math.min(1, (t - t0) / d); const e = k < 0.5 ? 4 * k ** 3 : 1 - (-2 * k + 2) ** 3 / 2; el.scrollTo({ top: y0 + (goal - y0) * e, behavior: 'instant' }); if (k < 1) requestAnimationFrame(step); else res(); };
    requestAnimationFrame(step);
  }), [target.y, target.by, ms]);

  // ---- narration: captions in video time, each held long enough to read
  const cues = []; const marks = []; const chapters = []; const spans = [];
  let cap = { at: null, min: 0 };
  const cps = Number(demo.reading_cps || 18);
  const caption = async (html) => {
    if (cap.at !== null) { const left = cap.min - (rec.eff() - cap.at); if (left > 0) await sleep(left * 1000); }
    await S('caption', html || '');
    const text = strip(html);
    cues.push({ t: rec.eff(), text });
    cap = html ? { at: rec.eff(), min: Math.min(5, Math.max(2.2, text.length / cps + 0.5)) } : { at: null, min: 0 };
  };
  const mark = (key) => marks.push({ key, at: rec.eff() });
  let chapterN = 0;
  const chapter = async (arg) => {
    const n = String(++chapterN).padStart(2, '0');
    await S('spin', arg.verb || demo.verb || 'Working…');
    chapters.push({ n, key: arg.title, at: rec.eff() });
    await S('chip', `${n} · ${arg.title}`);
    await S('lower', `${n} · ${arg.title}`, arg.headline || '');
    setTimeout(() => S('lower', '', '').catch(() => {}), Number(demo.lower_ms || 2300));
  };

  const actor = {
    ui,
    async goto(url) {
      return offline(async () => { const r = await ui.goto(url, { waitUntil: 'load' }); await settle(); await syncUrl(); return r ? r.status() : null; });
    },
    async click(arg) {
      const loc = ui.locator(String(selectorOf(arg))).first();
      const t = aim(await box(loc), arg); await move(t.x, t.y);
      const b2 = await loc.boundingBox().catch(() => null);
      if (b2) { const t2 = aim(b2, arg); if (Math.hypot(t2.x - pos.x, t2.y - pos.y) > 6) await move(t2.x, t2.y, 200); }
      await press(); await sleep(140);
      await offline(async () => { await settle(); await syncUrl(); });
    },
    async fill(sel, v) {
      await actor.click({ selector: sel, dx: 40 });
      await page.keyboard.press(process.platform === 'darwin' ? 'Meta+A' : 'Control+A');
      await page.keyboard.type(String(v ?? ''), { delay: 55 });
      await offline(() => settle());
    },
    press: async (key) => { await ui.evaluate(() => window.focus()).catch(() => {}); await page.keyboard.press(key); await sleep(300); },
    type: async (text, delay) => { await page.keyboard.type(text, { delay: Number(delay || 55) }); await offline(() => settle()); },
    select: async (sel, v) => { const loc = ui.locator(String(sel)).first(); const t = aim(await box(loc)); await move(t.x, t.y); await loc.selectOption(String(v)); },
    hover: async (arg) => { const t = aim(await box(ui.locator(String(selectorOf(arg))).first()), arg); await move(t.x, t.y); },
    async scroll(arg) {
      if (arg && arg.to) { await box(ui.locator(String(arg.to)).first()); return; }
      await smoothScroll(arg || {}, Number(arg?.ms || 900));
    },
    screenshot: (file) => page.locator('#app').screenshot({ path: file }),
    sleep,
    async demo(kind, arg) {
      switch (kind) {
        case 'caption': return caption(arg);
        case 'say': return S('typeLine', 'say', String(arg), 110);
        case 'prompt': { await S('typeInput', String(arg), 46); await sleep(260); await S('submitInput'); return sleep(200); }
        case 'tool': {
          const t = typeof arg === 'object' ? arg : { name: String(arg) };
          await S('typeLine', 'tool', `<b>${t.name}</b><span class="args">(${t.args || ''})</span>`, 140);
          for (const [i, line] of [].concat(t.out || []).entries()) await S('add', i ? 'out more' : 'out', String(line));
          return sleep(120);
        }
        case 'done': return S('add', 'done', String(arg));
        case 'ring': { const b = await box(ui.locator(String(selectorOf(arg))).first()); return S('ring', b, arg.tag || '', Number(arg.ms || 1600)); }
        case 'hold': return sleep(Number(arg));
        case 'card': return S('card', arg || null);
        case 'chapter': return chapter(typeof arg === 'object' ? arg : { title: String(arg) });
        default: return null;
      }
    },
  };

  // ---- the take
  const results = [];
  const ctxFor = (s) => ({ viewport: { name: 'demo' }, outDir: path.join(outDir, 'shots', s.id), consoleErrors: [], screenshots: [], evals: {}, lastStatus: null });
  await ui.goto(base + (demo.start || '/'), { waitUntil: 'load' });
  await settle(); await syncUrl();
  await rec.attach();
  const titleCard = demo.title_card ? await resolve(demo.title_card) : null;
  if (titleCard) {
    await S('card', titleCard); await sleep(800);
    await rec.begin(); await sleep(Number(demo.title_ms || 3000));
    mark('title-off'); await S('card', null); await sleep(550);
  } else { await rec.begin(); mark('title-off'); }
  if (tr?.prompt) await actor.demo('prompt', tr.prompt);

  const peakId = demo.peak || plays[plays.length - 1].id;
  for (const [si, s] of plays.entries()) {
    const vs = rec.eff();
    // the first scene opens its `start:` page (off camera); later scenes carry on from the one before
    if (si === 0 && s.start) await actor.goto(new URL(String(s.start), base + '/').href);
    if (s.id === peakId) mark('peak');
    const d = s.demo || {};
    const steps = s.steps || [];
    const ctx = ctxFor(s); fs.mkdirSync(ctx.outDir, { recursive: true });
    const inline = steps.some((st) => Object.keys(st)[0] === 'chapter');
    // a scenario's chapter card shows as its first page opens, unless it places one itself;
    // an optional click (a collapsed section header, a notice) opens nothing and does not count
    const firstNav = steps.findIndex((st) => 'goto' in st || ('click' in st && !(st.click && typeof st.click === 'object' && st.click.optional)));
    const recs = []; let introduced = inline || d.chapter === false;
    const introduce = async () => {
      if (introduced) return; introduced = true;
      await chapter({ title: d.chapter || s.title || s.id, headline: d.headline || '', verb: d.verb });
      if (d.narration) await caption(await resolve(d.narration));
    };
    if (firstNav < 0) await introduce();
    for (const [i, step] of steps.entries()) {
      const r = await runStep(actor, step, ctx);
      recs.push(r);
      if (!r.ok) console.log(`       ✗ demo ${s.id}: ${r.step} ${JSON.stringify(r.arg)} — ${r.error}`);
      if (i === firstNav) await introduce();
    }
    const ok = recs.every((r) => r.ok);
    spans.push({ id: s.id, start: vs, end: rec.eff() });
    results.push({ id: s.id, title: s.title || '', features: s.features, ok, steps: recs });
    console.log(`${ok ? 'PASS' : 'FAIL'}  demo ${s.id}${s.title ? ` — ${s.title}` : ''}`);
  }
  for (const step of [].concat(demo.outro || [])) results.push({ id: '(outro)', ok: (await runStep(actor, step, ctxFor({ id: 'outro' }))).ok });
  await caption('');
  await S('spin', '');
  const endCard = demo.end_card ? await resolve(demo.end_card) : null;
  if (endCard) { mark('end-card-on'); await S('card', endCard); await sleep(Number(demo.end_ms || 4200)); }
  await rec.finish();
  await browser.close();

  // ---- the cut, the score, the encode
  const list = path.join(outDir, 'frames.txt');
  const stats = rec.writeList(list);
  const timeline = { schema: 'verify-demo-timeline/v1', stats, marks, chapters, scenes: spans, cues };
  fs.writeFileSync(path.join(outDir, 'timeline.json'), JSON.stringify(timeline, null, 1));
  const srt = path.join(outDir, `${name}.srt`);
  const captions = media.writeSrt(cues, stats.seconds, srt);
  const report = { schema: 'verify-demo/v1', name, base, config: o.configPath, started, finished: new Date().toISOString(), seconds: Number(stats.seconds.toFixed(2)), frames: stats.frames, captions, srt, timeline: path.join(outDir, 'timeline.json'), video: null, audio: null, ok: results.every((r) => r.ok), scenarios: results, console_errors: consoleErrors.slice(0, 50), sandbox: o.sandbox ? { network: o.sandbox.network, blocked_requests: o.blocked } : null };
  const ff = media.findFfmpeg();
  if (!ff || !ff.x264) {
    console.log(`demo: ${ff ? 'ffmpeg has no libx264' : 'ffmpeg not found'} (set VERIFY_FFMPEG or install ffmpeg). Frames and their concat list are kept: ${list}`);
  } else {
    const silent = path.join(outDir, `${name}.video.mp4`);
    const video = path.join(outDir, `${name}.mp4`);
    media.encodeVideo(ff, list, silent, { crf: Number(demo.crf || 17) });
    if (demo.music !== false) {
      const raw = path.join(outDir, 'score.wav'); const mastered = path.join(outDir, 'score-16lufs.wav');
      renderScore({ ...planFromTimeline(timeline), seed: demo.seed }, raw);
      media.loudnorm(ff, raw, mastered);
      media.mux(ff, silent, mastered, video, { title: strip(titleCard?.title || name) });
      report.audio = media.measure(ff, video);
      fs.rmSync(raw, { force: true });
    } else media.mux(ff, silent, null, video, { title: strip(titleCard?.title || name) });
    fs.rmSync(silent, { force: true });
    report.video = video;
    if (!process.argv.includes('--keep-frames')) { fs.rmSync(framesDir, { recursive: true, force: true }); fs.rmSync(list, { force: true }); }
  }
  fs.writeFileSync(path.join(outDir, 'demo-report.json'), JSON.stringify(report, null, 2));
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\ndemo: ${report.seconds}s, ${stats.frames} frames, ${captions} captions, ${results.length - failed}/${results.length} scenes passed${report.video ? ` → ${report.video}` : ''}`);
  console.log(`demo report: ${path.join(outDir, 'demo-report.json')}`);
  return { ok: report.ok, report };
}
