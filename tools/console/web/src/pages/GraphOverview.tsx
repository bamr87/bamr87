// The Graph page's overview (docs/prd/GRAPH-MODULE.md § Overview): the headline
// figures, what the graph holds by family and kind, a node to start from (the
// search, the most connected nodes, the pins) and how the kinds connect, as a
// Sankey diagram (GraphFlow.tsx, its own chunk). Pointing at a kind in the list
// lights its links in the diagram. The tables at the foot are the twins of both
// drawings. The rules are graphOverview.ts.
import { Suspense, lazy, useMemo, useState, type ReactNode } from 'react';
import {
  Accordion,
  Button,
  Group,
  Paper,
  Skeleton,
  Stack,
  Table,
  Text,
  Tooltip,
  UnstyledButton,
} from '@mantine/core';
import type { GraphSummary } from '../api/orchestrationTypes';
import { SimpleGrid } from '../components/Layout';
import { Empty, Mono, Section, StatTile } from '../components/ui';
import { usePrefList } from '../lib/prefs';
import { FamilyChips, LinkTable, NodePicker } from './GraphParts';
import { checkHeadline, composition, flow, inputsHeadline, shareText } from './graphOverview';
import { PINS_KEY, cleanPins, familyColor, writeState, type GraphState } from './graphView';
import css from './GraphOverview.module.css';

const GraphFlow = lazy(() => import('./GraphFlow'));

/** The diagram's height: room for the tallest column of kinds with their names apart. */
const FLOW_H = 500;

/** One line of a ranked list: a name, a figure and its bar, as one button. */
function Row({
  label,
  sub,
  figure,
  bar,
  color,
  tip,
  name,
  active,
  onPick,
  onPoint,
  kind,
}: {
  label: string;
  sub?: string;
  figure: number;
  /** 0–100 */ bar: number;
  color: string;
  tip: ReactNode;
  /** The accessible name. */ name: string;
  active?: boolean;
  onPick: () => void;
  onPoint?: (on: boolean) => void;
  kind?: string;
}) {
  return (
    <Tooltip label={tip} multiline maw={320} openDelay={350} position="top-start">
      <UnstyledButton
        className={css.row}
        aria-label={name}
        data-active={active || undefined}
        data-kind={kind}
        onClick={onPick}
        onMouseEnter={() => onPoint?.(true)}
        onMouseLeave={() => onPoint?.(false)}
        onFocus={() => onPoint?.(true)}
        onBlur={() => onPoint?.(false)}
      >
        <span className={css.rowLine}>
          <span className={css.rowLabel}>{label}</span>
          {sub ? <span className={css.rowSub}>{sub}</span> : null}
          <span className={css.rowFigure}>{figure.toLocaleString()}</span>
        </span>
        <span className={css.track}>
          <span
            className={css.fill}
            style={{ width: `${Math.min(100, bar)}%`, background: color }}
          />
        </span>
      </UnstyledButton>
    </Tooltip>
  );
}

const Swatch = ({ family }: { family: string }) => (
  <span aria-hidden className={css.swatch} style={{ background: familyColor(family) }} />
);

export function GraphOverview({
  s,
  st,
  set,
  pickKind,
}: {
  s: GraphSummary;
  st: GraphState;
  set: (p: Partial<GraphState>) => void;
  pickKind: (kind: string) => void;
}) {
  const [active, setActive] = useState<string | null>(null);
  const [pins] = usePrefList(PINS_KEY, cleanPins);
  const fams = useMemo(() => composition(s), [s]);
  const drawn = useMemo(() => flow(s, new Set(st.hide)), [s, st.hide]);
  const check = checkHeadline(s.check);
  const inputs = inputsHeadline(s.inputs);
  const hubs = s.hubs ?? [];
  const open = (node: string) => set({ tab: 'node', node, open: [] });
  const kinds = Object.keys(s.by_kind).length;

  return (
    <Stack gap="lg" data-testid="graph-overview">
      <SimpleGrid cols={{ base: 2, md: 4 }} spacing="sm" data-testid="graph-headline">
        <StatTile
          label="Nodes"
          value={s.nodes.toLocaleString()}
          sub={`${kinds} kinds in ${fams.length} families`}
        />
        <StatTile
          label="Edges"
          value={s.edges.toLocaleString()}
          sub={`${Object.keys(s.by_rel).length} relations`}
        />
        <StatTile
          label={check.label}
          value={check.value}
          sub={check.sub}
          tone={check.tone}
          href={`?${writeState({ ...st, tab: 'check' }, s.config?.depth)}`}
        />
        <StatTile label={inputs.label} value={inputs.value} sub={inputs.sub} tone={inputs.tone} />
      </SimpleGrid>

      <div className={css.top}>
        <Section
          mt={0}
          title="What it holds"
          description="Every node, by family and kind. Pick a kind to list its nodes."
        >
          <Paper p="md" data-testid="graph-holds">
            <div
              className={css.seg}
              role="img"
              aria-label={`Nodes by family: ${fams.map((f) => `${f.family} ${f.count.toLocaleString()}, ${shareText(f.share)}`).join('; ')}`}
            >
              {fams.map((f) => (
                <Tooltip
                  key={f.family}
                  label={`${f.family} · ${f.count.toLocaleString()} nodes · ${shareText(f.share)}`}
                >
                  <span style={{ flexGrow: f.count, background: familyColor(f.family) }} />
                </Tooltip>
              ))}
            </div>
            <SimpleGrid cols={{ base: 2, sm: 3 }} spacing="lg" verticalSpacing="md" mt="md">
              {fams.map((f) => (
                <div key={f.family} data-family={f.family}>
                  <Group gap={6} wrap="nowrap" align="center" mb={2}>
                    <Swatch family={f.family} />
                    <Text size="sm" fw={600}>
                      {f.family}
                    </Text>
                    <Text size="xs" c="dimmed" className={css.num}>
                      {f.count.toLocaleString()} · {shareText(f.share)}
                    </Text>
                  </Group>
                  {f.kinds.map((k) => (
                    <Row
                      key={k.kind}
                      kind={k.kind}
                      label={k.kind}
                      figure={k.count}
                      bar={k.bar}
                      color={familyColor(f.family)}
                      active={active === k.kind}
                      name={`${k.kind}: ${k.count.toLocaleString()} nodes${k.means ? `, ${k.means}` : ''}. List them.`}
                      tip={k.means ? `${k.means}. Click to list them.` : 'Click to list them.'}
                      onPick={() => pickKind(k.kind)}
                      onPoint={(on) => setActive(on ? k.kind : null)}
                    />
                  ))}
                </div>
              ))}
            </SimpleGrid>
          </Paper>
        </Section>

        <Section
          mt={0}
          title="Start from a node"
          description="Search, or open one of the most connected."
        >
          <Paper p="md" data-testid="graph-start">
            <Stack gap="sm">
              {/* A block of its own: the picker's flex sizing is for a row of fields, and here it would grow tall. */}
              <div>
                <NodePicker
                  label="Find a node"
                  value=""
                  onPick={open}
                  testId="graph-overview-find"
                />
              </div>
              {hubs.length ? (
                <div data-testid="graph-hubs">
                  <Group justify="space-between" gap="xs" mb={2}>
                    <Text size="xs" c="dimmed">
                      Most connected
                    </Text>
                    <Text size="xs" c="dimmed">
                      edges
                    </Text>
                  </Group>
                  {hubs.map((h) => (
                    <Row
                      key={h.id}
                      label={h.label}
                      sub={h.kind}
                      figure={h.edges}
                      bar={(100 * h.edges) / Math.max(1, hubs[0].edges)}
                      color={familyColor(s.families?.[h.kind])}
                      name={`${h.kind} ${h.label}: ${h.edges} edges. Open it.`}
                      tip={
                        <>
                          <Mono>{h.id}</Mono>
                          <br />
                          {h.in.toLocaleString()} in · {h.out.toLocaleString()} out. Click to open
                          it.
                        </>
                      }
                      onPick={() => open(h.id)}
                    />
                  ))}
                </div>
              ) : null}
              {pins.length ? (
                <div data-testid="graph-overview-pins">
                  <Text size="xs" c="dimmed" mb={4}>
                    Pinned
                  </Text>
                  <Group gap={6} wrap="wrap">
                    {pins.map((p) => (
                      <Button
                        key={p}
                        size="compact-xs"
                        variant="default"
                        ff="monospace"
                        className={css.pin}
                        onClick={() => open(p)}
                      >
                        {p}
                      </Button>
                    ))}
                  </Group>
                </div>
              ) : null}
            </Stack>
          </Paper>
        </Section>
      </div>

      <Section
        mt={0}
        title="How the kinds connect"
        description="Each band is the edges from one kind to another, as wide as their number. Point at a kind to follow its links; hide a family to see the rest."
      >
        <Paper p="md" data-testid="graph-flow">
          <Stack gap="sm">
            <FamilyChips
              families={fams.map((f) => f.family)}
              hide={st.hide}
              setHide={(hide) => set({ hide })}
              testId="graph-flow-families"
              tip={(fam) =>
                (fams.find((f) => f.family === fam)?.kinds ?? []).map((k) => k.kind).join(' · ')
              }
            />
            {drawn.links.length ? (
              <div
                className={css.flowScroll}
                tabIndex={0}
                role="group"
                aria-label={`How the kinds connect: ${drawn.links.length} pairs of kinds, drawn as bands. The table below lists every pair.`}
              >
                <div className={css.flow}>
                  <Suspense fallback={<Skeleton height={FLOW_H} radius="md" />}>
                    <GraphFlow
                      flow={drawn}
                      rels={s.rels ?? {}}
                      active={active}
                      setActive={setActive}
                      pickKind={pickKind}
                      height={FLOW_H}
                    />
                  </Suspense>
                </div>
              </div>
            ) : (
              <Empty>
                {st.hide.length
                  ? 'No two kinds of the families shown are joined. Show another family.'
                  : 'The graph has no edges to draw.'}
              </Empty>
            )}
            {drawn.left.length || drawn.alone.length ? (
              <Text size="xs" c="dimmed" data-testid="graph-flow-left">
                {drawn.left.length
                  ? `Not drawn, because a flow cannot loop: ${drawn.left.map((r) => `${r.from} → ${r.to} · ${r.count.toLocaleString()}`).join(', ')}. The table has every pair. `
                  : ''}
                {drawn.alone.length ? `No link here: ${drawn.alone.join(', ')}.` : ''}
              </Text>
            ) : null}
          </Stack>
        </Paper>
      </Section>

      <Accordion variant="separated" multiple>
        <Accordion.Item value="links">
          <Accordion.Control>
            <Text size="sm">Every pair of kinds the edges join, as a table</Text>
          </Accordion.Control>
          <Accordion.Panel>
            <LinkTable s={s} />
          </Accordion.Panel>
        </Accordion.Item>
        <Accordion.Item value="kinds">
          <Accordion.Control>
            <Text size="sm">What each of the {kinds} kinds is</Text>
          </Accordion.Control>
          <Accordion.Panel>
            <Table.ScrollContainer minWidth={520}>
              <Table verticalSpacing={2} fz="sm" data-testid="graph-kinds">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>kind</Table.Th>
                    <Table.Th>family</Table.Th>
                    <Table.Th ta="right">nodes</Table.Th>
                    <Table.Th>what it is</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {fams.flatMap((f) =>
                    f.kinds.map((k) => (
                      <Table.Tr key={k.kind}>
                        <Table.Td>
                          <Mono>{k.kind}</Mono>
                        </Table.Td>
                        <Table.Td>
                          <Group gap={6} wrap="nowrap">
                            <Swatch family={f.family} />
                            <Text size="sm">{f.family}</Text>
                          </Group>
                        </Table.Td>
                        <Table.Td ta="right">{k.count.toLocaleString()}</Table.Td>
                        <Table.Td>
                          <Text size="xs">{k.means}</Text>
                        </Table.Td>
                      </Table.Tr>
                    ))
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Accordion.Panel>
        </Accordion.Item>
        <Accordion.Item value="inputs">
          <Accordion.Control>
            <Text size="sm">The {s.inputs.length} inputs it is read from</Text>
          </Accordion.Control>
          <Accordion.Panel>
            <Table.ScrollContainer minWidth={420}>
              <Table verticalSpacing={2} fz="sm" data-testid="graph-inputs">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>input</Table.Th>
                    <Table.Th ta="right">read</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {s.inputs.map((i) => (
                    <Table.Tr key={i.path}>
                      <Table.Td>
                        <Mono>{i.path}</Mono>
                      </Table.Td>
                      <Table.Td ta="right">
                        {!i.present ? 'missing' : (i.problem ?? i.count.toLocaleString())}
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>
    </Stack>
  );
}
