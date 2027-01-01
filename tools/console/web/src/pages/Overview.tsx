// The front door, told as a story: a status strip (how healthy, how far from
// budget, what waits on the maintainer, how current the signals are), the two
// budgets with their direction, the harnesses against the standard, how work
// flows, the hub's own scorecard, when the AI crons can start, the attention
// queue grouped by lever, and one timeline of signal freshness. Each block dates
// the signal it reads, and a reading that is missing or old says so where its
// verdict would be (the rules are signals.ts).
import { useMemo, useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router';
import { Anchor, Badge, Button, Group, Paper, SegmentedControl, Skeleton, Stack, Text, Tooltip } from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { useDecisionCounts, useJobs, useNodes, useStateDoc } from '../api/hooks';
import { STATIC } from '../api/backend';
import type { Attention, Dict, HarnessRepo, HistoryPoint, ScheduleEntry, ScoreMetric, SourceMeta, StateDoc, Trend } from '../api/types';
import { HBars } from '../components/Charts';
import { DataTable } from '../components/DataTable';
import { Load, Meter, PageHeader, RepoLink, Section, Status, type Tone } from '../components/ui';
import { Bullet, Delta, FreshnessTimeline, HeatStrip, SegmentBar, Sparkline, type Segment } from '../components/Viz';
import { JobStatus } from '../jobs/JobStatus';
import { RunButton } from '../jobs/RunButton';
import { useRunner } from '../jobs/JobRunner';
import { age, cronDays, cronHours, fmt, usd } from '../lib/format';
import { SOURCE_HOME, to } from '../lib/links';
import u from '../styles/utils.module.css';
import { leverFor, leverKey } from './levers';
import {
  STALE_DAYS, asOf, attentionCount, budgetVerdict, dayCost, daysBetween, fleetHealth, healthInputs, inputState, judgedAgo, monthOf,
  nodeView, readingNote, readingsAtCap, recordedVerdict, scanLabel, scheduleStates, signalVerdict, sweepGap, wireVerdict, type BudgetVerdict,
} from './signals';

/** A finding's severity band: the number stays in a tooltip; the band is what a row shows. */
const band = (sev: number): Tone => (sev >= 80 ? 'crit' : sev >= 60 ? 'warn' : 'info');
const BAND_LABEL: Record<Tone, string> = { crit: 'critical', warn: 'warning', info: 'advisory', good: 'ok' };
/** A finding's identity across sorts and groups (the index in a row key is not one). */
const sig = (a: Attention) => `${a.kind}:${a.repo ?? 'fleet'}:${a.summary}`;

export function AttentionTable({ rows, showRepo = true, dense = false }: { rows: Attention[]; showRepo?: boolean; dense?: boolean }) {
  const { runOp } = useRunner();
  const navigate = useNavigate();
  // The job a row's lever started, by finding, so its outcome shows in the row; the list is polled while one is tracked.
  const [started, setStarted] = useState<Record<string, string>>({});
  const jobs = useJobs(Object.keys(started).length > 0);
  const act = async (a: Attention) => {
    const l = leverFor(a);
    if (!l) return;
    if (!l.op) {
      if (l.page) navigate(l.page);
      return;
    }
    const job = await runOp(l.op, l.params ?? {});
    if (job) setStarted((m) => ({ ...m, [sig(a)]: job.id }));
  };
  return (
    <DataTable
      rows={rows}
      keys
      dense={dense}
      rowKey={(a, i) => `${a.kind}:${a.repo ?? 'fleet'}:${i}`}
      rowLabel={(a) => `${BAND_LABEL[band(a.severity)]} · ${a.kind} · ${a.repo ?? 'fleet'}: ${a.summary}`}
      tone={(a) => (a.severity >= 80 ? 'crit' : a.severity >= 60 ? 'warn' : undefined)}
      href={(a) => (a.repo ? to.project(a.repo) : leverFor(a)?.page)}
      initialSort={{ key: 'sev', desc: true }}
      empty={<Status tone="good">no findings in this scan</Status>}
      columns={[
        {
          key: 'sev', header: 'sev', sort: (a) => a.severity, width: 104, render: (a) => (
            <Tooltip label={`severity ${a.severity} of 100`}>
              <span className={u.inlineBlock}><Status tone={band(a.severity)}>{BAND_LABEL[band(a.severity)]}</Status></span>
            </Tooltip>
          ),
        },
        { key: 'kind', header: 'kind', sort: (a) => a.kind, render: (a) => <Text span ff="monospace" fz={12.5} className={u.nowrap}>{a.kind}</Text> },
        ...(showRepo ? [{ key: 'repo', header: 'repo', sort: (a: Attention) => a.repo ?? '', render: (a: Attention) => <RepoLink name={a.repo} /> }] : []),
        { key: 'summary', header: 'finding', render: (a) => <Text size="sm">{a.summary}</Text> },
        { key: 'lever', header: 'lever', render: (a) => <Text size="xs" c="dimmed">{a.action}</Text> },
        {
          key: 'act', header: '', render: (a) => {
            const l = leverFor(a);
            if (!l) return null;
            const id = started[sig(a)];
            const job = id ? jobs.data?.find((j) => j.id === id) : undefined;
            return (
              <Group gap={6} wrap="wrap" justify="flex-end">
                {id ? (
                  <Anchor component={Link} to={to.job(id)} underline="never" aria-label="the job this lever started">
                    <JobStatus status={job?.status ?? 'queued'} state={job?.state} />
                  </Anchor>
                ) : null}
                <Button size="compact-xs" variant="light" onClick={() => void act(a)}>{l.label}</Button>
              </Group>
            );
          },
        },
      ]}
    />
  );
}

/** The queue by lever: five rows that share one button become one group with the button once, strongest group first. */
function AttentionByLever({ rows }: { rows: Attention[] }) {
  const groups = useMemo(() => {
    const m = new Map<string, Attention[]>();
    for (const a of rows) m.set(leverKey(a), [...(m.get(leverKey(a)) ?? []), a]);
    return [...m.entries()]
      .map(([key, items]) => ({ key, items, top: Math.max(...items.map((a) => a.severity)), lever: leverFor(items[0]) }))
      .sort((x, y) => y.top - x.top || y.items.length - x.items.length);
  }, [rows]);
  if (!rows.length) return <Status tone="good">no findings in this scan</Status>;
  return (
    <Stack gap="sm">
      {groups.map((g) => (
        <Paper key={g.key} p="sm" data-lever-group>
          <Group gap="xs" wrap="wrap" mb={6}>
            <Status tone={band(g.top)}>{BAND_LABEL[band(g.top)]}</Status>
            <Text size="sm" fw={600}>{g.lever?.label ?? `By hand: ${g.items[0].kind}`}</Text>
            <Text size="xs" c="dimmed">
              {g.items.length === 1 ? '1 finding' : `${g.items.length} findings`}
              {g.lever?.op ? ' · check the next scan for results' : g.lever?.page ? ' · review together' : " · manual review"}
            </Text>
          </Group>
          <AttentionTable rows={g.items} dense />
        </Paper>
      ))}
    </Stack>
  );
}

/** The generator keeps the strongest `attention_max` findings, so the list can be shorter than the count. */
const attentionCap = (s: StateDoc) => Number((s.contract.harnesses as Dict<unknown> | undefined)?.attention_max ?? 20) || 20;
const countAttention = (s: StateDoc) => attentionCount(s.harnesses?.attention?.length, s.harnesses?.totals?.attention_total, attentionCap(s));

function AttentionQueue({ s }: { s: StateDoc }) {
  const [view, setView] = useState<'lever' | 'flat'>('lever');
  const rows = s.harnesses?.attention;
  const count = countAttention(s);
  return (
    <Section
      title="Attention queue"
      description={`${count.partial ? `The ${rows?.length ?? 0} strongest of ${count.headline} findings` : 'The findings'}. Groups share a suggested action. Check each result after the next scan.`}
      actions={<SegmentedControl size="xs" value={view} onChange={(v) => setView(v as 'lever' | 'flat')} data={[{ label: 'By lever', value: 'lever' }, { label: 'Flat', value: 'flat' }]} />}
    >
      {!rows ? <Text size="sm" c="dimmed">This snapshot has no attention list: the harness inventory is missing.</Text>
        : view === 'lever' ? <AttentionByLever rows={rows} /> : <AttentionTable rows={rows} />}
    </Section>
  );
}

const Big = ({ children }: { children: ReactNode }) => <Text fz={26} fw={600} lh={1.1}>{children}</Text>;
const Small = ({ children }: { children: ReactNode }) => <Text span size="xs" c="dimmed" fw={400}>{children}</Text>;
const minutes = (v: unknown) => (v == null || v === '' ? '—' : `${fmt(v, 0)} min`);

/** Which reading a block shows, and how old it is; coloured once it is too old to pass for today's. */
const AsOf = ({ what, meta }: { what: string; meta?: SourceMeta }) => (
  <Text size="xs" c={inputState(meta) === 'current' ? 'dimmed' : 'var(--warning)'}>{what}: {asOf(meta)}</Text>
);

/** Whose repos the triage scores. */
const triageScope = (s: StateDoc) => (s.triage.owners?.length ? `repos owned by ${s.triage.owners.join(', ')}` : 'owners not recorded');

/** One cell of the status strip: a title with a page behind it is the link (never the whole tile, whose body holds links of its own). */
function Cell({ title, href, anchor, pill, children }: { title: string; href?: string; anchor?: string; pill?: ReactNode; children: ReactNode }) {
  const label = href
    ? <Anchor component={Link} to={href} size="sm" fw={600}>{title}</Anchor>
    : anchor ? <Anchor href={anchor} size="sm" fw={600}>{title}</Anchor> : <Text size="sm" fw={600}>{title}</Text>;
  return (
    <Paper p="md" data-cell={title}>
      <Stack gap={6}>
        <Group justify="space-between" gap={6} wrap="wrap">{label}{pill}</Group>
        {children}
      </Stack>
    </Paper>
  );
}

function BudgetLine({ label, trend, format, verdict, meta }: {
  label: string; trend: Trend; format: (v: unknown) => string; verdict: BudgetVerdict; meta?: SourceMeta;
}) {
  const why = recordedVerdict(verdict, meta) ?? (meta?.present ? verdict.why : null);
  return (
    <div>
      <Group gap={6} wrap="wrap" justify="space-between">
        <Text size="sm">
          <Text span fw={600} c={verdict.state === 'over' ? 'var(--critical)' : undefined}>{format(trend.projected_monthly)}</Text>
          {' '}<Text span size="xs" c="dimmed">{label} · ceiling {format(trend.budget_monthly)}</Text>
        </Text>
        <Delta pct={trend.wow_delta_pct} better="down" />
      </Group>
      <Text size="xs" c={verdict.state === 'unknown' ? 'var(--warning)' : 'dimmed'}>usage data: {asOf(meta)}{why ? ` · ${why}` : ''}</Text>
    </div>
  );
}

const DECISION_KIND: Record<string, string> = { needs_amr: 'needs Amr', ratification: 'awaiting ratification', dependabot: 'Dependabot', ready_to_merge: 'flagged ready' };

/** What waits on the maintainer: the decision index's counts, read on a console; the published page never carries them. */
function Decisions() {
  const q = useDecisionCounts();
  const d = q.data;
  const stale = d ? d.status !== 'fresh' : false;
  const pill = STATIC ? <Status tone="info">console</Status>
    : q.isError ? <Status tone="warn">index unavailable</Status>
      : d ? <Status tone={stale ? 'warn' : d.total ? 'info' : 'good'}>{d.status}</Status> : null;
  const read = d?.age_s == null ? 'index age unknown' : `index read ${d.age_s < 3600 ? `${Math.round(d.age_s / 60)} min` : `${(d.age_s / 3600).toFixed(1)} h`} ago`;
  return (
    <Cell title="Waiting on you" pill={pill}>
      {STATIC ? <Text size="sm" c="dimmed">The decision index is read on a console with the operator's token; the published page never carries it.</Text>
        : q.isError ? <Text size="sm" c="dimmed">{(q.error as Error).message}</Text>
          : !d ? <Skeleton h={30} />
            : d.status === 'unavailable' ? <Text size="sm" c="dimmed">No decision index on this console yet: <code>tools/dash decisions refresh</code> builds it from GitHub.</Text>
            : (
              <>
                <Big>{fmt(d.total, 0)} <Small>issues and pull requests</Small></Big>
                <Group gap={4} wrap="wrap">
                  {Object.entries(d.counts).map(([k, v]) => <Badge key={k} variant="light" size="sm" color={v ? undefined : 'gray'}>{DECISION_KIND[k] ?? k} {v}</Badge>)}
                </Group>
                <Text size="xs" c="dimmed">groups can overlap · {read}{d.warnings?.length ? ` · ${d.warnings.length} caveat(s)` : ''}</Text>
              </>
            )}
      <Anchor component={Link} to={to.prs()} size="xs">PR queue (pull requests only)</Anchor>
    </Cell>
  );
}

function StatusStrip({ s, points }: { s: StateDoc; points: HistoryPoint[] }) {
  const hr = s.harnesses ?? {};
  const attention = hr.attention;
  const tri = s.triage.totals ?? {};
  const health = fleetHealth(s.triage);
  const triageCurrent = inputState(s.sources.fleet_triage) === 'current';
  const cap = attentionCap(s);
  const found = countAttention(s);
  const counts = { crit: 0, warn: 0, info: 0 };
  const levers = new Map<string, number>();
  for (const a of attention ?? []) {
    const b = band(a.severity);
    if (b !== 'good') counts[b] += 1;
    levers.set(leverKey(a), (levers.get(leverKey(a)) ?? 0) + 1);
  }
  const biggest = Math.max(0, ...[...levers.values()]);
  const full = found.partial ? readingsAtCap(points, cap) : null;
  const ai = hr.trends?.ai_cost_usd ?? {};
  const mins = hr.trends?.actions_minutes ?? {};
  const aiVerdict = budgetVerdict(ai, s.sources.ai_usage, s.generated_at);
  const minsVerdict = budgetVerdict(mins, s.sources.actions_usage, s.generated_at);
  const over = [aiVerdict, minsVerdict].filter((v) => v.state === 'over').length;
  const unknown = [aiVerdict, minsVerdict].filter((v) => v.state === 'unknown').length;
  const budgetPill = [over ? `${over} over` : '', unknown ? `${unknown} unknown` : ''].filter(Boolean).join(' · ') || 'within';
  const inputs = signalVerdict(s.sources, SOURCE_HOME);
  const inputsPill = inputs.missing.length ? `${inputs.missing.length} missing` : inputs.stale.length ? `${inputs.stale.length} stale` : inputs.undated.length ? 'undated' : inputs.regenerated ? 'fresh' : 'no stamps';
  const healthTone: Tone = health.tone === 'info' || triageCurrent ? health.tone : 'warn';
  const healthSegs: Segment[] = [
    { key: 'red', label: 'red', value: health.red ?? 0, tone: 'crit', href: to.inbox() },
    { key: 'amber', label: 'amber', value: health.amber ?? 0, tone: 'warn', href: to.projects() },
    { key: 'green', label: 'green', value: health.green ?? 0, tone: 'good', href: to.projects() },
  ];
  const sevSegs: Segment[] = [
    { key: 'crit', label: 'critical', value: counts.crit, tone: 'crit' },
    { key: 'warn', label: 'warning', value: counts.warn, tone: 'warn' },
    { key: 'info', label: 'advisory', value: counts.info, tone: 'info' },
  ];
  const shown = found.partial ? ' shown' : '';
  // The inventory can be rebuilt today from an older scan, so the findings are as old as the scan.
  const scanCurrent = (daysBetween(hr.scan?.scanned_at, s.generated_at) ?? Infinity) <= STALE_DAYS;
  const attentionPill = !attention ? <Status tone="info">unknown</Status>
    : counts.crit ? <Status tone="crit">{counts.crit} critical{shown}</Status>
      : counts.warn ? <Status tone="warn">{counts.warn} warning{shown}</Status>
        : attention.length ? <Status tone="info">advisory only</Status>
          : <Status tone={scanCurrent ? 'good' : 'info'}>no findings</Status>;
  return (
    <SimpleGrid cols={{ base: 1, xs: 2, lg: 5 }} spacing="md" data-status-strip>
      <Cell title="Fleet health" href={to.projects()} pill={<Status tone={healthTone}>{health.label}</Status>}>
        <Big>{fmt(health.green, 0)} <Small>of {fmt(health.scored, 0)} scored repos green</Small></Big>
        {health.green != null ? <SegmentBar segments={healthSegs} label="scored repos by health" />
          : <Text size="xs" c="dimmed">{fmt(health.red, 0)} red · {fmt(health.amber, 0)} amber · this snapshot gives no green count</Text>}
        <Text size="xs" c="dimmed">{fmt(health.unscored, 0)} unscored · {triageScope(s)} scored</Text>
        <Text size="xs" c="dimmed">{fmt(tri.failing_workflows, 0)} standing failures · {fmt(tri.prs_ci_failing, 0)} non-draft PRs with CI red</Text>
        <AsOf what="triage" meta={s.sources.fleet_triage} />
      </Cell>
      <Cell title="Attention" anchor="#attention" pill={attentionPill}>
        <Big>{found.headline} <Small>findings{found.partial ? `, ${attention?.length ?? 0} shown` : ''}</Small></Big>
        {attention ? (
          <>
            <SegmentBar segments={sevSegs} label={found.partial ? 'shown findings by severity' : 'findings by severity'} />
            <Text size="xs" c="dimmed">
              {levers.size} action groups · largest group {biggest}{found.partial ? ' shown' : ''}
              {full ? ` · at the ${cap} limit in ${full.n} snapshots, ${full.n === 1 ? full.to : `${full.from} to ${full.to}`}` : ''}
            </Text>
          </>
        ) : null}
        <Text size="xs" c={scanCurrent ? 'dimmed' : 'var(--warning)'}>{scanLabel(hr, s.generated_at)}</Text>
      </Cell>
      <Cell title="Budgets" href={to.costs()} pill={<Status tone={over ? 'crit' : unknown ? 'info' : 'good'}>{budgetPill}</Status>}>
        <BudgetLine label="Claude" trend={ai} format={usd} verdict={aiVerdict} meta={s.sources.ai_usage} />
        <BudgetLine label="Actions" trend={mins} format={minutes} verdict={minsVerdict} meta={s.sources.actions_usage} />
        <Text size="xs" c="dimmed">projected month against the ceilings in fleet.yml</Text>
      </Cell>
      <Decisions />
      <Cell title="Signals" anchor="#freshness" pill={<Status tone={inputs.tone}>{inputsPill}</Status>}>
        {inputs.stale.length ? (
          <>
            <Big>{age(inputs.stale[0].age)} <Small>old: {inputs.stale.length} of {inputs.regenerated} regenerated signals</Small></Big>
            <Text size="xs" data-testid="signals-stale">{inputs.stale.map((x) => x.key).join(', ')}</Text>
          </>
        ) : (
          <Big>{inputs.regenerated ? fmt(inputs.fresh, 0) : '—'} <Small>{inputs.regenerated ? `of ${fmt(inputs.regenerated, 0)} regenerated within a day` : 'no dated signals'}</Small></Big>
        )}
        <Text size="xs" c="dimmed">
          {inputs.missing.length ? `missing: ${inputs.missing.join(', ')} · ` : ''}
          {inputs.undated.length ? `undated: ${inputs.undated.join(', ')} · ` : ''}
          {inputs.handKept.length ? `kept by hand: ${inputs.handKept.map((x) => `${x.key} ${age(x.age)}`).join(', ')} · ` : ''}
          snapshot {s.generated_at}
        </Text>
      </Cell>
    </SimpleGrid>
  );
}

/** Where hub workloads run, in one line (the Nodes page in full): each node's
 * state (signals.ts nodeView, which tells disabled deployment, no answer and an
 * unavailable engine apart) and the placement-drift count. The published page probes nothing, so
 * it says drift is read on a console; a console that could read no node's
 * containers says it is not read. Neither shows a zero it never measured. */
function NodesLine() {
  const q = useNodes();
  const d = q.data;
  if (!d) return null;
  const tone = d.problems.length ? 'crit' : d.drift == null ? 'info' : d.drift.length ? 'warn' : 'good';
  const drift = d.drift != null ? `${d.drift.length} service(s)` : d.probed ? 'not read' : 'read on a console';
  return (
    <Paper p="sm" mt="md">
      <Group justify="space-between" wrap="wrap" gap="xs">
        <Group gap="xs" wrap="wrap">
          <Anchor component={Link} to={to.nodes()} fw={600} size="sm">Nodes</Anchor>
          {d.nodes.map((n) => {
            const v = nodeView(n);
            return (
              <Text key={n.name} size="sm" title={v.title} c={v.tone === 'warn' ? 'var(--warning)' : v.tone === 'good' ? undefined : 'dimmed'}>
                {n.name} <Text span size="xs" c="dimmed">{n.role} · {v.label}</Text>
              </Text>
            );
          })}
        </Group>
        <Status tone={tone}>placement drift: {drift}{d.problems.length ? ` · ${d.problems.length} problem(s)` : ''}</Status>
      </Group>
    </Paper>
  );
}

function BudgetCard({ title, trend, verdict, meta, gap, format, days, sub }: {
  title: string; trend: Trend; verdict: BudgetVerdict; meta?: SourceMeta; gap: string | null; format: (v: unknown) => string;
  /** One reading per day; a day with no figure is left out of the line. */
  days: { day: string; value: number | null }[]; sub: string;
}) {
  const over = verdict.state === 'over';
  const recorded = recordedVerdict(verdict, meta);
  const daily = days.flatMap((d) => (d.value == null ? [] : [{ day: d.day, value: d.value }]));
  return (
    <Paper p="md" data-budget={title}>
      <Stack gap={6}>
        <Group justify="space-between" gap={6} wrap="nowrap">
          <Anchor component={Link} to={to.costs()} size="sm" fw={600}>{title}</Anchor>
          <Status tone={over ? 'crit' : verdict.state === 'within' ? 'good' : 'info'}>{verdict.state === 'unknown' ? 'unknown' : `${verdict.state} ceiling`}</Status>
        </Group>
        {verdict.why ? <Text size="xs" c="var(--warning)">Status unknown: {verdict.why}{recorded ? `. It was ${recorded}` : ''}.</Text> : null}
        <Group gap={8} align="baseline" wrap="wrap">
          <Text fz={26} fw={600} lh={1.1} c={over ? 'var(--critical)' : undefined}>{format(trend.projected_monthly)}</Text>
          <Text size="xs" c="dimmed">projected for {monthOf(meta?.generated_at) ?? 'an unknown month'} · ceiling {format(trend.budget_monthly)}</Text>
        </Group>
        {trend.projected_monthly != null && trend.budget_monthly
          ? <Meter value={trend.projected_monthly} cap={trend.budget_monthly} tone={verdict.state === 'unknown' ? 'info' : undefined} /> : null}
        <Group gap="sm" wrap="wrap">
          <Delta pct={trend.wow_delta_pct} better="down" />
          <Text size="xs" c="dimmed">last 7 days {format(trend.last7)} · prior 7 days {format(trend.prior7)}</Text>
        </Group>
        <Sparkline values={daily.map((d) => d.value)} labels={daily.map((d) => d.day)} label={`${title} by day`} format={(v) => format(v)} />
        <Text size="xs" c="dimmed">{sub}</Text>
        <AsOf what="usage data" meta={meta} />
        {gap ? <Text size="xs" c="var(--warning)">{gap}</Text> : null}
      </Stack>
    </Paper>
  );
}

function Budgets({ s }: { s: StateDoc }) {
  const ai = s.harnesses?.trends?.ai_cost_usd ?? {};
  const mins = s.harnesses?.trends?.actions_minutes ?? {};
  const aiDays = s.usage.ai?.by_day ?? [];
  const acDays = s.usage.actions?.by_day ?? [];
  const { ai_usage: aiMeta, actions_usage: minsMeta } = s.sources;
  const aiSub = ai.measured_total != null
    ? `measured ${usd(ai.measured_total)} · estimated ${usd(ai.estimated_total)} (${fmt(ai.estimated_share_pct)}% of the window) · API-equivalent (estimate)`
    : 'API-equivalent (estimate)';
  // The generator compares the projected month with what the month before was billed (harness_registry.py _apply_billing).
  const mom = mins.mom_delta_pct == null ? '' : ` · projection ${mins.mom_delta_pct > 0 ? '+' : ''}${fmt(mins.mom_delta_pct)}% against the month before`;
  const minsSub = mins.billed_this_month != null
    ? `billing meter: ${minutes(mins.billed_this_month)} so far in ${monthOf(minsMeta?.generated_at) ?? 'an unknown month'} · ${minutes(mins.billed_previous_month)} in the month before${mom} · the daily line shows job minutes`
    : `source: ${mins.source === 'proxy' ? 'job-minute estimate' : mins.source ?? 'runs'}`;
  return (
    <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
      <BudgetCard title="Claude spend" trend={ai} verdict={budgetVerdict(ai, aiMeta, s.generated_at)} meta={aiMeta} gap={sweepGap(s.usage.ai)}
        format={usd} days={aiDays.map((d) => ({ day: d.day, value: dayCost(d) }))} sub={aiSub} />
      <BudgetCard title="Actions minutes" trend={mins} verdict={budgetVerdict(mins, minsMeta, s.generated_at)} meta={minsMeta} gap={sweepGap(s.usage.actions)}
        format={minutes} days={acDays.map((d) => ({ day: d.date, value: d.total_min ?? null }))} sub={minsSub} />
    </SimpleGrid>
  );
}

/** The controls graded harnesses miss, counted from the repos when the catalog has no index. */
function missingFromRepos(repos: HarnessRepo[] | undefined): Dict<number> {
  const out: Dict<number> = {};
  for (const r of repos ?? []) for (const h of r.harnesses ?? []) for (const m of h.standard?.missing ?? []) out[m] = (out[m] ?? 0) + 1;
  return out;
}

function Harnesses({ s, points }: { s: StateDoc; points: HistoryPoint[] }) {
  const hr = s.harnesses ?? {};
  const t = hr.totals ?? {};
  const cat = hr.catalog ?? {};
  const tp = hr.throughput ?? {};
  const graded = cat.graded ?? t.harnesses_graded ?? null;
  const conformant = cat.conformant ?? t.harnesses_conformant ?? null;
  const retired = cat.retired ?? t.harnesses_retired;
  const dormant = cat.dormant ?? t.harnesses_dormant;
  // The catalog counts live harnesses (dormant ones, in archived repos, are outside it); graded = live with a verdict.
  const ungraded = Math.max(0, (cat.harnesses ?? graded ?? 0) - (graded ?? 0));
  const segs: Segment[] = graded == null || conformant == null ? [] : [
    { key: 'ok', label: 'conformant', value: conformant, tone: 'good', href: to.harnesses() },
    { key: 'off', label: 'off the standard', value: Math.max(0, graded - conformant), tone: 'warn', href: to.harnesses('gaps') },
    { key: 'ungraded', label: 'not graded', value: ungraded, tone: 'muted', hint: 'live, but without a verdict against the standard' },
  ];
  const outside = `${fmt(retired, 0)} in retired projects (lever: retire), ${fmt(dormant, 0)} of them dormant: the repo is archived and they cannot run`;
  const missing = Object.entries(cat.missing_by_control ?? missingFromRepos(hr.repos))
    .filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([control, n]) => ({ control, n }));
  const series = points.filter((p) => p.harnesses_conformant != null);
  const sched = tp.est_scheduled_ai_per_day ?? null;
  const observed = tp.observed_ai_runs_per_day ?? null;
  const cap = tp.cap_fleet ?? null;
  const overCap = sched == null || cap == null ? null : sched > cap;
  const states = scheduleStates(tp);
  const baseTotal = t.baseline_ok == null || t.baseline_gaps == null ? null : t.baseline_ok + t.baseline_gaps;
  const share = graded && conformant != null ? Math.round((100 * conformant) / graded) : null;
  return (
    <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
      <Paper p="md">
        <Stack gap={6}>
          <Group justify="space-between" gap={6} wrap="nowrap">
            <Anchor component={Link} to={to.harnesses()} size="sm" fw={600}>Against the standard</Anchor>
            <Status tone={share == null ? 'info' : share === 100 ? 'good' : 'warn'}>{share == null ? 'none graded' : `${share}% conformant`}</Status>
          </Group>
          <Big>{fmt(conformant, 0)} <Small>of {fmt(graded, 0)} harnesses meet it</Small></Big>
          {segs.length ? <SegmentBar segments={segs} label="harnesses against the standard" /> : null}
          {series.length >= 2
            ? <Sparkline values={series.map((p) => p.harnesses_conformant ?? 0)} labels={series.map((p) => p.at)} label="conformant harnesses by dated reading" format={(v) => fmt(v, 0)} height={32} />
            : null}
          <Text size="xs" c="dimmed">baseline seeded in {fmt(t.baseline_ok, 0)} of {fmt(baseTotal, 0)} repos · {fmt(t.kit_upgradeable, 0)} machine seeds upgradeable · {outside}</Text>
        </Stack>
      </Paper>
      <Paper p="md">
        <Stack gap={6}>
          <Anchor component={Link} to={to.harnesses('gaps')} size="sm" fw={600}>Most-missed controls</Anchor>
          {cat.missing_by_control || hr.repos ? <HBars rows={missing} label="control" value="n" />
            : <Text size="sm" c="dimmed">this snapshot has no grading</Text>}
          <Text size="xs" c="dimmed">graded harnesses missing each control; one harness can miss several</Text>
        </Stack>
      </Paper>
      <Paper p="md">
        <Stack gap={6}>
          <Group justify="space-between" gap={6} wrap="wrap">
            <Anchor component={Link} to={to.schedules()} size="sm" fw={600}>AI runs per day</Anchor>
            <Status tone={overCap == null ? 'info' : overCap ? 'crit' : 'good'}>{overCap == null ? 'unknown' : overCap ? 'schedule over the cap' : 'schedule within the cap'}</Status>
          </Group>
          {sched != null
            ? <Bullet label="scheduled (estimate)" value={sched} max={Math.max(sched, cap ?? 0) * 1.1 || 1} threshold={cap} tone={overCap ? 'crit' : 'info'} format={(v) => fmt(v)} />
            : <Text size="sm" c="dimmed">no schedule estimate in this snapshot</Text>}
          {/* Every trigger, so the schedule's cap is no scale for it: a value with no track and no tick. */}
          {observed != null
            ? <Bullet label="observed, all triggers" value={observed} max={0} format={(v) => fmt(v)} />
            : <Text size="sm" c="dimmed">no observed runs in this snapshot</Text>}
          <Text size="xs" c="dimmed">
            The cap is {fmt(cap, 0)} scheduled runs a day. The observed figure includes pushes, pull requests, mentions and crons,
            averaged over {fmt(s.usage.ai?.window_days, 0)} days of AI usage through {asOf(s.sources.ai_usage)}.
          </Text>
          <Text size="xs" c="dimmed">
            {fmt(t.scheduled_agents, 0)} scheduled agents, including disabled workflows · {fmt(t.scheduled_switched, 0)} have a kill switch ·
            {' '}{states ? `Actions inventory (${asOf(s.sources.actions_usage)}): ${states}` : 'live state not in this scan'} · {fmt(tp.hour_collisions?.length, 0)} crowded UTC hours
          </Text>
        </Stack>
      </Paper>
    </SimpleGrid>
  );
}

function Flow({ s }: { s: StateDoc }) {
  const pipe = (s.pipeline.totals ?? {}) as Record<string, unknown>;
  const stages = (pipe.stages ?? {}) as Record<string, number>;
  const order = ['intake', 'ready', 'in-pr', 'blocked', 'done'];
  const rows = [...order.filter((k) => k in stages), ...Object.keys(stages).filter((k) => !order.includes(k) && k !== 'hold')]
    .map((k) => ({ stage: k, n: stages[k] ?? 0 }));
  const tri = s.triage.totals ?? {};
  const prs = tri.open_prs ?? null;
  const drafts = tri.draft_prs ?? null;
  const ciRed = tri.prs_ci_failing ?? null;
  const triageCurrent = inputState(s.sources.fleet_triage) === 'current';
  // No links from these counts: the PR queue reads other owners at another time, so it would answer with other numbers.
  const prSegs: Segment[] = prs == null || drafts == null ? [] : [
    { key: 'open', label: 'non-drafts', value: Math.max(0, prs - drafts), tone: 'info' },
    { key: 'draft', label: 'drafts', value: drafts, tone: 'muted' },
  ];
  const queued = ['intake', 'implement', 'complete'].map((k) => `${k} ${fmt(pipe[`queued_${k}`], 0)}`).join(' · ');
  return (
    <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
      <Paper p="md">
        <Stack gap={6}>
          <Group justify="space-between" gap={6} wrap="nowrap">
            <Anchor component={Link} to={to.loop('issue_pipeline')} size="sm" fw={600}>Issue pipeline</Anchor>
            <Text size="xs" c="dimmed">{fmt(pipe.pipeline_prs, 0)} agent PRs open</Text>
          </Group>
          {rows.length ? <HBars rows={rows} label="stage" value="n" /> : <Text size="sm" c="dimmed">no stages in this snapshot</Text>}
          <Text size="xs" c="dimmed">on hold {fmt(stages.hold, 0)} · queued for the next run: {queued}</Text>
          <Text size="xs" c="dimmed">{fmt(pipe.open_issues, 0)} open issues across {fmt(s.pipeline.repos_scanned, 0)} pipeline repositories, excluding archived and external repositories</Text>
          <AsOf what="pipeline" meta={s.sources.issue_pipeline} />
        </Stack>
      </Paper>
      <Paper p="md">
        <Stack gap={6}>
          <Group justify="space-between" gap={6} wrap="wrap">
            <Text size="sm" fw={600}>Pull requests and issues</Text>
            <Status tone={ciRed == null ? 'info' : ciRed ? 'warn' : triageCurrent ? 'good' : 'info'} title="read on the most recently updated non-draft pull requests of each repo">
              {ciRed == null ? 'CI unknown' : `${fmt(ciRed, 0)} non-drafts with CI red`}
            </Status>
          </Group>
          <Big>{fmt(prs, 0)} <Small>pull requests open at the last triage</Small></Big>
          {prSegs.length ? <SegmentBar segments={prSegs} label="open pull requests" /> : null}
          <Text size="xs" c="dimmed">{fmt(tri.dependabot_prs, 0)} Dependabot · {fmt(tri.stale_prs, 0)} stale</Text>
          <Text size="sm" mt={4}>
            <Text span fw={600}>{fmt(tri.open_issues, 0)}</Text>
            {' '}<Text span size="xs" c="dimmed">issues open · {fmt(tri.open_bugs, 0)} bugs · {fmt(tri.stale_issues, 0)} stale ·</Text>
            {' '}<Anchor component={Link} to={to.inbox()} size="xs">inbox</Anchor>
          </Text>
          <Text size="xs" c="dimmed">
            scope: {triageScope(s)} · the <Anchor component={Link} to={to.prs()} size="xs">live PR queue</Anchor> reads several owners separately, so counts can differ
          </Text>
          <AsOf what="triage" meta={s.sources.fleet_triage} />
        </Stack>
      </Paper>
    </SimpleGrid>
  );
}

const SCORE: Record<string, { label: string; unit: string; max?: number }> = {
  completion_rate_pct: { label: 'workflow success rate', unit: '%', max: 100 },
  effectiveness_pct: { label: 'effectiveness', unit: '%', max: 100 },
  waste_hours: { label: 'wasted hours', unit: ' h' },
  cost_min_per_verified_run: { label: 'minutes per successful run', unit: ' min' },
  standing_failures: { label: 'standing failures', unit: '' },
  repos_red: { label: 'repos red', unit: '' },
  escalations_open: { label: 'escalations open', unit: '' },
  agent_prs_open: { label: 'agent PRs open', unit: '' },
  oldest_credential_age_days: { label: 'oldest credential', unit: ' d' },
};

function Health({ s }: { s: StateDoc }) {
  const wires = [...(s.health?.trip_wires ?? [])].sort((a, b) => Number(b.tripped) - Number(a.tripped))
    .map((w) => ({ ...w, ...wireVerdict(w, s.health) }));
  const tripped = wires.filter((w) => w.state === 'tripped').length;
  const unread = wires.filter((w) => w.state === 'unknown').length;
  const score = Object.entries(s.health?.scorecard ?? {}) as [string, ScoreMetric][];
  const inputs = healthInputs(s.health?.sources);
  // A verdict judged days ago reads as today's unless it says so: the wires below were set on its inputs then.
  const evaluatedAt = s.health?.evaluated_at ?? s.health?.generated_at;
  const ago = judgedAgo(daysBetween(evaluatedAt, s.generated_at) ?? s.sources.harness_health?.age_days);
  return (
    <Stack gap="sm">
    {ago != null ? (
      <Group gap="xs" wrap="wrap" data-testid="health-judged-ago">
        <Status tone={ago > 7 ? 'crit' : 'warn'}>judged {age(ago)} ago</Status>
        <Text size="xs" c="dimmed">The scorecard and the trip wires describe {evaluatedAt ?? 'an older snapshot'}. Refresh any input listed as old, then recompute them.</Text>
        <RunButton op="harness" variant="light" size="compact-xs">Recompute health</RunButton>
      </Group>
    ) : null}
    {score.length || wires.length ? (
      inputs?.length ? (
        <Group gap="xs" wrap="wrap" data-testid="health-inputs">
          <Status tone="warn">{inputs.length} inputs need review</Status>
          <Text size="xs" c="dimmed">{inputs.join(' · ')}. Readings taken from them are marked below.</Text>
        </Group>
      ) : <Text size="xs" c="dimmed" data-testid="health-inputs">{inputs ? 'Every input is within its age limit.' : 'This verdict recorded no input ages, so its readings are marked missing.'}</Text>
    ) : null}
    <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
      <Paper p="md">
        <Stack gap={2}>
          <Group justify="space-between" gap={6} wrap="nowrap" mb={4}>
            <Anchor component={Link} to={to.health()} size="sm" fw={600}>Scorecard</Anchor>
            <Text size="xs" c={ago != null ? 'orange' : 'dimmed'}>{evaluatedAt ?? 'not generated'}</Text>
          </Group>
          {score.length ? score.map(([k, m]) => {
            const meta = SCORE[k] ?? { label: k.replace(/_/g, ' '), unit: '' };
            const note = readingNote(k, s.health?.sources);
            if (m.value == null) {
              return (
                <Group key={k} justify="space-between" gap={6} wrap="wrap">
                  <Text size="sm">{meta.label}</Text>
                  <Text size="xs" c="dimmed">no reading{note ? ` · ${note}` : ''}</Text>
                </Group>
              );
            }
            const v = m.value;
            const max = meta.max ?? (m.threshold != null ? Math.max(v, m.threshold) * 1.25 : 0);
            // A status is a claim about now: a reading from an old input keeps its value and loses its colour.
            const tone: Tone = note || m.status === 'unknown' ? 'info' : m.status === 'ok' ? 'good' : m.status === 'warn' ? 'warn' : m.status ? 'crit' : 'info';
            const better = m.direction === 'up' || m.direction === 'down' || m.direction === 'steady' ? m.direction : undefined;
            const edge = m.direction === 'down' ? 'ceiling' : 'floor';
            return (
              <div key={k}>
                <Bullet label={meta.label} value={v} max={max} threshold={m.threshold} tone={tone} better={better}
                  format={(x) => `${fmt(x)}${meta.unit}`} sub={m.threshold != null ? `${edge} ${fmt(m.threshold)}${meta.unit}` : undefined} />
                {note ? <Text size="xs" c="var(--warning)">{note}</Text> : null}
              </div>
            );
          }) : <Text size="sm" c="dimmed">the scorecard has not been generated</Text>}
        </Stack>
      </Paper>
      <Paper p="md">
        <Stack gap={6}>
          <Group justify="space-between" gap={6} wrap="wrap">
            <Anchor component={Link} to={to.health()} size="sm" fw={600}>Trip wires (snapshot)</Anchor>
            {wires.length ? (
              <Status tone={tripped ? 'crit' : unread ? 'info' : 'good'}>{tripped} of {wires.length} tripped{unread ? ` · ${unread} unknown` : ''}</Status>
            ) : <Status tone="info">unknown</Status>}
          </Group>
          <Text size="xs" c="dimmed">as judged {evaluatedAt ?? 'at an unknown time'}</Text>
          {wires.length ? wires.map((w) => (
            <Group key={w.id} gap={8} wrap="nowrap" align="flex-start">
              <Status tone={w.state === 'tripped' ? 'crit' : w.state === 'ok' ? 'good' : 'info'}>{w.state}</Status>
              <div>
                <Text size="sm" ff="monospace" fz={12.5}>{w.id}</Text>
                <Text size="xs" c="dimmed">{w.summary}</Text>
                {w.note ? <Text size="xs" c="var(--warning)">{w.note}</Text> : null}
              </div>
            </Group>
          )) : <Text size="sm" c="dimmed">no trip wires — the scorecard has not been generated</Text>}
        </Stack>
      </Paper>
    </SimpleGrid>
    </Stack>
  );
}

/** Every configured AI cron's cells, weekday × UTC hour: a cron adds one to each cell it can start in (hourly crons to every hour). */
function heatCells(entries: ScheduleEntry[]): number[][] {
  const cells = Array.from({ length: 7 }, () => Array.from({ length: 24 }, () => 0));
  for (const e of entries) {
    if (e.ai === false) continue;
    for (const d of cronDays(e.cron)) for (const h of cronHours(e.cron)) cells[d][h] += 1;
  }
  return cells;
}

function Crons({ s }: { s: StateDoc }) {
  const schedule = s.harnesses?.schedule;
  const collisions = s.harnesses?.throughput?.hour_collisions;
  const cells = useMemo(() => heatCells(schedule ?? []), [schedule]);
  const crowded = useMemo(() => {
    const set = new Set<string>();
    for (const c of collisions ?? []) for (const d of c.days ?? []) set.add(`${d}:${parseInt(c.utc_hour, 10)}`);
    return set;
  }, [collisions]);
  if (!schedule) return <Text size="sm" c="dimmed">This snapshot has no schedule: the harness inventory is missing.</Text>;
  return <HeatStrip cells={cells} crowded={crowded} cap={s.harnesses?.throughput?.cap_per_utc_hour} unit="configured AI crons" />;
}

function Freshness({ s }: { s: StateDoc }) {
  const rows = Object.entries(s.sources).map(([k, v]) => {
    const home = SOURCE_HOME[k];
    // A signal no operation regenerates is kept by hand: its age is information, not a fault (signals.ts).
    const kept = !home?.op;
    const tone: Tone = !v.present ? 'crit' : v.age_days == null || kept ? 'info' : v.age_days > STALE_DAYS ? 'warn' : 'good';
    return {
      key: k,
      label: home ? <Anchor component={Link} to={home.page} ff="monospace" fz={12.5}>{k}</Anchor> : <Text ff="monospace" fz={12.5}>{k}</Text>,
      present: v.present,
      age_days: v.age_days,
      stamp: v.generated_at,
      tone,
      action: home?.op ? <RunButton op={home.op} variant="subtle" size="compact-xs">refresh</RunButton> : <Text size="xs" c="dimmed" data-testid="freshness-kept">kept by hand</Text>,
    };
  });
  return <FreshnessTimeline rows={rows} />;
}

export function Overview() {
  const state = useStateDoc();
  return (
    <Load q={state} rows={8}>
      {(s) => {
        const points = s.history?.points ?? [];
        const history = s.history?.source === 'git' ? `${s.history.days ?? points.length} dated reading(s) here` : 'none here';
        return (
          <>
            <PageHeader
              title="Overview"
              description="Check fleet health, budget projections and pending decisions. Each section shows when its data was collected."
              actions={<RunButton op="harnesses-offline">Recompute harness analytics</RunButton>}
            />
            <StatusStrip s={s} points={points} />
            <NodesLine />
            <Section title="Budget direction" description={`Monthly projections use the limits in fleet.yml. A current verdict needs data from this month, at most ${STALE_DAYS} days old.`}>
              <Budgets s={s} />
            </Section>
            <Section title="Harnesses" description={`Every AI workflow in the inventory graded against the harness standard, the controls they most often lack, and how often agents are scheduled and seen to run. Inventory: ${scanLabel(s.harnesses ?? {}, s.generated_at)}.`}>
              <Harnesses s={s} points={points} />
            </Section>
            <Section title="Flow" description="Where open work sits in the issue pipeline, and the open pull requests and issues at the last triage. Each report has its own scope and collection time.">
              <Flow s={s} />
            </Section>
            <Section title="Health" description="The scorecard and trip wires use the latest available reports. Check input ages before acting.">
              <Health s={s} />
            </Section>
            <Section title="When AI crons can start" description="How many AI crons are configured for each weekday and UTC hour, disabled workflows included. Actual activity appears on the Costs page. The Claude loops share one OAuth account's rate limit, so a crowded hour can hold them all up.">
              <Crons s={s} />
            </Section>
            <div id="attention">
              <AttentionQueue s={s} />
            </div>
            <div id="freshness">
              <Section title="Signal freshness" description="Each signal file on one timeline (log scale: now, a day, a week, a month, a year), the page that renders it, and the operation that regenerates it.">
                <Freshness s={s} />
              </Section>
            </div>
            <Text size="xs" c="dimmed" mt="xl" maw={900}>
              Snapshot built {s.generated_at} from the reports in this checkout. Findings combine the inventory and usage reports. The conformance line shows the registry’s git history ({history}).
              On a console, the decision index and the node probes are read separately. Deployment requires confirmation.
            </Text>
          </>
        );
      }}
    </Load>
  );
}
