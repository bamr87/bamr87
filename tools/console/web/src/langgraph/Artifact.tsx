// The artifact side panel (Agent Chat UI's artifact.tsx, A45–A47), and the one generative-UI component the
// console has, `tool_result`.
//
// A generative-UI component gets an artifact from useArtifact(): `[ArtifactContent, {open, setOpen, context,
// setContext}]`. Whatever it renders inside ArtifactContent is portalled into the panel — the right column from
// lg up, a drawer below — while that artifact is the open one. What it puts in `context` goes into the next
// run's input (`submit({messages, context})`, upstream's rule), so the graph can tell the model what the person
// has open; closing the panel or starting a new thread clears it.
import {
  createContext, useCallback, useContext, useEffect, useId, useMemo, useState,
  type Dispatch, type ReactNode, type SetStateAction,
} from 'react';
import { createPortal } from 'react-dom';
import { Button, CloseButton, CopyButton, Group, Paper, Stack, Text } from '@mantine/core';
import { IconCheck, IconCopy, IconLayoutSidebarRightExpand } from '@tabler/icons-react';
import { Mono } from '../components/ui';
import { ChatMarkdown } from './ChatMarkdown';
import { KeyValueTable } from './ToolCalls';
import { isRecord, parseToolContent, truncateText } from './util';
import classes from './Chat.module.css';

type Setter<T> = Dispatch<SetStateAction<T>>;

interface Slots {
  /** The artifact the panel shows (a component's useId), or null when the panel is closed. */
  open: string | null;
  setOpen: Setter<string | null>;
  /** The artifact whose content is portalled into the panel (stays set while it is closing). */
  mounted: string | null;
  setMounted: Setter<string | null>;
  title: HTMLElement | null;
  setTitle: Setter<HTMLElement | null>;
  content: HTMLElement | null;
  setContent: Setter<HTMLElement | null>;
  context: Record<string, unknown>;
  setContext: Setter<Record<string, unknown>>;
}

const SlotsContext = createContext<Slots | null>(null);

function useSlots(): Slots {
  const slots = useContext(SlotsContext);
  if (!slots) throw new Error('an artifact must be used inside the ArtifactProvider');
  return slots;
}

export function ArtifactProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState<string | null>(null);
  const [mounted, setMounted] = useState<string | null>(null);
  const [title, setTitle] = useState<HTMLElement | null>(null);
  const [content, setContent] = useState<HTMLElement | null>(null);
  const [context, setContext] = useState<Record<string, unknown>>({});
  const value = useMemo(
    () => ({ open, setOpen, mounted, setMounted, title, setTitle, content, setContent, context, setContext }),
    [open, mounted, title, content, context],
  );
  return <SlotsContext.Provider value={value}>{children}</SlotsContext.Provider>;
}

/** Portals an artifact's title and content into the panel while it is the mounted one. */
function ArtifactSlot({ id, title, children }: { id: string; title?: ReactNode; children?: ReactNode }) {
  const { mounted, setMounted, title: titleEl, content } = useSlots();
  const empty = children == null && title == null;
  useEffect(() => {
    if (empty) setMounted((m) => (m === id ? null : m));
  }, [empty, id, setMounted]);
  if (mounted !== id) return null;
  return (
    <>
      {titleEl ? createPortal(title, titleEl) : null}
      {content ? createPortal(children, content) : null}
    </>
  );
}

/** For a generative-UI component: its artifact, and whether it is the one open. */
export function useArtifact() {
  const id = useId();
  const { open, setOpen: setSlotOpen, setMounted, context, setContext } = useSlots();
  const isOpen = open === id;
  const setOpen = useCallback((v: boolean | ((was: boolean) => boolean)) => {
    setSlotOpen((cur) => ((typeof v === 'boolean' ? v : v(cur === id)) ? id : cur === id ? null : cur));
    setMounted(id);
  }, [id, setSlotOpen, setMounted]);
  const Content = useCallback(
    (p: { title?: ReactNode; children: ReactNode }) => <ArtifactSlot id={id} title={p.title}>{p.children}</ArtifactSlot>,
    [id],
  );
  return [Content, { open: isOpen, setOpen, context, setContext }] as const;
}

/** Whether any artifact is open, and how to close it (which also clears what goes to the next run). */
export function useArtifactOpen(): [boolean, () => void] {
  const { open, setOpen, setContext } = useSlots();
  const close = useCallback(() => {
    setOpen(null);
    setContext({});
  }, [setOpen, setContext]);
  return [open !== null, close];
}

/** What the next run will be told the person has open. */
export function useArtifactContext(): [Record<string, unknown>, Setter<Record<string, unknown>>] {
  const { context, setContext } = useSlots();
  return [context, setContext];
}

/** The panel itself: the open artifact's title, a close button and its content. */
export function ArtifactPanel() {
  const { mounted, setTitle, setContent } = useSlots();
  const [, close] = useArtifactOpen();
  return (
    <Paper withBorder className={classes.artifact} data-testid="langgraph-artifact-panel">
      <Group justify="space-between" wrap="nowrap" gap="xs" className={classes.artifactHead}>
        <div ref={setTitle} className={classes.artifactTitle} />
        <CloseButton aria-label="Close the panel" onClick={close} data-testid="langgraph-artifact-close" />
      </Group>
      {mounted ? <div ref={setContent} className={classes.artifactBody} /> : null}
    </Paper>
  );
}

// --- the `tool_result` component --------------------------------------------------------------------------------

/** The full result of one tool call, as the graph's `tool_result` UI message carries it (≤ 20,000 characters). */
interface ToolResultProps {
  tool: string;
  args: Record<string, unknown>;
  content: string;
  chars: number;
  truncated: boolean;
}

/** The props of a UI message come from the server, so each is checked rather than trusted. */
function toolResultProps(p: Record<string, unknown>): ToolResultProps {
  const content = typeof p.content === 'string' ? p.content : '';
  return {
    tool: typeof p.tool === 'string' && p.tool ? p.tool : 'tool',
    args: isRecord(p.args) ? p.args : {},
    content,
    chars: typeof p.chars === 'number' ? p.chars : content.length,
    truncated: p.truncated === true,
  };
}

/**
 * Rendered by LoadExternalComponent for a `tool_result` UI message (a local component: the console fetches no
 * component bundle from the server). A card under the call with a short preview; Open shows the whole result in
 * the panel and tells the next run which result the person is looking at.
 */
export function ToolResultArtifact(raw: Record<string, unknown>) {
  const p = toolResultProps(raw);
  const [Artifact, { open, setOpen, setContext }] = useArtifact();
  const preview = truncateText(p.content, { lines: 3, chars: 240 }).text;
  const toggle = () => {
    setContext(open ? {} : { open: { tool: p.tool, args: p.args } });
    setOpen(!open);
  };
  return (
    <>
      <div className={classes.card} data-testid="langgraph-tool-result-ui">
        <Group justify="space-between" wrap="wrap" gap="xs" className={classes.cardHead}>
          <Text size="xs">
            <Mono>{p.tool}</Mono> returned {p.chars.toLocaleString()} characters{p.truncated ? ', cut to 20,000' : ''}
          </Text>
          <Button
            size="compact-xs" variant={open ? 'light' : 'default'} leftSection={<IconLayoutSidebarRightExpand size={14} />}
            onClick={toggle} aria-pressed={open} data-testid="langgraph-artifact-open"
          >
            {open ? 'Close' : 'Open'}
          </Button>
        </Group>
        {preview ? <Text size="xs" c="dimmed" ff="monospace" className={`${classes.cardBody} ${classes.preview}`}>{preview}</Text> : null}
      </div>
      <Artifact title={<Text size="sm" fw={600} truncate>Result: <Mono>{p.tool}</Mono></Text>}>
        <ToolResultBody p={p} />
      </Artifact>
    </>
  );
}

/** A fenced block whose fence is longer than any backtick run inside it, so the content cannot close it early. */
function fenced(language: string, body: string): string {
  const longest = Math.max(0, ...Array.from(body.matchAll(/`+/g), (m) => m[0].length));
  const fence = '`'.repeat(Math.max(3, longest + 1));
  return `${fence}${language}\n${body}\n${fence}`;
}

function ToolResultBody({ p }: { p: ToolResultProps }) {
  const parsed = useMemo(() => parseToolContent(p.content), [p.content]);
  const args = Object.entries(p.args);
  return (
    <Stack gap="sm">
      <Group justify="space-between" gap="xs" wrap="wrap">
        <Text size="xs" c="dimmed">
          {p.chars.toLocaleString()} characters
          {p.truncated ? ' — the tool returned more; the graph keeps the first 20,000' : ''}
        </Text>
        <CopyButton value={p.content}>
          {({ copied, copy }) => (
            <Button size="compact-xs" variant="default" leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />} onClick={copy}>
              {copied ? 'Copied' : 'Copy'}
            </Button>
          )}
        </CopyButton>
      </Group>
      {args.length ? (
        <div className={classes.card}>
          <Text size="xs" fw={600} className={classes.cardHead}>Arguments</Text>
          <KeyValueTable rows={args} />
        </div>
      ) : null}
      {parsed.kind === 'json'
        ? <ChatMarkdown source={fenced('json', JSON.stringify(parsed.value, null, 2))} />
        : <pre className={classes.text}>{parsed.text}</pre>}
    </Stack>
  );
}
