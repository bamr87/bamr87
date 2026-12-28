// What agent sessions cost on each day, for the Agent fleet page and the Costs page: columns per Mountain Time
// day, a table of the same days split by group, and how many transcripts the numbers cover.
import { Text } from '@mantine/core';
import type { ObserveDay, ObserveSummary } from '../api/observeTypes';
import { ColumnChart } from '../components/Charts';
import { DataTable } from '../components/DataTable';
import { Empty, Status } from '../components/ui';
import { dash, fmt, usd, usdShort } from '../lib/format';
import classes from './AgentFleet.module.css';
import { costBefore, dayColumns, dayRows, restOf } from './fleetView';

const NONE: Record<string, string> = { '(none)': 'none recorded' };

function DayTable({ rows, by, narrow }: { rows: ObserveDay[]; by: string; narrow?: boolean }) {
  const groups = dayColumns(rows, narrow ? 2 : 4);
  const rest = rows.some((d) => restOf(d, groups) >= 0.01);
  return (
    <DataTable<ObserveDay>
      rows={[...rows].reverse()}
      rowKey={(d) => d.day}
      dense
      maxHeight={320}
      columns={[
        {
          key: 'day',
          header: 'day',
          sort: (d) => d.day,
          render: (d) => <span className={classes.figure}>{d.day.slice(5)}</span>,
        },
        ...(narrow
          ? []
          : [
              {
                key: 'prompts',
                header: 'prompts',
                num: true,
                sort: (d: ObserveDay) => d.prompts,
                render: (d: ObserveDay) => fmt(d.prompts),
              },
            ]),
        {
          key: 'cost',
          header: 'cost',
          num: true,
          sort: (d) => d.cost_usd,
          render: (d) => usd(d.cost_usd),
        },
        ...groups.map((g) => ({
          key: `by ${g}`,
          header: NONE[g] ?? g.replace(/^claude-/, ''),
          num: true,
          title: `${by}: ${g}`,
          sort: (d: ObserveDay) => d.groups[g] ?? 0,
          render: (d: ObserveDay) => (d.groups[g] ? usd(d.groups[g]) : dash),
        })),
        ...(rest
          ? [
              {
                key: 'rest',
                header: 'the rest',
                num: true,
                sort: (d: ObserveDay) => restOf(d, groups),
                render: (d: ObserveDay) =>
                  restOf(d, groups) >= 0.01 ? usd(restOf(d, groups)) : dash,
              },
            ]
          : []),
      ]}
    />
  );
}

export function Transcripts({ read, of }: { read: number; of: number }) {
  return (
    <Status tone={read === of ? 'good' : 'warn'}>
      {read === of ? 'every transcript read' : `${fmt(read)} of ${fmt(of)} transcripts read`}
    </Status>
  );
}

/** `narrow` is for half a page: a taller chart, and a table that names only the two dearest groups. */
export function CostByDay({ doc, narrow }: { doc: ObserveSummary; narrow?: boolean }) {
  const rows = dayRows(doc);
  const before = costBefore(doc);
  if (!doc.transcripts_read) return <Empty>No transcript in this window could be read.</Empty>;
  return (
    <>
      <ColumnChart
        rows={rows as unknown as Record<string, unknown>[]}
        label="day"
        series={[{ key: 'cost_usd', label: 'USD' }]}
        fmtLabel={(x) => String(x).slice(5)}
        height={narrow ? 260 : 180}
        fmtValue={usdShort}
        title={<Transcripts read={doc.transcripts_read} of={doc.sessions ?? 0} />}
        table={<DayTable rows={rows} by={doc.days_split_by ?? ''} narrow={narrow} />}
      />
      {before ? (
        <Text size="xs" c="dimmed" mt={4}>
          These sessions spent another {usd(before)} before this window began.
        </Text>
      ) : null}
    </>
  );
}
