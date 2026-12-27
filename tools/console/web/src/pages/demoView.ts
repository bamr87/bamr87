// The Demo page's model: the committed recording (_data/demo.json, written by tools/demo.py) as one
// walk with stops. The story's scenes come first, chapter by chapter; every other screen the run
// walked follows, so nothing in the recording is out of reach. Pure (demoView.test.ts).

export interface DemoShot {
  viewport: string;
  name: string;
  file: string;
  width: number;
  height: number;
}
export interface DemoProof {
  ok: boolean;
  commit: string;
  at: string;
  /** A test: what was run and the end of what it printed. */
  cmd?: string;
  ms?: number;
  tail?: string[];
  /** A scenario: what was walked and what it showed. */
  title?: string;
  steps?: number;
  viewports?: { name: string; ok: boolean; error: string }[];
  error?: string;
  shots?: DemoShot[];
}
export interface DemoRun {
  kind: 'run';
  cmd: string;
  ok: boolean;
  error: string;
  exit: number;
  ms: number;
  text: string;
  lines_cut: number;
  cast: string;
}
export type DemoStep = DemoRun | { kind: 'scenario' | 'test'; proof: string };
export interface DemoScene {
  id: string;
  title: string;
  say: string;
  features: string[];
  foundations: string[];
  recorded: boolean;
  ok?: boolean;
  commit?: string;
  at?: string;
  steps: DemoStep[];
}
export interface DemoFoundation {
  id: string;
  title: string;
  summary: string;
  paths: string[];
  docs: string | null;
  needs: string[];
  scenes: string[];
}
export interface DemoFeature {
  id: string;
  title: string;
  surface: string;
  link: string | null;
  docs: string | null;
  level: 'seen' | 'run' | 'tested';
  ok: boolean;
  scenes: string[];
  proofs: string[];
}
interface Count {
  total: number;
  ok: number;
}
export interface DemoDoc {
  schema: string;
  repo: string;
  title: string;
  summary: string;
  manifest: string;
  tour: string;
  media: string;
  recorded: {
    at: string;
    commit: string;
    seconds: number;
    sandbox: Record<string, string>;
  };
  foundations: DemoFoundation[];
  chapters: { id: string; title: string; summary: string; scenes: DemoScene[] }[];
  /** The walks that are in no scene; `id` is the address each has on the site. */
  others: { id: string; proof: string; title: string; features: string[] }[];
  features: DemoFeature[];
  proofs: Record<string, DemoProof>;
  totals: {
    scenes: Count;
    foundations: number;
    features: Count & Record<DemoFeature['level'], number>;
    commands: Count;
    scenarios: Count;
    tests: Count;
    pictures: number;
  };
}

/** One command as a terminal shows it. A test is a command whose last lines were kept. */
export interface Screen {
  cmd: string;
  text: string;
  cut: number;
  ms: number;
  ok: boolean;
  error: string;
  /** What it printed, when. Null when only the text was kept. */
  events: [number, string][] | null;
}
/** One walk through the app, as pictures. */
export interface Walk {
  id: string;
  title: string;
  ok: boolean;
  steps: number;
  problems: string[];
  views: { viewport: string; shots: DemoShot[] }[];
}
export interface Stop {
  id: string;
  title: string;
  say: string;
  ok: boolean;
  recorded: boolean;
  features: string[];
  foundations: string[];
  screens: Screen[];
  walks: Walk[];
}
export interface Chapter {
  id: string;
  title: string;
  summary: string;
  stops: Stop[];
}

export const COLS = 110;

/** The events of an asciicast v2 recording: a header line, then one JSON array per event. */
export function castEvents(cast: string): [number, string][] {
  return cast
    .split('\n')
    .slice(1)
    .filter(Boolean)
    .map((line) => JSON.parse(line) as [number, string, string])
    .filter(([, kind]) => kind === 'o')
    .map(([t, , data]) => [t, data]);
}

const VIEWPORTS = ['desktop', 'tablet', 'mobile'];
const order = (v: string) => (VIEWPORTS.indexOf(v) + 1 || VIEWPORTS.length + 1) - 1;

function walkOf(id: string, p: DemoProof): Walk {
  const names = [...new Set((p.shots ?? []).map((s) => s.viewport))].sort(
    (a, b) => order(a) - order(b)
  );
  return {
    id,
    title: p.title || id,
    ok: p.ok,
    steps: p.steps ?? 0,
    problems: [
      ...(p.error ? [p.error] : []),
      ...(p.viewports ?? []).filter((v) => !v.ok).map((v) => `${v.name}: ${v.error}`),
    ],
    views: names.map((viewport) => ({
      viewport,
      shots: (p.shots ?? []).filter((s) => s.viewport === viewport),
    })),
  };
}

function stopOf(s: DemoScene, proofs: DemoDoc['proofs']): Stop {
  const screens: Screen[] = [];
  const walks: Walk[] = [];
  for (const x of s.steps) {
    if (x.kind === 'run') {
      const { cmd, text, lines_cut: cut, ms, ok, error } = x;
      screens.push({ cmd, text, cut, ms, ok, error, events: castEvents(x.cast) });
      continue;
    }
    const p = proofs[x.proof];
    if (!p) continue;
    const id = x.proof.slice(x.proof.indexOf(':') + 1);
    if (x.kind === 'scenario') walks.push(walkOf(id, p));
    else
      screens.push({
        cmd: p.cmd ?? id,
        text: (p.tail ?? []).join('\n'),
        cut: 0,
        ms: p.ms ?? 0,
        ok: p.ok,
        error: p.ok ? '' : 'the test failed',
        events: null,
      });
  }
  return {
    id: s.id,
    title: s.title,
    say: s.say,
    ok: s.ok ?? false,
    recorded: s.recorded,
    features: s.features,
    foundations: s.foundations,
    screens,
    walks,
  };
}

/** The whole walk: the story, then every other screen. A stop's id is its address (/demo/<id>). */
export function chaptersOf(d: DemoDoc): Chapter[] {
  const story = d.chapters.map((c) => ({ ...c, stops: c.scenes.map((s) => stopOf(s, d.proofs)) }));
  const titles = new Map(d.features.map((f) => [f.id, f.title.replace(/\.$/, '')]));
  const rest = d.others.map((o): Stop => {
    const p = d.proofs[o.proof];
    return {
      id: o.id,
      title: o.title,
      say: o.features.map((id) => `${titles.get(id)}.`).join(' '),
      ok: p.ok,
      recorded: true,
      features: o.features,
      foundations: [],
      screens: [],
      walks: [walkOf(o.proof.slice(9), p)],
    };
  });
  if (!rest.length) return story;
  const more = {
    id: 'every-other-screen',
    title: 'Every other screen',
    summary: 'The rest of the features with something to see, each walked by its own scenario.',
    stops: rest,
  };
  return [...story, more];
}

/** Where a proof can be watched: the stop that shows its walk. */
export function stopFor(chapters: Chapter[], proof: string): string | null {
  if (!proof.startsWith('scenario:')) return null;
  const id = proof.slice(9);
  return chapters.flatMap((c) => c.stops).find((s) => s.walks.some((w) => w.id === id))?.id ?? null;
}

/** How a screen is typed and printed: the keystrokes of its command, then its output, with the wait before each. */
export function script(s: Screen): { wait: number; data: string }[] {
  const crlf = (t: string) => t.replace(/\r?\n/g, '\r\n');
  const chars = [...s.cmd];
  const size = Math.max(1, Math.ceil(chars.length / 40)); // a long command is typed in bigger bites, so none takes over a second
  const typed: { wait: number; data: string }[] = [{ wait: 200, data: '\x1b[1;32m$\x1b[0m ' }];
  for (let i = 0; i < chars.length; i += size)
    typed.push({ wait: 24, data: crlf(chars.slice(i, i + size).join('')) });
  typed.push({ wait: 260, data: '\r\n' });
  let last = 0;
  const events = s.events ?? [[0.4, `${crlf(s.text)}\r\n`] as [number, string]];
  for (const [t, data] of events) {
    typed.push({ wait: Math.max(0, (t - last) * 1000), data });
    last = t;
  }
  // A program that was cut, or that ends without a newline, leaves the prompt a line of its own.
  if (!/\n[^\n\S]*(\x1b\[[0-9;]*m)*$/.test(events.at(-1)?.[1] ?? '\n'))
    typed.push({ wait: 0, data: '\r\n' });
  if (s.cut) typed.push({ wait: 0, data: `\x1b[2m… ${s.cut} more lines\x1b[0m\r\n` });
  return typed;
}
