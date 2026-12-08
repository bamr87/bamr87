// What the agent waits on the person for (Agent Chat UI's agent-inbox and generic-interrupt, A35–A43).
//
// A HITL request (LangChain v1 HumanInTheLoopMiddleware: `action_requests` + `review_configs`) opens the inbox:
// one card per decision the action allows — Edit/Approve (one field per argument; it reads Approve until an
// argument changes, and an unchanged edit is sent as an approval), Approve, Reject with a required reason — plus
// Mark as resolved, the thread's state or the action's description beside it, and, when the agent asked about
// several actions at once, a decision for each before "Submit all". Anything else an interrupt carries is shown
// as a table with a box to answer it, which upstream could not do.
//
// Never hidden with the tool calls (upstream hid it with them), and never shown while a run is streaming: the
// SDK reports no interrupt mid-run, and a stale one must not take a second answer.
import { useMemo, useState, type KeyboardEvent } from 'react';
import type { DefaultToolCall, Interrupt } from '@langchain/langgraph-sdk';
import {
  Button, CloseButton, CopyButton, Divider, Group, Paper, ScrollArea, Stack, Text, Textarea, UnstyledButton,
} from '@mantine/core';
import {
  IconArrowBackUp, IconCheck, IconChevronLeft, IconChevronRight, IconChevronsDown, IconChevronsUp, IconCopy, IconHandStop,
} from '@tabler/icons-react';
import { External, Mono } from '../components/ui';
import { ChatMarkdown } from './ChatMarkdown';
import { done, failed, warn } from './notify';
import { KeyValueTable, ToolCallCard } from './ToolCalls';
import { resolve, resume, useChatConfig, useFleet } from './useFleetStream';
import {
  argTexts, argsChanged, asHitlRequest, buildDecision, collectInterrupts, configFor, defaultDecision, isComplex, isHttpUrl, isRecord,
  keyValueRows, messageText, parseResumeInput, prettify, resumeFor, truncateText,
  type ActionRequest, type Decision, type DecisionKind, type HitlRequest,
} from './util';
import classes from './Chat.module.css';

const submitKey = (e: KeyboardEvent) => e.key === 'Enter' && (e.metaKey || e.ctrlKey);

/** LangGraph Studio for this server: an outside page, which asks for a LangSmith login before it shows anything. */
export function StudioLink({ url }: { url: string }) {
  return (
    <Group gap={4} wrap="nowrap" data-testid="langgraph-studio">
      <External href={url} size="xs">Open in LangGraph Studio</External>
      <Text size="xs" c="dimmed">(needs a LangSmith login)</Text>
    </Group>
  );
}

export function InterruptPanel() {
  const stream = useFleet();
  const all = collectInterrupts(stream.interrupt, stream.interrupts);
  if (!all.length || stream.isLoading) return null;
  const reviews = all.flatMap((interrupt) => {
    const request = asHitlRequest(interrupt.value);
    return request ? [{ interrupt, request }] : [];
  });
  const others = all.filter((i) => !asHitlRequest(i.value));
  return (
    <Stack gap="sm" data-testid="langgraph-interrupts">
      {reviews.length ? <Inbox reviews={reviews} all={all} /> : null}
      {others.map((i, k) => <GenericInterrupt key={i.id ?? k} interrupt={i} all={all} />)}
    </Stack>
  );
}

// --- the inbox ---------------------------------------------------------------------------------------------------

function Inbox({ reviews, all }: { reviews: { interrupt: Interrupt; request: HitlRequest }[]; all: Interrupt[] }) {
  const [active, setActive] = useState(0);
  const i = Math.min(active, reviews.length - 1);
  const { interrupt, request } = reviews[i];
  return (
    <div className={classes.inbox} data-testid="langgraph-inbox">
      <Stack gap="sm">
        {reviews.length > 1 ? (
          <Group gap={6} wrap="wrap" role="tablist" aria-label="Interrupts">
            {reviews.map((r, k) => (
              <Button
                key={r.interrupt.id ?? k} size="compact-xs" radius="xl" variant={k === i ? 'light' : 'default'} role="tab" aria-selected={k === i}
                onClick={() => setActive(k)} data-testid="langgraph-interrupt-tab"
              >
                {r.request.actionRequests[0]?.name ?? `Interrupt ${k + 1}`}
              </Button>
            ))}
          </Group>
        ) : null}
        <Review key={interrupt.id ?? i} interrupt={interrupt} request={request} all={all} />
      </Stack>
    </div>
  );
}

function Review({ interrupt, request, all }: { interrupt: Interrupt; request: HitlRequest; all: Interrupt[] }) {
  const stream = useFleet();
  const { threadId, studioUrl } = useChatConfig();
  const n = request.actionRequests.length;
  const multi = n > 1;
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<(Decision | undefined)[]>(() => Array.from({ length: n }, () => undefined));
  const [side, setSide] = useState<'state' | 'description' | null>(null);
  const [sending, setSending] = useState(false);
  const action = request.actionRequests[index];
  const allowed = configFor(request, index)?.allowedDecisions ?? [];
  const busy = sending || stream.isLoading;
  const approveAll = multi && request.actionRequests.every((_, k) => configFor(request, k)?.allowedDecisions.includes('approve'));
  const decided = answers.filter((d): d is Decision => d !== undefined);

  const send = (decisions: Decision[], said: string) => {
    setSending(true);
    resume(stream, resumeFor(all, interrupt, { decisions })).catch((e: unknown) => {
      setSending(false);
      failed('Could not send the decision')(e);
    });
    done(said);
  };
  const markResolved = () => {
    setSending(true);
    resolve(stream).catch((e: unknown) => {
      setSending(false);
      failed('Could not mark it as resolved')(e);
    });
    done('Marked as resolved: the run ends without the action.');
  };
  const decide = (decision: Decision) => {
    if (!multi) {
      send([decision], decision.type === 'reject' ? 'Rejected: the agent goes on without it.' : 'Decision sent: the run resumes.');
      return;
    }
    const next = answers.map((d, k) => (k === index ? decision : d));
    setAnswers(next);
    done(`Action ${index + 1} of ${n}: ${decision.type} recorded.`);
    const after = next.findIndex((d, k) => k > index && !d);
    const open = after >= 0 ? after : next.findIndex((d) => !d);
    if (open >= 0) setIndex(open);
  };

  return (
    <Stack gap="sm">
      <Group justify="space-between" wrap="wrap" gap="xs">
        <Group gap="xs" wrap="wrap">
          <IconHandStop size={18} aria-hidden />
          <Text fw={600}>{prettify(action.name)}{multi ? ` (${index + 1}/${n})` : ''}</Text>
          <Mono dim>{action.name}</Mono>
          {threadId ? (
            <CopyButton value={threadId}>
              {({ copied, copy }) => (
                <Button size="compact-xs" variant="default" leftSection={copied ? <IconCheck size={12} /> : <IconCopy size={12} />} onClick={copy} data-testid="langgraph-interrupt-thread-copy">
                  {copied ? 'Copied' : 'Thread ID'}
                </Button>
              )}
            </CopyButton>
          ) : null}
        </Group>
        <Group gap="xs" wrap="wrap">
          {studioUrl ? <StudioLink url={studioUrl} /> : null}
          <Button.Group>
            <Button size="compact-xs" variant={side === 'state' ? 'filled' : 'default'} aria-pressed={side === 'state'} onClick={() => setSide((s) => (s === 'state' ? null : 'state'))} data-testid="langgraph-interrupt-state">State</Button>
            <Button size="compact-xs" variant={side === 'description' ? 'filled' : 'default'} aria-pressed={side === 'description'} onClick={() => setSide((s) => (s === 'description' ? null : 'description'))} data-testid="langgraph-interrupt-description">Description</Button>
          </Button.Group>
        </Group>
      </Group>
      <Text size="sm" c="dimmed">The agent wants to run {multi ? `${n} tool calls` : 'this tool'} and is waiting for your decision.</Text>
      <Group gap="xs" wrap="wrap">
        <Button size="xs" variant="default" onClick={markResolved} disabled={busy} data-testid="langgraph-interrupt-resolve">Mark as resolved</Button>
        {approveAll ? (
          <Button size="xs" variant="light" onClick={() => send(request.actionRequests.map(() => ({ type: 'approve' })), `All ${n} actions approved.`)} disabled={busy} data-testid="langgraph-approve-all">
            Approve all
          </Button>
        ) : null}
      </Group>
      {multi ? (
        <div className={classes.segments} role="group" aria-label="Actions and their decisions">
          {request.actionRequests.map((a, k) => (
            <UnstyledButton
              key={k} className={classes.segment} data-decision={answers[k]?.type} data-current={k === index || undefined}
              aria-current={k === index ? 'step' : undefined} aria-label={`Action ${k + 1}: ${a.name}${answers[k] ? `, ${answers[k].type}` : ', not decided'}`}
              onClick={() => setIndex(k)} data-testid="langgraph-decision-segment"
            />
          ))}
        </div>
      ) : null}
      {side ? <SidePanel kind={side} description={action.description} onClose={() => setSide(null)} /> : null}
      <ActionReview key={index} action={action} allowed={allowed} onDecide={decide} busy={busy} recorded={answers[index]} />
      {multi ? (
        <Group justify="space-between" wrap="wrap" gap="xs">
          <Group gap="xs">
            <Button size="xs" variant="default" leftSection={<IconChevronLeft size={14} />} disabled={index === 0} onClick={() => setIndex((k) => k - 1)} data-testid="langgraph-decision-prev">Previous</Button>
            <Button size="xs" variant="default" rightSection={<IconChevronRight size={14} />} disabled={index === n - 1} onClick={() => setIndex((k) => k + 1)} data-testid="langgraph-decision-next">Next</Button>
          </Group>
          {decided.length === n ? (
            <Button size="xs" onClick={() => send(decided, `${n} decisions sent: the run resumes.`)} disabled={busy} data-testid="langgraph-submit-all">Submit all {n} decisions</Button>
          ) : <Text size="xs" c="dimmed">{decided.length} of {n} decided</Text>}
        </Group>
      ) : null}
    </Stack>
  );
}

/** The cards for one action's decisions. Ctrl/Cmd+Enter anywhere in them sends the selected one. */
function ActionReview({ action, allowed, onDecide, busy, recorded }: {
  action: ActionRequest; allowed: DecisionKind[]; onDecide: (d: Decision) => void; busy: boolean; recorded: Decision | undefined;
}) {
  const initial = useMemo(() => argTexts(action.args), [action.args]);
  const [edited, setEdited] = useState(initial);
  const [reason, setReason] = useState('');
  const fallback = defaultDecision(allowed);
  const [selected, setSelected] = useState<DecisionKind | null>(fallback);
  const changed = argsChanged(action.args, edited);
  const canEdit = allowed.includes('edit');
  const canApprove = allowed.includes('approve');
  const canReject = allowed.includes('reject');
  const keys = Object.keys(initial);

  const editArg = (k: string, v: string) => {
    const next = { ...edited, [k]: v };
    setEdited(next);
    setSelected(argsChanged(action.args, next) ? 'edit' : reason.trim() && canReject ? 'reject' : fallback);
  };
  const editReason = (v: string) => {
    setReason(v);
    setSelected(v.trim() && canReject ? 'reject' : changed ? 'edit' : fallback);
  };
  const submit = (kind: DecisionKind) => {
    const r = buildDecision(kind, { action, allowed, edited, reason });
    if ('error' in r) warn(r.error);
    else onDecide(r.decision);
  };

  return (
    <Stack gap="xs" onKeyDown={(e) => {
      if (submitKey(e) && selected && !busy) {
        e.preventDefault();
        submit(selected);
      }
    }}>
      {canEdit ? (
        <div className={classes.decision} data-selected={selected === 'edit' || (selected === 'approve' && canApprove) || undefined}>
          <Stack gap="xs">
            <Group justify="space-between" gap="xs">
              <Text size="sm" fw={600}>{canApprove ? 'Edit or approve' : 'Edit'}</Text>
              <Button size="compact-xs" variant="subtle" leftSection={<IconArrowBackUp size={14} />} disabled={!changed || busy} onClick={() => { setEdited(initial); setSelected(reason.trim() && canReject ? 'reject' : fallback); }}>
                Reset
              </Button>
            </Group>
            {keys.length ? keys.map((k) => (
              <Textarea
                key={k} label={prettify(k)} autosize minRows={1} maxRows={10} value={edited[k] ?? ''} disabled={busy} data-testid="langgraph-decision-arg"
                onChange={(e) => editArg(k, e.currentTarget.value)}
              />
            )) : <Text size="xs" c="dimmed">This call takes no arguments.</Text>}
            <Group justify="flex-end">
              <Button size="xs" onClick={() => submit('edit')} disabled={busy} data-testid="langgraph-decision-edit">
                {canApprove && !changed ? 'Approve' : 'Submit'}
              </Button>
            </Group>
          </Stack>
        </div>
      ) : canApprove ? (
        <div className={classes.decision} data-selected={selected === 'approve' || undefined}>
          <Stack gap="xs">
            <Text size="sm" fw={600}>Approve</Text>
            {keys.length ? <KeyValueTable rows={Object.entries(action.args)} /> : null}
            <Group justify="flex-end">
              <Button size="xs" onClick={() => submit('approve')} disabled={busy} data-testid="langgraph-decision-approve">Approve</Button>
            </Group>
          </Stack>
        </div>
      ) : null}
      {(canEdit || canApprove) && canReject ? <Divider label="or" labelPosition="center" /> : null}
      {canReject ? (
        <div className={classes.decision} data-selected={selected === 'reject' || undefined}>
          <Stack gap="xs">
            <Group justify="space-between" gap="xs">
              <Text size="sm" fw={600}>Reject</Text>
              <Button size="compact-xs" variant="subtle" leftSection={<IconArrowBackUp size={14} />} disabled={!reason || busy} onClick={() => editReason('')}>Reset</Button>
            </Group>
            {!canEdit && !canApprove && keys.length ? <KeyValueTable rows={Object.entries(action.args)} /> : null}
            <Textarea
              label="Reason" description="Goes back to the agent, which carries on without running the tool." required autosize minRows={2} maxRows={8}
              value={reason} disabled={busy} onChange={(e) => editReason(e.currentTarget.value)} data-testid="langgraph-decision-reason"
              placeholder="Why not, and what to do instead"
            />
            <Group justify="flex-end">
              <Button size="xs" color="red" variant="light" onClick={() => submit('reject')} disabled={busy || !reason.trim()} data-testid="langgraph-decision-reject">Reject</Button>
            </Group>
          </Stack>
        </div>
      ) : null}
      {!allowed.length ? <Text size="sm" c="dimmed">This action allows no decision the console knows; mark it as resolved to end the run.</Text> : null}
      <Text size="xs" c="dimmed">
        {recorded ? `Recorded: ${recorded.type}. ` : ''}{selected ? `Selected: ${prettify(selected)} · Ctrl+Enter sends it` : ''}
      </Text>
    </Stack>
  );
}

// --- the state and description panel ---------------------------------------------------------------------------

function SidePanel({ kind, description, onClose }: { kind: 'state' | 'description'; description?: string; onClose: () => void }) {
  const stream = useFleet();
  const [expandAll, setExpandAll] = useState(false);
  return (
    <Paper withBorder p="sm" data-testid="langgraph-interrupt-side">
      <Group justify="space-between" gap="xs" mb="xs">
        <Text size="sm" fw={600}>{kind === 'state' ? 'Thread state' : 'Description'}</Text>
        <Group gap={4}>
          {kind === 'state' ? (
            <Button size="compact-xs" variant="subtle" leftSection={expandAll ? <IconChevronsUp size={14} /> : <IconChevronsDown size={14} />} onClick={() => setExpandAll((v) => !v)}>
              {expandAll ? 'Collapse all' : 'Expand all'}
            </Button>
          ) : null}
          <CloseButton size="sm" aria-label="Close the panel" onClick={onClose} />
        </Group>
      </Group>
      <ScrollArea.Autosize mah={420} type="auto">
        {kind === 'description'
          ? <ChatMarkdown source={description || 'No description provided.'} />
          : <StateTree key={String(expandAll)} value={stream.values} open={expandAll} />}
      </ScrollArea.Autosize>
    </Paper>
  );
}

const ROLE: Record<string, string> = { human: 'You', ai: 'Agent', tool: 'Tool', system: 'System' };

const isMessageList = (v: unknown): v is Record<string, unknown>[] =>
  Array.isArray(v) && v.length > 0 && v.every((m) => isRecord(m) && typeof m.type === 'string' && 'content' in m);

/** A message's tool calls, from plain state JSON: only the ones with a name and an argument object. */
function toolCallsOf(m: Record<string, unknown>): DefaultToolCall[] {
  if (!Array.isArray(m.tool_calls)) return [];
  return m.tool_calls.flatMap((c) => (isRecord(c) && typeof c.name === 'string' && isRecord(c.args)
    ? [{ name: c.name, args: c.args, ...(typeof c.id === 'string' ? { id: c.id } : {}) }] : []));
}

function MessageList({ messages }: { messages: Record<string, unknown>[] }) {
  return (
    <Stack gap={6}>
      {messages.map((m, k) => {
        const text = messageText(m.content);
        const calls = toolCallsOf(m);
        return (
          <Stack key={typeof m.id === 'string' ? m.id : k} gap={2}>
            <Text size="xs" fw={600}>{ROLE[String(m.type)] ?? String(m.type)}{typeof m.name === 'string' && m.name ? ` · ${m.name}` : ''}</Text>
            {text ? <Text size="xs" className={classes.preview} lineClamp={8}>{text}</Text> : null}
            {calls.map((c, j) => <ToolCallCard key={c.id ?? j} call={c} />)}
          </Stack>
        );
      })}
    </Stack>
  );
}

function StateTree({ value, open }: { value: unknown; open: boolean }) {
  const rows = isRecord(value) ? Object.entries(value) : [];
  if (!rows.length) return <Text size="xs" c="dimmed">The thread has no state yet.</Text>;
  return <Stack gap={2}>{rows.map(([k, v]) => <StateNode key={k} name={k} value={v} open={open} />)}</Stack>;
}

function StateNode({ name, value, open: initial }: { name: string; value: unknown; open: boolean }) {
  const [open, setOpen] = useState(initial);
  if (!isComplex(value)) {
    return (
      <Group gap={6} wrap="nowrap" align="flex-start" pl={18}>
        <Text size="xs" fw={600} flex="none">{prettify(name)}</Text>
        {typeof value === 'string'
          ? (isHttpUrl(value) ? <External href={value} size="xs">{value}</External> : <Text size="xs" className={classes.preview} lineClamp={6}>{value}</Text>)
          : <Mono dim>{JSON.stringify(value) ?? String(value)}</Mono>}
      </Group>
    );
  }
  const count = Array.isArray(value) ? `${value.length} item${value.length === 1 ? '' : 's'}` : `${keyValueRows(value).length} key${keyValueRows(value).length === 1 ? '' : 's'}`;
  return (
    <div>
      <UnstyledButton className={classes.treeToggle} data-open={open || undefined} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <IconChevronRight size={14} aria-hidden />
        <Text size="xs" fw={600}>{prettify(name)}</Text>
        <Text size="xs" c="dimmed">{count}</Text>
      </UnstyledButton>
      {open ? (
        <div className={classes.tree}>
          {isMessageList(value) ? <MessageList messages={value} />
            : <Stack gap={2}>{keyValueRows(value).map(([k, v]) => <StateNode key={k} name={k} value={v} open={initial} />)}</Stack>}
        </div>
      ) : null}
    </div>
  );
}

// --- any other interrupt -----------------------------------------------------------------------------------------

/** A value shortened for the collapsed table: long text and big objects become a line saying how big they are. */
function shorten(v: unknown): unknown {
  if (typeof v === 'string') return isHttpUrl(v) ? v : truncateText(v, { lines: 4, chars: 100 }).text;
  if (!isComplex(v)) return v;
  const json = JSON.stringify(v, null, 2) ?? '';
  return json.length > 100 ? `${json.length.toLocaleString()} characters — show all to read it` : v;
}

function GenericInterrupt({ interrupt, all }: { interrupt: Interrupt; all: Interrupt[] }) {
  const stream = useFleet();
  const [expanded, setExpanded] = useState(false);
  const [answer, setAnswer] = useState('');
  const [sending, setSending] = useState(false);
  const busy = sending || stream.isLoading;
  const rows = keyValueRows(interrupt.value);
  const long = rows.length > 5 || (JSON.stringify(interrupt.value) ?? '').length > 500;
  const shown: [string, unknown][] = expanded || !long ? rows : rows.slice(0, 5).map(([k, v]) => [k, shorten(v)]);

  const send = () => {
    const parsed = parseResumeInput(answer);
    if (!parsed || busy) return;
    setSending(true);
    resume(stream, resumeFor(all, interrupt, parsed.value)).catch((e: unknown) => {
      setSending(false);
      failed('Could not send the answer')(e);
    });
    done('Answer sent: the run resumes.');
  };
  const markResolved = () => {
    setSending(true);
    resolve(stream).catch((e: unknown) => {
      setSending(false);
      failed('Could not mark it as resolved')(e);
    });
    done('Marked as resolved: the run ends here.');
  };

  return (
    <div className={classes.inbox} data-testid="langgraph-generic-interrupt">
      <Stack gap="sm">
        <Group gap="xs" wrap="wrap">
          <IconHandStop size={18} aria-hidden />
          <Text fw={600}>The agent is waiting on you</Text>
          {interrupt.id ? <Mono dim>{interrupt.id}</Mono> : null}
        </Group>
        <ScrollArea.Autosize mah={expanded ? undefined : 360} type="auto">
          <KeyValueTable rows={shown} testid="langgraph-interrupt-value" />
        </ScrollArea.Autosize>
        {long ? (
          <Button variant="subtle" size="compact-xs" onClick={() => setExpanded((x) => !x)} aria-expanded={expanded} leftSection={expanded ? <IconChevronsUp size={14} /> : <IconChevronsDown size={14} />}>
            {expanded ? 'Show less' : 'Show all'}
          </Button>
        ) : null}
        <Textarea
          label="Your answer" description='Sent as JSON when it parses (true, 42, {"ok": true}), otherwise as text.'
          autosize minRows={2} maxRows={8} value={answer} disabled={busy} data-testid="langgraph-interrupt-answer"
          onChange={(e) => setAnswer(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (submitKey(e)) {
              e.preventDefault();
              send();
            }
          }}
        />
        <Group justify="flex-end" gap="xs">
          <Button size="xs" variant="default" onClick={markResolved} disabled={busy} data-testid="langgraph-interrupt-resolve">Mark as resolved</Button>
          <Button size="xs" onClick={send} disabled={busy || !answer.trim()} data-testid="langgraph-interrupt-resume">Resume</Button>
        </Group>
      </Stack>
    </div>
  );
}
