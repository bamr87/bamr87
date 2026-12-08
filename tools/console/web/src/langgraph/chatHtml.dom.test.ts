// @vitest-environment jsdom
// The chat's Markdown pipeline end to end (chatHtml.ts), with the real KaTeX and highlight.js modules the page
// loads lazily: what a model writes cannot carry a script or a handler, links route the console's way, code
// blocks get a language header and a Copy button (highlighted once the highlighter is there), and math is
// rendered by KaTeX once it is there — shown as typed until then.
import { describe, expect, it } from 'vitest';
import { chatHtml, type RichModules } from './chatHtml';
import { highlight } from './highlight';
import { renderMath } from './katex';

const CLS = { code: 'code', codeHead: 'head', copy: 'copy' };
const none: RichModules = { math: null, code: null };
const rich: RichModules = { math: { renderMath }, code: { highlight } };

const dom = (html: string) => {
  const box = document.createElement('div');
  box.innerHTML = html;
  return box;
};

describe('chatHtml', () => {
  it('drops what could run', () => {
    const out = dom(chatHtml('Hi <script>alert(1)</script><img src=x onerror="alert(2)"> [x](javascript:alert(3))', rich, CLS));
    expect(out.querySelector('script')).toBeNull();
    expect(out.querySelector('img')?.getAttribute('onerror')).toBeNull();
    expect(out.querySelector('a')?.getAttribute('href') ?? '').not.toContain('javascript:');
  });
  it('routes a path on this site in-app and opens anything else in a new tab', () => {
    const out = dom(chatHtml('[loops](/loops) and [GitHub](https://github.com)', none, CLS));
    const [inApp, away] = Array.from(out.querySelectorAll('a'));
    expect(inApp.getAttribute('data-internal')).toBe('/loops');
    expect(away.getAttribute('target')).toBe('_blank');
    expect(away.getAttribute('rel')).toBe('noopener noreferrer');
  });
  it('gives a code block a header with its language and a Copy button, plain until the highlighter loads', () => {
    const out = dom(chatHtml('```yaml\nkey: value\n```', none, CLS));
    const block = out.querySelector('[data-code-block]');
    expect(block?.className).toBe('code');
    expect(block?.querySelector('.head span')?.textContent).toBe('yaml');
    expect(block?.querySelector('button[data-copy-code]')?.textContent).toBe('Copy');
    expect(block?.querySelector('pre code')?.textContent).toBe('key: value\n');
    expect(block?.querySelector('.hljs-attr')).toBeNull();
  });
  it('highlights a known language, escaping the code, and leaves an unknown one plain', () => {
    const out = dom(chatHtml('```ts\nconst a = "<b>";\n```\n\n```cobol\nDISPLAY X.\n```', rich, CLS));
    const [ts, cobol] = Array.from(out.querySelectorAll('pre code'));
    expect(ts.classList.contains('hljs')).toBe(true);
    expect(ts.querySelector('.hljs-keyword')?.textContent).toBe('const');
    expect(ts.querySelector('b')).toBeNull();
    expect(ts.textContent).toBe('const a = "<b>";\n');
    expect(cobol.classList.contains('hljs')).toBe(false);
    expect(out.querySelectorAll('.head span')[1].textContent).toBe('cobol');
  });
  it('shows math as typed until KaTeX loads, then renders it', () => {
    const plain = dom(chatHtml('Area $\\pi r^2$', none, CLS));
    expect(plain.querySelector('[data-math]')?.textContent).toBe('\\pi r^2');
    expect(plain.querySelector('[data-math]')?.hasAttribute('data-rendered')).toBe(false);
    const out = dom(chatHtml('Area $\\pi r^2$\n\n$$\n\\frac{a}{b}\n$$', rich, CLS));
    expect(out.querySelector('[data-math="inline"] .katex')).not.toBeNull();
    expect(out.querySelector('[data-math="display"] .katex-display')).not.toBeNull();
  });
  it('shows a formula KaTeX cannot parse as its source instead of failing the message', () => {
    const out = dom(chatHtml('$\\notacommand{x}$', rich, CLS));
    expect(out.querySelector('[data-math]')?.textContent).toContain('notacommand');
  });
});
