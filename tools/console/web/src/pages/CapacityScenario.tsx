import { useState } from 'react';
import { Button, Group, Paper, Stack, Table, Text, TextInput } from '@mantine/core';
import { fmt } from '../lib/format';
import { batchPlan, type Requirement } from './capacityView';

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
const headings = ['Supply', 'Unavailable', 'Used', 'Open reservations', 'Per job'];

function input(label: string, value: number, change: (n: number) => void) {
  return <TextInput aria-label={label} type="number" min={0} step={1} w={112}
    value={Number.isNaN(value) ? '' : value} onChange={e => change(e.currentTarget.valueAsNumber)} />;
}

export function CapacityScenario() {
  const [quantity, setQuantity] = useState(20);
  const [resources, setResources] = useState(examples);
  const plan = batchPlan(quantity, resources);
  return (
    <Paper p="md">
      <Stack gap="sm">
        <Group justify="space-between">
          <Text fw={600}>Weekly what-if plan · example inputs</Text>
          <Button variant="light" size="xs" onClick={() => { setQuantity(20); setResources(examples); }}>Reset example</Button>
        </Group>
        <Text size="sm">Model one batch of similar jobs. Enter gross weekly supply and separate deductions in whole units. Reservations exclude amounts already used. Changes stay on this screen.</Text>
        <Group><Text size="sm">Jobs requested</Text>{input('Jobs requested', quantity, setQuantity)}</Group>
        {plan ? (
          <Text role="status" fw={600}>
            {fmt(plan.feasible)} fit · {fmt(plan.remaining)} deferred · {plan.limiting.length ? 'Limited by ' + plan.limiting.join(', ') : 'All requested jobs fit'}
          </Text>
        ) : <Text role="alert">Enter nonnegative whole numbers and a positive requirement per job. Reduce oversized inputs.</Text>}
        <Table.ScrollContainer minWidth={1020}>
          <Table>
            <Table.Thead><Table.Tr>{['Resource', ...headings, 'Net', 'Required', 'Shortfall', 'Jobs'].map(h => <Table.Th key={h}>{h}</Table.Th>)}</Table.Tr></Table.Thead>
            <Table.Tbody>{resources.map((r, i) => {
              const result = plan?.rows[i];
              return <Table.Tr key={r.resource}>
                <Table.Td>{r.resource}{r.advisory ? ' (advisory)' : ''}<Text size="xs">{r.unit}</Text></Table.Td>
                {fields.map((key, j) => <Table.Td key={key}>{input(r.resource + ' ' + headings[j], r[key],
                  n => setResources(old => old.map((v, k) => k === i ? { ...v, [key]: n } : v)))}</Table.Td>)}
                <Table.Td>{fmt(result?.balance)}</Table.Td><Table.Td>{fmt(result?.demand)}</Table.Td>
                <Table.Td>{fmt(result?.shortfall)}</Table.Td><Table.Td>{fmt(result?.jobs)}</Table.Td>
              </Table.Tr>;
            })}</Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        <Text size="sm" c="dimmed">Net = supply − unavailable − used − open reservations. Shortfall covers the full request. The smallest non-advisory job count limits output. Review time is informational. This estimate does not reserve capacity, check concurrent placement or authorize dispatch.</Text>
      </Stack>
    </Paper>
  );
}
