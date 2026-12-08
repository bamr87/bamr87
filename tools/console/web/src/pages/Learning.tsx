// The Learning page: outcome learning, shadow only (/api/learn,
// fleetcore/learn.py, docs/LEARNING.md, ADR 0010). What became of each loop's
// output in the window (landed, rejected, stale, still working, too young to
// judge), a landing estimate with its interval, how long the backlog takes to
// land and the advice that follows, and — for one loop — its arms, the plan for
// the next slots and the replay test. It steers nothing. It reads the local
// lake, so it needs a console. The rules it applies live in learnView.ts.
import { Link, useSearchParams } from 'react-router';
import { Anchor, Badge, Group, NumberInput, Stack, Table, Text } from '@mantine/core';
import { hasConsole } from '../api/backend';
import { useLearn, useOrchestration } from '../api/hooks';
import type { LearnConfig, LearnDoc, LearnLoop } from '../api/orchestrationTypes';
import { Banner, Empty, Load, LocalOnly, Mono, PageHeader, Section, Status } from '../components/ui';
import { to } from '../lib/links';
import u from '../styles/utils.module.css';
import { adviceText, adviceTone, backlogText, clampSlots, estimateText, keyToLoop, lakeName } from './learnView';
import { PlanTable, ReplayLine, ShadowNote } from './OrchestrationParts';

function ConfigLine({ c }: { c: LearnConfig }) {
  return (
    <Text size="sm" c="dimmed">
      Last {c.window_days} days · an output is stale after {c.horizon_days} days · half-life {c.half_life_days} days · prior strength {c.prior_strength}
      {' '}· enough evidence at {c.min_resolved} resolved · backlog slow at {c.backlog_weeks.slow} weeks, hold at {c.backlog_weeks.hold}
    </Text>
  );
}

function LoopTable({ doc, selected, pick }: { doc: LearnDoc; selected: string; pick: (loop: string) => void }) {
  const orch = useOrchestration();
  const owners = keyToLoop(orch.data?.loops);
  return (
    <Table.ScrollContainer minWidth={1240}>
      <Table verticalSpacing={6} fz="sm" data-testid="learning-table">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>loop</Table.Th>
            <Table.Th ta="right">outputs</Table.Th>
            <Table.Th ta="right">landed</Table.Th>
            <Table.Th ta="right">rejected</Table.Th>
            <Table.Th ta="right">stale</Table.Th>
            <Table.Th ta="right">working</Table.Th>
            <Table.Th ta="right">young</Table.Th>
            <Table.Th ta="right">landed %</Table.Th>
            <Table.Th>estimate [low–high]</Table.Th>
            <Table.Th ta="right">median days to land</Table.Th>
            <Table.Th>backlog</Table.Th>
            <Table.Th>enough evidence</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {doc.loops.map((l) => {
            const owner = owners.get(l.loop);
            return (
              <Table.Tr key={l.loop} data-loop={l.loop} data-selected={selected === l.loop || undefined}
                bg={selected === l.loop ? 'var(--mantine-color-default-hover)' : undefined}>
                <Table.Td>
                  <Anchor component="button" type="button" size="sm" fw={600} ff="monospace" onClick={() => pick(selected === l.loop ? '' : l.loop)} aria-pressed={selected === l.loop}>
                    {l.loop}
                  </Anchor>
                  {owner ? <Text size="xs"><Anchor component={Link} to={to.agent(owner.id)} size="xs">{owner.id} on Agents</Anchor></Text> : null}
                </Table.Td>
                <Table.Td ta="right">{l.outputs}</Table.Td>
                <Table.Td ta="right">{l.counts.landed}</Table.Td>
                <Table.Td ta="right">{l.counts.rejected}</Table.Td>
                <Table.Td ta="right">{l.counts.stale}</Table.Td>
                <Table.Td ta="right">{l.counts.working}</Table.Td>
                <Table.Td ta="right">{l.counts.young}{l.counts.unread ? <Text span size="xs" c="dimmed"> (+{l.counts.unread} unread)</Text> : null}</Table.Td>
                <Table.Td ta="right">{l.landed_pct == null ? '—' : `${l.landed_pct}%`}</Table.Td>
                <Table.Td className={u.nowrap}>{estimateText(l.estimate)}</Table.Td>
                <Table.Td ta="right">{l.median_days_to_land ?? '—'}</Table.Td>
                <Table.Td>
                  <Group gap={6} wrap="nowrap">
                    <Text size="sm" className={u.nowrap}>{backlogText(l.pressure)}</Text>
                    <Status tone={adviceTone(l.pressure.advice)} title={adviceText(l.pressure.advice)}>{l.pressure.advice}</Status>
                  </Group>
                </Table.Td>
                <Table.Td>{l.enough ? <Status tone="good">yes</Status> : <Text span size="xs" c="dimmed">no ({l.resolved} resolved)</Text>}</Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

function Arms({ l }: { l: LearnLoop }) {
  if (!l.arms.length) return <Empty>No arm has output yet.</Empty>;
  const more = (l.arm_count ?? l.arms.length) - l.arms.length;
  return (
    <Stack gap={4}>
      <Table.ScrollContainer minWidth={720}>
        <Table verticalSpacing={4} fz="sm" data-testid="learning-arms">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>arm</Table.Th><Table.Th ta="right">landed</Table.Th><Table.Th ta="right">rejected</Table.Th><Table.Th ta="right">stale</Table.Th>
              <Table.Th ta="right">working</Table.Th><Table.Th ta="right">young</Table.Th><Table.Th>estimate [low–high]</Table.Th><Table.Th ta="right">evidence</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {l.arms.map((a) => (
              <Table.Tr key={a.arm}>
                <Table.Td><Mono>{a.arm}</Mono></Table.Td>
                <Table.Td ta="right">{a.counts.landed}</Table.Td>
                <Table.Td ta="right">{a.counts.rejected}</Table.Td>
                <Table.Td ta="right">{a.counts.stale}</Table.Td>
                <Table.Td ta="right">{a.counts.working}</Table.Td>
                <Table.Td ta="right">{a.counts.young}</Table.Td>
                <Table.Td className={u.nowrap}>{estimateText(a.estimate)}</Table.Td>
                <Table.Td ta="right">{a.estimate.evidence}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {more > 0 ? <Text size="xs" c="dimmed">{more} more arm(s) not shown</Text> : null}
    </Stack>
  );
}

function LoopDetail({ loop, slots, setSlots }: { loop: string; slots: number; setSlots: (n: number) => void }) {
  const q = useLearn({ loop, slots, limit: 50 });
  return (
    <Section
      title={<>Loop <Mono>{loop}</Mono></>}
      description="Each arm (a repository, for a loop that files across the fleet) with its own estimate; the plan gives each a share of the next slots by how likely it is to land best (Thompson sampling); the replay asks whether knowing the arm would have predicted better."
      actions={<NumberInput size="xs" w={120} label="slots to plan" min={1} max={20} value={slots} onChange={(v) => setSlots(clampSlots(v))} />}
    >
      <Load q={q}>
        {(doc) => {
          if (!doc.available) return <Banner tone="warn" title="The lake cannot answer">{doc.reason ?? 'No reason was given.'}</Banner>;
          const l = doc.loops.find((x) => x.loop === loop);
          if (!l) return <Empty>The learning engine has no loop called {loop}.</Empty>;
          return (
            <Stack gap="md">
              <Stack gap={4}><Text size="sm" fw={600}>Arms</Text><Arms l={l} /></Stack>
              {l.plan ? <Stack gap={4}><Text size="sm" fw={600}>Plan for the next {l.plan.slots} slots</Text><PlanTable plan={l.plan} /></Stack> : null}
              {l.replay ? <Stack gap={4}><Text size="sm" fw={600}>Replay</Text><ReplayLine replay={l.replay} /></Stack> : null}
            </Stack>
          );
        }}
      </Load>
    </Section>
  );
}

function Body() {
  const [sp, setSp] = useSearchParams();
  const selected = sp.get('loop') ?? '';
  const slots = clampSlots(sp.get('slots') ?? 5);
  const q = useLearn({ slots: 5 });
  const set = (loop: string, n: number) => {
    const qs = new URLSearchParams();
    if (loop) qs.set('loop', loop);
    if (loop && n !== 5) qs.set('slots', String(n));
    setSp(qs, { replace: true });
  };
  return (
    <Load q={q}>
      {(doc) => {
        if (!doc.available) {
          return <Banner tone="warn" title="The lake cannot answer">{doc.reason ?? 'No reason was given.'} The lake is filled by <Mono>tools/dash lake sync</Mono>.</Banner>;
        }
        return (
          <>
            <Stack gap={4}>
              <Group gap="xs">
                <Text size="xs" c="dimmed">Mode</Text>
                <Badge variant="light" color="gray" tt="none" data-testid="learning-mode">{doc.mode ?? 'unknown'}</Badge>
              </Group>
              {doc.config ? <ConfigLine c={doc.config} /> : null}
              <Text size="xs" c="dimmed">
                Source: {doc.source?.kind === 'lake' ? <>the local lake (<Mono dim>{lakeName(doc.source.path)}</Mono>)</> : doc.source?.kind ?? 'unknown'} · {doc.source?.rows ?? 0} rows
                {doc.generated_at ? ` · read ${doc.generated_at}` : ''}
              </Text>
            </Stack>
            {(doc.notes ?? []).map((n) => <Banner key={n} tone="info">{n}</Banner>)}
            {doc.mode === 'shadow' ? <ShadowNote /> : null}
            <Section title="Loops" description="One row per loop the engine attributes output to (fleet.yml `learning.loops`). Pick a loop for its arms, its plan and its replay.">
              {doc.loops.length ? <LoopTable doc={doc} selected={selected} pick={(l) => set(l, slots)} /> : <Empty>No loop is configured in `learning.loops`.</Empty>}
            </Section>
            {selected ? <LoopDetail loop={selected} slots={slots} setSlots={(n) => set(selected, n)} /> : null}
          </>
        );
      }}
    </Load>
  );
}

export function Learning() {
  return (
    <div data-testid="learning-page">
      <PageHeader
        title="Learning"
        description="What became of each loop's output, how likely the next one is to land, and what a plan would do with the next slots — read from the local data lake. The mode (`learning.mode`) says whether the plan advises or steers anything."
      />
      {hasConsole() ? <Body /> : <LocalOnly what="Outcome learning reads the data lake on the operator's machine" />}
    </div>
  );
}
