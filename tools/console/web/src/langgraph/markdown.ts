// The chat's Markdown parser: the console's marked (GFM) on its own instance, plus a small math tokenizer.
// Math is not rendered here: `$…$`, `\(…\)`, `$$…$$` and `\[…\]` become a placeholder element holding the TeX
// as text (`data-math`), which survives DOMPurify untouched, and ChatMarkdown hands each one to KaTeX once that
// chunk has loaded. So KaTeX stays out of the console's main bundle, and until it arrives the TeX shows as typed.
//
// The rules follow the usual Markdown-math convention (and marked-katex-extension's): an inline `$` opens only
// before a non-space and closes only after one, never before a digit, so "$5 and $10" stays a price.
import { Marked, type TokenizerAndRendererExtension, type Tokens } from 'marked';

const escapeHtml = (s: string) =>
  s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const BLOCK_RULES = [/^ {0,3}\$\$([\s\S]+?)\$\$[ \t]*(?:\n+|$)/, /^ {0,3}\\\[([\s\S]+?)\\\][ \t]*(?:\n+|$)/];
const INLINE_RULES: [RegExp, 'inline' | 'display'][] = [
  [/^\$\$((?:\\[\s\S]|[^\\$])+?)\$\$/, 'display'],
  [/^\\\[([\s\S]+?)\\\]/, 'display'],
  [/^\\\(([\s\S]+?)\\\)/, 'inline'],
  [/^\$(?![\s$])((?:\\[\s\S]|[^\\\n$])+?)(?<!\s)\$(?!\d)/, 'inline'],
];

const placeholder = (tag: 'div' | 'span', mode: 'inline' | 'display', tex: string) =>
  `<${tag} data-math="${mode}">${escapeHtml(tex.trim())}</${tag}>`;

const mathBlock: TokenizerAndRendererExtension = {
  name: 'mathBlock',
  level: 'block',
  // Only at the start of a line: a block start in the middle of a paragraph would cut the paragraph there.
  start(src) {
    const m = /(^|\n) {0,3}(\$\$|\\\[)/.exec(src);
    return m ? m.index + m[1].length : undefined;
  },
  tokenizer(src): Tokens.Generic | undefined {
    for (const rule of BLOCK_RULES) {
      const m = rule.exec(src);
      if (m) return { type: 'mathBlock', raw: m[0], text: m[1] };
    }
    return undefined;
  },
  renderer: (token) => `${placeholder('div', 'display', String(token.text))}\n`,
};

const mathInline: TokenizerAndRendererExtension = {
  name: 'mathInline',
  level: 'inline',
  start(src) {
    const i = src.search(/\$|\\\(|\\\[/);
    return i < 0 ? undefined : i;
  },
  tokenizer(src): Tokens.Generic | undefined {
    for (const [rule, mode] of INLINE_RULES) {
      const m = rule.exec(src);
      if (m) return { type: 'mathInline', raw: m[0], text: m[1], mode };
    }
    return undefined;
  },
  renderer: (token) => placeholder('span', token.mode === 'display' ? 'display' : 'inline', String(token.text)),
};

const chatMarked = new Marked({ gfm: true, async: false }, { extensions: [mathBlock, mathInline] });

/** Markdown → HTML (not yet sanitized): GFM, with math as `data-math` placeholders. */
export function markdownToHtml(source: string): string {
  return chatMarked.parse(source, { async: false });
}
