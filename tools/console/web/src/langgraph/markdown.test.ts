// The chat's math tokenizer (markdown.ts): which dollars are math and which are prices, both block and inline
// forms, TeX kept as escaped text in a placeholder, and code left alone.
import { describe, expect, it } from 'vitest';
import { markdownToHtml } from './markdown';

describe('markdownToHtml', () => {
  it('turns inline math into an escaped placeholder', () => {
    expect(markdownToHtml('Area is $\\pi r^2$ here.')).toBe('<p>Area is <span data-math="inline">\\pi r^2</span> here.</p>\n');
    expect(markdownToHtml('Also \\(a<b\\).')).toBe('<p>Also <span data-math="inline">a&lt;b</span>.</p>\n');
  });
  it('turns a $$ or \\[ block into a display placeholder', () => {
    expect(markdownToHtml('$$\nE = mc^2\n$$')).toBe('<div data-math="display">E = mc^2</div>\n');
    expect(markdownToHtml('Before\n\n\\[x^2\\]\n\nAfter')).toBe('<p>Before</p>\n<div data-math="display">x^2</div>\n<p>After</p>\n');
    expect(markdownToHtml('Inline display $$x$$ too')).toBe('<p>Inline display <span data-math="display">x</span> too</p>\n');
  });
  it('leaves prices alone', () => {
    expect(markdownToHtml('It costs $5 and $10.')).toBe('<p>It costs $5 and $10.</p>\n');
    expect(markdownToHtml('$ 5 or $x $')).toBe('<p>$ 5 or $x $</p>\n');
  });
  it('leaves code alone', () => {
    expect(markdownToHtml('`$x$`')).toBe('<p><code>$x$</code></p>\n');
    expect(markdownToHtml('```sh\necho $HOME $PATH\n```')).toBe('<pre><code class="language-sh">echo $HOME $PATH\n</code></pre>\n');
  });
  it('is the console\'s GFM otherwise', () => {
    expect(markdownToHtml('| a |\n| - |\n| 1 |')).toContain('<table>');
    expect(markdownToHtml('~~gone~~')).toBe('<p><del>gone</del></p>\n');
  });
});
