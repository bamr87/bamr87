// The composer (Agent Chat UI's thread input and use-file-upload, A13–A18, A48–A50): Enter sends and
// Shift+Enter starts a line (never mid-IME composition); Stop cancels the run on the server; "Hide tool calls";
// and attachments by the picker, by dropping files anywhere on the chat, or by pasting.
//
// Text files always go, as a `[[file:<name>]]` block the graph reads. Images and PDFs go only when the pinned
// model has vision (`model.vision` from /api/langchain) — the model today reads text only, so they are refused
// with a notification that says so rather than sent as bytes it cannot read.
import { useEffect, useRef, useState, type ChangeEvent, type ClipboardEvent, type DragEvent } from 'react';
import { Badge, Button, CloseButton, Group, Loader, Paper, Pill, Stack, Switch, Text, Textarea, Tooltip } from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconFileText, IconFileTypePdf, IconPaperclip, IconSend } from '@tabler/icons-react';
import { useArtifactContext, useArtifactOpen } from './Artifact';
import { failed } from './notify';
import { sendTurn, useChatConfig, useFleet } from './useFleetStream';
import {
  MAX_BINARY_FILE_BYTES, MAX_TEXT_FILE_BYTES, PDF_TYPE, TEXT_FILE_EXTENSIONS, acceptedTypes, attachmentKey, classifyFile, formatBytes, textFileBlock,
  type FileKind, type OutBlock,
} from './util';
import classes from './Chat.module.css';

/** A file read and ready to go with the next message. */
export interface Pending {
  key: string;
  name: string;
  kind: FileKind;
  size: number;
  block: OutBlock;
  /** An image's data: URL, for its thumbnail. */
  preview?: string;
}

async function base64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function readFile(file: File, kind: FileKind, key: string): Promise<Pending> {
  const base = { key, name: file.name, kind, size: file.size };
  if (kind === 'text') return { ...base, block: textFileBlock(file.name, await file.text()) };
  const data = await base64(file);
  if (kind === 'image') {
    return { ...base, block: { type: 'image', mimeType: file.type, data, metadata: { name: file.name } }, preview: `data:${file.type};base64,${data}` };
  }
  return { ...base, block: { type: 'file', mimeType: PDF_TYPE, data, metadata: { filename: file.name } } };
}

const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer.types).includes('Files');
const names = (list: string[]) => list.join(', ');

/** The attachments of the message being written, and the drop target's handlers for the chat column. */
export function useAttachments(vision: boolean, model: string) {
  const [pending, setPending] = useState<Pending[]>([]);
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);

  const add = async (files: File[]) => {
    const wrongType: string[] = [];
    const tooBig: string[] = [];
    const needVision: string[] = [];
    const twice: string[] = [];
    const taken = new Set(pending.map((p) => p.key));
    const ready: Pending[] = [];
    for (const file of files) {
      const verdict = classifyFile(file, vision);
      if (!verdict.ok) {
        (verdict.reason === 'type' ? wrongType : verdict.reason === 'size' ? tooBig : needVision).push(file.name);
        continue;
      }
      const key = attachmentKey(file.name, file.type);
      if (taken.has(key)) {
        twice.push(file.name);
        continue;
      }
      taken.add(key);
      try {
        ready.push(await readFile(file, verdict.kind, key));
      } catch (e) {
        failed(`Could not read ${file.name}`)(e);
      }
    }
    const say = (message: string) => notifications.show({ color: 'yellow', title: 'Not attached', message, autoClose: 9000 });
    if (needVision.length) say(`${names(needVision)}: the pinned model (${model}) reads text only, so images and PDFs cannot go with a message.`);
    if (wrongType.length) say(`${names(wrongType)}: the model reads text files (${TEXT_FILE_EXTENSIONS.join(' ')})${vision ? ', JPEG, PNG, GIF and WebP images, and PDFs' : ''}.`);
    if (tooBig.length) say(`${names(tooBig)}: too big — text files up to ${formatBytes(MAX_TEXT_FILE_BYTES)}${vision ? `, images and PDFs up to ${formatBytes(MAX_BINARY_FILE_BYTES)}` : ''}.`);
    if (twice.length) say(`${names(twice)}: already attached.`);
    if (ready.length) setPending((prev) => [...prev, ...ready.filter((r) => !prev.some((p) => p.key === r.key))]);
  };

  // A counter, not a flag: dragging over the chat's children fires leave/enter pairs, and only the last leave
  // means the files left the chat.
  const dropProps = {
    onDragEnter: (e: DragEvent<HTMLDivElement>) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      setDragging(true);
    },
    onDragOver: (e: DragEvent<HTMLDivElement>) => {
      if (hasFiles(e)) e.preventDefault();
    },
    onDragLeave: (e: DragEvent<HTMLDivElement>) => {
      if (!hasFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (!depth.current) setDragging(false);
    },
    onDrop: (e: DragEvent<HTMLDivElement>) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current = 0;
      setDragging(false);
      void add(Array.from(e.dataTransfer.files));
    },
  };

  // A file dropped just outside the chat would make the browser open it in place of the page: while the chat is
  // here, a stray drop of files does nothing instead.
  useEffect(() => {
    const stray = (e: globalThis.DragEvent) => {
      if (e.dataTransfer?.types.includes('Files')) e.preventDefault();
    };
    window.addEventListener('dragover', stray);
    window.addEventListener('drop', stray);
    return () => {
      window.removeEventListener('dragover', stray);
      window.removeEventListener('drop', stray);
    };
  }, []);

  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(e.clipboardData.items).filter((i) => i.kind === 'file').map((i) => i.getAsFile()).filter((f): f is File => f !== null);
    if (!files.length) return;
    e.preventDefault();
    void add(files);
  };

  return {
    pending,
    dragging,
    dropProps,
    onPaste,
    add,
    remove: (key: string) => setPending((prev) => prev.filter((p) => p.key !== key)),
    clear: () => setPending([]),
  };
}

export type Attachments = ReturnType<typeof useAttachments>;

function PendingChip({ p, onRemove }: { p: Pending; onRemove: () => void }) {
  if (p.preview) {
    return (
      <Stack gap={2} align="center" data-testid="langgraph-pending">
        <img src={p.preview} alt={p.name} className={classes.thumb} />
        <Pill withRemoveButton onRemove={onRemove} removeButtonProps={{ 'aria-label': `Remove ${p.name}` }} size="xs" maw={96}>{p.name}</Pill>
      </Stack>
    );
  }
  const Icon = p.kind === 'pdf' ? IconFileTypePdf : IconFileText;
  return (
    <Pill withRemoveButton onRemove={onRemove} removeButtonProps={{ 'aria-label': `Remove ${p.name}` }} maw="100%" data-testid="langgraph-pending">
      <Group gap={4} wrap="nowrap" component="span"><Icon size={12} aria-hidden />{p.name} · {formatBytes(p.size)}</Group>
    </Pill>
  );
}

export function Composer({ draft, setDraft, files, blocked, onToolsHidden }: {
  draft: string;
  setDraft: (v: string) => void;
  files: Attachments;
  /** Why nothing can be sent right now (no console, the switch is off, the server is down), or null. */
  blocked: string | null;
  onToolsHidden: (hidden: boolean) => void;
}) {
  const stream = useFleet();
  const { vision, toolsHidden } = useChatConfig();
  const [context] = useArtifactContext();
  const [, closeArtifact] = useArtifactOpen();
  const picker = useRef<HTMLInputElement>(null);
  const loading = stream.isLoading;
  const empty = !draft.trim() && !files.pending.length;
  const openTool = context.open && typeof context.open === 'object' && 'tool' in context.open ? String(context.open.tool) : null;

  const send = () => {
    if (empty || loading || blocked) return;
    const text = draft.trim();
    const content = [...(text ? [{ type: 'text', text }] : []), ...files.pending.map((p) => p.block)];
    sendTurn(stream, content, Object.keys(context).length ? context : undefined).catch(failed('Could not send'));
    setDraft('');
    files.clear();
  };
  const pick = (e: ChangeEvent<HTMLInputElement>) => {
    const chosen = Array.from(e.currentTarget.files ?? []);
    e.currentTarget.value = ''; // so picking the same file again (after removing it) fires a change
    void files.add(chosen);
  };

  return (
    <Paper p="sm" withBorder>
      <Stack gap="xs">
        {files.pending.length ? (
          <Group gap={6} wrap="wrap" align="flex-end" aria-label="Attachments">
            {files.pending.map((p) => <PendingChip key={p.key} p={p} onRemove={() => files.remove(p.key)} />)}
          </Group>
        ) : null}
        {openTool ? (
          <Group gap={6}>
            <Badge variant="light" tt="none" rightSection={<CloseButton size="xs" aria-label="Close the result and send without it" onClick={closeArtifact} />} data-testid="langgraph-context">
              The question says you have the {openTool} result open
            </Badge>
          </Group>
        ) : null}
        <Textarea
          label="Question" autosize minRows={2} maxRows={10} maxLength={4000} value={draft} data-testid="langgraph-question"
          placeholder="What is waiting on Amr? Which loops are switched off? How healthy is the harness?"
          onChange={(e) => setDraft(e.currentTarget.value)}
          onPaste={files.onPaste}
          onKeyDown={(e) => {
            if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
            e.preventDefault();
            send();
          }}
        />
        <Group justify="space-between" wrap="wrap" gap="xs">
          <Group gap="sm" wrap="wrap">
            <Tooltip label={vision ? 'Text files, images and PDFs' : `Text files (${TEXT_FILE_EXTENSIONS.join(' ')})`} withArrow>
              <Button size="xs" variant="default" leftSection={<IconPaperclip size={14} />} onClick={() => picker.current?.click()} data-testid="langgraph-attach">Attach</Button>
            </Tooltip>
            <input ref={picker} type="file" multiple hidden accept={acceptedTypes(vision)} onChange={pick} data-testid="langgraph-attach-input" />
            <Switch size="xs" label="Hide tool calls" checked={toolsHidden} onChange={(e) => onToolsHidden(e.currentTarget.checked)} data-testid="langgraph-hide-tools" />
          </Group>
          <Group gap="xs" wrap="wrap">
            {loading ? (
              <>
                <Text size="xs" c="dimmed">the model is working…</Text>
                <Button variant="default" leftSection={<Loader size={12} />} onClick={() => { stream.stop().catch(failed('Could not stop the run')); }} data-testid="langgraph-stop">Stop</Button>
              </>
            ) : null}
            <Button leftSection={<IconSend size={14} />} onClick={send} disabled={Boolean(blocked) || empty || loading} data-testid="langgraph-ask">Send</Button>
          </Group>
        </Group>
        <Text size="xs" c="dimmed">
          {blocked ?? '$0 metered (local model)'} · Enter sends, Shift+Enter starts a new line · drop or paste files onto the chat
        </Text>
      </Stack>
    </Paper>
  );
}
