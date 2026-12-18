// The canvas every Graph drawing is rendered on (docs/prd/GRAPH-MODULE.md G1):
// React Flow, the console's one renderer. It draws what a layout in graphView.ts
// laid out and does nothing else: no layout of its own, no fetch. A node is a
// card in its family's colour with its kind written out, so colour is never the
// only cue; the lists under each drawing are its keyboard and screen-reader twin.
// Loaded only with the Graph route's own chunk.
import '@xyflow/react/dist/base.css';
import { memo, useMemo } from 'react';
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type EdgeMarker,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { useComputedColorScheme } from '@mantine/core';
import type { Severity } from '../api/orchestrationTypes';
import c from './GraphCanvas.module.css';
import { NODE_H, NODE_W, familyColor, type DrawNode, type Drawing } from './graphView';

type CardData = {
  d: DrawNode;
  colour: string;
  open?: (node: string) => void;
};
type CardNode = Node<CardData, 'card'>;

const SEVERITY_LABEL: Record<Severity, string> = {
  error: 'an error',
  warn: 'a warning',
  info: 'a note',
};

const Card = memo(function Card({ data }: NodeProps<CardNode>) {
  const { d, colour, open } = data;
  if (d.kind === 'head') return <div className={c.head}>{d.label}</div>;
  const more = d.kind === 'more';
  return (
    <div
      className={`${c.card} ${more ? c.more : ''} ${d.focus ? c.focus : ''}`}
      style={{ ['--fam' as string]: colour, width: NODE_W, minHeight: NODE_H - 4 }}
      data-kind={d.kind}
      data-node={d.node ?? undefined}
      title={d.node ?? d.label}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} className={c.handle} />
      {more ? (
        <span className={c.label}>{d.label}</span>
      ) : (
        <>
          <span className={c.kind}>
            {d.kind}
            {d.count !== undefined ? (
              <span className={c.count}> · {d.count.toLocaleString()}</span>
            ) : null}
            {d.severity ? (
              <span
                className={`${c.sev} ${c[d.severity]}`}
                aria-label={`has ${SEVERITY_LABEL[d.severity]}`}
                title={`the check reports ${SEVERITY_LABEL[d.severity]} here`}
              />
            ) : null}
          </span>
          <span className={c.label}>{d.label}</span>
        </>
      )}
      {open && d.node && !d.focus ? (
        <button
          type="button"
          className={`${c.open} nodrag`}
          aria-label={`Open ${d.node} in place`}
          title="Open in place: draw its own edges further out"
          onClick={(e) => {
            e.stopPropagation();
            open(d.node as string);
          }}
        >
          +
        </button>
      ) : null}
      <Handle type="source" position={Position.Right} isConnectable={false} className={c.handle} />
    </div>
  );
});

const NODE_TYPES = { card: Card };

const marker = (): EdgeMarker => ({
  type: MarkerType.ArrowClosed,
  width: 16,
  height: 16,
  color: 'var(--muted)',
});

/** A key that changes when the drawing does, so the canvas refits instead of keeping a stale viewport. */
const drawingKey = (d: Drawing): string =>
  `${d.nodes.length}:${d.edges.length}:${d.nodes[0]?.id ?? ''}:${d.nodes[d.nodes.length - 1]?.id ?? ''}`;

export interface GraphCanvasProps {
  drawing: Drawing;
  /** kind -> family, for the colour (fleetcore.graph.FAMILIES). */
  families: Record<string, string>;
  /** What the drawing shows, for a screen reader (its list twin is below it). */
  label: string;
  /** A click on a node: its graph id. */
  onPick?: (id: string) => void;
  /** Open a neighbour in place (the neighbourhood drawing only). */
  onOpen?: (node: string) => void;
  /** Smaller drawings (a path) need less room. */
  compact?: boolean;
}

export function GraphCanvas({
  drawing,
  families,
  label,
  onPick,
  onOpen,
  compact,
}: GraphCanvasProps) {
  const scheme = useComputedColorScheme('dark');
  const nodes = useMemo<CardNode[]>(
    () =>
      drawing.nodes.map((d) => ({
        id: d.id,
        type: 'card',
        position: { x: d.x, y: d.y },
        data: { d, colour: familyColor(families[d.kind]), open: onOpen },
        draggable: d.kind !== 'head',
        selectable: d.kind !== 'head',
        focusable: d.kind !== 'head',
        ariaLabel: d.kind === 'head' ? undefined : d.node ? `${d.kind} ${d.label}` : d.label,
      })),
    [drawing, families, onOpen]
  );
  const edges = useMemo<Edge[]>(
    () =>
      drawing.edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        className: c[e.cls],
        markerEnd: e.arrow === 'end' ? marker() : undefined,
        markerStart: e.arrow === 'start' ? marker() : undefined,
        focusable: false,
        selectable: false,
      })),
    [drawing]
  );
  return (
    <div
      className={`${c.wrap} ${compact ? c.compact : ''}`}
      role="region"
      aria-label={label}
      data-testid="graph-canvas"
    >
      <ReactFlow
        key={drawingKey(drawing)}
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        forceColorMode={scheme}
        fitView
        fitViewOptions={{ padding: 0.12, maxZoom: 1.1 }}
        minZoom={0.08}
        maxZoom={2}
        nodesConnectable={false}
        onlyRenderVisibleElements={drawing.nodes.length > 120}
        onNodeClick={(_, n) => {
          const d = (n as CardNode).data.d;
          if (d.node) onPick?.(d.node);
          else if (d.kind !== 'head' && d.kind !== 'more') onPick?.(d.id);
        }}
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} />
        <Controls showInteractive={false} />
        {drawing.nodes.length > 12 ? (
          <MiniMap
            pannable
            zoomable
            nodeColor={(n) => familyColor(families[(n as CardNode).data.d.kind])}
            nodeStrokeWidth={0}
          />
        ) : null}
      </ReactFlow>
    </div>
  );
}
