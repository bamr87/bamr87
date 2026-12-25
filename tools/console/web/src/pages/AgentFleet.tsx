// Agent fleet: every agent session of a window taken together. Who waits on a person, when each repo was
// busy, what it cost and how much of that could be read, where session time went, which tools were slow and
// what calls failed on (GET /api/agents/observe/summary and /flow; MCP agent_observe_summary and
// agent_observe_flow answer the same). Read-only, like the sessions it links to (#1412, Phase 4).
import { Anchor, Box, Button, SegmentedControl, Select, Text } from '@mantine/core';
import { type ReactNode, useState, type CSSProperties } from 'react';
import { Link, useSearchParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useObserveFlow, useObserveSummary } from '../api/hooks';
import type {
  ObserveCause,
  ObserveFanout,
  ObserveFlow,
  ObserveFlowSession,
  ObserveSummary,
} from '../api/observeTypes';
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
  Spinner,
  StatTile,
  Status,
} from '../components/ui';
import { SegmentBar } from '../components/Viz';
import { dash, fmt, seconds, sharePct, usd, when } from '../lib/format';
import { to } from '../lib/links';
import { CostByDay } from './CostByDay';
import {
  allSteps,
  fleetRows,
  ms,
  rangeAt,
  RANGE_TICKS,
  rateOf,
  ratePct,
  short,
  toolRows,
  type FleetRow,
  type ToolRow,
} from './fleetView';
import { COST_NOTE, GROUPS, pick, WINDOWS, type GroupBy } from './sessionsView';
import classes from './AgentFleet.module.css';

const LANES = 12;
const TOOLS = 10;
const CAUSES = 8;
const at = (v: number) => ({ '--at': `${rangeAt(v)}%` }) as CSSProperties;

function Tiles({ doc, flow, window }: { doc: ObserveSummary; flow?: ObserveFlow; window: string }) {
  const waits = flow?.waits;
  const asking = flow?.needs_amr_count;
  const read = doc.transcripts_read ?? 0;
  return (
    <SimpleGrid cols={{ base: 2, md: 4 }} spacing="md">
      <StatTile
        label="Waiting on you"
        value={fmt(asking)}
        href={asking ? to.agentSessions({ window, by: 'state' }) : undefined}
        sub={
          waits?.count
            ? `${fmt(waits.count)} asks in this window: half were answered in ${seconds(waits.p50_s)}, the longest took ${seconds(waits.max_s)}`
            : waits
              ? 'no session asked for anything in this window'
              : 'reading the flow'
        }
      />
      <StatTile
        label="Working now"
        value={fmt(doc.working)}
        sub={`of ${fmt(doc.sessions)} sessions in this window`}
      />
      <StatTile
        label="Tool calls"
        value={fmt(doc.tool_calls)}
        sub={`${fmt(doc.failures)} failed (${ratePct(rateOf(doc.failures ?? 0, doc.tool_calls ?? 0))}) · ${fmt(doc.denials)} refused`}
      />
      <StatTile
        label="Cost"
        value={usd(read ? doc.cost_usd : null)}
        sub={`${COST_NOTE} · ${fmt(read)} of ${fmt(doc.sessions)} transcripts read`}
      />
    </SimpleGrid>
  );
}

function Coverage({ r }: { r: FleetRow }) {
  if (!r.sessions) return <>{dash}</>;
  const all = !r.transcripts_missing;
  return (
    <Status tone={all ? 'good' : 'warn'}>
      {all ? 'all read' : `${fmt(r.transcripts_read)} of ${fmt(r.sessions)}`}
    </Status>
  );
}

function Groups({ doc, by, window }: { doc: ObserveSummary; by: GroupBy; window: string }) {
  const rows = fleetRows(doc, by);
  const cells = doc.timeline;
  if (!rows.length || !cells) return <Empty>No sessions in this window.</Empty>;
  const href = (r: FleetRow) =>
    r.find === null ? null : to.agentSessions({ window, by, q: r.find });
  const busy = rows.filter((r) => r.total);
  const shown = busy.slice(0, LANES);
  const name = (r: FleetRow) => {
    const link = href(r);
    return link ? (
      <Anchor component={Link} to={link} size="sm" truncate display="block" title={r.label}>
        {r.label}
      </Anchor>
    ) : (
      <Text size="sm" truncate c="dimmed" title={r.label}>
        {r.label}
      </Text>
    );
  };
  return (
    <>
      <Lanes
        label={`Prompts and tool calls over time by ${by}`}
        cells={cells}
        groups={[
          {
            key: by,
            rows: [
              ...(busy.length > 1
                ? [
                    {
                      key: '*',
                      name: 'Everything',
                      label: (
                        <Text size="sm" fw={600}>
                          Everything
                        </Text>
                      ),
                      steps: allSteps(rows, cells),
                      end: fmt(rows.reduce((n, r) => n + r.total, 0)),
                    },
                  ]
                : []),
              ...shown.map((r) => ({
                key: r.key,
                name: r.label,
                label: name(r),
                steps: r.steps,
                end: fmt(r.total),
              })),
            ],
          },
        ]}
      />
      {busy.length > shown.length ? (
        <Text size="xs" c="dimmed" mt={4}>
          The {fmt(LANES)} busiest of {fmt(busy.length)}; the table has all of them.
        </Text>
      ) : null}
      <Section title={`Totals by ${by}`} mt="lg">
        <DataTable<FleetRow>
          rows={rows}
          rowKey={(r) => r.key}
          rowLabel={(r) => r.label}
          href={href}
          minWidth={900}
          columns={[
            {
              key: 'name',
              header: by,
              sort: (r) => r.label,
              render: (r) =>
                r.find === null ? (
                  <Text size="sm" c="dimmed">
                    {r.label.split(' (')[0]}
                  </Text>
                ) : (
                  <Mono>{r.label}</Mono>
                ),
            },
            {
              key: 'sessions',
              header: 'sessions',
              num: true,
              sort: (r) => r.sessions,
              render: (r) => fmt(r.sessions),
            },
            {
              key: 'working',
              header: 'working',
              title: 'working now',
              num: true,
              sort: (r) => r.working,
              render: (r) => fmt(r.working),
            },
            {
              key: 'prompts',
              header: 'prompts',
              num: true,
              sort: (r) => r.prompts,
              render: (r) => fmt(r.prompts),
            },
            {
              key: 'calls',
              header: 'tool calls',
              num: true,
              sort: (r) => r.tool_calls,
              render: (r) => fmt(r.tool_calls),
            },
            {
              key: 'failed',
              header: 'failed',
              num: true,
              title: 'the share of tool calls that failed',
              sort: (r) => rateOf(r.failures, r.tool_calls),
              render: (r) => ratePct(rateOf(r.failures, r.tool_calls)),
            },
            {
              key: 'refused',
              header: 'refused',
              num: true,
              title: 'permission denials',
              sort: (r) => r.denials,
              render: (r) => fmt(r.denials),
            },
            {
              key: 'length',
              header: 'median',
              num: true,
              title: 'median length, from a session’s start to its last activity',
              sort: (r) => r.median_duration_s,
              render: (r) => seconds(r.median_duration_s),
            },
            {
              key: 'tokens',
              header: 'tokens',
              num: true,
              sort: (r) => r.tokens,
              render: (r) => <span title={fmt(r.tokens)}>{short(r.tokens)}</span>,
            },
            {
              key: 'cost',
              header: 'cost',
              num: true,
              title: COST_NOTE,
              sort: (r) => r.cost_usd,
              render: (r) => usd(r.cost_usd),
            },
            {
              key: 'read',
              header: 'transcripts',
              title: 'how many sessions’ transcripts could be read for tokens and cost',
              sort: (r) => (r.sessions ? r.transcripts_read / r.sessions : null),
              render: (r) => <Coverage r={r} />,
            },
          ]}
        />
      </Section>
    </>
  );
}

type Delegator = ObserveFanout['top'][number];

function Handed({ fan, sessions }: { fan: ObserveFanout; sessions: number }) {
  if (!fan.subagents) return <Empty>No session in this window started a subagent.</Empty>;
  return (
    <>
      <Text size="sm" mb="sm">
        {fmt(fan.subagents)} {fan.subagents === 1 ? 'subagent' : 'subagents'} in {fmt(fan.sessions)}{' '}
        of {fmt(sessions)} sessions took {usd(fan.cost_usd)}, {sharePct(fan.share_of_cost)} of the
        cost.
        {fan.unpriced_sessions
          ? ` ${fmt(fan.unpriced_sessions)} of those sessions has no price for them and is not in that sum.`
          : ''}
      </Text>
      <DataTable<Delegator>
        rows={fan.top}
        rowKey={(s) => s.id}
        rowLabel={(s) => s.title}
        href={(s) => to.agentSession(s.id)}
        dense
        columns={[
          {
            key: 'title',
            header: 'session',
            width: '55%',
            render: (s) => (
              <>
                <Text size="sm" lineClamp={2} className={classes.cause}>
                  {s.title}
                </Text>
                {s.repo ? (
                  <Text size="xs" c="dimmed" ff="monospace">
                    {s.repo}
                  </Text>
                ) : null}
              </>
            ),
          },
          {
            key: 'subagents',
            header: 'subagents',
            num: true,
            sort: (s) => s.subagents,
            render: (s) => fmt(s.subagents),
          },
          {
            key: 'cost',
            header: 'cost',
            num: true,
            title: `what its subagents cost, ${COST_NOTE}`,
            sort: (s) => s.cost_usd,
            render: (s) => usd(s.cost_usd),
          },
          {
            key: 'share',
            header: 'share',
            num: true,
            title: 'their share of the session’s cost',
            sort: (s) => s.share_of_cost,
            render: (s) => sharePct(s.share_of_cost),
          },
        ]}
      />
    </>
  );
}

function TimeSpent({ flow }: { flow: ObserveFlow }) {
  const t = flow.time;
  if (!t) return null;
  const waited = (flow.by_session ?? []).filter((s) => s.waiting_s > 0).slice(0, 5);
  return (
    <>
      <SegmentBar
        label="Session time, without the idle part"
        format={seconds}
        segments={[
          { key: 'working', label: 'working', value: t.working.seconds, tone: 'good' },
          { key: 'waiting', label: 'waiting on you', value: t.waiting.seconds, tone: 'warn' },
        ]}
      />
      <Text size="xs" c="dimmed" mt="xs">
        Another {seconds(t.idle.seconds)} was idle, between turns. Sessions that ran side by side
        add up.
        {flow.orphaned_tool_calls
          ? ` ${fmt(flow.orphaned_tool_calls)} tool calls lost their outcome and add no time.`
          : ''}
      </Text>
      {waited.length ? (
        <Box mt="md">
          <DataTable<ObserveFlowSession>
            rows={waited}
            rowKey={(s) => s.id}
            rowLabel={(s) => s.title}
            href={(s) => to.agentSession(s.id)}
            dense
            columns={[
              {
                key: 'title',
                header: 'longest waits',
                render: (s) => (
                  <Text size="sm" lineClamp={1}>
                    {s.title}
                  </Text>
                ),
              },
              {
                key: 'waiting',
                header: 'waiting',
                num: true,
                sort: (s) => s.waiting_s,
                render: (s) => seconds(s.waiting_s),
              },
              {
                key: 'working',
                header: 'working',
                num: true,
                sort: (s) => s.working_s,
                render: (s) => seconds(s.working_s),
              },
            ]}
          />
        </Box>
      ) : null}
    </>
  );
}

/** A number and its unit on one line. */
const Figure = ({ children }: { children: ReactNode }) => (
  <span className={classes.figure}>{children}</span>
);

function Causes({ rows, asOf }: { rows: ObserveCause[]; asOf: string }) {
  const ago = (c: ObserveCause) =>
    c.last_at ? Math.max(0, (Date.parse(asOf) - Date.parse(c.last_at)) / 1000) : null;
  if (!rows.length) return <Empty>No tool call failed or was refused in this window.</Empty>;
  return (
    <DataTable<ObserveCause>
      rows={rows.slice(0, CAUSES)}
      rowKey={(c) => `${c.tool} ${c.kind} ${c.cause}`}
      rowLabel={(c) => `${c.tool}: ${c.cause}`}
      href={(c) => c.url}
      dense
      columns={[
        {
          key: 'cause',
          header: 'cause',
          sort: (c) => c.cause,
          render: (c) => (
            <>
              <Text size="sm" lineClamp={4} className={classes.cause}>
                {c.cause || 'text is off'}
              </Text>
              <Text size="xs" c="dimmed" ff="monospace">
                {c.tool}
                {c.kind === 'denial' ? ' · refused' : ''}
              </Text>
            </>
          ),
        },
        {
          key: 'count',
          header: 'times',
          num: true,
          sort: (c) => c.count,
          render: (c) => fmt(c.count),
        },
        {
          key: 'sessions',
          header: 'sessions',
          num: true,
          sort: (c) => c.sessions,
          render: (c) => fmt(c.sessions),
        },
        {
          key: 'last',
          header: 'last',
          num: true,
          title: 'how long ago it last happened',
          sort: ago,
          render: (c) => <Figure>{ago(c) === null ? dash : `${seconds(ago(c))} ago`}</Figure>,
        },
      ]}
    />
  );
}

/** A tool's usual call to its slow one, on the axis every tool shares. The numbers are in the columns beside it. */
function Range({ r }: { r: ToolRow }) {
  if (r.p50_ms === null || r.p95_ms === null)
    return (
      <Text size="xs" c="dimmed">
        not among the slowest
      </Text>
    );
  return (
    <div
      className={classes.range}
      role="img"
      aria-label={`half of calls within ${ms(r.p50_ms)}, 95% within ${ms(r.p95_ms)}`}
    >
      <span
        className={classes.span}
        style={{ ...at(r.p50_ms), '--to': `${rangeAt(r.p95_ms)}%` } as CSSProperties}
      />
      <span className={classes.half} style={at(r.p50_ms)} />
      <span className={classes.slow} style={at(r.p95_ms)} />
    </div>
  );
}

function Tools({ doc, flow }: { doc: ObserveSummary; flow?: ObserveFlow }) {
  const [all, setAll] = useState(false);
  const rows = toolRows(doc, flow);
  if (!rows.length) return <Empty>No tool was called in this window.</Empty>;
  return (
    <>
      <DataTable<ToolRow>
        rows={all ? rows : rows.slice(0, TOOLS)}
        rowKey={(r) => r.tool}
        minWidth={920}
        columns={[
          {
            key: 'tool',
            header: 'tool',
            sort: (r) => r.tool,
            render: (r) => <Mono>{r.tool}</Mono>,
          },
          {
            key: 'calls',
            header: 'calls',
            num: true,
            sort: (r) => r.calls,
            render: (r) => fmt(r.calls),
          },
          {
            key: 'failed',
            header: 'failed',
            num: true,
            sort: (r) => r.failures,
            render: (r) => (
              <Figure>
                {r.failures
                  ? `${fmt(r.failures)} (${ratePct(rateOf(r.failures, r.calls))})`
                  : fmt(r.failures)}
              </Figure>
            ),
          },
          {
            key: 'refused',
            header: 'refused',
            num: true,
            sort: (r) => r.denials,
            render: (r) => fmt(r.denials),
          },
          {
            key: 'total',
            header: 'total time',
            num: true,
            sort: (r) => r.total_s,
            render: (r) => seconds(r.total_s),
          },
          {
            key: 'p50',
            header: 'median',
            num: true,
            title: 'half of calls were faster',
            sort: (r) => r.p50_ms,
            render: (r) => <Figure>{ms(r.p50_ms)}</Figure>,
          },
          {
            key: 'p95',
            header: 'p95',
            num: true,
            title: '95% of calls were faster',
            sort: (r) => r.p95_ms,
            render: (r) => <Figure>{ms(r.p95_ms)}</Figure>,
          },
          {
            key: 'range',
            width: 260,
            header: (
              <span className={classes.axis}>
                {RANGE_TICKS.map((t) => (
                  <span key={t.ms} style={at(t.ms)}>
                    {t.label}
                  </span>
                ))}
              </span>
            ),
            render: (r) => <Range r={r} />,
          },
        ]}
      />
      {rows.length > TOOLS ? (
        <Button
          size="compact-xs"
          variant="default"
          mt="xs"
          aria-expanded={all}
          onClick={() => setAll((v) => !v)}
        >
          {all ? `Show the first ${TOOLS} tools` : `Show all ${rows.length} tools`}
        </Button>
      ) : null}
    </>
  );
}

function Fleet({
  doc,
  flow,
  by,
  window,
}: {
  doc: ObserveSummary;
  flow?: ObserveFlow;
  by: GroupBy;
  window: string;
}) {
  if (!doc.available)
    return (
      <Banner tone="warn" title="agents-observe did not answer">
        {doc.reason ?? 'no reason given'}
      </Banner>
    );
  const long = window === '7d' || window === '30d'; // a day or less has no days to compare
  return (
    <>
      <Tiles doc={doc} flow={flow} window={window} />
      {doc.sessions_truncated ? (
        <Banner tone="info">
          This window has more sessions than the 100 newest counted here. Pick a shorter one to
          count all of it.
        </Banner>
      ) : null}
      <Section
        title={`Activity by ${by}`}
        description={`Read ${when(doc.as_of)}. Each row is one ${by}, on the same scale; open one for its sessions.`}
      >
        <Groups doc={doc} by={by} window={window} />
      </Section>
      <SimpleGrid cols={{ base: 1, lg: long ? 2 : 1 }} spacing="xl" verticalSpacing={0}>
        {long ? (
          <Section
            title="Cost by day"
            description={`What the prompts asked on each day cost, their subagents included. ${COST_NOTE}.`}
          >
            <CostByDay doc={doc} narrow />
          </Section>
        ) : null}
        <Section
          title="Handed to subagents"
          description="The sessions that spent the most on subagents they started."
        >
          {doc.delegation ? (
            <Handed fan={doc.delegation} sessions={doc.sessions ?? 0} />
          ) : (
            <Empty>This console does not report it yet.</Empty>
          )}
        </Section>
      </SimpleGrid>
      <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="xl" verticalSpacing={0}>
        <Section
          title="What failed"
          description="Why tool calls failed or were refused, most frequent first. Each opens the last session it happened in."
        >
          <Causes rows={doc.causes ?? []} asOf={doc.as_of} />
        </Section>
        <Section
          title="Where the time went"
          description="Session time spent working against time spent waiting for an answer."
        >
          {flow ? <TimeSpent flow={flow} /> : <Spinner label="reading the flow" />}
        </Section>
      </SimpleGrid>
      <Section
        title="Tools"
        description="By the total time they took. The line runs from a tool’s median call (ring) to its p95 (dot), on a log scale."
      >
        <Tools doc={doc} flow={flow} />
      </Section>
    </>
  );
}

export function AgentFleet() {
  const [sp, setSp] = useSearchParams();
  const window = pick(sp.get('window'), WINDOWS, '7d');
  const by = pick(sp.get('by'), GROUPS, 'repo');
  const local = hasConsole();
  const summary = useObserveSummary(window, by, local);
  const flow = useObserveFlow(window, local);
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
        title="Agent fleet"
        description="All agent sessions taken together, from the hooks agents-observe records on this node: who waits on you, when each repo was busy, what failed, where the time went and what it cost."
        actions={
          local ? (
            <>
              <SegmentedControl
                size="xs"
                aria-label="window"
                data={[...WINDOWS]}
                value={window}
                onChange={(v) => set('window', v, '7d')}
              />
              <Select
                size="xs"
                w={140}
                aria-label="group by"
                allowDeselect={false}
                data={GROUPS.map((g) => ({ value: g, label: `by ${g}` }))}
                value={by}
                onChange={(v) => set('by', v ?? 'repo', 'repo')}
              />
            </>
          ) : null
        }
      />
      {local ? (
        <Load q={summary} rows={8}>
          {(doc) => (
            <Fleet
              doc={doc}
              flow={flow.data?.available ? flow.data : undefined}
              by={by}
              window={window}
            />
          )}
        </Load>
      ) : (
        <LocalOnly what="Agent sessions are read from agents-observe on the operator's node, which is never published" />
      )}
    </>
  );
}
