// What one console page is, as facts a rule can judge: run inside the page (Playwright's
// page.evaluate), so it must stay self-contained — no imports, no closures over module state.
// It reads the DOM as a person meets it: only what is rendered and visible counts.

/** @returns {object} the page's facts (see rules.mjs for what each one means). */
export function collectFacts() {
  const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const squash = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const accName = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return squash(aria);
    const by = el.getAttribute('aria-labelledby');
    if (by) return squash(by.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? '').join(' '));
    if (el.id) {
      const forLabel = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (forLabel) return squash(forLabel.textContent);
    }
    const wrap = el.closest('label');
    if (wrap && wrap !== el) return squash(wrap.textContent);
    const text = squash(el.textContent);
    if (text) return text;
    const img = el.querySelector('img[alt], svg[aria-label]');
    if (img) return squash(img.getAttribute('alt') || img.getAttribute('aria-label'));
    return squash(el.getAttribute('title') || el.getAttribute('placeholder') || '');
  };
  const main = document.querySelector('#main') || document.querySelector('main') || document.body;
  const dock = document.querySelector('[data-assist-dock]');
  const inPage = (el) => main.contains(el) && !(dock && dock.contains(el));

  const headings = [...main.querySelectorAll('h1, h2, h3, h4, h5, h6')].filter((h) => inPage(h) && visible(h))
    .map((h) => ({ level: Number(h.tagName[1]), text: squash(h.textContent).slice(0, 120) }));

  const controlSel = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=tab], [role=radio], [role=checkbox], [role=switch], [role=combobox]';
  const controls = [...document.querySelectorAll(controlSel)].filter((el) => inPage(el) && (visible(el) || el.matches('input[type=radio], input[type=checkbox]')));
  const unnamed = [];
  const radios = [];
  let external = 0;
  for (const el of controls) {
    const name = accName(el);
    // A control outside the tab order (a number input's stepper buttons) is reached by its field's keys, not by name.
    if (!name && el.getAttribute('tabindex') !== '-1') unnamed.push({ tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || el.getAttribute('role') || '', html: el.outerHTML.slice(0, 160) });
    if (el.matches('input[type=radio], [role=radio]')) {
      const box = el.closest('[role=radiogroup], .mantine-SegmentedControl-root');
      const group = el.getAttribute('name') || box?.id || '';
      radios.push({ group, name, groupLabel: squash(box?.getAttribute('aria-label') || '') });
    }
    if (el.matches('a[href]')) {
      const href = el.getAttribute('href') || '';
      if (/^https?:\/\//.test(href) && !href.startsWith(location.origin)) external += 1;
    }
  }

  // Where text is drawn, not just what it says. `crushed`: a word stacked a letter or two per line because its column
  // lost its width. `spill`: text drawn past the right edge of its own bordered box, with nothing between that clips
  // or scrolls it. The page itself does not scroll sideways in either case, so `scroll.width` cannot see them.
  const crushed = [];
  const spill = [];
  const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const el = node.parentElement;
    const said = squash(node.data);
    if (said.length < 4 || !inPage(el) || !visible(el) || el.closest('svg, .xterm')) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const rects = [...range.getClientRects()].filter((r) => r.width > 1);
    if (!rects.length) continue;
    const lines = new Set(rects.map((r) => Math.round(r.top))).size;
    if (lines >= 4 && said.length / lines < 3 && lines > said.split(' ').length) crushed.push({ text: said.slice(0, 60), lines });
    for (let box = el; box && box !== main; box = box.parentElement) {
      const css = getComputedStyle(box);
      if (css.overflowX !== 'visible') break;
      if (parseFloat(css.borderLeftWidth) > 0 && parseFloat(css.borderRightWidth) > 0) {
        const past = Math.round(Math.max(...rects.map((r) => r.right)) - box.getBoundingClientRect().right);
        if (past > 2) spill.push({ text: said.slice(0, 60), px: past });
        break;
      }
    }
  }

  // Where the page puts its parts, for layoutFindings to compare with the other pages. The header is the app's own
  // marker (data-page-header), so a page without one gives no gap.
  const px = (n) => Math.round(parseFloat(n) || 0);
  const shown = (el) => el.getClientRects().length > 0 && el.getBoundingClientRect().height > 0;
  const title = [...main.querySelectorAll('h1')].find((h) => inPage(h) && visible(h));
  const top = main.querySelector('[data-page-header]');
  let after = top;
  while (after && after !== main && !(after !== top && shown(after) && !after.contains(top))) after = after.nextElementSibling ?? after.parentElement;
  const layout = {
    h1_size: title ? px(getComputedStyle(title).fontSize) : null,
    h1_left: title ? px(title.getBoundingClientRect().left - main.getBoundingClientRect().left - px(getComputedStyle(main).paddingLeft)) : null,
    header_gap: after && after !== main ? px(after.getBoundingClientRect().top - top.getBoundingClientRect().bottom) : null,
    h2_sizes: [...new Set([...main.querySelectorAll('h2')].filter((h) => inPage(h) && visible(h)).map((h) => px(getComputedStyle(h).fontSize)))],
  };

  const skeletons = [...main.querySelectorAll('.mantine-Skeleton-root')].filter((s) => inPage(s) && visible(s)).length;
  const text = squash(main.innerText || '');
  // components/ErrorBoundary.tsx draws this banner in place of a page that threw.
  const boundary = /this page could not be drawn/i.test(text);
  const doc = document.documentElement;
  return {
    route: location.pathname + location.search,
    title: document.title,
    headings,
    crumbs: [...main.querySelectorAll('.mantine-Breadcrumbs-root a, .mantine-Breadcrumbs-root span, .mantine-Breadcrumbs-root p')].filter(inPage).map((c) => squash(c.textContent)).filter(Boolean).slice(0, 6),
    h1: headings.filter((h) => h.level === 1).map((h) => h.text),
    controls: { total: controls.length, unnamed: unnamed.slice(0, 12), unnamedCount: unnamed.length, radios, external },
    mains: [...document.querySelectorAll('main, [role=main]')].filter(visible).length,
    images_no_alt: [...main.querySelectorAll('img:not([alt])')].filter((i) => inPage(i) && visible(i)).length,
    scroll: { height: doc.scrollHeight, viewport: innerHeight, width: doc.scrollWidth, viewportWidth: doc.clientWidth },
    layout,
    text: { crushed: crushed.slice(0, 12), crushedCount: crushed.length, spill: spill.slice(0, 12), spillCount: spill.length },
    skeletons,
    boundary,
    textLength: text.length,
  };
}
