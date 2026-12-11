// graphView.ts holds how the fleet graph reads as lists: a walk's nodes are
// grouped by kind (kinds in name order, each group in the walk's own order), a
// node's edges are rows (outgoing first), its attributes read in one line, and
// the check's findings are grouped by rule with errors first and the
// surface-parity notes last. A search waits for two characters; a depth stays
// in 1–6. And how it reads as drawings: the neighbourhood (in on the left, out on
// the right, under relation headings, capped, neighbours opened further out),
// a walk as a tree, a path as a row, the overview of kinds, the findings per
// node, and the page's state in the URL. Shapes are trimmed copies of real
// /api/graph answers.
import { describe, expect, it } from 'vitest';
import type { GraphCheck, GraphPath, GraphShow, GraphSummary, GraphWalk, GraphWalkNode } from '../api/orchestrationTypes';
import {
  DRAW_MAX, PINS_MAX, WB_ACTIONS, WB_FIELDS, attrRows, clampDepth, cleanPins, cleanViews, cliFor, edgeRows, familyColor, findReady,
  groupByKind, groupCheck, issueFor, linkRows, mcpFor, wbReady, neighbourhood, overview, pathRow, readState, relClass, saveView, searchReady, shq,
  togglePin, viaText, walkTree, worstByNode, writeState, type WbQuery,
} from './graphView';

const W = 'workflow:bamr87/bamr87:repo-scout';
const walked = (id: string, kind: string, depth: number, rel: string, from = W): GraphWalkNode =>
  ({ id, kind, label: id.split(':').slice(1).join(':'), depth, via: { rel, from } });

describe('groupByKind', () => {
  it('groups a walk by kind, kinds in name order, each in the order walked', () => {
    const nodes = [
      walked('var:REPO_SCOUT_ENABLED', 'var', 1, 'gated_by'),
      walked('action:bamr87/bamr87:claude-auth', 'action', 1, 'uses'),
      walked('ext:actions/checkout', 'ext', 1, 'uses'),
      walked('action:bamr87/bamr87:claude-cost', 'action', 1, 'uses'),
      walked('ext:actions/setup-python', 'ext', 2, 'uses', 'action:bamr87/bamr87:setup/dash-gen'),
    ];
    expect(groupByKind(nodes).map((g) => [g.kind, g.nodes.map((n) => n.id)])).toEqual([
      ['action', ['action:bamr87/bamr87:claude-auth', 'action:bamr87/bamr87:claude-cost']],
      ['ext', ['ext:actions/checkout', 'ext:actions/setup-python']],
      ['var', ['var:REPO_SCOUT_ENABLED']],
    ]);
  });

  it('is empty for no nodes', () => {
    expect(groupByKind([])).toEqual([]);
  });

  it('says how a node was reached', () => {
    expect(viaText(walked('ext:actions/setup-python', 'ext', 2, 'uses'))).toBe('uses · depth 2');
  });
});

describe('a node', () => {
  const show: GraphShow = {
    node: { id: 'agent:ci:bamr87:repo-scout', kind: 'agent', label: 'ci:bamr87:repo-scout', attrs: { model: 'claude-sonnet-5-5', per_run_usd: 8, gaps: ['R2:missing:cost_source'] } },
    out: {
      reads: { count: 3, nodes: [{ id: 'source:registry', kind: 'source', label: 'registry' }] },
      defined_in: { count: 1, nodes: [{ id: W, kind: 'workflow', label: 'Repo Scout' }] },
    },
    in: { owns: { count: 1, nodes: [{ id: 'repo:bamr87/bamr87', kind: 'repo', label: 'bamr87/bamr87' }] } },
  };

  it('lists its edges outgoing first, each side by relation name', () => {
    expect(edgeRows(show).map((e) => [e.dir, e.rel, e.count])).toEqual([
      ['out', 'defined_in', 1],
      ['out', 'reads', 3],
      ['in', 'owns', 1],
    ]);
  });

  it('reads its attributes in one line each', () => {
    expect(attrRows(show.node.attrs)).toEqual([['model', 'claude-sonnet-5-5'], ['per_run_usd', '8'], ['gaps', 'R2:missing:cost_source']]);
    expect(attrRows(undefined)).toEqual([]);
  });
});

describe('groupCheck', () => {
  const check: Pick<GraphCheck, 'findings' | 'rules'> = {
    rules: [
      { id: 'dangling-edge', severity: 'error', means: 'an edge names a node that no builder declared', fix: 'declare the node' },
      { id: 'feature-file-missing', severity: 'warn', means: 'a feature names a missing path', fix: 'fix the path' },
      { id: 'route-without-tool', severity: 'info', means: 'a route no MCP tool calls', fix: 'add a read tool' },
    ],
    findings: [
      { rule: 'route-without-tool', severity: 'info', node: 'route:GET /api/apps', message: 'no MCP tool calls it' },
      { rule: 'command-without-operation', severity: 'info', node: 'cmd:apps', message: '`tools/dash apps` has no console operation' },
      { rule: 'feature-file-missing', severity: 'warn', node: 'feature:HUB-001', message: 'docs/x.md is not in the checkout' },
      { rule: 'route-without-tool', severity: 'info', node: 'route:GET /api/stars', message: 'no MCP tool calls it' },
      { rule: 'dangling-edge', severity: 'error', node: null, message: 'an edge to nowhere' },
    ],
  };

  it('groups by rule, errors first, the parity notes last', () => {
    expect(groupCheck(check).map((g) => [g.severity, g.rule, g.findings.length])).toEqual([
      ['error', 'dangling-edge', 1],
      ['warn', 'feature-file-missing', 1],
      ['info', 'command-without-operation', 1],
      ['info', 'route-without-tool', 2],
    ]);
  });

  it('carries what the rule means and how it is fixed, when the check names it', () => {
    const [dangling] = groupCheck(check);
    expect(dangling.means).toBe('an edge names a node that no builder declared');
    expect(dangling.fix).toBe('declare the node');
    expect(groupCheck(check).find((g) => g.rule === 'command-without-operation')?.means).toBeNull();
  });

  it('is empty when nothing is found', () => {
    expect(groupCheck({ findings: [], rules: [] })).toEqual([]);
  });
});

describe('inputs', () => {
  it('searches from two characters on, ignoring the space around them', () => {
    expect(searchReady('')).toBe(false);
    expect(searchReady(' s ')).toBe(false);
    expect(searchReady('sc')).toBe(true);
  });

  it('lists a kind’s nodes with no text, and needs two characters without a kind', () => {
    expect(findReady('', 'loop')).toBe(true);
    expect(findReady('s', '')).toBe(false);
    expect(findReady('sc', '')).toBe(true);
  });

  it('keeps a depth in 1–6, three when unreadable', () => {
    expect(clampDepth(4)).toBe(4);
    expect(clampDepth('6')).toBe(6);
    expect(clampDepth(0)).toBe(1);
    expect(clampDepth(9)).toBe(6);
    expect(clampDepth('deep')).toBe(3);
  });
});

const RELS: GraphSummary['rels'] = {
  uses: { means: 'calls', dependent: 'src' },
  publishes: { means: 'writes a file', dependent: 'dst' },
  owns: { means: 'holds', dependent: null },
  runs: { means: 'runs', dependent: 'src' },
  gated_by: { means: 'switched by', dependent: 'src' },
};
const ref = (id: string) => ({ id, kind: id.split(':')[0], label: id.split(':').slice(1).join(':') });
const showOf = (id: string, out: Record<string, string[]>, inn: Record<string, string[]>, counts: Record<string, number> = {}): GraphShow => ({
  node: ref(id),
  out: Object.fromEntries(Object.entries(out).map(([rel, ids]) => [rel, { count: counts[rel] ?? ids.length, nodes: ids.map(ref) }])),
  in: Object.fromEntries(Object.entries(inn).map(([rel, ids]) => [rel, { count: counts[rel] ?? ids.length, nodes: ids.map(ref) }])),
});

describe('relClass', () => {
  it('reads a relation\'s dependent end as depends, produces or none', () => {
    expect([relClass('src'), relClass('dst'), relClass(null), relClass(undefined)]).toEqual(['depends', 'produces', 'none', 'none']);
  });
});

describe('neighbourhood', () => {
  const focus = showOf(W, { uses: ['action:o/h:cost', 'ext:actions/checkout'], publishes: ['file:_data/x.yml'] }, { owns: ['repo:o/h'], runs: ['loop:hub/scout'] });

  it('puts what points in on the left and what it points to on the right, under relation headings', () => {
    const d = neighbourhood(focus, {}, RELS);
    const col = (id: string) => d.nodes.find((n) => n.id === id)?.col;
    expect(col(W)).toBe(0);
    expect([col('repo:o/h'), col('loop:hub/scout')]).toEqual([-1, -1]);
    expect([col('action:o/h:cost'), col('file:_data/x.yml')]).toEqual([1, 1]);
    expect(d.nodes.filter((n) => n.kind === 'head').map((n) => n.label)).toEqual(['← owns', '← runs', 'publishes →', 'uses →']);
    expect(d.nodes.find((n) => n.id === W)?.focus).toBe(true);
    expect(d.hidden).toBe(0);
  });

  it('stores every edge left to right with the arrow on the end the relation points at, and styles it by dependency', () => {
    const d = neighbourhood(focus, {}, RELS);
    const e = (rel: string) => d.edges.find((x) => x.rel === rel)!;
    expect([e('uses').source, e('uses').target, e('uses').arrow, e('uses').cls]).toEqual([W, 'action:o/h:cost', 'end', 'depends']);
    expect([e('runs').source, e('runs').target, e('runs').arrow]).toEqual(['loop:hub/scout', W, 'end']);
    expect([e('publishes').cls, e('owns').cls]).toEqual(['produces', 'none']);
  });

  it('counts what the API left out, and what the cap leaves out, in a "+N more" stand-in', () => {
    const many = showOf('repo:o/h', { owns: Array.from({ length: 40 }, (_, i) => `workflow:o/h:w${i}`) }, {}, { owns: 449 });
    const d = neighbourhood(many, {}, RELS);
    const more = d.nodes.find((n) => n.kind === 'more')!;
    expect([more.count, more.label, d.hidden]).toEqual([409, '+409 more', 409]);
    const capped = neighbourhood(many, {}, RELS, undefined, 10);
    expect(capped.nodes.filter((n) => n.node && !n.focus)).toHaveLength(10);
    expect(capped.hidden).toBe(439);
  });

  it('draws a neighbour opened in place one column further out, and joins nodes already drawn without repeating them', () => {
    const opened = { 'action:o/h:cost': showOf('action:o/h:cost', { uses: ['ext:actions/cache', 'ext:actions/checkout'] }, { uses: [W] }) };
    const d = neighbourhood(focus, opened, RELS);
    expect(d.nodes.find((n) => n.id === 'ext:actions/cache')?.col).toBe(2);
    expect(d.nodes.filter((n) => n.id === 'ext:actions/checkout')).toHaveLength(1);
    const back = d.edges.find((x) => x.source === 'action:o/h:cost' && x.target === 'ext:actions/checkout')!;
    expect(back.arrow).toBe('end');
    const left = neighbourhood(focus, { 'loop:hub/scout': showOf('loop:hub/scout', { runs: [W] }, { owns: ['repo:o/h'] }) }, RELS);
    expect(left.nodes.find((n) => n.id === 'repo:o/h')?.col).toBe(-1);   // already drawn: not moved
  });

  it('marks a node the check reports with its worst finding', () => {
    const sev = worstByNode([
      { rule: 'route-without-tool', severity: 'info', node: 'action:o/h:cost', message: '' },
      { rule: 'uses-missing', severity: 'warn', node: 'action:o/h:cost', message: '' },
      { rule: 'dangling-edge', severity: 'error', node: null, message: '' },
    ]);
    expect([...sev.entries()]).toEqual([['action:o/h:cost', 'warn']]);
    expect(neighbourhood(focus, {}, RELS, sev).nodes.find((n) => n.id === 'action:o/h:cost')?.severity).toBe('warn');
  });
});

describe('walkTree', () => {
  const w = (mode: 'impact' | 'lineage', nodes: GraphWalkNode[], count = nodes.length): GraphWalk =>
    ({ node: ref('action:o/h:cost'), mode, depth: 3, count, by_kind: {}, nodes, truncated: count > nodes.length });
  const A = 'action:o/h:cost';

  it('puts each node one column right of the one it was reached from, a parent level with the middle of its children', () => {
    const d = walkTree(w('impact', [
      walked('workflow:o/h:a', 'workflow', 1, 'uses', A), walked('workflow:o/h:b', 'workflow', 1, 'uses', A),
      walked('file:x.yml', 'file', 2, 'publishes', 'workflow:o/h:a'),
    ]), RELS);
    const at = (id: string) => d.nodes.find((n) => n.id === id)!;
    expect([at(A).col, at('workflow:o/h:a').col, at('file:x.yml').col]).toEqual([0, 1, 2]);
    expect(at('workflow:o/h:a').y).toBe(at('file:x.yml').y);
    expect(at(A).y).toBe((at('workflow:o/h:a').y + at('workflow:o/h:b').y) / 2);
    expect(at(A).focus).toBe(true);
  });

  it('draws each step the way its relation really runs', () => {
    const impact = walkTree(w('impact', [walked('workflow:o/h:a', 'workflow', 1, 'uses', A), walked('file:x.yml', 'file', 2, 'publishes', 'workflow:o/h:a')]), RELS);
    // the workflow uses the action: written workflow → action, so the arrow points left, at the action
    const uses = impact.edges.find((e) => e.rel === 'uses')!;
    expect([uses.source, uses.target, uses.arrow]).toEqual([A, 'workflow:o/h:a', 'start']);
    // the workflow publishes the file: written workflow → file
    const pub = impact.edges.find((e) => e.rel === 'publishes')!;
    expect([pub.source, pub.target, pub.arrow]).toEqual(['workflow:o/h:a', 'file:x.yml', 'end']);
    const lineage = walkTree(w('lineage', [walked('ext:actions/checkout', 'ext', 1, 'uses', A)]), RELS);
    expect(lineage.edges[0].arrow).toBe('end');
  });

  it('counts what the walk\'s limit cut', () => {
    expect(walkTree(w('impact', [walked('workflow:o/h:a', 'workflow', 1, 'uses', A)], 7), RELS).hidden).toBe(6);
  });
});

describe('pathRow', () => {
  it('lays a path out in one row and points each hop the way its relation runs', () => {
    const p: GraphPath = {
      from: 'var:X', to: 'source:usage', length: 2, containment: false,
      hops: [{ from: 'var:X', rel: 'gated_by', direction: '<-', to: 'loop:hub/p' }, { from: 'loop:hub/p', rel: 'runs', direction: '->', to: 'source:usage' }],
      nodes: [ref('var:X'), { id: 'loop:hub/p', kind: 'loop', label: 'pulse' }, ref('source:usage')],
    };
    const d = pathRow(p, RELS);
    expect(d.nodes.map((n) => [n.id, n.col])).toEqual([['var:X', 0], ['loop:hub/p', 1], ['source:usage', 2]]);
    expect(d.nodes[1].label).toBe('pulse');
    expect([d.edges[0].arrow, d.edges[1].arrow]).toEqual(['start', 'end']);
    expect(d.nodes.filter((n) => n.focus).map((n) => n.id)).toEqual(['var:X', 'source:usage']);
  });
});

describe('overview', () => {
  const s: GraphSummary = {
    schema: 'fleet-graph/v1', hub: 'o/h', nodes: 10, edges: 9, by_rel: {}, inputs: [], problems: [], rels: RELS,
    by_kind: { repo: 1, workflow: 5, action: 2, loop: 2 },
    families: { repo: 'repos', workflow: 'code', action: 'code', loop: 'control' },
    family_order: ['repos', 'code', 'control'],
    kind_links: [
      { from: 'repo', rel: 'owns', to: 'workflow', count: 5 }, { from: 'repo', rel: 'owns', to: 'loop', count: 2 },
      { from: 'workflow', rel: 'uses', to: 'action', count: 3 }, { from: 'workflow', rel: 'uses', to: 'workflow', count: 1 },
      { from: 'loop', rel: 'runs', to: 'workflow', count: 2 }, { from: 'loop', rel: 'gated_by', to: 'workflow', count: 1 },
    ],
  };

  it('draws one node per kind in columns by family, most nodes first', () => {
    const d = overview(s);
    expect(d.nodes.map((n) => [n.label, n.col, n.count])).toEqual([['repo', 0, 1], ['workflow', 1, 5], ['action', 1, 2], ['loop', 2, 2]]);
  });

  it('joins each pair of kinds once, leaves a kind\'s links to itself to the table, and names the relations on the line', () => {
    const d = overview(s);
    expect(d.edges.map((e) => e.id).sort()).toEqual(['loop|workflow', 'repo|loop', 'repo|workflow', 'workflow|action']);
    const back = d.edges.find((e) => e.id === 'loop|workflow')!;
    expect([back.source, back.target, back.arrow, back.label, back.weight]).toEqual(['kind:workflow', 'kind:loop', 'start', '2 relations · 3', 3]);
    expect(linkRows(s).find((r) => r.from === 'workflow' && r.to === 'workflow')?.count).toBe(1);
  });

  it('leaves out a hidden family with its lines', () => {
    const d = overview(s, new Set(['code']));
    expect(d.nodes.map((n) => n.label)).toEqual(['repo', 'loop']);
    expect(d.edges.map((e) => e.id)).toEqual(['repo|loop']);
  });
});

describe('familyColor', () => {
  it('maps a family to a theme role and anything else to the muted one', () => {
    expect(familyColor('code')).toBe('var(--series-1)');
    expect(familyColor(undefined)).toBe('var(--muted)');
  });
});

describe('the page state in the URL', () => {
  it('opens the node a bare ?node= names, on its neighbourhood, at the default depth', () => {
    expect(readState(new URLSearchParams('node=fleet-pulse'))).toEqual(
      { tab: 'node', node: 'fleet-pulse', mode: 'neighbourhood', depth: 3, to: '', hide: [], open: [], act: 'report', text: '', kind: '', base: '' });
    expect(readState(new URLSearchParams('')).tab).toBe('overview');
    expect(readState(new URLSearchParams('tab=nonsense&mode=sideways&depth=99')).tab).toBe('overview');
    expect(readState(new URLSearchParams('mode=sideways&depth=99'))).toMatchObject({ mode: 'neighbourhood', depth: 6 });
  });

  it('writes the shortest URL that reads back to the same state', () => {
    const st = readState(new URLSearchParams('tab=path&node=a&to=b&mode=impact&depth=2&hide=code,control&open=x,y'));
    const qs = writeState(st);
    expect(readState(qs)).toEqual(st);
    expect(writeState(readState(new URLSearchParams('node=a'))).toString()).toBe('node=a');
    expect(writeState({ ...readState(new URLSearchParams('')), depth: 5 }, 5).toString()).toBe('');
  });

  it('caps a drawing at DRAW_MAX graph nodes by default', () => {
    expect(DRAW_MAX).toBe(200);
  });

  it('keeps the workbench in the URL too, and leaves its defaults out', () => {
    const st = readState(new URLSearchParams('tab=workbench&act=diff&base=v2&text=pulse&kind=loop'));
    expect(st).toMatchObject({ tab: 'workbench', act: 'diff', base: 'v2', text: 'pulse', kind: 'loop' });
    expect(readState(writeState(st))).toEqual(st);
    expect(readState(new URLSearchParams('act=rm')).act).toBe('report');
    expect(writeState(readState(new URLSearchParams('tab=workbench'))).toString()).toBe('tab=workbench');
  });
});

const wq = (p: Partial<WbQuery>): WbQuery => ({ act: 'report', node: '', to: '', text: '', kind: '', depth: 3, base: '', ...p });

describe('the workbench', () => {
  it('offers every action the graph answers, each with its fields', () => {
    expect([...WB_ACTIONS].sort()).toEqual(['check', 'diff', 'export', 'find', 'impact', 'lineage', 'modules', 'path', 'report', 'show', 'summary']);
    expect(WB_FIELDS.path).toEqual(['node', 'to']);
    expect(WB_FIELDS.diff).toEqual(['base']);
  });

  it('runs an action only when it has the node it needs', () => {
    expect(wbReadyCase('check')).toBe(true);
    expect(wbReadyCase('diff')).toBe(true);
    expect(wbReadyCase('report')).toBe(false);
    expect(wbReadyCase('report', { node: 'fleet-pulse' })).toBe(true);
    expect(wbReadyCase('path', { node: 'a' })).toBe(false);
    expect(wbReadyCase('path', { node: 'a', to: 'b' })).toBe(true);
  });

  it('quotes for the shell only what needs it', () => {
    expect(shq('workflow:bamr87/bamr87:fleet-pulse')).toBe('workflow:bamr87/bamr87:fleet-pulse');
    expect(shq('route:GET /api/work')).toBe("'route:GET /api/work'");
    expect(shq('issue:o/hub#77')).toBe("'issue:o/hub#77'");
    expect(shq("it's")).toBe("'it'\\''s'");
    expect(shq('$(rm -rf ~)')).toBe("'$(rm -rf ~)'");
  });

  it('gives the CLI twin of each question, printing the document the page shows', () => {
    expect(cliFor(wq({ act: 'report', node: '.github/workflows/fleet-pulse.yml' }))).toBe('tools/dash graph report .github/workflows/fleet-pulse.yml --json');
    expect(cliFor(wq({ act: 'impact', node: 'claude-cost', depth: 2 }))).toBe('tools/dash graph impact claude-cost --depth 2 --json');
    expect(cliFor(wq({ act: 'path', node: 'a', to: 'route:GET /api/x' }))).toBe("tools/dash graph path a 'route:GET /api/x' --json");
    expect(cliFor(wq({ act: 'find', text: 'pulse', kind: 'loop' }))).toBe('tools/dash graph find pulse --kind loop --json');
    expect(cliFor(wq({ act: 'diff', base: 'v2' }))).toBe('tools/dash graph diff --base v2 --json');
    expect(cliFor(wq({ act: 'diff' }))).toBe('tools/dash graph diff --json');
    expect(cliFor(wq({ act: 'export', kind: 'agent' }))).toBe('tools/dash graph export --kind agent');
    expect(cliFor(wq({ act: 'show' }))).toBe('tools/dash graph show <node> --json');
    // a field another action uses is not carried over
    expect(cliFor(wq({ act: 'check', node: 'x', base: 'v2', kind: 'loop' }))).toBe('tools/dash graph check --json');
    expect(cliFor(wq({ act: 'modules', node: 'x', kind: 'loop' }))).toBe('tools/dash graph modules --json');
  });

  it('gives the MCP twin with only the arguments the action takes', () => {
    expect(mcpFor(wq({ act: 'report', node: 'n', depth: 4, base: 'ignored' }))).toBe('fleet_graph({"action":"report","node":"n","depth":4})');
    expect(mcpFor(wq({ act: 'diff', base: 'origin/main' }))).toBe('fleet_graph({"action":"diff","base":"origin/main"})');
    expect(mcpFor(wq({ act: 'summary', node: 'x' }))).toBe('fleet_graph({"action":"summary"})');
    expect(mcpFor(wq({ act: 'modules', depth: 5 }))).toBe('fleet_graph({"action":"modules"})');
  });
});

const wbReadyCase = (act: WbQuery['act'], p: Partial<WbQuery> = {}) => wbReady(wq({ act, ...p }));

describe('a finding to act on', () => {
  const group = { means: 'an agent reads a data source that nothing is declared to write', fix: 'give it a writer', file: '_data/fleet.yml' };

  it('becomes an issue to copy: what, why, the fix, where, and how to know it is done', () => {
    const { title, body } = issueFor({ rule: 'source-without-writer', severity: 'warn', node: 'source:usage', message: 'usage is read by 2 agent(s)' }, group);
    expect(title).toBe('graph: source-without-writer — usage');
    expect(body).toContain('reports a **warn** `source-without-writer` on `source:usage`');
    expect(body).toContain('> usage is read by 2 agent(s)');
    expect(body).toContain('**Fix:** give it a writer.');
    expect(body).toContain('**Where:** `_data/fleet.yml`');
    expect(body).toContain('- [ ] `tools/dash graph check --rule source-without-writer` no longer reports `source:usage`.');
  });

  it("names the finding's own file over the rule's", () => {
    const { body } = issueFor({ rule: 'uses-missing', severity: 'warn', node: 'action:o/hub:gone', message: 'm', file: '.github/workflows/caller.yml' }, group);
    expect(body).toContain('**Where:** `.github/workflows/caller.yml`');
  });

  it('carries the file into each check group', () => {
    const groups = groupCheck({ findings: [{ rule: 'r', severity: 'warn', node: null, message: 'm' }], rules: [{ id: 'r', severity: 'warn', means: 'x', fix: 'y', file: 'a.yml' }] });
    expect(groups[0].file).toBe('a.yml');
  });
});

describe('pins and saved views', () => {
  it('pins a node newest first, unpins it again, and keeps at most PINS_MAX', () => {
    expect(togglePin(['a'], 'b')).toEqual(['b', 'a']);
    expect(togglePin(['b', 'a'], 'b')).toEqual(['a']);
    const many = Array.from({ length: PINS_MAX }, (_, i) => `n${i}`);
    expect(togglePin(many, 'new')).toHaveLength(PINS_MAX);
    expect(togglePin(many, 'new')[0]).toBe('new');
  });

  it('saves a view by name, replacing one of the same name, and ignores a blank name', () => {
    const v = saveView([{ name: 'a', search: 'tab=check' }], 'b', 'node=x');
    expect(v.map((x) => x.name)).toEqual(['b', 'a']);
    expect(saveView(v, ' a ', 'tab=path')).toEqual([{ name: 'a', search: 'tab=path' }, { name: 'b', search: 'node=x' }]);
    expect(saveView(v, '  ', 'x')).toBe(v);
  });

  it('reads back only well-formed entries from storage', () => {
    expect(cleanPins(['a', 3, null, 'b'])).toEqual(['a', 'b']);
    expect(cleanPins('a')).toEqual([]);
    expect(cleanViews([{ name: 'a', search: 'x' }, { name: 1 }, null, 'z'])).toEqual([{ name: 'a', search: 'x' }]);
  });
});
