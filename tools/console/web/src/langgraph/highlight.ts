// highlight.js, loaded only when a message holds a fenced code block (ChatMarkdown imports this module
// dynamically): the core and the handful of languages the fleet's answers use, so the console's main bundle
// carries none of it. Its output is the escaped code wrapped in `hljs-*` spans, which ChatMarkdown.module.css
// colours from the console's ANSI roles.
import hljs from 'highlight.js/lib/core';
import bash from 'highlight.js/lib/languages/bash';
import ini from 'highlight.js/lib/languages/ini';
import javascript from 'highlight.js/lib/languages/javascript';
import json from 'highlight.js/lib/languages/json';
import markdown from 'highlight.js/lib/languages/markdown';
import python from 'highlight.js/lib/languages/python';
import sql from 'highlight.js/lib/languages/sql';
import typescript from 'highlight.js/lib/languages/typescript';
import yaml from 'highlight.js/lib/languages/yaml';

hljs.registerLanguage('bash', bash); // also sh, zsh
hljs.registerLanguage('ini', ini); // also toml
hljs.registerLanguage('javascript', javascript); // also js, jsx
hljs.registerLanguage('json', json);
hljs.registerLanguage('markdown', markdown); // also md
hljs.registerLanguage('python', python); // also py
hljs.registerLanguage('sql', sql);
hljs.registerLanguage('typescript', typescript); // also ts, tsx
hljs.registerLanguage('yaml', yaml); // also yml
hljs.registerAliases(['shell', 'console'], { languageName: 'bash' });

/** The code as highlighted HTML, or null for a language not loaded (it stays plain). */
export function highlight(code: string, language: string): string | null {
  return hljs.getLanguage(language) ? hljs.highlight(code, { language, ignoreIllegals: true }).value : null;
}
