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
    skeletons,
    boundary,
    textLength: text.length,
  };
}
