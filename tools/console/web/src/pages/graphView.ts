// The rules the Graph page and the Agents page's Lineage tab apply to the fleet
// graph (/api/graph, fleetcore/graph.py, docs/FLEET-GRAPH.md): nodes grouped by
// kind, a node's edges as rows, the check's findings grouped by rule and
// severity — and the drawings (docs/prd/GRAPH-MODULE.md G1): the four layouts
// the canvas renders, as pure functions, so a drawing reads the same on every
// load and is tested without a browser. Nothing here fetches or renders.
import type {
  GraphCheck, GraphCheckFinding, GraphNodeRef, GraphPath, GraphShow, GraphSummary, GraphWalk, GraphWalkNode, JsonValue, Severity,
} from '../api/orchestrationTypes';
import { formatValue } from './agentsView';

export const MIN_SEARCH = 2;
export const DEPTHS = [1, 2, 3, 4, 5, 6] as const;

/** A search fires from two characters on. */
export const searchReady = (text: string): boolean => text.trim().length >= MIN_SEARCH;

/** A find is asked for two characters or more, or for a kind alone (every node of that kind, by id). */
export const findReady = (text: string, kind: string): boolean => searchReady(text) || Boolean(kind);

/** A walk depth kept inside what the API takes (1–6). */
export const clampDepth = (n: unknown): number => {
  const v = typeof n === 'number' ? n : Number.parseInt(String(n ?? ''), 10);
  return Number.isFinite(v) ? Math.min(6, Math.max(1, Math.round(v))) : 3;
};

/** Nodes grouped by kind, kinds in name order, each group in the order it came (the walk's own: depth first). */
export function groupByKind<T extends GraphNodeRef>(nodes: T[]): { kind: string; nodes: T[] }[] {
  const groups = new Map<string, T[]>();
  for (const n of nodes) {
    const g = groups.get(n.kind);
    if (g) g.push(n);
    else groups.set(n.kind, [n]);
  }
  return [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([kind, list]) => ({ kind, nodes: list }));
}

/** How a walked node was reached: the relation and how many hops out ("uses · depth 2"). */
export const viaText = (n: Pick<GraphWalkNode, 'via' | 'depth'>): string => `${n.via.rel} · depth ${n.depth}`;

export interface EdgeRow {
  dir: 'out' | 'in';
  rel: string;
  count: number;
  nodes: GraphNodeRef[];
}

/** A node's edges as rows: outgoing first, then incoming, each by relation name. */
export function edgeRows(show: Pick<GraphShow, 'out' | 'in'>): EdgeRow[] {
  const side = (dir: 'out' | 'in') =>
    Object.entries(show[dir] ?? {}).sort((a, b) => a[0].localeCompare(b[0])).map(([rel, e]) => ({ dir, rel, count: e.count, nodes: e.nodes }));
  return [...side('out'), ...side('in')];
}

/** A node's attributes as [name, value] rows in one line each. */
export function attrRows(attrs: Record<string, JsonValue> | undefined): [string, string][] {
  return Object.entries(attrs ?? {}).map(([k, v]) => [k, formatValue(v)]);
}

export interface CheckGroup {
  rule: string;
  severity: Severity;
  means: string | null;
  fix: string | null;
  /** The file the fix is made in. */
  file: string | null;
  findings: GraphCheckFinding[];
}

const ORDER: Severity[] = ['error', 'warn', 'info'];

/** The check's findings grouped by rule, errors first, then warnings, then the surface-parity notes (info). */
export function groupCheck(doc: Pick<GraphCheck, 'findings' | 'rules'>): CheckGroup[] {
  const rules = new Map((doc.rules ?? []).map((r) => [r.id, r]));
  const groups = new Map<string, CheckGroup>();
  for (const f of doc.findings) {
    let g = groups.get(f.rule);
    if (!g) {
      const r = rules.get(f.rule);
      g = { rule: f.rule, severity: f.severity, means: r?.means ?? null, fix: r?.fix ?? null, file: r?.file ?? null, findings: [] };
      groups.set(f.rule, g);
    }
    g.findings.push(f);
  }
  return [...groups.values()].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) || a.rule.localeCompare(b.rule));
}

// --------------------------------------------------------------------------- //
// drawings — what the canvas (GraphCanvas.tsx) renders, laid out here
// --------------------------------------------------------------------------- //
// Every drawing reads left to right in columns. An edge is stored from the node
// in the left-hand column to the one in the right-hand column, and `arrow` says
// which end the relation points at, so the arrow always follows the relation as
// the CLI writes it (`—uses→`). The line's style says whether it carries a
// dependency (RELS in fleetcore/graph.py): the source depends on the target, the
// target depends on the source, or neither (containment and reference).

export const NODE_W = 232;
export const NODE_H = 48;
export const HEAD_H = 22;
const COL_GAP = 96;
const ROW_GAP = 10;
const GROUP_GAP = 18;
/** The most graph nodes one drawing shows; the rest are counted in a "+N more" stand-in. */
export const DRAW_MAX = 200;

export type RelClass = 'depends' | 'produces' | 'none';

/** A relation's class from its `dependent` end: `src` — the source depends on the target; `dst` — the reverse. */
export const relClass = (dependent: string | null | undefined): RelClass =>
  dependent === 'src' ? 'depends' : dependent === 'dst' ? 'produces' : 'none';

export interface DrawNode {
  /** Unique in the drawing: a graph node's id, or `head:…` (a relation heading) or `more:…` (a stand-in). */
  id: string;
  /** The graph kind, or `head` / `more`. */
  kind: string;
  label: string;
  x: number;
  y: number;
  col: number;
  /** The graph node it stands for; null for a heading or a stand-in. */
  node: string | null;
  focus?: boolean;
  /** Overview: how many nodes of the kind. A stand-in: how many it stands for. */
  count?: number;
  severity?: Severity | null;
}

export interface DrawEdge {
  id: string;
  /** The node in the left-hand column (or the upper one, in one column). */
  source: string;
  target: string;
  rel: string;
  cls: RelClass;
  /** Which end the relation points at; `start` when it runs right to left. */
  arrow: 'start' | 'end';
  label?: string;
  /** Overview: how many graph edges the line stands for. */
  weight?: number;
}

export interface Drawing {
  nodes: DrawNode[];
  edges: DrawEdge[];
  /** Graph nodes the drawing left out (over DRAW_MAX, or past a walk's limit). */
  hidden: number;
}

type Rels = GraphSummary['rels'];
type Sev = Map<string, Severity>;

const colX = (col: number): number => col * (NODE_W + COL_GAP);

/** The relation `a → b` (as written), stored left to right by column. */
function orient(a: string, b: string, rel: string, cols: Map<string, number>, rels: Rels, label?: string): DrawEdge {
  const ca = cols.get(a) ?? 0;
  const cb = cols.get(b) ?? 0;
  const forward = ca <= cb;
  return {
    id: `${a}|${rel}|${b}`, source: forward ? a : b, target: forward ? b : a, rel,
    cls: relClass(rels?.[rel]?.dependent), arrow: forward ? 'end' : 'start', label,
  };
}

/** Stack each column's entries top to bottom, centred on y = 0. */
function stack(columns: Map<number, DrawNode[]>): void {
  for (const [col, list] of columns) {
    let y = 0;
    for (const n of list) {
      if (n.kind === 'head' && y > 0) y += GROUP_GAP;  // a gap above every relation group but the first
      n.x = colX(col);
      n.y = y;
      y += (n.kind === 'head' ? HEAD_H + 2 : NODE_H + ROW_GAP);
    }
    const shift = -(y - ROW_GAP) / 2;
    for (const n of list) n.y += shift;
  }
}

const node = (ref: GraphNodeRef, col: number, sev?: Sev): DrawNode => ({
  id: ref.id, kind: ref.kind, label: ref.label, x: 0, y: 0, col, node: ref.id, severity: sev?.get(ref.id) ?? null,
});

/**
 * A node's neighbourhood: what points in on the left, what it points to on the
 * right, each side grouped under its relation. `open` holds the `show` of each
 * neighbour opened in place: one on the right adds what it points to one column
 * further right, one on the left what points into it one column further left.
 */
export function neighbourhood(focus: GraphShow, open: Record<string, GraphShow> = {}, rels: Rels = {}, sev?: Sev, max = DRAW_MAX): Drawing {
  const columns = new Map<number, DrawNode[]>();
  const cols = new Map<string, number>();
  const edges = new Map<string, DrawEdge>();
  let budget = max;
  let hidden = 0;
  const push = (col: number, n: DrawNode) => {
    const list = columns.get(col);
    if (list) list.push(n);
    else columns.set(col, [n]);
  };
  const root = focus.node.id;
  push(0, { ...node(focus.node, 0, sev), focus: true });
  cols.set(root, 0);

  const spread = (from: string, doc: GraphShow, side: 'in' | 'out', col: number) => {
    for (const [rel, group] of Object.entries(doc[side] ?? {}).sort((a, b) => a[0].localeCompare(b[0]))) {
      const fresh = group.nodes.filter((r) => !cols.has(r.id));
      if (fresh.length || group.count > group.nodes.length) push(col, { id: `head:${col}:${from}:${rel}`, kind: 'head', label: side === 'out' ? `${rel} →` : `← ${rel}`, x: 0, y: 0, col, node: null });
      let left = group.count - group.nodes.length;
      for (const ref of group.nodes) {
        if (!cols.has(ref.id)) {
          if (budget <= 0) {
            left += 1;
            continue;
          }
          budget -= 1;
          cols.set(ref.id, col);
          push(col, node(ref, col, sev));
        }
        const [a, b] = side === 'out' ? [from, ref.id] : [ref.id, from];
        const e = orient(a, b, rel, cols, rels);
        edges.set(e.id, e);
      }
      if (left > 0) {
        hidden += left;
        const more = `more:${col}:${from}:${rel}`;
        push(col, { id: more, kind: 'more', label: `+${left} more`, x: 0, y: 0, col, node: null, count: left });
        cols.set(more, col);
        const [a, b] = side === 'out' ? [from, more] : [more, from];
        const e = orient(a, b, rel, cols, rels);
        edges.set(e.id, e);
      }
    }
  };
  spread(root, focus, 'in', -1);
  spread(root, focus, 'out', 1);
  // Opened neighbours, nearest column first so a ring grows outwards in order.
  const pending = Object.keys(open).filter((id) => id !== root);
  for (let ring = 1; pending.length && ring < 8; ring += 1) {
    for (const id of [...pending]) {
      const col = cols.get(id);
      if (col === undefined || Math.abs(col) !== ring) continue;
      pending.splice(pending.indexOf(id), 1);
      spread(id, open[id], col > 0 ? 'out' : 'in', col > 0 ? col + 1 : col - 1);
    }
  }
  stack(columns);
  return { nodes: [...columns.values()].flat(), edges: [...edges.values()], hidden };
}

/** The real direction of a walk's step, from the walk's mode and the relation's dependent end. */
function walkEdge(parent: string, child: string, rel: string, mode: 'impact' | 'lineage', rels: Rels): [string, string] {
  const dep = rels?.[rel]?.dependent;
  // impact: the child depends on the parent; lineage: the parent depends on the child.
  const dependent = mode === 'impact' ? child : parent;
  const needed = mode === 'impact' ? parent : child;
  return dep === 'dst' ? [needed, dependent] : [dependent, needed];
}

/**
 * A walk as a tree: the node in column 0 and each node one column right of the
 * one it was reached from, a parent level with the middle of its children.
 */
export function walkTree(w: GraphWalk, rels: Rels = {}, sev?: Sev): Drawing {
  const kids = new Map<string, GraphWalkNode[]>();
  for (const n of w.nodes) {
    const list = kids.get(n.via.from);
    if (list) list.push(n);
    else kids.set(n.via.from, [n]);
  }
  for (const list of kids.values()) list.sort((a, b) => a.kind.localeCompare(b.kind) || a.id.localeCompare(b.id));
  const out: DrawNode[] = [];
  const cols = new Map<string, number>();
  let row = 0;
  const place = (ref: GraphNodeRef, depth: number): number => {
    const me = { ...node(ref, depth, sev), focus: depth === 0 };
    out.push(me);
    cols.set(ref.id, depth);
    const children = kids.get(ref.id) ?? [];
    let y: number;
    if (!children.length) {
      y = row * (NODE_H + ROW_GAP);
      row += 1;
    } else {
      const ys = children.map((c) => place(c, depth + 1));
      y = (ys[0] + ys[ys.length - 1]) / 2;
    }
    me.x = colX(depth);
    me.y = y;
    return y;
  };
  const rootY = place(w.node, 0);
  for (const n of out) n.y -= rootY + NODE_H / 2;
  const edges = w.nodes.map((n) => {
    const [a, b] = walkEdge(n.via.from, n.id, n.via.rel, w.mode, rels);
    return orient(a, b, n.via.rel, cols, rels, n.via.rel);
  });
  return { nodes: out, edges, hidden: Math.max(0, w.count - w.nodes.length) };
}

/** A path as one row, left to right, each hop labelled with its relation. */
export function pathRow(p: GraphPath, rels: Rels = {}, sev?: Sev): Drawing {
  const ids = [p.from, ...p.hops.map((h) => h.to)];
  const refs = new Map((p.nodes ?? []).map((n) => [n.id, n]));
  const cols = new Map(ids.map((id, i) => [id, i]));
  const nodes = ids.map((id, i): DrawNode => {
    const ref = refs.get(id) ?? { id, kind: id.split(':')[0], label: id.split(':').slice(1).join(':') };
    return { ...node(ref, i, sev), x: colX(i), y: -NODE_H / 2, focus: i === 0 || i === ids.length - 1 };
  });
  const edges = p.hops.map((h) => {
    const [a, b] = h.direction === '->' ? [h.from, h.to] : [h.to, h.from];
    return orient(a, b, h.rel, cols, rels, h.rel);
  });
  return { nodes, edges, hidden: 0 };
}

export interface KindLinkRow {
  from: string;
  to: string;
  count: number;
  rels: { rel: string; count: number }[];
}

/** The kind links joined per pair of kinds, most edges first; a kind's links to itself kept as rows too. */
export function linkRows(s: Pick<GraphSummary, 'kind_links'>): KindLinkRow[] {
  const pairs = new Map<string, KindLinkRow>();
  for (const l of s.kind_links ?? []) {
    const key = `${l.from}|${l.to}`;
    let row = pairs.get(key);
    if (!row) {
      row = { from: l.from, to: l.to, count: 0, rels: [] };
      pairs.set(key, row);
    }
    row.count += l.count;
    row.rels.push({ rel: l.rel, count: l.count });
  }
  for (const row of pairs.values()) row.rels.sort((a, b) => b.count - a.count || a.rel.localeCompare(b.rel));
  return [...pairs.values()].sort((a, b) => b.count - a.count || a.from.localeCompare(b.from) || a.to.localeCompare(b.to));
}

/**
 * The overview: one node per kind, in columns by family (FAMILY_ORDER), and one
 * line per pair of kinds the edges join. A kind's links to itself are left to
 * the table. Families in `hide` are left out with their lines.
 */
export function overview(s: GraphSummary, hide: ReadonlySet<string> = new Set()): Drawing {
  const families = s.families ?? {};
  const order = s.family_order ?? [...new Set(Object.values(families))];
  const columns = new Map<number, DrawNode[]>();
  const cols = new Map<string, number>();
  let col = 0;
  for (const fam of order) {
    if (hide.has(fam)) continue;
    const kinds = Object.entries(s.by_kind).filter(([k]) => (families[k] ?? '') === fam).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    if (!kinds.length) continue;
    columns.set(col, kinds.map(([k, n]): DrawNode => ({ id: `kind:${k}`, kind: k, label: k, x: 0, y: 0, col, node: null, count: n })));
    for (const [k] of kinds) cols.set(`kind:${k}`, col);
    col += 1;
  }
  stack(columns);
  const edges = linkRows(s)
    .filter((r) => r.from !== r.to && cols.has(`kind:${r.from}`) && cols.has(`kind:${r.to}`))
    .map((r) => {
      const top = r.rels[0];
      const e = orient(`kind:${r.from}`, `kind:${r.to}`, top.rel, cols, s.rels, r.rels.length === 1 ? `${top.rel} · ${r.count}` : `${r.rels.length} relations · ${r.count}`);
      return { ...e, id: `${r.from}|${r.to}`, weight: r.count, cls: r.rels.length === 1 ? e.cls : 'none' as RelClass };
    });
  return { nodes: [...columns.values()].flat(), edges, hidden: 0 };
}

/** The worst finding on each node the check names. */
export function worstByNode(findings: readonly GraphCheckFinding[]): Map<string, Severity> {
  const out = new Map<string, Severity>();
  for (const f of findings) {
    if (!f.node) continue;
    const was = out.get(f.node);
    if (!was || ORDER.indexOf(f.severity) < ORDER.indexOf(was)) out.set(f.node, f.severity);
  }
  return out;
}

/** A family's colour: a theme role validated in both colour schemes (theme.ts), never a value of its own. */
export const FAMILY_COLOR: Record<string, string> = {
  repos: 'var(--ansi-green)', code: 'var(--series-1)', control: 'var(--series-2)',
  agents: 'var(--ansi-magenta)', surfaces: 'var(--ansi-blue)', governance: 'var(--ansi-yellow)',
};
export const familyColor = (family: string | undefined): string => FAMILY_COLOR[family ?? ''] ?? 'var(--muted)';

// --------------------------------------------------------------------------- //
// the page's state, in the URL so a drawing can be shared
// --------------------------------------------------------------------------- //
export const TABS = ['overview', 'node', 'path', 'check', 'workbench'] as const;
export type GraphTab = (typeof TABS)[number];
export const MODES = ['neighbourhood', 'impact', 'lineage'] as const;
export type NodeMode = (typeof MODES)[number];

export interface GraphState {
  tab: GraphTab;
  node: string;
  mode: NodeMode;
  depth: number;
  /** The path's other end. */
  to: string;
  /** Families left out of the overview. */
  hide: string[];
  /** Neighbours opened in place on the neighbourhood drawing. */
  open: string[];
  /** The workbench's action and the fields only it uses (node, to and depth are shared). */
  act: WbAction;
  text: string;
  kind: string;
  base: string;
}

const pick = <T extends string>(v: string | null, all: readonly T[], fallback: T): T => (all as readonly string[]).includes(v ?? '') ? (v as T) : fallback;
const list = (v: string | null): string[] => (v ?? '').split(',').map((x) => x.trim()).filter(Boolean);

/** The state a URL holds; a bare `?node=` (every link into the page) opens that node. */
export function readState(sp: URLSearchParams, depth = 3): GraphState {
  const node = sp.get('node') ?? '';
  return {
    tab: pick(sp.get('tab'), TABS, node ? 'node' : 'overview'),
    node,
    mode: pick(sp.get('mode'), MODES, 'neighbourhood'),
    depth: sp.has('depth') ? clampDepth(sp.get('depth')) : depth,
    to: sp.get('to') ?? '',
    hide: list(sp.get('hide')),
    open: list(sp.get('open')),
    act: pick(sp.get('act'), WB_ACTIONS, 'report'),
    text: sp.get('text') ?? '',
    kind: sp.get('kind') ?? '',
    base: sp.get('base') ?? '',
  };
}

/** The shortest URL for a state: a value equal to its default is left out. */
export function writeState(s: GraphState, depth = 3): URLSearchParams {
  const qs = new URLSearchParams();
  if (s.tab !== (s.node ? 'node' : 'overview')) qs.set('tab', s.tab);
  if (s.node) qs.set('node', s.node);
  if (s.mode !== 'neighbourhood') qs.set('mode', s.mode);
  if (s.depth !== depth) qs.set('depth', String(s.depth));
  if (s.to) qs.set('to', s.to);
  if (s.hide.length) qs.set('hide', s.hide.join(','));
  if (s.open.length) qs.set('open', s.open.join(','));
  if (s.act !== 'report') qs.set('act', s.act);
  if (s.text) qs.set('text', s.text);
  if (s.kind) qs.set('kind', s.kind);
  if (s.base) qs.set('base', s.base);
  return qs;
}

// --------------------------------------------------------------------------- //
// the workbench — every action of the graph, with its CLI and MCP twins
// --------------------------------------------------------------------------- //
export const WB_ACTIONS = ['report', 'diff', 'find', 'show', 'impact', 'lineage', 'path', 'check', 'modules', 'export', 'summary'] as const;
export type WbAction = (typeof WB_ACTIONS)[number];
export type WbField = 'node' | 'to' | 'text' | 'kind' | 'depth' | 'base';

/** What each action asks for, in the order the form shows it. */
export const WB_FIELDS: Record<WbAction, WbField[]> = {
  report: ['node', 'depth'], diff: ['base'], find: ['text', 'kind'], show: ['node'], impact: ['node', 'depth'],
  lineage: ['node', 'depth'], path: ['node', 'to'], check: [], modules: [], export: ['kind'], summary: [],
};

/** One line on what an action answers: the workbench's picker says it. */
export const WB_SAYS: Record<WbAction, string> = {
  report: 'What depends on a node or a hub file, what to regenerate and the findings it touches, as Markdown for a PR',
  diff: 'What this checkout adds to or drops from a branch, tag or commit: nodes, edges, findings',
  find: 'Nodes whose id or label holds the text',
  show: 'One node with every edge in and out',
  impact: 'What depends on a node: what breaks or goes stale when it changes',
  lineage: 'What a node depends on',
  path: 'The shortest chain of relations between two nodes',
  check: 'The findings, each with its fix and the file to make it in',
  modules: "Every console module scored on visuals, tools, config, doors and evidence, the lowest first: the next build-out's order",
  export: 'The whole graph as JSON, or one kind of node and the edges that touch it',
  summary: 'Counts by kind and relation, and every input read',
};

export interface WbQuery { act: WbAction; node: string; to: string; text: string; kind: string; depth: number; base: string }

/** Whether the action has what it needs to run. */
export const wbReady = (q: WbQuery): boolean =>
  !WB_FIELDS[q.act].includes('node') || (Boolean(q.node.trim()) && (q.act !== 'path' || Boolean(q.to.trim())));

/** A word as the shell needs it: bare when it is safe, else single-quoted. */
export const shq = (s: string): string => /^[A-Za-z0-9_./:@%+=,-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`;

/** The same question at a terminal: `tools/dash graph …`, printing the document the page shows. */
export function cliFor(q: WbQuery, depth = 3): string {
  const f = WB_FIELDS[q.act];
  const words = ['tools/dash', 'graph', q.act];
  if (q.act === 'find' && q.text) words.push(shq(q.text));
  if (f.includes('node')) words.push(q.node ? shq(q.node) : '<node>');
  if (q.act === 'path') words.push(q.to ? shq(q.to) : '<node>');
  if (f.includes('kind') && q.kind) words.push('--kind', q.kind);
  if (f.includes('depth') && q.depth !== depth) words.push('--depth', String(q.depth));
  if (q.act === 'diff' && q.base) words.push('--base', shq(q.base));
  if (q.act !== 'export') words.push('--json');
  return words.join(' ');
}

/** The same question from an agent: the `fleet_graph` MCP tool's arguments. */
export function mcpFor(q: WbQuery, depth = 3): string {
  const args: Record<string, string | number> = { action: q.act };
  const f = WB_FIELDS[q.act];
  if (f.includes('node') && q.node) args.node = q.node;
  if (f.includes('to') && q.to) args.to = q.to;
  if (f.includes('text') && q.text) args.text = q.text;
  if (f.includes('kind') && q.kind) args.kind = q.kind;
  if (f.includes('depth') && q.depth !== depth) args.depth = q.depth;
  if (f.includes('base') && q.base) args.base = q.base;
  return `fleet_graph(${JSON.stringify(args)})`;
}

/** A finding as a GitHub issue's title and body, to copy: the page files nothing. */
export function issueFor(f: GraphCheckFinding, g: Pick<CheckGroup, 'means' | 'fix' | 'file'>): { title: string; body: string } {
  const where = f.file ?? g.file;
  const node = f.node ? f.node.split(':').slice(1).join(':') : f.rule;
  const lines = [
    `The fleet graph's check reports a **${f.severity}** \`${f.rule}\`${f.node ? ` on \`${f.node}\`` : ''}:`, '', `> ${f.message}`, '',
    ...(g.means ? [`**What it means:** ${g.means}.`, ''] : []),
    ...(g.fix ? [`**Fix:** ${g.fix}.`, ''] : []),
    ...(where ? [`**Where:** \`${where}\``, ''] : []),
    '## Acceptance criteria', '', `- [ ] \`tools/dash graph check --rule ${f.rule}\` no longer reports ${f.node ? `\`${f.node}\`` : 'it'}.`, '',
    `Found by \`tools/dash graph check\` (docs/FLEET-GRAPH.md).`,
  ];
  return { title: `graph: ${f.rule} — ${node}`, body: lines.join('\n') };
}

// --------------------------------------------------------------------------- //
// pins and saved views — this browser's own (lib/prefs), never the server's
// --------------------------------------------------------------------------- //
export const PINS_KEY = 'graph.pins';
export const VIEWS_KEY = 'graph.views';
export const PINS_MAX = 12;
export const VIEWS_MAX = 20;
export interface SavedView { name: string; search: string }

/** A node pinned, or unpinned when it already is; the newest first, at most PINS_MAX. */
export const togglePin = (pins: string[], id: string, max = PINS_MAX): string[] =>
  pins.includes(id) ? pins.filter((p) => p !== id) : [id, ...pins].slice(0, max);

/** A view saved under a name (the same name replaces it); the newest first, at most VIEWS_MAX. */
export function saveView(views: SavedView[], name: string, search: string, max = VIEWS_MAX): SavedView[] {
  const n = name.trim();
  if (!n) return views;
  return [{ name: n, search }, ...views.filter((v) => v.name !== n)].slice(0, max);
}

/** Only well-formed entries survive a read: a browser's storage is not trusted to hold what we wrote. */
export const cleanPins = (v: unknown): string[] => Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string').slice(0, PINS_MAX) : [];
export const cleanViews = (v: unknown): SavedView[] => Array.isArray(v)
  ? v.filter((x): x is SavedView => Boolean(x) && typeof x.name === 'string' && typeof x.search === 'string').slice(0, VIEWS_MAX)
  : [];
