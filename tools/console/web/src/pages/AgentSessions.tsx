// Agent sessions, live: every session agents-observe recorded in the window, from the token-protected
// GET /api/agents/observe/sessions (agents_observe.py, which redacts all text it returns). A map groups
// them, a table lists the same rows, and each tile's card says what the session is, where it runs, how
// far it is and what it spent. Read-only: nothing here starts, resumes or stops an agent (#1412).
import { Group, Paper, SegmentedControl, Select, Stack, Text, TextInput } from '@mantine/core';
import { useSearchParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useObserveSessions } from '../api/hooks';
import type { ObserveSession, ObserveSessions } from '../api/observeTypes';
import { DataTable } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import {
  Banner,
  Empty,
  LocalOnly,
  Load,
  Mono,
  PageHeader,
  Section,
  StatTile,
} from '../components/ui';
import { dash, fmt, seconds, usd, when } from '../lib/format';
import { to } from '../lib/links';
import { SessionTile, StatePill } from './SessionParts';
import {
  COST_NOTE,
  costOf,
  GROUPS,
  groupSessions,
  matches,
  modelsOf,
  stateLabel,
  STATES,
  WINDOWS,
  type GroupBy,
} from './sessionsView';

const pick = <T extends string>(value: string | null, of: readonly T[], fallback: T): T =>
  of.includes(value as T) ? (value as T) : fallback;

function SessionMap({ rows, by }: { rows: ObserveSession[]; by: GroupBy }) {
  return (
    <Stack gap="md">
      {groupSessions(rows, by).map((g) => (
        <Paper key={g.key} p="md" component="section" aria-label={g.label}>
          <Group justify="space-between" mb="sm" gap="xs">
            <Text component="h3" size="sm" fw={600} m={0}>
              {g.label}
            </Text>
            <Text size="xs" c="dimmed">
              {g.states.map((x) => `${x.n} ${stateLabel(x.state)}`).join(' · ')}
              {g.cost === null
                ? ' · cost not read'
                : ` · ${usd(g.cost)}${g.read < g.rows.length ? ` over ${g.read} of ${g.rows.length}` : ''}`}
            </Text>
          </Group>
          <SimpleGrid cols={{ base: 1, xs: 2, lg: 3, xl: 4 }} spacing="sm">
            {g.rows.map((s) => (
              <SessionTile key={s.id} s={s} />
            ))}
          </SimpleGrid>
        </Paper>
      ))}
    </Stack>
  );
}

function SessionTable({ rows }: { rows: ObserveSession[] }) {
  return (
    <DataTable<ObserveSession>
      rows={rows}
      rowKey={(s) => s.id}
      rowLabel={(s) => s.title}
      href={(s) => to.agentSession(s.id)}
      tone={(s) => (s.state === 'needs_you' ? 'warn' : undefined)}
      empty="no sessions"
      minWidth={1500}
      columns={[
        {
          key: 'title',
          header: 'session',
          width: 300,
          sort: (s) => s.title,
          render: (s) => (
            <>
              <Text size="sm" lineClamp={2}>
                {s.title}
              </Text>
              <Text size="xs" c="dimmed" ff="monospace">
                {s.id_short}
              </Text>
            </>
          ),
        },
        {
          key: 'state',
          header: 'state',
          sort: (s) => STATES.indexOf(s.state),
          render: (s) => <StatePill state={s.state} />,
        },
        {
          key: 'in',
          header: 'for',
          num: true,
          title: 'time in this state',
          sort: (s) => s.time_in_state_s,
          render: (s) => seconds(s.time_in_state_s),
        },
        {
          key: 'repo',
          header: 'repo',
          sort: (s) => s.repo,
          render: (s) => <Mono>{s.repo || dash}</Mono>,
        },
        {
          key: 'branch',
          header: 'branch',
          sort: (s) => s.branch,
          render: (s) => <Mono dim>{s.branch || dash}</Mono>,
        },
        { key: 'host', header: 'host', sort: (s) => s.host, render: (s) => s.host || dash },
        {
          key: 'runtime',
          header: 'runtime',
          sort: (s) => s.runtime,
          render: (s) => s.runtime || dash,
        },
        {
          key: 'model',
          header: 'model',
          sort: (s) => s.model,
          render: (s) => <Mono dim>{modelsOf(s).join(', ') || dash}</Mono>,
        },
        {
          key: 'prompts',
          header: 'prompts',
          num: true,
          sort: (s) => s.prompts,
          render: (s) => fmt(s.prompts),
        },
        {
          key: 'tools',
          header: 'tools',
          num: true,
          sort: (s) => s.tool_calls,
          render: (s) => fmt(s.tool_calls),
        },
        {
          key: 'failures',
          header: 'failures',
          num: true,
          sort: (s) => s.failures,
          render: (s) => fmt(s.failures),
        },
        {
          key: 'denials',
          header: 'denials',
          num: true,
          sort: (s) => s.denials,
          render: (s) => fmt(s.denials),
        },
        {
          key: 'subagents',
          header: 'subagents',
          num: true,
          sort: (s) => s.subagent_count,
          render: (s) => fmt(s.subagent_count),
        },
        {
          key: 'duration',
          header: 'duration',
          num: true,
          sort: (s) => s.duration_s,
          render: (s) => seconds(s.duration_s),
        },
        {
          key: 'tokens',
          header: 'tokens',
          num: true,
          sort: (s) => s.tokens,
          render: (s) => fmt(s.tokens),
        },
        {
          key: 'cost',
          header: 'cost',
          num: true,
          title: COST_NOTE,
          sort: (s) => s.cost_usd,
          render: (s) => usd(s.cost_usd),
        },
      ]}
    />
  );
}

function Sessions({
  doc,
  by,
  view,
  q,
}: {
  doc: ObserveSessions;
  by: GroupBy;
  view: string;
  q: string;
}) {
  if (!doc.available)
    return (
      <Banner tone="warn" title="agents-observe did not answer">
        {doc.reason ?? 'no reason given'}
      </Banner>
    );
  const all = doc.sessions ?? [];
  const rows = all.filter((s) => matches(s, q));
  const { cost, read } = costOf(rows);
  const n = (state: ObserveSession['state']) => rows.filter((s) => s.state === state).length;
  return (
    <>
      <SimpleGrid cols={{ base: 2, md: 4 }} spacing="md">
        <StatTile
          label="Need you"
          value={fmt(n('needs_you'))}
          sub="an open permission request or question"
        />
        <StatTile
          label="Working now"
          value={fmt(n('working'))}
          sub={`${fmt(n('waiting'))} waiting · ${fmt(n('idle'))} idle`}
        />
        <StatTile
          label="Sessions"
          value={fmt(rows.length)}
          sub={`${fmt(rows.reduce((sum, s) => sum + s.subagent_count, 0))} subagents · ${fmt(n('ended'))} ended`}
        />
        <StatTile
          label="Cost"
          value={usd(cost)}
          sub={`${COST_NOTE} · ${fmt(read)} of ${fmt(rows.length)} transcripts read`}
        />
      </SimpleGrid>
      {doc.truncated ? (
        <Banner tone="info">
          This window has more sessions than the {fmt(all.length)} shown. Pick a shorter one to see
          all of it.
        </Banner>
      ) : null}
      <Section
        title={view === 'table' ? 'Every session' : `By ${by}`}
        description={`Read ${when(doc.as_of)}. The newest event is ${seconds(doc.newest_event_age_s)} old.`}
      >
        {!rows.length ? (
          <Empty>
            {all.length ? 'No session matches the filter.' : 'No sessions in this window.'}
          </Empty>
        ) : view === 'table' ? (
          <SessionTable rows={rows} />
        ) : (
          <SessionMap rows={rows} by={by} />
        )}
      </Section>
    </>
  );
}

export function AgentSessions() {
  const [sp, setSp] = useSearchParams();
  const window = pick(sp.get('window'), WINDOWS, '24h');
  const by = pick(sp.get('by'), GROUPS, 'repo');
  const view = pick(sp.get('view'), ['map', 'table'], 'map');
  const q = sp.get('q') ?? '';
  const local = hasConsole();
  const sessions = useObserveSessions(window, local);
  const set = (key: string, value: string, fallback: string) =>
    setSp(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === fallback) next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true }
    );
  return (
    <>
      <PageHeader
        title="Agent sessions"
        description="Every agent session as it runs, from the hooks agents-observe records on this node: what it is, where it works, its state, its subagents and what it spent. Rest on a session or tab to it for its card; open it for its subagents and links."
        actions={
          local ? (
            <>
              <SegmentedControl
                size="xs"
                aria-label="window"
                data={[...WINDOWS]}
                value={window}
                onChange={(v) => set('window', v, '24h')}
              />
              <SegmentedControl
                size="xs"
                aria-label="view"
                data={[
                  { value: 'map', label: 'Map' },
                  { value: 'table', label: 'Table' },
                ]}
                value={view}
                onChange={(v) => set('view', v, 'map')}
              />
              {view === 'map' ? (
                <Select
                  size="xs"
                  w={140}
                  aria-label="group by"
                  allowDeselect={false}
                  data={GROUPS.map((g) => ({ value: g, label: `by ${g}` }))}
                  value={by}
                  onChange={(v) => set('by', v ?? 'repo', 'repo')}
                />
              ) : null}
              <TextInput
                size="xs"
                w={180}
                aria-label="filter sessions"
                placeholder="Filter"
                value={q}
                onChange={(e) => set('q', e.currentTarget.value, '')}
              />
            </>
          ) : null
        }
      />
      {local ? (
        <Load q={sessions} rows={6}>
          {(doc) => <Sessions doc={doc} by={by} view={view} q={q} />}
        </Load>
      ) : (
        <LocalOnly what="Agent sessions are read from agents-observe on the operator's node, which is never published" />
      )}
    </>
  );
}
