// The layout rules a type-checker cannot see. On 2026-10-26 a refactor deleted a global class two pages still
// named; a class name is only text, so nothing failed, and the Config page stacked its keys a letter per line
// for six weeks. Each rule here reads the source.
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { colsVars } from './gridCols';

const SRC = join(import.meta.dirname, '..');
const read = (ext: string) => Object.fromEntries(readdirSync(SRC, { recursive: true, encoding: 'utf8' })
  .filter((f) => f.endsWith(ext)).map((f) => [f, readFileSync(join(SRC, f), 'utf8')]));
const tsx = read('.tsx');
const css = read('.css');

describe('styles a page names exist', () => {
  it('no class is a bare string: a class comes from a CSS module', () => {
    const bare = Object.entries(tsx).flatMap(([f, s]) => [...s.matchAll(/\bclassName="([^"]+)"/g)].map((m) => `${f}: ${m[1]}`));
    expect(bare).toEqual([]);
  });

  it('every class read from a CSS module is declared in it', () => {
    const missing: string[] = [];
    let used = 0;
    for (const [file, source] of Object.entries(tsx)) {
      for (const [, name, spec] of source.matchAll(/import (\w+) from '(\.[^']+\.module\.css)'/g)) {
        const sheet = css[join(dirname(file), spec)];
        expect(sheet, `${file} imports ${spec}`).toBeTypeOf('string');
        for (const [, cls] of source.matchAll(new RegExp(`(?<![\\w.])${name}\\.([a-zA-Z_]\\w*)`, 'g'))) {
          used += 1;
          if (!new RegExp(`\\.${cls}(?![\\w-])`).test(sheet)) missing.push(`${file}: ${name}.${cls}`);
        }
      }
    }
    expect(used).toBeGreaterThan(100);
    expect(missing).toEqual([]);
  });
});

describe('a page turns on its own width, never the window\'s', () => {
  it('grids come from components/Layout, not from Mantine', () => {
    const direct = Object.entries(tsx).filter(([f]) => f !== 'components/Layout.tsx')
      .filter(([, s]) => [...s.matchAll(/import \{([^}]*)\} from '@mantine\/core'/g)].some((m) => /\b(SimpleGrid|Grid)\b/.test(m[1])));
    expect(direct.map(([f]) => f)).toEqual([]);
  });

  it('no stylesheet asks for the window\'s width', () => {
    // The LangGraph chat swaps its side columns for drawers in script, at the same window breakpoint.
    const allowed = ['langgraph/Chat.module.css'];
    const asks = Object.entries(css).filter(([f, s]) => !allowed.includes(f) && /@media[^{]*\((min|max)-width/.test(s));
    expect(asks.map(([f]) => f)).toEqual([]);
  });
});

describe('colsVars', () => {
  it('a size left out keeps the one below it', () => {
    expect(Object.values(colsVars({ base: 1, sm: 2, lg: 5 }))).toEqual(['1', '1', '2', '2', '5', '5']);
    expect(Object.values(colsVars(3))).toEqual(['3', '3', '3', '3', '3', '3']);
  });
});
