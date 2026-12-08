// The thread list (Agent Chat UI's history, A7–A12): the fleet graph's threads on the server, newest first,
// each labelled with its first message and when it last changed; the open one highlighted; a click opens it
// (`?t=`). It is a side column from lg up and a drawer below (LangGraphChat lays it out). The list is
// refetched when a thread is created and when a run starts or ends (useFleetStream's callbacks), not on a timer.
import { useQuery } from '@tanstack/react-query';
import { Group, NavLink, Skeleton, Stack, Text } from '@mantine/core';
import { IconMessages } from '@tabler/icons-react';
import { Banner, Status, type Tone } from '../components/ui';
import { when } from '../lib/format';
import { errorText } from './notify';
import { ASSISTANT, useFleet } from './useFleetStream';
import { threadLabel } from './util';

export const THREADS_KEY = ['langgraph-threads'] as const;

/** A thread's status when it says something: idle is the normal case and shows nothing. */
const STATUS: Record<string, { label: string; tone: Tone } | undefined> = {
  busy: { label: 'running', tone: 'info' },
  interrupted: { label: 'waiting on you', tone: 'warn' },
  error: { label: 'error', tone: 'crit' },
};

export function ThreadList({ current, enabled, onPick }: { current: string | null; enabled: boolean; onPick: (id: string) => void }) {
  const stream = useFleet();
  const threads = useQuery({
    queryKey: THREADS_KEY,
    queryFn: () => stream.client.threads.search({ metadata: { graph_id: ASSISTANT }, limit: 100, sortBy: 'updated_at', sortOrder: 'desc' }),
    enabled,
    staleTime: 15_000,
    retry: false,
  });
  if (!enabled) return <Text size="sm" c="dimmed">The thread list needs the LangGraph server.</Text>;
  if (threads.isPending) {
    return (
      <Stack gap={6} aria-busy role="status" aria-label="Loading threads">
        {Array.from({ length: 8 }, (_, i) => <Skeleton key={i} h={36} />)}
      </Stack>
    );
  }
  if (threads.isError) return <Banner tone="warn" title="Could not list the threads">{errorText(threads.error)}</Banner>;
  if (!threads.data.length) return <Text size="sm" c="dimmed">No threads yet: the first question starts one.</Text>;
  return (
    <Stack gap={2} data-testid="langgraph-threads">
      {threads.data.map((t) => {
        const status = STATUS[t.status];
        return (
          <NavLink
            key={t.thread_id}
            component="button"
            active={t.thread_id === current}
            aria-current={t.thread_id === current ? 'page' : undefined}
            leftSection={<IconMessages size={14} />}
            label={<Text size="sm" truncate>{threadLabel(t)}</Text>}
            description={(
              <Group gap={6} wrap="wrap" component="span">
                <span>{when(t.updated_at)}</span>
                {status ? <Status tone={status.tone}>{status.label}</Status> : null}
              </Group>
            )}
            title={t.thread_id}
            onClick={() => onPick(t.thread_id)}
            data-testid="langgraph-thread"
          />
        );
      })}
    </Stack>
  );
}
