import { describe, expect, it } from 'vitest';
import { castEvents, chaptersOf, script, stopFor, type DemoDoc, type Screen } from './demoView';

const shot = (viewport: string) => ({
  viewport,
  name: 'a',
  file: `${viewport}.webp`,
  width: 1,
  height: 1,
});
const doc = {
  chapters: [
    {
      id: 'one',
      title: 'One',
      summary: '',
      scenes: [
        {
          id: 'greet',
          title: 'Greets',
          say: 'Look.',
          features: ['APP-1'],
          foundations: [],
          recorded: true,
          ok: true,
          steps: [
            {
              kind: 'run',
              cmd: 'echo hi',
              ok: true,
              error: '',
              exit: 0,
              ms: 1,
              text: 'hi',
              lines_cut: 0,
              cast: '{"version":2}\n[0.1,"o","hi\\r\\n"]\n[0.2,"i","x"]\n',
            },
            { kind: 'test', proof: 'test:t.py' },
            { kind: 'scenario', proof: 'scenario:home' },
          ],
        },
        {
          id: 'late',
          title: 'Late',
          say: '',
          features: [],
          foundations: [],
          recorded: false,
          steps: [],
        },
      ],
    },
  ],
  others: [
    { id: 'table', proof: 'scenario:table', title: 'Table', features: ['APP-2'] },
    { id: 'walk-greet', proof: 'scenario:greet', title: 'Same id as a scene', features: [] },
  ],
  features: [{ id: 'APP-2', title: 'Has a table.', proofs: ['scenario:table'], scenes: [] }],
  proofs: {
    'scenario:home': { ok: true, title: 'Home', shots: [shot('mobile'), shot('desktop')] },
    'scenario:table': {
      ok: false,
      title: 'Table',
      error: '',
      viewports: [{ name: 'mobile', ok: false, error: 'no table' }],
      shots: [],
    },
    'scenario:greet': { ok: true, title: 'Same id as a scene' },
    'test:t.py': { ok: true, cmd: 'python3 t.py', tail: ['OK'], ms: 5 },
  },
} as unknown as DemoDoc;

describe('the walk', () => {
  const chapters = chaptersOf(doc);
  it('tells the story first and then every other screen, each once', () => {
    expect(chapters.map((c) => c.stops.map((s) => s.id))).toEqual([
      ['greet', 'late'],
      ['table', 'walk-greet'],
    ]);
  });
  it('puts commands and tests on the terminal, and orders the viewports', () => {
    const [greet] = chapters[0].stops;
    expect(greet.screens.map((s) => [s.cmd, s.text])).toEqual([
      ['echo hi', 'hi'],
      ['python3 t.py', 'OK'],
    ]);
    expect(greet.walks[0].views.map((v) => v.viewport)).toEqual(['desktop', 'mobile']);
  });
  it('says what a walk without a scene shows, and what went wrong', () => {
    const [table] = chapters[1].stops;
    expect([table.say, table.ok, table.walks[0].problems]).toEqual([
      'Has a table.',
      false,
      ['mobile: no table'],
    ]);
  });
  it('finds where a proof can be watched', () => {
    expect(stopFor(chapters, 'scenario:home')).toBe('greet');
    expect(stopFor(chapters, 'scenario:greet')).toBe('walk-greet');
    expect(stopFor(chapters, 'test:t.py')).toBeNull();
  });
});

describe('a screen', () => {
  const screen = (over: Partial<Screen>): Screen => ({
    cmd: 'ls',
    text: 'a\nb',
    cut: 0,
    ms: 1,
    ok: true,
    error: '',
    events: null,
    ...over,
  });
  const printed = (s: Screen) =>
    script(s)
      .map((x) => x.data)
      .join('')
      .replace(/\x1b\[[0-9;]*m/g, '');
  it('reads only what was printed from the recording', () => {
    expect(castEvents('{"version":2}\n[0.1,"o","hi"]\n[0.2,"i","x"]\n')).toEqual([[0.1, 'hi']]);
  });
  it('types the command, prints the output and ends on a line of its own', () => {
    expect(printed(screen({}))).toBe('$ ls\r\na\r\nb\r\n');
    expect(printed(screen({ events: [[0, 'no newline']] }))).toBe('$ ls\r\nno newline\r\n');
    expect(printed(screen({ events: [[0, '\x1b[31mred\r\n\x1b[0m']], cut: 3 }))).toBe(
      '$ ls\r\nred\r\n… 3 more lines\r\n'
    );
  });
  it('types a long command in about a second', () => {
    const typing = script(screen({ cmd: 'x'.repeat(5000), events: [] })).reduce(
      (ms, x) => ms + x.wait,
      0
    );
    expect(typing).toBeLessThan(1600);
  });
});
