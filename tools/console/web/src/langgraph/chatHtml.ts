// The chat's Markdown as safe HTML (ChatMarkdown renders it): marked with the math placeholders (markdown.ts),
// cleaned by DOMPurify, then finished on the cleaned tree — links routed the way components/Markdown routes them,
// each math placeholder handed to KaTeX and each code block to highlight.js when those have loaded, and every
// code block given a header with its language and a Copy button. What is added after DOMPurify is the page's own
// markup or the two libraries' output (hljs escapes the code it wraps; KaTeX builds its own, `trust` off).
//
// React-free and DOM-only, so chatHtml.dom.test.ts can hold the whole pipeline.
import DOMPurify from 'dompurify';
import { BASENAME } from '../api/backend';
import { markdownToHtml } from './markdown';

export interface RichModules {
  math: { renderMath: (tex: string, display: boolean) => string } | null;
  code: { highlight: (code: string, language: string) => string | null } | null;
}

/** The class names the generated code-block markup carries (ChatMarkdown.module.css). */
export interface CodeClasses {
  code: string;
  codeHead: string;
  copy: string;
}

const internal = (href: string) => href.startsWith('/') && !href.startsWith('//');

export function chatHtml(source: string, { math, code }: RichModules, cls: CodeClasses): string {
  const doc = new DOMParser().parseFromString(DOMPurify.sanitize(markdownToHtml(source)), 'text/html');
  doc.querySelectorAll('a[href]').forEach((a) => {
    const href = a.getAttribute('href') ?? '';
    if (internal(href)) {
      a.setAttribute('href', `${BASENAME}${href}`);
      a.setAttribute('data-internal', href);
    } else if (!href.startsWith('#')) {
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    }
  });
  if (math) {
    doc.querySelectorAll('[data-math]').forEach((el) => {
      el.innerHTML = math.renderMath(el.textContent ?? '', el.getAttribute('data-math') === 'display');
      el.setAttribute('data-rendered', '');
    });
  }
  doc.querySelectorAll('pre > code').forEach((el) => {
    const pre = el.parentElement;
    if (!pre) return;
    const language = /(?:^|\s)language-([\w+#.-]+)/.exec(el.className)?.[1]?.toLowerCase() ?? '';
    const lit = code && language ? code.highlight(el.textContent ?? '', language) : null;
    if (lit !== null) {
      el.innerHTML = lit;
      el.classList.add('hljs');
    }
    const box = doc.createElement('div');
    box.className = cls.code;
    box.setAttribute('data-code-block', '');
    const head = doc.createElement('div');
    head.className = cls.codeHead;
    const label = doc.createElement('span');
    label.textContent = language || 'text';
    const copy = doc.createElement('button');
    copy.type = 'button';
    copy.className = cls.copy;
    copy.textContent = 'Copy';
    copy.setAttribute('data-copy-code', '');
    copy.setAttribute('aria-label', `Copy the ${language || 'text'} code`);
    head.append(label, copy);
    pre.replaceWith(box);
    box.append(head, pre);
  });
  return doc.body.innerHTML;
}
