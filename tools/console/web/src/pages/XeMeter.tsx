// Hourly xe meter (tools/xe_meter, GET /api/xe/meter). The machine, every
// container, and local model tokens, each with an AWS, Azure, and GCP price,
// and the same tokens priced at Anthropic, OpenAI, and xAI. Read on this
// machine. The published site has no report.
import { Button, Group, Paper, Table, Text } from '@mantine/core';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../api/client';
import { SimpleGrid } from '../components/Layout';
import { Banner, Empty, PageHeader, Section, StatTile } from '../components/ui';

type Row = Record<string, any>;
const usd = (v: unknown) => (typeof v === 'number' ? (Math.abs(v) >= 1 ? `$${v.toFixed(2)}` : `$${v.toFixed(4)}`) : '—');
const n = (v: unknown) => (typeof v === 'number' ? v.toLocaleString() : '—');
const rows = (v: unknown): Row[] => (Array.isArray(v) ? v : []);

export function XeMeter() {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState('');
  const q = useQuery({ queryKey: ['xe-meter'], queryFn: () => api<Row>('/api/xe/meter') });
  const d = q.data ?? {};
  const cap = (d.totals?.capacity_usd_hour ?? {}) as Row;
  const measured = (d.totals?.measured_usd_hour ?? {}) as Row;
  const repl = (d.totals?.replacement_usd_hour ?? {}) as Row;
  const models = (d.models ?? {}) as Row;
  const host = (d.host ?? {}) as Row;
  const running = rows(d.containers).filter((c) => c.state === 'running');
  const refresh = async () => {
    setBusy(true);
    setFault('');
    try {
      const next = await api<Row>('/api/xe/meter?refresh=1');
      client.setQueryData(['xe-meter'], next);
    } catch (e) {
      setFault((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader
        title="xe"
        description={d.basis ?? 'This machine, metered like a cloud. The capacity bill and the per-service replacement bill are alternatives: adding them counts the machine twice.'}
        actions={<Button size="xs" variant="default" loading={busy} onClick={refresh}>Measure now</Button>}
      />
      {q.error ? <Banner tone="warn">{(q.error as Error).message}</Banner> : null}
      {fault ? <Banner tone="warn">{fault}</Banner> : null}
      {!q.isLoading && !q.error && !d.hour ? <Empty>No report yet. Measure now writes the first hour.</Empty> : null}
      {d.hour ? (
        <>
          <Text size="sm" c="dimmed" mb="sm">{d.hour} · {d.sample} · CPU {host.cpu_pct}% · GPU {host.gpu_busy_pct}% at {host.gpu_watts} W · {d.counts?.running ?? 0} containers running, {d.counts?.stopped ?? 0} stopped</Text>
          <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
            <StatTile label="AWS, powered on" value={usd(cap.aws)} sub={`measured ${usd(measured.aws)}`} />
            <StatTile label="Azure, powered on" value={usd(cap.azure)} sub={`measured ${usd(measured.azure)}`} />
            <StatTile label="GCP, powered on" value={usd(cap.gcp)} sub={`measured ${usd(measured.gcp)}`} />
          </SimpleGrid>
          <Section title="Capacity" description="What it costs to leave this shape powered on for the hour. Disks are billed at the size reserved.">
            <Paper p="md"><Table.ScrollContainer minWidth={720}><Table verticalSpacing={4} striped>
              <Table.Thead><Table.Tr><Table.Th>Resource</Table.Th><Table.Th>AWS</Table.Th><Table.Th>Azure</Table.Th><Table.Th>GCP</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                <Table.Tr>
                  <Table.Td>Compute</Table.Td>
                  <Table.Td>{d.node?.aws?.sku} {usd(d.node?.aws?.usd_hour)}/hr</Table.Td>
                  <Table.Td>{d.node?.azure?.sku} {usd(d.node?.azure?.usd_hour)}/hr</Table.Td>
                  <Table.Td>{d.node?.gcp?.sku} {usd(d.node?.gcp?.usd_hour)}/hr</Table.Td>
                </Table.Tr>
                <Table.Tr>
                  <Table.Td>GPU</Table.Td>
                  <Table.Td>{d.gpu?.aws?.sku} {usd(d.gpu?.aws?.usd_hour)}/hr</Table.Td>
                  <Table.Td>{d.gpu?.azure?.sku} {usd(d.gpu?.azure?.usd_hour)}/hr</Table.Td>
                  <Table.Td>{d.gpu?.gcp?.sku} {usd(d.gpu?.gcp?.usd_hour)}/hr</Table.Td>
                </Table.Tr>
                {rows(d.disks).map((disk) => (
                  <Table.Tr key={disk.disk}>
                    <Table.Td>{disk.disk} {disk.media} {disk.gib} GiB, {disk.used_pct}% used</Table.Td>
                    <Table.Td>{disk.products?.aws?.sku} {usd(disk.products?.aws?.usd_hour)}/hr</Table.Td>
                    <Table.Td>{disk.products?.azure?.sku} {usd(disk.products?.azure?.usd_hour)}/hr</Table.Td>
                    <Table.Td>{disk.products?.gcp?.sku} {usd(disk.products?.gcp?.usd_hour)}/hr</Table.Td>
                  </Table.Tr>
                ))}
                <Table.Tr>
                  <Table.Td>Replacement of the running services</Table.Td>
                  <Table.Td>{usd(repl.aws)}/hr</Table.Td>
                  <Table.Td>{usd(repl.azure)}/hr</Table.Td>
                  <Table.Td>{usd(repl.gcp)}/hr</Table.Td>
                </Table.Tr>
              </Table.Tbody>
            </Table></Table.ScrollContainer></Paper>
            {d.gpu_note ? <Text size="xs" c="dimmed" mt="xs">{d.gpu_note}</Text> : null}
          </Section>
          <Section title="Local models" description="Tokens Ollama evaluated this hour. Electricity is the marginal cost. The three columns are the same tokens at list price, with no cache and no batch.">
            <Group gap="lg" mb="sm">
              <Text size="sm">{(models.loaded ?? []).join(', ') || 'no model loaded'}</Text>
              <Text size="sm" c="dimmed">{n(models.calls)} generations · prompt {n(models.prompt_tokens)} · completion {n(models.completion_tokens)}</Text>
              <Text size="sm">electricity {usd(models.local_usd)}</Text>
            </Group>
            <Paper p="md"><Table verticalSpacing={4} striped>
              <Table.Thead><Table.Tr><Table.Th>Same tokens priced as</Table.Th><Table.Th>Anthropic</Table.Th><Table.Th>OpenAI</Table.Th><Table.Th>xAI</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {(['peers', 'coding'] as const).map((group) => (
                  <Table.Tr key={group}>
                    <Table.Td>{group === 'peers' ? 'Peer of an 8B model' : 'Coding model'}</Table.Td>
                    {(['anthropic', 'openai', 'xai'] as const).map((vendor) => (
                      <Table.Td key={vendor}>{models[group]?.[vendor]?.model} {usd(models[group]?.[vendor]?.usd)}</Table.Td>
                    ))}
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table></Paper>
          </Section>
          <Section title="Running containers" description="Stopped containers are in the report and cost nothing this hour. A sidecar shows its measured share. A primary service shows the slice it would be billed as.">
            {running.length === 0 ? <Empty>No container was running.</Empty> : (
              <Paper p="md"><Table.ScrollContainer minWidth={860}><Table verticalSpacing={4} striped>
                <Table.Thead><Table.Tr><Table.Th>Container</Table.Th><Table.Th>CPU</Table.Th><Table.Th>Memory</Table.Th><Table.Th>AWS</Table.Th><Table.Th>Azure</Table.Th><Table.Th>GCP</Table.Th></Table.Tr></Table.Thead>
                <Table.Tbody>
                  {running.map((c) => (
                    <Table.Tr key={c.name}>
                      <Table.Td>{c.name}</Table.Td>
                      <Table.Td data-num>{typeof c.cpu_cores === 'number' ? c.cpu_cores.toFixed(2) : '—'}</Table.Td>
                      <Table.Td data-num>{typeof c.mem_bytes === 'number' ? `${(c.mem_bytes / 2 ** 20).toFixed(0)} MiB` : '—'}</Table.Td>
                      {(['aws', 'azure', 'gcp'] as const).map((vendor) => {
                        const item = c.products?.[vendor] ?? {};
                        const price = item.usd_hour_provisioned || item.usd_hour_measured;
                        return <Table.Td key={vendor}>{item.solution} {usd(price)}/hr</Table.Td>;
                      })}
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table></Table.ScrollContainer></Paper>
            )}
          </Section>
        </>
      ) : null}
    </>
  );
}
