// The agents of one session as a tree: the main agent, what it started, and what those started in turn, each with
// its own cost, the cost of everything under it, and a card. Hidden until asked for: the agents that left only a
// stop event.
import { Button, Group, Progress, Text } from '@mantine/core';
import { useState, type CSSProperties } from 'react';
import type { ObserveSubagent } from '../api/observeTypes';
import { DataTable } from '../components/DataTable';
import { CardTitle, FactCard, Facts } from '../components/FactCard';
import { Mono } from '../components/ui';
import { dash, fmt, seconds, sharePct, usd } from '../lib/format';
import { agentLabel, COST_NOTE, subagentFacts, subagentName, traceless } from './sessionsView';
import classes from './AgentSessions.module.css';

function AgentName({ a, startedBy }: { a: ObserveSubagent; startedBy: string | null }) {
  const id = a.id.slice(0, 8);
  const label = agentLabel(a);
  const text = (
    <Text component="span" size="sm" fw={a.main ? 600 : undefined}>
      {label}{' '}
      <Text span size="xs" c="dimmed" ff="monospace">
        {id}
      </Text>
    </Text>
  );
  const indent = { '--depth': a.depth ?? 1 } as CSSProperties;
  if (a.main) return text;
  return (
    <FactCard
      card={
        <>
          <CardTitle title={subagentName(a) ?? 'Subagent with no name recorded'} id={id} />
          <Facts rows={subagentFacts(a, startedBy)} />
        </>
      }
    >
      {(target) => (
        // Focusable, not a control: it has a card to read and nowhere to go.
        <div
          role="group"
          aria-label={`Subagent ${subagentName(a) ?? id}`}
          tabIndex={0}
          className={classes.branch}
          style={indent}
          {...target}
        >
          {text}
        </div>
      )}
    </FactCard>
  );
}

export function AgentTree({ all, cost }: { all: ObserveSubagent[]; cost: number | null }) {
  const [open, setOpen] = useState(false);
  const known = all.filter((a) => !traceless(a));
  const hidden = all.length - known.length;
  const rows = open ? all : known;
  const names = new Map(all.map((a) => [a.id, agentLabel(a)]));
  const share = (a: ObserveSubagent) => (cost && a.cost_usd != null ? a.cost_usd / cost : null);
  return (
    <>
      <DataTable<ObserveSubagent>
        rows={rows}
        rowKey={(a) => a.id}
        rowLabel={agentLabel}
        minWidth={860}
        columns={[
          {
            key: 'agent',
            header: 'agent',
            width: 320,
            render: (a) => (
              <AgentName a={a} startedBy={(a.parent && names.get(a.parent)) || null} />
            ),
          },
          { key: 'type', header: 'type', render: (a) => a.agent_type ?? dash },
          { key: 'model', header: 'model', render: (a) => <Mono dim>{a.model ?? dash}</Mono> },
          { key: 'tools', header: 'tools', num: true, render: (a) => fmt(a.tool_calls) },
          { key: 'took', header: 'took', num: true, render: (a) => seconds(a.duration_s) },
          {
            key: 'cost',
            header: 'own cost',
            num: true,
            title: `${COST_NOTE}, without what it started`,
            render: (a) => usd(a.cost_usd),
          },
          {
            key: 'share',
            header: 'share of the session',
            width: 150,
            render: (a) => {
              const part = share(a);
              return part === null ? (
                dash
              ) : (
                <Group gap={6} wrap="nowrap">
                  <Progress
                    value={100 * part}
                    color="var(--series-1)"
                    size="sm"
                    style={{ flex: 1 }}
                    aria-label={`${agentLabel(a)}: ${sharePct(part)} of the session's cost`}
                  />
                  <Text span size="xs" c="dimmed" className={classes.share}>
                    {sharePct(part)}
                  </Text>
                </Group>
              );
            },
          },
          {
            key: 'with',
            header: 'with subagents',
            num: true,
            title: `${COST_NOTE}, everything it started included`,
            render: (a) => (a.with_children?.subagents ? usd(a.with_children.cost_usd) : dash),
          },
        ]}
      />
      {hidden ? (
        <Group gap="xs" mt="sm">
          <Text size="xs" c="dimmed">
            {fmt(hidden)} left only a stop event: no name, tool call or cost.
          </Text>
          <Button
            size="compact-xs"
            variant="default"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? 'Hide them' : 'Show them'}
          </Button>
        </Group>
      ) : null}
    </>
  );
}
