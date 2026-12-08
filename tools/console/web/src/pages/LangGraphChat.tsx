// The LangChain page's server mode (ADR 0024): a chat with the LangGraph server (the `langgraph` service, profile
// `langchain`) on LangChain's own SDK (@langchain/langgraph-sdk's useStream), with every user-facing feature of
// LangChain's archived Agent Chat UI built the console's way (src/langgraph/): the server's threads in a list,
// answers streamed as they are written, edits and regenerations as branches you can switch between, tool calls
// and results as cards, the agent's requests for approval answered in an inbox, generative UI with a side panel,
// files attached, Markdown with highlighted code and math, and a view that follows the newest token.
//
// The browser talks to the console only: the console forwards /api/langgraph/* to the server behind its token
// (tools/console/langgraph_proxy.py), so this page needs no cross-origin access and no credential of its own.
// The URL holds the state worth sharing: the thread (`?t=`), the thread list (`?history=1`) and hidden tool
// calls (`?tools=hidden`).
import { useCallback, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { ActionIcon, Badge, Button, CopyButton, Drawer, Group, Paper, Stack, Text, Tooltip, useMantineTheme } from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { IconCheck, IconCopy, IconHistory, IconPlus } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { api } from '../api/client';
import { useLangChain } from '../api/hooks';
import { Banner, Mono, Section, Status } from '../components/ui';
import { ArtifactPanel, ArtifactProvider, useArtifactOpen } from '../langgraph/Artifact';
import { Composer, useAttachments } from '../langgraph/Composer';
import { StudioLink } from '../langgraph/Interrupt';
import { Messages, RunError } from '../langgraph/Messages';
import { errorText } from '../langgraph/notify';
import { THREADS_KEY, ThreadList } from '../langgraph/ThreadList';
import { ASSISTANT, ChatConfigContext, FleetStreamContext, useChatConfig, useFleet, useFleetStream, type ChatConfig } from '../langgraph/useFleetStream';
import classes from '../langgraph/Chat.module.css';

type SetParam = (key: string, value: string | null) => void;

export function LangGraphChat({ disabled }: { disabled: boolean }) {
  const [search, setSearch] = useSearchParams();
  const threadId = search.get('t');
  const toolsHidden = search.get('tools') === 'hidden';
  const setParam = useCallback<SetParam>((key, value) => setSearch((prev) => {
    const next = new URLSearchParams(prev);
    if (value === null) next.delete(key);
    else next.set(key, value);
    return next;
  }), [setSearch]);
  const doc = useLangChain();
  const queryClient = useQueryClient();
  const health = useQuery({
    queryKey: ['langgraph-ok'],
    queryFn: () => api<{ ok: boolean }>('/api/langgraph/ok'),
    enabled: hasConsole(),
    refetchInterval: 30_000,
    retry: false,
  });
  const refreshThreads = useCallback(() => { void queryClient.invalidateQueries({ queryKey: THREADS_KEY }); }, [queryClient]);
  const stream = useFleetStream({
    threadId,
    onThreadId: (id) => {
      setParam('t', id);
      refreshThreads();
    },
    onRunChange: refreshThreads,
  });
  const config = useMemo<ChatConfig>(() => ({
    threadId,
    studioUrl: doc.data?.server?.studio_url ?? null,
    vision: doc.data?.model?.vision === true,
    toolsHidden,
  }), [threadId, doc.data?.server?.studio_url, doc.data?.model?.vision, toolsHidden]);
  return (
    <FleetStreamContext.Provider value={stream}>
      <ChatConfigContext.Provider value={config}>
        <ArtifactProvider>
          <Chat
            disabled={disabled} health={health} setParam={setParam} historyOpen={search.get('history') === '1'}
            model={doc.data?.model?.name ?? 'the pinned model'} approveTools={doc.data?.config?.approve_tools ?? []}
          />
        </ArtifactProvider>
      </ChatConfigContext.Provider>
    </FleetStreamContext.Provider>
  );
}

function Chat({ disabled, health, setParam, historyOpen, model, approveTools }: {
  disabled: boolean;
  health: UseQueryResult<{ ok: boolean }>;
  setParam: SetParam;
  historyOpen: boolean;
  model: string;
  approveTools: string[];
}) {
  const { threadId, vision } = useChatConfig();
  const theme = useMantineTheme();
  // Read at once, not after the first paint: a desktop opened with ?history=1 would otherwise flash the drawer.
  const wide = useMediaQuery(`(min-width: ${theme.breakpoints.lg})`, undefined, { getInitialValueInEffect: false });
  const [artifactOpen, closeArtifact] = useArtifactOpen();
  const [draft, setDraft] = useState('');
  const files = useAttachments(vision, model);
  const serverUp = health.isSuccess;
  const blocked = !hasConsole() ? 'The chat runs on a console'
    : disabled ? 'The local agent is switched off (langchain.enabled)'
      : !serverUp ? 'The LangGraph server is not answering' : null;

  // Another thread, or a new one: the open result belonged to the old thread, so the panel and what it would
  // have told the next run go with it.
  const pick = (id: string) => {
    closeArtifact();
    setParam('t', id);
    if (!wide) setParam('history', null);
  };
  const fresh = () => {
    closeArtifact();
    setParam('t', null);
  };
  const list = <ThreadList current={threadId} enabled={hasConsole() && serverUp} onPick={pick} />;

  return (
    <Section
      title="Conversation with the LangGraph server"
      description="Each thread is kept by the LangGraph server, so a follow-up carries the whole conversation, and an edited question or a regenerated answer becomes a branch you can switch back from. The answer streams in as the model writes it."
      actions={(
        <>
          <Button
            variant={historyOpen ? 'light' : 'default'} size="xs" leftSection={<IconHistory size={14} />} aria-pressed={historyOpen}
            onClick={() => setParam('history', historyOpen ? null : '1')} data-testid="langgraph-history-toggle"
          >
            Threads
          </Button>
          <Button variant="default" size="xs" leftSection={<IconPlus size={14} />} onClick={fresh} data-testid="langgraph-new">New thread</Button>
        </>
      )}
    >
      <Stack gap="sm">
        <ServerLine health={health} approveTools={approveTools} />
        {health.isError ? (
          <Banner tone="warn" title="The LangGraph server is not answering">
            {errorText(health.error)}. It is the <Mono>langgraph</Mono> service of the <Mono>langchain</Mono> compose profile: <Mono>tools/dash up --profile langchain</Mono>.
          </Banner>
        ) : null}
        <div className={classes.layout} data-history={(wide && historyOpen) || undefined} data-artifact={(wide && artifactOpen) || undefined}>
          {wide && historyOpen ? (
            <Paper withBorder p="xs" component="aside" aria-label="Threads" className={classes.sidePanel}>{list}</Paper>
          ) : null}
          <div className={classes.chat} data-dragging={files.dragging || undefined} {...files.dropProps} data-testid="langgraph-chat">
            <Messages onExample={setDraft} />
            <RunError />
            <Composer draft={draft} setDraft={setDraft} files={files} blocked={blocked} onToolsHidden={(hide) => {
              if (hide) closeArtifact(); // its card is hidden with the tool calls
              setParam('tools', hide ? 'hidden' : null);
            }} />
          </div>
          {wide && artifactOpen ? <div className={classes.column}><ArtifactPanel /></div> : null}
        </div>
      </Stack>
      {wide ? null : (
        <>
          <Drawer opened={historyOpen} onClose={() => setParam('history', null)} title="Threads" position="left" size="sm">{list}</Drawer>
          <Drawer opened={artifactOpen} onClose={closeArtifact} withCloseButton={false} position="right" size="xl" padding={0}>
            <ArtifactPanel />
          </Drawer>
        </>
      )}
    </Section>
  );
}

/** Whether the server answers, which version it is, which graph and thread this is, and what needs approval. */
function ServerLine({ health, approveTools }: { health: UseQueryResult<{ ok: boolean }>; approveTools: string[] }) {
  const stream = useFleet();
  const { threadId, studioUrl } = useChatConfig();
  const info = useQuery({
    queryKey: ['langgraph-info'],
    queryFn: ({ signal }) => stream.client.info({ signal }),
    enabled: health.isSuccess,
    staleTime: 5 * 60_000,
    retry: false,
  });
  return (
    <Group gap="xs" wrap="wrap" data-testid="langgraph-server">
      {health.isSuccess ? <Status tone="good">server up</Status>
        : health.isError ? <Status tone="crit">server down</Status> : <Status tone="info">checking</Status>}
      <Text size="xs" c="dimmed">
        graph <Mono>{ASSISTANT}</Mono> through the console (<Mono>/api/langgraph</Mono>)
        {info.data?.version ? <> · LangGraph server <Mono>{info.data.version}</Mono></> : null}
      </Text>
      {threadId ? (
        <Group gap={4} wrap="nowrap">
          <Text size="xs" c="dimmed">thread <Mono>{threadId.slice(0, 8)}</Mono></Text>
          <CopyButton value={threadId}>
            {({ copied, copy }) => (
              <Tooltip label={copied ? 'Copied' : 'Copy the thread id'} withArrow>
                <ActionIcon size="xs" variant="subtle" color="gray" aria-label="Copy the thread id" onClick={copy} data-testid="langgraph-thread-copy">
                  {copied ? <IconCheck size={12} /> : <IconCopy size={12} />}
                </ActionIcon>
              </Tooltip>
            )}
          </CopyButton>
        </Group>
      ) : null}
      {approveTools.length ? (
        <Group gap={4} wrap="wrap">
          <Text size="xs" c="dimmed">asks you before running</Text>
          {approveTools.map((t) => <Badge key={t} size="xs" variant="outline" tt="none">{t}</Badge>)}
        </Group>
      ) : null}
      {studioUrl ? <StudioLink url={studioUrl} /> : null}
    </Group>
  );
}
