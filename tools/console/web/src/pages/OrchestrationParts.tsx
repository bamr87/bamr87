// The pieces the Agents, Learning and Graph pages share: a finding list, the
// severity counts, the shadow note, a graph walk (impact or lineage) as lists
// grouped by kind, and the learning engine's plan and replay. Components only,
// so an edit hot-swaps; the rules they apply live in agentsView, learnView and
// graphView.
import { Link } from 'react-router';
import { Anchor, Badge, Group, Paper, Stack, Table, Text, Tooltip } from '@mantine/core';
import { useGraph } from '../api/hooks';
import type { LearnCounts, LearnPlan, LearnReplay, OrchFinding, Severity } from '../api/orchestrationTypes';
import { Banner, Empty, Load, Mono, Status } from '../components/ui';
import { to } from '../lib/links';
import u from '../styles/utils.module.css';
import { SEVERITIES, severityTone } from './agentsView';
import { groupByKind, viaText } from './graphView';
import { estimateText, share } from './learnView';

const SEVERITY_WORD: Record<Severity, string> = { error: 'error', warn: 'warning', info: 'note' };

/** One severity as a status pill. */
export function SeverityPill({ severity }: { severity: Severity }) {
  return <Status tone={severityTone(severity)}>{SEVERITY_WORD[severity] ?? severity}</Status>;
}

/** A loop's findings counted by severity, each a pill; "none" when there are none. */
export function SeverityCounts({ counts }: { counts: Record<Severity, number> }) {
  const shown = SEVERITIES.filter((s) => counts[s] > 0);
  if (!shown.length) return <Text span size="xs" c="dimmed">none</Text>;
  return (
    <Group gap={4} wrap="nowrap">
      {shown.map((s) => <Status key={s} tone={severityTone(s)} title={`${counts[s]} ${SEVERITY_WORD[s]}${counts[s] === 1 ? '' : 's'}`}>{counts[s]}</Status>)}
    </Group>
  );
}

/** Findings as a table: severity, rule, the loop (a link to its record), where, and what. */
export function FindingTable({ findings, showLoop = true, empty }: { findings: OrchFinding[]; showLoop?: boolean; empty?: string }) {
  if (!findings.length) return <Empty>{empty ?? 'No findings.'}</Empty>;
  return (
    <Table.ScrollContainer minWidth={720}>
      <Table verticalSpacing={6} fz="sm">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>severity</Table.Th>
            <Table.Th>rule</Table.Th>
            {showLoop ? <Table.Th>loop</Table.Th> : null}
            <Table.Th>where</Table.Th>
            <Table.Th>what</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {findings.map((f, i) => (
            <Table.Tr key={`${f.rule}:${f.loop ?? ''}:${f.path ?? ''}:${i}`} data-severity={f.severity}>
              <Table.Td className={u.nowrap}><SeverityPill severity={f.severity} /></Table.Td>
              <Table.Td className={u.nowrap}><Mono>{f.rule}</Mono></Table.Td>
              {showLoop ? (
                <Table.Td className={u.nowrap}>
                  {f.loop ? <Anchor component={Link} to={to.agent(f.loop)} size="sm" ff="monospace">{f.loop}</Anchor> : <Text span size="xs" c="dimmed">the index</Text>}
                </Table.Td>
              ) : null}
              <Table.Td>{f.path ? <Mono dim>{f.path}</Mono> : <Text span size="xs" c="dimmed">—</Text>}</Table.Td>
              <Table.Td><Text size="sm" className={u.anywhere}>{f.message}</Text></Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/** What the learning engine is, said once wherever its numbers appear. */
export function ShadowNote() {
  return (
    <Banner tone="info" title="Shadow — it advises nothing and steers nothing (ADR 0010)">
      These numbers say what became of each loop's output and what a plan would do with the next slots. Every loop still follows its own rule; nothing here changes what a loop files.
    </Banner>
  );
}

const COUNT_ORDER: (keyof LearnCounts)[] = [
  'landed',
  'rejected',
  'bulk',
  'stale',
  'working',
  'young',
  'unread',
];
const COUNT_COLOR: Partial<Record<keyof LearnCounts, string>> = {
  landed: 'teal',
  rejected: 'red',
  stale: 'yellow',
};

/** An output tally as labelled pills (the zero ones are left out, except landed). */
export function CountPills({ counts }: { counts: LearnCounts }) {
  return (
    <Group gap={4} wrap="wrap">
      {COUNT_ORDER.filter((k) => k === 'landed' || (counts[k] ?? 0) > 0).map((k) => (
        <Badge key={k} size="sm" variant="light" color={COUNT_COLOR[k] ?? 'gray'} tt="none">{k} {counts[k] ?? 0}</Badge>
      ))}
    </Group>
  );
}

/** The plan for the next slots: each arm's share, the slots it would get, and what was filed lately. */
export function PlanTable({ plan }: { plan: LearnPlan }) {
  if (!plan.arms.length) return <Empty>{plan.note || 'No arm to choose between.'}</Empty>;
  const more = (plan.arm_count ?? plan.arms.length) - plan.arms.length;
  return (
    <Stack gap={4}>
      <Table.ScrollContainer minWidth={640}>
        <Table verticalSpacing={4} fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>arm</Table.Th>
              <Table.Th ta="right">share</Table.Th>
              <Table.Th ta="right">slots of {plan.slots}</Table.Th>
              <Table.Th>estimate [low–high]</Table.Th>
              <Table.Th ta="right">filed lately</Table.Th>
              <Table.Th ta="right">actual share</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {plan.arms.map((a) => (
              <Table.Tr key={a.arm}>
                <Table.Td><Mono>{a.arm}</Mono></Table.Td>
                <Table.Td ta="right">{share(a.share)}</Table.Td>
                <Table.Td ta="right">{a.slots.toFixed(2)}</Table.Td>
                <Table.Td className={u.nowrap}>{estimateText(a)}</Table.Td>
                <Table.Td ta="right">{a.filed_recently}</Table.Td>
                <Table.Td ta="right">{share(a.actual_share)}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Text size="xs" c="dimmed">{plan.note}{more > 0 ? ` · ${more} more arm(s) not shown` : ''}{plan.seed ? <> · seed <Mono dim>{plan.seed}</Mono></> : null}</Text>
    </Stack>
  );
}

/** The replay test: does knowing the arm predict an output's fate better than the loop's average (Brier skill)? */
export function ReplayLine({ replay }: { replay: LearnReplay }) {
  const tone = replay.skill != null && replay.skill > 0 ? 'good' : replay.enough ? 'warn' : 'info';
  return (
    <Group gap="sm" wrap="wrap">
      <Status tone={tone} title="Brier skill: 1 − (arm estimate's Brier score ÷ the loop average's); above zero, the arm helps">
        skill {replay.skill == null ? 'n/a' : replay.skill.toFixed(2)}
      </Status>
      <Text size="sm">{replay.verdict}</Text>
      <Text size="xs" c="dimmed">
        {replay.scored} scored · {replay.arms} arm(s) · Brier arm {replay.brier_arm ?? '—'} vs loop {replay.brier_loop ?? '—'}
      </Text>
    </Group>
  );
}

/** One graph walk from a node — what depends on it (impact) or what it depends on (lineage) — grouped by kind. */
export function WalkList({ node, mode, depth }: { node: string; mode: 'impact' | 'lineage'; depth: number }) {
  const q = useGraph(mode, { node, depth, limit: 200 });
  const title = mode === 'impact' ? 'Impact — what depends on it' : 'Lineage — what it depends on';
  return (
    <Paper p="sm" data-testid={`graph-${mode}`}>
      <Text fw={600} size="sm" mb={6}>{title}</Text>
      <Load q={q}>
        {(w) => (
          <Stack gap="xs">
            <Text size="xs" c="dimmed">{w.count} node(s) within depth {w.depth}{w.truncated ? ' · the list is cut short' : ''}</Text>
            {w.nodes.length ? groupByKind(w.nodes).map((g) => (
              <Stack key={g.kind} gap={2}>
                <Group gap={6}><Badge size="sm" variant="default" tt="none">{g.kind}</Badge><Text size="xs" c="dimmed">{g.nodes.length}</Text></Group>
                {g.nodes.map((n) => (
                  <Group key={n.id} gap={6} wrap="wrap" pl="xs">
                    <Anchor component={Link} to={to.graph(n.id)} size="sm" ff="monospace" className={u.anywhere}>{n.id}</Anchor>
                    {n.label && n.label !== n.id.split(':').slice(1).join(':') ? <Text span size="xs" c="dimmed">{n.label}</Text> : null}
                    <Tooltip label={`reached from ${n.via.from}`}><Text span size="xs" c="dimmed">{viaText(n)}</Text></Tooltip>
                  </Group>
                ))}
              </Stack>
            )) : <Empty>{mode === 'impact' ? 'Nothing depends on it.' : 'It depends on nothing the graph knows.'}</Empty>}
          </Stack>
        )}
      </Load>
    </Paper>
  );
}
