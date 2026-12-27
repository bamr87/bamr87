// The diagrams of a document: a ```mermaid block, which GitHub draws, drawn here too. Mermaid is a chunk
// of its own, loaded when a page holds a diagram. It draws without a browser's layout and colours itself
// from CSS variables (components/Markdown.module.css), so a theme switch draws nothing again.
import DOMPurify from 'dompurify';

const BLOCK = 'pre > code.language-mermaid';
/** A drawing wider than its page shrinks to this much of its size and then scrolls, so it stays readable. */
const SMALLEST = 0.8;
let drawn = 0;

export const hasDiagram = (html: string): boolean => html.includes('language-mermaid');

/** `html` (already sanitized) with each diagram drawn and its source folded under it. One that cannot be
 *  drawn stays the source it was. */
export async function drawDiagrams(html: string, className: string): Promise<string> {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const { default: mermaid } = await import('mermaid');
  for (const code of doc.querySelectorAll(BLOCK)) {
    let svg: string;
    let width: number;
    try {
      ({ svg, width } = await mermaid.render(`diagram-${++drawn}`, code.textContent ?? '', {
        config: { securityLevel: 'strict' },
      }));
    } catch (e) {
      console.warn('This diagram stays as text:', e);
      continue;
    }
    const figure = doc.createElement('figure');
    figure.className = className;
    const frame = figure.appendChild(doc.createElement('div'));
    frame.innerHTML = DOMPurify.sanitize(svg, {
      USE_PROFILES: { svg: true, svgFilters: true },
      ADD_ATTR: ['role'],
    });
    const picture = frame.querySelector('svg')!;
    picture.style.minWidth = `${Math.round(width * SMALLEST)}px`;
    if (!picture.hasAttribute('aria-labelledby'))
      picture.setAttribute('aria-label', 'Diagram. Its text follows.');
    const source = doc.createElement('details');
    source.append(Object.assign(doc.createElement('summary'), { textContent: 'Diagram as text' }));
    const pre = code.parentElement!;
    pre.replaceWith(figure);
    source.append(pre);
    figure.append(source);
  }
  return doc.body.innerHTML;
}
