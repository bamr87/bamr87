// One agent session: its full card, the links that go somewhere today, its subagents as a map with a table
// twin, what each prompt cost, the tools it used and what failed (GET /api/agents/observe/session). Read-only, like the list it opens from.
import { Anchor, Button, Group, Paper, Text } from '@mantine/core';
import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useObserveSession, useStateDoc } from '../api/hooks';
import type {
  ObserveDetail,
  ObserveFailure,
  ObservePrompt,
  ObserveSession,
  ObserveSubagent,
} from '../api/observeTypes';
import { HBars } from '../components/Charts';
import { DataTable } from '../components/DataTable';
import { Facts } from '../components/FactCard';
import { SimpleGrid } from '../components/Layout';
import {
  Banner,
  Empty,
  External,
  LocalOnly,
  Load,
  Mono,
  PageHeader,
  Section,
} from '../components/ui';
import { dash, fmt, seconds, sharePct, usd, when } from '../lib/format';
import { to } from '../lib/links';
import { StatePill, SubagentTile } from './SessionParts';
import {
  COST_NOTE,
  dashboardHref,
  promptText,
  pullsHref,
  sessionFacts,
  subagentName,
  traceless,
} from './sessionsView';
import classes from './AgentSessions.module.css';

const CRUMBS = [{ label: 'Agent sessions', to: to.agentSessions() }];

function SessionLinks({ s }: { s: ObserveSession }) {
  const nwo = useStateDoc().data?.harnesses?.repos?.find((r) => r.repo === s.repo)?.nwo;
  const pulls = pullsHref(nwo, s.branch);
  const observe = dashboardHref(s.observe_url);
  if (!nwo && !observe) return null;
  return (
    <Group gap="md" mt="sm">
      {nwo ? (
        <Anchor component={Link} to={to.project(s.repo)} size="sm">
          {s.repo} in the console
        </Anchor>
      ) : null}
      {nwo ? (
        <External href={`https://github.com/${nwo}`} size="sm">
          {nwo} on GitHub
        </External>
      ) : null}
      {pulls ? (
        <External href={pulls} size="sm">
          Pull requests from {s.branch}
        </External>
      ) : null}
      {observe ? (
        <External href={observe} size="sm">
          Open in agents-observe
        </External>
      ) : null}
    </Group>
  );
}

function Subagents({ all, parentTitle }: { all: ObserveSubagent[]; parentTitle: string }) {
  const [open, setOpen] = useState(false);
  const known = all.filter((a) => !traceless(a));
  const hidden = all.length - known.length;
  const rows = open ? all : known;
  return (
    <>
      {hidden ? (
        <Group gap="xs" mb="sm">
          <Text size="xs" c="dimmed">
            {fmt(hidden)} left only a stop event: no name, tool call or cost.
          </Text>
          <Button
            size="compact-xs"
            variant="default"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? 'Hide them' : `Show all ${all.length} subagents`}
          </Button>
        </Group>
      ) : null}
      {rows.length ? <SubagentRows rows={rows} parentTitle={parentTitle} /> : null}
    </>
  );
}

function SubagentRows({ rows, parentTitle }: { rows: ObserveSubagent[]; parentTitle: string }) {
  return (
    <>
      <div className={classes.branches}>
        <SimpleGrid cols={{ base: 1, xs: 2, lg: 3, xl: 4 }} spacing="sm">
          {rows.map((a) => (
            <SubagentTile key={a.id} a={a} parentTitle={parentTitle} />
          ))}
        </SimpleGrid>
      </div>
      <Section title="The same subagents as a table" mt="lg">
        <DataTable<ObserveSubagent>
          rows={rows}
          rowKey={(a) => a.id}
          minWidth={820}
          columns={[
            {
              key: 'name',
              header: 'subagent',
              sort: subagentName,
              render: (a) => (
                <Text size="sm">
                  {subagentName(a) ?? dash}{' '}
                  <Text span size="xs" c="dimmed" ff="monospace">
                    {a.id.slice(0, 8)}
                  </Text>
                </Text>
              ),
            },
            {
              key: 'type',
              header: 'type',
              sort: (a) => a.agent_type,
              render: (a) => a.agent_type ?? dash,
            },
            {
              key: 'model',
              header: 'model',
              sort: (a) => a.model,
              render: (a) => <Mono dim>{a.model ?? dash}</Mono>,
            },
            {
              key: 'tools',
              header: 'tools',
              num: true,
              sort: (a) => a.tool_calls,
              render: (a) => fmt(a.tool_calls),
            },
            {
              key: 'duration',
              header: 'duration',
              num: true,
              sort: (a) => a.duration_s,
              render: (a) => seconds(a.duration_s),
            },
            {
              key: 'cost',
              header: 'cost',
              num: true,
              title: COST_NOTE,
              sort: (a) => a.cost_usd,
              render: (a) => usd(a.cost_usd),
            },
          ]}
        />
      </Section>
    </>
  );
}

function Prompts({ rows, omitted }: { rows: ObservePrompt[]; omitted: number }) {
  return (
    <>
      <DataTable<ObservePrompt>
        rows={rows}
        rowKey={(p, i) => p.prompt_id || String(i)}
        minWidth={820}
        maxHeight={420}
        columns={[
          {
            key: 'text',
            header: 'prompt',
            width: 380,
            render: (p) => {
              const said = promptText(p.text);
              return (
                <Text size="sm" lineClamp={2} c={said.harness ? 'dimmed' : undefined}>
                  {said.text || dash}
                </Text>
              );
            },
          },
          {
            key: 'time',
            header: 'asked',
            sort: (p) => p.time,
            render: (p) => (
              <Text size="xs" c="dimmed">
                {when(p.time)}
              </Text>
            ),
          },
          {
            key: 'duration',
            header: 'took',
            num: true,
            sort: (p) => p.duration_s,
            render: (p) => seconds(p.duration_s),
          },
          {
            key: 'tools',
            header: 'tools',
            num: true,
            sort: (p) => p.tool_calls,
            render: (p) => fmt(p.tool_calls),
          },
          {
            key: 'models',
            header: 'models',
            sort: (p) => p.models.join(', '),
            render: (p) => <Mono dim>{p.models.join(', ') || dash}</Mono>,
          },
          {
            key: 'cost',
            header: 'cost',
            num: true,
            title: `${COST_NOTE}, its subagents included`,
            sort: (p) => p.cost_usd,
            render: (p) => usd(p.cost_usd),
          },
        ]}
      />
      {omitted ? (
        <Text size="xs" c="dimmed" mt={4}>
          The newest {fmt(rows.length)}; {fmt(omitted)} older ones are left out.
        </Text>
      ) : null}
    </>
  );
}

function Failures({ rows }: { rows: ObserveFailure[] }) {
  return (
    <DataTable<ObserveFailure>
      rows={[...rows].reverse()}
      rowKey={(f) => String(f.id)}
      dense
      maxHeight={420}
      columns={[
        {
          key: 'what',
          header: 'what failed',
          width: '50%',
          render: (f) => (
            <>
              <Text size="sm" lineClamp={2} className={classes.said}>
                {f.action || f.what || dash}
              </Text>
              <Text size="xs" c="dimmed" ff="monospace">
                {f.tool || f.hook}
                {f.hook === 'PermissionDenied' ? ' · refused' : ''}
              </Text>
            </>
          ),
        },
        {
          key: 'result',
          header: 'why',
          render: (f) => (
            <>
              <Text size="sm" lineClamp={2} className={classes.said}>
                {f.cause || f.result || dash}
              </Text>
              {f.cause && f.result && f.result !== f.cause ? (
                <Text size="xs" c="dimmed" lineClamp={2} className={classes.said}>
                  {f.result}
                </Text>
              ) : null}
            </>
          ),
        },
      ]}
    />
  );
}

const TOP_TOOLS = 10;

function Detail({ doc }: { doc: ObserveDetail }) {
  const s = doc.session;
  if (!doc.available || !s)
    return (
      <Banner tone="warn" title="agents-observe did not answer">
        {doc.reason ?? 'no reason given'}
      </Banner>
    );
  const subagents = (doc.subagents ?? []).filter((a) => !a.main);
  const share = doc.delegation?.share_of_cost;
  const prompts = doc.usage?.prompts ?? [];
  const failures = doc.failures ?? [];
  const tools = Object.entries(doc.tools ?? {})
    .map(([tool, calls]) => ({ tool, calls }))
    .sort((a, b) => b.calls - a.calls);
  return (
    <>
      <Paper p="md">
        <Facts rows={sessionFacts(s)} wide />
        <SessionLinks s={s} />
      </Paper>
      <Section
        title={`Subagents (${fmt(subagents.length)})`}
        description={
          share == null
            ? undefined
            : `They took ${sharePct(share)} of the session's cost, ${usd(doc.delegation?.cost_usd)} ${COST_NOTE}.`
        }
      >
        {subagents.length ? (
          <Subagents all={subagents} parentTitle={s.title} />
        ) : (
          <Empty>This session started no subagents.</Empty>
        )}
      </Section>
      {prompts.length ? (
        <Section
          title={`Prompts (${fmt(prompts.length + (doc.usage?.prompts_omitted ?? 0))})`}
          description="What each prompt cost, newest first. A prompt’s cost includes the subagents it started, so the two do not add up."
        >
          <Prompts rows={[...prompts].reverse()} omitted={doc.usage?.prompts_omitted ?? 0} />
        </Section>
      ) : null}
      {tools.length || failures.length ? (
        <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="xl" verticalSpacing={0}>
          <Section
            title="Tools it used"
            description={
              tools.length > TOP_TOOLS
                ? `The ${TOP_TOOLS} it called the most, of ${fmt(tools.length)}.`
                : undefined
            }
          >
            <HBars rows={tools.slice(0, TOP_TOOLS)} label="tool" value="calls" />
          </Section>
          <Section title={`Failures and refusals (${fmt(failures.length)})`}>
            {failures.length ? <Failures rows={failures} /> : <Empty>None recorded.</Empty>}
          </Section>
        </SimpleGrid>
      ) : null}
    </>
  );
}

export function AgentSession() {
  const { session = '' } = useParams();
  const local = hasConsole();
  const q = useObserveSession(session, local);
  const s = q.data?.session;
  return (
    <>
      <PageHeader
        title={s?.title ?? 'Agent session'}
        crumbs={CRUMBS}
        badges={
          <>
            {s ? <StatePill state={s.state} /> : null}
            <Text span size="xs" c="dimmed" ff="monospace">
              {s?.id_short ?? session.slice(0, 8)}
            </Text>
          </>
        }
      />
      {local ? (
        <Load q={q} rows={6}>
          {(doc) => <Detail doc={doc} />}
        </Load>
      ) : (
        <LocalOnly what="Agent sessions are read from agents-observe on the operator's node, which is never published" />
      )}
    </>
  );
}
