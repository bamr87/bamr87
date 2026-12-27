// A recorded terminal: xterm.js, already the console's own terminal, fed the demo's recording instead
// of a live program. It opens on the finished screen and types it again on Play. In a chunk of its
// own, because xterm.js is heavy and a picture scene does not need it.
import '@xterm/xterm/css/xterm.css';
import { useEffect, useRef } from 'react';
import { useComputedColorScheme } from '@mantine/core';
import { Terminal, type ITheme } from '@xterm/xterm';
import { COLS, script, type Screen } from './demoView';
import classes from './Demo.module.css';

const MAX_ROWS = 30;
/** Clears the terminal in its turn: `reset()` would act before the writes xterm still has queued. */
const CLEAR = '\x1bc';
/** A monospace cell is about this much of its font size, so the recording's width fits the page's. */
const CELL = 0.605;

function themeOf(el: Element): ITheme {
  const css = getComputedStyle(el);
  const v = (name: string) => css.getPropertyValue(name).trim();
  const [bg, ink, dim] = [v('--page'), v('--ink'), v('--ink-2')];
  return {
    background: bg,
    foreground: ink,
    cursor: bg,
    cursorAccent: bg,
    selectionBackground: `${v('--accent')}55`,
    black: ink,
    brightBlack: dim,
    white: ink,
    brightWhite: ink,
    red: v('--critical'),
    brightRed: v('--critical'),
    green: v('--good'),
    brightGreen: v('--good'),
    yellow: v('--warning'),
    brightYellow: v('--warning'),
    blue: v('--series-1'),
    brightBlue: v('--series-1'),
    magenta: v('--series-2'),
    brightMagenta: v('--series-2'),
    cyan: v('--accent'),
    brightCyan: v('--accent'),
  };
}

const rowsOf = (screens: Screen[]): number =>
  screens.reduce(
    (n, s) =>
      n +
      [`$ ${s.cmd}`, s.text]
        .join('\n')
        .split('\n')
        .reduce((m, l) => m + Math.max(1, Math.ceil(l.length / COLS)), 0) +
      (s.cut ? 1 : 0),
    1
  );

export default function DemoTerminal({
  screens,
  width,
  playing,
  onDone,
}: {
  screens: Screen[];
  width: number;
  playing: boolean;
  onDone: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const term = useRef<Terminal | null>(null);
  const ended = useRef(false); // a replay reached its end, so the finished screen is already there
  const done = useRef(onDone);
  done.current = onDone;
  const scheme = useComputedColorScheme('light');
  const fontSize = Math.max(10, Math.min(13, Math.floor((10 * (width - 24)) / (COLS * CELL)) / 10));

  useEffect(() => {
    const el = host.current;
    if (!el) return undefined;
    const t = new Terminal({
      cols: COLS,
      rows: Math.min(MAX_ROWS, rowsOf(screens)),
      fontSize,
      lineHeight: 1.15,
      disableStdin: true,
      scrollback: 500,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      theme: themeOf(el),
    });
    t.open(el);
    // Nothing can be typed here, so the hidden input xterm listens on is no stop for the keyboard.
    if (t.textarea) {
      t.textarea.tabIndex = -1;
      t.textarea.setAttribute('aria-hidden', 'true');
    }
    term.current = t;
    ended.current = false;
    return () => {
      term.current = null;
      t.dispose();
    };
  }, [screens, fontSize, scheme]);

  useEffect(() => {
    const t = term.current;
    if (!t) return undefined;
    if (!playing && ended.current) {
      ended.current = false;
      return undefined;
    }
    const events = screens.flatMap(script);
    if (!playing) {
      t.write(CLEAR + events.map((e) => e.data).join(''), () => t.scrollToTop());
      return undefined;
    }
    t.write(CLEAR);
    ended.current = false;
    let timer = 0;
    let live = true;
    const next = (i: number) => {
      if (i === events.length) {
        t.write('', () => {
          if (!live) return;
          ended.current = true;
          done.current();
        });
        return undefined;
      }
      timer = window.setTimeout(() => {
        t.write(events[i].data);
        next(i + 1);
      }, events[i].wait);
      return undefined;
    };
    next(0);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [screens, playing, fontSize, scheme]);

  return (
    <div
      ref={host}
      role="img"
      aria-label={`Terminal recording of: ${screens.map((s) => s.cmd).join('; ')}. Choose Text to read it.`}
      className={classes.terminal}
      data-demo-terminal={playing ? 'playing' : 'still'}
    />
  );
}
