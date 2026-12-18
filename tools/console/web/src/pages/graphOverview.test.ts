// graphOverview.ts holds what the Graph page's overview shows: the nodes by
// family (the model's order) and kind (most first) with every bar on one scale,
// how the kinds connect as a flow a Sankey diagram can carry (one link per pair
// of kinds, no loop, what is left over named), the headline tiles, and the
// family colours as theme roles both colour schemes define.
import { DEFAULT_THEME } from '@mantine/core';
import { describe, expect, it } from 'vitest';
import type { GraphSummary } from '../api/orchestrationTypes';
import { resolver } from '../theme';
import {
  OTHER,
  checkHeadline,
  composition,
  flow,
  inputsHeadline,
  shareText,
  touches,
} from './graphOverview';
import { FAMILY_COLOR, linkRows } from './graphView';

const S: GraphSummary = {
  schema: 'fleet-graph/v1',
  hub: 'o/h',
  nodes: 20,
  edges: 15,
  by_rel: { owns: 7, uses: 4, runs: 2, gated_by: 1, serves: 1 },
  inputs: [],
  problems: [],
  by_kind: { repo: 1, workflow: 10, action: 2, loop: 2, feature: 4, widget: 1 },
  kinds: { repo: 'a repository', workflow: 'a workflow file' },
  families: {
    repo: 'repos',
    workflow: 'code',
    action: 'code',
    loop: 'control',
    feature: 'governance',
  },
  family_order: ['repos', 'code', 'control', 'agents', 'governance'],
  kind_links: [
    { from: 'repo', rel: 'owns', to: 'workflow', count: 5 },
    { from: 'repo', rel: 'owns', to: 'loop', count: 2 },
    { from: 'workflow', rel: 'uses', to: 'action', count: 3 },
    { from: 'workflow', rel: 'uses', to: 'workflow', count: 1 },
    { from: 'loop', rel: 'runs', to: 'workflow', count: 2 },
    { from: 'loop', rel: 'gated_by', to: 'workflow', count: 1 },
    { from: 'workflow', rel: 'serves', to: 'loop', count: 1 },
  ],
};

describe('composition', () => {
  it("lists the families in the model's order, leaves out an empty one, and puts unclaimed kinds last", () => {
    expect(composition(S).map((f) => [f.family, f.count])).toEqual([
      ['repos', 1],
      ['code', 12],
      ['control', 2],
      ['governance', 4],
      [OTHER, 1],
    ]);
  });

  it("lists a family's kinds most first, with what each is", () => {
    const code = composition(S).find((f) => f.family === 'code')!;
    expect(code.kinds.map((k) => [k.kind, k.count, k.means])).toEqual([
      ['workflow', 10, 'a workflow file'],
      ['action', 2, ''],
    ]);
  });

  it('draws every bar against the largest kind, so two families compare', () => {
    const bars = Object.fromEntries(
      composition(S).flatMap((f) => f.kinds.map((k) => [k.kind, k.bar]))
    );
    expect(bars).toMatchObject({ workflow: 100, action: 20, feature: 40, repo: 10 });
  });

  it('gives each family its share of every node', () => {
    const shares = composition(S).map((f) => f.share);
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(100);
    expect(shares[1]).toBe(60);
  });

  it('survives a graph with nothing in it', () => {
    expect(composition({ by_kind: {}, nodes: 0 })).toEqual([]);
  });
});

describe('shareText', () => {
  it('rounds to a whole percent and never prints a real share as nothing', () => {
    expect([0, 0.2, 0.5, 2.2, 32.9, 100].map(shareText)).toEqual([
      '0%',
      '<1%',
      '1%',
      '2%',
      '33%',
      '100%',
    ]);
  });
});

describe('flow', () => {
  it('carries one link per ordered pair of kinds, as wide as its edges, with the relations it joins', () => {
    const f = flow(S);
    const link = f.links.find((l) => l.from === 'loop' && l.to === 'workflow')!;
    expect([link.value, link.rels]).toEqual([
      3,
      [
        { rel: 'runs', count: 2 },
        { rel: 'gated_by', count: 1 },
      ],
    ]);
    expect([f.nodes[link.source].name, f.nodes[link.target].name]).toEqual(['loop', 'workflow']);
    expect(f.links.map((l) => `${l.from}>${l.to}`).sort()).toEqual([
      'loop>workflow',
      'repo>loop',
      'repo>workflow',
      'workflow>action',
    ]);
  });

  it("leaves a kind's edges to itself, and the smaller side of a loop, for the table", () => {
    expect(flow(S).left.map((r) => [r.from, r.to, r.count])).toEqual([
      ['workflow', 'loop', 1],
      ['workflow', 'workflow', 1],
    ]);
  });

  it('never hands the diagram a loop, whatever the pairs', () => {
    const ring = {
      ...S,
      kind_links: [
        { from: 'a', rel: 'x', to: 'b', count: 3 },
        { from: 'b', rel: 'x', to: 'c', count: 3 },
        { from: 'c', rel: 'x', to: 'a', count: 1 },
        { from: 'c', rel: 'x', to: 'd', count: 2 },
        { from: 'd', rel: 'x', to: 'b', count: 2 },
      ],
      by_kind: { a: 1, b: 1, c: 1, d: 1 },
      families: {},
    };
    const f = flow(ring);
    const next = new Map<string, string[]>();
    for (const l of f.links) next.set(l.from, [...(next.get(l.from) ?? []), l.to]);
    const loops = (from: string, seen: string[]): boolean =>
      (next.get(from) ?? []).some((n) => seen.includes(n) || loops(n, [...seen, n]));
    expect(f.nodes.some((n) => loops(n.name, [n.name]))).toBe(false);
    expect(f.links.length + f.left.length).toBe(linkRows(ring).length);
    expect(f.left.map((r) => `${r.from}>${r.to}`)).toEqual(['d>b', 'c>a']);
  });

  it('orders the kinds by family, then most nodes first, and counts each', () => {
    expect(flow(S).nodes.map((n) => [n.name, n.family, n.count])).toEqual([
      ['repo', 'repos', 1],
      ['workflow', 'code', 10],
      ['action', 'code', 2],
      ['loop', 'control', 2],
    ]);
  });

  it('names the kinds it has no link for', () => {
    expect(flow(S).alone).toEqual(['feature', 'widget']);
  });

  it('leaves out a hidden family with its links, and does not call its kinds alone', () => {
    const f = flow(S, new Set(['code', 'governance']));
    expect(f.links.map((l) => `${l.from}>${l.to}`)).toEqual(['repo>loop']);
    expect(f.left).toEqual([]);
    expect(f.alone).toEqual(['widget']);
  });

  it('survives a graph with no edges', () => {
    expect(flow({ by_kind: { repo: 1 } })).toEqual({
      nodes: [],
      links: [],
      left: [],
      alone: ['repo'],
    });
  });
});

describe('touches', () => {
  it('lights every link when no kind is pointed at, else the ones at either end of it', () => {
    const l = { from: 'loop', to: 'workflow' };
    expect([
      touches(l, null),
      touches(l, 'loop'),
      touches(l, 'workflow'),
      touches(l, 'repo'),
    ]).toEqual([true, true, true, false]);
  });
});

describe('the headline tiles', () => {
  it('leads the check with the worst it found, in a value short enough for a narrow tile', () => {
    expect(checkHeadline({ error: 0, warn: 2, info: 48 })).toEqual({
      label: 'Check warnings',
      value: '2',
      sub: 'no errors · 48 notes',
      tone: 'warn',
    });
    expect(checkHeadline({ error: 1, warn: 1, info: 0 })).toEqual({
      label: 'Check error',
      value: '1',
      sub: '1 warning · no notes',
      tone: 'crit',
    });
    expect(checkHeadline({ error: 0, warn: 0, info: 1 })).toEqual({
      label: 'Check',
      value: 'clean',
      sub: 'no errors or warnings · 1 note',
      tone: 'good',
    });
    expect(checkHeadline(undefined).tone).toBe('info');
  });

  it('says how many inputs read, and how many did not', () => {
    const ok = { path: 'a', present: true, count: 3, problem: null };
    expect(inputsHeadline([ok, ok])).toEqual({
      label: 'Inputs read',
      value: '2',
      sub: 'every one read',
      tone: 'good',
    });
    expect(inputsHeadline([ok, { ...ok, present: false }, { ...ok, problem: 'not YAML' }])).toEqual(
      { label: 'Inputs read', value: '1 of 3', sub: '2 inputs did not read', tone: 'warn' }
    );
  });
});

describe('the family colours', () => {
  it('are six different theme roles, each defined as a colour in both schemes', () => {
    const roles = Object.values(FAMILY_COLOR).map(
      (v) => /^var\((--[a-z0-9-]+)\)$/.exec(v)?.[1] ?? ''
    );
    expect(new Set(roles).size).toBe(6);
    const vars = resolver(DEFAULT_THEME);
    const light = new Map(Object.entries(vars.light));
    const dark = new Map(Object.entries(vars.dark));
    for (const role of roles) {
      expect(light.get(role), `${role} in light`).toMatch(/^#[0-9a-f]{6}$/);
      expect(dark.get(role), `${role} in dark`).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it('never borrow the roles tuned for log text', () => {
    expect(Object.values(FAMILY_COLOR).filter((v) => v.includes('--ansi-'))).toEqual([]);
  });
});
