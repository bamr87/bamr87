import { Anchor, Button, Group, Paper, Stack, Text } from '@mantine/core';
import { Link, useSearchParams } from 'react-router';
import { mode } from '../api/backend';
import { useJobs } from '../api/hooks';
import type { StateDoc } from '../api/types';
import { SimpleGrid } from '../components/Layout';
import { Section } from '../components/ui';
import { Capacity } from './Capacity';
import { lastRuns } from './opsView';
import { JobStatus } from '../jobs/JobStatus';
import { to } from '../lib/links';
import { checks, checkPath, destinations, factorySignals, factoryView, views } from './factoryView';

function CheckHistory({ view }: { view: keyof typeof checks }) {
  const jobs = useJobs();
  const last = lastRuns(jobs.data ?? []);
  return (
    <Paper p="md">
      <Text fw={600}>Latest console jobs</Text>
      <Text size="sm" c="dimmed">Open an operation to review its settings before running it. Job status describes the process. Check its output for findings.</Text>
      {jobs.isError ? <Text role="alert">Job history unavailable</Text> : null}
      {checks[view].map(([op, label]) => {
        const job = last.get(op);
        return (
          <Group key={op} justify="space-between" mt="sm">
            <Anchor component={Link} to={checkPath(op)} size="sm">{label}</Anchor>
            {job && !jobs.isError ? (
              <Group gap="xs">
                <JobStatus status={job.status} state={job.state} />
                <Anchor component={Link} to={to.job(job.id)} size="sm">
                  {job.params?.dry_run ? 'Preview' : 'Job'} · {job.started ?? job.created ?? job.id}
                </Anchor>
              </Group>
            ) : <Text size="sm" c="dimmed">{jobs.isPending ? 'Loading…' : jobs.isError ? 'Unknown' : 'No recent job'}</Text>}
          </Group>
        );
      })}
    </Paper>
  );
}

export function FactoryPanel({ state }: { state: StateDoc }) {
  const [params, setParams] = useSearchParams();
  const view = factoryView(params.get('factory'));
  const backend = mode();
  return (
    <Section title="Software factory" description={backend === 'snapshot' ? 'Published snapshot · Connect a console for local jobs.' : backend === 'remote' ? 'Connected console · Source times vary.' : 'Local console · Source times vary.'}>
      <Stack gap="sm">
        <SimpleGrid cols={{ base: 1, md: 3 }}>
          {factorySignals(state).map(signal => (
            <Paper key={signal.label} p="sm">
              <Anchor component={Link} to={signal.path} fw={600}>{signal.label} · {signal.count ?? 'Unknown'}</Anchor>
              <Text size="sm" c="dimmed">{signal.date || 'Source time unknown'}</Text>
            </Paper>
          ))}
        </SimpleGrid>
        <Group gap="xs" role="group" aria-label="Factory views">
          {views.map(v => (
            <Button key={v} size="sm" variant={view === v ? 'filled' : 'light'} aria-pressed={view === v}
              onClick={() => {
                const next = new URLSearchParams(params);
                next.set('factory', v.toLowerCase());
                setParams(next, { preventScrollReset: true });
              }}>{v}</Button>
          ))}
        </Group>
        {view === 'Capacity' ? <Capacity state={state} /> : <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
          {destinations[view].map(([label, path, text]) => (
            <Paper p="sm" key={path}>
              <Anchor component={Link} to={path} fw={600}>{label}</Anchor>
              <Text size="sm" c="dimmed">{text}</Text>
            </Paper>
          ))}
        </SimpleGrid>}
        {view === 'Test' || view === 'Evaluate' ? backend === 'snapshot'
          ? <Anchor component={Link} to={to.connect()}>Connect to inspect and run console jobs</Anchor>
          : <CheckHistory view={view} /> : null}
      </Stack>
    </Section>
  );
}
