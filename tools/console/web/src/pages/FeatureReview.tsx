// The weekly feature review (/features/review; /api/features/review, tools/console/feature_review_api.py,
// tools/feature_review/, ADR 0030, docs/FEATURE-REVIEW.md). One page for the week: every finding the validator,
// the matcher and the three agents raised, grouped by kind or by repo, with checkboxes per row and per group and
// one bulk bar — Approve, Modify, Hold, Dismiss. A decision is written to _data/feature_decisions.yml in the
// working tree; Apply shows the roadmap and feature fragments the approvals become, then writes them. Nothing here
// commits, pushes or calls a model. The published snapshot shows the same page read-only.
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';
import {
  Badge,
  Button,
  Checkbox,
  Code,
  Drawer,
  Group,
  Modal,
  Paper,
  ScrollArea,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Textarea,
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  IconCheck,
  IconClockPause,
  IconEdit,
  IconFileExport,
  IconSearch,
  IconX,
} from '@tabler/icons-react';
import { api, post } from '../api/client';
import type {
  FeatureReviewDoc,
  FrAction,
  FrApplyStep,
  FrRow,
  FrStatus,
  FrSummary,
} from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import {
  Banner,
  External,
  Load,
  LocalOnly,
  Mono,
  PageHeader,
  RepoLink,
  Section,
  StatTile,
  Status,
} from '../components/ui';
import { includesText, when } from '../lib/format';
import { gh } from '../lib/links';

const KIND_LABEL: Record<string, string> = {
  validate: 'Validate — claims the files do not back',
  critique: 'Critique — existing features',
  suggest: 'Suggest — new features',
  library: 'Libraries that already do it',
  harmonize: 'Harmonize and consolidate',
  spec: 'PRD and spec changes',
};
const STATUS_TONE: Record<FrStatus, 'good' | 'warn' | 'info' | 'crit'> = {
  new: 'warn',
  open: 'info',
  held: 'info',
  approved: 'good',
  applied: 'good',
  dismissed: 'info',
  resolved: 'good',
  expired: 'info',
};
const PENDING: FrStatus[] = ['new', 'open', 'held'];
const SEV_COLOR: Record<string, string> = { high: 'red', medium: 'yellow', low: 'gray' };

function matches(r: FrRow, f: Record<string, string>): boolean {
  if (
    f.status === 'pending'
      ? !PENDING.includes(r.status)
      : f.status !== 'all' && r.status !== f.status
  )
    return false;
  if (f.kind && r.kind !== f.kind) return false;
  if (f.repo && r.repo !== f.repo) return false;
  if (f.role && r.role !== f.role) return false;
  return includesText([r.key, r.title, r.detail, r.proposal, r.repo, r.rule], f.q);
}

function Decide({
  doc,
  keys,
  rows,
  onDone,
}: {
  doc: FeatureReviewDoc;
  keys: string[];
  rows: FrRow[];
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState<FrAction | null>(null);
  const [note, setNote] = useState('');
  const [modify, setModify] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const one = keys.length === 1 ? rows.find((r) => r.key === keys[0]) : undefined;
  const send = async (action: FrAction, extra: Record<string, string> = {}) => {
    setBusy(action);
    try {
      const res = await post<{ decided: string[]; unknown: string[] }>(
        '/api/features/review/decide',
        {
          keys,
          action,
          note: note.trim() || null,
          edits: action === 'modify' ? extra : null,
        }
      );
      notifications.show({
        color: 'green',
        title: `${action}: ${res.decided.length} finding(s)`,
        message: 'Written to _data/feature_decisions.yml in the working tree.',
      });
      setNote('');
      setModify(false);
      setEdits({});
      await qc.invalidateQueries({ queryKey: ['features-review'] });
      onDone();
    } catch (e) {
      notifications.show({
        color: 'red',
        title: `${action} failed`,
        message: (e as Error).message,
      });
    } finally {
      setBusy(null);
    }
  };
  const disabled = !keys.length || busy !== null;
  return (
    <>
      <Group gap="xs" wrap="wrap" align="flex-end">
        <Button
          size="xs"
          color="green"
          leftSection={<IconCheck size={14} />}
          loading={busy === 'approve'}
          disabled={disabled}
          onClick={() => send('approve')}
        >
          Approve
        </Button>
        <Button
          size="xs"
          variant="light"
          leftSection={<IconEdit size={14} />}
          disabled={disabled}
          onClick={() => {
            setEdits(one ? { title: one.title, proposal: one.proposal ?? '' } : {});
            setModify(true);
          }}
        >
          Modify…
        </Button>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconClockPause size={14} />}
          loading={busy === 'hold'}
          disabled={disabled}
          onClick={() => send('hold')}
        >
          Hold
        </Button>
        <Button
          size="xs"
          variant="light"
          color="gray"
          leftSection={<IconX size={14} />}
          loading={busy === 'dismiss'}
          disabled={disabled}
          onClick={() => send('dismiss')}
        >
          Dismiss
        </Button>
        <TextInput
          size="xs"
          w={280}
          placeholder="Note or reason (kept with the decision)"
          value={note}
          onChange={(e) => setNote(e.currentTarget.value)}
          maxLength={500}
          aria-label="Decision note"
        />
      </Group>
      <Modal
        opened={modify}
        onClose={() => setModify(false)}
        title={`Modify ${keys.length} finding(s)`}
        size="lg"
      >
        <Stack gap="sm">
          {one ? (
            <>
              <TextInput
                label="Title"
                value={edits.title ?? ''}
                onChange={(e) => setEdits({ ...edits, title: e.currentTarget.value })}
              />
              <Textarea
                label="Proposal"
                autosize
                minRows={3}
                maxRows={10}
                value={edits.proposal ?? ''}
                onChange={(e) => setEdits({ ...edits, proposal: e.currentTarget.value })}
              />
            </>
          ) : (
            <Text size="sm" c="dimmed">
              On many findings at once, Modify sets the priority, the effort or the target repo;
              edit a finding's text from its drawer.
            </Text>
          )}
          <Group grow>
            <Select
              label="Priority"
              clearable
              data={doc.priorities}
              value={edits.priority ?? null}
              onChange={(v) => setEdits({ ...edits, priority: v ?? '' })}
            />
            <Select
              label="Effort"
              clearable
              data={doc.efforts}
              value={edits.effort ?? null}
              onChange={(v) => setEdits({ ...edits, effort: v ?? '' })}
            />
            <TextInput
              label="Target repo"
              placeholder="registry name"
              value={edits.repo ?? ''}
              onChange={(e) => setEdits({ ...edits, repo: e.currentTarget.value })}
            />
          </Group>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setModify(false)}>
              Cancel
            </Button>
            <Button
              loading={busy === 'modify'}
              onClick={() => {
                const changed = Object.fromEntries(
                  Object.entries(edits).filter(
                    ([k, v]) => v && !(one && (one as unknown as Record<string, unknown>)[k] === v)
                  )
                );
                send('modify', changed);
              }}
            >
              Save as approved with edits
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

function Finding({
  row,
  doc,
  onClose,
}: {
  row: FrRow | null;
  doc: FeatureReviewDoc;
  onClose: () => void;
}) {
  if (!row) return null;
  const d = row.decision;
  return (
    <Drawer
      opened
      onClose={onClose}
      position="right"
      size="lg"
      title={<Text fw={600}>{row.title}</Text>}
    >
      <Stack gap="sm">
        <Group gap={6} wrap="wrap">
          <Status tone={STATUS_TONE[row.status]}>{row.status}</Status>
          <Badge variant="light">{row.kind}</Badge>
          <Badge variant="default">{row.role}</Badge>
          <Badge color={SEV_COLOR[row.severity]} variant="light">
            {row.severity}
          </Badge>
          <Badge variant="default">{row.priority}</Badge>
          <Badge variant="default">effort {row.effort}</Badge>
          <Mono dim>{row.key}</Mono>
        </Group>
        <Text size="sm">
          <b>Repo:</b> <RepoLink name={row.repo} /> · first seen {row.first_seen}, last{' '}
          {row.last_seen}
          {row.weeks_seen ? ` (${row.weeks_seen} week(s))` : ''}
        </Text>
        {row.detail ? <Text size="sm">{row.detail}</Text> : null}
        {row.proposal ? (
          <Paper withBorder p="sm">
            <Text size="xs" c="dimmed">
              Proposal
            </Text>
            <Text size="sm">{row.proposal}</Text>
          </Paper>
        ) : null}
        {row.edit ? (
          <Paper withBorder p="sm">
            <Text size="xs" c="dimmed">
              Exact change
            </Text>
            <Code
              block
            >{`${row.edit.file}  ${row.edit.feature}.${row.edit.field}\n- ${String(row.edit.from ?? '')}\n+ ${row.edit.to}`}</Code>
          </Paper>
        ) : null}
        {row.spec ? (
          <Paper withBorder p="sm">
            <Text size="xs" c="dimmed">
              PRD change: {row.spec.change} {row.spec.requirement ?? ''}
            </Text>
            <Text size="sm">{row.spec.text}</Text>
          </Paper>
        ) : null}
        {row.items?.length ? (
          <Stack gap={2}>
            <Text size="xs" c="dimmed">
              Items
            </Text>
            {row.items.map((i, n) => (
              <Text key={n} size="xs">
                {i.id ? <Mono>{i.id}</Mono> : null} {i.detail}
              </Text>
            ))}
            {row.more ? (
              <Text size="xs" c="dimmed">
                … and {row.more} more
              </Text>
            ) : null}
          </Stack>
        ) : null}
        {row.acceptance?.length ? (
          <Stack gap={2}>
            <Text size="xs" c="dimmed">
              Acceptance
            </Text>
            {row.acceptance.map((a, n) => (
              <Text key={n} size="xs">
                • {a}
              </Text>
            ))}
          </Stack>
        ) : null}
        {row.evidence?.length ? (
          <Text size="xs" c="dimmed">
            Evidence: {row.evidence.join(' · ')}
          </Text>
        ) : null}
        {d ? (
          <Banner tone="info" title={`${d.action} by ${d.by}, ${d.at}`}>
            {d.note ?? ''}
            {d.edits ? ` Edits: ${Object.keys(d.edits).join(', ')}.` : ''}
            {d.applied ? ` Applied ${d.applied.at}: ${d.applied.files.join(', ')}.` : ''}
          </Banner>
        ) : null}
        {doc.writable ? <Decide doc={doc} keys={[row.key]} rows={[row]} onDone={onClose} /> : null}
      </Stack>
    </Drawer>
  );
}

function ApplyPanel({ waiting }: { waiting: number }) {
  const qc = useQueryClient();
  const [steps, setSteps] = useState<FrApplyStep[] | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (write: boolean) => {
    setBusy(true);
    try {
      const res = await post<{ steps: FrApplyStep[]; written: string[] }>(
        '/api/features/review/apply',
        { write }
      );
      if (write) {
        notifications.show({
          color: 'green',
          title: `Wrote ${res.written.length} file(s)`,
          message:
            'Roadmap and feature fragments in the working tree; commit them in a pull request — the merge numbers them.',
        });
        setSteps(null);
        await qc.invalidateQueries({ queryKey: ['features-review'] });
      } else setSteps(res.steps);
    } catch (e) {
      notifications.show({ color: 'red', title: 'Apply failed', message: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Button
        size="xs"
        variant="light"
        leftSection={<IconFileExport size={14} />}
        disabled={!waiting}
        loading={busy}
        onClick={() => run(false)}
      >
        Apply {waiting} approved…
      </Button>
      <Modal
        opened={steps !== null}
        onClose={() => setSteps(null)}
        size="xl"
        title={`${steps?.length ?? 0} file(s) to write`}
      >
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            Each approved finding becomes a roadmap entry (FF-NEW) for its repo; a new hub feature
            also becomes a planned feature fragment (HUB-NEW) with its requirement. Written to the
            working tree only — nothing is committed or pushed.
          </Text>
          <ScrollArea h={420}>
            {(steps ?? []).map((s) => (
              <Stack key={s.path} gap={2} mb="sm">
                <Mono>{s.path}</Mono>
                <Code block>{s.text}</Code>
              </Stack>
            ))}
          </ScrollArea>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setSteps(null)}>
              Cancel
            </Button>
            <Button loading={busy} disabled={!steps?.length} onClick={() => run(true)}>
              Write {steps?.length ?? 0} file(s)
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

function Roles({ s }: { s: FrSummary }) {
  // The table scrolls inside its own container on a narrow screen, never the page.
  return (
    <Table.ScrollContainer minWidth={560}>
      <Table striped withTableBorder fz="sm">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Role</Table.Th>
            <Table.Th>Raised</Table.Th>
            <Table.Th>Pending</Table.Th>
            <Table.Th>Approved</Table.Th>
            <Table.Th>Dismissed</Table.Th>
            <Table.Th>Acceptance</Table.Th>
            <Table.Th>Cost</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {Object.entries(s.roles ?? {}).map(([name, r]) => (
            <Table.Tr key={name}>
              <Table.Td>
                <Mono>{name}</Mono>
              </Table.Td>
              <Table.Td>{r.raised}</Table.Td>
              <Table.Td>{r.pending}</Table.Td>
              <Table.Td>{r.approved}</Table.Td>
              <Table.Td>{r.dismissed}</Table.Td>
              <Table.Td>{r.acceptance_pct === null ? '—' : `${r.acceptance_pct}%`}</Table.Td>
              <Table.Td>${(r.cost_usd ?? 0).toFixed(2)}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

function Review({ doc }: { doc: FeatureReviewDoc }) {
  const [sp, setSp] = useSearchParams();
  const f = {
    status: sp.get('status') ?? 'pending',
    kind: sp.get('kind') ?? '',
    repo: sp.get('repo') ?? '',
    role: sp.get('role') ?? '',
    q: sp.get('q') ?? '',
    by: sp.get('by') ?? 'kind',
  };
  const set = (k: string, v: string | null) =>
    setSp(
      (p) => {
        const n = new URLSearchParams(p);
        if (v) n.set(k, v);
        else n.delete(k);
        return n;
      },
      { replace: true }
    );
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<string | null>(null);
  const rows = useMemo(
    () => doc.rows.filter((r) => matches(r, f)),
    [doc.rows, f.status, f.kind, f.repo, f.role, f.q]
  ); // eslint-disable-line react-hooks/exhaustive-deps
  const groups = useMemo(() => {
    const m = new Map<string, FrRow[]>();
    for (const r of rows) {
      const g = f.by === 'repo' ? r.repo : r.kind;
      m.set(g, [...(m.get(g) ?? []), r]);
    }
    return [...m.entries()].sort((a, b) => b[1].length - a[1].length);
  }, [rows, f.by]);
  const s = doc.summary as FrSummary;
  const st = s.by_status ?? {};
  const toggle = (keys: string[], on: boolean) =>
    setSelected((cur) => {
      const n = new Set(cur);
      keys.forEach((k) => (on ? n.add(k) : n.delete(k)));
      return n;
    });
  const repos = [...new Set(doc.rows.map((r) => r.repo))].sort();
  // Read-only (the published snapshot) has no selection column at all. Badge columns get the width
  // their longest label needs, so a pill is never clipped to "P.." or "n…".
  const cols = (group: FrRow[]): Column<FrRow>[] => [
    ...(doc.writable
      ? [
          {
            key: 'sel',
            width: 32,
            header: (
              <Checkbox
                size="xs"
                aria-label="Select the group"
                checked={group.every((r) => selected.has(r.key))}
                indeterminate={
                  !group.every((r) => selected.has(r.key)) && group.some((r) => selected.has(r.key))
                }
                onChange={(e) =>
                  toggle(
                    group.map((r) => r.key),
                    e.currentTarget.checked
                  )
                }
              />
            ),
            render: (r: FrRow) => (
              <Checkbox
                size="xs"
                aria-label={`Select ${r.key}`}
                checked={selected.has(r.key)}
                onChange={(e) => toggle([r.key], e.currentTarget.checked)}
              />
            ),
          },
        ]
      : []),
    {
      key: 'p',
      header: 'pri',
      width: 64,
      sort: (r) => r.priority,
      render: (r) => (
        <Badge size="sm" variant="default" style={{ overflow: 'visible' }}>
          {r.priority}
        </Badge>
      ),
    },
    {
      key: 't',
      header: 'finding',
      sort: (r) => r.title,
      render: (r) => (
        <Stack gap={0}>
          <Text size="sm" fw={600} lineClamp={2}>
            {r.title}
          </Text>
          <Text size="xs" c="dimmed" lineClamp={2}>
            {r.proposal ?? r.detail}
          </Text>
        </Stack>
      ),
    },
    {
      key: 'r',
      header: f.by === 'repo' ? 'kind' : 'repo',
      width: 140,
      sort: (r) => (f.by === 'repo' ? r.kind : r.repo),
      render: (r) =>
        f.by === 'repo' ? (
          <Badge variant="light" size="sm" style={{ overflow: 'visible' }}>
            {r.kind}
          </Badge>
        ) : (
          <RepoLink name={r.repo} />
        ),
    },
    {
      key: 'w',
      header: 'by',
      width: 100,
      sort: (r) => r.role,
      render: (r) => <Mono dim>{r.role}</Mono>,
    },
    {
      key: 's',
      header: 'status',
      width: 120,
      sort: (r) => r.status,
      render: (r) => (
        <Status tone={STATUS_TONE[r.status]} title={r.decision?.note}>
          {r.status}
        </Status>
      ),
    },
  ];
  return (
    <>
      <SimpleGrid cols={{ base: 2, md: 6 }} spacing="sm">
        <StatTile label="Pending" value={s.pending ?? 0} sub={`${st.new ?? 0} new this week`} />
        <StatTile label="Held" value={st.held ?? 0} sub="back each week" />
        <StatTile label="Approved" value={st.approved ?? 0} sub="waiting to apply" />
        <StatTile label="Applied" value={st.applied ?? 0} sub="roadmap / feature fragments" />
        <StatTile label="Dismissed" value={st.dismissed ?? 0} sub="suppressed for good" />
        <StatTile
          label="Last run"
          value={`$${(s.last_run?.cost_usd ?? 0).toFixed(2)}`}
          sub={`${s.last_run?.sessions_run ?? 0} agent session(s) · ${s.cost_label ?? ''}`}
        />
      </SimpleGrid>
      <Text size="xs" c="dimmed" mt={6}>
        Week {doc.week} · generated {when(doc.generated_at)} · {s.last_run?.repos ?? 0} repos read ·
        agents {doc.config.ai ? 'on' : 'off'} (
        {Object.entries(doc.config.models)
          .map(([k, v]) => `${k}: ${v ?? '—'}`)
          .join(', ')}
        )
      </Text>
      <Group gap="sm" mt="md" wrap="wrap">
        <TextInput
          data-page-search
          leftSection={<IconSearch size={15} />}
          placeholder="Filter…  ( / )"
          value={f.q}
          onChange={(e) => set('q', e.currentTarget.value || null)}
          w={240}
        />
        <SegmentedControl
          size="xs"
          value={f.status}
          onChange={(v) => set('status', v === 'pending' ? null : v)}
          data={['pending', 'new', 'held', 'approved', 'applied', 'dismissed', 'resolved', 'all']}
        />
        <Select
          size="xs"
          w={150}
          placeholder="Every kind"
          clearable
          value={f.kind || null}
          onChange={(v) => set('kind', v)}
          data={Object.keys(KIND_LABEL)}
          aria-label="Kind"
        />
        <Select
          size="xs"
          w={170}
          placeholder="Every repo"
          clearable
          searchable
          value={f.repo || null}
          onChange={(v) => set('repo', v)}
          data={repos}
          aria-label="Repo"
        />
        <Select
          size="xs"
          w={140}
          placeholder="Every role"
          clearable
          value={f.role || null}
          onChange={(v) => set('role', v)}
          data={['validator', 'matcher', 'critic', 'librarian', 'harmonizer']}
          aria-label="Role"
        />
        <SegmentedControl
          size="xs"
          value={f.by}
          onChange={(v) => set('by', v === 'kind' ? null : v)}
          data={[
            { value: 'kind', label: 'By kind' },
            { value: 'repo', label: 'By repo' },
          ]}
        />
        <Text size="sm" c="dimmed">
          {rows.length} of {doc.rows.length}
        </Text>
      </Group>
      {doc.writable ? (
        <Paper
          withBorder
          p="sm"
          mt="sm"
          data-bulk-bar
          style={{ position: 'sticky', top: 0, zIndex: 3 }}
        >
          <Group gap="sm" wrap="wrap" align="flex-end">
            <Text size="sm" fw={600} data-selected-count>
              {selected.size} selected
            </Text>
            <Button
              size="xs"
              variant="default"
              onClick={() =>
                toggle(
                  rows.map((r) => r.key),
                  true
                )
              }
            >
              Select the {rows.length} shown
            </Button>
            <Button
              size="xs"
              variant="default"
              disabled={!selected.size}
              onClick={() => setSelected(new Set())}
            >
              Clear
            </Button>
            <Decide
              doc={doc}
              keys={[...selected]}
              rows={doc.rows}
              onDone={() => setSelected(new Set())}
            />
            <ApplyPanel waiting={st.approved ?? 0} />
          </Group>
        </Paper>
      ) : (
        <LocalOnly what="Deciding and applying the week's findings" />
      )}
      {groups.length ? (
        groups.map(([g, list]) => (
          <Section key={g} title={`${f.by === 'repo' ? g : (KIND_LABEL[g] ?? g)} (${list.length})`}>
            <DataTable<FrRow>
              rows={list}
              columns={cols(list)}
              rowKey={(r) => r.key}
              rowLabel={(r) => r.title}
              onActivate={(r) => setOpen(r.key)}
              initialSort={{ key: 'p' }}
              minWidth={820}
              dense
            />
          </Section>
        ))
      ) : (
        <Text c="dimmed" mt="md">
          Nothing here for these filters.
        </Text>
      )}
      <Section title="The roles">
        <Roles s={s} />
        <Text size="xs" c="dimmed" mt={4}>
          Acceptance is approved ÷ (approved + dismissed), read from your decisions; the dismissed
          share is each role's false-signal rate (ADR 0009).
        </Text>
      </Section>
      {doc.clusters.filter((c) => !c.kit).length ? (
        <Section title="Capabilities several repos describe">
          <Stack gap={4}>
            {doc.clusters
              .filter((c) => !c.kit)
              .slice(0, 20)
              .map((c) => (
                <Text key={c.id} size="xs">
                  <Mono dim>{c.id}</Mono> {c.repos.join(', ')} — {c.terms.slice(0, 5).join(', ')}
                </Text>
              ))}
          </Stack>
        </Section>
      ) : null}
      <Finding
        row={doc.rows.find((r) => r.key === open) ?? null}
        doc={doc}
        onClose={() => setOpen(null)}
      />
    </>
  );
}

export function FeatureReview() {
  const q = useQuery({
    queryKey: ['features-review'],
    queryFn: () => api<FeatureReviewDoc>('/api/features/review'),
    staleTime: 30_000,
  });
  return (
    <>
      <PageHeader
        title="Feature review"
        description={
          <>
            The week's findings over every repo's feature index and PRD: claims the validator could
            not back, critiques and new features from the critic, libraries the librarian found that
            already do the job, and capabilities the harmonizer would consolidate. Select rows or
            whole groups and decide them at once; approvals become roadmap and feature fragments.
            See{' '}
            <External href={gh.hubFile('docs/FEATURE-REVIEW.md')} size="sm">
              docs/FEATURE-REVIEW.md
            </External>
            .
          </>
        }
      />
      <Load q={q}>
        {(doc) =>
          doc.present ? (
            <Review doc={doc} />
          ) : (
            <Banner tone="info" title="No review yet">
              Run <Mono>{doc.commands?.scan ?? 'tools/dash features review scan'}</Mono> ($0) or{' '}
              <Mono>{doc.commands?.run ?? 'tools/dash features review run --yes'}</Mono> (the
              agents, capped) to write <Mono>_data/feature_review.yml</Mono>.
            </Banner>
          )
        }
      </Load>
    </>
  );
}
