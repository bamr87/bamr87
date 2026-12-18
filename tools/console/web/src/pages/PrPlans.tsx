// The plans of the PR queue: the ones waiting for a confirm, with who proposed
// each and why (an agent's pr_queue_plan lands here), the ones that were
// applied and by whom, and the audit record's tail: one line per op, whether
// the maintainer confirmed it or an agent applied it under standing approval.
import { useState } from 'react';
import { Badge, Button, Group, Paper, Stack, Table, Text, Title } from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { api } from '../api/client';
import { usePrPlans } from '../api/hooks';
import type { PrPlan, PrPlanSummary, PrPlans as Doc } from '../api/types';
import { Banner, Empty, Load, Mono, Status } from '../components/ui';
import { shortKey } from './prQueueView';
import classes from './PrQueue.module.css';

const when = (stamp?: string) => (stamp ? stamp.replace('T', ' ').replace(/:\d\dZ$/, ' UTC') : '');

function Waiting({ p, onReview, busy }: { p: PrPlanSummary; onReview: (id: string) => void; busy: string | null }) {
  return (
    <Paper withBorder p="sm" data-plan-waiting={p.plan_id}>
      <Group justify="space-between" align="flex-start" wrap="wrap" gap="xs">
        <Stack gap={2} className={classes.title}>
          <Group gap="xs" wrap="wrap">
            <Text size="sm" fw={600}>{p.title}</Text>
            <Badge size="sm" variant="light" color="gray">{p.counts.do} pull request{p.counts.do === 1 ? '' : 's'}</Badge>
            {p.proposed_by ? <Badge size="sm" variant="light" color="cyan">proposed by {p.proposed_by}</Badge> : <Badge size="sm" variant="light" color="grape">made here</Badge>}
            {p.standing?.ok ? <Badge size="sm" variant="outline" color="cyan">agents may apply</Badge> : null}
            {p.enabled === false ? <Badge size="sm" variant="outline" color="yellow">action is off</Badge> : null}
          </Group>
          {p.rationale ? <Text size="sm">{p.rationale}</Text> : null}
          <Text size="xs" c="dimmed">{[when(p.created_at), (p.keys ?? []).slice(0, 6).map(shortKey).join(', ') + ((p.keys ?? []).length > 6 ? ` and ${(p.keys ?? []).length - 6} more` : '')].filter(Boolean).join(' · ')}</Text>
        </Stack>
        <Button size="xs" loading={busy === p.plan_id} disabled={busy !== null && busy !== p.plan_id} onClick={() => onReview(p.plan_id)} data-review>Review</Button>
      </Group>
    </Paper>
  );
}

function Body({ doc, onPlan }: { doc: Doc; onPlan: (plan: PrPlan) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const review = async (id: string) => {
    setBusy(id);
    try {
      onPlan(await api<PrPlan>(`/api/prs/plan/${id}`));
    } catch (e) {
      notifications.show({ color: 'red', title: 'Could not open the plan', message: (e as Error).message, autoClose: 9000 });
    } finally {
      setBusy(null);
    }
  };
  // A plan whose action is off cannot be confirmed here: a merge batch is run in a terminal (§ 11.2).
  const pending = doc.plans.filter((p) => p.state === 'pending');
  const waiting = pending.filter((p) => p.enabled !== false);
  const yours = pending.filter((p) => p.enabled === false);
  const applied = doc.plans.filter((p) => p.state === 'applied');
  const s = doc.standing;
  return (
    <Stack gap="lg" data-plans>
      <Banner tone={s.enabled ? 'good' : 'info'} title={s.enabled ? 'Standing approval is on' : 'Standing approval is off'}>
        {s.enabled
          ? `An agent may apply ${s.actions.join(', ')} without your confirm on the plan: ${doc.standing_used} of ${s.per_hour} ops used in the last hour, each one a line in the record below. A merge, a close, the agent dispatch and an answer to a question always wait for you.`
          : 'Every plan waits here for your confirm. An agent applies nothing by itself until _data/fleet.yml pr_queue.standing.enabled is true, which a ratified amendment turns on (§ 11.8, § 13.9).'}
      </Banner>

      <div>
        <Title order={2} fz={15} mb={6}>Waiting for your confirm <Badge variant="light" color="gray" ml={4}>{waiting.length}</Badge></Title>
        {waiting.length ? <Stack gap="xs">{waiting.map((p) => <Waiting key={p.plan_id} p={p} onReview={(id) => void review(id)} busy={busy} />)}</Stack>
          : <Empty>Nothing waits. A plan an agent proposes with pr_queue_plan, or one you make and leave, shows up here for a week.</Empty>}
        {yours.length ? (
          <Stack gap="xs" mt="md" data-plans-yours>
            <Title order={3} fz={14}>
              To run yourself{' '}
              <Badge variant="light" color="gray" ml={4}>
                {yours.length}
              </Badge>
            </Title>
            <Text size="sm" c="dimmed" maw={900}>
              Their action is off, so the console applies none of them. A merge batch is a script
              you run in a terminal, or an order to merge in on GitHub (§ 11.2): Review opens it.
            </Text>
            {yours.map((p) => (
              <Waiting key={p.plan_id} p={p} onReview={(id) => void review(id)} busy={busy} />
            ))}
          </Stack>
        ) : null}
        {doc.counts.stale ? <Text size="xs" c="dimmed" mt={6}>{`${doc.counts.stale} older plan(s) with nothing to do, or past a week, are not shown: their pull requests have moved, so plan again.`}</Text> : null}
      </div>

      <div>
        <Title order={2} fz={15} mb={6}>Applied <Badge variant="light" color="gray" ml={4}>{doc.counts.applied}</Badge></Title>
        {applied.length ? (
          <Table verticalSpacing={5} data-plans-applied>
            <Table.Thead><Table.Tr><Table.Th>When</Table.Th><Table.Th>Action</Table.Th><Table.Th>By</Table.Th><Table.Th>Result</Table.Th><Table.Th>Plan</Table.Th></Table.Tr></Table.Thead>
            <Table.Tbody>
              {applied.map((p) => (
                <Table.Tr key={p.plan_id}>
                  <Table.Td><Text size="xs">{when(p.result?.applied_at)}</Text></Table.Td>
                  <Table.Td><Text size="sm">{p.title}</Text></Table.Td>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <Text size="sm">{p.result?.actor ?? '—'}</Text>
                      {p.result?.standing ? <Badge size="xs" variant="outline" color="cyan">standing</Badge> : null}
                    </Group>
                  </Table.Td>
                  <Table.Td><Status tone={p.result?.failed ? 'crit' : 'good'}>{`${p.result?.ok ?? 0} ok${p.result?.failed ? `, ${p.result.failed} failed` : ''}`}</Status></Table.Td>
                  <Table.Td><Mono dim>{p.plan_id}</Mono></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        ) : <Empty>No plan has been applied from this console yet.</Empty>}
      </div>

      <div>
        <Title order={2} fz={15} mb={6}>The audit record</Title>
        <Text size="sm" c="dimmed" mb={6} maw={900}>One line per op that was applied, newest first: who applied it, on which pull request, and what GitHub answered. Kept on this machine in .fleet/prqueue/audit.jsonl.</Text>
        {doc.audit.length ? (
          <Table verticalSpacing={4} data-audit>
            <Table.Thead><Table.Tr><Table.Th>When</Table.Th><Table.Th>By</Table.Th><Table.Th>Action</Table.Th><Table.Th>Pull request</Table.Th><Table.Th>Result</Table.Th></Table.Tr></Table.Thead>
            <Table.Tbody>
              {doc.audit.map((a, i) => (
                <Table.Tr key={`${a.at}-${a.key}-${i}`} data-standing={a.standing || undefined}>
                  <Table.Td><Text size="xs">{when(a.at)}</Text></Table.Td>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <Text size="xs">{a.actor ?? '—'}</Text>
                      {a.standing ? <Badge size="xs" variant="outline" color="cyan">standing</Badge> : null}
                    </Group>
                  </Table.Td>
                  <Table.Td><Text size="xs">{a.action}</Text></Table.Td>
                  <Table.Td><Mono>{shortKey(a.key)}</Mono></Table.Td>
                  <Table.Td><Text size="xs" c={a.ok ? undefined : 'red'} lineClamp={2}>{`${a.ok ? '' : 'failed: '}${a.result ?? ''}`}</Text></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        ) : <Empty>Nothing has been applied yet, so the record is empty.</Empty>}
      </div>
    </Stack>
  );
}

export function PrPlans({ onPlan }: { onPlan: (plan: PrPlan) => void }) {
  const plans = usePrPlans();
  return <Load q={plans}>{(doc) => <Body doc={doc} onPlan={onPlan} />}</Load>;
}
