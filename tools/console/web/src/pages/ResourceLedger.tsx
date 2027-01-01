import { useState } from 'react';
import { Button, Group, Paper, Stack, Table, Text, TextInput } from '@mantine/core';
import { mode } from '../api/backend';
import { post } from '../api/client';
import { fmt } from '../lib/format';
import type { ResourcePlan } from './resourcePlan';

interface Reading {
  resource: string; label: string; unit: string; owner: string; basis: string; period: string | null;
  value: number | null; supply: number | null; quality: string; stale?: boolean;
  source: string; observed: string | null; entry?: number; delta?: number | null; ceilingAt?: string;
}
interface Journal { resources: Reading[]; entries: Reading[] }
type Replay = ResourcePlan & { entry: number; stale: boolean; hypothetical: boolean };

export function ResourceLedger({ eligible }: { eligible?: number }) {
  const [doc, setDoc] = useState<Journal>();
  const [pick, select] = useState<Reading>();
  const [jobs, count] = useState('1');
  const [rate, cost] = useState('');
  const [allowance, limit] = useState('');
  const [plan, show] = useState<Replay>();
  const [error, fail] = useState('');
  const [busy, wait] = useState(false);
  if (mode() === 'snapshot') return <Text size="sm">Connect a Console to record and replay measured resources.</Text>;
  function choose(r?: Reading) {
    select(r); show(undefined); fail(''); cost(''); limit('');
  }
  async function run(replay: boolean) {
    wait(true); fail(''); show(undefined);
    try {
      if (replay && pick) {
        const p = await post<Replay>('/api/capacity/replay', {
          entry: pick.entry, quantity: Number(jobs), perJob: Number(rate),
          ...(pick.supply == null ? { allowance: Number(allowance) } : {}),
        });
        if (!p.advisoryOnly || p.entry !== pick.entry || p.rows?.[0]?.resource !== pick.resource || !p.orders?.[0])
          throw new Error('Unexpected replay result');
        show(p);
      } else {
        choose(); setDoc(undefined);
        const d = await post<Journal>('/api/capacity/record', {});
        if (!Array.isArray(d.resources) || !Array.isArray(d.entries)) throw new Error('Unexpected ledger result');
        setDoc(d);
      }
    } catch (e) { fail(e instanceof Error ? e.message : 'Resource ledger unavailable'); }
    finally { wait(false); }
  }
  function field(label: string, value: string, update: (v: string) => void) {
    return <TextInput type="number" min={0} step={1} disabled={busy} label={label} value={value}
      onChange={e => { show(undefined); update(e.currentTarget.value); }} />;
  }
  const valid = [jobs, rate, ...(pick?.supply == null ? [allowance] : [])]
    .every(v => /^\d+$/.test(v) && Number.isSafeInteger(Number(v))) && Number(rate) > 0;
  function table(rows: Reading[], history = false) {
    return <Table.ScrollContainer minWidth={760}><Table striped>
      <Table.Thead><Table.Tr>{['Resource', 'Reading', history ? 'Change' : 'Balance', 'Period · evidence', 'Source time', 'Entry']
        .map(h => <Table.Th key={h}>{h}</Table.Th>)}</Table.Tr></Table.Thead>
      <Table.Tbody>{rows.map(r => <Table.Tr key={r.entry ?? r.resource}>
        <Table.Td>{r.label}<Text size="xs">{r.owner} · {r.basis}</Text></Table.Td>
        <Table.Td>{fmt(r.value)} {r.unit}</Table.Td>
        <Table.Td>{history ? fmt(r.delta) : r.supply == null || r.value == null ? '—'
          : r.basis === 'free gauge' ? fmt(r.value) : fmt(r.supply - r.value) + ' of ' + fmt(r.supply)}</Table.Td>
        <Table.Td>{r.period ?? '—'}<Text size="xs">{r.stale && 'Historical · '}{r.quality}</Text></Table.Td>
        <Table.Td>{r.observed ?? '—'}<Text size="xs">{r.source}</Text></Table.Td>
        <Table.Td>{r.entry && <Button size="xs" variant="light" disabled={busy} onClick={() => choose(r)}>Plan #{r.entry}</Button>}</Table.Td>
      </Table.Tr>)}</Table.Tbody>
    </Table></Table.ScrollContainer>;
  }
  return <Paper p="md"><Stack gap="sm">
    <Group justify="space-between"><Text fw={600}>Resource master and transaction ledger</Text>
      <Button disabled={busy} onClick={() => run(false)}>Record readings</Button></Group>
    <Text size="sm">Save existing meters and cached node readings to the local Console ledger. Repeated snapshots count once. No dispatch, reservations or budget changes.</Text>
    {error && <Text role="alert">{error}</Text>}
    {doc && <>{table(doc.resources)}
      <details><summary>Recent entries · up to 100</summary>
        <Text size="sm">Change compares consecutive billing readings within one month. Never sum overlapping windows or free capacity snapshots.</Text>
        {table(doc.entries, true)}</details></>}
    {pick && <><Text fw={600}>As of {pick.observed} · {pick.label} #{pick.entry}</Text>
      <Text size="sm">Single resource · {pick.quality} evidence. Other constraints and reservations are excluded.
        {pick.ceilingAt && ' Ceiling from harness_registry.yml at ' + pick.ceilingAt}</Text>
      {eligible != null && <Button size="xs" variant="light" disabled={busy} onClick={() => {
        show(undefined); count(String(eligible));
      }}>Use implementation queue ({eligible})</Button>}
      <Group align="end">{field('Jobs', jobs, count)}{field(pick.unit + ' per job', rate, cost)}
        {pick.supply == null && field('Hypothetical total ' + pick.unit, allowance, limit)}
        <Button disabled={!valid || busy} onClick={() => run(true)}>Replay plan</Button></Group></>}
    {plan && pick && <Text role="status">{plan.stale && 'Historical · '}{plan.hypothetical && 'Hypothetical allowance · '}
      {fmt(plan.orders[0].feasible)} fit · {fmt(plan.orders[0].remaining)} deferred · {fmt(plan.rows[0].shortfall)} {pick.unit} short</Text>}
  </Stack></Paper>;
}
