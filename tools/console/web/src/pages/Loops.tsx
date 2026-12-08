// The control plane's loops: cadence from fleet.yml `schedule:`, liveness from
// the age of each loop's committed outputs. A loop's page runs its local half
// (the same tools/ entrypoint CI runs) or dispatches it in CI.
import { Link, useNavigate, useParams } from 'react-router';
import { Anchor, Button, Group, Paper, Stack, Text } from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { IconPlayerPlay } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { useJobs, useOps, useStateDoc } from '../api/hooks';
import type { AgentStep, Loop, StateDoc } from '../api/types';
import { DataTable } from '../components/DataTable';
import { useKeyScope } from '../components/keyscope';
import { Banner, External, Load, LocalOnly, Mono, PageHeader, Section, Status, type Tone } from '../components/ui';
import { JobStatus } from '../jobs/JobStatus';
import { RunButton } from '../jobs/RunButton';
import { age, when } from '../lib/format';
import { SOURCE_HOME, gh, to } from '../lib/links';
import u from '../styles/utils.module.css';

const DISPATCH_INPUTS: Record<string, Record<string, unknown>> = {
  'fanout': { kit: 'harness', target: 'gaps', dry_run: true }, 'fleet-pulse': { dry_run: true }, 'repo-evolution': { target: 'all', dry_run: true },
};

function freshness(l: Loop): { tone: Tone; text: string } {
  if (!l.outputs.length) return { tone: 'info', text: 'no committed output' };
  if (l.missing_outputs.length) return { tone: 'crit', text: `missing: ${l.missing_outputs.join(', ')}` };
  if (l.stalest_output_days == null) return { tone: 'info', text: 'no stamp' };
  return l.stalest_output_days > 3 ? { tone: 'warn', text: `stalest output ${age(l.stalest_output_days)}` } : { tone: 'good', text: `outputs ${age(l.stalest_output_days)} old` };
}

export function Loops() {
  const state = useStateDoc();
  return (
    <>
      <PageHeader title="Loops" description="Every reconciliation loop the hub runs. Each card opens the loop: its schedule, outputs, the operations that are its local half, and a dispatch for its CI half." />
      <Load q={state}>
        {(s) => (s.loops_error ? <Banner tone="crit" title="The loop index did not load">{s.loops_error}</Banner> : (
          <SimpleGrid cols={{ base: 1, md: 2, xl: 3 }} spacing="md">
            {s.loops.map((l) => {
              const f = freshness(l);
              // The card is a link, so the loop's Agents record is a second link beside it, never inside it.
              return (
                <Stack key={l.id} gap={4}>
                  <Paper p="md" component={Link} to={to.loop(l.id)} className={u.tileLink}>
                    <Stack gap={6}>
                      <Group justify="space-between" align="flex-start" wrap="nowrap" gap="xs">
                        <Text fw={600}>{l.title}</Text>
                        <Status tone={f.tone}>{f.text}</Status>
                      </Group>
                      <Text size="sm" c="dimmed"><Mono>{l.workflow}.yml</Mono> · {l.cron_human}</Text>
                      <Text size="xs" c="dimmed">{l.local_ops.length} local operation(s) · {l.outputs.length} committed output(s)</Text>
                    </Stack>
                  </Paper>
                  <Anchor component={Link} to={to.agent(l.workflow)} size="xs" pl="xs" data-testid="loop-agents-link">
                    Agents record: switches, agents, caps, every setting
                  </Anchor>
                </Stack>
              );
            })}
          </SimpleGrid>
        ))}
      </Load>
    </>
  );
}

/** The op-form link for one agent step: the user picks the target there, and the server confirms a spending run. */
const runLocally = (st: AgentStep) => to.op('loop-run', { loop: st.loop, step: st.step });

function LoopBody({ l, s }: { l: Loop; s: StateDoc }) {
  const ops = useOps();
  const jobs = useJobs();
  const navigate = useNavigate();
  const byId = new Map((ops.data ?? []).map((o) => [o.id, o]));
  const f = freshness(l);
  const steps = l.agent_steps ?? [];
  // Run locally needs a console (the runner, the clone, the sandbox live there): the public build shows the step, not a button.
  const local = hasConsole() && steps.length > 0;
  const blocked = byId.get('loop-run')?.unavailable ?? null;
  useKeyScope({ loopRun: () => navigate(runLocally(steps[0])) }, local);
  const mine = (jobs.data ?? []).filter((j) => l.local_ops.includes(j.op)
    || (j.op === 'loop-run' && j.params?.loop === l.workflow)
    || (j.op === 'dispatch' && j.argv.join(' ').includes(`${l.workflow}.yml`)));
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Loops', to: to.loops() }, { label: l.title }]}
        title={l.title}
        badges={<Status tone={f.tone}>{f.text}</Status>}
        description={<><Mono>{l.workflow}.yml</Mono> · {l.cron_human}{l.cron ? <> · <Mono>{l.cron}</Mono></> : null}</>}
        actions={
          <>
            <Anchor component={Link} to={to.workflow(l.workflow)} size="sm">{l.workflow}.yml</Anchor>
            <Anchor component={Link} to={to.agent(l.workflow)} size="sm" data-testid="loop-agents-link">Agents record</Anchor>
            <External href={gh.hubFile(l.doc)} size="sm">{l.doc}</External>
            <External href={gh.hubWorkflowRuns(l.workflow)} size="sm">runs on GitHub</External>
            <RunButton op="dispatch" params={{ workflow: l.workflow, fields: DISPATCH_INPUTS[l.workflow] ?? {} }} variant="filled">
              Dispatch in CI{DISPATCH_INPUTS[l.workflow] ? ' (dry run)' : ''}
            </RunButton>
            {local ? (
              <Button size="xs" variant="filled" leftSection={<IconPlayerPlay size={14} />} component={Link} to={runLocally(steps[0])}
                disabled={Boolean(blocked)} title={blocked ?? 'The same agent step CI runs, on this machine — a dry run (L)'} data-testid="run-locally">
                Run locally (dry run)
              </Button>
            ) : null}
          </>
        }
      />
      {steps.length ? (
        <Section mt={0} title="Agent step — runs here too" description="The step's spec (tools/jev/steps/) is what CI renders and what the JEV loop runner runs on this machine: one capped attempt per item in the § 13.8 sandbox, then a dry-run preview under .fleet/runs/ — never a filing from here (docs/JEV.md).">
          <Stack gap="xs">
            {steps.map((st) => (
              <Paper key={st.id} p="sm" data-testid="agent-step">
                <Group justify="space-between" wrap="wrap" gap="xs">
                  <div>
                    <Text fw={600} size="sm"><Mono>{st.id}</Mono> <Text span size="xs" c="dimmed">· {st.call_site}</Text></Text>
                    <Text size="xs" c="dimmed">{st.model} · {st.max_turns} turns · ${st.cap_usd} cap per attempt ({st.cost_label}){st.switch ? <> · switch <Mono>{st.switch.config}</Mono>={String(st.switch.config_value ?? '—')} / <Mono>vars.{st.switch.variable}</Mono></> : null}{st.publish_tier ? ` · publish tier ${st.publish_tier}` : ''}</Text>
                  </div>
                  {local
                    ? <Button size="xs" variant="default" leftSection={<IconPlayerPlay size={14} />} component={Link} to={runLocally(st)} disabled={Boolean(blocked)}>Run locally</Button>
                    : <LocalOnly what="running it" />}
                </Group>
              </Paper>
            ))}
          </Stack>
        </Section>
      ) : null}
      <Section mt={steps.length ? undefined : 0} title="Local half" description="The same tools/ entrypoints the workflow runs, run here as jobs. Each operation's page has its parameters.">
        {l.local_ops.length ? (
          <Stack gap="xs">
            {l.local_ops.filter((o) => byId.has(o)).map((o) => {
              const op = byId.get(o)!;
              return (
                <Paper key={o} p="sm">
                  <Group justify="space-between" wrap="wrap" gap="xs">
                    <div>
                      <Anchor component={Link} to={to.op(o)} fw={600} size="sm">{op.title}</Anchor>
                      <Text size="xs" c="dimmed">{op.desc}</Text>
                    </div>
                    <RunButton op={o}>Run</RunButton>
                  </Group>
                </Paper>
              );
            })}
          </Stack>
        ) : <Text size="sm" c="dimmed">This loop runs only in CI.</Text>}
      </Section>
      <Section title="Committed outputs">
        {l.outputs.length ? (
          <DataTable
            rows={l.outputs.map((o) => ({ name: o, meta: s.sources[o] }))}
            rowKey={(r) => r.name}
            href={(r) => SOURCE_HOME[r.name]?.page}
            columns={[
              { key: 'name', header: 'source', render: (r) => <Mono>_data/{r.name}.yml</Mono> },
              { key: 'state', header: 'freshness', render: (r) => (r.meta?.present ? <Status tone={(r.meta.age_days ?? 0) > 3 ? 'warn' : 'good'}>{age(r.meta.age_days)} old</Status> : <Status tone="crit">missing</Status>) },
              { key: 'stamp', header: 'generated', render: (r) => <Text size="xs" c="dimmed">{r.meta?.generated_at ?? '—'}</Text> },
              { key: 'page', header: 'rendered on', render: (r) => <Text size="sm">{SOURCE_HOME[r.name]?.label ?? '—'}</Text> },
            ]}
          />
        ) : <Text size="sm" c="dimmed">This loop writes no committed data the console reads.</Text>}
      </Section>
      <Section title="Jobs for this loop (this console session)">
        <DataTable
          rows={mine}
          rowKey={(j) => j.id}
          href={(j) => to.job(j.id)}
          empty="none yet"
          columns={[
            { key: 'status', header: 'status', render: (j) => <JobStatus status={j.status} state={j.state} /> },
            { key: 'title', header: 'operation', render: (j) => <Text size="sm">{j.title}</Text> },
            { key: 'started', header: 'started', render: (j) => <Text size="xs" c="dimmed">{when(j.started)}</Text> },
          ]}
        />
      </Section>
    </>
  );
}

export function LoopPage() {
  const { id = '' } = useParams();
  const state = useStateDoc();
  return (
    <Load q={state}>
      {(s) => {
        if (s.loops_error) return <Banner tone="crit" title="The loop index did not load">{s.loops_error}</Banner>;
        const l = s.loops.find((x) => x.id === id);
        return l ? <LoopBody l={l} s={s} /> : <Banner tone="warn" title="No such loop">There is no loop with id {id}. <Anchor component={Link} to={to.loops()}>All loops</Anchor></Banner>;
      }}
    </Load>
  );
}
