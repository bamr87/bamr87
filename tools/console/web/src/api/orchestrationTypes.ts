// The three read models behind the Agents, Learning and Graph pages. Kept apart
// from types.ts (held under a size ledger, _data/architecture.yml).
//
//   GET /api/orchestration        the loop index: one record per loop
//                                 (tools/console/orchestration_api.py, fleetcore/orchestration.py,
//                                 docs/ORCHESTRATION.md); in the public snapshot too
//   GET /api/orchestration/{id}   one loop, with every setting it has and where it lives
//   GET /api/learn                outcome learning, shadow only (fleetcore/learn.py, docs/LEARNING.md);
//                                 a console's local lake, never the snapshot
//   GET /api/graph                the fleet graph (fleetcore/graph.py, docs/FLEET-GRAPH.md); a console only

/** Any value a YAML setting can hold, as JSON carries it. */
export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };

// --------------------------------------------------------------------------- orchestration/v1

export type Severity = 'error' | 'warn' | 'info';

export interface OrchFinding {
  severity: Severity;
  rule: string;
  loop: string | null;
  path: string | null;
  message: string;
}

/** scheduled · event · mention · dispatch · local (a string, so a new kind still renders). */
export type LoopKind = string;

export interface LoopSchedule {
  /** The `schedule:` key in _data/fleet.yml. */
  key: string | null;
  /** The cron that key declares (the contract). */
  contract: string | null;
  /** The crons the workflow file itself runs; null for a loop with no workflow. */
  workflow: string[] | null;
  /** The contract in words (the console adds it). */
  human: string | null;
}

export interface LoopSwitch {
  key: string;
  group: string | null;
  /** repo_variable · fleet_config · none */
  gate: string;
  name: string | null;
  semantics: 'opt_in' | 'opt_out' | null;
  default: string | null;
  /** What the switches map records (on · off · unverified). */
  state: string;
  verified: boolean;
  /** The cron the switch record restates, if any. */
  cron: string | null;
  /** The value `variables:`, or the hub's `variable_overrides:`, projects onto the repo, if one does. */
  variable_value: string | null;
  /** The fleet.yml path that value lives at. */
  variable_path?: string | null;
  flip: string | null;
}

export interface LoopAgent {
  id: string;
  kind: string;
  category: string;
  where: string | null;
  model: string | string[] | null;
  per_run_usd: number | null;
  trigger: string | null;
  switch: string | null;
  kpis: Record<string, number | null>;
  reads: string[];
  run_record: string | null;
  local_entry: string | null;
  gaps: string[];
  graph_node: string | null;
}

export interface LoopRecord {
  id: string;
  title: string;
  kind: LoopKind;
  ai: boolean;
  workflow: string | null;
  entry: string | null;
  doc: string | null;
  blocks: string[];
  /** The Loops page's card for this loop (its legacy id, outputs and operations). */
  console: { id: string; outputs: string[]; ops: string[] } | null;
  schedule: LoopSchedule;
  switches: LoopSwitch[];
  agents: LoopAgent[];
  models: string[];
  budget: { call_sites: Record<string, number>; per_run_usd: number | null };
  learning: { keys: string[]; mode: string };
  graph_node: string | null;
  findings: OrchFinding[];
}

export interface LoopSetting {
  path: string;
  value: JsonValue;
  source: string;
  /** One of the Config page's fields today. */
  editable: boolean;
  kind: string | null;
}

export interface OrchTotals {
  loops: number;
  ai: number;
  agents: number;
  by_kind: Record<string, number>;
  switches: number;
  findings: Record<Severity, number>;
}

export interface FleetAgentsRepo {
  repo: string;
  agents: number;
  with_gaps: number;
  models: string[];
}

export interface OrchestrationIndex {
  schema: string;
  available: boolean;
  /** Why the index did not load (available: false). */
  error?: string;
  hub?: string;
  sources?: string[];
  totals?: OrchTotals;
  loops: LoopRecord[];
  findings: OrchFinding[];
  fleet_agents?: { repos: number; agents: number; by_repo: FleetAgentsRepo[] };
}

export interface OrchestrationLoopDoc {
  schema: string;
  hub: string;
  loop: LoopRecord & { settings: LoopSetting[] };
}

// --------------------------------------------------------------------------- learning/v1

export interface LearnCounts {
  landed: number;
  rejected: number;
  /** Closed unaccepted in one clean-up with others: no verdict on this output. */
  bulk?: number;
  stale: number;
  working: number;
  young: number;
  unread: number;
}

/** A Beta estimate of the landing rate: mean with a credible interval. */
export interface LearnEstimate {
  a: number;
  b: number;
  mean: number;
  low: number;
  high: number;
  evidence: number;
}

/** file · slow · hold · unread */
export type LearnAdvice = string;

export interface LearnPressure {
  open: number;
  landed_per_week: number;
  weeks: number | null;
  advice: LearnAdvice;
}

export interface LearnArm {
  arm: string;
  counts: LearnCounts;
  estimate: LearnEstimate;
}

export interface LearnPlanArm {
  arm: string;
  share: number;
  slots: number;
  mean: number;
  low: number;
  high: number;
  evidence: number;
  filed_recently: number;
  actual_share: number | null;
}

export interface LearnPlan {
  loop: string;
  mode?: string;
  slots: number;
  seed: string | null;
  arms: LearnPlanArm[];
  enough?: boolean;
  pressure?: LearnPressure;
  note: string;
  arm_count?: number;
}

export interface LearnReplay {
  loop: string;
  scored: number;
  arms: number;
  brier_arm: number | null;
  brier_loop: number | null;
  skill: number | null;
  enough: boolean;
  verdict: string;
}

export interface LearnLoop {
  loop: string;
  outputs: number;
  counts: LearnCounts;
  resolved: number;
  landed_pct: number | null;
  estimate: LearnEstimate;
  median_days_to_land: number | null;
  pressure: LearnPressure;
  enough: boolean;
  arms: LearnArm[];
  arm_count?: number;
  rule?: Record<string, JsonValue>;
  plan?: LearnPlan | null;
  replay?: LearnReplay | null;
  cost?: { usd?: number; usd_per_landed?: number | null; label?: string } | null;
}

export interface LearnConfig {
  window_days: number;
  horizon_days: number;
  half_life_days: number;
  prior_strength: number;
  min_resolved: number;
  backlog_weeks: { slow: number; hold: number };
  working_labels: string[];
}

export interface LearnDoc {
  schema: string;
  available: boolean;
  /** Why the lake could not answer (available: false). */
  reason?: string;
  mode: string;
  generated_at?: string;
  config?: LearnConfig;
  source?: { path?: string; kind?: string; rows?: number; outcome_columns?: boolean };
  loops: LearnLoop[];
  notes?: string[];
  cost_label?: string;
}

// --------------------------------------------------------------------------- fleet-graph/v1

export interface GraphNodeRef {
  id: string;
  kind: string;
  label: string;
}

export interface GraphWalkNode extends GraphNodeRef {
  depth: number;
  via: { rel: string; from: string };
}

export type SeverityTally = Record<Severity, number>;

export interface GraphSummary {
  schema: string;
  hub: string;
  nodes: number;
  edges: number;
  by_kind: Record<string, number>;
  by_rel: Record<string, number>;
  /** Every (kind, relation, kind) the edges use, with how many edges: the overview's lines. */
  kind_links?: GraphKindLink[];
  /** The nodes with the most edges, in or out, most first: where a reader starts. */
  hubs?: GraphHub[];
  inputs: { path: string; present: boolean; count: number; problem: string | null }[];
  problems: string[];
  kinds?: Record<string, string>;
  rels?: Record<string, { means: string; dependent: string | null }>;
  /** kind -> family (fleetcore.graph.FAMILIES): how a drawing groups and colours the kinds. */
  families?: Record<string, string>;
  family_order?: string[];
  check?: SeverityTally;
  /** The `graph:` block of _data/fleet.yml as this graph read it: what a view uses when the caller gives no value. */
  config?: GraphConfig;
}

export interface GraphConfig {
  cache_s: number;
  depth: number;
  limit: number;
  diff_base: string;
  /** Where the values live: `file`'s `block:` (the Config page edits them). */
  file: string;
  block: string;
}

export interface GraphHub extends GraphNodeRef {
  in: number;
  out: number;
  /** `in` + `out`. */
  edges: number;
}

export interface GraphKindLink {
  from: string;
  rel: string;
  to: string;
  count: number;
}

export interface GraphHop {
  from: string;
  rel: string;
  /** `->`: the edge runs from `from` to `to`; `<-`: the other way. */
  direction: '->' | '<-';
  to: string;
}

export interface GraphPath {
  from: string;
  to: string;
  /** null: nothing connects the two. */
  length: number | null;
  hops: GraphHop[];
  /** The path had to go through containment (`owns`, `manages`): nothing else connects them. */
  containment: boolean;
  nodes?: GraphNodeRef[];
}

export interface GraphFind {
  count: number;
  nodes: GraphNodeRef[];
}

export interface GraphEdges {
  [rel: string]: { count: number; nodes: GraphNodeRef[] };
}

export interface GraphShow {
  node: GraphNodeRef & { attrs?: Record<string, JsonValue> };
  out: GraphEdges;
  in: GraphEdges;
}

export interface GraphWalk {
  node: GraphNodeRef;
  mode: 'impact' | 'lineage';
  depth: number;
  count: number;
  by_kind: Record<string, number>;
  nodes: GraphWalkNode[];
  truncated: boolean;
}

export interface GraphCheckFinding {
  rule: string;
  severity: Severity;
  node: string | null;
  message: string;
  /** The file its fix is made in. */
  file?: string;
}

export interface GraphCheck {
  tally: SeverityTally;
  by_rule: Record<string, number>;
  findings: GraphCheckFinding[];
  rules: { id: string; severity: Severity; means: string; fix: string; file?: string }[];
}

/** `report`: the change-impact report — impact by kind, what to regenerate, the findings it touches. */
export interface GraphReport {
  ref: string;
  nodes: GraphNodeRef[];
  depth: number;
  count: number;
  by_kind: Record<string, number>;
  groups: { kind: string; nodes: GraphWalkNode[] }[];
  regenerate: { node: string; label: string; by: string; how: string }[];
  findings: GraphCheckFinding[];
  /** The same, ready for a pull request body. */
  markdown: string;
}

export interface GraphDiffSides<T> {
  added: T[];
  removed: T[];
}
export interface GraphEdgeRef {
  from: string;
  rel: string;
  to: string;
}
/** `diff`: what this checkout adds to, drops from or changes in a base (a git ref, or a saved export at the CLI). */
export interface GraphDiff {
  schema: string;
  base: { label: string; nodes: number; edges: number };
  head: { label: string; nodes: number; edges: number };
  same: boolean;
  tally: {
    nodes: { added: number; removed: number; changed: number };
    edges: { added: number; removed: number };
    findings: { added: number; removed: number };
  };
  by_kind: Record<string, { added: number; removed: number; changed: number }>;
  nodes: GraphDiffSides<GraphNodeRef> & {
    changed: (GraphNodeRef & { changes: Record<string, { base: unknown; head: unknown }> })[];
  };
  edges: GraphDiffSides<GraphEdgeRef>;
  findings: GraphDiffSides<GraphCheckFinding>;
  /** Inputs one side read and the other did not. */
  inputs: { path: string; base: boolean; head: boolean }[];
  /** File nodes git ignores here (the lake, run records): whether they exist is not compared. */
  local: string[];
  truncated: boolean;
}

/** `modules`: every console module scored 0-2 on five dimensions, the lowest first (docs/MODULE-BUILDOUT.md). */
export type ModuleDimension = 'visuals' | 'tools' | 'config' | 'doors' | 'evidence';
export interface ModuleRow {
  path: string;
  label: string;
  section: string;
  file: string | null;
  in_graph: boolean;
  scores: Record<ModuleDimension, number>;
  total: number;
  why: Record<ModuleDimension, string>;
  tools: string[];
  ops: string[];
  docs: string[];
  features: string[];
}
export interface GraphModules {
  schema: string;
  dimensions: Record<ModuleDimension, string>;
  max: number;
  count: number;
  tally: Record<ModuleDimension, Record<'0' | '1' | '2', number>>;
  modules: ModuleRow[];
  inputs: string[];
}

/** `export`: the whole graph, or one kind's nodes and the edges that touch them. */
export interface GraphExport {
  schema: string;
  hub: string;
  nodes: { id: string; kind: string; label: string; attrs: Record<string, unknown> }[];
  edges: (GraphEdgeRef & Record<string, unknown>)[];
}
