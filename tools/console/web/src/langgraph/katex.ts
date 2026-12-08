// KaTeX, loaded only when a message holds math (ChatMarkdown imports this module dynamically), with its
// stylesheet and fonts bundled by Vite beside it: nothing comes from a CDN, so the console's CSP
// (`font-src 'self' data:`) holds. A formula KaTeX cannot parse is shown as its source in the error colour
// rather than throwing; `trust` stays off, so no \href or \htmlClass reaches the page.
import 'katex/dist/katex.min.css';
import katex from 'katex';

export function renderMath(tex: string, display: boolean): string {
  return katex.renderToString(tex, { displayMode: display, throwOnError: false, output: 'htmlAndMathml', strict: 'ignore' });
}
