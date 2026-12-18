// The Graph page's Explore tab (docs/prd/GRAPH-MODULE.md § Explore): the whole
// fleet graph at once — every node and edge of `export` — drawn by Sigma.js
// (WebGL, MIT; the engine under Gephi Lite) over graphology, laid out by
// ForceAtlas2. Sigma does the drawing, the zoom and pan, the label culling and
// the node drag; this file hands it the graph (graphExplore.ts), the theme's
// colours, and what to light: the node the pointer rests on, or the picked
// one, with everything it touches. Nothing here changes by a jump: the layout
// is drawn settling, a light fades in and out and from one node to the next, a
// family fades away, and the camera glides (all of it at once for a reader who
// asked for reduced motion). A picked node is the page's `node`, so the Node
// and Path tabs open on it. A canvas has no keyboard path: the Node tab's
// search and lists are this drawing's twin. Loaded only when the tab opens.
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import {
  ActionIcon,
  Badge,
  Button,
  CloseButton,
  Group,
  Loader,
  Paper,
  Stack,
  Text,
  Tooltip,
  Transition,
  useComputedColorScheme,
} from '@mantine/core';
import { useFullscreenElement, useReducedMotion } from '@mantine/hooks';
import {
  IconArrowsMaximize,
  IconArrowsMinimize,
  IconFocusCentered,
  IconMinus,
  IconPlus,
} from '@tabler/icons-react';
import Sigma, { DEFAULT_STYLES } from 'sigma';
import { extremityArrow, layerPlain, pathLine } from 'sigma/rendering';
import { useGraph } from '../api/hooks';
import type { GraphExport, GraphSummary } from '../api/orchestrationTypes';
import { Load, Mono } from '../components/ui';
import c from './GraphExplore.module.css';
import { FamilyChips, NodePicker } from './GraphParts';
import {
  EDGE_SIZE,
  EDGE_SIZE_LIT,
  FEW,
  LAYOUT_ITERATIONS,
  MOTION,
  approach,
  around,
  due,
  edgeEmphasis,
  edgeOpacity,
  exploreModel,
  glideMs,
  layoutNow,
  litness,
  nodeOpacity,
  offCentre,
  ramp,
  smooth,
  startLayout,
  type ExploreGraph,
  type ExploreModel,
} from './graphExplore';
import { FAMILY_COLOR, type GraphState } from './graphView';

/**
 * Whether the reader asked for reduced motion, known on the first render (the page is never rendered on
 * a server): read an effect later, the drawing would have started to move before it was told not to.
 */
const useStill = (): boolean => useReducedMotion(false, { getInitialValueInEffect: false });

/** Stops between a line's colour and a lit line's. */
const STOPS = 8;

interface Palette {
  ink: string;
  muted: string;
  surface: string;
  panel: string;
  /** family -> colour, resolved from the theme's variables: WebGL takes no `var()`. */
  families: Record<string, string>;
  /** A line's colour on its way to lit: `muted` first, `ink` last. */
  edge: string[];
}

/** The theme's colours as hex, read through a probe inside `host` so the active colour scheme decides. */
function readPalette(host: HTMLElement, families: readonly string[]): Palette {
  const probe = document.createElement('span');
  probe.style.display = 'none';
  host.appendChild(probe);
  const ctx = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext(
    '2d',
    { willReadFrequently: true }
  );
  const hex = (css: string, fallback: string): string => {
    probe.style.color = css;
    const seen = getComputedStyle(probe).color;
    if (!ctx || !seen) return fallback;
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = seen;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
    return a ? `#${[r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('')}` : fallback;
  };
  const p: Palette = {
    ink: hex('var(--ink)', '#20262c'),
    muted: hex('var(--muted)', '#6b7580'),
    surface: hex('var(--surface)', '#ffffff'),
    panel: hex('var(--panel)', '#e8ecf0'),
    families: {},
    edge: [],
  };
  p.edge = ramp(p.muted, p.ink, STOPS);
  for (const f of families) p.families[f] = hex(FAMILY_COLOR[f] ?? 'var(--muted)', p.muted);
  probe.remove();
  return p;
}

const FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif';

/** No family is fading when a renderer starts. */
const NO_FAMILY: Record<string, number> = {};

/**
 * The renderer, and what Sigma is told: one arrowed line per edge, a node in its
 * family's colour, and the lit subgraph drawn over a faded rest. What is lit is
 * two flags an item (`isActive`: in the lit set; `wasActive`: in the one before)
 * and three numbers on the graph that the component eases frame by frame: `dim`
 * (how far the rest has faded), `swap` (how far the last lit set has given way)
 * and `gone` (how far each hidden family has faded). The rules that turn them
 * into an opacity, a width and a colour are graphExplore.ts's.
 */
const createRenderer = (graph: ExploreGraph, el: HTMLElement, p: Palette, still: boolean) =>
  new Sigma(graph, el, {
    customNodeState: { isActive: false, wasActive: false, isPicked: false },
    customEdgeState: { isActive: false, wasActive: false },
    customGraphState: { fewActive: false, dim: 0, swap: 1, gone: NO_FAMILY },
    primitives: {
      depthLayers: ['edges', 'nodes', 'topEdges', 'activeNodes', 'topNodes'],
      edges: {
        paths: [pathLine()],
        extremities: [extremityArrow()],
        layers: [layerPlain()],
        label: { color: p.ink, textBorder: { width: 4, color: p.surface } },
      },
    },
    styles: {
      stage: { background: p.surface },
      nodes: [
        DEFAULT_STYLES.nodes,
        {
          color: { attribute: 'family', dict: p.families, defaultValue: p.muted },
          labelColor: p.ink,
          labelSize: 12,
          labelFont: FONT,
          backdropColor: p.panel,
          backdropShadowColor: 'rgba(0, 0, 0, 0.35)',
          opacity: (a, s, g) =>
            nodeOpacity(
              s.isPicked || s.isHovered ? 1 : litness(s.isActive, s.wasActive, g.swap),
              g.dim
            ) *
            (1 - (g.gone[a.family] ?? 0)),
        },
        // A name goes once its node is more than half faded, and comes back the same way.
        {
          when: (a, s, g) =>
            (g.gone[a.family] ?? 0) > 0 ||
            (g.dim >= 0.5 && !s.isActive && !s.isPicked && !s.isHovered),
          then: { labelVisibility: 'hidden' },
        },
        { whenState: 'isActive', then: { depth: 'activeNodes' } },
        {
          when: (_a, s, g) => s.isActive && g.fewActive && g.dim >= 0.5,
          then: { labelVisibility: 'visible' },
        },
        {
          whenState: 'isPicked',
          then: { depth: 'topNodes', labelVisibility: 'visible', backdropVisibility: 'visible' },
        },
        { whenState: 'isHovered', then: { depth: 'topNodes' } },
      ],
      edges: [
        DEFAULT_STYLES.edges,
        {
          color: (_a, s, g) =>
            p.edge[
              Math.round(edgeEmphasis(litness(s.isActive, s.wasActive, g.swap), g.dim) * STOPS)
            ],
          size: (_a, s, g) =>
            EDGE_SIZE +
            (EDGE_SIZE_LIT - EDGE_SIZE) *
              edgeEmphasis(litness(s.isActive, s.wasActive, g.swap), g.dim),
          opacity: (a, s, g) =>
            edgeOpacity(litness(s.isActive, s.wasActive, g.swap), g.dim) *
            (1 - Math.max(g.gone[a.sf] ?? 0, g.gone[a.tf] ?? 0)),
          head: 'arrow',
          labelVisibility: 'hidden',
          labelColor: p.ink,
          labelSize: 11,
          labelFont: FONT,
        },
        { whenState: 'isActive', then: { depth: 'topEdges' } },
        {
          when: (_a, s, g) => s.isActive && g.fewActive && g.dim >= 0.5,
          then: { labelVisibility: 'visible' },
        },
      ],
    },
    settings: {
      // Sizes stay in the layout's own units (Sigma 4's default), so nodes keep their spacing in any box; a
      // name is written once its node is drawn this many pixels wide, so the hubs first and more with each zoom.
      autoRescaleContent: 'nodes',
      labelRenderedSizeThreshold: 3.2,
      labelDensity: 1,
      labelGridCellSize: 120,
      renderEdgeLabels: true,
      enableNodeDrag: false,
      minCameraRatio: 0.02,
      maxCameraRatio: 2.5,
      stagePadding: 28,
      hideEdgesOnMove: false,
      // A notch of the wheel is a smaller step taken a little longer, and a thrown pan coasts further.
      zoomingRatio: 1.5,
      zoomDuration: still ? 0 : 300,
      doubleClickZoomingDuration: still ? 0 : 320,
      inertiaDuration: still ? 0 : 320,
      inertiaRatio: 3.5,
    },
  });

type Renderer = ReturnType<typeof createRenderer>;
type View = ReturnType<ReturnType<Renderer['getCamera']>['getState']>;

// One layout per export document: coming back to the tab does not lay the graph out again.
const LAID = new WeakMap<object, ExploreGraph>();

interface Laying {
  /** The graph to draw: there from the first frame, its nodes moving until `settled`. Null only while a reader who asked for no motion waits. */
  graph: ExploreGraph | null;
  settled: boolean;
  /** 0 to 1. */
  progress: number;
}

/**
 * The layout, run a few iterations a frame on the graph the renderer is already drawing, so it is seen
 * settling. It keeps to a schedule, so a slow renderer shows larger steps, not a longer wait; `progress`
 * is told in steps, not every frame. With `still` it is worked out unseen and shown once.
 */
function useLayout(doc: GraphExport, model: ExploreModel, still: boolean): Laying {
  const [state, setState] = useState<Laying>(() => {
    const had = LAID.get(doc);
    return { graph: had ?? null, settled: Boolean(had), progress: had ? 1 : 0 };
  });
  useEffect(() => {
    const had = LAID.get(doc);
    if (had) {
      setState({ graph: had, settled: true, progress: 1 });
      return;
    }
    if (still) {
      setState({ graph: null, settled: false, progress: 0 });
      const timer = window.setTimeout(() => {
        const g = layoutNow(model);
        LAID.set(doc, g);
        setState({ graph: g, settled: true, progress: 1 });
      }, 0);
      return () => window.clearTimeout(timer);
    }
    const layout = startLayout(model);
    setState({ graph: layout.graph, settled: false, progress: 0 });
    let frame = 0;
    let told = 0;
    let began = 0;
    const tick = (now: number) => {
      began ||= now;
      const done = layout.step(
        due(now - began, Math.round(layout.progress() * LAYOUT_ITERATIONS), LAYOUT_ITERATIONS)
      );
      if (done) {
        LAID.set(doc, layout.graph);
        setState({ graph: layout.graph, settled: true, progress: 1 });
        return;
      }
      const at = layout.progress();
      if (at - told >= 0.04) {
        told = at;
        setState({ graph: layout.graph, settled: false, progress: at });
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [doc, model, still]);
  return state;
}

interface LitSet {
  nodes: string[];
  edges: string[];
}
const NONE: LitSet = { nodes: [], edges: [] };

/** The picked node's card, top left of the stage: a node picked under it is brought out. */
const CARD = { width: 380, height: 170 };

function Canvas({
  graph,
  model,
  picked,
  hide,
  onPick,
  focus,
  settled,
}: {
  graph: ExploreGraph;
  model: ExploreModel;
  picked: string;
  hide: readonly string[];
  onPick: (id: string) => void;
  /** A node to bring to the middle (a search hit, the node the URL names), with a counter so the same node can be asked twice. */
  focus: { id: string; n: number };
  /** The layout is done: nodes can be dragged and the frame no longer follows them. */
  settled: boolean;
}) {
  const scheme = useComputedColorScheme('dark');
  const still = useStill();
  const host = useRef<HTMLDivElement>(null);
  const sigma = useRef<Renderer | null>(null);
  /** What is lit: the node it is lit around, its set, and the set it replaced (still fading out). */
  const lit = useRef<{ centre: string; now: LitSet; was: LitSet }>({
    centre: '',
    now: NONE,
    was: NONE,
  });
  const hovered = useRef('');
  const pickedRef = useRef(picked);
  const clicked = useRef('');
  const dragging = useRef(false);
  const intent = useRef(0);
  const view = useRef<View | null>(null);
  const owed = useRef('');
  /** The fades in progress, as plain progress 0 to 1 (eased when handed to Sigma). */
  const fade = useRef({
    dim: 0,
    dimTo: 0,
    swap: 1,
    gone: new Map<string, { at: number; to: number }>(),
    frame: 0,
    last: 0,
  });
  const calm = useRef(still);
  calm.current = still;
  const pick = useRef(onPick);
  pick.current = onPick;
  const [shown, setShown] = useState(false);
  const { ref: fullRef, toggle, fullscreen } = useFullscreenElement<HTMLDivElement>();
  const ms = (d: number) => (calm.current ? 0 : d);

  /** A family that has faded out is hidden for good (no hover, no name); one coming back is drawn again first. */
  const syncHidden = useCallback(() => {
    const r = sigma.current;
    if (!r) return;
    const off = new Set(
      [...fade.current.gone].filter(([, f]) => f.at === 1 && f.to === 1).map(([fam]) => fam)
    );
    graph.forEachNode((id, a) => r.setNodeState(id, { isHidden: off.has(a.family) }));
    graph.forEachEdge((id, a) => r.setEdgeState(id, { isHidden: off.has(a.sf) || off.has(a.tf) }));
  }, [graph]);

  /** One frame of every fade in progress; it asks for the next while anything is still moving. */
  const tick = useCallback(
    (now: number) => {
      const r = sigma.current;
      const f = fade.current;
      f.frame = 0;
      if (!r) return;
      const dt = Math.min(64, Math.max(0, now - f.last));
      f.last = now;
      f.dim = approach(f.dim, f.dimTo, dt, ms(MOTION.dim));
      f.swap = approach(f.swap, 1, dt, ms(MOTION.swap));
      let moving = f.dim !== f.dimTo || f.swap !== 1;
      let families = false;
      let arrived = false;
      for (const fam of f.gone.values()) {
        if (fam.at === fam.to) continue;
        fam.at = approach(fam.at, fam.to, dt, ms(MOTION.family));
        families = true;
        if (fam.at === fam.to) arrived = true;
        else moving = true;
      }
      const gone = families
        ? Object.fromEntries([...f.gone].map(([k, v]) => [k, smooth(v.at)]))
        : r.getGraphState().gone;
      r.setGraphState({ dim: smooth(f.dim), swap: smooth(f.swap), gone });
      if (arrived) syncHidden();
      // The rest is whole again and nothing is lit: the last lit set is let go, which changes nothing to see.
      const l = lit.current;
      if (f.dim === 0 && !l.centre && (l.now.nodes.length || l.was.nodes.length)) {
        r.setNodesState(l.was.nodes, { wasActive: false });
        r.setEdgesState(l.was.edges, { wasActive: false });
        r.setNodesState(l.now.nodes, { isActive: false, wasActive: false });
        r.setEdgesState(l.now.edges, { isActive: false, wasActive: false });
        l.now = NONE;
        l.was = NONE;
      }
      if (moving) f.frame = requestAnimationFrame(tick);
    },
    [syncHidden]
  );

  const run = useCallback(() => {
    const f = fade.current;
    if (f.frame) return;
    f.last = performance.now();
    f.frame = requestAnimationFrame(tick);
  }, [tick]);

  /** Light the surroundings of the node the pointer rests on, or of the picked one; fade the rest. */
  const light = useCallback(() => {
    const r = sigma.current;
    if (!r) return;
    const l = lit.current;
    const f = fade.current;
    const centre = hovered.current || pickedRef.current;
    if (centre === l.centre) return;
    l.centre = centre;
    if (!centre) {
      // The light goes: what was lit stays as it is while the rest comes back, so nothing dips on the way.
      f.dimTo = 0;
      run();
      return;
    }
    const next = around(graph, centre);
    r.setNodesState(l.was.nodes, { wasActive: false });
    r.setEdgesState(l.was.edges, { wasActive: false });
    r.setNodesState(l.now.nodes, { wasActive: true, isActive: false });
    r.setEdgesState(l.now.edges, { wasActive: true, isActive: false });
    r.setNodesState(next.nodes, { isActive: true });
    r.setEdgesState(next.edges, { isActive: true });
    // With nothing dimmed there is no set to give way: the new one is simply lit as the rest fades.
    f.swap = f.dim === 0 || !l.now.nodes.length ? 1 : 0;
    l.was = l.now;
    l.now = next;
    f.dimTo = next.nodes.length ? 1 : 0;
    r.setGraphState({ fewActive: next.nodes.length <= FEW, swap: smooth(f.swap) });
    run();
  }, [graph, run]);

  /** The pointer is on `node`, or on none: the light follows once it has rested there. */
  const point = useCallback(
    (node: string) => {
      if (dragging.current) return;
      window.clearTimeout(intent.current);
      const wait = !node
        ? MOTION.leave
        : hovered.current && hovered.current !== node
          ? MOTION.change
          : MOTION.enter;
      intent.current = window.setTimeout(() => {
        hovered.current = node;
        light();
      }, ms(wait));
    },
    [light]
  );

  /**
   * Where a node is: for the camera (the framed graph, 0 to 1 across the frame) and on the stage in pixels. Read
   * from the graph, not from what the renderer last drew: that is a frame behind while positions are changing.
   */
  const where = useCallback(
    (id: string) => {
      const r = sigma.current;
      if (!r || !graph.hasNode(id)) return null;
      const at = { x: graph.getNodeAttribute(id, 'x'), y: graph.getNodeAttribute(id, 'y') };
      const px = r.graphToViewport(at);
      const stage = r.getDimensions();
      return {
        r,
        to: r.graphToFramedGraph(at),
        px,
        stage,
        far: Math.hypot(px.x - stage.width / 2, px.y - stage.height / 2),
      };
    },
    [graph]
  );

  /** Glide to a node, zooming in if the view is wide: a search hit, the node the URL names, the card's Centre. */
  const centre = useCallback(
    (id: string) => {
      const w = where(id);
      if (!w) return;
      const cam = w.r.getCamera();
      const ratio = Math.min(cam.getState().ratio, 0.22);
      void cam.animate(
        { ...w.to, ratio },
        {
          duration: ms(glideMs(w.far) + (ratio < cam.getState().ratio ? 160 : 0)),
          easing: 'cubicInOut',
        }
      );
    },
    [where]
  );

  /** A node picked by a click is followed only if it sits near the stage's edge or under its own card. */
  const follow = useCallback(
    (id: string) => {
      const w = where(id);
      if (!w || !offCentre(w.px, w.stage, CARD)) return;
      void w.r.getCamera().animate(w.to, { duration: ms(glideMs(w.far)), easing: 'cubicInOut' });
    },
    [where]
  );

  // The renderer: made once per graph and colour scheme (its colours are fixed at creation). The camera is
  // kept across, so changing the theme does not move the view; what is lit and hidden is applied again below.
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const r = createRenderer(graph, el, readPalette(el, model.families), still);
    sigma.current = r;
    if (view.current) r.getCamera().setState(view.current);
    const f = fade.current;
    lit.current = { centre: '', now: NONE, was: NONE };
    Object.assign(f, { dim: 0, dimTo: 0, swap: 1, gone: new Map() });
    r.on('enterNode', ({ node }) => point(node));
    r.on('leaveNode', () => point(''));
    // A dragged node stays lit, and the nodes it is dragged across do not take the light.
    r.on('nodeDragStart', ({ node }) => {
      window.clearTimeout(intent.current);
      dragging.current = true;
      hovered.current = node;
      light();
    });
    r.on('nodeDragEnd', () => {
      dragging.current = false;
    });
    r.on('clickNode', ({ node }) => {
      clicked.current = node;
      pick.current(node);
    });
    r.on('clickStage', () => pick.current(''));
    r.once('afterRender', () => setShown(true));
    return () => {
      view.current = r.getCamera().getState();
      window.clearTimeout(intent.current);
      cancelAnimationFrame(f.frame);
      f.frame = 0;
      hovered.current = '';
      dragging.current = false;
      sigma.current = null;
      r.kill();
    };
  }, [graph, model.families, scheme, still, light, point]);

  // While the layout settles the frame follows the drawing. Once it has, the frame is fixed (a node dragged
  // past the edge must not rescale everything) and nodes can be dragged.
  useEffect(() => {
    const r = sigma.current;
    if (!r) return;
    r.setSetting('autoRescale', settled ? 'once' : true);
    r.setSetting('enableNodeDrag', settled);
  }, [settled, graph, scheme, still]);

  // The picked node: marked, its surroundings lit while the pointer rests on nothing, and brought into view if a click picked it.
  useEffect(() => {
    const r = sigma.current;
    if (!r) return;
    const was = pickedRef.current;
    if (was && was !== picked && graph.hasNode(was)) r.setNodeState(was, { isPicked: false });
    if (picked && graph.hasNode(picked)) r.setNodeState(picked, { isPicked: true });
    pickedRef.current = picked;
    light();
    // Not while the layout is still moving everything: the frame is following the drawing then.
    if (picked && clicked.current === picked && settled) follow(picked);
    clicked.current = '';
  }, [picked, graph, scheme, still, settled, light, follow]);

  // A hidden family fades out, its nodes and every edge that touches one, and fades back in. A renderer
  // that starts with one hidden (the address named it, or the theme changed) simply does not draw it.
  const hidden = hide.join(',');
  useEffect(() => {
    const r = sigma.current;
    if (!r) return;
    const f = fade.current;
    const off = new Set(hidden ? hidden.split(',') : []);
    const fresh = f.gone.size === 0;
    for (const fam of model.families) {
      const g = f.gone.get(fam) ?? { at: 0, to: 0 };
      g.to = off.has(fam) ? 1 : 0;
      if (fresh || calm.current) g.at = g.to;
      f.gone.set(fam, g);
    }
    syncHidden();
    r.setGraphState({ gone: Object.fromEntries([...f.gone].map(([k, v]) => [k, smooth(v.at)])) });
    run();
  }, [hidden, graph, model.families, scheme, still, run, syncHidden]);

  // A node asked for is glided to once the layout has stopped moving it, and after the frame that draws
  // where it stopped: until then the renderer's frame is the one before. It is owed until then, so a
  // renderer made again in the meantime still pays it; once paid, a new renderer keeps the view instead.
  useEffect(() => {
    owed.current = focus.id;
  }, [focus]);
  useEffect(() => {
    const r = sigma.current;
    if (!r || !owed.current || !settled) return;
    const go = () => {
      const id = owed.current;
      owed.current = '';
      if (id) centre(id);
    };
    r.once('afterRender', go);
    r.scheduleRefresh();
    return () => {
      r.removeListener('afterRender', go);
    };
  }, [focus, settled, centre, graph, scheme, still]);
  useEffect(() => {
    sigma.current?.resize(true).refresh();
  }, [fullscreen]);

  const zoom = (by: number) => {
    const cam = sigma.current?.getCamera();
    if (cam)
      void cam.animate(
        { ratio: cam.getState().ratio * by },
        { duration: ms(260), easing: 'cubicOut' }
      );
  };
  const fit = () =>
    void sigma.current
      ?.getCamera()
      .animate({ x: 0.5, y: 0.5, ratio: 1, angle: 0 }, { duration: ms(520), easing: 'cubicInOut' });

  return (
    <div ref={fullRef} className={c.wrap} data-testid="graph-explore-canvas">
      <div
        ref={host}
        className={c.stage}
        role="img"
        data-shown={shown || undefined}
        aria-label={`The fleet graph: ${model.nodes.length.toLocaleString()} nodes and ${model.edges.length.toLocaleString()} edges, coloured by family. The Node tab lists the same nodes and edges.`}
      />
      <Group gap={4} className={c.tools}>
        <Tooltip label="Zoom in">
          <ActionIcon variant="default" aria-label="Zoom in" onClick={() => zoom(1 / 1.6)}>
            <IconPlus size={16} />
          </ActionIcon>
        </Tooltip>
        <Tooltip label="Zoom out">
          <ActionIcon variant="default" aria-label="Zoom out" onClick={() => zoom(1.6)}>
            <IconMinus size={16} />
          </ActionIcon>
        </Tooltip>
        <Tooltip label="Fit the whole graph">
          <ActionIcon variant="default" aria-label="Fit the whole graph" onClick={fit}>
            <IconFocusCentered size={16} />
          </ActionIcon>
        </Tooltip>
        <Tooltip label={fullscreen ? 'Leave full screen' : 'Full screen'}>
          <ActionIcon
            variant="default"
            aria-label={fullscreen ? 'Leave full screen' : 'Full screen'}
            onClick={() => void toggle()}
          >
            {fullscreen ? <IconArrowsMinimize size={16} /> : <IconArrowsMaximize size={16} />}
          </ActionIcon>
        </Tooltip>
      </Group>
    </div>
  );
}

function Picked({
  model,
  id,
  set,
  centre,
  style,
}: {
  model: ExploreModel;
  id: string;
  set: (p: Partial<GraphState>) => void;
  centre: () => void;
  style?: CSSProperties;
}) {
  const n = useMemo(() => model.nodes.find((x) => x.id === id), [model, id]);
  if (!n) return null;
  return (
    <Paper withBorder p="xs" className={c.picked} style={style} data-testid="graph-explore-picked">
      <Stack gap={6}>
        <Group gap={6} justify="space-between" wrap="nowrap">
          <Group gap={6} wrap="nowrap">
            <Badge size="xs" variant="light" color="gray" tt="none">
              {n.kind}
            </Badge>
            <Text size="sm" fw={600} lineClamp={1}>
              {n.label}
            </Text>
          </Group>
          <CloseButton
            size="sm"
            aria-label="Clear the picked node"
            onClick={() => set({ node: '', open: [] })}
          />
        </Group>
        <Mono dim>{n.id}</Mono>
        <Text size="xs" c="dimmed">
          {n.in} in · {n.out} out · {n.family}
        </Text>
        <Group gap={6} wrap="wrap">
          <Button
            size="compact-xs"
            variant="light"
            onClick={() => set({ tab: 'node', mode: 'neighbourhood', open: [] })}
          >
            Neighbourhood
          </Button>
          <Button
            size="compact-xs"
            variant="default"
            onClick={() => set({ tab: 'node', mode: 'impact', open: [] })}
          >
            Impact
          </Button>
          <Button
            size="compact-xs"
            variant="default"
            onClick={() => set({ tab: 'node', mode: 'lineage', open: [] })}
          >
            Lineage
          </Button>
          <Button size="compact-xs" variant="default" onClick={() => set({ tab: 'path' })}>
            Path from here
          </Button>
          <Button size="compact-xs" variant="subtle" onClick={centre}>
            Centre
          </Button>
        </Group>
      </Stack>
    </Paper>
  );
}

function Explorer({
  doc,
  s,
  st,
  set,
}: {
  doc: GraphExport;
  s: GraphSummary;
  st: GraphState;
  set: (p: Partial<GraphState>) => void;
}) {
  const still = useStill();
  const model = useMemo(
    () => exploreModel(doc, s.families ?? {}, s.rels ?? {}, s.family_order ?? []),
    [doc, s]
  );
  const { graph, settled, progress } = useLayout(doc, model, still);
  // The node the URL names is brought to the middle once, when the drawing has settled.
  const [focus, setFocus] = useState(() => ({ id: st.node, n: 0 }));
  // The card keeps its node while it fades away.
  const [card, setCard] = useState(st.node);
  useEffect(() => {
    if (st.node) setCard(st.node);
  }, [st.node]);
  const count = (fam: string) => model.nodes.filter((n) => n.family === fam).length;
  return (
    <Stack gap="sm" data-testid="graph-explore">
      <Text size="sm" c="dimmed">
        Every node and edge at once, drawn by Sigma.js and laid out by force: what is joined pulls
        together, so a repo, a source or a shared action shows as a hub. Scroll to zoom, drag to pan
        or to move a node, rest the pointer on a node to light what it touches, click it to pick it.
      </Text>
      <Group gap="sm" wrap="wrap" align="flex-end" justify="space-between">
        <FamilyChips
          families={model.families}
          hide={st.hide}
          setHide={(hide) => set({ hide })}
          testId="graph-explore-families"
          text={(fam) => `${fam} · ${count(fam).toLocaleString()}`}
        />
        <div className={c.find}>
          <NodePicker
            label="find a node"
            value={st.node}
            testId="graph-explore-find"
            onPick={(n) => {
              set({ node: n, open: [] });
              setFocus((f) => ({ id: n, n: f.n + 1 }));
            }}
          />
        </div>
      </Group>
      {graph ? (
        <div className={c.frame}>
          <Canvas
            graph={graph}
            model={model}
            picked={st.node}
            hide={st.hide}
            focus={focus}
            settled={settled}
            onPick={(id) => set({ node: id, open: [] })}
          />
          <Transition
            mounted={Boolean(st.node)}
            transition="fade-down"
            duration={still ? 0 : 180}
            timingFunction="ease-out"
          >
            {(style) => (
              <Picked
                style={style}
                model={model}
                id={st.node || card}
                set={set}
                centre={() => setFocus((f) => ({ id: st.node, n: f.n + 1 }))}
              />
            )}
          </Transition>
          <Transition
            mounted={!settled}
            transition="fade"
            duration={still ? 0 : 320}
            timingFunction="ease"
          >
            {(style) => (
              <div
                className={c.settling}
                style={style}
                role="status"
                data-testid="graph-explore-laying"
              >
                <Loader size={12} />
                <Text size="xs">Settling the layout</Text>
                <span className={c.bar} aria-hidden>
                  <span style={{ width: `${Math.round(progress * 100)}%` }} />
                </span>
              </div>
            )}
          </Transition>
        </div>
      ) : (
        <Group gap="sm" className={c.laying} role="status" data-testid="graph-explore-laying">
          <Loader size="sm" />
          <Text size="sm" c="dimmed">
            Laying out {model.nodes.length.toLocaleString()} nodes
          </Text>
        </Group>
      )}
      <Text size="xs" c="dimmed">
        {model.nodes.length.toLocaleString()} nodes · {model.edges.length.toLocaleString()} lines
        (relations between the same two nodes share one)
        {model.isolated
          ? ` · the ${model.isolated.toLocaleString()} nodes with no edge sit in rows under the drawing`
          : ''}
        {model.dropped ? ` · ${model.dropped} edge(s) not drawn` : ''}. A size is a node's edges.
        The Node tab lists the same graph for a keyboard or a screen reader.
      </Text>
    </Stack>
  );
}

export function GraphExplore({
  s,
  st,
  set,
}: {
  s: GraphSummary;
  st: GraphState;
  set: (p: Partial<GraphState>) => void;
}) {
  const doc = useGraph('export');
  return (
    <Load q={doc} rows={8}>
      {(d) => <Explorer doc={d} s={s} st={st} set={set} />}
    </Load>
  );
}
