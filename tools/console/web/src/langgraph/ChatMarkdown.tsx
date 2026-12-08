// Markdown in the LangGraph chat: the console's own pipeline (marked → DOMPurify, the way components/Markdown
// renders posts), plus what an agent's answer needs — code blocks with a language header, a Copy button and
// highlighting, and math through KaTeX (the HTML itself is built in chatHtml.ts).
//
// highlight.js and KaTeX are each loaded with a dynamic import() the first time a message needs them, so the
// console's main bundle carries neither; until one arrives the code shows plain and the TeX as typed, and the
// message re-renders when it lands.
//
// Links behave as in Markdown.tsx: a path on this site routes in-app under the base path, anything else opens
// in a new tab. One click handler on the container serves the links and every code block's Copy button.
import { memo, useEffect, useMemo, useState, type MouseEvent } from 'react';
import { useNavigate } from 'react-router';
import { Typography } from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { chatHtml } from './chatHtml';
import { errorText, failed } from './notify';
import { hasCodeFence, mayHaveMath } from './util';
import classes from './ChatMarkdown.module.css';

type MathModule = typeof import('./katex');
type CodeModule = typeof import('./highlight');

// One load per page, shared by every message; a module that arrived is handed to later messages at once.
const loaded: { math?: MathModule; code?: CodeModule } = {};
let mathLoad: Promise<MathModule> | null = null;
let codeLoad: Promise<CodeModule> | null = null;
const loadMath = () => (mathLoad ??= import('./katex').then((m) => (loaded.math = m)));
const loadCode = () => (codeLoad ??= import('./highlight').then((m) => (loaded.code = m)));

/** A lazily loaded module, once `wanted`: null until it arrives (or if its chunk fails, when the text stays plain). */
function useLazy<T>(wanted: boolean, have: T | undefined, load: () => Promise<T>, what: string): T | null {
  const [mod, setMod] = useState<T | null>(have ?? null);
  useEffect(() => {
    if (!wanted || mod) return;
    let live = true;
    load().then(
      (m) => { if (live) setMod(m); },
      (e: unknown) => {
        // A chunk that fails to load (a console rebuilt under an open tab) costs only the styling.
        if (live) notifications.show({ id: `chat-${what}`, color: 'yellow', message: `Could not load ${what}: ${errorText(e)}` });
      },
    );
    return () => { live = false; };
  }, [wanted, mod, load, what]);
  return mod;
}

const CODE_CLASSES = { code: classes.code, codeHead: classes.codeHead, copy: classes.copy };

function ChatMarkdownImpl({ source }: { source: string }) {
  const navigate = useNavigate();
  const math = useLazy(mayHaveMath(source), loaded.math, loadMath, 'the math renderer');
  const code = useLazy(hasCodeFence(source), loaded.code, loadCode, 'the code highlighter');
  const html = useMemo(() => chatHtml(source, { math, code }, CODE_CLASSES), [source, math, code]);

  const onClick = (e: MouseEvent<HTMLDivElement>) => {
    const target = e.target;
    if (!(target instanceof Element)) return;
    const copy = target.closest('button[data-copy-code]');
    if (copy) {
      const text = copy.closest('[data-code-block]')?.querySelector('pre code')?.textContent ?? '';
      navigator.clipboard.writeText(text).then(
        () => {
          copy.textContent = 'Copied';
          window.setTimeout(() => { copy.textContent = 'Copy'; }, 2000);
        },
        failed('Could not copy'),
      );
      return;
    }
    const a = target.closest('a[data-internal]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    navigate(a.getAttribute('data-internal') ?? '/');
  };

  return (
    <Typography className={classes.md}>
      {/* eslint-disable-next-line react/no-danger -- sanitized above; hljs and KaTeX output added after */}
      <div onClick={onClick} dangerouslySetInnerHTML={{ __html: html }} />
    </Typography>
  );
}

/** An answer, a description or a tool result rendered as chat Markdown. */
export const ChatMarkdown = memo(ChatMarkdownImpl);
