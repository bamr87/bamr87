// An answer or a tool's result (Agent Chat UI's ai.tsx, A20–A24, A29–A31, A33, A44): the model's text as chat
// Markdown, its tool calls as cards, the generative UI the graph attached to it, and Copy, the branch switcher
// and Regenerate under it.
//
// Generative UI: each `values.ui` entry whose `metadata.message_id` is this message's id is rendered with the
// SDK's LoadExternalComponent and the console's own components (`tool_result` only). A name the console has no
// component for gets a plain note instead of LoadExternalComponent, because for an unknown name the SDK fetches
// the component's bundle from the server's /ui route — which the console's proxy refuses and its CSP
// (`script-src 'self'`) would block anyway.
import type { AIMessage, Message, ToolMessage } from '@langchain/langgraph-sdk';
import { LoadExternalComponent } from '@langchain/langgraph-sdk/react-ui';
import { Stack, Text } from '@mantine/core';
import { IconRefresh } from '@tabler/icons-react';
import { Mono } from '../components/ui';
import { ToolResultArtifact } from './Artifact';
import { ChatMarkdown } from './ChatMarkdown';
import { BarButton, BranchSwitcher, CopyAction, MessageBar } from './MessageBar';
import { failed } from './notify';
import { ToolCallCard, ToolResultCard } from './ToolCalls';
import { parentCheckpoint, regenerate, useChatConfig, useFleet } from './useFleetStream';
import { messageText } from './util';
import classes from './Chat.module.css';

/** The generative-UI components the console renders itself, by UI message name. */
const COMPONENTS = { tool_result: ToolResultArtifact };
/** The ones that are a tool's output, hidden with the tool calls. */
const TOOL_UI = new Set(['tool_result']);

function GenerativeUi({ message }: { message: AIMessage }) {
  const stream = useFleet();
  const { toolsHidden } = useChatConfig();
  const items = (stream.values.ui ?? []).filter((ui) => message.id && ui.metadata?.message_id === message.id && !(toolsHidden && TOOL_UI.has(ui.name)));
  if (!items.length) return null;
  return (
    <Stack gap={6}>
      {items.map((ui) => (Object.hasOwn(COMPONENTS, ui.name)
        ? <LoadExternalComponent key={ui.id} stream={stream} message={ui} components={COMPONENTS} meta={{ ui }} />
        : (
          <Text key={ui.id} size="xs" c="dimmed" data-testid="langgraph-ui-unknown">
            A UI component the console does not have: <Mono>{ui.name}</Mono>
          </Text>
        )))}
    </Stack>
  );
}

function Answer({ message }: { message: AIMessage }) {
  const stream = useFleet();
  const { toolsHidden } = useChatConfig();
  const text = messageText(message.content);
  const calls = message.tool_calls ?? [];
  const meta = stream.getMessagesMetadata(message);
  const firstSeen = meta?.firstSeenState;
  // A step that only called tools has nothing left to show once tools are hidden.
  if (toolsHidden && !text) return null;
  return (
    <div className={classes.msg} data-testid="langgraph-ai">
      {text ? <ChatMarkdown source={text} /> : null}
      {!toolsHidden && calls.length ? <Stack gap={6}>{calls.map((c, i) => <ToolCallCard key={c.id ?? i} call={c} />)}</Stack> : null}
      <GenerativeUi message={message} />
      <MessageBar>
        <BranchSwitcher branch={meta?.branch} options={meta?.branchOptions} onSelect={stream.setBranch} disabled={stream.isLoading} />
        <CopyAction text={text} disabled={stream.isLoading} />
        <BarButton
          label="Regenerate" testid="langgraph-regenerate" disabled={stream.isLoading || parentCheckpoint(firstSeen) === null}
          onClick={() => { regenerate(stream, firstSeen).catch(failed('Could not regenerate')); }}
        >
          <IconRefresh size={14} />
        </BarButton>
      </MessageBar>
    </div>
  );
}

function ToolResult({ message }: { message: ToolMessage }) {
  const { toolsHidden } = useChatConfig();
  if (toolsHidden) return null;
  return <div className={classes.msg}><ToolResultCard message={message} /></div>;
}

/** Anything that is not the person's: an AI message or a tool message (system and other types are not shown). */
export function AiMessage({ message }: { message: Message }) {
  if (message.type === 'ai') return <Answer message={message} />;
  if (message.type === 'tool') return <ToolResult message={message} />;
  return null;
}
