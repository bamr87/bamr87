// The release notes: every pending release of the fleet compiled change by change, and what the
// reviewer agent says about each (/api/releases; tools/fleetcore/releasenotes.py,
// tools/console/release_notes.py, docs/RELEASE-NOTES.md).
//
// A release is an open release-please pull request. The compile is a program: the changelog, then the
// commit and the pull request behind each entry, the bump the changes call for and the flags. The review
// is local:release-notes, one capped tool-less session a release (the releases-review op, behind the
// spend confirm): a summary, the highlights and risks, each citing the changes it rests on, and a
// verdict. A review is kept until the release changes. Nothing here writes to GitHub: merging a release
// stays the maintainer's, on GitHub.
import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import {
  Anchor,
  Badge,
  Button,
  Chip,
  CopyButton,
  Divider,
  Group,
  List,
  Paper,
  Stack,
  Table,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { useQueryClient } from '@tanstack/react-query';
import {
  IconAlertTriangle,
  IconCheck,
  IconCopy,
  IconGitPullRequest,
  IconSearch,
  IconSparkles,
} from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { api } from '../api/client';
import { useReleaseNotes } from '../api/hooks';
import type { Release, ReleaseNotes } from '../api/types';
import { SimpleGrid } from '../components/Layout';
import {
  Banner,
  Empty,
  External,
  Load,
  LocalOnly,
  PageHeader,
  Section,
  StatTile,
  Status,
} from '../components/ui';
import { RunButton } from '../jobs/RunButton';
import { repoName } from '../lib/format';
import { to } from '../lib/links';
import {
  SHOWS,
  SHOW_LABEL,
  STATE_LABEL,
  VERDICT_LABEL,
  VERDICT_TONE,
  asShow,
  counts,
  filtered,
  ordered,
  refOf,
  shortKey,
  sizeText,
  spent,
  verdictOf,
  versionText,
} from './releasesView';

const BUMP_COLOR: Record<string, string> = {
  major: 'red',
  minor: 'blue',
  patch: 'gray',
  initial: 'grape',
};
const usd = (n: number | null | undefined) => (n == null ? '—' : `$${n.toFixed(n < 1 ? 4 : 2)}`);

function Refs({ r, refs }: { r: Release; refs: string[] }) {
  return (
    <>
      {refs.map((ref) => {
        const hit = refOf(r, ref);
        return (
          <Tooltip key={ref} label={hit?.entry.text ?? ref} multiline maw={360}>
            <Badge
              size="xs"
              variant="outline"
              color="gray"
              ff="monospace"
              component={hit?.url ? 'a' : 'span'}
              {...(hit?.url ? { href: hit.url, target: '_blank', rel: 'noopener noreferrer' } : {})}
              data-ref={ref}
            >
              {hit?.label ?? ref}
            </Badge>
          </Tooltip>
        );
      })}
    </>
  );
}

function Review({ r, label }: { r: Release; label: string }) {
  const rv = r.review;
  if (r.review_state === 'none' || !rv) {
    return (
      <Group gap="sm" mt="sm" data-review="none">
        <Text size="sm" c="dimmed">
          No review yet. The agent reads the changes below and writes a summary, the highlights, the
          risks and a verdict.
        </Text>
        <RunButton
          op="releases-review"
          params={{ pr: r.key }}
          leftSection={<IconSparkles size={14} />}
        >
          Review this one
        </RunButton>
      </Group>
    );
  }
  const stale = r.review_state === 'stale';
  return (
    <Stack gap={8} mt="sm" data-review={r.review_state}>
      {stale ? (
        <Group gap="sm" justify="space-between" wrap="wrap">
          <Text size="sm" c="var(--warning)">
            <IconAlertTriangle size={14} style={{ verticalAlign: -2 }} /> The release changed since
            its review of {rv.version_reviewed ?? 'an earlier version'}: what follows may be out of
            date.
          </Text>
          <RunButton
            op="releases-review"
            params={{ pr: r.key }}
            leftSection={<IconSparkles size={14} />}
          >
            Review again
          </RunButton>
        </Group>
      ) : null}
      <Text size="sm" c={stale ? 'dimmed' : undefined} data-summary>
        {rv.summary}
      </Text>
      {rv.highlights.length ? (
        <List size="sm" spacing={6} data-highlights>
          {rv.highlights.map((h, i) => (
            <List.Item key={i}>
              <Group gap={6} wrap="wrap" align="baseline">
                <Text span size="sm" fw={600}>
                  {h.title}
                </Text>
                <Refs r={r} refs={h.refs} />
              </Group>
              {h.text ? (
                <Text size="sm" c="dimmed">
                  {h.text}
                </Text>
              ) : null}
            </List.Item>
          ))}
        </List>
      ) : null}
      {rv.risks.length ? (
        <Stack gap={4} data-risks>
          {rv.risks.map((k, i) => (
            <Group key={i} gap={6} wrap="nowrap" align="flex-start">
              <IconAlertTriangle
                size={14}
                color="var(--warning)"
                style={{ flexShrink: 0, marginTop: 3 }}
              />
              <Text size="sm">
                {k.text} <Refs r={r} refs={k.refs} />
              </Text>
            </Group>
          ))}
        </Stack>
      ) : null}
      {rv.why ? (
        <Text size="sm">
          <Text span fw={600}>
            Why {VERDICT_LABEL[rv.verdict].toLowerCase()}:
          </Text>{' '}
          {rv.why}
        </Text>
      ) : null}
      {rv.version?.note ? (
        <Text size="xs" c={rv.version.ok ? 'dimmed' : 'var(--warning)'}>
          Version: {rv.version.note}
        </Text>
      ) : null}
      <Text size="xs" c="dimmed">
        Reviewed by {rv.model} on {rv.at.slice(0, 16).replace('T', ' ')} UTC · risk {rv.risk}
        {rv.audience ? ` · for ${rv.audience}` : ''} · {usd(rv.cost_usd)} {label}
        {rv.dropped
          ? ` · ${rv.dropped} point(s) set aside because they cited no change of this release`
          : ''}
      </Text>
    </Stack>
  );
}

function Changes({ r }: { r: Release }) {
  const [open, setOpen] = useState(r.review_state !== 'current');
  const many = r.components.length > 1;
  if (!r.counts.entries) {
    return (
      <Text size="sm" c="dimmed" mt="sm">
        {r.unread
          ? 'Its changelog has not been read yet: Read GitHub now.'
          : 'Its description lists no changes in a form this page reads.'}
      </Text>
    );
  }
  return (
    <Stack gap={6} mt="sm">
      <Group gap="xs">
        <Button
          size="compact-xs"
          variant="subtle"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          data-changes-toggle
        >
          {open ? 'Hide' : 'Show'} the {r.counts.entries} change{r.counts.entries === 1 ? '' : 's'}
        </Button>
        <Text size="xs" c="dimmed">
          {Object.entries(r.counts.kinds)
            .map(([k, n]) => `${n} ${k}`)
            .join(' · ')}
          {r.counts.no_pr ? ` · ${r.counts.no_pr} without a pull request` : ''}
        </Text>
      </Group>
      {open
        ? r.components.map((c, ci) => (
            <Stack key={ci} gap={6} data-changes>
              {many ? (
                <Text size="sm" fw={600}>
                  {c.name ?? 'component'} {c.previous ? `${c.previous} → ` : ''}
                  {c.version}
                </Text>
              ) : null}
              {c.sections.map((s, si) => (
                <Stack key={si} gap={4}>
                  <Text size="xs" fw={700} tt="uppercase" c="dimmed">
                    {s.title}
                  </Text>
                  {s.items.map((e) => {
                    const pr = e.change?.pr;
                    const size = sizeText(e);
                    return (
                      <Stack
                        key={e.id}
                        gap={0}
                        pl="sm"
                        style={{ borderLeft: '2px solid var(--mantine-color-default-border)' }}
                        data-entry={e.id}
                      >
                        <Group gap={6} wrap="wrap" align="baseline">
                          {e.scope ? (
                            <Badge size="xs" variant="light" color="gray">
                              {e.scope}
                            </Badge>
                          ) : null}
                          <Text span size="sm">
                            {e.text}
                          </Text>
                          {e.repeat ? (
                            <Tooltip
                              label={`The changelog lists this ${e.repeat} times (${(e.also ?? []).join(', ')})`}
                            >
                              <Badge size="xs" color="yellow" variant="light">
                                ×{e.repeat}
                              </Badge>
                            </Tooltip>
                          ) : null}
                        </Group>
                        <Group gap={8} wrap="wrap">
                          {pr ? (
                            <Text size="xs">
                              <External href={e.pr_url ?? pr.url} size="xs">
                                #{pr.number}
                              </External>{' '}
                              {pr.title}
                              {pr.author ? ` · ${pr.author}` : ''}
                            </Text>
                          ) : e.commit_url ? (
                            <Text size="xs" c="dimmed">
                              <External href={e.commit_url} size="xs">
                                {e.id}
                              </External>{' '}
                              {e.change?.headline ?? 'a commit with no pull request'}
                            </Text>
                          ) : (
                            <Text size="xs" c="dimmed">
                              no commit or pull request named
                            </Text>
                          )}
                          {size ? (
                            <Text size="xs" c="dimmed">
                              {size}
                            </Text>
                          ) : null}
                        </Group>
                        {pr?.body ? (
                          <Text size="xs" c="dimmed" lineClamp={2} title={pr.body}>
                            {pr.body}
                          </Text>
                        ) : null}
                      </Stack>
                    );
                  })}
                </Stack>
              ))}
            </Stack>
          ))
        : null}
    </Stack>
  );
}

function ReleaseCard({ r, doc }: { r: Release; doc: ReleaseNotes }) {
  const v = verdictOf(r);
  return (
    <Paper withBorder p="md" data-release={r.key}>
      <Group justify="space-between" align="flex-start" wrap="wrap" gap="sm">
        <Stack gap={4}>
          <Group gap="xs" wrap="wrap" align="center">
            <Text fw={700}>{repoName(r.repo)}</Text>
            <Text ff="monospace" size="sm">
              {versionText(r)}
            </Text>
            {r.bump ? (
              <Badge size="sm" variant="light" color={BUMP_COLOR[r.bump] ?? 'gray'}>
                {r.bump}
              </Badge>
            ) : null}
            {v ? (
              <Status tone={VERDICT_TONE[v]}>{VERDICT_LABEL[v]}</Status>
            ) : (
              <Status tone={r.review_state === 'stale' ? 'warn' : 'info'}>
                {STATE_LABEL[r.review_state]}
              </Status>
            )}
          </Group>
          <Group gap={8} wrap="wrap">
            <Text size="xs">
              <External href={r.url} size="xs">
                {shortKey(r.key)}
              </External>
            </Text>
            <Text size="xs" c="dimmed">
              checks {r.checks ?? 'unknown'}
              {r.date ? ` · ${r.date}` : ''}
              {r.age_days != null ? ` · open ${r.age_days} day${r.age_days === 1 ? '' : 's'}` : ''}
            </Text>
            {r.compare_url ? (
              <Text size="xs">
                <External href={r.compare_url} size="xs">
                  compare
                </External>
              </Text>
            ) : null}
          </Group>
          {r.flags.length ? (
            <Group gap={4} wrap="wrap" data-flags>
              {r.flags.map((f) => (
                <Tooltip key={f} label={doc.flags[f] ?? f}>
                  <Badge
                    size="xs"
                    color={f === 'breaking' || f === 'bump-low' ? 'red' : 'yellow'}
                    variant="light"
                  >
                    {f}
                  </Badge>
                </Tooltip>
              ))}
            </Group>
          ) : null}
        </Stack>
        <Group gap="xs">
          <CopyButton value={r.markdown}>
            {({ copied, copy }) => (
              <Button
                size="xs"
                variant="default"
                onClick={copy}
                leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                data-copy-notes
              >
                {copied ? 'Copied' : 'Copy the notes'}
              </Button>
            )}
          </CopyButton>
          <Button
            size="xs"
            variant="default"
            component={Link}
            to={to.prs({ view: 'all', kind: 'release', pr: r.key })}
            leftSection={<IconGitPullRequest size={14} />}
          >
            In the PR queue
          </Button>
        </Group>
      </Group>
      <Review r={r} label={doc.review.cost_label} />
      <Divider my="sm" />
      <Changes r={r} />
    </Paper>
  );
}

function Runs({ doc }: { doc: ReleaseNotes }) {
  if (!doc.runs.length) return null;
  const runs = [...doc.runs].reverse();
  return (
    <Section
      title="Review runs"
      description={`The reviewer's last ${runs.length} session(s): ${usd(spent(doc.runs))} in all, ${doc.review.cost_label}. Each one is also in the AI ledger.`}
    >
      <Table.ScrollContainer minWidth={560}>
        <Table striped fz="sm" data-runs>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>When (UTC)</Table.Th>
              <Table.Th>Release</Table.Th>
              <Table.Th>Verdict</Table.Th>
              <Table.Th>Model</Table.Th>
              <Table.Th>Cost</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {runs.map((x, i) => (
              <Table.Tr key={i}>
                <Table.Td>{x.at.slice(0, 16).replace('T', ' ')}</Table.Td>
                <Table.Td>
                  <Text size="sm" ff="monospace">
                    {shortKey(x.key)}
                  </Text>
                  {x.version ? (
                    <Text span size="xs" c="dimmed">
                      {' '}
                      {x.version}
                    </Text>
                  ) : null}
                </Table.Td>
                <Table.Td>
                  {x.verdict ? (
                    <Status tone={VERDICT_TONE[x.verdict]}>{x.verdict}</Status>
                  ) : (
                    <Text size="xs" c="var(--critical)" title={x.error}>
                      no usable review
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size="xs">{x.model}</Text>
                </Table.Td>
                <Table.Td>{usd(x.cost_usd)}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Section>
  );
}

function Page({ doc }: { doc: ReleaseNotes }) {
  const [sp, setSp] = useSearchParams();
  const show = asShow(sp.get('show'));
  const q = sp.get('q') ?? '';
  const all = useMemo(() => ordered(doc.releases), [doc.releases]);
  const rows = useMemo(() => filtered(all, show, q), [all, show, q]);
  const n = useMemo(() => counts(all), [all]);
  const c = doc.counts;
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(sp);
    if (v && v !== 'all') next.set(k, v);
    else next.delete(k);
    setSp(next, { replace: true });
  };
  const due = c.reviews.none + c.reviews.stale;
  return (
    <Stack gap="md">
      {doc.warnings.map((w, i) => (
        <Banner key={`w${i}`} tone="warn">
          {w}
        </Banner>
      ))}
      {doc.errors.slice(0, 3).map((e, i) => (
        <Banner key={`e${i}`} tone="crit" title={`GitHub: ${e.kind}`}>
          {e.message}
        </Banner>
      ))}
      {!doc.review.enabled ? (
        <Banner tone="info" title="The reviewer is off">
          _data/fleet.yml release_notes.review.enabled is false: the releases are compiled, and
          nobody reviews them.
        </Banner>
      ) : null}
      <SimpleGrid cols={{ base: 2, sm: 4 }} data-release-counts>
        <StatTile
          label="Pending releases"
          value={c.releases}
          sub={`in ${c.repos} repo${c.repos === 1 ? '' : 's'}`}
        />
        <StatTile
          label="Changes"
          value={c.entries}
          sub={`${c.user_facing} a user notices${c.breaking ? ` · ${c.breaking} breaking` : ''}`}
          tone={c.breaking ? 'crit' : undefined}
        />
        <StatTile
          label="Reviewed"
          value={`${c.reviews.current} of ${c.releases}`}
          sub={
            due
              ? `${c.reviews.stale} changed since · ${c.reviews.none} not yet`
              : 'every one is current'
          }
        />
        <StatTile
          label="Verdicts"
          value={`${c.verdicts.ship} ship`}
          sub={`${c.verdicts.check} check · ${c.verdicts.hold} hold`}
          tone={c.verdicts.hold ? 'crit' : undefined}
        />
      </SimpleGrid>
      <Group gap="sm" wrap="wrap">
        {/* Chips, not a segmented control: they wrap on a phone instead of running off the edge. */}
        <Chip.Group value={show} onChange={(v) => set('show', String(v))}>
          <Group gap={6} wrap="wrap" role="radiogroup" aria-label="Show" data-release-filters>
            {SHOWS.map((s) => (
              <Chip
                key={s}
                value={s}
                size="xs"
                variant="outline"
              >{`${SHOW_LABEL[s]} ${n[s]}`}</Chip>
            ))}
          </Group>
        </Chip.Group>
        <TextInput
          size="xs"
          w={240}
          placeholder="Repo, title or version"
          leftSection={<IconSearch size={14} />}
          value={q}
          onChange={(e) => set('q', e.currentTarget.value)}
          aria-label="Search the releases"
        />
      </Group>
      {rows.length ? (
        rows.map((r) => <ReleaseCard key={r.key} r={r} doc={doc} />)
      ) : (
        <Empty>
          {doc.releases.length
            ? 'No release matches.'
            : 'No release pull request is open across the fleet: every change is released.'}
        </Empty>
      )}
      <Runs doc={doc} />
      <Text size="xs" c="dimmed">
        Compiled {doc.generated_at.slice(0, 16).replace('T', ' ')} UTC from the PR queue's release
        pull requests; a changelog is read again after {Math.round(doc.read.ttl_s / 60)} minutes or
        when its pull request changes. The reviewer is {doc.review.model}, capped at $
        {doc.review.budget_usd.toFixed(2)} a release ({doc.review.cost_label}).{' '}
        <Anchor component={Link} to={to.prs({ view: 'all', kind: 'release' })} size="xs">
          Release pull requests in the PR queue
        </Anchor>
      </Text>
    </Stack>
  );
}

export function Releases() {
  const local = hasConsole();
  const notes = useReleaseNotes(local);
  const qc = useQueryClient();
  const [reading, setReading] = useState(false);
  // One forced read into the cache the page renders; later refetches go back to `auto`.
  const readNow = async () => {
    setReading(true);
    try {
      qc.setQueryData(
        ['releases', 'auto'],
        await api<ReleaseNotes>('/api/releases?refresh=force&budget=60')
      );
    } catch (e) {
      notifications.show({
        color: 'red',
        title: 'Could not read GitHub',
        message: (e as Error).message,
        autoClose: 9000,
      });
    } finally {
      setReading(false);
    }
  };
  const doc = notes.data;
  const due = doc ? doc.counts.reviews.none + doc.counts.reviews.stale : 0;
  return (
    <>
      <PageHeader
        title="Releases"
        badges={
          doc ? (
            <Status
              tone={
                doc.status === 'fresh' ? 'good' : doc.status === 'unavailable' ? 'crit' : 'warn'
              }
            >
              {doc.status}
            </Status>
          ) : null
        }
        description="Every pending release of the fleet, change by change: the version and the bump its changes call for, each change with the pull request behind it, and what the reviewer agent says about shipping it — a summary, the highlights, the risks and a verdict. Merging a release stays yours, on GitHub."
        actions={
          local ? (
            <>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconGitPullRequest size={14} />}
                loading={reading || notes.isFetching}
                onClick={() => void readNow()}
              >
                Read GitHub now
              </Button>
              <RunButton
                op="releases-review"
                leftSection={<IconSparkles size={14} />}
                disabled={Boolean(doc && !due)}
              >
                {doc && due ? `Review the ${due} with the agent` : 'Review with the agent'}
              </RunButton>
            </>
          ) : null
        }
      />
      {!local ? (
        <LocalOnly what="The release notes read GitHub under the console's own identity, and the agent's reviews stay on the operator's machine, so they are never published" />
      ) : (
        <Load q={notes}>{(d) => <Page doc={d} />}</Load>
      )}
    </>
  );
}
