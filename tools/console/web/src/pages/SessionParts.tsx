// The pieces both Agent sessions pages draw: a session's tile and a subagent's, each with its card.
import { Group, Text } from '@mantine/core';
import { Link } from 'react-router';
import type { ObserveSession, ObserveSubagent, SessionState } from '../api/observeTypes';
import { CardTitle, FactCard, Facts } from '../components/FactCard';
import { Status } from '../components/ui';
import { fmt, seconds, usd } from '../lib/format';
import { to } from '../lib/links';
import { sessionFacts, stateLabel, stateTone, subagentFacts, subagentName } from './sessionsView';
import classes from './AgentSessions.module.css';

export function StatePill({ state }: { state: SessionState }) {
  return (
    <span className={classes.pill}>
      <Status tone={stateTone(state)}>{stateLabel(state)}</Status>
    </span>
  );
}

const some = (n: number, one: string, many = `${one}s`) =>
  n ? `${fmt(n)} ${n === 1 ? one : many}` : null;

export function SessionTile({ s }: { s: ObserveSession }) {
  const line = [
    some(s.tool_calls, 'tool call'),
    some(s.subagent_count, 'subagent'),
    some(s.failures, 'failure'),
    some(s.denials, 'denial'),
    s.usage_available && s.cost_usd !== null ? usd(s.cost_usd) : null,
  ]
    .filter(Boolean)
    .join(' · ');
  return (
    <FactCard
      card={
        <>
          <CardTitle title={s.title} id={s.id_short} />
          <Facts rows={sessionFacts(s)} />
        </>
      }
    >
      {(target) => (
        <Link to={to.agentSession(s.id)} className={classes.tile} data-state={s.state} {...target}>
          <Group gap={6} wrap="nowrap" justify="space-between">
            <StatePill state={s.state} />
            <Text span size="xs" c="dimmed">
              {seconds(s.time_in_state_s)}
            </Text>
          </Group>
          <Text component="span" size="sm" fw={550} lineClamp={2} className={classes.title}>
            {s.title}
          </Text>
          <Text component="span" size="xs" c="dimmed" truncate>
            <span className={classes.id}>{s.id_short}</span>
            {s.branch ? ` · ${s.branch}` : ''}
          </Text>
          {line ? (
            <Text component="span" size="xs">
              {line}
            </Text>
          ) : null}
        </Link>
      )}
    </FactCard>
  );
}

export function SubagentTile({ a, parentTitle }: { a: ObserveSubagent; parentTitle: string }) {
  const name = subagentName(a);
  const line = [
    a.tool_calls === null ? null : some(a.tool_calls, 'tool call'),
    a.cost_usd === null ? null : usd(a.cost_usd),
  ]
    .filter(Boolean)
    .join(' · ');
  const id = a.id.slice(0, 8);
  return (
    <FactCard
      card={
        <>
          <CardTitle title={name ?? 'Subagent with no name recorded'} id={id} />
          <Facts rows={subagentFacts(a, parentTitle)} />
        </>
      }
    >
      {(target) => (
        // Focusable, not a control: it has a card to read and nowhere to go.
        <div
          role="group"
          aria-label={`Subagent ${name ?? id}`}
          tabIndex={0}
          className={classes.tile}
          data-sub
          {...target}
        >
          <Text
            component="span"
            size="sm"
            fw={550}
            lineClamp={2}
            className={classes.title}
            c={name ? undefined : 'dimmed'}
          >
            {name ?? 'No name recorded'}
          </Text>
          <Text component="span" size="xs" c="dimmed" truncate>
            <span className={classes.id}>{id}</span>
            {a.agent_type ? ` · ${a.agent_type}` : ''}
            {a.model ? ` · ${a.model}` : ''}
          </Text>
          {line ? (
            <Text component="span" size="xs">
              {line}
            </Text>
          ) : null}
        </div>
      )}
    </FactCard>
  );
}
