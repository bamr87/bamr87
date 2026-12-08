// The Graph page: the fleet graph (/api/graph, fleetcore/graph.py,
// docs/FLEET-GRAPH.md, ADR 0010) — registries, workflows, switches, agents,
// features, decisions and the four operator surfaces as one model. A count of
// nodes by kind, a search, one node with its attributes and edges, what it
// impacts and what it depends on, and the check (dangling references, and the
// surface-parity notes). Lists and tables, no drawing. It reads the checkout,
// so it needs a console. The rules it applies live in graphView.ts.
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Accordion, Anchor, Badge, Group, Paper, SegmentedControl, Select, Stack, Table, Text, TextInput, Tooltip, UnstyledButton } from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { useDebouncedValue } from '@mantine/hooks';
import { IconSearch } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { useGraph } from '../api/hooks';
import type { GraphSummary } from '../api/orchestrationTypes';
import { Banner, Empty, Load, LocalOnly, Mono, PageHeader, Section, Status } from '../components/ui';
import { to } from '../lib/links';
import u from '../styles/utils.module.css';
import { severityTone } from './agentsView';
import { DEPTHS, attrRows, clampDepth, edgeRows, findReady, groupCheck } from './graphView';
import { SeverityPill, WalkList } from './OrchestrationParts';

function Summary({ s, pickKind }: { s: GraphSummary; pickKind: (k: string) => void }) {
  const kinds = Object.entries(s.by_kind).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return (
    <>
      <Text size="sm" c="dimmed" mb="xs">{s.nodes.toLocaleString()} nodes · {s.edges.toLocaleString()} edges · {s.inputs.length} inputs read</Text>
      {s.problems.length ? <Banner tone="warn" title="Some inputs did not read">{s.problems.join(' · ')}</Banner> : null}
      <SimpleGrid cols={{ base: 2, sm: 4, lg: 6 }} spacing="xs">
        {kinds.map(([k, n]) => (
          <Tooltip key={k} label={s.kinds?.[k] ?? k} multiline maw={320}>
            <UnstyledButton onClick={() => pickKind(k)} w="100%" data-kind={k}>
              <Paper p="xs">
                <Text size="xs" c="dimmed">{k}</Text>
                <Text fw={600}>{n}</Text>
              </Paper>
            </UnstyledButton>
          </Tooltip>
        ))}
      </SimpleGrid>
    </>
  );
}

function Search({ kinds, kind, setKind, pick }: { kinds: string[]; kind: string; setKind: (k: string) => void; pick: (node: string) => void }) {
  const [text, setText] = useState('');
  const [debounced] = useDebouncedValue(text, 300);
  const ready = findReady(debounced, kind);
  const q = useGraph('find', { text: debounced.trim(), kind, limit: 50 }, ready);
  return (
    <Stack gap="xs">
      <Group gap="sm" wrap="wrap" align="flex-end">
        <TextInput size="xs" className={u.flexFillWide} placeholder="an id or a label, two characters or more" aria-label="Search the graph"
          leftSection={<IconSearch size={14} />} value={text} onChange={(e) => setText(e.currentTarget.value)} data-testid="graph-search" />
        <Select size="xs" w={160} label="kind" clearable placeholder="any kind" data={kinds} value={kind || null} onChange={(v) => setKind(v ?? '')} />
      </Group>
      {ready ? (
        <Load q={q} rows={2}>
          {(f) => (f.nodes.length ? (
            <Stack gap={2} data-testid="graph-results">
              <Text size="xs" c="dimmed">{f.count} match{f.count === 1 ? '' : 'es'}{f.count > f.nodes.length ? `, the first ${f.nodes.length} shown` : ''}</Text>
              {f.nodes.map((n) => (
                <Group key={n.id} gap={6} wrap="wrap">
                  <Badge size="xs" variant="default" tt="none">{n.kind}</Badge>
                  <Anchor component="button" type="button" size="sm" ff="monospace" ta="left" className={u.anywhere} onClick={() => pick(n.id)}>{n.id}</Anchor>
                  {n.label && n.label !== n.id.split(':').slice(1).join(':') ? <Text span size="xs" c="dimmed">{n.label}</Text> : null}
                </Group>
              ))}
            </Stack>
          ) : <Empty>Nothing matches “{debounced.trim()}”{kind ? ` among ${kind} nodes` : ''}.</Empty>)}
        </Load>
      ) : <Text size="xs" c="dimmed">Type two characters or more, or pick a kind (a tile above lists its nodes).</Text>}
    </Stack>
  );
}

function NodeView({ node, depth, setDepth }: { node: string; depth: number; setDepth: (d: number) => void }) {
  const q = useGraph('show', { node, limit: 40 });
  return (
    <Section title={<>Node <Mono>{node}</Mono></>} description="Its attributes, every edge in and out, and the two walks: what depends on it (impact) and what it depends on (lineage).">
      <div data-testid="graph-node">
        <Load q={q}>
          {(d) => {
            const attrs = attrRows(d.node.attrs);
            const edges = edgeRows(d);
            return (
              <Stack gap="md">
                <Group gap="sm" wrap="wrap">
                  <Badge variant="default" tt="none">{d.node.kind}</Badge>
                  <Text fw={600}>{d.node.label}</Text>
                </Group>
                {attrs.length ? (
                  <Table.ScrollContainer minWidth={420}>
                    <Table verticalSpacing={2} fz="sm">
                      <Table.Thead><Table.Tr><Table.Th>attribute</Table.Th><Table.Th>value</Table.Th></Table.Tr></Table.Thead>
                      <Table.Tbody>{attrs.map(([k, v]) => <Table.Tr key={k}><Table.Td><Mono>{k}</Mono></Table.Td><Table.Td><Mono>{v}</Mono></Table.Td></Table.Tr>)}</Table.Tbody>
                    </Table>
                  </Table.ScrollContainer>
                ) : null}
                <Table.ScrollContainer minWidth={640}>
                  <Table verticalSpacing={4} fz="sm" data-testid="graph-edges">
                    <Table.Thead><Table.Tr><Table.Th>direction</Table.Th><Table.Th>relation</Table.Th><Table.Th ta="right">count</Table.Th><Table.Th>nodes</Table.Th></Table.Tr></Table.Thead>
                    <Table.Tbody>
                      {edges.length ? edges.map((e) => (
                        <Table.Tr key={`${e.dir}:${e.rel}`}>
                          <Table.Td className={u.nowrap}>{e.dir === 'out' ? 'out →' : '← in'}</Table.Td>
                          <Table.Td><Mono>{e.rel}</Mono></Table.Td>
                          <Table.Td ta="right">{e.count}</Table.Td>
                          <Table.Td>
                            <Group gap={8} wrap="wrap">
                              {e.nodes.map((n) => <Anchor key={n.id} component={Link} to={to.graph(n.id)} size="sm" ff="monospace" className={u.anywhere}>{n.id}</Anchor>)}
                              {e.count > e.nodes.length ? <Text span size="xs" c="dimmed">+{e.count - e.nodes.length} more</Text> : null}
                            </Group>
                          </Table.Td>
                        </Table.Tr>
                      )) : <Table.Tr><Table.Td colSpan={4}><Empty>No edges.</Empty></Table.Td></Table.Tr>}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
                <Group gap="sm" align="center" wrap="wrap">
                  <Text size="sm">Walk depth</Text>
                  <SegmentedControl size="xs" value={String(depth)} onChange={(v) => setDepth(clampDepth(v))} data={DEPTHS.map((n) => String(n))} aria-label="Walk depth" />
                </Group>
                <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
                  <WalkList node={d.node.id} mode="impact" depth={depth} />
                  <WalkList node={d.node.id} mode="lineage" depth={depth} />
                </SimpleGrid>
              </Stack>
            );
          }}
        </Load>
      </div>
    </Section>
  );
}

function Check() {
  const q = useGraph('check', { limit: 500 });
  return (
    <Section title="Check" description="What the graph finds wrong: an edge to a node nobody declared (error), a reference that does not resolve (warning), and the surface-parity notes — a route no MCP tool calls, a dash command no console operation runs (info).">
      <div data-testid="graph-check">
        <Load q={q}>
          {(c) => {
            const groups = groupCheck(c);
            if (!groups.length) return <Status tone="good">Nothing to report.</Status>;
            const open = groups.filter((g) => g.severity !== 'info').map((g) => g.rule);
            return (
              <Stack gap="xs">
                <Group gap="xs">
                  {(['error', 'warn', 'info'] as const).map((s) => <Status key={s} tone={severityTone(s)}>{c.tally[s] ?? 0} {s === 'warn' ? 'warning' : s === 'info' ? 'note' : 'error'}{(c.tally[s] ?? 0) === 1 ? '' : 's'}</Status>)}
                </Group>
                <Accordion multiple defaultValue={open} variant="separated">
                  {groups.map((g) => (
                    <Accordion.Item key={g.rule} value={g.rule} data-rule={g.rule}>
                      <Accordion.Control>
                        <Group gap="sm" wrap="wrap"><SeverityPill severity={g.severity} /><Mono>{g.rule}</Mono><Text span size="sm" c="dimmed">{g.findings.length}</Text></Group>
                      </Accordion.Control>
                      <Accordion.Panel>
                        {g.means ? <Text size="sm">{g.means}</Text> : null}
                        {g.fix ? <Text size="xs" c="dimmed" mb="xs">Fix: {g.fix}</Text> : null}
                        <Stack gap={2}>
                          {g.findings.map((f, i) => (
                            <Group key={`${f.node ?? ''}:${i}`} gap={6} wrap="wrap">
                              {f.node ? <Anchor component={Link} to={to.graph(f.node)} size="sm" ff="monospace" className={u.anywhere}>{f.node}</Anchor> : null}
                              <Text span size="sm" className={u.anywhere}>{f.message}</Text>
                            </Group>
                          ))}
                        </Stack>
                      </Accordion.Panel>
                    </Accordion.Item>
                  ))}
                </Accordion>
              </Stack>
            );
          }}
        </Load>
      </div>
    </Section>
  );
}

function Body() {
  const [sp, setSp] = useSearchParams();
  const node = sp.get('node') ?? '';
  const depth = clampDepth(sp.get('depth') ?? 3);
  const [kind, setKind] = useState('');
  const summary = useGraph('summary');
  const set = (next: { node?: string; depth?: number }) => {
    const n = next.node ?? node;
    const d = next.depth ?? depth;
    const qs = new URLSearchParams();
    if (n) qs.set('node', n);
    if (n && d !== 3) qs.set('depth', String(d));
    setSp(qs);
  };
  return (
    <>
      <Load q={summary}>{(s) => <Summary s={s} pickKind={setKind} />}</Load>
      <Text size="xs" c="dimmed" mt={4}>Pick a kind to list its nodes in the search below.</Text>
      <Section title="Search">
        <Search kinds={Object.keys(summary.data?.by_kind ?? {}).sort()} kind={kind} setKind={setKind} pick={(n) => set({ node: n, depth: 3 })} />
      </Section>
      {node ? <NodeView node={node} depth={depth} setDepth={(d) => set({ depth: d })} /> : null}
      <Check />
    </>
  );
}

export function Graph() {
  return (
    <div data-testid="graph-page">
      <PageHeader
        title="Graph"
        description="The fleet graph: what the control plane manages and how it relates, read from the checkout. Search a node, open its edges, and walk what it impacts and what it depends on."
      />
      {hasConsole() ? <Body /> : <LocalOnly what="The fleet graph is read from the checkout on the operator's machine" />}
    </div>
  );
}
