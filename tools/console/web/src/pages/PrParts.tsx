// The pieces every view of the PR queue shares: a row as one line, the checks
// and who-moves-next badges, what is left before a merge, a question with its
// options, the button that plans a group's action, and the plan's preview with
// its Apply. A plan is always made from live GitHub by the server; nothing
// here writes.
import { useState, type ReactNode } from 'react';
import {
  Anchor, Badge, Button, Code, Group, List, Modal, Paper, ScrollArea, Stack, Table, Text, TextInput, ThemeIcon, Tooltip, UnstyledButton,
} from '@mantine/core';
import { IconCheck, IconCircleDot, IconClock, IconHandStop, IconInfoCircle, IconListCheck } from '@tabler/icons-react';
import { useQueryClient } from '@tanstack/react-query';
import type { Dict, PrDecision, PrPlan, PrQueue, PrReadinessItem, PrRow, PrWho } from '../api/types';
import { Banner, External, Status, type Tone } from '../components/ui';
import { useRunner } from '../jobs/JobRunner';
import { WHO_COLOR, WHO_LABEL, ageText, answerText, leftItems, shortKey, type Offer } from './prQueueView';
import classes from './PrQueue.module.css';

/** What a view needs from the page: the document, its rows by key, how to plan and how to open a row. */
export interface PrCtx {
  doc: PrQueue;
  rows: Map<string, PrRow>;
  /** Plan an action from live GitHub and show its preview. */
  plan: (action: string, keys: string[], params?: Dict) => void;
  /** The action being planned right now, as `action:first-key`; null when idle. */
  busy: string | null;
  /** Open one pull request in the drawer. */
  open: (key: string) => void;
}

const CHECK_TONE: Record<string, Tone> = {
  failing: 'crit', action_required: 'warn', cancelled: 'warn', pending: 'info', green: 'good', skipped: 'info', none: 'info',
};

export function ChecksBadge({ r }: { r: PrRow }) {
  const c = r.checks;
  const names = [...c.failing, ...c.cancelled, ...c.pending, ...c.action_required];
  const title = names.length ? names.slice(0, 6).join(', ') : `${c.green} green, ${c.skipped} skipped`;
  return (
    <Group gap={4} wrap="nowrap">
      <Status tone={CHECK_TONE[c.state] ?? 'info'} title={title}>{c.state === 'action_required' ? 'approval' : c.state}</Status>
      {c.false_red ? (
        <Tooltip label={`GitHub shows red: ${c.superseded} superseded run(s) (a cancelled run followed by a success) are counted there and set aside here`} multiline maw={320}>
          <Badge size="xs" variant="outline" color="yellow">false red</Badge>
        </Tooltip>
      ) : null}
    </Group>
  );
}

export function WhoBadge({ who }: { who: PrWho }) {
  return <Badge size="sm" variant="light" color={WHO_COLOR[who]} className={classes.noShrink}>{WHO_LABEL[who]}</Badge>;
}

const ITEM_ICON: Record<string, { icon: ReactNode; color: string; label: string }> = {
  done: { icon: <IconCheck size={12} />, color: 'teal', label: 'done' },
  todo: { icon: <IconCircleDot size={12} />, color: 'orange', label: 'to do' },
  wait: { icon: <IconClock size={12} />, color: 'blue', label: 'waiting on a machine' },
  held: { icon: <IconHandStop size={12} />, color: 'grape', label: 'held for you' },
  note: { icon: <IconInfoCircle size={12} />, color: 'gray', label: 'a note, blocks nothing' },
};

/** Everything the fleet checks before a merge, item by item, with who moves each one that is left. */
export function ReadinessList({ items }: { items: PrReadinessItem[] }) {
  return (
    <List spacing={4} size="sm" center={false} data-readiness>
      {items.map((i, n) => {
        const meta = ITEM_ICON[i.state] ?? ITEM_ICON.note;
        return (
          <List.Item key={`${i.key}-${n}`} data-item={i.key} data-state={i.state}
            icon={<Tooltip label={meta.label}><ThemeIcon size={18} radius="xl" variant="light" color={meta.color}>{meta.icon}</ThemeIcon></Tooltip>}>
            <Text size="sm" span c={i.state === 'done' || i.state === 'note' ? 'dimmed' : undefined}>{i.text}</Text>
            {i.state === 'todo' && i.who ? <Text size="xs" span c="dimmed">{`  → ${WHO_LABEL[i.who]}`}</Text> : null}
          </List.Item>
        );
      })}
    </List>
  );
}

/** One readiness item in a word or two, for a badge: what kind of thing is left. */
const LEFT_WORD: Record<string, string> = {
  ci: 'checks', base: 'conflict', state: 'draft', label: 'needs label', tasks: 'open tasks', threads: 'review threads',
  review: 'review', decision: 'question', read: 'unread',
};

/** What is left before the merge, as one small badge with the items in its tooltip. One thing left is
 * named; more are counted. */
export function LeftBadge({ r }: { r: PrRow }) {
  const left = leftItems(r);
  const v = r.readiness?.verdict;
  if (v === 'ready') {
    return <Tooltip label={r.readiness.merge === 'agent' ? 'Nothing is left: an agent may merge it (§ 12.2)' : r.readiness.merge === 'second-read' ? 'An agent may merge it after a second read (§ 12.8)' : 'Nothing is left: the merge is yours'}><Badge size="sm" variant="light" color="teal">ready</Badge></Tooltip>;
  }
  if (v === 'waiting') return <Badge size="sm" variant="light" color="blue">waiting</Badge>;
  return (
    <Tooltip multiline maw={420} label={<Stack gap={2}>{left.map((i, n) => <Text key={n} size="xs">{`${i.text}${i.who ? ` → ${WHO_LABEL[i.who]}` : ''}`}</Text>)}</Stack>}>
      <Badge size="sm" variant="light" color="orange" className={classes.noShrink}>{left.length === 1 ? (LEFT_WORD[left[0].key] ?? '1 left') : `${left.length} left`}</Badge>
    </Tooltip>
  );
}

/** One pull request as one line: its name opens the drawer, the arrow opens GitHub. */
export function RowLine({ r, ctx, extra }: { r: PrRow; ctx: PrCtx; extra?: ReactNode }) {
  return (
    <Group gap="xs" wrap="nowrap" className={classes.line} data-pr={r.key}>
      <Text size="xs" c="dimmed" ff="monospace" className={classes.ref}>{shortKey(r.key)}</Text>
      <UnstyledButton className={classes.title} onClick={() => ctx.open(r.key)} aria-label={`Open ${r.key}: ${r.title}`}>
        <Text size="sm" lineClamp={1}>{r.title}</Text>
      </UnstyledButton>
      {r.draft ? <Badge size="xs" variant="outline" color="gray" className={classes.noShrink}>draft</Badge> : null}
      {extra}
      <ChecksBadge r={r} />
      <LeftBadge r={r} />
      <Text size="xs" c="dimmed" className={classes.age}>{ageText(r.age_days)}</Text>
      <External href={r.url} size="xs">GitHub</External>
    </Group>
  );
}

/** The button that plans a group's action. Off, with the reason, when the action is off or applies to nothing. */
export function OfferButton({ offer, ctx, params }: { offer: Offer | null; ctx: PrCtx; params?: Dict }) {
  if (!offer) return null;
  const mine = ctx.busy === `${offer.action}:${offer.keys[0] ?? ''}`;
  const button = (
    <Button size="xs" variant="light" leftSection={<IconListCheck size={14} />} disabled={Boolean(offer.blocked) || (ctx.busy !== null && !mine)}
      loading={mine} onClick={() => ctx.plan(offer.action, offer.keys, params)} data-offer={offer.action}>
      {offer.label}
    </Button>
  );
  return (
    <Group gap={6} wrap="nowrap">
      {offer.blocked ? <Tooltip label={offer.blocked} multiline maw={360}><span>{button}</span></Tooltip> : button}
      {offer.over > 0 ? <Text size="xs" c="dimmed">{`+${offer.over} in a second plan`}</Text> : null}
      {offer.standing ? <Tooltip label="Standing approval is on for this action: an agent may apply this plan without your confirm"><Badge size="xs" variant="outline" color="cyan">agents may apply</Badge></Tooltip> : null}
      {offer.spend ? <Badge size="xs" variant="outline" color="yellow">spends</Badge> : null}
    </Group>
  );
}

/** A question asked of the maintainer: its options are buttons, and an answer is a plan like any other
 * (the comment's new bytes, shown first). Only a person answers; the text is data read from GitHub. */
export function QuestionCard({ row, d, ctx }: { row: PrRow; d: PrDecision; ctx: PrCtx }) {
  const [note, setNote] = useState('');
  return (
    <Paper withBorder p="sm" data-question={d.id} data-open={d.open || undefined}>
      <Stack gap={6}>
        <Group gap="xs" wrap="nowrap">
          <Text size="xs" c="dimmed" ff="monospace" className={classes.ref}>{shortKey(row.key)}</Text>
          <UnstyledButton className={classes.title} onClick={() => ctx.open(row.key)}><Text size="xs" c="dimmed" lineClamp={1}>{row.title}</Text></UnstyledButton>
          {d.url ? <External href={d.url} size="xs">the comment</External> : null}
        </Group>
        <Text fw={600} size="sm">{d.question}</Text>
        {d.context ? <Text size="sm" c="dimmed" className={classes.context}>{d.context}</Text> : null}
        {d.problem ? <Banner tone="warn" title="This question cannot be answered as it stands">{d.problem}. Fix the comment on GitHub.</Banner> : null}
        {d.open ? (
          <>
            <Stack gap={4}>
              {d.options.map((o) => (
                <Button key={o.key} size="xs" justify="flex-start" variant={d.suggested === o.key ? 'light' : 'default'} disabled={ctx.busy !== null}
                  loading={ctx.busy === `decide:${row.key}`} data-option={o.key} className={classes.option}
                  rightSection={d.suggested === o.key ? <Badge size="xs" variant="outline">suggested</Badge> : null}
                  onClick={() => ctx.plan('decide', [row.key], { id: d.id, choice: o.key, ...(note.trim() ? { note: note.trim() } : {}) })}>
                  {`${o.key}. ${o.text}`}
                </Button>
              ))}
            </Stack>
            {d.suggested && d.suggested_why ? <Text size="xs" c="dimmed">{`Suggested ${d.suggested}: ${d.suggested_why}`}</Text> : null}
            <TextInput size="xs" placeholder="A note with your answer (optional, ≤ 500 characters)" value={note} maxLength={500}
              onChange={(e) => setNote(e.currentTarget.value)} aria-label={`A note with your answer to: ${d.question}`} />
          </>
        ) : (
          <Text size="sm"><b>Answered:</b> {answerText(d)}{d.decided?.note ? ` — ${d.decided.note}` : ''}</Text>
        )}
        <Text size="xs" c="dimmed">{[d.asked_by ? `Asked by ${d.asked_by}` : null, d.asked_at].filter(Boolean).join(', ')}</Text>
      </Stack>
    </Paper>
  );
}

/** A plan's preview: each pull request's exact op or why it is skipped. Apply runs the console operation
 * with the plan's id behind the confirm; the job plans again first and refuses a plan that moved. */
export function PlanModal({ plan, onClose }: { plan: PrPlan | null; onClose: () => void }) {
  const { runOp } = useRunner();
  const qc = useQueryClient();
  if (!plan) return null;
  const apply = async () => {
    const job = await runOp(plan.op, { plan_id: plan.plan_id, apply: true });
    if (job) {
      void qc.invalidateQueries({ queryKey: ['prs', 'plans'] });
      onClose();
    }
  };
  return (
    <Modal opened onClose={onClose} size="xl" title={`Plan ${plan.plan_id}: ${plan.title}`}>
      <Stack gap="sm">
        <Text size="sm">{plan.counts.do} to do, {plan.counts.skip} skipped. Writes {plan.writes}. Governed by {plan.governed}.</Text>
        {plan.proposed_by ? (
          <Banner tone="info" title={`Proposed by ${plan.proposed_by}`}>{plan.rationale ?? 'No reason was given with it.'}</Banner>
        ) : null}
        {plan.ceiling_usd != null ? <Text size="sm">Ceiling: ${plan.ceiling_usd} {plan.cost_label}.</Text> : null}
        {!plan.enabled ? <Banner tone="warn" title="This action is off">{plan.why}. The plan is shown so you can see what it would do; Apply is refused.</Banner> : null}
        {plan.warning ? <Banner tone="warn" title="This plan was not saved">{plan.warning}</Banner> : null}
        <ScrollArea.Autosize mah="55vh" type="auto" offsetScrollbars>
          <Table verticalSpacing={6} data-plan={plan.plan_id}>
            <Table.Thead><Table.Tr><Table.Th>Pull request</Table.Th><Table.Th>Does</Table.Th></Table.Tr></Table.Thead>
            <Table.Tbody>
              {[...plan.items].sort((a, b) => Number(b.do) - Number(a.do)).map((i) => (
                <Table.Tr key={i.key} data-do={i.do || undefined}>
                  <Table.Td>
                    <External href={i.url}>{i.key}</External>
                    {i.head_sha ? <Text size="xs" c="dimmed">at {i.head_sha.slice(0, 9)}</Text> : null}
                  </Table.Td>
                  <Table.Td>
                    {i.do ? <Code block className={classes.preview}>{i.preview}</Code> : <Text size="sm" c="dimmed">skip: {i.skip}</Text>}
                    {i.warnings.map((w) => <Text key={w} size="xs" c="yellow">! {w}</Text>)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea.Autosize>
        <Text size="xs" c="dimmed">
          Apply runs the {plan.op} operation with this plan's id. It reads GitHub again first and refuses the plan if any pull request moved since this preview; nothing here is merged, forced or deleted.
          {plan.standing?.ok ? ' Standing approval is on for this action, so an agent may also apply this plan without asking you; it is audited either way.' : ''}
        </Text>
        <Group justify="flex-end" gap="xs">
          <Button variant="default" onClick={() => void runOp(plan.op, { plan_id: plan.plan_id })}>Check it still matches</Button>
          <Button color="red" disabled={!plan.enabled || plan.counts.do === 0} onClick={() => void apply()} data-apply>Apply to {plan.counts.do}</Button>
          <Button variant="default" onClick={onClose}>Close</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** A link styled as text that changes the page's view or filter (the address bar keeps it). */
export function ViewLink({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return <Anchor component="button" type="button" size="xs" onClick={onClick} className={classes.more}>{children}</Anchor>;
}
