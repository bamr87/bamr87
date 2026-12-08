// The LangChain page (ADR 0024): the console's local agent, LangChain's create_agent (a LangGraph ReAct
// loop) on the node's pinned model with the fleet MCP layer's read tools — the `assist-local` operation.
// A conversation is a run of jobs that share one id: each message is its own capped run, $0 metered, and the
// console replays the conversation so far from its own records, never from the request.
import { Suspense, lazy, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Anchor, Badge, Button, Group, Loader, Paper, SegmentedControl, Stack, Table, Text, Textarea } from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { IconPlus, IconRobot } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { useJobTail, useJobs, useLangChain } from '../api/hooks';
import type { Job, LangChainDoc } from '../api/types';
import { Banner, Load, LocalOnly, Mono, PageHeader, Section, Status } from '../components/ui';
import { AssistAnswer } from '../jobs/AssistAnswer';
import { useRunner } from '../jobs/JobRunner';
import { JobStatus } from '../jobs/JobStatus';
import { when } from '../lib/format';
import { to } from '../lib/links';

// The server mode (the LangGraph SDK, the chat, KaTeX and highlight.js behind it) loads only when someone opens it,
// so the console's main bundle does not carry it.
const LangGraphChat = lazy(() => import('./LangGraphChat').then((m) => ({ default: m.LangGraphChat })));

/** A conversation id the op accepts: 16 lowercase hex characters. */
const newConversation = () =>
  (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^0-9a-f]/g, '').slice(0, 16).padEnd(8, '0');

export function LangChain() {
  const doc = useLangChain();
  const jobs = useJobs();
  const { runOp } = useRunner();
  const [search, setSearch] = useSearchParams();
  const conversation = search.get('c') ?? '';
  const via = search.get('via') === 'server' ? 'server' : 'job';
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const thread = useMemo(
    () => (jobs.data ?? [])
      .filter((j) => j.op === 'assist-local' && conversation !== '' && String(j.params?.conversation ?? '') === conversation)
      .sort((a, b) => String(a.created).localeCompare(String(b.created))),
    [jobs.data, conversation],
  );
  const ask = async () => {
    const q = question.trim();
    if (!q) return;
    const c = conversation || newConversation();
    if (!conversation) setSearch({ c, via });
    setBusy(true);
    setError(null);
    try {
      // quiet: the answer renders in the thread below, so no job drawer covers the question box
      if (await runOp('assist-local', { question: q, context: 'the LangChain page', conversation: c }, { quiet: true })) setQuestion('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader
        title="LangChain"
        description="The local agent: LangChain's create_agent (a LangGraph ReAct loop) on the node's pinned model, served by its Ollama, with the fleet MCP layer's read tools. It reads the fleet and names the tool each fact came from; it runs nothing and writes nothing. No Claude CLI and no API key: every answer is $0 metered (constitution § 30.4) and recorded in the AI ledger."
      />
      <Load q={doc}>
        {(d) => (
          <>
            {!hasConsole() ? <LocalOnly what="The local agent" /> : d.unavailable
              ? <Banner tone="warn" title="The local agent cannot run here">{d.unavailable}</Banner> : null}
            {d.config_error ? <Banner tone="crit" title="Its settings are wrong">{d.config_error}</Banner> : null}
            <Overview d={d} />
            <SegmentedControl
              value={via} data-testid="langchain-via" mb="xs" fullWidth maw={520}
              onChange={(v) => setSearch((prev) => { const next = new URLSearchParams(prev); next.set('via', v); return next; })}
              data={[{ value: 'job', label: 'Console job' }, { value: 'server', label: 'LangGraph server' }]}
            />
            {via === 'server' ? <Suspense fallback={<Loader size="sm" />}><LangGraphChat disabled={!d.enabled} /></Suspense> : (
            <Section
              title="Conversation"
              description={`Ask about the fleet. Follow-ups carry the last ${d.history_turns} exchanges of this conversation, replayed from the console's own records.`}
              actions={<Button variant="default" size="xs" leftSection={<IconPlus size={14} />} onClick={() => setSearch({ c: newConversation(), via })} data-testid="langchain-new">New conversation</Button>}
            >
              <Stack gap="sm">
                {thread.length ? thread.map((j) => <Turn key={j.id} job={j} />)
                  : <Text size="sm" c="dimmed">{conversation ? 'Nothing asked in this conversation yet.' : 'Ask a question to start a conversation.'}</Text>}
                {error ? <Banner tone="crit" title="Could not ask">{error}</Banner> : null}
                <Paper p="md">
                  <Stack gap="sm">
                    <Textarea
                      label="Question" autosize minRows={2} maxLength={d.max_question_chars} value={question}
                      onChange={(e) => setQuestion(e.currentTarget.value)} data-testid="langchain-question"
                      placeholder="What is waiting on Amr? Which loops are switched off? How healthy is the harness?"
                      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) void ask(); }}
                    />
                    <Group justify="space-between" wrap="wrap" gap="xs">
                      <Text size="xs" c="dimmed">{conversation ? <>conversation <Mono>{conversation}</Mono> · </> : null}{d.cost_label} · Ctrl+Enter to ask</Text>
                      <Button
                        leftSection={<IconRobot size={14} />} data-testid="langchain-ask" onClick={() => void ask()}
                        disabled={!hasConsole() || Boolean(d.unavailable) || !question.trim() || busy}
                      >
                        Ask the local agent
                      </Button>
                    </Group>
                  </Stack>
                </Paper>
              </Stack>
            </Section>
            )}
            <Runs d={d} />
          </>
        )}
      </Load>
    </>
  );
}

function Overview({ d }: { d: LangChainDoc }) {
  const m = d.model;
  const c = d.config;
  return (
    <>
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} mb="sm" data-testid="langchain-overview">
        <Paper p="sm">
          <Text size="xs" c="dimmed">Switch</Text>
          <Group gap="xs" mt={4}><Status tone={d.enabled ? 'good' : 'warn'}>{d.enabled ? 'on' : 'off'}</Status><Mono dim>langchain.enabled</Mono></Group>
          <Text size="xs" c="dimmed" mt={4}>{d.enabled ? 'The console runs it.' : 'Turned on by a gated change once its eval set passes on the model (§ 30.3).'}</Text>
        </Paper>
        <Paper p="sm">
          <Text size="xs" c="dimmed">Model</Text>
          <Group gap="xs" mt={4}>
            <Text size="sm" fw={600}>{m?.name ?? '—'}</Text>
            {m?.serving == null ? null : <Status tone={m.serving ? 'good' : 'crit'} title={m.reason ?? undefined}>{m.serving ? 'serving, pinned' : 'not serving'}</Status>}
          </Group>
          <Text size="xs" c="dimmed" mt={4}>{m?.tag} @ <Mono dim>{m?.digest}</Mono>{m?.url ? <> · {m.url}</> : null}</Text>
        </Paper>
        <Paper p="sm">
          <Text size="xs" c="dimmed">Caps per answer</Text>
          <Text size="sm" mt={4}>{c ? `${c.max_turns} model calls · ${c.timeout_s} s · ${c.max_tokens} tokens out` : '—'}</Text>
          <Text size="xs" c="dimmed" mt={4}>{c ? `each tool result cut to ${c.tool_output_chars} characters` : null}</Text>
        </Paper>
        <Paper p="sm">
          <Text size="xs" c="dimmed">Kit</Text>
          <Text size="sm" mt={4}>{d.kit?.installed ? `fleet-langchain ${d.kit.version ?? ''}` : d.kit ? 'not installed' : '—'}</Text>
          <Text size="xs" c="dimmed" mt={4}>{d.kit?.missing.length ? `missing: ${d.kit.missing.join(', ')}` : <Anchor component={Link} to={to.ops()} size="xs">every operation</Anchor>}</Text>
        </Paper>
      </SimpleGrid>
      {c ? (
        <Group gap={6} mb="md" wrap="wrap">
          <Text size="xs" c="dimmed">Read tools ({c.tools.length}):</Text>
          {c.tools.map((t) => <Badge key={t} variant="light" size="sm">{t}</Badge>)}
        </Group>
      ) : null}
    </>
  );
}

function Turn({ job }: { job: Job }) {
  // Poll until the tail itself says done, not until the jobs list does: the list can turn `succeeded` before the
  // tail has read the result, and polling on the list's word stopped with the answer never fetched.
  const [settled, setSettled] = useState(false);
  const tail = useJobTail(job.id, !settled);
  const done = Boolean(tail.data?.done);
  useEffect(() => { if (done) setSettled(true); }, [done]);
  const a = tail.data?.assist;
  return (
    <Paper p="sm" data-testid="langchain-turn">
      <Group justify="space-between" mb={4} wrap="wrap" gap="xs">
        <Group gap="xs"><JobStatus status={job.status} state={job.state} /><Text size="xs" c="dimmed">{when(job.created)}</Text></Group>
        <Anchor component={Link} to={to.job(job.id)} size="xs">the run's log</Anchor>
      </Group>
      {a?.activity.length ? (
        <Group gap={6} mb={6} wrap="wrap">
          {a.activity.filter((x) => x.kind === 'tool').map((x, i) => <Badge key={i} variant="outline" size="sm" title={x.detail}>{x.name}</Badge>)}
        </Group>
      ) : null}
      {a ? <AssistAnswer a={a} done={Boolean(tail.data?.done)} /> : <Text size="sm">{String(job.params?.question ?? '')}</Text>}
    </Paper>
  );
}

function Runs({ d }: { d: LangChainDoc }) {
  if (!d.runs) return null;
  const s = d.runs.summary;
  return (
    <Section title="Recent runs" description={`From the AI ledger (source ${d.source}): ${s.messages} answer(s), ${s.not_ok} without an answer, every one $0 metered.`}>
      {d.runs.recent.length ? (
        <Table.ScrollContainer minWidth={560}>
        <Table striped withTableBorder data-testid="langchain-runs">
          <Table.Thead><Table.Tr><Table.Th>When</Table.Th><Table.Th>Outcome</Table.Th><Table.Th>Model calls</Table.Th><Table.Th>Seconds</Table.Th><Table.Th>Run</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {d.runs.recent.map((r) => (
              <Table.Tr key={`${r.at}-${r.session_id}`}>
                <Table.Td>{when(r.at)}</Table.Td>
                <Table.Td><Status tone={r.outcome === 'ok' ? 'good' : 'crit'}>{r.outcome}</Status></Table.Td>
                <Table.Td>{r.turns ?? '—'}</Table.Td>
                <Table.Td>{r.duration_s ?? '—'}</Table.Td>
                <Table.Td><Mono dim>{r.session_id ?? '—'}</Mono></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        </Table.ScrollContainer>
      ) : <Text size="sm" c="dimmed">No run recorded yet.</Text>}
    </Section>
  );
}
