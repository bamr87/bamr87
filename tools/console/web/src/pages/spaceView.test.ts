// The Space map's rules: a wrong total, a folder that hides its files or a mark on the wrong copy would send someone
// to clean up the wrong thing, so each is held on a small repository written out by hand.
import { describe, expect, it } from 'vitest';
import type { SpaceFileRow, SpaceFinding, SpaceFleetRow, SpaceRule } from '../api/spaceTypes';
import {
  ageBand,
  amount,
  because,
  crumbs,
  fileOf,
  findingsAt,
  fleetTiles,
  inside,
  isShown,
  issueText,
  joined,
  marks,
  mostly,
  onGitHub,
  oneOf,
  parent,
  places,
  share,
  size,
  tiles,
  tree,
  whereToStart,
  type Paint,
  type Tile,
} from './spaceView';

const NOW = 1_800_000_000;
const DAY = 86400;
const table: SpaceFileRow[] = [
  ['README.md', 1000, 'docs', 20, NOW - DAY, 9],
  ['src/app/main.py', 4000, 'code', 100, NOW - 40 * DAY, 5],
  ['src/app/util.py', 2000, 'code', 50, NOW - 400 * DAY, 1],
  ['assets/img/hero.png', 900_000, 'image', null, NOW - 800 * DAY, 1],
  ['assets/img/hero-copy.png', 900_000, 'image', null, null, 1],
  ['assets/data.json', 500, 'data', 0, NOW - 10 * DAY, 2],
];
const list = table.map(fileOf);
const finding = (
  rule: string,
  items: SpaceFinding['items'],
  family: SpaceFinding['family'] = 'bloat'
): SpaceFinding => ({
  rule,
  family,
  level: 'warn',
  count: items.length,
  bytes: items.reduce((n, i) => n + i.bytes, 0),
  items,
});
const paint = (p: Partial<Paint> = {}): Paint => ({
  by: 'bytes',
  colour: 'type',
  marks: new Map(),
  now: NOW,
  kinds: { docs: 'Documents', code: 'Code', image: 'Images', data: 'Data' },
  ...p,
});
const flat = (t: Tile[]): Tile[] => t.flatMap((x) => [x, ...flat(x.children ?? [])]);

describe('the tree', () => {
  it('counts every file once in each folder above it', () => {
    const root = tree(list);
    expect([root.files, root.bytes, root.lines]).toEqual([6, 1_807_500, 170]);
    expect(root.folders.map((d) => [d.path, d.files]).sort()).toEqual([
      ['assets', 3],
      ['src', 2],
    ]);
    expect(root.own.map((f) => f.path)).toEqual(['README.md']);
    expect(root.changed).toBe(NOW - DAY);
  });
  it('starts at the open folder and leaves the rest out', () => {
    const assets = tree(list, 'assets');
    expect(assets.files).toBe(3);
    expect(assets.folders.map((d) => d.path)).toEqual(['assets/img']);
    expect(assets.kinds.image).toEqual({ bytes: 1_800_000, files: 2, lines: 0 });
  });
  it('does not take a folder for one whose name it starts with', () => {
    expect(
      tree(
        [
          ['app/a.py', 1, 'code', 1, 1, 1],
          ['app-old/b.py', 1, 'code', 1, 1, 1],
        ].map((r) => fileOf(r as SpaceFileRow)),
        'app'
      ).files
    ).toBe(1);
    expect(inside('app-old/b.py', 'app')).toBe(false);
  });
  it('draws a folder that only holds a folder as one', () => {
    const src = tree(list).folders.find((d) => d.path === 'src')!;
    expect(joined(src)).toMatchObject({ name: 'src/app', path: 'src/app', files: 2 });
    const assets = tree(list).folders.find((d) => d.path === 'assets')!;
    expect(joined(assets).name).toBe('assets');
  });
  it('an empty or unknown folder is empty, not an error', () => {
    expect(tree(list, 'nowhere')).toMatchObject({ files: 0, folders: [], own: [] });
  });
});

describe('the tiles', () => {
  it('add up: a folder is as big as what is in it, by every measure', () => {
    for (const by of ['bytes', 'files', 'lines'] as const)
      for (const t of flat(tiles(tree(list), paint({ by }))).filter((x) => x.children))
        expect(
          t.children!.reduce((n, c) => n + c.value, 0),
          `${t.path} by ${by}`
        ).toBe(t.value);
  });
  it('leave out what has none of the measure', () => {
    expect(flat(tiles(tree(list), paint({ by: 'lines' }))).map((t) => t.path)).not.toContain(
      'assets/img/hero.png'
    );
  });
  it('are coloured by type, by age and by review', () => {
    const at = (p: Partial<Paint>, path: string) =>
      flat(tiles(tree(list), paint(p))).find((t) => t.path === path)!.color;
    expect(at({}, 'src/app/main.py')).toBe('var(--type-code)');
    expect(at({ colour: 'age' }, 'assets/img/hero.png')).toBe('var(--age-5)');
    expect(at({ colour: 'age' }, 'assets/img/hero-copy.png')).toBe('var(--grid)');
    const marked = new Map([['src/app/main.py', 'organize' as const]]);
    expect(at({ colour: 'review', marks: marked }, 'src/app/main.py')).toBe('var(--series-1)');
    expect(at({ colour: 'review', marks: marked }, 'README.md')).toBe('var(--grid)');
  });
  it('a folder wears the colour that covers the most of it, not that of its largest file', () => {
    const rows: SpaceFileRow[] = [
      ['d/x/one.png', 30, 'image', null, NOW, 1],
      ['d/x/a.py', 20, 'code', 1, NOW, 1],
      ['d/x/b.py', 20, 'code', 1, NOW, 1],
      ['d/y.md', 1, 'docs', 1, NOW, 1],
    ];
    expect(flat(tiles(tree(rows.map(fileOf)), paint())).find((t) => t.path === 'd/x')!.color).toBe(
      'var(--type-code)'
    );
  });
  it('split a repository by type on the fleet map', () => {
    const row = {
      name: 'a',
      bytes: 30,
      files: 3,
      lines: 0,
      history_bytes: 9,
      review: { files: 0, bytes: 0 },
      kinds: { code: { bytes: 10, files: 1, lines: 0 }, image: { bytes: 20, files: 2, lines: 0 } },
    } as unknown as SpaceFleetRow;
    const kinds = [
      { id: 'code' as const, label: 'Code', holds: '' },
      { id: 'image' as const, label: 'Images', holds: '' },
    ];
    const [t] = fleetTiles({ repos: [row], kinds }, 'bytes');
    expect(t.children!.map((c) => [c.path, c.value])).toEqual([
      ['a?code', 10],
      ['a?image', 20],
    ]);
    expect(t.color).toBe('var(--type-image)');
    expect(fleetTiles({ repos: [row], kinds }, 'lines')).toEqual([]);
  });
});

describe('what a finding marks', () => {
  const copies = finding('copy', [
    { path: 'assets/img/hero.png', bytes: 900_000, others: ['assets/img/hero-copy.png'] },
  ]);
  it('a copy marks the copies, not the one to keep', () => {
    expect([...marks([copies], list)]).toEqual([['assets/img/hero-copy.png', 'bloat']]);
  });
  it('a folder marks what is in it, a crowded one only the source files directly inside', () => {
    expect([
      ...marks([finding('built', [{ path: 'assets', bytes: 1, folder: true }])], list).keys(),
    ]).toHaveLength(3);
    expect([
      ...marks(
        [finding('crowded-folder', [{ path: 'src/app', bytes: 1, folder: true }], 'organize')],
        list
      ).keys(),
    ]).toEqual(['src/app/main.py', 'src/app/util.py']);
    expect(
      marks(
        [finding('crowded-folder', [{ path: 'src', bytes: 1, folder: true }], 'organize')],
        list
      ).size
    ).toBe(0);
  });
  it('could be gone wins over could be split, whichever comes first, and history marks nothing', () => {
    const long = finding('long-file', [{ path: 'src/app/main.py', bytes: 1 }], 'organize');
    const large = finding('large-file', [{ path: 'src/app/main.py', bytes: 1 }]);
    expect(marks([long, large], list).get('src/app/main.py')).toBe('bloat');
    expect(marks([large, long], list).get('src/app/main.py')).toBe('bloat');
    expect(marks([finding('history', [{ path: '', bytes: 1 }])], list).size).toBe(0);
  });
  it('is found from the folder it is in, from the file, and from inside a folder it names', () => {
    expect(findingsAt([copies], 'assets')).toHaveLength(1);
    expect(findingsAt([copies], 'assets/img/hero-copy.png')).toHaveLength(1);
    expect(findingsAt([copies], 'src')).toHaveLength(0);
    expect(
      findingsAt([finding('built', [{ path: 'assets', bytes: 1, folder: true }])], 'assets/img')
    ).toHaveLength(1);
  });
});

describe('where to start', () => {
  const rule = (family: SpaceRule['family'], title: string): SpaceRule => ({
    family,
    title,
    why: '',
    fix: '',
    law: false,
  });
  it('is the most bytes first, a file counted once, without history and without what frees none', () => {
    const rules = {
      copy: rule('bloat', 'Copies'),
      built: rule('bloat', 'Built'),
      history: rule('bloat', 'History'),
      'long-file': rule('organize', 'Long'),
    };
    const f = (bytes: number, once = bytes) => ({
      count: 9,
      bytes,
      level: 'warn' as const,
      once: { files: once ? 1 : 0, bytes: once },
    });
    const repos = [
      { name: 'a', findings: { copy: f(5), history: f(999), 'long-file': f(500) } },
      { name: 'b', findings: { built: f(50), copy: f(900, 0) } },
    ] as unknown as SpaceFleetRow[];
    expect(whereToStart({ repos, rules }).map((s) => s.key)).toEqual(['b built', 'a copy']);
    expect(whereToStart({ repos, rules }, 1)).toHaveLength(1);
  });
  it('groups a long list by the two folders at the top', () => {
    const items = [
      { path: 'a/b/c/1.png', bytes: 5 },
      { path: 'a/b/2.png', bytes: 6 },
      { path: 'x.png', bytes: 1 },
      { path: 'dist', bytes: 3, folder: true },
    ];
    expect(places(items)).toEqual([
      { path: 'a/b', count: 2, bytes: 11 },
      { path: 'dist', count: 1, bytes: 3 },
      { path: '', count: 1, bytes: 1 },
    ]);
  });
});

describe('words and links', () => {
  // The same cases as tools/test_fleetcore_space.py: the page and `tools/dash space` say one size one way.
  it.each([
    [0, '0 B'],
    [999, '999 B'],
    [1000, '1.0 KB'],
    [1536, '1.5 KB'],
    [102400, '100 KB'],
    [1_048_576, '1.0 MB'],
    [1_288_490_189, '1.2 GB'],
  ])('%d bytes is %s', (n, s) => {
    expect(size(n)).toBe(s);
  });
  it('sizes, shares and counts read as a person says them', () => {
    expect(size(null)).toBe('—');
    expect([share(1, 1000), share(0, 10), share(1, 3), share(1, 0)]).toEqual([
      '<1%',
      '0%',
      '33%',
      '0%',
    ]);
    expect([amount(1, 'files'), amount(1200, 'lines'), amount(2048, 'bytes')]).toEqual([
      '1 file',
      '1,200 lines',
      '2.0 KB',
    ]);
  });
  it('an age has a band, and no date has none', () => {
    expect([0, 29, 30, 364, 365, 729, 730].map((d) => ageBand(NOW - d * DAY, NOW))).toEqual([
      0, 0, 1, 2, 3, 3, 4,
    ]);
    expect(ageBand(null, NOW)).toBeNull();
  });
  it('a folder’s main type depends on the measure', () => {
    const kinds = {
      code: { bytes: 1, files: 9, lines: 1 },
      image: { bytes: 9, files: 1, lines: 0 },
    };
    expect([mostly(kinds), mostly(kinds, 'files'), mostly({})]).toEqual(['image', 'code', 'other']);
  });
  it('walks up and down a path', () => {
    expect([parent('a/b/c'), parent('a'), crumbs('a/b')]).toEqual([
      'a/b',
      '',
      [
        { name: 'a', path: 'a' },
        { name: 'b', path: 'a/b' },
      ],
    ]);
    expect(crumbs('')).toEqual([]);
  });
  it('links to the commit that was read, with odd names escaped', () => {
    const r = { nwo: 'o/r', head: 'abc123' };
    expect(onGitHub(r, 'a b/#1?.md')).toBe('https://github.com/o/r/blob/abc123/a%20b/%231%3F.md');
    expect(onGitHub(r, '', true)).toBe('https://github.com/o/r/tree/abc123');
    expect(onGitHub({ nwo: '', head: 'x' }, 'a')).toBeNull();
  });
  it('takes an address it does not know as the default', () => {
    expect([
      oneOf(['a', 'b'], 'b', 'a'),
      oneOf(['a', 'b'], 'zzz', 'a'),
      oneOf(['a', 'b'], null, 'a'),
    ]).toEqual(['b', 'a', 'a']);
  });
  it('filters by folder, type and text together', () => {
    expect(
      list
        .filter((f) => isShown(f, { path: 'assets', kind: 'image', text: 'COPY' }))
        .map((f) => f.name)
    ).toEqual(['hero-copy.png']);
  });
  it('says why an item is listed', () => {
    expect(because('copy', { path: 'a', bytes: 1, others: ['b'] })).toBe('2 copies');
    expect(because('long-file', { path: 'a', bytes: 1, lines: 2000 })).toBe('2,000 lines');
    expect(because('large-file', { path: 'a', bytes: 1 })).toBe('');
  });
});

describe('a finding as an issue', () => {
  const rule: SpaceRule = {
    family: 'bloat',
    title: 'Copies',
    why: 'The same bytes twice.',
    fix: 'Keep one.',
    law: false,
  };
  it('names the commit, the reason, the fix and each file, with its copies', () => {
    const text = issueText(
      { name: 'r', nwo: 'o/r', head: 'abcdef1234567' },
      finding('copy', [{ path: 'a.png', bytes: 2048, others: ['b.png'] }]),
      rule
    );
    expect(text).toContain('**Copies** in o/r at abcdef123: 1 item, 2.0 KB.');
    expect(text).toContain('- [ ] `a.png`: 2.0 KB, 2 copies (also `b.png`)');
    expect(text).toContain('**What to do:** Keep one.');
    expect(text).toContain('`tools/dash space r --rule copy`');
  });
  it('says how many it left out, and a backtick in a name does not end the code', () => {
    const items = Array.from({ length: 5 }, (_, i) => ({ path: `f\`${i}`, bytes: 1 }));
    const text = issueText(
      { name: 'r', nwo: '', head: 'abc' },
      finding('large-file', items),
      rule,
      3
    );
    expect(text).toContain('- and 2 more');
    expect(text).toContain('`` f`0 ``');
  });
});
