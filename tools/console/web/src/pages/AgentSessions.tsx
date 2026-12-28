// Agent sessions, live: every session agents-observe recorded in the window, from the token-protected
// GET /api/agents/observe/sessions (agents_observe.py, which redacts all text it returns). A map groups
// them, a timeline shows when each one ran, a table lists the same rows, and a session's card says what it is,
// where it runs, how far it is and what it spent. The map keeps the sessions in play in front: what is over,
// idle or was never used folds under each group, unless a filter asks for it. Read-only: nothing here starts, resumes or stops an agent (#1412).
import {
  Anchor,
  Button,
  Group,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useObserveSessions } from '../api/hooks';
import type { ObserveCells, ObserveSession, ObserveSessions } from '../api/observeTypes';
import { DataTable } from '../components/DataTable';
import { Lanes } from '../components/Lanes';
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
import { SessionLine, SessionName, SessionTile, StatePill } from './SessionParts';
import {
  COST_NOTE,
  costOf,
  foldQuiet,
  GROUPS,
  groupSessions,
  matches,
  modelsOf,
  pick,
  quietLabel,
  splitLive,
  STATES,
  unused,
  WINDOWS,
  type GroupBy,
  type SessionGroup,
} from './sessionsView';
import classes from './AgentSessions.module.css';

const VIEWS = ['map', 'timeline', 'table'] as const;
type View = (typeof VIEWS)[number];

/** The sessions of a group that are over, idle or never used, one line each: the last few, and the rest on request. */
function Quiet({ rows, name, open }: { rows: ObserveSession[]; name: string; open: boolean }) {
  const [asked, setAsked] = useState(false);
  const { recent, rest } = foldQuiet(rows);
  return (
    <Stack gap={0}>
      {(open || asked ? [...recent, ...rest] : recent).map((s) => (
        <SessionLine key={s.id} s={s} />
      ))}
      {rest.length && !open ? (
        <Group mt={recent.length || asked ? 6 : 0}>
          <Button
            size="compact-xs"
            variant="default"
            aria-expanded={asked}
            aria-label={`${asked ? 'Hide' : 'Show'} ${quietLabel(rest)} in ${name}`}
            onClick={() => setAsked((v) => !v)}
          >
            {asked ? 'Hide' : 'Show'} {quietLabel(rest)}
          </Button>
        </Group>
      ) : null}
    </Stack>
  );
}

function GroupCard({ g, open }: { g: SessionGroup; open: boolean }) {
  const { live, quiet } = splitLive(g.rows);
  return (
    <Paper p="md" component="section" aria-label={g.label}>
      <Group justify="space-between" mb="sm" gap="xs">
        <Text component="h3" size="sm" fw={600} m={0}>
          {g.label}
        </Text>
        <Text size="xs" c="dimmed">
          {fmt(g.rows.length)} {g.rows.length === 1 ? 'session' : 'sessions'}
          {g.cost === null
            ? ' · cost not read'
            : ` · ${usd(g.cost)}${g.read < g.rows.length ? ` over ${g.read} of ${g.rows.length}` : ''}`}
        </Text>
      </Group>
      {live.length ? (
        <SimpleGrid
          cols={{ base: 1, xs: 2, lg: 3, xl: 4 }}
          spacing="sm"
          mb={quiet.length ? 'sm' : 0}
        >
          {live.map((s) => (
            <SessionTile key={s.id} s={s} />
          ))}
        </SimpleGrid>
      ) : null}
      {quiet.length ? <Quiet rows={quiet} name={g.label} open={open} /> : null}
    </Paper>
  );
}

function SessionTimeline({
  rows,
  cells,
  by,
}: {
  rows: ObserveSession[];
  cells: ObserveCells;
  by: GroupBy;
}) {
  const ran = rows.filter((s) => s.lane?.steps.some(Boolean));
  const left = rows.length - ran.length;
  if (!ran.length) return <Empty>No session sent a prompt or called a tool in this window.</Empty>;
  return (
    <Stack gap="xs">
      <Lanes
        label="When each session ran"
        cells={cells}
        groups={groupSessions(ran, by).map((g) => ({
          key: g.key,
          label: g.label,
          rows: g.rows.map((s) => ({
            key: s.id,
            name: s.title,
            label: <SessionName s={s} />,
            steps: s.lane?.steps ?? [],
            asked: s.lane?.asked,
            end: s.usage_available && s.cost_usd !== null ? usd(s.cost_usd) : dash,
          })),
        }))}
      />
      {left ? (
        <Text size="xs" c="dimmed">
          {fmt(left)} more {left === 1 ? 'session' : 'sessions'} did nothing in this window; the
          table has them.
        </Text>
      ) : null}
    </Stack>
  );
}

/** The sessions with an open permission request or question, the longest wait first. */
function Asks({ rows }: { rows: ObserveSession[] }) {
  const asks = rows
    .filter((s) => s.state === 'needs_you')
    .sort((a, b) => (b.time_in_state_s ?? 0) - (a.time_in_state_s ?? 0));
  if (!asks.length) return null;
  return (
    <Paper
      p="md"
      mb="md"
      component="section"
      aria-label="Sessions that need you"
      className={classes.asks}
    >
      <Text size="sm" fw={600} mb={4}>
        {asks.length === 1 ? 'One session needs you' : `${fmt(asks.length)} sessions need you`}
      </Text>
      <Stack gap={4}>
        {asks.map((s) => (
          <Text key={s.id} size="sm">
            <Anchor component={Link} to={to.agentSession(s.id)} size="sm">
              {s.title}
            </Anchor>{' '}
            has waited {seconds(s.time_in_state_s)}: {s.doing}
          </Text>
        ))}
      </Stack>
    </Paper>
  );
}

function SessionMap({ rows, by, open }: { rows: ObserveSession[]; by: GroupBy; open: boolean }) {
  const groups = groupSessions(rows, by);
  const still = (g: SessionGroup) => g.rows.every(unused) && !splitLive(g.rows).live.length;
  const never = groups.filter(still);
  return (
    <Stack gap="md">
      {groups
        .filter((g) => !still(g))
        .map((g) => (
          <GroupCard key={g.key} g={g} open={open} />
        ))}
      {never.length ? (
        <Paper p="md" component="section" aria-label="Never used">
          <Text size="sm" c="dimmed" mb="xs">
            Nothing but sessions that were opened and never used:{' '}
            {never.map((g) => g.label).join(', ')}
          </Text>
          <Quiet rows={never.flatMap((g) => g.rows)} name="these" open={open} />
        </Paper>
      ) : null}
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
  view: View;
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
  const title = { map: `By ${by}`, timeline: `When they ran, by ${by}`, table: 'Every session' };
  return (
    <>
      <Asks rows={rows} />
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
        title={title[view]}
        description={`Read ${when(doc.as_of)}. The newest event is ${seconds(doc.newest_event_age_s)} old.`}
      >
        {!rows.length ? (
          <Empty>
            {all.length ? 'No session matches the filter.' : 'No sessions in this window.'}
          </Empty>
        ) : view === 'table' ? (
          <SessionTable rows={rows} />
        ) : view === 'timeline' && doc.timeline ? (
          <SessionTimeline rows={rows} cells={doc.timeline} by={by} />
        ) : (
          <SessionMap rows={rows} by={by} open={Boolean(q.trim())} />
        )}
      </Section>
    </>
  );
}

export function AgentSessions() {
  const [sp, setSp] = useSearchParams();
  const window = pick(sp.get('window'), WINDOWS, '24h');
  const by = pick(sp.get('by'), GROUPS, 'repo');
  const view = pick(sp.get('view'), VIEWS, 'map');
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
                  { value: 'timeline', label: 'Timeline' },
                  { value: 'table', label: 'Table' },
                ]}
                value={view}
                onChange={(v) => set('view', v, 'map')}
              />
              {view !== 'table' ? (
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
