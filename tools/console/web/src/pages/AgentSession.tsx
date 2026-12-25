// One agent session: its full card, the links that go somewhere today, and its subagents as a map with a
// table twin (GET /api/agents/observe/session). Read-only, like the list it opens from.
import { Anchor, Group, Paper, Text } from '@mantine/core';
import { Link, useParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useObserveSession, useStateDoc } from '../api/hooks';
import type { ObserveDetail, ObserveSession, ObserveSubagent } from '../api/observeTypes';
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
import { dash, fmt, seconds, sharePct, usd } from '../lib/format';
import { to } from '../lib/links';
import { StatePill, SubagentTile } from './SessionParts';
import { COST_NOTE, dashboardHref, pullsHref, sessionFacts, subagentName } from './sessionsView';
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

function Subagents({ rows, parentTitle }: { rows: ObserveSubagent[]; parentTitle: string }) {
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
          <Subagents rows={subagents} parentTitle={s.title} />
        ) : (
          <Empty>This session started no subagents.</Empty>
        )}
      </Section>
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
