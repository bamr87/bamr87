// The Explore tab's model and layout (graphExplore.ts): what Sigma.js is handed.
import { describe, expect, it } from 'vitest';
import {
  EDGE_DIMMED,
  EDGE_IDLE,
  EDGE_LIT,
  FEW,
  LABEL_MAX,
  MOTION,
  NODE_DIMMED,
  OTHER_FAMILY,
  SETTLE_MS,
  SIZE_MAX,
  SIZE_MIN,
  approach,
  around,
  buildGraph,
  due,
  edgeEmphasis,
  edgeOpacity,
  exploreModel,
  glideMs,
  layoutNow,
  litness,
  nodeOpacity,
  nodeSize,
  offCentre,
  ramp,
  seed,
  shortLabel,
  smooth,
  startLayout,
} from './graphExplore';
import { TABS, readState, writeState } from './graphView';

const FAMILIES = {
  repo: 'repos',
  workflow: 'code',
  file: 'code',
  secret: 'control',
  feature: 'governance',
};
const RELS = {
  owns: { means: 'contains', dependent: null },
  needs_secret: { means: 'needs', dependent: 'src' },
  publishes: { means: 'writes', dependent: 'dst' },
  uses: { means: 'uses', dependent: 'src' },
};
const DOC = {
  nodes: [
    { id: 'feature:lonely', kind: 'feature', label: 'A feature nothing points at', attrs: {} },
    { id: 'file:_data/', kind: 'file', label: '_data/', attrs: {} },
    { id: 'repo:hub', kind: 'repo', label: 'hub', attrs: {} },
    { id: 'secret:TOKEN', kind: 'secret', label: 'TOKEN', attrs: {} },
    { id: 'thing:odd', kind: 'thing', label: '', attrs: {} },
    { id: 'workflow:pulse', kind: 'workflow', label: '🩺 Fleet Pulse', attrs: {} },
  ],
  edges: [
    { from: 'repo:hub', rel: 'owns', to: 'workflow:pulse' },
    { from: 'workflow:pulse', rel: 'needs_secret', to: 'secret:TOKEN' },
    { from: 'workflow:pulse', rel: 'uses', to: 'secret:TOKEN' },
    { from: 'workflow:pulse', rel: 'publishes', to: 'file:_data/' },
    { from: 'workflow:pulse', rel: 'owns', to: 'file:_data/' },
    { from: 'workflow:pulse', rel: 'uses', to: 'workflow:pulse' },
    { from: 'workflow:pulse', rel: 'uses', to: 'ext:nobody-declared' },
  ],
};
const model = () => exploreModel(DOC, FAMILIES, RELS, ['repos', 'code', 'control', 'governance']);

describe('exploreModel', () => {
  it('keeps every node, with its family and its edges counted after the merge', () => {
    const m = model();
    expect(m.nodes.map((n) => n.id)).toEqual(DOC.nodes.map((n) => n.id));
    expect(m.nodes.find((n) => n.id === 'workflow:pulse')).toMatchObject({
      family: 'code',
      in: 1,
      out: 2,
    });
    expect(m.nodes.find((n) => n.id === 'thing:odd')).toMatchObject({
      family: OTHER_FAMILY,
      label: 'thing:odd',
      in: 0,
      out: 0,
    });
  });

  it('draws the relations between the same two nodes as one line, with the strongest class', () => {
    const m = model();
    expect(m.edges).toHaveLength(3);
    expect(m.edges.find((e) => e.target === 'secret:TOKEN')).toEqual({
      source: 'workflow:pulse',
      target: 'secret:TOKEN',
      rels: ['needs_secret', 'uses'],
      cls: 'depends',
    });
    // a dependency outranks containment, whichever came first
    expect(m.edges.find((e) => e.target === 'file:_data/')).toMatchObject({
      rels: ['owns', 'publishes'],
      cls: 'produces',
    });
    expect(m.edges.find((e) => e.source === 'repo:hub')?.cls).toBe('none');
  });

  it('counts what it cannot draw: a self-relation and an end nobody declared', () => {
    expect(model().dropped).toBe(2);
  });

  it('orders the families as the page does, unknown ones last, and counts the nodes with no edge', () => {
    const m = model();
    expect(m.families).toEqual(['repos', 'code', 'control', 'governance', OTHER_FAMILY]);
    expect(m.isolated).toBe(2);
  });
});

describe('what the drawing writes and sizes', () => {
  it('sizes a node by the square root of its edges, inside the bounds', () => {
    expect(nodeSize(0)).toBe(SIZE_MIN);
    expect(nodeSize(4)).toBeCloseTo(6.2);
    expect(nodeSize(25)).toBeGreaterThan(nodeSize(4));
    expect(nodeSize(10_000)).toBe(SIZE_MAX);
    expect(nodeSize(-3)).toBe(SIZE_MIN);
  });

  it('cuts a long name and leaves an emoji out', () => {
    expect(shortLabel('🩺 Fleet Pulse')).toBe('Fleet Pulse');
    expect(shortLabel('x'.repeat(80))).toHaveLength(LABEL_MAX);
    expect(shortLabel('x'.repeat(80)).endsWith('…')).toBe(true);
    expect(shortLabel('🩺')).toBe('🩺'); // nothing else to write
    expect(buildGraph(model()).getNodeAttribute('workflow:pulse', 'label')).toBe('Fleet Pulse');
  });

  it('seeds a node from its family and its place, the same numbers each time', () => {
    expect(seed(1, 4, 7)).toEqual(seed(1, 4, 7));
    expect(seed(0, 4, 0)).not.toEqual(seed(2, 4, 0));
    expect(seed(0, 0, 0)).toEqual({ x: 320, y: 0 });
  });
});

describe('the layout', () => {
  it('reads the same on every load', () => {
    const a = layoutNow(model());
    const b = layoutNow(model());
    a.forEachNode((id, at) => {
      expect(at.x).toBe(b.getNodeAttribute(id, 'x'));
      expect(at.y).toBe(b.getNodeAttribute(id, 'y'));
      expect(Number.isFinite(at.x) && Number.isFinite(at.y)).toBe(true);
    });
  });

  it('moves the joined nodes and sets the ones with no edge in a row under them', () => {
    const m = model();
    const g = layoutNow(m);
    const seeded = buildGraph(m);
    expect(g.getNodeAttribute('workflow:pulse', 'x')).not.toBe(
      seeded.getNodeAttribute('workflow:pulse', 'x')
    );
    const lowest = Math.min(
      ...['repo:hub', 'workflow:pulse', 'secret:TOKEN', 'file:_data/'].map((id) =>
        g.getNodeAttribute(id, 'y')
      )
    );
    for (const id of ['feature:lonely', 'thing:odd'])
      expect(g.getNodeAttribute(id, 'y')).toBeLessThan(lowest);
    expect(g.getNodeAttribute('feature:lonely', 'y')).toBe(g.getNodeAttribute('thing:odd', 'y'));
    expect(g.getNodeAttribute('feature:lonely', 'x')).toBeLessThan(
      g.getNodeAttribute('thing:odd', 'x')
    );
  });

  it('runs a few iterations at a time and reports how far it is', () => {
    const l = startLayout(model(), 20);
    expect(l.progress()).toBe(0);
    expect(l.step(5)).toBe(false);
    expect(l.progress()).toBe(0.25);
    expect([l.step(5), l.step(5), l.step(99)]).toEqual([false, false, true]);
    expect(l.progress()).toBe(1);
    expect(l.step()).toBe(true); // done stays done
    expect(l.graph.order).toBe(DOC.nodes.length);
  });

  it('gives the same drawing however the iterations are shared out among the frames', () => {
    const whole = layoutNow(model(), 60);
    const byOne = startLayout(model(), 60);
    while (!byOne.step(1)) {
      /* a slow machine: one iteration a frame */
    }
    const bySeven = startLayout(model(), 60);
    while (!bySeven.step(7)) {
      /* a fast one */
    }
    whole.forEachNode((id, at) => {
      for (const g of [byOne.graph, bySeven.graph]) {
        expect(g.getNodeAttribute(id, 'x')).toBe(at.x);
        expect(g.getNodeAttribute(id, 'y')).toBe(at.y);
      }
    });
  });

  it('can be drawn while it settles: every step leaves each node somewhere, the loose ones in their rows', () => {
    const l = startLayout(model(), 30);
    const rows = () =>
      ['feature:lonely', 'thing:odd'].map((id) => l.graph.getNodeAttribute(id, 'y'));
    const joined = () =>
      Math.min(
        ...['repo:hub', 'workflow:pulse', 'secret:TOKEN', 'file:_data/'].map((id) =>
          l.graph.getNodeAttribute(id, 'y')
        )
      );
    // before the first iteration the rows are already under the seeds, so the first frame has no jump in it
    expect(rows()[0]).toBe(rows()[1]);
    expect(rows()[0]).toBeLessThan(joined());
    const before = l.graph.getNodeAttribute('workflow:pulse', 'x');
    l.step(3);
    expect(l.graph.getNodeAttribute('workflow:pulse', 'x')).not.toBe(before);
    expect(rows()[0]).toBeLessThan(joined());
    l.graph.forEachNode((_id, at) =>
      expect(Number.isFinite(at.x) && Number.isFinite(at.y)).toBe(true)
    );
  });

  it('gives a line the families of its two ends', () => {
    const g = buildGraph(model());
    const e = g.edge('repo:hub', 'workflow:pulse');
    expect(g.getEdgeAttributes(e)).toMatchObject({ sf: 'repos', tf: 'code' });
  });

  it('lays out a graph with no edge at all, and an empty one', () => {
    const loose = exploreModel({ nodes: DOC.nodes, edges: [] }, FAMILIES, RELS);
    const l = startLayout(loose);
    expect(l.step()).toBe(true);
    expect(new Set(l.graph.mapNodes((_id, at) => at.y)).size).toBe(1);
    expect(layoutNow(exploreModel({ nodes: [], edges: [] })).order).toBe(0);
  });
});

describe('what a hover or a pick lights', () => {
  it('is the node, its neighbours either way, and the lines between', () => {
    const g = buildGraph(model());
    const lit = around(g, 'workflow:pulse');
    expect(lit.nodes[0]).toBe('workflow:pulse');
    expect([...lit.nodes].sort()).toEqual([
      'file:_data/',
      'repo:hub',
      'secret:TOKEN',
      'workflow:pulse',
    ]);
    expect(lit.edges).toHaveLength(3);
    expect(lit.nodes.length).toBeLessThanOrEqual(FEW);
  });

  it('is nothing for no node, or one the graph does not hold', () => {
    const g = buildGraph(model());
    expect(around(g, '')).toEqual({ nodes: [], edges: [] });
    expect(around(g, 'repo:gone')).toEqual({ nodes: [], edges: [] });
  });
});

describe('how the drawing moves', () => {
  it('steps a fade towards its target at the pace of its duration, and never past it', () => {
    expect(approach(0, 1, 110, 220)).toBe(0.5);
    expect(approach(0.9, 1, 110, 220)).toBe(1);
    expect(approach(0.5, 0, 55, 220)).toBe(0.25);
    expect(approach(0.1, 0, 500, 220)).toBe(0);
    expect(approach(0.3, 1, 16, 0)).toBe(1); // no motion asked for: there at once
    expect(approach(0.3, 0.3, 16, 220)).toBe(0.3);
  });

  it('eases in and out between 0 and 1', () => {
    expect([smooth(-1), smooth(0), smooth(0.5), smooth(1), smooth(2)]).toEqual([0, 0, 0.5, 1, 1]);
    expect(smooth(0.25)).toBeLessThan(0.25);
    expect(smooth(0.75)).toBeGreaterThan(0.75);
  });

  it('cross-fades one lit set into the next', () => {
    expect(litness(true, true, 0.3)).toBe(1); // in both: stays lit
    expect(litness(true, false, 0.3)).toBe(0.3); // coming in
    expect(litness(false, true, 0.3)).toBe(0.7); // going out
    expect(litness(false, false, 0.3)).toBe(0);
  });

  it('never dips what is lit, and changes nothing while nothing is dimmed', () => {
    for (const dim of [0, 0.3, 1]) expect(nodeOpacity(1, dim)).toBe(1);
    for (const lit of [0, 0.4, 1]) {
      expect(nodeOpacity(lit, 0)).toBe(1);
      expect(edgeOpacity(lit, 0)).toBeCloseTo(EDGE_IDLE);
      expect(edgeEmphasis(lit, 0)).toBe(0);
    }
    expect(nodeOpacity(0, 1)).toBeCloseTo(NODE_DIMMED);
    expect(edgeOpacity(0, 1)).toBeCloseTo(EDGE_DIMMED);
    expect(edgeOpacity(1, 1)).toBeCloseTo(EDGE_LIT);
    expect(edgeEmphasis(1, 1)).toBe(1);
    // half way there, a value is between its two ends
    expect(nodeOpacity(0, 0.5)).toBeGreaterThan(NODE_DIMMED);
    expect(nodeOpacity(0, 0.5)).toBeLessThan(1);
  });

  it('waits for the pointer to rest before lighting, and longer before letting go', () => {
    expect(MOTION.enter).toBeLessThan(MOTION.change);
    expect(MOTION.change).toBeLessThan(MOTION.leave);
    expect(MOTION.leave).toBeLessThan(MOTION.dim);
  });

  it("mixes a line's colour in even stops", () => {
    expect(ramp('#000000', '#ffffff', 2)).toEqual(['#000000', '#808080', '#ffffff']);
    expect(ramp('#6b7580', '#20262c')).toHaveLength(9);
  });

  it('takes the camera longer over a longer way, within bounds', () => {
    expect(glideMs(0)).toBe(280);
    expect(glideMs(400)).toBe(460);
    expect(glideMs(5000)).toBe(760);
  });

  it('brings a picked node to the middle only when it is near an edge or under its card', () => {
    const stage = { width: 1000, height: 600 };
    const card = { width: 380, height: 170 };
    expect(offCentre({ x: 500, y: 300 }, stage, card)).toBe(false);
    expect(offCentre({ x: 40, y: 300 }, stage, card)).toBe(true);
    expect(offCentre({ x: 500, y: 580 }, stage, card)).toBe(true);
    expect(offCentre({ x: 300, y: 120 }, stage, card)).toBe(true); // under the card
    expect(offCentre({ x: 300, y: 120 }, stage)).toBe(false); // no card shown
  });

  it('settles in the same time on a slow renderer, by larger steps', () => {
    // a frame every 16 ms: two or three iterations each, 320 in all by the end
    expect(due(16, 0, 320)).toBe(3);
    expect(due(1200, 158, 320)).toBe(2);
    // a frame every 200 ms owes many more, up to the most one frame may hold
    expect(due(200, 0, 320)).toBe(24);
    expect(due(1200, 100, 320)).toBe(24);
    // always one, never past the end, and everything that is left once the time is up
    expect(due(0, 0, 320)).toBe(1);
    expect(due(100, 300, 320)).toBe(1);
    expect(due(SETTLE_MS * 2, 310, 320)).toBe(10);
    expect(due(SETTLE_MS, 319, 320)).toBe(1);
  });
});

describe('the Explore tab in the address', () => {
  it('is a tab the URL can name, and keeps the picked node', () => {
    expect(TABS).toContain('explore');
    const st = readState(new URLSearchParams('tab=explore&node=repo:hub&hide=code'));
    expect(st).toMatchObject({ tab: 'explore', node: 'repo:hub', hide: ['code'] });
    expect(writeState(st).toString()).toBe('tab=explore&node=repo%3Ahub&hide=code');
  });
});
