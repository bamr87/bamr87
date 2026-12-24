// The PR queue's ties (tools/fleetcore/prdeps.py, docs/PR-QUEUE.md). First the
// dependency chains — one pull request builds on another's branch, or its
// description says it depends on another — each in the order to merge it, with
// the button that plans it as a merge batch. Then the files two or more pull
// requests change (merge one, read the others again), the pull requests that
// wait on one outside the queue, and the hot paths: files so many pull requests
// change that they are named and tie nothing. Nothing here writes.
import { useState } from 'react';
import { Badge, Group, Paper, Stack, Text, Title } from '@mantine/core';
import type { PrCluster, PrRow, PrShared } from '../api/types';
import { Empty } from '../components/ui';
import { OfferButton, RowLine, ViewLink, type PrCtx } from './PrParts';
import { byPriority, mergeable, offerFor, rowsOf, shortKey } from './prQueueView';

const SHARED_SHOWN = 8;

/** Why a member sits where it does in its cluster's order: what it waits for and what shares its files. */
function why(r: PrRow, inCluster: Set<string>): string {
  const d = r.deps ?? {};
  const parts = [
    ...(d.after ?? []).map(
      (e) => `${e.why === 'stacked' ? 'builds on' : 'depends on'} ${shortKey(e.key)}`
    ),
    ...(d.overlaps ?? [])
      .filter((e) => inCluster.has(e.key))
      .map(
        (e) =>
          `shares ${e.paths.join(', ')}${e.shared > e.paths.length ? ` +${e.shared - e.paths.length}` : ''} with ${shortKey(e.key)}`
      ),
  ];
  return parts.join(' · ');
}

function Cluster({ c, ctx }: { c: PrCluster; ctx: PrCtx }) {
  const members = rowsOf(c.keys, ctx.rows);
  const inCluster = new Set(c.keys);
  const ready = mergeable(members).map((r) => r.key);
  const offer = offerFor(
    'merge',
    c.keys.filter((k) => ready.includes(k)),
    ctx.doc,
    ctx.rows
  );
  return (
    <Paper withBorder p="md" data-cluster={c.id}>
      <Stack gap="xs">
        <Group justify="space-between" wrap="wrap" gap="xs">
          <Group gap="xs" wrap="wrap">
            <Title order={3} fz={14}>
              {c.repos.join(', ')}
            </Title>
            <Badge variant="light" color="gray">{`${c.keys.length} tied`}</Badge>
            {c.strong ? (
              <Badge variant="outline" color="violet">{`${c.strong} stacked or declared`}</Badge>
            ) : null}
            {c.overlaps ? (
              <Badge variant="outline" color="yellow">{`${c.overlaps} sharing files`}</Badge>
            ) : null}
          </Group>
          <Group gap="sm">
            {offer && !offer.keys.length ? (
              <Text size="xs" c="dimmed">
                none of them is ready to merge
              </Text>
            ) : (
              <OfferButton offer={offer} ctx={ctx} />
            )}
            <ViewLink onClick={() => ctx.relate?.(c.keys[0])}>Show in the table</ViewLink>
          </Group>
        </Group>
        <Text size="xs" c="dimmed">
          In the order to merge them: what one builds on first, then the one more build on, then the
          one that shares fewest files, then the oldest.
        </Text>
        <Stack gap={0}>
          {members.map((r, i) => (
            <Stack key={r.key} gap={0} data-step={i + 1}>
              <RowLine
                r={r}
                ctx={ctx}
                extra={<Text size="xs" fw={700} c="dimmed">{`${i + 1}.`}</Text>}
              />
              {why(r, inCluster) ? (
                <Text size="xs" c="dimmed" pl="sm" lineClamp={2}>
                  {why(r, inCluster)}
                </Text>
              ) : null}
            </Stack>
          ))}
        </Stack>
      </Stack>
    </Paper>
  );
}

/** Pull requests that change the same files: the first to merge is fine, the rest may then conflict. */
function Shared({ g, ctx }: { g: PrShared; ctx: PrCtx }) {
  const offer = offerFor(
    'merge',
    mergeable(rowsOf(g.keys, ctx.rows)).map((r) => r.key),
    ctx.doc,
    ctx.rows
  );
  return (
    <Stack gap={2} data-shared={g.keys.join(' ')}>
      <Group justify="space-between" wrap="wrap" gap="xs">
        <Text size="sm">
          <b>{g.repo}</b>
          {`: ${g.paths.join(', ')}${g.files > g.paths.length ? ` and ${g.files - g.paths.length} more` : ''}`}
        </Text>
        {offer && !offer.keys.length ? (
          <Text size="xs" c="dimmed">
            none of them is ready to merge
          </Text>
        ) : (
          <OfferButton offer={offer} ctx={ctx} />
        )}
      </Group>
      {byPriority(rowsOf(g.keys, ctx.rows)).map((r) => (
        <RowLine key={r.key} r={r} ctx={ctx} />
      ))}
    </Stack>
  );
}

export function PrDeps({ ctx }: { ctx: PrCtx }) {
  const { doc } = ctx;
  const clusters = doc.clusters ?? [];
  const shared = doc.shared ?? [];
  const [allShared, setAllShared] = useState(false);
  const outside = doc.rows.filter((r) => (r.deps?.external ?? []).some((e) => e.open));
  const hot = Object.entries(doc.hot_paths ?? {});
  const partial = doc.rows.filter((r) => r.deps?.partial).length;
  const c = doc.counts.deps;
  return (
    <Stack gap="md" data-deps>
      <Text size="sm" c="dimmed" maw={900}>
        {c
          ? `${c.clusters} dependency chain(s): ${c.stacked} pull request(s) build on another's branch and ${c.declared} say they depend on another. ${c.overlapping} change a file another one changes, and ${c.outside} wait on one outside the queue.`
          : null}
        {partial
          ? ` ${partial} pull request(s) have more changed files than were read, so an overlap of theirs may be missing.`
          : ''}
      </Text>
      <Title order={2} fz={15}>
        Dependency chains
      </Title>
      {clusters.length ? (
        clusters.map((cl) => <Cluster key={cl.id} c={cl} ctx={ctx} />)
      ) : (
        <Empty>
          No open pull request builds on another or says it depends on one: each can merge on its
          own.
        </Empty>
      )}
      {shared.length ? (
        <Paper withBorder p="md" data-shared-files>
          <Stack gap="sm">
            <Title order={3} fz={14}>{`Change the same files · ${shared.length}`}</Title>
            <Text size="xs" c="dimmed">
              The first of each set to merge goes in cleanly; then read the others again (update
              their branch, or let JEV resolve a conflict). The merge batch orders them and names
              what to read again after each step.
            </Text>
            {(allShared ? shared : shared.slice(0, SHARED_SHOWN)).map((g) => (
              <Shared key={g.keys.join(' ')} g={g} ctx={ctx} />
            ))}
            {shared.length > SHARED_SHOWN ? (
              <ViewLink onClick={() => setAllShared((v) => !v)}>
                {allShared ? 'Show fewer' : `Show all ${shared.length}`}
              </ViewLink>
            ) : null}
          </Stack>
        </Paper>
      ) : null}
      {outside.length ? (
        <Paper withBorder p="md" data-outside>
          <Stack gap="xs">
            <Title order={3} fz={14}>
              Waiting on a pull request outside the queue
            </Title>
            <Text size="xs" c="dimmed">
              The queue lists the hub and the registry repos; these wait on an open pull request in
              another repo, which merges first.
            </Text>
            {outside.map((r) => (
              <Stack key={r.key} gap={0}>
                <RowLine r={r} ctx={ctx} />
                <Text size="xs" c="dimmed" pl="sm">
                  {(r.deps?.external ?? [])
                    .filter((e) => e.open)
                    .map((e) => `waits on ${e.key} (${e.why})`)
                    .join(' · ')}
                </Text>
              </Stack>
            ))}
          </Stack>
        </Paper>
      ) : null}
      {hot.length ? (
        <Paper withBorder p="md" data-hot>
          <Stack gap="xs">
            <Title order={3} fz={14}>
              Hot paths
            </Title>
            <Text size="xs" c="dimmed">
              Files that four or more open pull requests of one repo change. They tie nothing above,
              or every pull request in the repo would be one cluster; expect each later merge to
              need its base merged in.
            </Text>
            {hot.map(([repo, paths]) => (
              <Text key={repo} size="sm">
                <b>{repo}</b>
                {': '}
                {paths.map((h) => `${h.path} (${h.count})`).join(', ')}
              </Text>
            ))}
          </Stack>
        </Paper>
      ) : null}
    </Stack>
  );
}
