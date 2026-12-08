// The conversation (Agent Chat UI's thread/index.tsx message list, A19–A28): every message but the stand-ins,
// then the interrupt waiting on the person (under the last answer, or alone in a thread that has none), then the
// waiting dots until the first token; an empty thread says what to ask; the list sticks to the bottom.
import { useEffect, useRef } from 'react';
import { Button, Group, ScrollArea, Skeleton, Stack, Text } from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconArrowDown } from '@tabler/icons-react';
import { Banner } from '../components/ui';
import { AiMessage } from './AiMessage';
import { HumanMessage } from './HumanMessage';
import { InterruptPanel } from './Interrupt';
import { errorText } from './notify';
import { useChatConfig, useFleet } from './useFleetStream';
import { useStickToBottom } from './useStickToBottom';
import { DO_NOT_RENDER_PREFIX } from './util';
import classes from './Chat.module.css';

const EXAMPLES = [
  'What is waiting on Amr?',
  'Which loops are switched off?',
  'How healthy is the harness?',
];

function EmptyState({ onExample, thread }: { onExample: (q: string) => void; thread: boolean }) {
  return (
    <Stack gap="xs" py="md" align="flex-start" data-testid="langgraph-empty">
      <Text size="sm" c="dimmed">
        {thread ? 'Nothing in this thread yet.' : 'Ask a question to start a thread. The agent reads the fleet with the MCP layer\'s read tools and names the tool each fact came from.'}
      </Text>
      <Group gap={6} wrap="wrap">
        {EXAMPLES.map((q) => <Button key={q} size="compact-sm" variant="light" onClick={() => onExample(q)}>{q}</Button>)}
      </Group>
    </Stack>
  );
}

function WaitingDots() {
  return <div className={classes.dots} role="status" aria-label="The model is working" data-testid="langgraph-waiting"><span /><span /><span /></div>;
}

/** A failed run: a banner in the chat, and one notification per distinct error (A26). */
export function RunError() {
  const stream = useFleet();
  const message = stream.error ? errorText(stream.error) : null;
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (!message) {
      shown.current = null;
      return;
    }
    if (shown.current === message) return;
    shown.current = message;
    notifications.show({ id: 'langgraph-run-error', color: 'red', title: 'The run failed', message, autoClose: 10_000 });
  }, [message]);
  return message ? <Banner tone="crit" title="The run failed">{message}</Banner> : null;
}

export function Messages({ onExample }: { onExample: (q: string) => void }) {
  const stream = useFleet();
  const { threadId } = useChatConfig();
  const visible = stream.messages.filter((m) => !m.id?.startsWith(DO_NOT_RENDER_PREFIX));
  const last = visible.at(-1);
  // Until the first token of the answer: the run started and nothing but the question is there yet.
  const waiting = stream.isLoading && (!last || last.type === 'human');
  const { viewport, content, atBottom, onScroll, scrollToBottom } = useStickToBottom(threadId);
  return (
    <div className={classes.scrollWrap}>
      <ScrollArea.Autosize mah="min(64vh, 760px)" viewportRef={viewport} onScrollPositionChange={onScroll} type="auto" offsetScrollbars>
        <div ref={content} className={classes.messages} aria-label="Conversation" aria-busy={stream.isLoading} data-testid="langgraph-messages">
          {visible.length ? visible.map((m, i) => (m.type === 'human'
            ? <HumanMessage key={m.id ?? `h${i}`} message={m} />
            : <AiMessage key={m.id ?? `${m.type}${i}`} message={m} />))
            : stream.isThreadLoading ? <Stack gap="xs" aria-busy role="status" aria-label="Loading the thread">{[1, 2, 3].map((k) => <Skeleton key={k} h={28} />)}</Stack>
              : <EmptyState onExample={onExample} thread={Boolean(threadId)} />}
          <InterruptPanel />
          {waiting ? <WaitingDots /> : null}
        </div>
      </ScrollArea.Autosize>
      {atBottom ? null : (
        <Button
          size="compact-sm" variant="default" radius="xl" className={classes.toBottom} leftSection={<IconArrowDown size={14} />}
          onClick={scrollToBottom} data-testid="langgraph-scroll-bottom"
        >
          Scroll to bottom
        </Button>
      )}
    </div>
  );
}
