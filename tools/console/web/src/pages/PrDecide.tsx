// The PR queue by decision: one card per group of pull requests that take the
// same decision (the server's groups, tools/fleetcore/prdecide.py), in the order
// a maintainer works them. The questions asked of him come first, with their
// options as buttons; then what is ready for his merge, by kind; then what an
// agent moves, each with the one button that plans it; failing checks are
// grouped by cause, because one fix often covers several pull requests. Within
// a group the rows are in priority order (prdeps.py), and what is ready to merge
// offers a merge batch: a plan in dependency order with the script the maintainer
// runs himself (the console never merges, § 11.2).
import { useState } from 'react';
import { Badge, Group, Paper, Stack, Text, Title } from '@mantine/core';
import type { PrGroup, PrGroupPart, PrHygiene } from '../api/types';
import { Empty } from '../components/ui';
import { OfferButton, QuestionCard, RowLine, ViewLink, WhoBadge, type PrCtx } from './PrParts';
import {
  byPriority,
  groupOffer,
  hygieneOffer,
  mergeable,
  offerFor,
  openQuestions,
  owedByAuthor,
  readyCandidates,
  rowsOf,
} from './prQueueView';
import classes from './PrQueue.module.css';

const SHOWN = 6;

/** The first few rows of a group or a part, and a link that shows the rest in place. */
function Rows({ keys, ctx }: { keys: string[]; ctx: PrCtx }) {
  const [all, setAll] = useState(false);
  const rows = byPriority(rowsOf(keys, ctx.rows));
  const shown = all ? rows : rows.slice(0, SHOWN);
  return (
    <Stack gap={0}>
      {shown.map((r) => <RowLine key={r.key} r={r} ctx={ctx} />)}
      {rows.length > SHOWN ? (
        <ViewLink onClick={() => setAll((v) => !v)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</ViewLink>
      ) : null}
    </Stack>
  );
}

/** The author's group: each pull request with what its author still owes, so a green draft held only by an
 * unticked task is seen from here and not only in its drawer. */
function AuthorRows({ keys, ctx }: { keys: string[]; ctx: PrCtx }) {
  return (
    <Stack gap={6}>
      {byPriority(rowsOf(keys, ctx.rows)).map((r) => {
        const owed = owedByAuthor(r);
        return (
          <Stack key={r.key} gap={0} data-owed={r.key}>
            <RowLine r={r} ctx={ctx} />
            {owed.length ? <Text size="xs" c="dimmed" pl="sm" lineClamp={2}>{`owes: ${owed.join(' · ')}`}</Text> : null}
          </Stack>
        );
      })}
    </Stack>
  );
}

/** A merge batch of the green, mergeable rows among `keys`, highest priority first. */
function batchOffer(keys: string[], ctx: PrCtx) {
  const ready = byPriority(mergeable(rowsOf(keys, ctx.rows))).map((r) => r.key);
  return ready.length > 1 || keys.length > 1 ? offerFor('merge', ready, ctx.doc, ctx.rows) : null;
}

function Part({ g, part, ctx }: { g: PrGroup; part: PrGroupPart; ctx: PrCtx }) {
  // A cause of failure is fixed once, so its button plans the fix for that cause alone; a part of what is ready
  // for the maintainer (releases, ratifications, …) can be merged as one batch.
  const offer =
    g.id === 'fix-checks'
      ? offerFor(g.act, part.keys, ctx.doc, ctx.rows)
      : g.id === 'decide'
        ? batchOffer(part.keys, ctx)
        : null;
  return (
    <Stack gap={4} data-part={part.id}>
      <Group gap="xs" justify="space-between" wrap="wrap">
        <Group gap={6} wrap="nowrap">
          <Text size="sm" fw={600}>{part.title}</Text>
          <Badge size="xs" variant="light" color="gray">{part.count}</Badge>
        </Group>
        <OfferButton offer={offer} ctx={ctx} params={{ task: 'fix-ci' }} />
      </Group>
      <Rows keys={part.keys} ctx={ctx} />
    </Stack>
  );
}

function GroupCard({ g, ctx, onTable }: { g: PrGroup; ctx: PrCtx; onTable: (group: string) => void }) {
  // The author's group has no action of its own; its green drafts can be planned ready, which the maintainer confirms.
  const offer =
    g.id === 'fix-checks'
      ? null
      : g.id === 'author'
        ? offerFor(
            'ready',
            readyCandidates(rowsOf(g.keys, ctx.rows)).map((r) => r.key),
            ctx.doc,
            ctx.rows
          )
        : g.id === 'decide' || g.id === 'agent-merge'
          ? batchOffer(g.keys, ctx)
          : groupOffer(g, ctx.doc, ctx.rows);
  const questions = g.id === 'questions' ? openQuestions(rowsOf(g.keys, ctx.rows)) : [];
  return (
    <Paper withBorder p="md" data-group={g.id}>
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start" wrap="wrap" gap="xs">
          <Group gap="xs" wrap="wrap">
            <Title order={2} fz={15}>{g.title}</Title>
            <Badge variant="light" color="gray" data-group-count>{g.count}</Badge>
            <WhoBadge who={g.who} />
            {g.parts.length > 1 && g.id === 'fix-checks' ? <Text size="xs" c="dimmed">{`${g.parts.length} causes`}</Text> : null}
          </Group>
          <Group gap="sm" wrap="wrap">
            <OfferButton offer={offer} ctx={ctx} />
            <ViewLink onClick={() => onTable(g.id)}>Open in the table</ViewLink>
          </Group>
        </Group>
        <Text size="sm" c="dimmed" maw={900}>{g.hint}</Text>
        {g.id === 'questions' ? (
          <Stack gap="xs">{questions.map(({ row, decision }) => <QuestionCard key={`${row.key}:${decision.id}`} row={row} d={decision} ctx={ctx} />)}</Stack>
        ) : g.parts.length ? (
          <Stack gap="md" className={classes.parts}>{g.parts.map((p) => <Part key={p.id} g={g} part={p} ctx={ctx} />)}</Stack>
        ) : g.id === 'author' ? (
          <AuthorRows keys={g.keys} ctx={ctx} />
        ) : (
          <Rows keys={g.keys} ctx={ctx} />
        )}
      </Stack>
    </Paper>
  );
}

function HygieneLine({ h, ctx }: { h: PrHygiene; ctx: PrCtx }) {
  return (
    <Stack gap={2} data-hygiene={h.id}>
      <Group justify="space-between" wrap="wrap" gap="xs">
        <Group gap={6} wrap="nowrap">
          <Text size="sm" fw={600}>{h.title}</Text>
          <Badge size="xs" variant="light" color="gray">{h.count + (h.blocked?.count ?? 0)}</Badge>
        </Group>
        <OfferButton offer={hygieneOffer(h, ctx.doc, ctx.rows)} ctx={ctx} />
      </Group>
      <Text size="sm" c="dimmed">{h.hint}</Text>
      {h.blocked ? (
        <Text size="xs" c="dimmed">{`${h.blocked.count} more cannot be labelled: ${h.blocked.why} (${h.blocked.repos.map((r) => r.split('/')[1] ?? r).join(', ')}).`}</Text>
      ) : null}
    </Stack>
  );
}

export function PrDecide({ ctx, onTable }: { ctx: PrCtx; onTable: (group: string) => void }) {
  const { doc } = ctx;
  if (!doc.groups.length) return <Empty>No open pull request in the hub or the registry repos.</Empty>;
  return (
    <Stack gap="md" data-decide>
      {doc.groups.map((g) => <GroupCard key={g.id} g={g} ctx={ctx} onTable={onTable} />)}
      {doc.hygiene.length ? (
        <Paper withBorder p="md" data-group="hygiene">
          <Stack gap="sm">
            <Group gap="xs"><Title order={2} fz={15}>What the pull requests say about themselves</Title><WhoBadge who="agent" /></Group>
            <Text size="sm" c="dimmed" maw={900}>A label or a comment that disagrees with the queue's reading. Each is work an agent can close; none of it changes who merges.</Text>
            {doc.hygiene.map((h) => <HygieneLine key={h.id} h={h} ctx={ctx} />)}
          </Stack>
        </Paper>
      ) : null}
    </Stack>
  );
}
