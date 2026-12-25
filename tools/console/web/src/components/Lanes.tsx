// Activity lanes: one row per thing (a session, a repo) on one shared time axis, a cell per stretch of time.
// A darker cell had more prompts and tool calls; one ramp of the first series role, on one scale for every
// lane. A bar under a cell marks an open ask: shape as well as colour. The numbers are in each lane's label
// for a screen reader, in the tooltip under the pointer, and in the table the page keeps beside it.
import { Group, Text, Tooltip } from '@mantine/core';
import { Fragment, useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react';
import type { ObserveCells } from '../api/observeTypes';
import { fmt } from '../lib/format';
import { axisTicks, cellSpan, laneLabel, levelOf } from './lanesView';
import classes from './Lanes.module.css';

export interface LaneRow {
  key: string;
  /** What a screen reader and the tooltip call this lane. */
  name: string;
  label: ReactNode;
  steps: number[];
  asked?: number[];
  /** The one number at the end of the lane. */
  end?: ReactNode;
}

/** Lanes under one name. Every group shares the axis, the scale and the legend. */
export interface LaneGroup {
  key: string;
  label?: string;
  rows: LaneRow[];
}

const vars = (v: Record<string, string | number>) => v as CSSProperties;

function Cells({ row, max }: { row: Pick<LaneRow, 'steps' | 'asked'>; max: number }) {
  return row.steps.map((n, i) => (
    <span
      key={i}
      data-i={i}
      className={classes.cell}
      data-level={levelOf(n, max)}
      data-asked={row.asked?.includes(i) || undefined}
    />
  ));
}

export function Lanes({
  groups,
  cells,
  label,
}: {
  groups: LaneGroup[];
  cells: ObserveCells;
  label: string;
}) {
  const [tip, setTip] = useState('');
  const rows = groups.flatMap((g) => g.rows);
  const max = Math.max(1, ...rows.flatMap((r) => r.steps));
  const asks = rows.some((r) => r.asked?.length);
  const grid = vars({ '--cells': cells.buckets });
  const over = (row: LaneRow) => (e: PointerEvent) => {
    const at = (e.target as HTMLElement).dataset.i;
    if (at === undefined) return;
    const i = Number(at);
    setTip(
      `${row.name}: ${fmt(row.steps[i])} prompts and tool calls, ${cellSpan(cells, i)}${row.asked?.includes(i) ? ', an ask was open' : ''}`
    );
  };
  return (
    <div>
      <div className={classes.lanes} role="group" aria-label={label}>
        <div className={classes.row} data-axis aria-hidden>
          <span className={classes.spacer} />
          <div className={classes.axis} style={grid}>
            {axisTicks(cells).map((t) => (
              <span key={t.i} className={classes.tick} style={vars({ '--at': t.i + 1 })}>
                {t.label}
              </span>
            ))}
          </div>
          <span className={classes.spacer} />
        </div>
        {groups.map((g) => (
          <Fragment key={g.key}>
            {g.label ? (
              <Text component="h3" size="sm" fw={600} m={0} mt="xs">
                {g.label}
              </Text>
            ) : null}
            <div className={classes.lanes} role="list" aria-label={g.label ?? label}>
              {g.rows.map((row) => (
                <div key={row.key} className={classes.row} role="listitem">
                  <div className={classes.label}>{row.label}</div>
                  <Tooltip.Floating label={tip} disabled={!tip}>
                    <div
                      className={classes.track}
                      style={grid}
                      role="img"
                      aria-label={laneLabel(row, cells)}
                      onPointerOver={over(row)}
                      onPointerLeave={() => setTip('')}
                    >
                      <Cells row={row} max={max} />
                    </div>
                  </Tooltip.Floating>
                  <Text component="div" size="xs" className={classes.end}>
                    {row.end}
                  </Text>
                </div>
              ))}
            </div>
          </Fragment>
        ))}
      </div>
      <Group gap={6} mt="xs" wrap="wrap" aria-hidden>
        <Text size="xs" c="dimmed">
          fewer
        </Text>
        {[0, 1, 2, 3, 4].map((l) => (
          <span key={l} className={classes.cell} data-level={l} data-key />
        ))}
        <Text size="xs" c="dimmed">
          more prompts and tool calls (peak {fmt(max)})
        </Text>
        {asks ? (
          <Group gap={6} wrap="nowrap">
            <span className={classes.cell} data-level={0} data-asked data-key />
            <Text size="xs" c="dimmed">
              an ask was open
            </Text>
          </Group>
        ) : null}
      </Group>
    </div>
  );
}

/** One lane with no axis, for a tile: when in the window this ran. The tile's own text carries the numbers. */
export function LaneStrip({ steps, asked }: { steps: number[]; asked?: number[] }) {
  return (
    <span className={classes.strip} style={vars({ '--cells': steps.length })} aria-hidden>
      <Cells row={{ steps, asked }} max={Math.max(1, ...steps)} />
    </span>
  );
}
