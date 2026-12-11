// The Graph page: the fleet graph (/api/graph, fleetcore/graph.py,
// docs/FLEET-GRAPH.md, ADR 0010) — registries, workflows, switches, agents,
// features, decisions and the four operator surfaces as one model — drawn and
// explorable (docs/prd/GRAPH-MODULE.md): the overview of kinds and how they
// join, a node's neighbourhood with neighbours opened in place, what it impacts
// and what it depends on as trees, the path between two nodes, the check with
// each finding's fix, and the workbench (every action, with its terminal and
// MCP twins; the change-impact report; the diff against a branch). Every
// drawing keeps its lists below it as the keyboard and screen-reader twin. The
// state lives in the URL, so a view can be shared or saved (in this browser,
// with the pins). It reads the checkout, so it needs a console. Layouts and
// rules live in graphView.ts.
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useQueries } from '@tanstack/react-query';
import { ActionIcon, Accordion, Badge, Button, Group, SegmentedControl, Stack, Tabs, Text, Tooltip } from '@mantine/core';
import { IconArrowsExchange, IconFileText, IconPin, IconPinnedOff } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { graphQuery, useGraph } from '../api/hooks';
import type { GraphShow, GraphSummary, Severity } from '../api/orchestrationTypes';
import { Banner, Empty, Load, LocalOnly, Mono, PageHeader, Section } from '../components/ui';
import { GraphCanvas } from './GraphCanvas';
import { Check, KindTiles, Legend, LinkTable, NodePicker, NodeView, SavedViews, Search, usePrefList } from './GraphParts';
import { Workbench } from './GraphWorkbench';
import {
  MODES, PINS_KEY, cleanPins, neighbourhood, overview, pathRow, readState, togglePin, walkTree, worstByNode, writeState,
  type Drawing, type GraphState, type NodeMode,
} from './graphView';

function Hidden({ d }: { d: Drawing }) {
  return d.hidden ? <Text size="xs" c="dimmed">{d.hidden} more not drawn: the lists below have every one.</Text> : null;
}

function OverviewTab({ s, hide, setHide, pickKind }: { s: GraphSummary; hide: string[]; setHide: (h: string[]) => void; pickKind: (k: string) => void }) {
  const drawing = useMemo(() => overview(s, new Set(hide)), [s, hide]);
  return (
    <Stack gap="sm" data-testid="graph-overview">
      <Text size="sm" c="dimmed">Every kind of node, in columns by family, and a line for each pair of kinds the edges join — thicker for more edges. Click a kind to list its nodes; hide a family to see the rest.</Text>
      <Legend s={s} hide={hide} setHide={setHide} />
      <GraphCanvas drawing={drawing} families={s.families ?? {}} label="The fleet graph's kinds and the relations between them" onPick={(id) => pickKind(id.replace(/^kind:/, ''))} />
      <KindTiles s={s} pickKind={pickKind} />
      <Accordion variant="separated">
        <Accordion.Item value="links">
          <Accordion.Control><Text size="sm">Every pair of kinds the edges join, as a table</Text></Accordion.Control>
          <Accordion.Panel><LinkTable s={s} /></Accordion.Panel>
        </Accordion.Item>
      </Accordion>
    </Stack>
  );
}

function NodeDrawing({ s, st, set, sev, pinned, pin }: {
  s: GraphSummary; st: GraphState; set: (p: Partial<GraphState>) => void; sev: Map<string, Severity>; pinned: boolean; pin: () => void;
}) {
  const walk = st.mode !== 'neighbourhood';
  const focus = useGraph('show', { node: st.node }, !walk);  // no limit: the `graph.limit` setting's
  const opened = useQueries({ queries: (walk ? [] : st.open).map((id) => graphQuery('show', { node: id })) });
  const tree = useGraph(st.mode === 'lineage' ? 'lineage' : 'impact', { node: st.node, depth: st.depth, limit: 200 }, walk);
  const open = useMemo(() => {
    const out: Record<string, GraphShow> = {};
    opened.forEach((q, i) => { if (q.data) out[st.open[i]] = q.data; });
    return out;
  }, [opened, st.open]);
  const recentre = (id: string) => set({ node: id, open: [] });
  const families = s.families ?? {};
  return (
    <Stack gap="xs" data-testid="graph-drawing">
      <Group gap="sm" wrap="wrap" justify="space-between">
        <SegmentedControl size="xs" value={st.mode} onChange={(v) => set({ mode: v as NodeMode, open: [] })} aria-label="What to draw"
          data={MODES.map((m) => ({ value: m, label: m === 'neighbourhood' ? 'Neighbourhood' : m === 'impact' ? 'Impact — what depends on it' : 'Lineage — what it needs' }))} />
        <Group gap="xs">
          {st.open.length && !walk ? <Badge variant="light" tt="none">{st.open.length} opened in place</Badge> : null}
          <Tooltip label={pinned ? 'Unpin it' : 'Pin it: pinned nodes stay above the search, in this browser'}>
            <ActionIcon variant={pinned ? 'light' : 'default'} onClick={pin} aria-label={pinned ? `Unpin ${st.node}` : `Pin ${st.node}`} aria-pressed={pinned} data-testid="graph-pin">
              {pinned ? <IconPinnedOff size={16} /> : <IconPin size={16} />}
            </ActionIcon>
          </Tooltip>
          <Button size="xs" variant="default" leftSection={<IconFileText size={14} />} onClick={() => set({ tab: 'workbench', act: 'report' })} data-testid="graph-report">
            Change-impact report
          </Button>
        </Group>
      </Group>
      <Legend s={s} />
      {walk ? (
        <Load q={tree}>
          {(w) => {
            const d = walkTree(w, s.rels, sev);
            return (
              <>
                <GraphCanvas drawing={d} families={families} onPick={recentre}
                  label={`${st.mode === 'impact' ? 'What depends on' : 'What is needed by'} ${w.node.id}, within ${w.depth} steps`} />
                <Text size="xs" c="dimmed">{w.count} node(s) within depth {w.depth}. Click one to centre on it.</Text>
                <Hidden d={d} />
              </>
            );
          }}
        </Load>
      ) : (
        <Load q={focus}>
          {(f) => {
            const d = neighbourhood(f, open, s.rels, sev);
            return (
              <>
                <GraphCanvas drawing={d} families={families} onPick={recentre} onOpen={(id) => set({ open: [...st.open.filter((x) => x !== id), id] })}
                  label={`The neighbourhood of ${f.node.id}: what points to it on the left, what it points to on the right`} />
                <Text size="xs" c="dimmed">Left: what points to it. Right: what it points to. Click a node to centre on it; + draws a neighbour's own edges further out.</Text>
                <Hidden d={d} />
              </>
            );
          }}
        </Load>
      )}
    </Stack>
  );
}

function NodeTab({ s, st, set, sev, initialKind }: { s: GraphSummary; st: GraphState; set: (p: Partial<GraphState>) => void; sev: Map<string, Severity>; initialKind: string }) {
  const [kind, setKind] = useState(initialKind);
  const [pins, setPins] = usePrefList(PINS_KEY, cleanPins);
  return (
    <Stack gap="md">
      {pins.length ? (
        <Group gap={6} wrap="wrap" data-testid="graph-pins">
          <Text size="xs" c="dimmed">Pinned</Text>
          {pins.map((p) => (
            <Button key={p} size="compact-xs" variant={p === st.node ? 'light' : 'default'} ff="monospace" onClick={() => set({ node: p, open: [] })}>{p}</Button>
          ))}
        </Group>
      ) : null}
      <Section title="Find a node">
        <Search kinds={Object.keys(s.by_kind).sort()} kind={kind} setKind={setKind} pick={(n) => set({ tab: 'node', node: n, open: [] })} />
      </Section>
      {st.node ? (
        <>
          <NodeDrawing s={s} st={st} set={set} sev={sev} pinned={pins.includes(st.node)} pin={() => setPins(togglePin(pins, st.node))} />
          <NodeView node={st.node} depth={st.depth} setDepth={(d) => set({ depth: d })} />
        </>
      ) : <Empty>Search for a node, or click one on a drawing, to draw what is around it.</Empty>}
    </Stack>
  );
}

function PathTab({ s, st, set, sev }: { s: GraphSummary; st: GraphState; set: (p: Partial<GraphState>) => void; sev: Map<string, Severity> }) {
  const q = useGraph('path', { node: st.node, to: st.to }, Boolean(st.node && st.to));
  return (
    <Stack gap="sm" data-testid="graph-path">
      <Text size="sm" c="dimmed">The shortest chain of relations between two nodes, either way along each edge. Containment (`owns`, `manages`) is used only when nothing else joins them.</Text>
      <Group gap="sm" wrap="wrap" align="flex-end">
        <NodePicker label="from" value={st.node} onPick={(n) => set({ node: n })} testId="graph-path-from" />
        <Tooltip label="Swap the ends">
          <ActionIcon variant="default" aria-label="Swap the ends" onClick={() => set({ node: st.to, to: st.node })} disabled={!st.node && !st.to}><IconArrowsExchange size={16} /></ActionIcon>
        </Tooltip>
        <NodePicker label="to" value={st.to} onPick={(n) => set({ to: n })} testId="graph-path-to" />
      </Group>
      {st.node && st.to ? (
        <Load q={q}>
          {(p) => {
            if (p.length === null) return <Empty>Nothing connects <Mono>{p.from}</Mono> and <Mono>{p.to}</Mono>.</Empty>;
            const d = pathRow(p, s.rels, sev);
            return (
              <Stack gap="xs">
                {p.containment ? <Banner tone="warn" title="Joined only by containment">Nothing but `owns` or `manages` connects them: they share a repo, not a dependency.</Banner> : null}
                <GraphCanvas drawing={d} families={s.families ?? {}} compact label={`The path from ${p.from} to ${p.to}, ${p.length} step(s)`}
                  onPick={(id) => set({ tab: 'node', node: id, open: [] })} />
                <Stack gap={2} data-testid="graph-hops">
                  <Text size="xs" c="dimmed">{p.length} step{p.length === 1 ? '' : 's'}</Text>
                  <Mono>{p.from}</Mono>
                  {p.hops.map((h, i) => (
                    <Text key={i} size="sm" pl="md" ff="monospace">{h.direction === '->' ? `—${h.rel}→` : `←${h.rel}—`} {h.to}</Text>
                  ))}
                </Stack>
              </Stack>
            );
          }}
        </Load>
      ) : <Empty>Pick both ends.</Empty>}
    </Stack>
  );
}

function Body() {
  const [sp, setSp] = useSearchParams();
  const summary = useGraph('summary');
  const depth = summary.data?.config?.depth ?? 3;  // `graph.depth`: a URL without one walks this far
  const st = readState(sp, depth);
  const set = (patch: Partial<GraphState>) => setSp(writeState({ ...st, ...patch }, depth));
  const check = useGraph('check', { limit: 500 });
  const sev = useMemo(() => worstByNode(check.data?.findings ?? []), [check.data]);
  const [kindPick, setKindPick] = useState('');
  return (
    <Load q={summary}>
      {(s) => (
        <Stack gap="md">
          <Group justify="space-between" gap="sm" wrap="wrap">
            <Text size="sm" c="dimmed">{s.nodes.toLocaleString()} nodes · {s.edges.toLocaleString()} edges · {s.inputs.length} inputs read</Text>
            <SavedViews search={sp.toString()} go={(q) => setSp(new URLSearchParams(q))} />
          </Group>
          {s.problems.length ? <Banner tone="warn" title="Some inputs did not read">{s.problems.join(' · ')}</Banner> : null}
          <Tabs value={st.tab} onChange={(t) => t && set({ tab: t as GraphState['tab'] })} keepMounted={false}>
            <Tabs.List>
              <Tabs.Tab value="overview">Overview</Tabs.Tab>
              <Tabs.Tab value="node">Node</Tabs.Tab>
              <Tabs.Tab value="path">Path</Tabs.Tab>
              <Tabs.Tab value="check" rightSection={s.check && (s.check.error || s.check.warn) ? <Badge size="xs" variant="light" color={s.check.error ? 'red' : 'yellow'}>{s.check.error + s.check.warn}</Badge> : null}>Check</Tabs.Tab>
              <Tabs.Tab value="workbench">Workbench</Tabs.Tab>
            </Tabs.List>
            <Tabs.Panel value="overview" pt="md">
              <OverviewTab s={s} hide={st.hide} setHide={(h) => set({ hide: h })} pickKind={(k) => { setKindPick(k); set({ tab: 'node' }); }} />
            </Tabs.Panel>
            <Tabs.Panel value="node" pt="md">
              <NodeTab key={kindPick} initialKind={kindPick} s={s} st={st} set={set} sev={sev} />
            </Tabs.Panel>
            <Tabs.Panel value="path" pt="md"><PathTab s={s} st={st} set={set} sev={sev} /></Tabs.Panel>
            <Tabs.Panel value="check" pt="md"><Check /></Tabs.Panel>
            <Tabs.Panel value="workbench" pt="md"><Workbench key={writeState(st, depth).toString()} s={s} st={st} set={set} /></Tabs.Panel>
          </Tabs>
        </Stack>
      )}
    </Load>
  );
}

export function Graph() {
  return (
    <div data-testid="graph-page">
      <PageHeader
        title="Graph"
        description="The fleet graph: what the control plane manages and how it relates, read from the checkout and drawn. See how the kinds join, draw a node's neighbourhood, what it impacts and what it needs, the path between two nodes and the check; run any question in the workbench, with its terminal and MCP twins, a change-impact report for a PR, and the diff against a branch."
      />
      {hasConsole() ? <Body /> : <LocalOnly what="The fleet graph is read from the checkout on the operator's machine" />}
    </div>
  );
}
