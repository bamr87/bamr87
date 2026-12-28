// One agent session: its full card, the pull requests, issues, run and traces it belongs to, its agents as a tree
// with what each cost, what each prompt cost, the tools it used and what failed (GET /api/agents/observe/session).
// Read-only, like the list it opens from.
import { Anchor, Group, Paper, Text } from '@mantine/core';
import { Link, useParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useObserveLinks, useObserveSession, useStateDoc } from '../api/hooks';
import type {
  ObserveDetail,
  ObserveFailure,
  ObservePrompt,
  ObserveSession,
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
  Spinner,
} from '../components/ui';
import { dash, fmt, seconds, sharePct, usd, when } from '../lib/format';
import { to } from '../lib/links';
import { AgentTree } from './AgentTree';
import { StatePill } from './SessionParts';
import {
  COST_NOTE,
  dashboardHref,
  promptText,
  pullsHref,
  refAlso,
  refGroups,
  refName,
  sessionFacts,
  traceless,
} from './sessionsView';
import classes from './AgentSessions.module.css';

const CRUMBS = [{ label: 'Agent sessions', to: to.agentSessions() }];

function SessionLinks({ s }: { s: ObserveSession }) {
  const nwo = useStateDoc().data?.harnesses?.repos?.find((r) => r.repo === s.repo)?.nwo;
  const pulls = pullsHref(nwo, s.branch);
  const observe = dashboardHref(s.observe_url, window.location.hostname);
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

/** The pull requests and issues this session acted on, and the harness run that started it. */
function Belongs({ id }: { id: string }) {
  const q = useObserveLinks(id, hasConsole());
  const links = q.data?.links;
  if (!links) return q.isPending ? <Spinner label="looking up what it touched" /> : null;
  const groups = refGroups(links.refs);
  const run = links.run;
  const traces = links.traces;
  const open = dashboardHref(traces.url, window.location.hostname);
  if (!groups.length && !run && !traces.count) return null;
  return (
    <Section title="What it worked on">
      <dl className={classes.belongs}>
        {groups.map((g) => (
          <div key={g.how}>
            <dt>{g.label}</dt>
            <dd>
              {g.refs.map((r) => (
                <span key={r.url}>
                  <External href={r.url} size="sm">
                    {refName(r)}
                  </External>
                  {refAlso(r) ? (
                    <Text span size="xs" c="dimmed">
                      {' '}
                      {refAlso(r)}
                    </Text>
                  ) : null}
                </span>
              ))}
              {g.how === 'read' && links.refs_omitted ? (
                <Text span size="sm" c="dimmed">
                  and {fmt(links.refs_omitted)} more
                </Text>
              ) : null}
            </dd>
          </div>
        ))}
        {run ? (
          <div>
            <dt>Started by</dt>
            <dd>
              {run.loop ? (
                <Anchor component={Link} to={to.loop(run.loop)} size="sm">
                  the {run.loop} loop
                </Anchor>
              ) : (
                <Text span size="sm">
                  {run.source ?? 'a harness run'}
                </Text>
              )}
              <Text span size="sm" c="dimmed">
                {[run.step, run.item, run.outcome].filter(Boolean).join(' · ')}
              </Text>
            </dd>
          </div>
        ) : null}
        {traces.count ? (
          <div>
            <dt>Traces</dt>
            <dd>
              {open ? (
                <External href={open} size="sm">
                  {fmt(traces.count)} in Phoenix
                </External>
              ) : (
                <Text span size="sm">
                  {fmt(traces.count)} in Phoenix, which opens only on the node
                </Text>
              )}
            </dd>
          </div>
        ) : null}
      </dl>
    </Section>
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
  // The main agent's own words for itself are the session's: the store leaves its row empty.
  const agents = (doc.subagents ?? []).map((a) =>
    a.main ? { ...a, model: s.model || a.model, duration_s: s.duration_s } : a
  );
  const started = agents.filter((a) => !a.main && !traceless(a)).length;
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
      <Belongs id={s.id} />
      <Section
        title={`Subagents (${fmt(started)})`}
        description={
          share == null || !started
            ? undefined
            : `They took ${sharePct(share)} of the session's cost, ${usd(doc.delegation?.cost_usd)} ${COST_NOTE}.`
        }
      >
        {agents.some((a) => !a.main) ? (
          <AgentTree all={agents} cost={s.cost_usd} />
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
