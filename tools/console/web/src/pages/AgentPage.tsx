// One loop's record (/agents/:id, GET /api/orchestration/{id}): its schedule
// and every copy of its cron, its switches and what each records, its budget,
// its agents with their KPIs and reads, every setting it has with the file and
// key it lives at, what the learning engine says of its output, and its lineage
// in the fleet graph. Read-only. Overview, Agents and Settings work on the
// public snapshot too; Learning and Lineage read the local lake and checkout,
// so they need a console.
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { Anchor, Badge, Group, Paper, Stack, Table, Tabs, Text, TextInput, Tooltip } from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { IconSearch } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { ApiError } from '../api/errors';
import { useLearn, useOrchestration, useOrchestrationLoop } from '../api/hooks';
import type { LoopAgent, LoopRecord, LoopSetting } from '../api/orchestrationTypes';
import { Banner, Empty, External, Load, LocalOnly, Mono, PageHeader, Section, Status } from '../components/ui';
import { gh, to } from '../lib/links';
import u from '../styles/utils.module.css';
import {
  canonicalId, cap, configSection, cronCopies, filterSettings, formatValue, gateLabel, loopFlags, modelList, settingsTally, twoStateKeys,
} from './agentsView';
import { adviceText, adviceTone, backlogText, estimateText } from './learnView';
import { CountPills, FindingTable, PlanTable, ReplayLine, ShadowNote, WalkList } from './OrchestrationParts';

const TABS = ['overview', 'agents', 'settings', 'learning', 'lineage'] as const;
type Tab = (typeof TABS)[number];
const COST_LABEL = 'API-equivalent (estimate)';

function Schedule({ l }: { l: LoopRecord }) {
  const copies = cronCopies(l);
  if (!copies.length) {
    return <Empty>No cron: this loop runs {l.kind === 'local' ? 'on this machine, when its job or LaunchAgent starts it' : `on ${l.kind}`}.</Empty>;
  }
  const differs = copies.some((c) => c.mismatch);
  return (
    <Stack gap="xs">
      <Group gap="sm" wrap="wrap">
        <Text size="sm">{l.schedule.human ?? 'no contract in fleet.yml `schedule:`'}</Text>
        {differs ? <Status tone="warn">the copies disagree</Status> : <Status tone="good">every copy agrees</Status>}
      </Group>
      <Table.ScrollContainer minWidth={520}>
        <Table verticalSpacing={4} fz="sm">
          <Table.Thead><Table.Tr><Table.Th>where</Table.Th><Table.Th>cron</Table.Th><Table.Th>against the contract</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {copies.map((c, i) => (
              <Table.Tr key={`${c.where}:${c.cron}:${i}`} data-mismatch={c.mismatch || undefined}>
                <Table.Td><Mono>{c.where}</Mono></Table.Td>
                <Table.Td><Mono>{c.cron}</Mono></Table.Td>
                <Table.Td>{i === 0 && l.schedule.contract ? <Text size="xs" c="dimmed">the contract</Text> : c.mismatch ? <Status tone="warn">differs</Status> : <Status tone="good">matches</Status>}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Stack>
  );
}

function Switches({ l }: { l: LoopRecord }) {
  if (!l.switches.length) return <Empty>This loop has no switch in _data/fleet.yml `switches.loops`.</Empty>;
  const flagged = twoStateKeys(l);
  return (
    <Table.ScrollContainer minWidth={1100}>
      <Table verticalSpacing={6} fz="sm">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>switch</Table.Th><Table.Th>gate</Table.Th><Table.Th>semantics</Table.Th><Table.Th>default</Table.Th>
            <Table.Th>recorded</Table.Th><Table.Th>verified</Table.Th><Table.Th>variables: projects</Table.Th><Table.Th>to flip it</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {l.switches.map((s) => (
            <Table.Tr key={s.key} data-switch={s.key}>
              <Table.Td><Mono>{s.key}</Mono>{s.group ? <Text size="xs" c="dimmed">{s.group}</Text> : null}</Table.Td>
              <Table.Td className={u.nowrap}><Mono>{gateLabel(s.gate, s.name)}</Mono><Text size="xs" c="dimmed">{s.gate}</Text></Table.Td>
              <Table.Td><Text size="xs">{s.semantics === 'opt_in' ? 'opt-in (on only when true)' : s.semantics === 'opt_out' ? 'opt-out (off only when false)' : '—'}</Text></Table.Td>
              <Table.Td>{s.default ?? '—'}</Table.Td>
              <Table.Td>{s.state}</Table.Td>
              <Table.Td>{s.verified ? <Status tone="good">yes</Status> : <Text span size="xs" c="dimmed">no</Text>}</Table.Td>
              <Table.Td>
                {s.variable_value != null
                  ? (flagged.has(s.key)
                    ? <Status tone="warn" title="the switch map and variables: disagree on whether it is on">{s.variable_value}</Status>
                    : <Mono>{s.variable_value}</Mono>)
                  : <Text span size="xs" c="dimmed">—</Text>}
              </Table.Td>
              <Table.Td maw={420}>{s.flip ? <Mono dim>{s.flip}</Mono> : '—'}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

function Budget({ l }: { l: LoopRecord }) {
  const sites = Object.entries(l.budget.call_sites);
  return (
    <Stack gap="xs">
      <Text size="sm">
        Per-run maximum: <b>{cap(l.budget.per_run_usd)}</b> <Text span size="xs" c="dimmed">({COST_LABEL})</Text>
        {l.models.length ? <> · models: {l.models.map((m) => <Mono key={m}>{m} </Mono>)}</> : null}
      </Text>
      {sites.length ? (
        <Table.ScrollContainer minWidth={420}>
          <Table verticalSpacing={4} fz="sm">
            <Table.Thead><Table.Tr><Table.Th>call site (fleet.yml budget.call_sites)</Table.Th><Table.Th ta="right">cap per run</Table.Th></Table.Tr></Table.Thead>
            <Table.Tbody>
              {sites.map(([site, usd]) => <Table.Tr key={site}><Table.Td><Mono>{site}</Mono></Table.Td><Table.Td ta="right">{cap(usd)}</Table.Td></Table.Tr>)}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      ) : <Text size="xs" c="dimmed">No call site of its own in `budget.call_sites`{l.budget.per_run_usd != null ? '; the maximum comes from its agents' : ''}.</Text>}
    </Stack>
  );
}

function Overview({ l }: { l: LoopRecord }) {
  return (
    <>
      <Section mt={0} title="Schedule" description="The contract (fleet.yml `schedule:`), each cron the workflow runs, and each cron a switch restates. A copy that differs is a finding.">
        <Schedule l={l} />
      </Section>
      <Section title="Switches" description="What the switches map records for each, and the value fleet.yml `variables:` projects onto the repository. The flip is how it is changed — by a pull request, never from here.">
        <Switches l={l} />
      </Section>
      <Section title="Budget"><Budget l={l} /></Section>
      <Section title="Findings"><FindingTable findings={l.findings} showLoop={false} empty="No findings for this loop." /></Section>
      {l.blocks.length ? <Text size="xs" c="dimmed" mt="md">fleet.yml blocks: {l.blocks.map((b) => <Mono key={b}>{b} </Mono>)}</Text> : null}
    </>
  );
}

function AgentTable({ agents }: { agents: LoopAgent[] }) {
  return (
    <Table.ScrollContainer minWidth={1200}>
      <Table verticalSpacing={6} fz="sm">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>agent</Table.Th><Table.Th>kind</Table.Th><Table.Th>model(s)</Table.Th><Table.Th ta="right">$/run</Table.Th>
            <Table.Th>trigger</Table.Th><Table.Th>switch</Table.Th><Table.Th>run record</Table.Th><Table.Th>local entry</Table.Th><Table.Th>gaps</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {agents.map((a) => (
            <Table.Tr key={a.id} data-agent={a.id}>
              <Table.Td><Mono>{a.id}</Mono>{a.where ? <Text size="xs" c="dimmed" className={u.anywhere}>{a.where}</Text> : null}</Table.Td>
              <Table.Td><Text size="xs">{a.kind}</Text>{a.category !== a.kind ? <Text size="xs" c="dimmed">{a.category}</Text> : null}</Table.Td>
              <Table.Td>{modelList(a.model).length ? modelList(a.model).map((m) => <Mono key={m}>{m} </Mono>) : <Text span size="xs" c="dimmed">—</Text>}</Table.Td>
              <Table.Td ta="right" className={u.nowrap}><Tooltip label={COST_LABEL}><span>{cap(a.per_run_usd)}</span></Tooltip></Table.Td>
              <Table.Td><Text size="xs">{a.trigger ?? '—'}</Text></Table.Td>
              <Table.Td>{a.switch ? <Mono>{a.switch}</Mono> : <Text span size="xs" c="dimmed">—</Text>}</Table.Td>
              <Table.Td><Text size="xs">{a.run_record ?? '—'}</Text></Table.Td>
              <Table.Td maw={260}>{a.local_entry ? <Mono dim>{a.local_entry}</Mono> : <Text span size="xs" c="dimmed">—</Text>}</Table.Td>
              <Table.Td>
                {a.gaps.length
                  ? <Group gap={4}>{a.gaps.map((g) => <Badge key={g} size="xs" variant="light" color="yellow" tt="none">{g}</Badge>)}</Group>
                  : <Status tone="good">none</Status>}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

function AgentsTab({ l }: { l: LoopRecord }) {
  if (!l.agents.length) return <Empty>This loop runs no agent: no model is called on its behalf.</Empty>;
  return (
    <>
      <Section mt={0} title="Agents" description={`From _data/agents.yml (constitution § 29). A gap is a contract rule the agent does not meet yet. Caps are ${COST_LABEL}.`}>
        <AgentTable agents={l.agents} />
      </Section>
      <Section title="KPIs and reads" description="The targets each agent is measured against (fleet.yml `harness.efficacy`) and the data sources it reads.">
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
          {l.agents.map((a) => (
            <Paper key={a.id} p="sm">
              <Text fw={600} size="sm"><Mono>{a.id}</Mono></Text>
              <Table verticalSpacing={2} fz="xs" mt={4}>
                <Table.Thead><Table.Tr><Table.Th>KPI</Table.Th><Table.Th ta="right">target</Table.Th></Table.Tr></Table.Thead>
                <Table.Tbody>
                  {Object.entries(a.kpis).map(([k, v]) => <Table.Tr key={k}><Table.Td><Mono>{k}</Mono></Table.Td><Table.Td ta="right">{v ?? '—'}</Table.Td></Table.Tr>)}
                </Table.Tbody>
              </Table>
              <Group gap={4} mt="xs" wrap="wrap">
                <Text size="xs" c="dimmed">reads</Text>
                {a.reads.length ? a.reads.map((r) => <Badge key={r} size="xs" variant="default" tt="none">{r}</Badge>) : <Text size="xs" c="dimmed">nothing declared</Text>}
              </Group>
            </Paper>
          ))}
        </SimpleGrid>
      </Section>
    </>
  );
}

function SettingValue({ s }: { s: LoopSetting }) {
  const text = formatValue(s.value);
  if (typeof s.value === 'boolean') return <Status tone={s.value ? 'good' : 'info'}>{text}</Status>;
  return <Mono>{text}</Mono>;
}

function SettingsTab({ settings }: { settings: LoopSetting[] }) {
  const [q, setQ] = useState('');
  const rows = filterSettings(settings, q);
  const tally = settingsTally(settings);
  return (
    <Stack gap="sm">
      <Group gap="sm" wrap="wrap" align="center">
        <TextInput size="xs" className={u.flexFillWide} placeholder="path, value or source" aria-label="Filter settings"
          leftSection={<IconSearch size={14} />} value={q} onChange={(e) => setQ(e.currentTarget.value)} />
        <Text size="sm" c="dimmed">{tally.total} settings · {tally.editable} editable in the console today{q ? ` · ${rows.length} shown` : ''}</Text>
      </Group>
      <Table.ScrollContainer minWidth={760}>
        <Table verticalSpacing={4} fz="sm" data-testid="agent-settings-table">
          <Table.Thead><Table.Tr><Table.Th>setting</Table.Th><Table.Th>value</Table.Th><Table.Th>source</Table.Th><Table.Th>where to change it</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {rows.length ? rows.map((s) => (
              <Table.Tr key={s.path} data-editable={s.editable || undefined}>
                <Table.Td><Mono>{s.path}</Mono></Table.Td>
                <Table.Td maw={420}><SettingValue s={s} /></Table.Td>
                <Table.Td><Badge size="xs" variant="default" tt="none">{s.source}</Badge></Table.Td>
                <Table.Td className={u.nowrap}>
                  {s.editable
                    ? <Anchor component={Link} to={to.config(configSection(s.path))} size="sm">Config page{s.kind ? ` (${s.kind})` : ''}</Anchor>
                    : <Text span size="xs" c="dimmed">file only</Text>}
                </Table.Td>
              </Table.Tr>
            )) : <Table.Tr><Table.Td colSpan={4}><Empty>No setting matches.</Empty></Table.Td></Table.Tr>}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Text size="xs" c="dimmed">Every value is read from _data/fleet.yml (and _data/agents.yml for the agents). A file-only setting changes by a pull request.</Text>
    </Stack>
  );
}

function LearnKey({ k }: { k: string }) {
  const q = useLearn({ loop: k, slots: 5 });
  return (
    <Paper p="sm" data-learning-key={k}>
      <Group justify="space-between" wrap="wrap" mb={6}>
        <Text fw={600} size="sm"><Mono>{k}</Mono></Text>
        <Anchor component={Link} to={to.learning(k)} size="xs">open on the Learning page</Anchor>
      </Group>
      <Load q={q}>
        {(doc) => {
          if (!doc.available) return <Banner tone="warn" title="The lake cannot answer">{doc.reason ?? 'No reason was given.'}</Banner>;
          const row = doc.loops.find((x) => x.loop === k);
          if (!row) return <Empty>The learning engine has no loop called {k}.</Empty>;
          return (
            <Stack gap="xs">
              <CountPills counts={row.counts} />
              <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="xs">
                <Text size="sm">Landing estimate: <b>{estimateText(row.estimate)}</b> <Text span size="xs" c="dimmed">({row.resolved} resolved of {row.outputs}{row.landed_pct != null ? `, ${row.landed_pct}% landed` : ''})</Text></Text>
                <Text size="sm">Median days to land: {row.median_days_to_land ?? '—'}</Text>
                <Group gap={6} wrap="wrap"><Text size="sm">Backlog: {backlogText(row.pressure)}</Text><Status tone={adviceTone(row.pressure.advice)} title={adviceText(row.pressure.advice)}>{row.pressure.advice}</Status></Group>
                <Group gap={6} wrap="wrap"><Text size="sm">Enough evidence:</Text>{row.enough ? <Status tone="good">yes</Status> : <Status tone="info">not yet</Status>}</Group>
              </SimpleGrid>
              {row.plan ? <><Text size="sm" fw={600}>Plan for the next {row.plan.slots} slots</Text><PlanTable plan={row.plan} /></> : null}
              {row.replay ? <><Text size="sm" fw={600}>Replay</Text><ReplayLine replay={row.replay} /></> : null}
            </Stack>
          );
        }}
      </Load>
    </Paper>
  );
}

function LearningTab({ l }: { l: LoopRecord }) {
  if (!l.learning.keys.length) return <Empty>This loop files nothing the learning engine attributes (it has no key in fleet.yml `learning.loops`).</Empty>;
  if (!hasConsole()) return <LocalOnly what="Outcome learning reads the data lake on the operator's machine" />;
  return (
    <Stack gap="sm">
      <ShadowNote />
      {l.learning.keys.map((k) => <LearnKey key={k} k={k} />)}
    </Stack>
  );
}

function LineageTab({ l }: { l: LoopRecord }) {
  if (!l.graph_node) return <Empty>This loop has no node in the fleet graph: a local loop has no workflow for the graph to start from.</Empty>;
  if (!hasConsole()) return <LocalOnly what="The fleet graph is read from the checkout on the operator's machine" />;
  return (
    <Stack gap="sm">
      <Text size="sm">From <Anchor component={Link} to={to.graph(l.graph_node)} ff="monospace" size="sm">{l.graph_node}</Anchor>, three hops each way.</Text>
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
        <WalkList node={l.graph_node} mode="impact" depth={3} />
        <WalkList node={l.graph_node} mode="lineage" depth={3} />
      </SimpleGrid>
    </Stack>
  );
}

const isTab = (v: string | null): v is Tab => (TABS as readonly string[]).includes(v ?? '');

function Body({ l }: { l: LoopRecord & { settings: LoopSetting[] } }) {
  const [sp, setSp] = useSearchParams();
  const raw = sp.get('tab');
  const tab: Tab = isTab(raw) ? raw : 'overview';
  const flags = loopFlags(l);
  const where = l.workflow ?? l.entry;
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Agents', to: to.agents() }, { label: l.id }]}
        title={l.title}
        badges={
          <>
            <Badge variant="default" tt="none">{l.kind}</Badge>
            {l.ai ? <Badge variant="light" color="grape">AI</Badge> : <Badge variant="default" tt="none">no model</Badge>}
            {flags.cronDrift.length || flags.twoStates.length ? <Status tone="warn">copies disagree</Status> : null}
          </>
        }
        description={<><Mono>{l.id}</Mono>{where ? <> · <Mono>{where}</Mono></> : null}</>}
        actions={
          <>
            {l.console ? <Anchor component={Link} to={to.loop(l.console.id)} size="sm">Loops page</Anchor> : null}
            {l.doc ? <External href={gh.hubFile(l.doc)} size="sm">{l.doc}</External> : null}
          </>
        }
      />
      <Tabs value={tab} onChange={(v) => setSp(v && v !== 'overview' ? { tab: v } : {}, { replace: true })} keepMounted={false}>
        <Tabs.List mb="md">
          <Tabs.Tab value="overview" data-testid="agent-tab-overview">Overview</Tabs.Tab>
          <Tabs.Tab value="agents" data-testid="agent-tab-agents">Agents <Badge size="xs" variant="light" ml={4}>{l.agents.length}</Badge></Tabs.Tab>
          <Tabs.Tab value="settings" data-testid="agent-tab-settings">Settings <Badge size="xs" variant="light" ml={4}>{l.settings.length}</Badge></Tabs.Tab>
          <Tabs.Tab value="learning" data-testid="agent-tab-learning">Learning</Tabs.Tab>
          <Tabs.Tab value="lineage" data-testid="agent-tab-lineage">Lineage</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="overview"><Overview l={l} /></Tabs.Panel>
        <Tabs.Panel value="agents"><AgentsTab l={l} /></Tabs.Panel>
        <Tabs.Panel value="settings"><SettingsTab settings={l.settings} /></Tabs.Panel>
        <Tabs.Panel value="learning"><LearningTab l={l} /></Tabs.Panel>
        <Tabs.Panel value="lineage"><LineageTab l={l} /></Tabs.Panel>
      </Tabs>
    </>
  );
}

export function AgentPage() {
  const { id = '' } = useParams();
  const [sp] = useSearchParams();
  const navigate = useNavigate();
  const q = useOrchestrationLoop(id);
  // The published snapshot has a file per canonical id only, so an id it does not know is looked up in the index.
  const missing = q.error instanceof ApiError && q.error.status === 404;
  const index = useOrchestration(missing);
  const canonical = q.data?.loop.id ?? (index.data ? canonicalId(index.data.loops, id) : null);
  // A Loops-page id (repo_scout) resolves to the loop; its address becomes the canonical one.
  useEffect(() => {
    if (canonical && canonical !== id) navigate(to.agent(canonical, sp.get('tab') ?? undefined), { replace: true });
  }, [canonical, id, navigate, sp]);
  return (
    <div data-testid="agent-page">
      {q.data ? null : <PageHeader crumbs={[{ label: 'Agents', to: to.agents() }, { label: id }]} title={id || 'Loop'} />}
      <Load q={q}>{(d) => <Body l={d.loop} />}</Load>
    </div>
  );
}
