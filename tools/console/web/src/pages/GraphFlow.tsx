// The overview's diagram: how the kinds connect, as a Sankey diagram drawn by
// @mantine/charts (Recharts). Its own chunk, as Columns.tsx is: Recharts is
// loaded when the overview opens, not with the page. What it carries is decided
// in graphOverview.ts; the table under it is its keyboard and screen-reader twin.
import { useCallback, useMemo } from 'react';
import { SankeyChart } from '@mantine/charts';
import { Paper, Text } from '@mantine/core';
import type { SankeyElementType, SankeyLinkProps, SankeyNodeProps } from 'recharts';
import { familyColor } from './graphView';
import { touches, type Flow, type FlowLink, type FlowNode } from './graphOverview';
import css from './GraphOverview.module.css';

/** The room a kind's name takes beside its bar: the right-hand margin, for the last column. */
const LABEL_ROOM = 84;

export interface GraphFlowProps {
  flow: Flow;
  rels: Record<string, { means: string; dependent: string | null }>;
  /** The kind pointed at, here or in the list above the diagram: its links stay lit and the rest fade. */
  active: string | null;
  setActive: (kind: string | null) => void;
  pickKind: (kind: string) => void;
  height: number;
}

function LinkTip({ l, rels }: { l: FlowLink; rels: GraphFlowProps['rels'] }) {
  return (
    <Paper p="xs" shadow="sm" withBorder className={css.tip}>
      <Text size="sm" fw={600}>
        {l.value.toLocaleString()} edges
      </Text>
      <Text size="xs" ff="monospace">
        {l.from} → {l.to}
      </Text>
      {l.rels.map((r) => (
        <Text key={r.rel} size="xs" c="dimmed">
          {r.rel} · {r.count.toLocaleString()}
          {rels[r.rel]?.means ? `: ${rels[r.rel].means}` : ''}
        </Text>
      ))}
    </Paper>
  );
}

function KindTip({ n, edges }: { n: FlowNode; edges: number }) {
  return (
    <Paper p="xs" shadow="sm" withBorder className={css.tip}>
      <Text size="sm" fw={600}>
        {n.count.toLocaleString()} nodes
      </Text>
      <Text size="xs" ff="monospace">
        {n.name}
      </Text>
      <Text size="xs" c="dimmed">
        {n.family} · {edges.toLocaleString()} edges drawn · click to list its nodes
      </Text>
    </Paper>
  );
}

export default function GraphFlow({
  flow,
  rels,
  active,
  setActive,
  pickKind,
  height,
}: GraphFlowProps) {
  const data = useMemo(
    () => ({
      nodes: flow.nodes.map((n) => ({ name: n.name, color: familyColor(n.family) })),
      links: flow.links.map((l) => ({ source: l.source, target: l.target, value: l.value })),
    }),
    [flow]
  );
  const byName = useMemo(() => new Map(flow.nodes.map((n) => [n.name, n])), [flow]);
  /** The kinds a pointed-at kind reaches in one link, with itself: what stays lit. */
  const lit = useMemo(() => {
    if (!active) return null;
    const out = new Set([active]);
    for (const l of flow.links)
      if (touches(l, active)) {
        out.add(l.from);
        out.add(l.to);
      }
    return out;
  }, [flow, active]);

  const node = useCallback(
    ({ x, y, width, height: h, payload }: SankeyNodeProps) => {
      const n = byName.get(payload.name);
      return (
        <g className={css.kind} opacity={!lit || lit.has(payload.name) ? 1 : 0.3}>
          <rect
            x={x}
            y={y}
            width={width}
            height={Math.max(h, 2)}
            rx={2}
            fill={familyColor(n?.family)}
          />
          <text x={x + width + 6} y={y + h / 2} dominantBaseline="central" className={css.kindName}>
            {payload.name}
          </text>
        </g>
      );
    },
    [byName, lit]
  );

  const link = useCallback(
    ({
      sourceX,
      targetX,
      sourceY,
      targetY,
      sourceControlX,
      targetControlX,
      linkWidth,
      index,
    }: SankeyLinkProps) => {
      const l = flow.links[index];
      const half = Math.max(linkWidth, 1) / 2;
      const d =
        `M${sourceX},${sourceY + half} C${sourceControlX},${sourceY + half} ${targetControlX},${targetY + half} ${targetX},${targetY + half} ` +
        `L${targetX},${targetY - half} C${targetControlX},${targetY - half} ${sourceControlX},${sourceY - half} ${sourceX},${sourceY - half} Z`;
      return (
        <path
          d={d}
          fill={familyColor(l ? byName.get(l.from)?.family : undefined)}
          className={css.band}
          opacity={!active ? 0.34 : l && touches(l, active) ? 0.62 : 0.06}
        />
      );
    },
    [flow, byName, active]
  );

  const over = useCallback(
    (item: SankeyNodeProps | SankeyLinkProps, type: SankeyElementType) => {
      if (type === 'node' && 'name' in item.payload) setActive(item.payload.name);
    },
    [setActive]
  );
  const click = useCallback(
    (item: SankeyNodeProps | SankeyLinkProps, type: SankeyElementType) => {
      if (type === 'node' && 'name' in item.payload) pickKind(item.payload.name);
    },
    [pickKind]
  );

  return (
    <SankeyChart
      data={data}
      height={height}
      nodeWidth={12}
      nodePadding={14}
      linkCurvature={0.5}
      tooltipProps={{
        wrapperStyle: { zIndex: 5 },
        content: ({ payload }) => {
          const name = String(payload?.[0]?.name ?? '');
          const kind = byName.get(name);
          if (kind)
            return (
              <KindTip
                n={kind}
                edges={flow.links.reduce((sum, l) => sum + (touches(l, name) ? l.value : 0), 0)}
              />
            );
          const l = flow.links.find((x) => `${x.from} - ${x.to}` === name);
          return l ? <LinkTip l={l} rels={rels} /> : null;
        },
      }}
      sankeyProps={{
        margin: { top: 6, bottom: 6, left: 2, right: LABEL_ROOM },
        align: 'left',
        node,
        link,
        onMouseEnter: over,
        onMouseLeave: () => setActive(null),
        onClick: click,
      }}
    />
  );
}
