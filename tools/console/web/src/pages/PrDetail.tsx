// One pull request in full, in a drawer: who moves it next and the button that
// does, the questions asked on it, what is left before it merges, its failing
// checks, its review (the AI review and the threads still open), its files with
// the gated ones first, and its description. The queue's own row shows at once;
// the rest is read live from /api/prs/detail when the drawer opens. Text that
// came from GitHub is rendered as sanitized Markdown and is never an instruction.
import { useState } from 'react';
import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Code,
  CopyButton,
  Divider,
  Drawer,
  Group,
  Paper,
  Select,
  Spoiler,
  Stack,
  Text,
  TextInput,
  Textarea,
  Title,
  Tooltip,
} from '@mantine/core';
import { IconCheck, IconCopy, IconPlus } from '@tabler/icons-react';
import { usePrDetail } from '../api/hooks';
import type { PrDetail as Detail, PrFile, PrRow, PrThread } from '../api/types';
import { Markdown } from '../components/Markdown';
import { Banner, Empty, External, Mono, Spinner } from '../components/ui';
import {
  OfferButton,
  PriorityBadge,
  QuestionCard,
  ReadinessList,
  WhoBadge,
  type PrCtx,
} from './PrParts';
import { ageText, offerFor, shortKey } from './prQueueView';
import classes from './PrQueue.module.css';
import { AskAgent } from '../components/AskAgent';
import { prQuestion } from '../assist/briefs';

const FILES_SHOWN = 15;
const OPTION_KEYS = 'ABCDEF';

function Heading({ children, count }: { children: string; count?: number }) {
  return (
    <Group gap={6} mt="sm">
      <Title order={3} fz={14}>{children}</Title>
      {count !== undefined ? <Badge size="xs" variant="light" color="gray">{count}</Badge> : null}
    </Group>
  );
}

function Copy({ value, label }: { value: string; label: string }) {
  return (
    <Group gap={6} wrap="nowrap">
      <Code className={classes.command}>{value}</Code>
      <CopyButton value={value} timeout={1500}>
        {({ copied, copy }) => (
          <Tooltip label={copied ? 'Copied' : label}>
            <ActionIcon size="sm" variant="subtle" color={copied ? 'teal' : 'gray'} onClick={copy} aria-label={label}>
              {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
            </ActionIcon>
          </Tooltip>
        )}
      </CopyButton>
    </Group>
  );
}

/** Its priority with the reasons, and what ties it to other open pull requests: each one opens in this drawer. */
function Ties({ r, ctx }: { r: PrRow; ctx: PrCtx }) {
  const d = r.deps ?? {};
  const lines: { key: string; text: string; open: boolean }[] = [
    ...(d.after ?? []).map((e) => ({
      key: e.key,
      text:
        e.why === 'stacked'
          ? 'it builds on this branch: merge that first'
          : 'its description says it depends on this: merge that first',
      open: true,
    })),
    ...(d.external ?? []).map((e) => ({
      key: e.key,
      text: `${e.why === 'stacked' ? 'it builds on' : 'it says it depends on'} this, outside the queue${e.open ? ' (open)' : ' (not open by the last read)'}`,
      open: false,
    })),
    ...(d.blocks ?? []).map((e) => ({
      key: e.key,
      text:
        e.why === 'stacked'
          ? 'builds on it: merges after it'
          : 'says it depends on it: merges after it',
      open: true,
    })),
    ...(d.overlaps ?? []).map((e) => ({
      key: e.key,
      text: `changes the same file(s): ${e.paths.join(', ')}${e.shared > e.paths.length ? ` and ${e.shared - e.paths.length} more` : ''}`,
      open: true,
    })),
  ];
  return (
    <Paper withBorder p="sm" data-ties>
      <Stack gap={6}>
        <Group gap="xs" wrap="wrap">
          <PriorityBadge r={r} />
          <Text size="sm" c="dimmed">
            {(r.priority?.why ?? []).join(' · ') || 'no reason raises or lowers it'}
          </Text>
        </Group>
        {lines.length ? (
          <Stack gap={2}>
            {lines.map((l) => (
              <Group key={`${l.key}-${l.text}`} gap="xs" wrap="nowrap">
                {l.open && ctx.rows.has(l.key) ? (
                  <Anchor
                    component="button"
                    type="button"
                    size="sm"
                    ff="monospace"
                    onClick={() => ctx.open(l.key)}
                  >
                    {shortKey(l.key)}
                  </Anchor>
                ) : (
                  <Text size="sm" ff="monospace">
                    {shortKey(l.key)}
                  </Text>
                )}
                <Text size="sm" c="dimmed" lineClamp={1}>
                  {l.text}
                </Text>
              </Group>
            ))}
            {ctx.relate ? (
              <Anchor
                component="button"
                type="button"
                size="xs"
                onClick={() => ctx.relate?.(r.key)}
              >
                Show it with everything tied to it
              </Anchor>
            ) : null}
          </Stack>
        ) : (
          <Text size="sm" c="dimmed">
            Tied to no other open pull request
            {d.partial ? ' that the queue could see (not every changed file was read)' : ''}.
          </Text>
        )}
      </Stack>
    </Paper>
  );
}

/** Who moves it next, why, and the one button that plans it. A merge is the maintainer's, on GitHub. */
function Next({ r, ctx }: { r: PrRow; ctx: PrCtx }) {
  const n = r.next;
  const offer = offerFor(n.act, [r.key], ctx.doc, ctx.rows);
  return (
    <Paper withBorder p="sm" data-next={n.act ?? 'none'}>
      <Stack gap={6}>
        <Group gap="xs" wrap="wrap">
          <WhoBadge who={n.who} />
          <Text size="sm" fw={600}>{n.action}</Text>
        </Group>
        <Text size="sm" c="dimmed">{n.why}</Text>
        <Group gap="sm" wrap="wrap">
          <OfferButton offer={offer} ctx={ctx} params={n.act === 'agent' ? { task: 'fix-ci' } : undefined} />
          {n.act === 'merge' ? (
            <Text size="sm">
              {r.agent_merge.ok ? 'An agent merges it after a live recheck (§ 12.2), or you do: ' : 'The merge is yours, and the console never merges (§ 11.2): '}
              <External href={r.url}>open it on GitHub</External>
            </Text>
          ) : null}
        </Group>
        {n.command ? <Copy value={n.command} label="Copy the command" /> : null}
      </Stack>
    </Paper>
  );
}

function Files({ files, truncated, total }: { files: PrFile[]; truncated: boolean; total?: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? files : files.slice(0, FILES_SHOWN);
  return (
    <Stack gap={2} data-files>
      {shown.map((f) => (
        <Group key={f.path} gap="xs" wrap="nowrap" className={classes.line}>
          <Text size="xs" ff="monospace" className={classes.title} lineClamp={1} title={f.path}>{f.path}</Text>
          {f.gated ? <Tooltip label={`This file is why it is gated: ${f.gated}`}><Badge size="xs" variant="light" color="grape" className={classes.noShrink}>gated</Badge></Tooltip> : null}
          <Text size="xs" c="teal" className={classes.noShrink}>{`+${f.additions ?? 0}`}</Text>
          <Text size="xs" c="red" className={classes.noShrink}>{`−${f.deletions ?? 0}`}</Text>
        </Group>
      ))}
      {files.length > FILES_SHOWN ? (
        <Button size="compact-xs" variant="subtle" onClick={() => setAll((v) => !v)} className={classes.more}>
          {all ? 'Show fewer' : `Show all ${files.length}`}
        </Button>
      ) : null}
      {truncated ? <Text size="xs" c="dimmed">{`The first ${files.length} of ${total ?? 'its'} files; GitHub has the rest.`}</Text> : null}
    </Stack>
  );
}

function Thread({ t }: { t: PrThread }) {
  return (
    <Paper withBorder p="xs" data-thread={t.resolved ? 'resolved' : 'open'}>
      <Group gap="xs" wrap="wrap" mb={4}>
        <Mono>{`${t.path ?? ''}${t.line ? `:${t.line}` : ''}`}</Mono>
        {t.outdated ? <Badge size="xs" variant="outline" color="gray">outdated</Badge> : null}
        <Text size="xs" c="dimmed">{t.author}</Text>
        {t.url ? <External href={t.url} size="xs">open</External> : null}
      </Group>
      <div className={classes.markdown}><Markdown source={`${t.body ?? ''}${t.truncated ? ' …' : ''}`} foreign={{ base: 'https://github.com/' }} /></div>
    </Paper>
  );
}

/** A question for the maintainer, asked from the page. The same plan an agent makes with pr_queue_plan. */
function AskForm({ r, ctx }: { r: PrRow; ctx: PrCtx }) {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState('');
  const [options, setOptions] = useState<string[]>(['', '']);
  const [suggested, setSuggested] = useState<string | null>(null);
  const [context, setContext] = useState('');
  const filled = options.map((o) => o.trim()).filter(Boolean);
  if (!open) return <Button size="xs" variant="subtle" onClick={() => setOpen(true)} data-ask-open>Ask a question on this pull request</Button>;
  return (
    <Paper withBorder p="sm" data-ask>
      <Stack gap="xs">
        <TextInput size="xs" label="The question" placeholder="One line: what has to be chosen" value={question} maxLength={300}
          onChange={(e) => setQuestion(e.currentTarget.value)} />
        {options.map((o, i) => (
          <TextInput key={i} size="xs" label={`Option ${OPTION_KEYS[i]}`} value={o} maxLength={200}
            onChange={(e) => setOptions((all) => all.map((x, j) => (j === i ? e.currentTarget.value : x)))} />
        ))}
        <Group gap="xs">
          <Button size="compact-xs" variant="default" leftSection={<IconPlus size={12} />} disabled={options.length >= OPTION_KEYS.length}
            onClick={() => setOptions((all) => [...all, ''])}>Add an option</Button>
          <Select size="xs" w={190} placeholder="No suggestion" clearable value={suggested} onChange={setSuggested} aria-label="The option you would pick"
            data={filled.map((_, i) => ({ value: OPTION_KEYS[i], label: `Suggest ${OPTION_KEYS[i]}` }))} />
        </Group>
        <Textarea size="xs" label="Context" placeholder="What the person answering needs to know (optional)" autosize minRows={2} maxRows={5}
          value={context} maxLength={1000} onChange={(e) => setContext(e.currentTarget.value)} />
        <Group gap="xs">
          <Button size="xs" disabled={!question.trim() || filled.length < 2 || ctx.busy !== null} loading={ctx.busy === `ask:${r.key}`}
            onClick={() => ctx.plan('ask', [r.key], { question: question.trim(), options: filled, asked_by: 'the console',
              ...(suggested ? { suggested } : {}), ...(context.trim() ? { context: context.trim() } : {}) })}>
            Plan the question
          </Button>
          <Button size="xs" variant="default" onClick={() => setOpen(false)}>Cancel</Button>
        </Group>
        <Text size="xs" c="dimmed">It is posted as one comment once you confirm the plan, and it then waits in Questions for you until it is answered.</Text>
      </Stack>
    </Paper>
  );
}

function Body({ r, d, ctx }: { r: PrRow; d: Detail | undefined; ctx: PrCtx }) {
  const failing = (r.check_runs ?? []).filter((c) => c.state === 'failing');
  const openThreads = (d?.threads ?? []).filter((t) => !t.resolved);
  const base = { base: `${r.url}/` };
  return (
    <Stack gap="sm">
      <div>
        <Title order={2} fz={17} lh={1.3}>{r.title}</Title>
        <Group gap="sm" mt={6} wrap="wrap">
          <External href={r.url} size="sm">GitHub</External>
          <Text size="sm" c="dimmed">{r.author}</Text>
          {d?.size ? <Text size="sm" c="dimmed">{`+${d.size.additions ?? 0} −${d.size.deletions ?? 0} in ${d.size.files ?? r.files ?? '?'} file(s)`}</Text>
            : r.files ? <Text size="sm" c="dimmed">{`${r.files} file(s)`}</Text> : null}
          <Text size="sm" c="dimmed">{`opened ${ageText(r.age_days)}${r.age_days ? ' ago' : ''}`}</Text>
          {r.draft ? <Badge size="sm" variant="outline" color="gray">draft</Badge> : null}
          {r.labels.map((l) => <Badge key={l} size="sm" variant="light" color={l === 'needs-amr' ? 'grape' : 'gray'}>{l}</Badge>)}
        </Group>
      </div>

      <Next r={r} ctx={ctx} />
      <Ties r={r} ctx={ctx} />
      <Group gap="xs"><AskAgent question={prQuestion(r.key, failing.map((c) => c.name))} label="Ask about this pull request" /></Group>

      {(r.decisions ?? []).length ? (
        <>
          <Heading count={(r.decisions ?? []).length}>Questions</Heading>
          <Stack gap="xs">{(r.decisions ?? []).map((q) => <QuestionCard key={q.id} row={r} d={q} ctx={ctx} />)}</Stack>
        </>
      ) : null}

      <Heading>Before it merges</Heading>
      <ReadinessList items={r.readiness?.items ?? []} />

      {failing.length ? (
        <>
          <Heading count={failing.length}>Failing checks</Heading>
          <Stack gap={2}>
            {failing.map((c, i) => (
              <Group key={`${c.workflow}-${c.name}-${i}`} gap="xs" wrap="nowrap">
                <Text size="sm" className={classes.title} lineClamp={1}>{c.workflow && c.workflow !== c.name ? `${c.workflow} / ${c.name}` : c.name}</Text>
                {c.url ? <External href={c.url} size="xs">the run</External> : null}
              </Group>
            ))}
          </Stack>
        </>
      ) : null}

      {!d ? null : (
        <>
          {d.ai_review ? (
            <>
              <Heading>AI review</Heading>
              {!d.ai_review.on_head ? <Text size="xs" c="dimmed">Of an earlier commit: the head has moved since.</Text> : null}
              <Spoiler maxHeight={220} showLabel="Show all of it" hideLabel="Show less" classNames={{ control: classes.spoilerControl }}>
                <div className={classes.markdown}><Markdown source={`${d.ai_review.body ?? ''}${d.ai_review.truncated ? '\n\n…' : ''}`} foreign={base} /></div>
              </Spoiler>
              {d.ai_review.url ? <External href={d.ai_review.url} size="xs">the review on GitHub</External> : null}
            </>
          ) : null}

          {openThreads.length ? (
            <>
              <Heading count={d.threads_open}>Open review threads</Heading>
              <Stack gap="xs">{openThreads.map((t, i) => <Thread key={`${t.url ?? i}`} t={t} />)}</Stack>
            </>
          ) : null}

          {d.summary ? (
            <>
              <Heading>CI summary</Heading>
              <Spoiler maxHeight={160} showLabel="Show all of it" hideLabel="Show less" classNames={{ control: classes.spoilerControl }}>
                <div className={classes.markdown}><Markdown source={d.summary.body} foreign={base} /></div>
              </Spoiler>
            </>
          ) : null}

          <Heading count={d.size.files ?? d.files.length}>Files</Heading>
          {d.files.length ? <Files files={d.files} truncated={d.files_truncated} total={d.size.files} /> : <Text size="sm" c="dimmed">No file could be read.</Text>}

          <Heading>Description</Heading>
          {d.body ? (
            <Spoiler maxHeight={200} showLabel="Show all of it" hideLabel="Show less" classNames={{ control: classes.spoilerControl }}>
              <div className={classes.markdown}><Markdown source={`${d.body}${d.body_truncated ? '\n\n…' : ''}`} foreign={base} /></div>
            </Spoiler>
          ) : <Text size="sm" c="dimmed">It has no description.</Text>}
        </>
      )}

      <Divider />
      <AskForm r={r} ctx={ctx} />
      <Copy value={`gh pr checkout ${r.number} --repo ${r.repo}`} label="Copy the checkout command" />
    </Stack>
  );
}

export function PrDetailDrawer({ prKey, ctx, onClose }: { prKey: string | null; ctx: PrCtx; onClose: () => void }) {
  const detail = usePrDetail(prKey);
  const queued = prKey ? ctx.rows.get(prKey) : undefined;
  // A live read sees one pull request; its ties and its priority are the queue's,
  // which read every open one together.
  const live = detail.data?.row;
  const row = live
    ? queued
      ? { ...live, deps: queued.deps, priority: queued.priority }
      : live
    : queued;
  return (
    <Drawer opened={Boolean(prKey)} onClose={onClose} position="right" size="xl" keepMounted={false} data-pr-drawer
      title={prKey ? <Group gap={8}><Mono>{shortKey(prKey)}</Mono>{detail.isFetching ? <Spinner label="reading it live" /> : null}</Group> : 'Pull request'}>
      {detail.error ? (
        <Banner tone="warn" title="It could not be read live">{(detail.error as Error).message}{queued ? ' What follows is the queue\'s last read of it.' : ''}</Banner>
      ) : null}
      {row ? <Body r={row} d={detail.data} ctx={ctx} />
        : detail.isLoading ? <Spinner label="reading the pull request" />
          : prKey ? <Empty>{`${prKey} is not in the queue: it was merged or closed since the last read.`}</Empty> : null}
    </Drawer>
  );
}
