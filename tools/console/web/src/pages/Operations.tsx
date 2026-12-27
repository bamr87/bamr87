// The console's allowlist (core.OPS): every operation it will run, grouped,
// each with its own page — description, parameters, the loops it belongs to,
// and the jobs it has run. Nothing outside this list can be run from here.
// What the list says about an operation is decided in opsView.ts.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import {
  Anchor,
  Badge,
  Box,
  Button,
  Checkbox,
  Chip,
  CloseButton,
  Group,
  Paper,
  SegmentedControl,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { IconSearch } from '@tabler/icons-react';
import { useCaps, useJobs, useOps, useStateDoc } from '../api/hooks';
import type { Job, Op } from '../api/types';
import { DataTable } from '../components/DataTable';
import { hasConsole } from '../api/backend';
import { Banner, Load, Mono, PageHeader, Section } from '../components/ui';
import { JobStatus } from '../jobs/JobStatus';
import { OpForm } from '../jobs/OpForm';
import { RunButton } from '../jobs/RunButton';
import { when } from '../lib/format';
import { to } from '../lib/links';
import {
  EFFECT,
  GROUPS,
  detailed,
  effectOf,
  lastRunText,
  lastRuns,
  listed,
  matches,
  ranAgo,
  recentRuns,
  settingsOf,
  summary,
  titleUnder,
  type Asks,
  type Filters,
  type Listed,
} from './opsView';
import classes from './Operations.module.css';
import u from '../styles/utils.module.css';

function EffectBadge({ op }: { op: Op }) {
  const effect = effectOf(op);
  if (effect === 'none') return null;
  const { label, color, says } = EFFECT[effect];
  return (
    <Tooltip label={says}>
      <Badge
        size="sm"
        color={color}
        variant="light"
        className={`${classes.whole} ${classes.effect}`}
      >
        {label}
      </Badge>
    </Tooltip>
  );
}

function OpCard({
  op,
  last,
  now,
  signedOut,
}: {
  op: Op;
  last?: Job;
  now: number;
  signedOut: boolean;
}) {
  const blocked = hasConsole() ? op.unavailable : null;
  return (
    <Paper p="sm" component={Link} to={to.op(op.id)} className={classes.card} data-op={op.id}>
      <Stack gap={4}>
        <Group justify="space-between" gap="xs" wrap="nowrap" align="flex-start">
          <Text size="sm" fw={600} miw={0} c={blocked ? 'dimmed' : undefined}>
            {titleUnder(op)}
          </Text>
          <EffectBadge op={op} />
        </Group>
        <Text size="xs" c="dimmed" lineClamp={2}>
          {summary(op.desc)}
        </Text>
        <Group gap="2px 8px">
          <Mono dim>{op.id}</Mono>
          {op.params.length ? (
            <Text size="xs" c="dimmed">
              {op.params.length} {op.params.length === 1 ? 'option' : 'options'}
            </Text>
          ) : null}
          {last ? (
            <Text size="xs" c={last.status === 'failed' ? 'var(--critical)' : 'dimmed'}>
              {lastRunText(last, now)}
            </Text>
          ) : null}
          {op.needs_token && signedOut ? (
            <Text size="xs" c="dimmed">
              needs GitHub sign-in
            </Text>
          ) : null}
          {blocked ? (
            <Tooltip label={blocked}>
              <Badge size="sm" variant="default" className={classes.whole}>
                not on this console
              </Badge>
            </Tooltip>
          ) : null}
        </Group>
      </Stack>
    </Paper>
  );
}

/** Every operation by title, a block to a topic: the whole list in about a screen. Resting on one says what it does. */
function Index({ groups }: { groups: Listed[] }) {
  return (
    <div className={classes.index} data-testid="ops-index">
      {groups.flatMap((g) =>
        g.topics.map((t) => (
          <Paper key={`${g.id}:${t.label}`} component="section" p="xs" className={classes.block}>
            <Title order={2} fz={14} px={6} mb={4}>
              {t.label ?? g.label}
              {t.label ? (
                <Text span size="xs" fw={400} c="dimmed">
                  {' '}
                  {g.label}
                </Text>
              ) : null}
            </Title>
            {t.ops.map((o) => {
              const blocked = hasConsole() ? o.unavailable : null;
              return (
                <Tooltip
                  key={o.id}
                  label={
                    blocked ? `${summary(o.desc)} Not on this console: ${blocked}` : summary(o.desc)
                  }
                  openDelay={400}
                  position="top-start"
                  events={{ hover: true, focus: true, touch: false }}
                >
                  <Link to={to.op(o.id)} className={classes.row} data-op={o.id}>
                    <Text span size="sm" miw={0} c={blocked ? 'dimmed' : undefined}>
                      {titleUnder(o)}
                    </Text>
                    <span className={classes.marks}>
                      {blocked ? (
                        <Text span size="xs" c="dimmed">
                          not here
                        </Text>
                      ) : null}
                      <EffectBadge op={o} />
                    </span>
                  </Link>
                </Tooltip>
              );
            })}
          </Paper>
        ))
      )}
    </div>
  );
}

/** What was run last, one press from running again: most visits are for one of these. */
function Recent({ runs, now }: { runs: { op: Op; job: Job }[]; now: number }) {
  return (
    <Section
      title="Recently run"
      mt="lg"
      actions={
        <Anchor component={Link} to={to.jobs()} size="sm">
          All jobs
        </Anchor>
      }
    >
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="xs" data-testid="ops-recent">
        {runs.map(({ op, job }) => {
          // Straight to a run only where nothing is asked; anything else opens its form as it was last filled in.
          const direct = !op.params.length && effectOf(op) === 'none';
          return (
            <Paper key={op.id} p="xs">
              <Group justify="space-between" wrap="nowrap" gap="xs">
                <Stack gap={4} miw={0}>
                  <Anchor component={Link} to={to.op(op.id)} size="sm" fw={600} lineClamp={2}>
                    {op.title}
                  </Anchor>
                  <Group gap={8} wrap="nowrap">
                    <JobStatus status={job.status} state={job.state} />
                    <Anchor
                      component={Link}
                      to={to.job(job.id)}
                      size="xs"
                      c="dimmed"
                      className={u.nowrap}
                    >
                      {ranAgo(job, now) ?? 'log'}
                    </Anchor>
                  </Group>
                </Stack>
                {direct ? (
                  <RunButton op={op.id} aria-label={`Run again: ${op.title}`}>
                    Run again
                  </RunButton>
                ) : (
                  <Button
                    size="xs"
                    variant="default"
                    component={Link}
                    to={to.op(op.id, settingsOf(job))}
                    className={classes.whole}
                    aria-label={`Set up again: ${op.title}`}
                  >
                    Set up…
                  </Button>
                )}
              </Group>
            </Paper>
          );
        })}
      </SimpleGrid>
    </Section>
  );
}

function Browse({ ops }: { ops: Op[] }) {
  const [sp, setSp] = useSearchParams();
  const local = hasConsole();
  const jobs = useJobs(local);
  const caps = useCaps();
  const list = useRef<HTMLDivElement>(null);
  const inUrl = sp.get('q') ?? '';
  const [text, setText] = useState(inUrl);
  const asked = sp.get('asks');
  const f: Filters = {
    q: text,
    group: sp.get('group') ?? '',
    asks: asked === 'yes' || asked === 'no' ? asked : 'all',
    runnable: sp.get('here') === '1',
  };
  const set = (key: string, value: string) =>
    setSp(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true }
    );
  // The box owns its text and the address follows once the typing pauses: a box that shows the address
  // instead drops every letter typed while the router is still moving.
  const written = useRef(inUrl);
  useEffect(() => {
    if (text === written.current) return undefined;
    const t = window.setTimeout(() => {
      written.current = text;
      set('q', text);
    }, 250);
    return () => window.clearTimeout(t);
  });
  useEffect(() => {
    if (inUrl === written.current) return;
    written.current = inUrl; // changed by a link or the back button
    setText(inUrl);
  }, [inUrl]);
  const clear = () => {
    written.current = '';
    setText('');
    setSp({}, { replace: true });
  };

  // A group chosen from far down the list starts at its top, not wherever the shorter page ends.
  const group = useRef(f.group);
  useEffect(() => {
    if (group.current === f.group) return;
    group.current = f.group;
    if ((list.current?.getBoundingClientRect().top ?? 0) < 0)
      list.current?.scrollIntoView({ block: 'start' });
  }, [f.group]);

  const now = Date.now();
  const last = useMemo(() => lastRuns(jobs.data ?? []), [jobs.data]);
  const recent = recentRuns(ops, last);
  const shown = ops.filter((o) => matches(o, f));
  // Each chip counts what choosing it would show.
  const elsewhere = ops.filter((o) => matches(o, { ...f, group: '' }));
  const blocked = local ? ops.filter((o) => o.unavailable).length : 0;
  const filtered = Boolean(f.q || f.group || f.asks !== 'all' || f.runnable);

  return (
    <>
      <Box className={classes.bar} data-testid="ops-filters">
        <Group gap="sm">
          <TextInput
            data-page-search
            className={classes.search}
            aria-label="Filter operations"
            leftSection={<IconSearch size={15} />}
            rightSection={
              f.q ? (
                <CloseButton
                  size="sm"
                  aria-label="Clear the text filter"
                  onClick={() => setText('')}
                />
              ) : null
            }
            placeholder="Filter operations…  ( / )"
            value={f.q}
            onChange={(e) => setText(e.currentTarget.value)}
          />
          <SegmentedControl
            size="xs"
            aria-label="What an operation asks before it runs"
            value={f.asks}
            onChange={(v) => set('asks', v === 'all' ? '' : (v as Asks))}
            data={[
              { value: 'all', label: 'Any' },
              { value: 'no', label: 'Runs without asking' },
              { value: 'yes', label: 'Asks first' },
            ]}
          />
          {blocked ? (
            <Checkbox
              size="xs"
              label={`Hide the ${blocked} that cannot run here`}
              checked={f.runnable}
              onChange={(e) => set('here', e.currentTarget.checked ? '1' : '')}
            />
          ) : null}
          <Text size="xs" c="dimmed" role="status" ml="auto">
            {shown.length === ops.length
              ? `${ops.length} operations`
              : `${shown.length} of ${ops.length} operations`}
            {detailed(f) ? '' : ' · pick a group to read what each one does'}
          </Text>
        </Group>
        <Chip.Group
          value={f.group || 'all'}
          onChange={(v) => set('group', v === 'all' ? '' : String(v))}
        >
          <Group gap={6} role="radiogroup" aria-label="Group">
            <Chip size="xs" variant="outline" value="all">
              All {elsewhere.length}
            </Chip>
            {GROUPS.map((g) => {
              const n = elsewhere.filter((o) => o.group === g.id).length;
              return (
                <Chip
                  key={g.id}
                  size="xs"
                  variant="outline"
                  value={g.id}
                  disabled={!n && f.group !== g.id}
                >
                  {g.label} {n}
                </Chip>
              );
            })}
          </Group>
        </Chip.Group>
      </Box>
      <div ref={list} className={classes.list}>
        {recent.length && !filtered ? <Recent runs={recent} now={now} /> : null}
        {shown.length && !detailed(f) ? (
          <Index groups={listed(shown)} />
        ) : shown.length ? (
          listed(shown).map((g) => (
            <Section
              key={g.id}
              mt="lg"
              title={
                <>
                  {g.label}{' '}
                  <Text span size="sm" fw={400} c="dimmed">
                    {g.says}
                  </Text>
                </>
              }
            >
              <Stack gap="md">
                {g.topics.map((t) => (
                  <div key={t.label ?? g.id}>
                    {t.label ? (
                      <Title order={3} fz={13} c="dimmed" mb={6}>
                        {t.label}
                      </Title>
                    ) : null}
                    <SimpleGrid cols={{ base: 1, md: 2 }} spacing="xs">
                      {t.ops.map((o) => (
                        <OpCard
                          key={o.id}
                          op={o}
                          last={last.get(o.id)}
                          now={now}
                          signedOut={caps.data?.gh_authenticated === false}
                        />
                      ))}
                    </SimpleGrid>
                  </div>
                ))}
              </Stack>
            </Section>
          ))
        ) : (
          <Stack align="flex-start" gap="xs" py="xl" data-testid="ops-none">
            <Text size="sm">
              No operation matches {f.q ? <>“{f.q}”</> : 'these filters'}
              {f.q && (f.group || f.asks !== 'all' || f.runnable)
                ? ' with the other filters on'
                : ''}
              .
            </Text>
            <Button size="xs" variant="default" onClick={clear}>
              Clear the filters
            </Button>
          </Stack>
        )}
      </div>
    </>
  );
}

export function Operations() {
  const ops = useOps();
  return (
    <>
      <PageHeader
        title="Operations"
        description="Every command this console can run, and the only ones. Whatever can write to GitHub, spend budget or delete data is marked and asks you first. Press : on any page to run one by name."
      />
      {!hasConsole() ? (
        <Banner tone="info" title="On the published page">
          Operations run the hub's tools in a working tree, so they need a console. One runs from here anyway: <Link to={to.op('dispatch')}>dispatching a control-plane workflow</Link> in GitHub Actions, with a GitHub token from the <Link to={to.connect()}>Connect</Link> page.
        </Banner>
      ) : null}
      <Load q={ops}>{(list) => <Browse ops={list} />}</Load>
    </>
  );
}

export function OperationPage() {
  const { id = '' } = useParams();
  const [sp] = useSearchParams();
  const navigate = useNavigate();
  const ops = useOps();
  const jobs = useJobs();
  const state = useStateDoc();
  const preset = useMemo(() => {
    try {
      return JSON.parse(sp.get('params') ?? '{}') as Record<string, unknown>;
    } catch {
      return {};
    }
  }, [sp]);
  return (
    <Load q={ops}>
      {(list) => {
        const o = list.find((x) => x.id === id);
        if (!o) return <Banner tone="warn" title="Not on the allowlist">No operation named {id}. <Anchor component={Link} to={to.ops()}>All operations</Anchor></Banner>;
        const loops = (state.data?.loops ?? []).filter((l) => l.local_ops.includes(o.id) || (o.id === 'loop-run' && (l.agent_steps?.length ?? 0) > 0));
        // Newest first — the API already sends that order; reversing it showed the oldest run on top.
        const at = (j: { started?: string | null; created?: string | null }) => j.started ?? j.created ?? '';
        const mine = (jobs.data ?? []).filter((j) => j.op === o.id).sort((a, b) => at(b).localeCompare(at(a)));
        return (
          <>
            <PageHeader
              crumbs={[{ label: 'Operations', to: to.ops() }, { label: o.title }]}
              title={o.title}
              badges={<><Badge variant="default">{o.group}</Badge>{o.remote_write ? <Badge color="yellow" variant="light">{o.confirm === 'spend' ? 'spends Claude budget unless rehearsed' : 'writes to GitHub with apply'}</Badge> : null}{o.needs_token ? <Badge variant="light">needs gh auth</Badge> : null}{o.exclusive ? <Badge variant="light" color="grape" title={o.exclusive === 'loop' ? 'one local run per loop at a time — a second run of the same loop is refused while this runs' : `one ${o.exclusive} writer at a time — a second is refused while this runs`}>{o.exclusive === 'loop' ? 'one per loop' : 'runs alone'}</Badge> : null}</>}
              description={o.desc}
            />
            <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="lg">
              <Paper p="md">
                <Title order={2} fz={14} mb="sm">
                  Run
                </Title>
                <OpForm op={o} preset={preset} onStarted={(jid) => navigate(to.job(jid))} />
              </Paper>
              <Stack gap="md">
                <Paper p="md">
                  <Title order={2} fz={14} mb={6}>
                    Part of
                  </Title>
                  {loops.length ? (
                    loops.map((l) => (
                      <div key={l.id}>
                        <Anchor component={Link} to={to.loop(l.id)} size="sm">
                          {l.title}
                        </Anchor>
                      </div>
                    ))
                  ) : (
                    <Text size="sm" c="dimmed">
                      No loop lists this as its local half.
                    </Text>
                  )}
                  <Text size="xs" c="dimmed" mt="sm">
                    id <Mono>{o.id}</Mono>
                  </Text>
                </Paper>
              </Stack>
            </SimpleGrid>
            <Section title={`Jobs of this operation (${mine.length})`}>
              <DataTable
                rows={mine}
                rowKey={(j) => j.id}
                href={(j) => to.job(j.id)}
                empty="Not run yet on this console (or its jobs were cleared)."
                columns={[
                  { key: 's', header: 'status', render: (j) => <JobStatus status={j.status} state={j.state} /> },
                  { key: 'p', header: 'params', render: (j) => <Mono dim>{JSON.stringify(j.params ?? {})}</Mono> },
                  { key: 't', header: 'started', render: (j) => <Text size="xs" c="dimmed">{when(j.started)}</Text> },
                  { key: 'e', header: 'exit', num: true, render: (j) => j.exit_code ?? '' },
                ]}
              />
            </Section>
          </>
        );
      }}
    </Load>
  );
}
