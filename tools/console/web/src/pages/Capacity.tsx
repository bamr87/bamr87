import { Link } from 'react-router';
import { Anchor, Group, Paper, Stack, Table, Text } from '@mantine/core';
import { useData, useNodes, useWork } from '../api/hooks';
import type { StateDoc } from '../api/types';
import { SimpleGrid } from '../components/Layout';
import { Load, Status } from '../components/ui';
import { fmt, usd } from '../lib/format';
import { to } from '../lib/links';
import { ResourceLedger } from './ResourceLedger';
import { CapacityScenario } from './CapacityScenario';
import { available, projection, reportedTokens, tokenKeys, type UsageLedger } from './capacityView';

const gib = (bytes?: number) => bytes == null ? '—' : fmt(bytes / 2 ** 30, 2);
const labels = ['Input', 'Output', 'Cache read', 'Cache write'];

export function Capacity({ state }: { state: StateDoc }) {
  const work = useWork();
  const nodes = useNodes();
  const ledger = useData<UsageLedger>('ai_usage');
  const actions = useData<{
    generated_at?: string; window_days?: number; minutes_basis?: string;
    totals?: { total_min?: number; waste_min?: number; effectiveness_pct?: number; truncated?: boolean; runs_missed?: number; sampled?: boolean };
  }>('actions_usage');
  const trends = state.harnesses?.trends;
  return (
    <Stack gap="sm">
      <Text size="sm">Planning view only. Each row has its own unit and time period. A dash means the source did not report a value.</Text>
      <ResourceLedger eligible={work.data?.loops.find(loop => loop.id === 't2')?.eligible} />
      <details>
        <summary>Plan weekly resource demand</summary>
        <CapacityScenario loops={work.data?.loops ?? []} />
      </details>
      <Paper p="md">
        <Group justify="space-between"><Text fw={600}>Work centers · next run</Text><Anchor component={Link} to={to.work({ view: 'flow' })}>Work board</Anchor></Group>
        <Load q={work}>{board => (
          <>
            <Text size="sm" c="dimmed">Issue data · {board.sources.issue_pipeline.generated_at ?? 'undated'} · {board.sources.issue_pipeline.full ? 'full list in scanned scope' : 'partial list'}. Queues can overlap across stages.</Text>
            <Table.ScrollContainer minWidth={620}>
              <Table>
                <Table.Thead><Table.Tr>{['Center', 'Eligible', 'Run limit', 'Selected', 'Still waiting', 'Drain days'].map(h => <Table.Th key={h}>{h}</Table.Th>)}</Table.Tr></Table.Thead>
                <Table.Tbody>{board.loops.map(l => (
                  <Table.Tr key={l.id}>
                    <Table.Td>{l.label}</Table.Td><Table.Td>{fmt(l.eligible)}</Table.Td>
                    <Table.Td>{l.id === 'human' ? 'Uncapped' : fmt(l.cap)}</Table.Td>
                    <Table.Td>{l.id === 'human' ? '—' : fmt(l.next_run)}</Table.Td>
                    <Table.Td>{l.id === 'human' ? fmt(l.eligible) : fmt(l.eligible - l.next_run)}</Table.Td>
                    <Table.Td>{fmt(l.drain_days)}</Table.Td>
                  </Table.Tr>
                ))}</Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            <Text size="sm" c="dimmed">Selected means planned by the board. Drain estimates assume no new arrivals. Human review is measured separately.</Text>
          </>
        )}</Load>
      </Paper>
      <Group justify="space-between"><Text fw={600}>Monthly resource forecast · {state.harnesses?.generated_at ?? 'undated'}</Text><Anchor component={Link} to={to.costs()}>Cost ledger</Anchor></Group>
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        {(['ai_cost_usd', 'actions_minutes'] as const).map(key => {
          const row = projection(trends?.[key]);
          const ai = key === 'ai_cost_usd';
          const show = (v: number) => ai ? usd(v) : fmt(v, 1) + ' min';
          return (
            <Paper p="md" key={key}>
              <Text fw={600}>{ai ? 'Claude · API-equivalent estimate' : 'Actions · minutes'}</Text>
              {row ? <>
                <Text>{show(row.demand)} projected / {show(row.limit)} ceiling</Text>
                <Status tone={row.balance < 0 ? 'warn' : 'info'}>{show(Math.abs(row.balance))} {row.balance < 0 ? 'over plan' : 'headroom'}{row.load == null ? '' : ' · ' + fmt(row.load) + '% load'}</Status>
              </> : <Text>Projection or ceiling unavailable</Text>}
              <Text size="sm" c="dimmed">{ai ? 'Throughput estimate. Cash paid requires billing evidence.' : 'Month to date on billing meter · ' + fmt(trends?.actions_minutes?.billed_this_month) + ' min'}</Text>
            </Paper>
          );
        })}
      </SimpleGrid>
      <Paper p="md">
        <Text fw={600}>Runner performance</Text>
        <Load q={actions}>{a => <>
          <Text size="sm" c="dimmed">{a.generated_at ?? 'Undated'} · {fmt(a.window_days)} days · {a.minutes_basis ?? 'basis unknown'}</Text>
          <Text>{fmt(a.totals?.total_min)} minutes recorded · {fmt(a.totals?.waste_min)} failed or cancelled · {fmt(a.totals?.effectiveness_pct)}% effective</Text>
          {a.totals?.truncated || a.totals?.sampled ? <Status tone="warn">Partial window · {fmt(a.totals?.runs_missed)} runs missed</Status> : null}
        </>}</Load>
      </Paper>
      <Paper p="md">
        <Text fw={600}>Reported token consumption</Text>
        <Load q={ledger}>{d => <>
          <Text size="sm" c="dimmed">{d.generated ?? 'Undated'} · {fmt(d.window_days)} days · {fmt(d.totals?.ci_unpriced_runs)} unpriced runs. Counters may omit unmetered activity. No quota inferred from usage.</Text>
          <SimpleGrid cols={{ base: 2, md: 4 }}>{tokenKeys.map((k,i) => <Stack key={k} gap={0}><Text size="sm">{labels[i]}</Text><Text fw={600}>{fmt(reportedTokens(d, k))}</Text></Stack>)}</SimpleGrid>
        </>}</Load>
      </Paper>
      <Paper p="md">
        <Group justify="space-between"><Text fw={600}>Machine availability</Text><Anchor component={Link} to={to.nodes()}>Nodes</Anchor></Group>
        <Load q={nodes}>{d => <>
          <Text size="sm" c="dimmed">{d.generated_at} · Physical readings do not establish free CPU hours or GPU slots.</Text>
          {d.nodes.map(n => {
            const c = available(n);
            return <Group key={n.name} justify="space-between" mt="xs">
              <Text>{n.name} · {n.status}</Text>
              <Text size="sm">{c ? fmt(c.cpus) + ' CPUs total · ' + gib(c.mem_available) + ' GiB RAM free · ' + gib(c.disk_free) + ' GiB disk free' : 'No confirmed capacity'}</Text>
            </Group>;
          })}
        </>}</Load>
      </Paper>
    </Stack>
  );
}
