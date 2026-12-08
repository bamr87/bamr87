// The UX audit's judgement: pure functions from the facts collect.mjs reads off each page (and the
// nav the app declares) to findings a person or an agent can act on, and from findings to a verdict
// on each norm and user story of the contract (docs/specs/FRONTEND.contract.yml). Nothing here touches a
// browser or a file, so every rule is tested on plain objects (ux.test.mjs, evals/).
//
// A finding names its check (`id`), its category — navigation (can I find and recognise where I am),
// organization (is the important part reachable), ui (does each control say what it is), dev (does
// an edit land in place) — a severity, the page, the evidence, and the contract norms it breaks.

export const SCHEMA = 'ux-audit/v1';

/** The thresholds when no contract is given; the contract's `limits` override them (same names, snake_case there). */
export const LIMITS = { screensWarn: 10, screensInfo: 6, controlsInfo: 200, sectionItems: 9, slowMs: 4000 };
/** Nav sections whose pages headline with written copy (a public profile), not with their nav label. */
export const COPY_SECTIONS = ['Profile'];

/** Every check the audit can report: a contract norm may only name these (ux.test.mjs holds it). */
export const CHECKS = {
  page: ['page-crashed', 'unreachable', 'api-failed', 'console-errors', 'no-h1', 'many-h1', 'title-mismatch', 'heading-skip',
    'code-in-heading', 'main-landmark', 'long-page', 'dense', 'stuck-loading', 'slow', 'unnamed-controls', 'same-choice-label', 'image-no-alt', 'overflow-x', 'crushed-text', 'text-spill'],
  site: ['section-size', 'duplicate-label', 'item-named-as-section'],
  layout: ['layout-drift'],
  source: ['hmr-reload'],
};

const SEVERITY = { crit: 3, warn: 2, info: 1 };

/** Case-, punctuation- and space-insensitive form, for comparing what a nav item and a heading say. */
export const norm = (s) => String(s ?? '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

function finding(id, category, severity, page, title, detail = '') {
  return { id, category, severity, page, title, detail };
}

/** The options a contract sets: its limits (snake_case keys) and copy sections, over the defaults. */
export function options(contract = {}) {
  const l = contract.limits ?? {};
  return {
    limits: {
      screensWarn: l.screens_warn ?? LIMITS.screensWarn, screensInfo: l.screens_info ?? LIMITS.screensInfo,
      controlsInfo: l.controls_info ?? LIMITS.controlsInfo, sectionItems: l.section_items ?? LIMITS.sectionItems, slowMs: l.slow_ms ?? LIMITS.slowMs,
    },
    copySections: contract.copy_sections ?? COPY_SECTIONS,
  };
}

/**
 * Findings for one page. `facts` from collect.mjs; `item` is the nav item that opened it ({label, section});
 * `run` is what the walker saw around it: { ms, consoleErrors: [], failed: [{url, status}] }.
 */
export function pageFindings(facts, item = {}, run = {}, opts = options()) {
  const { limits, copySections } = opts;
  const out = [];
  const page = facts.route;
  const label = item.label ?? '';
  if (facts.boundary) out.push(finding('page-crashed', 'navigation', 'crit', page, 'The page threw and shows the error banner instead of itself'));
  const failed = (run.failed ?? []).filter((f) => f.status >= 500 || f.status === 0);
  if (failed.length) {
    out.push(finding('api-failed', 'navigation', 'crit', page, `${failed.length} request(s) the page needs failed`,
      failed.slice(0, 4).map((f) => `${f.status || 'network'} ${f.url}`).join('; ')));
  }
  if ((run.consoleErrors ?? []).length) {
    out.push(finding('console-errors', 'ui', 'warn', page, `${run.consoleErrors.length} error(s) in the browser console`, run.consoleErrors.slice(0, 3).join(' | ')));
  }

  // Navigation: does the page say what the nav called it?
  if (!facts.h1.length) out.push(finding('no-h1', 'navigation', 'warn', page, 'The page has no top heading', `the nav calls it "${label}"`));
  else if (facts.h1.length > 1) out.push(finding('many-h1', 'navigation', 'info', page, `${facts.h1.length} top headings`, facts.h1.join(' | ')));
  // A drill-down (a Config block, a job) names its nav page in its breadcrumb and its own thing in the heading.
  const crumbed = (facts.crumbs ?? []).some((c) => norm(c) === norm(label));
  if (label && facts.h1.length && !crumbed && !copySections.includes(item.section)) {
    const h = norm(facts.h1[0]);
    const l = norm(label);
    if (h && l && !h.includes(l) && !l.includes(h)) {
      out.push(finding('title-mismatch', 'navigation', 'warn', page, `The nav says "${label}", the page says "${facts.h1[0]}"`,
        'a page that answers to two names is harder to find again'));
    }
  }
  // A heading that opens with a code identifier ("harnesses: Harnesses — …", the Config page until 2026-12-02)
  // names the page in the file's words, not the person's: the key belongs in a badge beside it.
  if (facts.h1.length && /^[a-z_][a-z0-9_.-]*:\s/.test(facts.h1[0])) {
    out.push(finding('code-in-heading', 'navigation', 'warn', page, `The heading opens with the code name "${facts.h1[0].split(':')[0]}:"`,
      `"${facts.h1[0]}": name the page in words and show the key as a badge`));
  }
  if (facts.mains != null && facts.mains !== 1) {
    out.push(finding('main-landmark', 'navigation', 'warn', page, `${facts.mains} main landmarks`, 'the shell has exactly one <main> (UPS-FE-10)'));
  }
  for (let i = 1; i < facts.headings.length; i += 1) {
    const prev = facts.headings[i - 1].level;
    const cur = facts.headings[i].level;
    if (cur > prev + 1) {
      out.push(finding('heading-skip', 'organization', 'info', page, `Heading levels skip from h${prev} to h${cur}`, `"${facts.headings[i].text}"`));
      break;
    }
  }

  // Organization: is the important part reachable?
  const screens = facts.scroll.viewport ? facts.scroll.height / facts.scroll.viewport : 0;
  if (screens > limits.screensWarn) out.push(finding('long-page', 'organization', 'warn', page, `${screens.toFixed(1)} screens tall`, 'what is below the first few screens is rarely reached: fold, page or split it'));
  else if (screens > limits.screensInfo) out.push(finding('long-page', 'organization', 'info', page, `${screens.toFixed(1)} screens tall`));
  if (facts.controls.total > limits.controlsInfo) out.push(finding('dense', 'organization', 'info', page, `${facts.controls.total} controls on one page`));
  if (facts.skeletons) out.push(finding('stuck-loading', 'organization', 'warn', page, `${facts.skeletons} placeholder(s) still loading after the page settled`));
  if (run.ms != null && run.ms > limits.slowMs) out.push(finding('slow', 'organization', 'info', page, `took ${(run.ms / 1000).toFixed(1)} s to settle`));

  // UI: does every control say what it is, and is no choice ambiguous?
  if (facts.controls.unnamedCount) {
    out.push(finding('unnamed-controls', 'ui', 'warn', page, `${facts.controls.unnamedCount} control(s) with no name`,
      facts.controls.unnamed.slice(0, 3).map((u) => u.html).join('\n')));
  }
  for (const dup of sameChoiceLabels(facts.controls.radios)) {
    out.push(finding('same-choice-label', 'ui', 'warn', page, `"${dup.name}" is an option in ${dup.groups.length} different choices`,
      'two segmented controls offering the same words read as one control'));
  }
  if (facts.images_no_alt) out.push(finding('image-no-alt', 'ui', 'warn', page, `${facts.images_no_alt} image(s) without alt text`));
  if (facts.scroll.width > facts.scroll.viewportWidth + 1) {
    out.push(finding('overflow-x', 'ui', 'warn', page, `scrolls sideways at ${facts.scroll.viewportWidth}px`, `content is ${facts.scroll.width}px wide`));
  }
  if (facts.text?.crushedCount) {
    out.push(finding('crushed-text', 'ui', 'warn', page, `${facts.text.crushedCount} text(s) stacked a letter or two per line`,
      facts.text.crushed.slice(0, 3).map((t) => `"${t.text}" on ${t.lines} lines`).join('; ')));
  }
  if (facts.text?.spillCount) {
    out.push(finding('text-spill', 'ui', 'warn', page, `${facts.text.spillCount} text(s) drawn outside their own box`,
      facts.text.spill.slice(0, 3).map((t) => `"${t.text}" ${t.px}px past the edge`).join('; ')));
  }
  return out;
}

/** Option labels that appear in more than one unnamed radio group on a page (e.g. "All 118" in two filters). */
export function sameChoiceLabels(radios = []) {
  const byName = new Map();
  // A group that names itself (aria-label) is told apart by that name, however its options read.
  const named = new Set(radios.filter((r) => r.groupLabel).map((r) => r.group));
  for (const r of radios) {
    if (!r.name || named.has(r.group)) continue;
    const groups = byName.get(r.name) ?? new Set();
    groups.add(r.group || '?');
    byName.set(r.name, groups);
  }
  return [...byName.entries()].filter(([, g]) => g.size > 1).map(([name, g]) => ({ name, groups: [...g] }));
}

/** Findings about the information architecture itself: the nav as declared ([{label, items: [{label, to}]}]). */
export function siteFindings(nav = [], opts = options()) {
  const out = [];
  const seen = new Map();
  for (const section of nav) {
    if (section.items.length > opts.limits.sectionItems) {
      out.push(finding('section-size', 'organization', 'info', `nav: ${section.label}`, `${section.items.length} pages in one section`,
        `more than ${opts.limits.sectionItems} items: split it or move the drill-downs out of the nav`));
    }
    for (const item of section.items) {
      const key = norm(item.label);
      if (seen.has(key)) out.push(finding('duplicate-label', 'navigation', 'warn', `nav: ${section.label}`, `"${item.label}" is also an item in ${seen.get(key)}`));
      else seen.set(key, section.label);
      if (norm(item.label) === norm(section.label) && section.items.length > 1) {
        out.push(finding('item-named-as-section', 'navigation', 'info', `nav: ${section.label}`, `"${item.label}" shares its section's name`));
      }
    }
  }
  return out;
}

/** What can break at one width and not another: all a second layout of the same page (audit.mjs LAYOUTS) is judged on. */
export const WIDTH_CHECKS = ['page-crashed', 'overflow-x', 'crushed-text', 'text-spill'];

/** Fewer pages than this have no majority to differ from. */
export const LAYOUT_MIN_PAGES = 5;

/**
 * Pages that put their parts somewhere else than most of the app does. No value is written down: what most pages
 * do IS the app's layout, so the check holds any stack, and a redesign moves the rule with the pages. `pages` is
 * [{ route, section, facts }]; a copy section (a public profile) has its own look and is left out.
 */
export function layoutFindings(pages = [], opts = options()) {
  const rows = pages.filter((p) => p.facts?.layout && !opts.copySections.includes(p.section));
  if (rows.length < LAYOUT_MIN_PAGES) return [];
  const parts = {
    'page title size': (l) => [l.h1_size], 'page title position': (l) => [l.h1_left],
    'gap under the page header': (l) => [l.header_gap], 'section title size': (l) => l.h2_sizes ?? [],
  };
  const off = new Map();
  for (const [part, read] of Object.entries(parts)) {
    const values = rows.map((p) => ({ page: p.facts.route, seen: read(p.facts.layout).filter((v) => v != null) }));
    const count = new Map();
    for (const v of values.flatMap((r) => r.seen)) count.set(v, (count.get(v) ?? 0) + 1);
    const [usual, n] = [...count].sort((a, b) => b[1] - a[1])[0] ?? [];
    // Half the pages must agree before the rest are called different.
    if (usual == null || n * 2 < values.filter((r) => r.seen.length).length) continue;
    for (const { page, seen } of values) {
      const odd = seen.filter((v) => Math.abs(v - usual) > 2);
      if (odd.length) off.set(page, [...(off.get(page) ?? []), `${part} ${odd.join(', ')}px, usually ${usual}px`]);
    }
  }
  return [...off].map(([page, why]) => finding('layout-drift', 'organization', 'warn', page, 'Laid out differently from the other pages', why.join('; ')));
}

/** Findings from the hot-swap lint (hmr.mjs): each page module whose edit reloads the tab. */
export function sourceFindings(hmrModules = []) {
  return hmrModules.map((m) => finding('hmr-reload', 'dev', 'info', `src: ${m.file}`, 'An edit reloads the whole tab instead of hot-swapping it',
    `it also exports ${m.exports.join(', ')}: move those to a .ts module`));
}

/** Each finding with the contract norms its check belongs to. */
export function tagNorms(findings, contract = {}) {
  const byCheck = new Map();
  for (const n of contract.norms ?? []) for (const c of n.checks ?? []) byCheck.set(c, [...(byCheck.get(c) ?? []), n.id]);
  return findings.map((f) => ({ ...f, norms: byCheck.get(f.id) ?? [] }));
}

/**
 * The verdict on each norm and story. `ran` is the set of checks this audit evaluated: a norm none of whose
 * checks ran is `unverified`; one with a finding is `warn` while it carries `rollout: warn`, else `fail`.
 */
export function evaluate(contract = {}, findings = [], ran = new Set()) {
  const norms = (contract.norms ?? []).map((n) => {
    const checks = n.checks ?? [];
    const hits = findings.filter((f) => checks.includes(f.id));
    const verdict = !checks.some((c) => ran.has(c)) ? 'unverified' : !hits.length ? 'pass' : n.rollout === 'warn' ? 'warn' : 'fail';
    return { id: n.id, status: n.status, level: n.level, verdict, findings: hits.length, pages: [...new Set(hits.map((f) => f.page))].slice(0, 8) };
  });
  const byId = new Map(norms.map((n) => [n.id, n]));
  const order = { fail: 3, warn: 2, unverified: 1, pass: 0 };
  const stories = (contract.stories ?? []).map((s) => {
    const vs = (s.norms ?? []).map((id) => byId.get(id)?.verdict ?? 'unverified');
    const verdict = vs.reduce((w, v) => (order[v] > order[w] ? v : w), 'pass');
    return { id: s.id, as: s.as, want: s.want, verdict, norms: s.norms ?? [] };
  });
  const count = (xs) => xs.reduce((t, x) => ({ ...t, [x.verdict]: (t[x.verdict] ?? 0) + 1 }), {});
  return { norms, stories, summary: { norms: count(norms), stories: count(stories) } };
}

/** A finding's identity across runs: its check and its page. */
export const signature = (f) => `${f.id}@${f.page}`;

/** What changed since the previous run of the same audit: findings that are new, and ones that are gone. */
export function trend(previous, findings) {
  if (!previous) return null;
  const before = new Set(previous.signatures ?? []);
  const now = new Set(findings.map(signature));
  return {
    since: previous.at,
    new: [...now].filter((s) => !before.has(s)),
    fixed: [...before].filter((s) => !now.has(s)),
    delta: { total: findings.length - (previous.counts?.total ?? 0) },
  };
}

/** Most severe first, then by category, then by page, so the report reads as a work list. */
export function rank(findings) {
  return [...findings].sort((a, b) => SEVERITY[b.severity] - SEVERITY[a.severity] || a.category.localeCompare(b.category) || a.page.localeCompare(b.page));
}

/** Counts by severity and category, for the report's header. */
export function tally(findings) {
  const t = { total: findings.length, crit: 0, warn: 0, info: 0, navigation: 0, organization: 0, ui: 0, dev: 0 };
  for (const f of findings) { t[f.severity] += 1; t[f.category] += 1; }
  return t;
}

/** Text as one Markdown table cell: a backslash first (CodeQL js/incomplete-sanitization), then a pipe, and no line break. */
export const cell = (text) => String(text ?? '').replace(/\\/g, '\\\\').replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');

/** The report as Markdown: the header counts, the norms and stories, then one line per finding, the worst first. */
export function markdown(report) {
  const t = report.counts;
  const ev = report.evaluation;
  const lines = [
    `# UX audit — ${report.base}`,
    '',
    `${report.pages.length} page(s) at ${report.viewport.width}×${report.viewport.height} · ${t.crit} critical · ${t.warn} warning · ${t.info} advisory · navigation ${t.navigation} · organization ${t.organization} · ui ${t.ui} · dev ${t.dev} · ${report.generated}`,
  ];
  if (report.trend) lines.push('', `Since ${report.trend.since}: ${report.trend.new.length} new, ${report.trend.fixed.length} fixed.`);
  if (ev) {
    lines.push('', '| norm | status | verdict | findings |', '| --- | --- | --- | --- |',
      ...ev.norms.map((n) => `| ${n.id} | ${n.status} | ${n.verdict} | ${n.findings} |`),
      '', '| story | verdict |', '| --- | --- |', ...ev.stories.map((s) => `| ${s.id}: ${cell(s.want)} | ${s.verdict} |`));
  }
  lines.push('', '| sev | category | page | finding |', '| --- | --- | --- | --- |',
    ...report.findings.map((f) => `| ${f.severity} | ${f.category} | \`${cell(f.page).replace(/`/g, "'")}\` | ${cell(f.title)} |`));
  return `${lines.join('\n')}\n`;
}

const html = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

/** Every page in every layout, whole, with what was found on it: the picture a person looks at before saying it is fine. */
export function gallery(report) {
  const found = (p) => report.findings.filter((f) => f.page === p.facts?.route && f.severity !== 'info');
  const rows = [...report.pages].sort((a, b) => found(b).length - found(a).length).map((p) => `<section><h2>${html(p.label || p.route)} <code>${html(p.route)}</code></h2>
${found(p).map((f) => `<p><b>${html(f.title)}</b> ${html(f.detail)}</p>`).join('\n')}${p.error ? `<p><b>did not load</b> ${html(p.error)}</p>` : ''}
<div>${Object.entries(p.shots ?? {}).map(([name, src]) => `<figure><figcaption>${html(name)}</figcaption><a href="${html(src)}"><img loading="lazy" src="${html(src)}" alt="${html(`${p.route}, ${name}`)}"></a></figure>`).join('')}</div></section>`);
  return `<!doctype html><html lang="en"><meta charset="utf-8"><title>UX gallery</title>
<style>body{font:14px/1.5 system-ui;margin:24px;color:#1c2126;background:#f4f5f7}section{margin:0 0 32px}h2{font-size:15px;margin:0}p{margin:2px 0;color:#a32020}div{display:flex;gap:16px;align-items:flex-start;margin-top:8px}figure{margin:0}figcaption{color:#555}img{height:520px;max-width:560px;object-fit:contain;object-position:top left;border:1px solid #ccd;background:#fff}</style>
<h1>UX gallery</h1><div>${html(report.base)} · ${html(report.generated)} · ${report.pages.length} pages, the ones with findings first</div>
${rows.join('\n')}</html>
`;
}
