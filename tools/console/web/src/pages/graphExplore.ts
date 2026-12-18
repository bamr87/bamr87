// The Explore tab's model (docs/prd/GRAPH-MODULE.md § Explore): the whole fleet
// graph — every node and every edge of `export` — as the graphology graph
// Sigma.js draws (GraphExplore.tsx). Pure and tested without a browser: it
// merges the relations between two nodes into one line, sizes a node by its
// edges, and lays the graph out with ForceAtlas2 from a seed that depends only
// on the data, in a fixed number of steps, so the drawing reads the same on
// every load. Nodes with no edge sit in rows under the drawing instead of
// drifting through it. The layout runs an iteration at a time, so the page can
// draw it settling, and the rules of the drawing's movement are here too: how
// far a fade is, how lit a node is between two hovers, how long the camera
// takes. No renderer here: sigma needs WebGL even to import.
import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import FA2_DEFAULTS from 'graphology-layout-forceatlas2/defaults';
import fa2 from 'graphology-layout-forceatlas2/helpers';
import iterate from 'graphology-layout-forceatlas2/iterate';
import type { GraphExport, GraphSummary } from '../api/orchestrationTypes';
import { relClass, type RelClass } from './graphView';

type Rels = GraphSummary['rels'];

export interface ExploreNode {
  id: string;
  label: string;
  kind: string;
  /** The kind's family (fleetcore.graph.FAMILIES): the node's colour and its chip. */
  family: string;
  /** Edges in and out, after the merge: what sizes the node. */
  in: number;
  out: number;
}

export interface ExploreEdge {
  source: string;
  target: string;
  /** Every relation from source to target, sorted: one line carries them all. */
  rels: string[];
  /** The strongest class among them (a dependency outranks containment). */
  cls: RelClass;
}

export interface ExploreModel {
  nodes: ExploreNode[];
  edges: ExploreEdge[];
  /** The families present, in the order the page shows them. */
  families: string[];
  /** Nodes with no edge at all: laid out in rows, not by force. */
  isolated: number;
  /** Edges not drawn: an end nobody declared, or a node related to itself. */
  dropped: number;
}

export const OTHER_FAMILY = 'other';
const CLS_RANK: Record<RelClass, number> = { none: 0, produces: 1, depends: 2 };

/** The whole graph as nodes and merged edges, in the export's own (sorted) order. */
export function exploreModel(
  doc: Pick<GraphExport, 'nodes' | 'edges'>,
  families: Record<string, string> = {},
  rels: Rels = {},
  familyOrder: readonly string[] = []
): ExploreModel {
  const nodes = new Map<string, ExploreNode>();
  for (const n of doc.nodes) {
    nodes.set(n.id, {
      id: n.id,
      label: n.label || n.id,
      kind: n.kind,
      family: families[n.kind] ?? OTHER_FAMILY,
      in: 0,
      out: 0,
    });
  }
  const edges = new Map<string, ExploreEdge>();
  let dropped = 0;
  for (const e of doc.edges) {
    const src = nodes.get(e.from);
    const dst = nodes.get(e.to);
    if (!src || !dst || src === dst) {
      dropped += 1;
      continue;
    }
    const key = `${e.from}\u0000${e.to}`;
    const cls = relClass(rels?.[e.rel]?.dependent);
    const had = edges.get(key);
    if (had) {
      if (!had.rels.includes(e.rel)) had.rels.push(e.rel);
      if (CLS_RANK[cls] > CLS_RANK[had.cls]) had.cls = cls;
      continue;
    }
    edges.set(key, { source: e.from, target: e.to, rels: [e.rel], cls });
    src.out += 1;
    dst.in += 1;
  }
  const out = [...nodes.values()];
  const merged = [...edges.values()];
  for (const e of merged) e.rels.sort();
  const present = new Set(out.map((n) => n.family));
  const ordered = [
    ...familyOrder.filter((f) => present.has(f)),
    ...[...present].filter((f) => !familyOrder.includes(f)).sort(),
  ];
  return {
    nodes: out,
    edges: merged,
    families: ordered,
    isolated: out.filter((n) => n.in + n.out === 0).length,
    dropped,
  };
}

export const SIZE_MIN = 3;
export const SIZE_MAX = 22;
/** A node's radius in the layout's units: it grows with the square root of its edges, so a hub is not a blot. */
export const nodeSize = (degree: number): number =>
  Math.min(SIZE_MAX, Math.round((SIZE_MIN + 1.6 * Math.sqrt(Math.max(0, degree))) * 10) / 10);

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const SEED_RING = 320;
const SEED_STEP = 9;

/** Where a node starts: its family's corner of a ring, then a sunflower spiral by its place in the family. Data in, same numbers out. */
export function seed(
  familyIndex: number,
  familyCount: number,
  place: number
): { x: number; y: number } {
  const corner = (familyIndex / Math.max(1, familyCount)) * 2 * Math.PI;
  const r = SEED_STEP * Math.sqrt(place);
  const t = place * GOLDEN;
  return {
    x: Math.cos(corner) * SEED_RING + Math.cos(t) * r,
    y: Math.sin(corner) * SEED_RING + Math.sin(t) * r,
  };
}

export interface NodeAttrs {
  x: number;
  y: number;
  size: number;
  label: string;
  kind: string;
  family: string;
}

export const LABEL_MAX = 44;
/**
 * A name as the drawing writes it: a feature's sentence is cut, and a workflow's emoji is left out (Sigma
 * draws text from a one-colour glyph atlas, where an emoji is a blot). The picked node's card has all of it.
 */
export function shortLabel(label: string, max = LABEL_MAX): string {
  const plain =
    label
      .replace(/[\p{Extended_Pictographic}\u{FE0F}\u{200D}]/gu, '')
      .replace(/\s+/g, ' ')
      .trim() || label;
  return plain.length > max ? `${plain.slice(0, max - 1).trimEnd()}…` : plain;
}
export interface EdgeAttrs {
  label: string;
  cls: RelClass;
  /** The families of its two ends: a line fades with either. */
  sf: string;
  tf: string;
}
export type ExploreGraph = Graph<NodeAttrs, EdgeAttrs>;

/** The graph Sigma draws, every node at its seed. */
export function buildGraph(m: ExploreModel): ExploreGraph {
  const g: ExploreGraph = new Graph<NodeAttrs, EdgeAttrs>({
    type: 'directed',
    multi: false,
    allowSelfLoops: false,
  });
  const placed = new Map<string, number>();
  for (const n of m.nodes) {
    const place = placed.get(n.family) ?? 0;
    placed.set(n.family, place + 1);
    g.addNode(n.id, {
      ...seed(m.families.indexOf(n.family), m.families.length, place),
      size: nodeSize(n.in + n.out),
      label: shortLabel(n.label),
      kind: n.kind,
      family: n.family,
    });
  }
  for (const e of m.edges) {
    g.addDirectedEdge(e.source, e.target, {
      label: e.rels.join(' · '),
      cls: e.cls,
      sf: g.getNodeAttribute(e.source, 'family'),
      tf: g.getNodeAttribute(e.target, 'family'),
    });
  }
  return g;
}

/** The layout's length. It is fixed, so the drawing does not depend on how long the page waited. */
export const LAYOUT_ITERATIONS = 320;
const SHELF_COLUMNS = 56;
/** Numbers a node in the layout's array (x, y, then its memory of the last move). */
const PPN = 10;

export interface Layout {
  /** The graph being laid out. Every `step` writes where its nodes now are, so a renderer can draw it settling. */
  graph: ExploreGraph;
  /** Run up to `n` iterations; true once the graph is laid out. */
  step(n?: number): boolean;
  /** 0 to 1. */
  progress(): number;
}

/**
 * The layout, an iteration at a time, so a page can draw it between frames.
 * ForceAtlas2 moves the connected nodes; it has no random part and it keeps
 * its memory from one step to the next, so the same graph gives the same
 * drawing however the iterations are shared out among the frames. The nodes
 * with no edge sit in rows under it, in the model's order (by id, so by kind),
 * and the rows follow the drawing down as it spreads.
 */
export function startLayout(m: ExploreModel, iterations = LAYOUT_ITERATIONS): Layout {
  const graph = buildGraph(m);
  const linked = m.nodes.filter((n) => n.in + n.out > 0);
  const loose = m.nodes.filter((n) => n.in + n.out === 0);
  // The force layout runs on a copy that holds only what it moves: positions and edges.
  const work = new Graph<{ x: number; y: number }>({
    type: 'directed',
    multi: false,
    allowSelfLoops: false,
  });
  for (const n of linked)
    work.addNode(n.id, {
      x: graph.getNodeAttribute(n.id, 'x'),
      y: graph.getNodeAttribute(n.id, 'y'),
    });
  for (const e of m.edges) work.addDirectedEdge(e.source, e.target);
  const settings = {
    ...FA2_DEFAULTS,
    ...(work.order > 1
      ? { ...forceAtlas2.inferSettings(work), barnesHutOptimize: work.order > 600 }
      : {}),
  };
  // The layout's own arrays, a node at `at.get(id)`: kept across steps, which is what `forceAtlas2.assign` cannot do.
  const arrays = work.size ? fa2.graphToByteArrays(work, () => 1) : null;
  const at = new Map<string, number>();
  work.forEachNode((id) => at.set(id, at.size * PPN));
  let done = arrays ? 0 : iterations;

  /** Write where every node is: the joined ones from the layout, the others in rows under them. */
  const place = () => {
    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity;
    graph.updateEachNodeAttributes(
      (id, a) => {
        const i = at.get(id);
        if (i === undefined) return a;
        if (arrays) {
          a.x = arrays.nodes[i];
          a.y = arrays.nodes[i + 1];
        }
        minX = Math.min(minX, a.x);
        maxX = Math.max(maxX, a.x);
        minY = Math.min(minY, a.y);
        return a;
      },
      { attributes: ['x', 'y'] }
    );
    if (!loose.length) return;
    if (!at.size) {
      minX = 0;
      maxX = SEED_RING * 2;
      minY = 0;
    }
    const width = Math.max(maxX - minX, SEED_RING);
    const columns = Math.min(SHELF_COLUMNS, loose.length);
    const gap = width / columns;
    // Sigma's y axis points up: the rows go under the drawing, so below its lowest node.
    const row = new Map(loose.map((n, i) => [n.id, i]));
    graph.updateEachNodeAttributes(
      (id, a) => {
        const i = row.get(id);
        if (i === undefined) return a;
        a.x = minX + (width - gap * (columns - 1)) / 2 + (i % columns) * gap;
        a.y = minY - gap * 3 - Math.floor(i / columns) * gap;
        return a;
      },
      { attributes: ['x', 'y'] }
    );
  };
  place();
  return {
    graph,
    step(n = 1) {
      if (done >= iterations || !arrays) return true;
      const run = Math.min(Math.max(1, Math.floor(n)), iterations - done);
      for (let i = 0; i < run; i += 1) iterate(settings, arrays.nodes, arrays.edges);
      done += run;
      place();
      return done >= iterations;
    },
    progress: () => (iterations ? done / iterations : 1),
  };
}

/** The whole layout at once: a test, or a reader who asked for no motion. */
export function layoutNow(m: ExploreModel, iterations = LAYOUT_ITERATIONS): ExploreGraph {
  const l = startLayout(m, iterations);
  while (!l.step(iterations)) {
    /* one call runs what is left */
  }
  return l.graph;
}

/** A node and what it touches: what the drawing lights when the node is hovered or picked. */
export function around(g: ExploreGraph, id: string): { nodes: string[]; edges: string[] } {
  if (!id || !g.hasNode(id)) return { nodes: [], edges: [] };
  return { nodes: [id, ...g.neighbors(id)], edges: g.edges(id) };
}

/** Past this many lit nodes the drawing stops writing every name and relation: they would only cover each other. */
export const FEW = 28;

// ---- movement: the drawing changes by easing, never by a jump ----

/** How long each change takes, in milliseconds. */
export const MOTION = {
  /** The rest fading back, or returning, around what is lit. */
  dim: 220,
  /** One lit set giving way to the next. */
  swap: 170,
  /** A family leaving or coming back. */
  family: 260,
  /** The pointer must rest this long on a node before it lights (a sweep across a cluster lights nothing)… */
  enter: 45,
  /** …longer when another node is already lit… */
  change: 80,
  /** …and stay off every node this long before the light goes. */
  leave: 150,
} as const;

/** A step of `dt` ms from `value` towards `target` (both 0 to 1) at the pace of a change that takes `duration` ms. */
export function approach(value: number, target: number, dt: number, duration: number): number {
  if (duration <= 0 || value === target) return target;
  const step = Math.max(0, dt) / duration;
  return value < target ? Math.min(target, value + step) : Math.max(target, value - step);
}

/** Ease in and out: slow at both ends, 0 at 0 and 1 at 1. */
export const smooth = (t: number): number => {
  const k = Math.min(1, Math.max(0, t));
  return k * k * (3 - 2 * k);
};

/** How lit something is, 0 to 1, while the lit set that had it (`was`) gives way to the one that has it (`now`). */
export const litness = (now: boolean, was: boolean, swap: number): number =>
  now ? (was ? 1 : swap) : was ? 1 - swap : 0;

export const NODE_DIMMED = 0.1;
export const EDGE_IDLE = 0.45;
export const EDGE_DIMMED = 0.05;
export const EDGE_LIT = 0.9;
export const EDGE_SIZE = 1;
export const EDGE_SIZE_LIT = 1.6;

/** A node's opacity: whole when lit or when nothing is dimmed, faded with the rest otherwise. */
export const nodeOpacity = (lit: number, dim: number): number =>
  1 - dim * (1 - lit) * (1 - NODE_DIMMED);

/** A line's emphasis, 0 (as any line) to 1 (lit): its colour and its width follow it. */
export const edgeEmphasis = (lit: number, dim: number): number => lit * dim;

/** A line's opacity: every line alike when nothing is dimmed; then the lit ones stronger and the rest nearly gone. */
export function edgeOpacity(lit: number, dim: number): number {
  const rest = EDGE_IDLE + (EDGE_DIMMED - EDGE_IDLE) * dim;
  const top = EDGE_IDLE + (EDGE_LIT - EDGE_IDLE) * dim;
  return rest + (top - rest) * lit;
}

/** `#rrggbb` between two colours, in `steps` + 1 stops: a line's colour on its way to lit. */
export function ramp(from: string, to: string, steps = 8): string[] {
  const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const a = rgb(from);
  const b = rgb(to);
  return Array.from(
    { length: steps + 1 },
    (_x, i) =>
      `#${a
        .map((v, c) =>
          Math.round(v + ((b[c] - v) * i) / steps)
            .toString(16)
            .padStart(2, '0')
        )
        .join('')}`
  );
}

/** How long the camera takes to cross `px` of the screen: long enough to follow, never a wait. */
export const glideMs = (px: number): number =>
  Math.round(Math.min(760, Math.max(280, 240 + 0.55 * Math.max(0, px))));

export interface Box {
  width: number;
  height: number;
}

/**
 * Whether a node just picked at `at` (pixels from the stage's top left) should be
 * brought to the middle: it is near an edge of the stage, or under the picked
 * node's card (top left, `card` in size). One already in the open stays put.
 */
export function offCentre(
  at: { x: number; y: number },
  stage: Box,
  card: Box = { width: 0, height: 0 }
): boolean {
  const mx = stage.width * 0.16;
  const my = stage.height * 0.16;
  if (at.x < mx || at.x > stage.width - mx || at.y < my || at.y > stage.height - my) return true;
  return at.x < card.width && at.y < card.height;
}

/** How long the layout is seen settling, on a machine that keeps up. */
export const SETTLE_MS = 2400;

/**
 * Iterations to run in this frame, `elapsed` ms after the layout began with `done` of `total` run: enough
 * to be finished after `duration`, so a slow renderer takes larger steps instead of a longer time; never
 * fewer than one, and no more than `most`, so a frame is never held for long.
 */
export function due(
  elapsed: number,
  done: number,
  total: number,
  duration = SETTLE_MS,
  most = 24
): number {
  const owed = Math.ceil(total * Math.min(1, Math.max(0, elapsed) / Math.max(1, duration))) - done;
  return Math.min(most, Math.max(1, owed, 0), Math.max(1, total - done));
}
