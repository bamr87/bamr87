// The PR queue: every open pull request of the hub and the registry repos, read
// as decisions (/api/prs; tools/fleetcore/prqueue.py and prdecide.py,
// docs/PR-QUEUE.md). Three views of one document:
//   Decide  the queue by the decision each group takes (PrDecide.tsx): the
//           questions asked of the maintainer, what is ready for his merge,
//           what an agent moves, failing checks by cause.
//   All     every row in one table, filtered from the address bar, with rows
//           selected for a bulk action.
//   Ties    the pull requests tied together (stacked, declared, sharing files),
//           each cluster in the order to merge it (PrDeps.tsx).
//   Plans   what waits for a confirm, what was applied and by whom, and the
//           audit record (PrPlans.tsx).
// Every row carries a priority tier (P0–P3, with its reasons) and its ties; the
// table sorts by priority, groups by tier, decision, repo, who or cluster, and a
// tie badge shows a pull request with everything tied to it. A merge batch is a
// plan in dependency order with the script the maintainer runs: the console
// never merges (§ 11.2, amendment 0040).
// A row opens in a drawer (PrDetail.tsx). Every action is a PLAN first, made
// from live GitHub (POST /api/prs/plan) and shown per pull request; Apply runs
// the prs-act / prs-agent operation with that plan's id behind the console's
// confirm, and the job plans again and refuses a plan whose pull requests moved.
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';
import {
  Anchor, Badge, Button, Checkbox, Group, Paper, SegmentedControl, Select, Stack, Text, TextInput, Textarea, Tooltip,
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { useQueryClient } from '@tanstack/react-query';
import { IconGitMerge, IconGitPullRequest, IconListCheck, IconSearch } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { api, post } from '../api/client';
import { usePrPlans, usePrQueue } from '../api/hooks';
import type { Dict, PrAction, PrPlan, PrQueue as Doc, PrRow, PrWho } from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { Banner, External, Load, LocalOnly, PageHeader, Section, Status } from '../components/ui';
import { RunButton } from '../jobs/RunButton';
import { repoName } from '../lib/format';
import { PrDecide } from './PrDecide';
import { PrDetailDrawer } from './PrDetail';
import { ChecksBadge, LeftBadge, PlanModal, PriorityBadge, TieBadges, WhoBadge, type PrCtx } from './PrParts';
import { PrDeps } from './PrDeps';
import { PrPlans } from './PrPlans';
import {
  GROUP_BY, PLAN_CAP, TIERS, TIER_LABEL, WHO_COLOR, WHO_LABEL, asGroupBy, asView, byKey, filterRows, groupRows, mergeable, shortKey,
  standingText, type GroupBy, type View,
} from './prQueueView';
import classes from './PrQueue.module.css';

const WHO: { value: PrWho | 'all'; label: string }[] = [
  { value: 'all', label: 'All' }, { value: 'amr', label: WHO_LABEL.amr }, { value: 'agent', label: WHO_LABEL.agent },
  { value: 'loop', label: WHO_LABEL.loop }, { value: 'author', label: WHO_LABEL.author },
];
const KINDS: Record<string, string> = {
  security: 'Security', dependabot: 'Dependabot', release: 'Release', batch: 'Fan-out batch', harness: 'AI harness',
  ratification: 'Ratification', draft: 'Draft',
};
const FLAGS: Record<string, string> = {
  unlabelled: 'Gated, no needs-amr label', 'stale-comment': 'Comment out of date', 'no-comment': 'No next-action comment',
  'open-tasks': 'Unticked tasks', 'tasks-contradict': 'An unticked CI task, checks pass',
};
/** The flags worth a badge on a row; the rest are a filter away. */
const ROW_FLAGS: Record<string, string> = { unlabelled: 'no needs-amr label', 'tasks-contradict': 'tasks contradict CI', 'stale-comment': 'comment out of date' };
const VERDICTS: Record<string, string> = { ready: 'Ready to merge', waiting: 'Waiting', 'not-ready': 'Not ready' };
const GROUP_LABEL: Record<GroupBy, string> = {
  none: 'No sections', priority: 'By priority', decision: 'By decision', repo: 'By repo', who: 'By who moves it', cluster: 'By ties',
};
/** The server's order (tools/fleetcore/prqueue.py WHO): what waits on Amr first. */
const WHO_ORDER: PrWho[] = ['amr', 'agent', 'loop', 'author'];

function NextCell({ r }: { r: PrRow }) {
  const n = r.next;
  return (
    <Stack gap={2}>
      <Group gap={6} wrap="nowrap">
        <WhoBadge who={n.who} />
        <Text size="sm" lineClamp={1}>{n.action}</Text>
      </Group>
      <Text size="xs" c="dimmed" lineClamp={1} title={n.why}>{n.why}</Text>
    </Stack>
  );
}

function BulkBar({ doc, selected, rows, onClear, onSelectAll, ctx }: {
  doc: Doc; selected: Set<string>; rows: PrRow[]; onClear: () => void; onSelectAll: () => void; ctx: PrCtx;
}) {
  const [action, setAction] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [reason, setReason] = useState('');
  const [task, setTask] = useState('fix-ci');
  const picked = doc.rows.filter((r) => selected.has(r.key));
  // A question and an answer are made for one pull request, in its drawer or its card; they are not bulk actions.
  const actions = doc.actions.filter((a) => a.id !== 'ask' && a.id !== 'decide' && a.id !== 'merge');
  const meta: PrAction | undefined = actions.find((a) => a.id === action);
  const applies = (id: string) => picked.filter((r) => r.applies.includes(id)).length;
  const makePlan = () => {
    if (!action) return;
    const params: Dict = action === 'comment' ? { note } : action === 'close' ? { reason } : action === 'agent' ? { task } : {};
    ctx.plan(action, picked.slice(0, PLAN_CAP).map((r) => r.key), params);
  };
  return (
    <Paper withBorder p="sm" className={classes.bar} data-bulk-bar>
      <Group gap="sm" wrap="wrap" align="flex-end">
        <Text size="sm" fw={600} data-selected-count>{selected.size} selected</Text>
        <Button size="xs" variant="default" onClick={onSelectAll}>Select the {rows.length} shown</Button>
        <Button size="xs" variant="default" onClick={onClear} disabled={!selected.size}>Clear</Button>
        <Select size="xs" w={300} placeholder="Choose an action" value={action} onChange={setAction} aria-label="Bulk action"
          data={actions.map((a) => ({ value: a.id, label: `${a.title}${selected.size ? ` (${applies(a.id)} of ${selected.size})` : ''}${a.enabled ? '' : ' · off'}` }))} />
        {action === 'comment' ? <Textarea size="xs" w={260} autosize maxRows={3} placeholder="Optional note (≤ 500 chars)" value={note} onChange={(e) => setNote(e.currentTarget.value)} /> : null}
        {action === 'close' ? <TextInput size="xs" w={260} placeholder="Why: superseded by #123" value={reason} onChange={(e) => setReason(e.currentTarget.value)} /> : null}
        {action === 'agent' ? <SegmentedControl size="xs" value={task} onChange={setTask} data={[{ value: 'fix-ci', label: 'Fix CI' }, { value: 'address-review', label: 'Address review' }]} /> : null}
        <Button size="xs" leftSection={<IconListCheck size={14} />} loading={ctx.busy !== null} disabled={!action || !selected.size || (action === 'close' && !reason.trim())}
          onClick={makePlan}>Plan</Button>
        <Tooltip multiline maw={380} label={`Plan the ${picked.length} selected as one merge batch: read live, put in dependency order, and given as a script you run yourself (the console never merges, § 11.2). ${mergeable(picked).length} of them are green and mergeable by the last read; the plan says why it leaves out the rest.`}>
          <Button size="xs" variant="light" color="teal" leftSection={<IconGitMerge size={14} />} disabled={!selected.size || ctx.busy !== null}
            loading={ctx.busy?.startsWith('merge:') ?? false} onClick={() => ctx.plan('merge', picked.slice(0, PLAN_CAP).map((r) => r.key))} data-merge-batch-button>
            Merge batch…
          </Button>
        </Tooltip>
        {selected.size > PLAN_CAP ? <Text size="xs" c="dimmed">{`A plan holds ${PLAN_CAP}: the first ${PLAN_CAP} selected are planned.`}</Text> : null}
      </Group>
      {meta ? (
        <Text size="xs" c="dimmed" mt={6}>
          Writes {meta.writes}. Governed by {meta.governed}.{meta.enabled ? '' : ` Off: ${meta.why}`}
          {meta.standing ? ' Standing approval is on for it: an agent may apply this plan without asking you.' : ''}
        </Text>
      ) : null}
    </Paper>
  );
}

function Table({ doc, ctx, sp, set }: { doc: Doc; ctx: PrCtx; sp: URLSearchParams; set: (changes: Record<string, string | null>) => void }) {
  const f = {
    who: sp.get('who') ?? 'all', kind: sp.get('kind') ?? '', gate: sp.get('gate') ?? 'all', batch: sp.get('batch') ?? '',
    repo: sp.get('repo') ?? '', group: sp.get('group') ?? '', flag: sp.get('flag') ?? '', verdict: sp.get('verdict') ?? '', q: sp.get('q') ?? '',
    prio: sp.get('prio') ?? '', rel: sp.get('rel') ?? '',
  };
  const by = asGroupBy(sp.get('by'));
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const one = (k: string, v: string | null) => set({ [k]: v && v !== 'all' ? v : null });
  const rows = useMemo(() => filterRows(doc.rows, f), [doc.rows, f.who, f.kind, f.gate, f.batch, f.repo, f.group, f.flag, f.verdict, f.q, f.prio, f.rel]); // eslint-disable-line react-hooks/exhaustive-deps
  const sections = useMemo(() => groupRows(rows, by, doc), [rows, by, doc]);
  const toggle = (key: string) => setSelected((s) => { const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n; });
  const allShown = rows.length > 0 && rows.every((r) => selected.has(r.key));
  const repos = [...new Set(doc.rows.map((r) => r.repo))].sort((a, b) => repoName(a).localeCompare(repoName(b)));
  const flags = doc.counts.flags ?? {};
  // The table scrolls inside the page so its header and the bulk bar stay in view.
  const height = typeof window === 'undefined' ? 640 : Math.max(420, window.innerHeight - 150);

  const columns: Column<PrRow>[] = [
    {
      key: 'sel', header: <Checkbox size="xs" aria-label="Select every row shown" checked={allShown} indeterminate={!allShown && rows.some((r) => selected.has(r.key))}
        onChange={() => setSelected((s) => { const n = new Set(s); rows.forEach((r) => (allShown ? n.delete(r.key) : n.add(r.key))); return n; })} />,
      render: (r) => <Checkbox size="xs" aria-label={`Select ${r.key}`} checked={selected.has(r.key)} onChange={() => toggle(r.key)} />, width: 32,
    },
    {
      key: 'prio', header: 'Priority', sort: (r) => r.priority?.score ?? 0, width: 74, title: 'P0 now · P1 soon · P2 normal · P3 later; the tooltip says why',
      render: (r) => <PriorityBadge r={r} />,
    },
    {
      key: 'pr', header: 'Pull request', sort: (r) => `${repoName(r.repo)}#${String(r.number).padStart(6, '0')}`,
      render: (r) => (
        <Stack gap={2}>
          <Group gap={6} wrap="wrap">
            <Text size="xs" ff="monospace"><External href={r.url} size="xs">{shortKey(r.key)}</External></Text>
            {r.draft ? <Badge size="xs" variant="outline" color="gray" className={classes.noShrink}>draft</Badge> : null}
            {r.private ? <Badge size="xs" variant="outline" color="gray">private</Badge> : null}
            {(r.decisions ?? []).some((d) => d.open) ? <Badge size="xs" variant="light" color="grape">question</Badge> : null}
            {r.kinds.filter((k) => k !== 'draft').map((k) => <Badge key={k} size="xs" variant="light" color="gray">{KINDS[k] ?? k}</Badge>)}
            {(r.flags ?? []).filter((x) => ROW_FLAGS[x]).map((x) => (
              <Tooltip key={x} label={FLAGS[x]}><Badge size="xs" variant="outline" color="yellow">{ROW_FLAGS[x]}</Badge></Tooltip>
            ))}
            {r.review_threads ? <Badge size="xs" variant="outline" color="orange">{r.review_threads} thread{r.review_threads === 1 ? '' : 's'}</Badge> : null}
            <TieBadges r={r} ctx={ctx} />
          </Group>
          <Text size="sm" lineClamp={2} title={r.title}>{r.title}</Text>
        </Stack>
      ),
    },
    { key: 'checks', header: 'Checks', sort: (r) => r.checks.state, render: (r) => <ChecksBadge r={r} />, width: 140 },
    {
      key: 'gate', header: 'Gate', sort: (r) => (r.gate.gated ? 0 : 1), width: 100,
      render: (r) => <Tooltip label={r.gate.reason} multiline maw={360}><span>{r.gate.gated ? <Status tone="warn">gated</Status> : <Status tone="good">open</Status>}</span></Tooltip>,
    },
    { key: 'left', header: 'Before merge', sort: (r) => r.readiness?.left ?? 0, width: 110, render: (r) => <LeftBadge r={r} />, title: 'What is left before it merges (ADR 0012)' },
    { key: 'next', header: 'Who moves next', sort: (r) => `${WHO_ORDER.indexOf(r.next.who)}${r.gate.gated ? 0 : 1}`, render: (r) => <NextCell r={r} />, width: 260 },
    { key: 'age', header: 'Age', num: true, sort: (r) => r.age_days ?? 0, width: 60, title: 'Days since it was opened', render: (r) => <Text size="sm">{r.age_days ?? '—'}d</Text> },
    { key: 'idle', header: 'Idle', num: true, sort: (r) => r.idle_days ?? 0, width: 60, title: 'Days since it last changed', render: (r) => <Text size="sm">{r.idle_days ?? '—'}d</Text> },
  ];

  return (
    <>
      <Group gap="sm" mb="sm" wrap="wrap" data-who-tabs>
        <SegmentedControl size="xs" value={f.who} onChange={(v) => one('who', v)}
          data={WHO.map((w) => ({ value: w.value, label: `${w.label} ${w.value === 'all' ? doc.counts.total : doc.counts.who[w.value as PrWho]}` }))} />
        <SegmentedControl size="xs" value={f.gate} onChange={(v) => one('gate', v)} data={[{ value: 'all', label: 'Gated or not' }, { value: 'gated', label: `Gated ${doc.counts.gated}` }, { value: 'ungated', label: `Ungated ${doc.counts.ungated}` }]} />
      </Group>
      <Group gap="sm" mb="sm" wrap="wrap">
        <TextInput data-page-search leftSection={<IconSearch size={15} />} placeholder="Filter…  ( / )" value={f.q} onChange={(e) => one('q', e.currentTarget.value)} w={220} />
        <Select size="xs" w={210} placeholder="Every decision" clearable value={f.group || null} onChange={(v) => one('group', v)} aria-label="Decision group"
          data={doc.groups.map((g) => ({ value: g.id, label: `${g.title} (${g.count})` }))} />
        <Select size="xs" w={170} placeholder="Every repo" clearable searchable value={f.repo || null} onChange={(v) => one('repo', v)} data={repos.map((r) => ({ value: r, label: repoName(r) }))} aria-label="Repo" />
        <Select size="xs" w={170} placeholder="Every kind" clearable value={f.kind || null} onChange={(v) => one('kind', v)} aria-label="Kind"
          data={Object.entries(KINDS).map(([value, label]) => ({ value, label: `${label} (${doc.counts.kinds[value] ?? 0})` }))} />
        <Select size="xs" w={230} placeholder="Says one thing, is another" clearable value={f.flag || null} onChange={(v) => one('flag', v)} aria-label="Flag"
          data={Object.entries(FLAGS).map(([value, label]) => ({ value, label: `${label} (${flags[value] ?? 0})` }))} />
        <Select size="xs" w={170} placeholder="Any readiness" clearable value={f.verdict || null} onChange={(v) => one('verdict', v)} aria-label="Merge readiness"
          data={Object.entries(VERDICTS).map(([value, label]) => ({ value, label: `${label} (${doc.counts.readiness?.[value] ?? 0})` }))} />
        <Select size="xs" w={150} placeholder="Any priority" clearable value={f.prio || null} onChange={(v) => one('prio', v)} aria-label="Priority"
          data={TIERS.map((t) => ({ value: t, label: `${TIER_LABEL[t]} (${doc.counts.priority?.[t] ?? 0})` }))} />
        <Select size="xs" w={160} value={by} onChange={(v) => one('by', v === 'none' ? null : v)} aria-label="Sections" allowDeselect={false}
          data={GROUP_BY.map((g) => ({ value: g, label: GROUP_LABEL[g] }))} data-group-by />
        {f.batch ? <Badge variant="light" rightSection={<Anchor size="xs" component="button" onClick={() => one('batch', null)}>×</Anchor>}>batch {f.batch}</Badge> : null}
        <Text size="sm" c="dimmed" data-shown-count>{rows.length} of {doc.counts.total}</Text>
      </Group>
      {doc.batches.length ? (
        <Group gap="xs" mb="sm" wrap="wrap" data-batches>
          <Text size="xs" c="dimmed">Fan-out batches:</Text>
          {doc.batches.map((b) => (
            <Tooltip key={b.head} label={`${b.count} pull requests in ${b.repos} repos: ${b.green} green, ${b.gated} gated, ${b.draft} drafts`}>
              <Button size="compact-xs" variant={f.batch === b.head ? 'filled' : 'light'} onClick={() => one('batch', f.batch === b.head ? null : b.head)}>
                {b.head} · {b.count}
              </Button>
            </Tooltip>
          ))}
        </Group>
      ) : null}
      {f.rel ? (
        <Banner tone="info" title={`${shortKey(f.rel)} and what is tied to it`}>
          <Group gap="sm" wrap="wrap">
            <Text size="sm">{`${rows.length} pull request(s): the ones it builds on or depends on, the ones that build on it, and the ones that change the same files. Merge them in the order the Ties view gives.`}</Text>
            <Button size="compact-xs" variant="default" onClick={() => one('rel', null)}>Show every row</Button>
          </Group>
        </Banner>
      ) : null}
      <BulkBar doc={doc} selected={selected} rows={rows} ctx={ctx} onClear={() => setSelected(new Set())}
        onSelectAll={() => setSelected((s) => new Set([...s, ...rows.map((r) => r.key)]))} />
      {sections.map((g) => (
        <Stack key={g.id} gap={4} mb={by === 'none' ? 0 : 'md'} data-section={g.id}>
          {by !== 'none' ? (
            <Group gap="xs" wrap="wrap">
              <Text fw={600} size="sm">{g.title}</Text>
              <Badge size="xs" variant="light" color="gray">{g.rows.length}</Badge>
              <Anchor component="button" type="button" size="xs" onClick={() => setSelected((s) => new Set([...s, ...g.rows.map((r) => r.key)]))}>select these</Anchor>
            </Group>
          ) : null}
          <DataTable rows={g.rows} columns={columns} rowKey={(r) => r.key} rowLabel={(r) => r.key} onActivate={(r) => ctx.open(r.key)}
            tone={(r) => (r.checks.state === 'failing' ? 'crit' : r.gate.gated ? undefined : 'muted')} open={(r) => r.url}
            initialSort={by === 'cluster' ? undefined : { key: 'prio', desc: true }} keys={by === 'none'} empty="Nothing matches these filters."
            minWidth={1050} maxHeight={by === 'none' ? height : undefined} dense />
        </Stack>
      ))}
      {!sections.length ? <Text size="sm" c="dimmed">Nothing matches these filters.</Text> : null}
      <Section title="The actions" description="What each action writes and what governs it. Merge and close stay off: the console never merges (§ 11.2). A merge batch is a plan in dependency order with a script you run yourself, or you merge on GitHub.">
        <Stack gap={4}>
          {doc.actions.map((a) => (
            <Group key={a.id} gap="xs" wrap="nowrap" align="flex-start">
              <Status tone={a.enabled ? 'good' : 'warn'}>{a.enabled ? 'on' : 'off'}</Status>
              <Text size="sm"><b>{a.title}</b> — writes {a.writes}. {a.governed}.{a.standing ? ' An agent may apply it under standing approval.' : ''}</Text>
            </Group>
          ))}
        </Stack>
      </Section>
    </>
  );
}

/** The queue as a strip of its groups: how much waits on whom, each a step to that group. */
function Flow({ doc, onGroup }: { doc: Doc; onGroup: (id: string) => void }) {
  return (
    <Group gap={6} mb="xs" wrap="wrap" data-flow>
      {doc.groups.map((g) => (
        <Tooltip key={g.id} label={g.hint} multiline maw={360}>
          <Button size="compact-sm" variant="light" color={WHO_COLOR[g.who]} onClick={() => onGroup(g.id)} data-flow-group={g.id}>
            {g.title} · {g.count}{g.id === 'fix-checks' && g.parts.length ? ` (${g.parts.length} causes)` : ''}
          </Button>
        </Tooltip>
      ))}
    </Group>
  );
}

function Page({ doc }: { doc: Doc }) {
  const [sp, setSp] = useSearchParams();
  const view = asView(sp.get('view'));
  const prKey = sp.get('pr');
  const [plan, setPlan] = useState<PrPlan | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const rows = useMemo(() => byKey(doc.rows), [doc.rows]);
  const plans = usePrPlans();
  const set = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v); else next.delete(k);
    }
    setSp(next, { replace: true });
  };
  const makePlan = async (action: string, keys: string[], params: Dict = {}) => {
    if (!keys.length) return;
    setBusy(`${action}:${keys[0]}`);
    try {
      setPlan(await post<PrPlan>('/api/prs/plan', { action, prs: keys, params }));
    } catch (e) {
      notifications.show({ color: 'red', title: 'Could not plan', message: (e as Error).message, autoClose: 9000 });
    } finally {
      setBusy(null);
    }
  };
  const ctx: PrCtx = {
    doc, rows, plan: (action, keys, params) => void makePlan(action, keys, params), busy, open: (key) => set({ pr: key }),
    relate: (key) => set({ view: 'all', rel: key, pr: null }),
  };
  const toGroup = (id: string) => {
    if (view === 'decide') document.querySelector(`[data-group="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    else set({ view: 'all', group: id });
  };
  const waiting = (plans.data?.plans ?? []).filter((p) => p.state === 'pending' && p.enabled !== false).length;
  const tabs: { value: View; label: string }[] = [
    { value: 'decide', label: 'Decide' }, { value: 'all', label: `All ${doc.counts.total}` },
    { value: 'deps', label: doc.counts.deps?.clusters ? `Ties · ${doc.counts.deps.clusters}` : 'Ties' },
    { value: 'plans', label: waiting ? `Plans · ${waiting} waiting` : 'Plans' },
  ];
  return (
    <>
      {doc.warnings.length || doc.errors.length ? (
        <Banner tone={doc.status === 'unavailable' ? 'crit' : 'warn'} title={doc.status === 'fresh' ? 'The queue is current, with a warning' : `The queue is ${doc.status}`}>
          <Stack gap={2}>
            {doc.warnings.map((w) => <Text key={w} size="sm">{w}</Text>)}
            {doc.errors.slice(0, 3).map((e, i) => <Text key={i} size="sm">{e.stage}/{e.kind}: {e.message}</Text>)}
            {doc.hint ? <Text size="sm">{doc.hint}</Text> : null}
          </Stack>
        </Banner>
      ) : null}
      {!doc.switches.github_writes ? <Banner tone="info" title="GitHub writes are off">DASH_CONSOLE_GITHUB_WRITES=off: plans work, every apply is refused.</Banner> : null}
      <Flow doc={doc} onGroup={toGroup} />
      <Text size="sm" c="dimmed" mb="sm" data-standing={doc.standing?.enabled ? 'on' : 'off'}>{standingText(doc)}</Text>
      <SegmentedControl mb="md" value={view} onChange={(v) => set({ view: v === 'decide' ? null : v })} data={tabs} data-view-tabs aria-label="View" />
      {view === 'decide' ? <PrDecide ctx={ctx} onTable={(g) => set({ view: 'all', group: g })} />
        : view === 'all' ? <Table doc={doc} ctx={ctx} sp={sp} set={set} />
          : view === 'deps' ? <PrDeps ctx={ctx} />
            : <PrPlans onPlan={setPlan} />}
      <PrDetailDrawer prKey={prKey} ctx={ctx} onClose={() => set({ pr: null })} />
      <PlanModal plan={plan} onClose={() => setPlan(null)} />
    </>
  );
}

export function PrQueue() {
  const queue = usePrQueue();
  const qc = useQueryClient();
  const [reading, setReading] = useState(false);
  // One forced read, put in the cache the page already renders; later refetches go back to `auto`
  // (served from the index and the detail cache until their TTL), so a refocus never forces a re-read.
  const readNow = async () => {
    setReading(true);
    try {
      qc.setQueryData(['prs', 'auto'], await api<Doc>('/api/prs?refresh=force&budget=60'));
      void qc.invalidateQueries({ queryKey: ['prs', 'plans'] });
    } catch (e) {
      notifications.show({ color: 'red', title: 'Could not read GitHub', message: (e as Error).message, autoClose: 9000 });
    } finally {
      setReading(false);
    }
  };
  return (
    <>
      <PageHeader
        title="PR queue"
        badges={queue.data ? <Status tone={queue.data.status === 'fresh' ? 'good' : queue.data.status === 'unavailable' ? 'crit' : 'warn'}>{queue.data.status}</Status> : null}
        description="Every open pull request of the hub and the registry repos, read as decisions: what is asked of you, what is ready for your merge, and what an agent or a loop moves next. Open one to see what is left before it merges. Every action is a plan first; it is applied once you confirm it."
        actions={hasConsole() ? (
          <>
            <Button size="xs" variant="default" leftSection={<IconGitPullRequest size={14} />} loading={reading || queue.isFetching}
              onClick={() => void readNow()}>Read GitHub now</Button>
            <RunButton op="prs-refresh">Refresh as a job</RunButton>
          </>
        ) : null}
      />
      {!hasConsole() ? <LocalOnly what="The PR queue reads GitHub under the console's own identity and can hold a private repo's titles, so it is never published" /> : (
        <Load q={queue}>{(doc) => <Page doc={doc} />}</Load>
      )}
    </>
  );
}
