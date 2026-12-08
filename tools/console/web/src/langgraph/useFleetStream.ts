// The chat's one connection to the LangGraph server: @langchain/langgraph-sdk's useStream on the console's
// /api/langgraph proxy, typed with the fleet graph's state, plus the three ways a turn starts (send, edit,
// regenerate) so every component starts one the same way.
//
// Agent Chat UI's connection form (deployment URL, assistant id, LangSmith key — its A1–A4) has no counterpart
// here on purpose: the console serves one fixed graph (`fleet`, tools/console/langgraph.json) behind its own
// token, the browser never reaches the server directly, and no LangSmith key ever reaches this page.
import { createContext, useContext, useMemo } from 'react';
import { useStream } from '@langchain/langgraph-sdk/react';
import type { Checkpoint, Message, ThreadState } from '@langchain/langgraph-sdk';
import { isRemoveUIMessage, isUIMessage, uiMessageReducer, type RemoveUIMessage, type UIMessage } from '@langchain/langgraph-sdk/react-ui';
import { consoleOrigin } from '../api/backend';
import { currentToken } from '../api/client';
import { ensureToolCallsHaveResponses, newId } from './util';

/** The graph tools/console/langgraph.json serves. */
export const ASSISTANT = 'fleet';

/**
 * A person's message as the console sends it: the SDK's HumanMessage, with the content blocks its type does not
 * list (images, PDFs, a text file's marker block).
 */
export type OutgoingHuman = { type: 'human'; id: string; content: Record<string, unknown>[] };

/**
 * The fleet graph's state: its messages, the generative-UI list (`ui_message_reducer`) and what the person has
 * open. Every key is optional because a thread before its first run has no values at all — and that also keeps
 * the typed stream assignable to the untyped one LoadExternalComponent takes, with no cast.
 */
export type ChatState = {
  messages?: (Message | OutgoingHuman)[];
  ui?: UIMessage[];
  context?: Record<string, unknown> | null;
};

type ChatBag = {
  UpdateType: { messages?: (Message | OutgoingHuman)[]; ui?: (UIMessage | RemoveUIMessage)[]; context?: Record<string, unknown> | null };
  CustomEventType: UIMessage | RemoveUIMessage;
};

/** Every submit asks for a resumable run, so a reload mid-answer rejoins it (with reconnectOnMount below). */
const RESUMABLE = { streamResumable: true } as const;

export function useFleetStream(opts: { threadId: string | null; onThreadId: (id: string) => void; onRunChange: () => void }) {
  const token = currentToken();
  // Memoised: useStream builds a new Client whenever defaultHeaders changes identity, which on every render would
  // drop the history cache and refetch the thread each time.
  const defaultHeaders = useMemo(() => (token ? { Authorization: `Bearer ${token}` } : undefined), [token]);
  return useStream<ChatState, ChatBag>({
    apiUrl: `${consoleOrigin() || window.location.origin}/api/langgraph`,
    defaultHeaders,
    assistantId: ASSISTANT,
    threadId: opts.threadId,
    // `true` is ten states in SDK 1.17, too few for the branch switcher to find an older edit; one hundred is.
    fetchStateHistory: { limit: 100 },
    // A reload mid-run rejoins the run (the SDK keeps its id in sessionStorage), and Stop still cancels it on the
    // server: without this, Stop only closes this browser's stream and the run goes on.
    reconnectOnMount: true,
    onThreadId: opts.onThreadId,
    // The thread list learns of a run when it is created (that is when the server tags the thread with its graph)
    // and when it ends (its first message and time changed) — no timer.
    onCreated: () => opts.onRunChange(),
    onFinish: () => opts.onRunChange(),
    onCustomEvent: (event, { mutate }) => {
      if (isUIMessage(event) || isRemoveUIMessage(event)) mutate((prev) => ({ ...prev, ui: uiMessageReducer(prev.ui ?? [], event) }));
    },
  });
}

export type FleetStream = ReturnType<typeof useFleetStream>;
type Checkpointed = { parent_checkpoint?: Checkpoint | null } | undefined;

export const FleetStreamContext = createContext<FleetStream | null>(null);

/** The stream, from any component inside the chat. */
export function useFleet(): FleetStream {
  const stream = useContext(FleetStreamContext);
  if (!stream) throw new Error('useFleet must be used inside the LangGraph chat');
  return stream;
}

/** What the chat's parts need from the page (the URL and /api/langchain) without threading props through each. */
export interface ChatConfig {
  threadId: string | null;
  /** LangGraph Studio for this server; null in a published build or when the server names none. */
  studioUrl: string | null;
  /** True when the pinned model reads images (Ollama's `vision` capability), so images and PDFs may be attached. */
  vision: boolean;
  /** `?tools=hidden`: tool calls and results are not shown (an interrupt still is). */
  toolsHidden: boolean;
}

export const ChatConfigContext = createContext<ChatConfig>({ threadId: null, studioUrl: null, vision: false, toolsHidden: false });
export const useChatConfig = (): ChatConfig => useContext(ChatConfigContext);

/**
 * A new turn: the person's message (with an id, so the optimistic copy and the server's are one message), after
 * stand-in results for any tool call left unanswered, with what the person has open as the graph's `context`.
 * Nothing open is sent as an explicit null, never left out: the graph keeps `context` in its state (a last-value
 * channel), so an omitted key would keep telling the model about a panel the person has since closed.
 */
export function sendTurn(stream: FleetStream, content: Record<string, unknown>[], context: Record<string, unknown> | undefined): Promise<void> {
  const human: OutgoingHuman = { id: newId(), type: 'human', content };
  const answered = ensureToolCallsHaveResponses(stream.messages);
  const opened = context ?? null;
  return stream.submit(
    { messages: [...answered, human], context: opened },
    { ...RESUMABLE, optimisticValues: (prev) => ({ ...prev, context: opened, messages: [...(prev.messages ?? []), ...answered, human] }) },
  );
}

/** The checkpoint before a message first appeared: where an edit or a regenerate branches from. */
export const parentCheckpoint = (state: Checkpointed): Checkpoint | null => state?.parent_checkpoint ?? null;

/**
 * An edited message: a new branch from before the original, shown at once in place of the original and what
 * followed it. The state the original was first seen in already holds the original, so it is taken out before
 * the edit goes in (upstream showed both until the server answered).
 */
export function editTurn(
  stream: FleetStream, firstSeen: ThreadState<ChatState> | undefined, originalId: string | undefined, content: Record<string, unknown>[],
): Promise<void> {
  const checkpoint = parentCheckpoint(firstSeen);
  const edited: OutgoingHuman = { id: newId(), type: 'human', content };
  const before = (firstSeen?.values.messages ?? []).filter((m) => m.id !== originalId);
  return stream.submit(
    { messages: [edited] },
    {
      ...RESUMABLE,
      checkpoint,
      optimisticValues: (prev) => (firstSeen?.values ? { ...firstSeen.values, messages: [...before, edited] } : prev),
    },
  );
}

/** The same question again, from the checkpoint before this answer: a new branch beside the old one. */
export function regenerate(stream: FleetStream, firstSeen: ThreadState<ChatState> | undefined): Promise<void> {
  return stream.submit(undefined, { ...RESUMABLE, checkpoint: parentCheckpoint(firstSeen) });
}

/** Answer an interrupt (or several, keyed by id): the run resumes from where it stopped. */
export function resume(stream: FleetStream, value: unknown): Promise<void> {
  return stream.submit(null, { ...RESUMABLE, command: { resume: value } });
}

/** End the interrupted run without answering it (upstream's "Mark as resolved"). */
export function resolve(stream: FleetStream): Promise<void> {
  return stream.submit(null, { ...RESUMABLE, command: { goto: '__end__' } });
}
