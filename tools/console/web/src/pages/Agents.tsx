// The Agents page: every loop the hub runs — scheduled and event workflows and
// the local jobs — one record each, from the loop index (/api/orchestration,
// docs/ORCHESTRATION.md). Its schedule and where the copies of its cron
// disagree, its kill switches, its agents and models, its dollar cap, its
// learning keys and its findings, in one row; a row opens the loop's record
// (AgentPage). Read-only, and in the public snapshot too. The rules it applies
// live in agentsView.ts.
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Anchor, Badge, Button, Group, Select, Stack, Switch, Table, Text, TextInput, Tooltip } from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { IconSearch } from '@tabler/icons-react';
import { useOrchestration } from '../api/hooks';
import type { LoopRecord, OrchestrationIndex } from '../api/orchestrationTypes';
import { Banner, Empty, Load, Mono, PageHeader, Section, StatTile, Status } from '../components/ui';
import { to } from '../lib/links';
import u from '../styles/utils.module.css';
import {
  KINDS, NO_FILTER, allFindings, cap, filterLoops, loopFlags, loopModels, mainCron, severityCounts, splitFindings, twoStateKeys,
  type LoopFilter,
} from './agentsView';
import { FindingTable, SeverityCounts } from './OrchestrationParts';

const COST_LABEL = 'API-equivalent (estimate)';

function ScheduleCell({ l }: { l: LoopRecord }) {
  const cron = mainCron(l);
  const drift = loopFlags(l).cronDrift;
  return (
    <Stack gap={2}>
      <Text size="sm">{l.schedule.human ?? (cron ? 'on a cron' : '—')}</Text>
      {cron ? <Mono dim>{cron}</Mono> : <Text size="xs" c="dimmed">{l.kind === 'scheduled' ? 'no cron declared' : `runs on ${l.kind}`}</Text>}
      {drift.length ? <Status tone="warn" title={drift.map((f) => f.message).join(' · ')}>cron drift</Status> : null}
    </Stack>
  );
}

function SwitchBadges({ l }: { l: LoopRecord }) {
  if (!l.switches.length) return <Text size="xs" c="dimmed">no switch</Text>;
  const flagged = twoStateKeys(l);
  // A two-states finding that names no switch the loop lists still marks the loop's switches.
  const all = loopFlags(l).twoStates.length > 0 && flagged.size === 0;
  return (
    <Group gap={4} wrap="wrap" maw={300}>
      {l.switches.map((s) => {
        const warn = all || flagged.has(s.key);
        const title = [
          `${s.key} — ${s.gate === 'none' ? 'no switch yet' : s.name ?? s.gate}`,
          `default ${s.default ?? '?'}, recorded ${s.state}${s.verified ? ' (verified)' : ''}`,
          s.variable_value != null ? `variables: projects ${JSON.stringify(s.variable_value)}` : null,
          warn ? 'two records of this switch disagree' : null,
        ].filter(Boolean).join(' · ');
        return (
          <Tooltip key={s.key} label={title} multiline maw={360}>
            <Badge size="sm" variant={warn ? 'light' : 'default'} color={warn ? 'yellow' : undefined} tt="none" data-switch={s.key}
              h="auto" py={2} styles={{ label: { whiteSpace: 'normal', overflow: 'visible' } }}>
              {warn ? '⚠ ' : ''}{s.key.replace(/^hub\//, '')} · {s.default ?? '?'} · {s.state}
            </Badge>
          </Tooltip>
        );
      })}
    </Group>
  );
}

function LoopRow({ l }: { l: LoopRecord }) {
  const models = loopModels(l);
  return (
    <Table.Tr data-testid={`agents-row-${l.id}`} data-kind={l.kind}>
      <Table.Td miw={220}>
        <Anchor component={Link} to={to.agent(l.id)} size="sm" fw={600}>{l.title}</Anchor>
        <Group gap={6} mt={2}><Mono dim>{l.id}</Mono>{l.ai ? <Badge size="xs" variant="light" color="grape">AI</Badge> : null}</Group>
      </Table.Td>
      <Table.Td><Text size="xs" style={{ whiteSpace: 'nowrap' }}>{l.kind}</Text></Table.Td>
      <Table.Td miw={150}><ScheduleCell l={l} /></Table.Td>
      <Table.Td miw={220}><SwitchBadges l={l} /></Table.Td>
      <Table.Td miw={150}>
        {l.agents.length ? (
          <Stack gap={2}>
            <Text size="sm">{l.agents.length} agent{l.agents.length === 1 ? '' : 's'}</Text>
            {models.length ? <Text size="xs" c="dimmed" className={u.anywhere}>{models.join(', ')}</Text> : null}
          </Stack>
        ) : <Text size="xs" c="dimmed">none</Text>}
      </Table.Td>
      <Table.Td ta="right" className={u.nowrap}>
        {l.budget.per_run_usd != null ? <Tooltip label={`the largest per-run cap of its call sites and agents — ${COST_LABEL}`}><Text span size="sm">{cap(l.budget.per_run_usd)}</Text></Tooltip> : <Text span size="xs" c="dimmed">—</Text>}
      </Table.Td>
      <Table.Td>{l.learning.keys.length ? <Group gap={4}>{l.learning.keys.map((k) => <Mono key={k}>{k}</Mono>)}</Group> : <Text size="xs" c="dimmed">—</Text>}</Table.Td>
      <Table.Td><SeverityCounts counts={severityCounts(l.findings)} /></Table.Td>
    </Table.Tr>
  );
}

function LoopTable({ loops }: { loops: LoopRecord[] }) {
  return (
    <Table.ScrollContainer minWidth={1180}>
      <Table verticalSpacing={6} data-testid="agents-table">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>loop</Table.Th>
            <Table.Th>kind</Table.Th>
            <Table.Th>schedule</Table.Th>
            <Table.Th>switches</Table.Th>
            <Table.Th>agents</Table.Th>
            <Table.Th ta="right"><Tooltip label={`the most one run may spend — ${COST_LABEL}`}><span>$/run cap*</span></Tooltip></Table.Th>
            <Table.Th>learning</Table.Th>
            <Table.Th>findings</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {loops.length ? loops.map((l) => <LoopRow key={l.id} l={l} />) : (
            <Table.Tr><Table.Td colSpan={8}><Empty>No loop matches these filters.</Empty></Table.Td></Table.Tr>
          )}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

function Findings({ d }: { d: OrchestrationIndex }) {
  const [showInfo, setShowInfo] = useState(false);
  const { loud, info } = splitFindings(allFindings(d));
  return (
    <Section
      title="Findings"
      description="Where the index found a reference that does not resolve (error) or two copies of one value that disagree (warning). Notes are agent-contract gaps and blocks that hold a loop off."
      actions={info.length ? (
        <Button size="compact-xs" variant="default" onClick={() => setShowInfo((v) => !v)} aria-expanded={showInfo}>
          {showInfo ? 'Hide' : 'Show'} {info.length} note{info.length === 1 ? '' : 's'}
        </Button>
      ) : null}
    >
      <div data-testid="agents-findings">
        <FindingTable findings={loud} empty="No errors or warnings: every reference resolves and every copy agrees." />
        {showInfo ? <Stack mt="sm" gap={4}><Text size="sm" fw={600}>Notes</Text><FindingTable findings={info} /></Stack> : null}
      </div>
    </Section>
  );
}

function FleetAgents({ d }: { d: OrchestrationIndex }) {
  const [open, setOpen] = useState(false);
  const fa = d.fleet_agents;
  if (!fa) return null;
  return (
    <Section
      title="Fleet agents"
      description={`Agents in the other repositories of the fleet (_data/agents.yml): ${fa.agents} in ${fa.repos} repositories. They are not hub loops, so they have no record here.`}
      actions={<Button size="compact-xs" variant="default" onClick={() => setOpen((v) => !v)} aria-expanded={open}>{open ? 'Hide' : 'Show'} {fa.by_repo.length} repositories</Button>}
    >
      {open ? (
        <Table.ScrollContainer minWidth={560}>
          <Table verticalSpacing={4} fz="sm" data-testid="agents-fleet">
            <Table.Thead>
              <Table.Tr><Table.Th>repository</Table.Th><Table.Th ta="right">agents</Table.Th><Table.Th ta="right">with gaps</Table.Th><Table.Th>models</Table.Th></Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {fa.by_repo.map((r) => (
                <Table.Tr key={r.repo}>
                  <Table.Td><Mono>{r.repo}</Mono></Table.Td>
                  <Table.Td ta="right">{r.agents}</Table.Td>
                  <Table.Td ta="right">{r.with_gaps ? <Status tone="info">{r.with_gaps}</Status> : 0}</Table.Td>
                  <Table.Td><Text size="xs" c="dimmed">{r.models.join(', ') || '—'}</Text></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      ) : null}
    </Section>
  );
}

/** The filters live in the address, so a filtered view is a link. */
function useFilter(): [LoopFilter, (f: Partial<LoopFilter>) => void] {
  const [sp, setSp] = useSearchParams();
  const f: LoopFilter = {
    kind: sp.get('kind') || NO_FILTER.kind,
    aiOnly: sp.get('ai') === '1',
    withFindings: sp.get('findings') === '1',
    q: sp.get('q') ?? '',
  };
  const set = (next: Partial<LoopFilter>) => {
    const m = { ...f, ...next };
    const qs = new URLSearchParams();
    if (m.kind !== 'all') qs.set('kind', m.kind);
    if (m.aiOnly) qs.set('ai', '1');
    if (m.withFindings) qs.set('findings', '1');
    if (m.q) qs.set('q', m.q);
    setSp(qs, { replace: true });
  };
  return [f, set];
}

function Body({ d }: { d: OrchestrationIndex }) {
  const [f, setF] = useFilter();
  const rows = filterLoops(d.loops, f);
  const t = d.totals;
  const byKind = t?.by_kind ?? {};
  const kinds = [...KINDS, ...Object.keys(byKind).filter((k) => !(KINDS as readonly string[]).includes(k))];
  const findings = t?.findings ?? severityCounts(allFindings(d));
  return (
    <>
      {t ? (
        <SimpleGrid cols={{ base: 2, sm: 4, lg: 7 }} spacing="sm">
          <StatTile label="Loops" value={t.loops} sub={kinds.filter((k) => byKind[k]).map((k) => `${byKind[k]} ${k}`).join(' · ')} />
          <StatTile label="AI loops" value={t.ai} sub="run a model" />
          <StatTile label="Agents" value={t.agents} sub="hub agents, in the loops" />
          <StatTile label="Switches" value={t.switches} sub="kill switches" />
          <StatTile label="Errors" value={findings.error} tone={findings.error ? 'crit' : undefined} sub="a reference that does not resolve" />
          <StatTile label="Warnings" value={findings.warn} sub="two copies disagree" />
          <StatTile label="Notes" value={findings.info} sub="contract gaps, held blocks" />
        </SimpleGrid>
      ) : null}
      <Section title="Loops" description={`Read from ${(d.sources ?? []).join('; ') || 'the loop index'}. A row opens the loop's record: every setting, where it lives, and which the Config page can edit.`}>
        <Group gap="sm" mb="sm" wrap="wrap" align="flex-end">
          <Select
            label="Kind" size="xs" w={170} allowDeselect={false} data-testid="agents-filter-kind"
            data={[{ value: 'all', label: `all (${d.loops.length})` }, ...kinds.map((k) => ({ value: k, label: `${k} (${byKind[k] ?? d.loops.filter((l) => l.kind === k).length})` }))]}
            value={f.kind} onChange={(v) => setF({ kind: v ?? 'all' })}
          />
          <Switch label="AI only" size="sm" checked={f.aiOnly} onChange={(e) => setF({ aiOnly: e.currentTarget.checked })} wrapperProps={{ 'data-testid': 'agents-filter-ai' }} />
          <Switch label="With findings" size="sm" checked={f.withFindings} onChange={(e) => setF({ withFindings: e.currentTarget.checked })} wrapperProps={{ 'data-testid': 'agents-filter-findings' }} />
          <TextInput
            size="xs" className={u.flexFillWide} placeholder="id, title, model or switch" aria-label="Search the loops" data-testid="agents-search"
            leftSection={<IconSearch size={14} />} value={f.q} onChange={(e) => setF({ q: e.currentTarget.value })}
          />
        </Group>
        <Text size="xs" c="dimmed" mb={4}>{rows.length} of {d.loops.length} loops · * a cap is the most one run may spend, {COST_LABEL}</Text>
        <LoopTable loops={rows} />
      </Section>
      <Findings d={d} />
      <FleetAgents d={d} />
    </>
  );
}

export function Agents() {
  const q = useOrchestration();
  return (
    <div data-testid="agents-page">
      <PageHeader
        title="Agents"
        description="Every loop the hub runs — scheduled and event workflows and the local jobs — one record each: its schedule, kill switches, agents, models, dollar caps, learning keys and findings. Read-only; a row opens the loop's every setting."
      />
      <Load q={q}>
        {(d) => (d.available ? <Body d={d} /> : (
          <Banner tone="crit" title="The loop index did not load">
            <Text size="sm">{d.error ?? 'No reason was given.'}</Text>
          </Banner>
        ))}
      </Load>
    </div>
  );
}
