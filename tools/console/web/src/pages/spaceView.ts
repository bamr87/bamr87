// The Space map's rules (Space.tsx, SpaceRepo.tsx; docs/SPACE-MAP.md), with no browser in them: how a list of
// files becomes a tree, what a tile is called, how big and what colour it is, which files a finding marks, and
// the text a finding is copied as. The numbers come from GET /api/space; nothing here counts a file a second way.
import type {
  SpaceFileRow,
  SpaceFinding,
  SpaceFleetDoc,
  SpaceItem,
  SpaceKind,
  SpaceKindInfo,
  SpaceKinds,
  SpaceMeasure,
  SpaceRepoFacts,
  SpaceRule,
} from '../api/spaceTypes';

export const MEASURES: { value: SpaceMeasure; label: string }[] = [
  { value: 'bytes', label: 'Size' },
  { value: 'files', label: 'Files' },
  { value: 'lines', label: 'Lines' },
];
export type Colour = 'type' | 'age' | 'review';
export const COLOURS: { value: Colour; label: string }[] = [
  { value: 'type', label: 'Type' },
  { value: 'age', label: 'Last change' },
  { value: 'review', label: 'To review' },
];
export const TABS = ['map', 'review', 'files'] as const;
export type Tab = (typeof TABS)[number];

export const oneOf = <T extends string>(
  all: readonly T[],
  v: string | null | undefined,
  fallback: T
): T => (all.includes(v as T) ? (v as T) : fallback);

/** The theme's roles (theme.ts): five hues checked against each other on every pair, since any two types can touch
 *  in the map. Archives and what no rule recognises are the neutrals. */
export const KIND_COLOR: Record<SpaceKind, string> = {
  docs: 'var(--type-docs)',
  code: 'var(--type-code)',
  image: 'var(--type-image)',
  data: 'var(--type-data)',
  media: 'var(--type-media)',
  binary: 'var(--type-binary)',
  other: 'var(--type-other)',
};

/** How long since the last change, in five steps of one hue: the longest untouched stands out most. */
export const AGES = [
  { id: 0, label: 'under a month', days: 30 },
  { id: 1, label: '1 to 3 months', days: 90 },
  { id: 2, label: '3 months to a year', days: 365 },
  { id: 3, label: '1 to 2 years', days: 730 },
  { id: 4, label: 'over 2 years', days: Infinity },
] as const;
export const ageColor = (band: number | null): string =>
  band === null ? 'var(--grid)' : `var(--age-${band + 1})`;

/** What a file is marked with when the map is coloured by review. */
export type Mark = 'bloat' | 'organize';
export const MARKS: { id: Mark | 'none'; label: string; color: string }[] = [
  { id: 'bloat', label: 'could be smaller or gone', color: 'var(--warning)' },
  { id: 'organize', label: 'could be split or moved', color: 'var(--series-1)' },
  { id: 'none', label: 'nothing to review', color: 'var(--grid)' },
];

export interface SpaceFile {
  path: string;
  name: string;
  bytes: number;
  kind: SpaceKind;
  lines: number | null;
  changed: number | null;
  commits: number;
}

export interface Folder {
  /** Its path from the repository's root; '' is the root. */
  path: string;
  /** What the map calls it: a folder that holds only one folder is drawn as one, `a/b/c`. */
  name: string;
  bytes: number;
  files: number;
  lines: number;
  kinds: SpaceKinds;
  /** The newest last change inside it, epoch seconds. */
  changed: number | null;
  folders: Folder[];
  own: SpaceFile[];
}

export const fileOf = ([path, bytes, kind, lines, changed, commits]: SpaceFileRow): SpaceFile => ({
  path,
  name: path.slice(path.lastIndexOf('/') + 1),
  bytes,
  kind,
  lines,
  changed,
  commits,
});

/** Bytes as a person reads them, in units of 1,024 — the rule `tools/dash space` prints by. */
export function size(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '—';
  let value = n;
  for (const unit of ['B', 'KB', 'MB', 'GB']) {
    if (value < 1000 || unit === 'GB')
      return `${unit === 'B' || value >= 100 ? Math.round(value) : value.toFixed(1)} ${unit}`;
    value /= 1024;
  }
  return `${n} B`;
}

const plural = (n: number, noun: string): string =>
  `${n.toLocaleString('en-US')} ${noun}${n === 1 ? '' : 's'}`;
export const files = (n: number): string => plural(n, 'file');

/** An amount in the measure the map is sized by. */
export const amount = (n: number, by: SpaceMeasure): string =>
  by === 'bytes' ? size(n) : by === 'files' ? files(n) : plural(n, 'line');

/** A share in percent; one that is there but rounds to nothing says so. */
export const share = (part: number, whole: number): string => {
  if (!whole) return '0%';
  const p = (100 * part) / whole;
  return p > 0 && p < 0.5 ? '<1%' : `${Math.round(p)}%`;
};

export const inside = (path: string, folder: string): boolean =>
  !folder || path === folder || path.startsWith(`${folder}/`);
export const parent = (path: string): string => path.slice(0, Math.max(0, path.lastIndexOf('/')));

/** The way down to a folder: each step's name and its path, the root left out. */
export const crumbs = (path: string): { name: string; path: string }[] =>
  path
    ? path.split('/').map((name, i, all) => ({ name, path: all.slice(0, i + 1).join('/') }))
    : [];

const newest = (a: number | null, b: number | null): number | null =>
  a === null ? b : b === null ? a : Math.max(a, b);

/** Every folder of `list` from `root` down, each with its totals. */
export function tree(list: SpaceFile[], root = ''): Folder {
  const make = (path: string): Folder => ({
    path,
    name: path.slice(path.lastIndexOf('/') + 1),
    bytes: 0,
    files: 0,
    lines: 0,
    kinds: {},
    changed: null,
    folders: [],
    own: [],
  });
  const top = make(root);
  const byPath = new Map<string, Folder>([[root, top]]);
  const at = (path: string): Folder => {
    const hit = byPath.get(path);
    if (hit) return hit;
    const made = make(path);
    byPath.set(path, made);
    const up = parent(path);
    at(inside(up, root) ? up : root).folders.push(made);
    return made;
  };
  for (const f of list) {
    if (!inside(f.path, root) || f.path === root) continue;
    const home = parent(f.path);
    at(home).own.push(f);
    for (let p = home; ; p = parent(p)) {
      const d = at(p);
      d.bytes += f.bytes;
      d.files += 1;
      d.lines += f.lines ?? 0;
      d.changed = newest(d.changed, f.changed);
      const k = (d.kinds[f.kind] ??= { bytes: 0, files: 0, lines: 0 });
      k.bytes += f.bytes;
      k.files += 1;
      k.lines += f.lines ?? 0;
      if (p === root || !p) break;
    }
  }
  return top;
}

/** A folder that holds one folder and nothing else, drawn as the last of the chain with the names joined. */
export function joined(d: Folder): Folder {
  let last = d;
  let name = d.name;
  while (!last.own.length && last.folders.length === 1) {
    last = last.folders[0];
    name = `${name}/${last.name}`;
  }
  return last === d ? d : { ...last, name };
}

/** The type that takes the most of a folder in the measure it is drawn by. */
export function mostly(kinds: SpaceKinds, by: SpaceMeasure = 'bytes'): SpaceKind {
  let best: SpaceKind = 'other';
  let most = -1;
  for (const [k, v] of Object.entries(kinds) as [
    SpaceKind,
    { bytes: number; files: number; lines: number },
  ][])
    if (v[by] > most) [best, most] = [k, v[by]];
  return best;
}

export function ageBand(changed: number | null, now: number): number | null {
  if (changed === null) return null;
  const days = (now - changed) / 86400;
  return AGES.find((a) => days < a.days)!.id;
}

/** Every file a finding is about, and which kind of finding. One that could go is marked so even when it could also
 *  be split. A copy marks the copies and not the original, and history is not a file. */
export function marks(findings: SpaceFinding[], list: SpaceFile[]): Map<string, Mark> {
  const out = new Map<string, Mark>();
  const folders: { path: string; mark: Mark; direct: boolean }[] = [];
  const put = (path: string, mark: Mark) => {
    if (out.get(path) !== 'bloat') out.set(path, mark);
  };
  for (const f of findings) {
    if (f.rule === 'history') continue;
    for (const i of f.items) {
      if (f.rule === 'copy') (i.others ?? []).forEach((p) => put(p, f.family));
      else if (i.folder)
        folders.push({ path: i.path, mark: f.family, direct: f.rule === 'crowded-folder' });
      else put(i.path, f.family);
    }
  }
  for (const d of folders)
    for (const x of list)
      if (d.direct ? parent(x.path) === d.path && x.kind === 'code' : inside(x.path, d.path))
        put(x.path, d.mark);
  return out;
}

/** The findings that name `path` itself, or, for a folder, anything inside it. */
export function findingsAt(
  findings: SpaceFinding[],
  path: string
): { finding: SpaceFinding; items: SpaceItem[] }[] {
  return findings
    .map((finding) => ({
      finding,
      items: finding.items.filter((i) =>
        path
          ? inside(i.path, path) ||
            (i.others ?? []).some((o) => inside(o, path)) ||
            Boolean(i.folder && i.path && inside(path, i.path) && finding.rule !== 'crowded-folder')
          : true
      ),
    }))
    .filter((r) => r.items.length);
}

/** One rectangle of the map, as ECharts takes it, with what a click and a tooltip need. */
export interface Tile {
  id: string;
  name: string;
  value: number;
  path: string;
  folder: boolean;
  /** A colour role; the component resolves it, because a canvas reads no CSS variable. */
  color: string;
  tip: string[];
  children?: Tile[];
}

export interface Paint {
  by: SpaceMeasure;
  colour: Colour;
  marks: Map<string, Mark>;
  now: number;
  kinds: Record<string, string>;
}

const when = (changed: number | null, now: number): string => {
  if (changed === null) return 'last change unknown';
  const days = Math.floor((now - changed) / 86400);
  return days < 1
    ? 'changed today'
    : `changed ${days < 60 ? plural(days, 'day') : days < 730 ? plural(Math.round(days / 30.4), 'month') : plural(Math.floor(days / 365), 'year')} ago`;
};

const fileColor = (f: SpaceFile, p: Paint): string =>
  p.colour === 'type'
    ? KIND_COLOR[f.kind]
    : p.colour === 'age'
      ? ageColor(ageBand(f.changed, p.now))
      : MARKS.find((m) => m.id === (p.marks.get(f.path) ?? 'none'))!.color;

/** The colour that covers the most of some tiles, for a folder drawn too small to open. */
function covers(all: Tile[]): string {
  const by = new Map<string, number>();
  const add = (list: Tile[]) =>
    list.forEach((t) =>
      t.children ? add(t.children) : by.set(t.color, (by.get(t.color) ?? 0) + t.value)
    );
  add(all);
  return [...by].reduce<[string, number]>((a, b) => (b[1] > a[1] ? b : a), ['var(--grid)', -1])[0];
}

/** The map of one folder: its folders and files, all the way down. A tile takes no room when it has none of the
 *  measure (an image has no lines), so it is left out. */
export function tiles(d: Folder, p: Paint): Tile[] {
  const value = (x: { bytes: number; lines: number | null }) =>
    p.by === 'files' ? 1 : p.by === 'bytes' ? x.bytes : (x.lines ?? 0);
  const own = d.own
    .filter((f) => value(f) > 0)
    .map<Tile>((f) => ({
      id: f.path,
      name: f.name,
      value: value(f),
      path: f.path,
      folder: false,
      color: fileColor(f, p),
      tip: [
        f.path,
        `${p.kinds[f.kind] ?? f.kind} · ${size(f.bytes)}${f.lines ? ` · ${plural(f.lines, 'line')}` : ''}`,
        when(f.changed, p.now),
      ],
    }));
  const down = d.folders
    .map((x) => joined(x))
    .filter((x) => x[p.by] > 0)
    .map<Tile>((x) => {
      const inner = tiles(x, p);
      return {
        id: `${x.path}/`,
        name: x.name,
        value: x[p.by],
        path: x.path,
        folder: true,
        color: covers(inner),
        tip: [
          `${x.path}/`,
          `${files(x.files)} · ${size(x.bytes)}${x.lines ? ` · ${plural(x.lines, 'line')}` : ''}`,
          `mostly ${(p.kinds[mostly(x.kinds, p.by)] ?? '').toLowerCase()}`,
        ],
        children: inner,
      };
    });
  return [...down, ...own].sort((a, b) => b.value - a.value);
}

/** The fleet's map: a repository a tile, split by type. */
export function fleetTiles(doc: Pick<SpaceFleetDoc, 'repos' | 'kinds'>, by: SpaceMeasure): Tile[] {
  return doc.repos
    .filter((r) => r[by] > 0)
    .map<Tile>((r) => ({
      id: `${r.name}/`,
      name: r.name,
      value: r[by],
      path: r.name,
      folder: true,
      color: KIND_COLOR[mostly(r.kinds, by)],
      tip: [
        r.name,
        `${files(r.files)} · ${size(r.bytes)} · git history ${size(r.history_bytes)}`,
        `${size(r.review.bytes)} to review`,
      ],
      children: doc.kinds
        .filter((k) => (r.kinds[k.id]?.[by] ?? 0) > 0)
        .map<Tile>((k) => ({
          id: `${r.name}/${k.id}`,
          name: k.label,
          value: r.kinds[k.id]![by],
          path: `${r.name}?${k.id}`,
          folder: false,
          color: KIND_COLOR[k.id],
          tip: [
            `${r.name}: ${k.label.toLowerCase()}`,
            `${files(r.kinds[k.id]!.files)} · ${size(r.kinds[k.id]!.bytes)}`,
            `${share(r.kinds[k.id]![by], r[by])} of the repository`,
          ],
        })),
    }));
}

/** What to look at first across the fleet: one line for each repository's finding, the most bytes first. A file that
 *  several findings name counts under the first of them, the most certain, so the lines add up to "to review". History
 *  is left out (rewriting it is not a clean-up a pull request makes, § 41.7), and so is what costs no space. */
export interface Start {
  key: string;
  repo: string;
  rule: string;
  title: string;
  files: number;
  bytes: number;
}
export function whereToStart(doc: Pick<SpaceFleetDoc, 'repos' | 'rules'>, top = 8): Start[] {
  return doc.repos
    .flatMap((r) =>
      Object.entries(r.findings)
        .filter(
          ([rule, f]) =>
            doc.rules[rule]?.family === 'bloat' && rule !== 'history' && f.once.files > 0
        )
        .map(([rule, f]) => ({
          key: `${r.name} ${rule}`,
          repo: r.name,
          rule,
          title: doc.rules[rule].title,
          ...f.once,
        }))
    )
    .sort((a, b) => b.bytes - a.bytes || a.key.localeCompare(b.key))
    .slice(0, top);
}

/** A finding's files by the folder they are in, so a long list is read as a few places. Two levels down is where a
 *  repository's own division usually shows. */
export function places(
  items: SpaceItem[],
  top = 6
): { path: string; count: number; bytes: number }[] {
  const by = new Map<string, { path: string; count: number; bytes: number }>();
  for (const i of items) {
    const path = (i.folder ? i.path : parent(i.path)).split('/').slice(0, 2).join('/');
    const p = by.get(path) ?? { path, count: 0, bytes: 0 };
    p.count += 1;
    p.bytes += i.bytes;
    by.set(path, p);
  }
  return [...by.values()]
    .sort((a, b) => b.bytes - a.bytes || a.path.localeCompare(b.path))
    .slice(0, top);
}

/** The one number that says why an item is listed. */
export function because(rule: string, i: SpaceItem): string {
  if (rule === 'copy') return `${(i.others ?? []).length + 1} copies`;
  if (rule === 'long-file') return plural(i.lines ?? 0, 'line');
  if (rule === 'history') return `${i.times}× the files`;
  if (rule === 'deep-path') return `${files(i.files ?? 0)}, ${i.levels} folders deep`;
  return i.folder ? files(i.files ?? 0) : '';
}

export const isShown = (
  f: SpaceFile,
  q: { path?: string; kind?: string; text?: string }
): boolean =>
  inside(f.path, q.path ?? '') &&
  (!q.kind || f.kind === q.kind) &&
  (!q.text || f.path.toLowerCase().includes(q.text.toLowerCase()));

const enc = (path: string): string => path.split('/').map(encodeURIComponent).join('/');
/** The file or folder on GitHub at the commit that was read, so the link shows what the map counted. */
export const onGitHub = (
  r: Pick<SpaceRepoFacts, 'nwo' | 'head'>,
  path: string,
  folder = false
): string | null =>
  r.nwo
    ? `https://github.com/${r.nwo}/${folder ? 'tree' : 'blob'}/${r.head}${path ? `/${enc(path)}` : ''}`
    : null;

const code = (s: string): string => (s.includes('`') ? `\`\` ${s} \`\`` : `\`${s}\``);

/** A finding as the body of an issue: what was found, what to do, and the files. The page files nothing itself. */
export function issueText(
  r: Pick<SpaceRepoFacts, 'name' | 'nwo' | 'head'>,
  f: SpaceFinding,
  rule: SpaceRule,
  most = 50
): string {
  const rows = f.items.slice(0, most).map((i) => {
    const note = because(f.rule, i);
    const also = i.others?.length
      ? ` (also ${i.others.slice(0, 5).map(code).join(', ')}${i.others.length > 5 ? `, and ${i.others.length - 5} more` : ''})`
      : '';
    return `- [ ] ${i.path ? code(i.path) : 'git history'}: ${size(i.bytes)}${note ? `, ${note}` : ''}${also}`;
  });
  if (f.items.length > most) rows.push(`- and ${f.items.length - most} more`);
  return [
    `**${rule.title}** in ${r.nwo || r.name} at ${r.head.slice(0, 9)}: ${plural(f.count, 'item')}, ${size(f.bytes)}.`,
    '',
    rule.why,
    '',
    `**What to do:** ${rule.fix}`,
    '',
    ...rows,
    '',
    `Source: \`tools/dash space ${r.name} --rule ${f.rule}\`. A finding is a question: open a file before removing it.`,
    '',
  ].join('\n');
}

export const kindLabels = (kinds: SpaceKindInfo[]): Record<string, string> =>
  Object.fromEntries(kinds.map((k) => [k.id, k.label]));
