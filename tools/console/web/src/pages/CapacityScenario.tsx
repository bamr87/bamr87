import { useState } from 'react';
import { Button, Checkbox, Group, Paper, Stack, Table, Text, TextInput } from '@mantine/core';
import { fmt } from '../lib/format';
import { mode } from '../api/backend';
import { post } from '../api/client';
import type { WorkLoop } from '../api/types';
import { batchPlan, type Requirement } from './capacityView';
import { scenario, type ResourcePlan } from './resourcePlan';

const examples: Requirement[] = [
  ['Metered budget', 'US cents', 12000, 400],
  ['Input', 'tokens', 1000000, 40000],
  ['Output', 'tokens', 100000, 8000],
  ['GPU', 'minutes', 360, 24],
  ['CI runner', 'minutes', 300, 12],
  ['Reviewer', 'minutes', 120, 10],
].map(([resource, unit, supply, perJob]) => ({
  resource: String(resource), unit: String(unit), supply: Number(supply), perJob: Number(perJob),
  unavailable: 0, used: 0, committed: 0, advisory: resource === 'Reviewer',
}));

const fields = ['supply', 'unavailable', 'used', 'committed', 'perJob'] as const;
const headings = ['Supply', 'Unavailable', 'Used', 'Open reservations', 'Per job A'];

function input(label: string, value: number, change: (n: number) => void) {
  return <TextInput aria-label={label} type="number" min={0} step={1} w={108}
    value={Number.isNaN(value) ? '' : value} onChange={e => change(e.currentTarget.valueAsNumber)} />;
}

export function CapacityScenario({ loops }: { loops: WorkLoop[] }) {
  const snapshot = mode() === 'snapshot';
  const [quantity, setQuantity] = useState(20);
  const [resources, setResources] = useState(examples);
  const [second, setSecond] = useState<number | null>(null);
  const [rates, setRates] = useState(examples.map(r => r.perJob));
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{ key: string; plan?: ResourcePlan; error?: string }>();
  const mixed = !snapshot && second !== null;
  const request = scenario(resources, quantity, mixed ? second : null, rates);
  const key = JSON.stringify(request);
  const result = answer?.key === key && !snapshot ? answer : undefined;
  const board = loops.find(l => l.id === 't2');
  // Only a disconnected Pages build needs the single-batch offline calculator.
  const offline = snapshot ? batchPlan(quantity, resources) : null;
  const valid = [quantity, ...(mixed ? [second] : [])].every(n => Number.isSafeInteger(n) && n >= 0)
    && resources.every((r,i) => fields.every(k => Number.isSafeInteger(r[k]) && r[k] >= 0)
      && r.perJob > 0 && (!mixed || (Number.isSafeInteger(rates[i]) && rates[i] > 0)));
  async function preview() {
    setBusy(true);
    setAnswer(undefined);
    try {
      const plan = await post<ResourcePlan>('/api/capacity/preview', request);
      if (plan.schema !== 'fleet-capacity/v1' || plan.advisoryOnly !== true || !Array.isArray(plan.orders)
        || plan.orders.length !== request.orders.length || plan.rows?.length !== resources.length
        || !resources.every((r,i) => plan.rows[i]?.resource === r.resource)) throw new Error('Unexpected capacity response');
      setAnswer({ key, plan });
    } catch (error) {
      setAnswer({ key, error: error instanceof Error ? error.message : 'Capacity preview unavailable' });
    } finally {
      setBusy(false);
    }
  }
  return (
    <Paper p="md">
      <Stack gap="sm">
        <Group justify="space-between">
          <Text fw={600}>Weekly what-if plan · example inputs</Text>
          <Button variant="light" size="xs" onClick={() => {
            setQuantity(20); setResources(examples); setSecond(null); setRates(examples.map(r => r.perJob)); setAnswer(undefined);
          }}>Reset example</Button>
        </Group>
        <Text size="sm">Use gross supply for one week. Reservations exclude usage already posted. All rates and supplies are assumptions. {snapshot
          ? 'Offline example only. Connect a console for the shared planner.'
          : 'Preview sends only these quantities and resource assumptions to the console. Batch A has priority over B.'}</Text>
        <Group>
          <Text size="sm">Jobs A</Text>{input('Jobs A', quantity, setQuantity)}
          {board && <Button size="xs" variant="light" onClick={() => setQuantity(board.eligible)}>Use implementation queue ({board.eligible})</Button>}
          {!snapshot && <Checkbox label="Add competing batch" checked={mixed} onChange={e => setSecond(e.currentTarget.checked ? 5 : null)} />}
          {mixed && <><Text size="sm">Jobs B</Text>{input('Jobs B', second, setSecond)}</>}
        </Group>
        {!snapshot && <Button loading={busy} disabled={!valid} onClick={preview}>Preview capacity</Button>}
        {(!valid || (snapshot && !offline)) && <Text role="alert">Enter nonnegative whole numbers and positive requirements per job. Reduce oversized inputs.</Text>}
        {result?.error && <Text role="alert">{result.error}</Text>}
        {offline && <Text role="status">{fmt(offline.feasible)} fit · {fmt(offline.remaining)} deferred · {offline.limiting.length ? 'Limited by ' + offline.limiting.join(', ') : 'All requested jobs fit'}</Text>}
        {result?.plan?.orders.map(order => <Text key={order.id} role="status" fw={600}>
          Batch {order.id} · {order.feasible} fit · {order.remaining} deferred · {order.status === 'unknown'
            ? 'Missing supply for ' + order.unknown.join(', ')
            : order.limiting.length ? 'Limited by ' + order.limiting.join(', ') : 'All requested jobs fit'}
        </Text>)}
        <Table.ScrollContainer minWidth={mixed ? 1160 : 1050}>
          <Table>
            <Table.Thead><Table.Tr>{['Resource', ...headings, ...(mixed ? ['Per job B'] : []), 'Net', 'Required', 'Planned', 'After plan', 'Shortfall'].map(h => <Table.Th key={h}>{h}</Table.Th>)}</Table.Tr></Table.Thead>
            <Table.Tbody>{resources.map((r, i) => {
              const row = result?.plan?.rows[i];
              const source = row ?? offline?.rows[i];
              const allocated = row?.allocated ?? (offline ? offline.feasible * r.perJob : null);
              const left = row ? row.remaining : offline ? offline.rows[i].balance - offline.feasible * r.perJob : null;
              return <Table.Tr key={r.resource}>
                <Table.Td>{r.resource}{r.advisory ? ' (advisory)' : ''}<Text size="xs">{r.unit}</Text></Table.Td>
                {fields.map((field, j) => <Table.Td key={field}>{input(r.resource + ' ' + headings[j], r[field],
                  n => setResources(old => old.map((v, k) => k === i ? { ...v, [field]: n } : v)))}</Table.Td>)}
                {mixed && <Table.Td>{input(r.resource + ' Per job B', rates[i], n => setRates(old => old.map((v,k) => k === i ? n : v)))}</Table.Td>}
                <Table.Td>{fmt(source?.balance)}</Table.Td><Table.Td>{fmt(source?.demand)}</Table.Td>
                <Table.Td>{fmt(allocated)}</Table.Td><Table.Td>{fmt(left)}</Table.Td><Table.Td>{fmt(source?.shortfall)}</Table.Td>
              </Table.Tr>;
            })}</Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        <Text size="sm" c="dimmed">Net = supply − unavailable − used − open reservations. Shortfall covers the full request. Review time is advisory. This estimate does not reserve capacity, check concurrent placement or authorize dispatch.</Text>
      </Stack>
    </Paper>
  );
}
