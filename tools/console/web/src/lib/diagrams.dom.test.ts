// @vitest-environment jsdom
// A ```mermaid block becomes a drawing with its source under it; one Mermaid cannot read stays text, and
// nothing executable comes through.
import { expect, it, vi } from 'vitest';
import { drawDiagrams, hasDiagram } from './diagrams';

const page = (source: string) =>
  `<h1>T</h1><pre><code class="language-mermaid">${source}</code></pre><pre><code class="language-sh">ls</code></pre>`;
const parse = (html: string) => new DOMParser().parseFromString(html, 'text/html');

it('draws a diagram and keeps its source', async () => {
  const html = page('flowchart TD\n  a["Registries"] --&gt; b["Gates"]');
  expect(hasDiagram(html)).toBe(true);
  const doc = parse(await drawDiagrams(html, 'x'));
  const svg = doc.querySelector('figure.x > div > svg')!;
  expect(svg.textContent).toContain('Registries');
  expect(svg.getAttribute('role')).toBe('img');
  expect(Number.parseInt((svg as SVGElement).style.minWidth, 10)).toBeGreaterThan(50);
  expect(doc.querySelector('figure details pre')!.textContent).toContain(
    'a["Registries"] --> b["Gates"]'
  );
  expect(doc.querySelector('code.language-sh')!.textContent).toBe('ls');
});

it('leaves what it cannot draw as it was', async () => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  const html = page('flowchart TD\n  a[[[');
  expect(parse(await drawDiagrams(html, 'x')).body.innerHTML).toBe(parse(html).body.innerHTML);
  expect(warn).toHaveBeenCalledOnce();
  warn.mockRestore();
});

it('lets no script or script link through', async () => {
  const source =
    'flowchart TD\n  a["&lt;img src=x onerror=alert(1)&gt;"]\n  click a "javascript:alert(1)"';
  const doc = parse(await drawDiagrams(page(source), 'x'));
  const figure = doc.querySelector('figure.x')!;
  expect(figure.querySelector('script, img, foreignObject, [onerror]')).toBeNull();
  expect([...figure.querySelectorAll('a')].some((a) => /javascript:/i.test(a.outerHTML))).toBe(
    false
  );
});
