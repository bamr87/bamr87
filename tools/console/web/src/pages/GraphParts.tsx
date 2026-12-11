// The Graph page's parts (docs/FLEET-GRAPH.md, docs/prd/GRAPH-MODULE.md): the
// kind tiles, the search, one node with its attributes and edges, the check, and
// the parts every drawing shares — the legend, the node picker and the overview's
// table twin. The rules they apply live in graphView.ts.
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import {
  Accordion, Anchor, Autocomplete, Badge, Chip, Group, Paper, SegmentedControl, Select, Stack, Table, Text, TextInput, Tooltip, UnstyledButton,
} from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { useDebouncedValue } from '@mantine/hooks';
import { IconSearch } from '@tabler/icons-react';
import { useGraph } from '../api/hooks';
import type { GraphSummary } from '../api/orchestrationTypes';
import { Empty, Load, Mono, Section, Status } from '../components/ui';
import { to } from '../lib/links';
import u from '../styles/utils.module.css';
import { severityTone } from './agentsView';
import { DEPTHS, attrRows, clampDepth, edgeRows, familyColor, findReady, groupCheck, linkRows, searchReady, type RelClass } from './graphView';
import { SeverityPill, WalkList } from './OrchestrationParts';

/** One tile per kind, most nodes first; a click lists that kind's nodes in the search. */
export function KindTiles({ s, pickKind }: { s: GraphSummary; pickKind: (k: string) => void }) {
  const kinds = Object.entries(s.by_kind).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return (
    <SimpleGrid cols={{ base: 2, sm: 4, lg: 6 }} spacing="xs">
      {kinds.map(([k, n]) => (
        <Tooltip key={k} label={s.kinds?.[k] ?? k} multiline maw={320}>
          <UnstyledButton onClick={() => pickKind(k)} w="100%" data-kind={k}>
            <Paper p="xs" style={{ borderLeft: `4px solid ${familyColor(s.families?.[k])}` }}>
              <Text size="xs" c="dimmed">{k}</Text>
              <Text fw={600}>{n}</Text>
            </Paper>
          </UnstyledButton>
        </Tooltip>
      ))}
    </SimpleGrid>
  );
}

export function Search({ kinds, kind, setKind, pick }: { kinds: string[]; kind: string; setKind: (k: string) => void; pick: (node: string) => void }) {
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
      ) : <Text size="xs" c="dimmed">Type two characters or more, or pick a kind (a tile on the Overview tab lists its nodes).</Text>}
    </Stack>
  );
}

/** A node by search: type part of an id or label, pick one of the matches (or press Enter to let the graph resolve a unique tail). */
export function NodePicker({ label, value, onPick, testId }: { label: string; value: string; onPick: (node: string) => void; testId?: string }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const [debounced] = useDebouncedValue(text, 250);
  const q = useGraph('find', { text: debounced.trim(), limit: 20 }, searchReady(debounced) && debounced !== value);
  return (
    <Autocomplete
      size="xs" label={label} value={text} onChange={setText} placeholder="an id or a label" className={u.flexFillWide}
      data={(q.data?.nodes ?? []).map((n) => n.id)} limit={20} onOptionSubmit={onPick} data-testid={testId}
      styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
      onKeyDown={(e) => { if (e.key === 'Enter' && text.trim()) onPick(text.trim()); }}
    />
  );
}

const LINE: Record<RelClass, { dash: string; text: string }> = {
  depends: { dash: '', text: 'depends on: the arrow points at what it needs' },
  produces: { dash: '8 4', text: 'produces or governs: what the arrow points at depends on it' },
  none: { dash: '2 5', text: 'contains or names: no dependency' },
};

/** What the colours and lines mean; on the overview the family chips also hide or show a family. */
export function Legend({ s, hide, setHide }: { s: GraphSummary; hide?: string[]; setHide?: (h: string[]) => void }) {
  const order = s.family_order ?? [];
  const kindsOf = (fam: string) => Object.keys(s.by_kind).filter((k) => s.families?.[k] === fam).sort();
  const shown = order.filter((f) => !(hide ?? []).includes(f));
  return (
    <Stack gap={6} data-testid="graph-legend">
      {setHide ? (
        <Chip.Group multiple value={shown} onChange={(v) => setHide(order.filter((f) => !v.includes(f)))}>
          <Group gap={6} wrap="wrap">
            {order.map((fam) => (
              <Tooltip key={fam} label={kindsOf(fam).join(' · ')}>
                <Chip value={fam} size="xs" variant="outline" styles={{ label: { borderLeft: `4px solid ${familyColor(fam)}` } }}>{fam}</Chip>
              </Tooltip>
            ))}
          </Group>
        </Chip.Group>
      ) : (
        <Group gap="sm" wrap="wrap">
          {order.map((fam) => (
            <Group key={fam} gap={4} wrap="nowrap">
              <span aria-hidden style={{ width: 10, height: 10, borderRadius: 2, background: familyColor(fam), display: 'inline-block' }} />
              <Text size="xs">{fam}</Text>
            </Group>
          ))}
        </Group>
      )}
      <Group gap="md" wrap="wrap">
        {(Object.keys(LINE) as RelClass[]).map((cls) => (
          <Group key={cls} gap={6} wrap="nowrap">
            <svg width="34" height="8" aria-hidden><line x1="1" y1="4" x2="33" y2="4" stroke="var(--muted)" strokeWidth="1.6" strokeDasharray={LINE[cls].dash} /></svg>
            <Text size="xs" c="dimmed">{LINE[cls].text}</Text>
          </Group>
        ))}
      </Group>
    </Stack>
  );
}

/** The overview's twin: every pair of kinds the edges join, with the relations and how many edges. */
export function LinkTable({ s }: { s: GraphSummary }) {
  const rows = linkRows(s);
  return (
    <Table.ScrollContainer minWidth={560}>
      <Table verticalSpacing={2} fz="sm" data-testid="graph-links">
        <Table.Thead><Table.Tr><Table.Th>from</Table.Th><Table.Th>to</Table.Th><Table.Th ta="right">edges</Table.Th><Table.Th>relations</Table.Th></Table.Tr></Table.Thead>
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={`${r.from}|${r.to}`}>
              <Table.Td><Mono>{r.from}</Mono></Table.Td>
              <Table.Td><Mono>{r.to}</Mono></Table.Td>
              <Table.Td ta="right">{r.count}</Table.Td>
              <Table.Td><Text size="xs">{r.rels.map((x) => `${x.rel} ${x.count}`).join(' · ')}</Text></Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/** One node in full: its attributes, every edge in and out, and the two walks as lists (the drawings' twin). */
export function NodeView({ node, depth, setDepth }: { node: string; depth: number; setDepth: (d: number) => void }) {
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

export function Check() {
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
