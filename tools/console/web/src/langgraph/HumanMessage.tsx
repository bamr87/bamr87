// A person's message (Agent Chat UI's human.tsx, A19, A22, A32): right-aligned, their words as typed, the
// files and images that went with it, and Edit — which branches the thread from before the message and,
// unlike upstream, keeps its attachments.
import { useMemo, useState } from 'react';
import type { Message } from '@langchain/langgraph-sdk';
import { Badge, Button, Group, Paper, Stack, Text, Textarea, Tooltip, UnstyledButton } from '@mantine/core';
import { IconChevronDown, IconChevronUp, IconFileText, IconPaperclip, IconPencil } from '@tabler/icons-react';
import { BarButton, BranchSwitcher, CopyAction, MessageBar } from './MessageBar';
import { failed } from './notify';
import { editTurn, parentCheckpoint, useFleet } from './useFleetStream';
import { editedContent, formatBytes, splitHumanContent, type HumanParts, type TextFile } from './util';
import classes from './Chat.module.css';

/** A text file sent with a message: its name and size, the body on demand. */
export function TextFileChip({ file }: { file: TextFile }) {
  const [open, setOpen] = useState(false);
  return (
    <Paper withBorder p={6} className={classes.fileChip} data-testid="langgraph-file">
      <UnstyledButton onClick={() => setOpen((o) => !o)} aria-expanded={open} w="100%">
        <Group gap={6} wrap="nowrap">
          <IconFileText size={16} aria-hidden />
          <Text size="xs" fw={600} truncate>{file.name}</Text>
          <Text size="xs" c="dimmed" flex="none">{formatBytes(file.bytes)}</Text>
          {open ? <IconChevronUp size={14} aria-hidden /> : <IconChevronDown size={14} aria-hidden />}
        </Group>
      </UnstyledButton>
      {open ? <pre className={classes.filePreview}>{file.body}</pre> : null}
    </Paper>
  );
}

/** Everything that went with a message besides its words. */
export function Attachments({ parts }: { parts: HumanParts }) {
  if (!parts.files.length && !parts.images.length && !parts.others.length) return null;
  return (
    <div className={classes.chips}>
      {parts.images.map((img, i) => (
        <Tooltip key={`i${i}`} label={img.name} withArrow>
          <img src={img.src} alt={img.name} className={classes.thumb} />
        </Tooltip>
      ))}
      {parts.files.map((f, i) => <TextFileChip key={`f${i}`} file={f} />)}
      {parts.others.map((o, i) => (
        <Badge key={`o${i}`} variant="default" leftSection={<IconPaperclip size={12} />} maw="100%">{o.kind}: {o.name}</Badge>
      ))}
    </div>
  );
}

export function HumanMessage({ message }: { message: Message }) {
  const stream = useFleet();
  const meta = stream.getMessagesMetadata(message);
  const firstSeen = meta?.firstSeenState;
  const parts = useMemo(() => splitHumanContent(message.content), [message.content]);
  const attached = parts.files.length + parts.images.length + parts.others.length;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  // An edit branches from the checkpoint before this message; without one (history not loaded yet, or a message
  // older than the hundred states fetched) it would append instead, so Edit waits.
  const canBranch = parentCheckpoint(firstSeen) !== null;

  const save = () => {
    const content = editedContent(message.content, draft);
    if (!content.length || stream.isLoading) return;
    setEditing(false);
    editTurn(stream, firstSeen, message.id, content).catch(failed('Could not send the edited message'));
  };

  return (
    <div className={`${classes.msg} ${classes.human}`} data-testid="langgraph-human">
      {editing ? (
        <Stack gap={6} className={classes.editor}>
          <Textarea
            autosize minRows={2} maxRows={12} value={draft} autoFocus aria-label="Edit your message" data-testid="langgraph-edit-input"
            onChange={(e) => setDraft(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                save();
              } else if (e.key === 'Escape') setEditing(false);
            }}
          />
          <Group justify="space-between" gap="xs" wrap="wrap">
            <Text size="xs" c="dimmed">
              {attached ? `${attached} attachment${attached > 1 ? 's' : ''} go${attached > 1 ? '' : 'es'} with it · ` : ''}Ctrl+Enter to send
            </Text>
            <Group gap="xs">
              <Button size="xs" variant="default" onClick={() => setEditing(false)} data-testid="langgraph-edit-cancel">Cancel</Button>
              <Button size="xs" onClick={save} disabled={stream.isLoading || (!draft.trim() && !attached)} data-testid="langgraph-edit-save">Save and send</Button>
            </Group>
          </Group>
        </Stack>
      ) : (
        <>
          <Attachments parts={parts} />
          {parts.text ? <div className={classes.bubble}>{parts.text}</div> : null}
        </>
      )}
      {editing ? null : (
        <MessageBar>
          <BranchSwitcher branch={meta?.branch} options={meta?.branchOptions} onSelect={stream.setBranch} disabled={stream.isLoading} />
          <CopyAction text={parts.text} disabled={stream.isLoading} />
          <BarButton
            label={canBranch ? 'Edit' : 'Edit (once the thread history has loaded)'} testid="langgraph-edit"
            onClick={() => { setDraft(parts.text); setEditing(true); }} disabled={stream.isLoading || !canBranch}
          >
            <IconPencil size={14} />
          </BarButton>
        </MessageBar>
      )}
    </div>
  );
}
