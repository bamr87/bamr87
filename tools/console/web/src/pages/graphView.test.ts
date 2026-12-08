// graphView.ts holds how the fleet graph reads as lists: a walk's nodes are
// grouped by kind (kinds in name order, each group in the walk's own order), a
// node's edges are rows (outgoing first), its attributes read in one line, and
// the check's findings are grouped by rule with errors first and the
// surface-parity notes last. A search waits for two characters; a depth stays
// in 1–6. Shapes are trimmed copies of real /api/graph answers.
import { describe, expect, it } from 'vitest';
import type { GraphCheck, GraphShow, GraphWalkNode } from '../api/orchestrationTypes';
import { attrRows, clampDepth, edgeRows, findReady, groupByKind, groupCheck, searchReady, viaText } from './graphView';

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
