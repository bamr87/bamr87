// The bar under each message (Agent Chat UI's shared.tsx, A20–A24, A32–A33): Copy, the branch switcher
// `‹ i / n ›`, and Edit (a person's message) or Regenerate (an answer). It shows on hover and on keyboard
// focus (Chat.module.css), and every control is disabled while a run is streaming.
import type { ReactNode } from 'react';
import { ActionIcon, CopyButton, Group, Text, Tooltip } from '@mantine/core';
import { IconCheck, IconChevronLeft, IconChevronRight, IconCopy } from '@tabler/icons-react';
import classes from './Chat.module.css';

export function BarButton({ label, onClick, disabled, testid, children }: {
  label: string; onClick: () => void; disabled?: boolean; testid: string; children: ReactNode;
}) {
  return (
    <Tooltip label={label} withArrow openDelay={300}>
      <ActionIcon variant="subtle" color="gray" size="sm" aria-label={label} onClick={onClick} disabled={disabled} data-testid={testid}>
        {children}
      </ActionIcon>
    </Tooltip>
  );
}

export function CopyAction({ text, disabled }: { text: string; disabled: boolean }) {
  return (
    <CopyButton value={text} timeout={2000}>
      {({ copied, copy }) => (
        <BarButton label={copied ? 'Copied' : 'Copy'} onClick={copy} disabled={disabled || !text} testid="langgraph-copy">
          {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
        </BarButton>
      )}
    </CopyButton>
  );
}

/** `‹ i / n ›` between the versions of a message an edit or a regenerate made; nothing when there is one. */
export function BranchSwitcher({ branch, options, onSelect, disabled }: {
  branch: string | undefined; options: string[] | undefined; onSelect: (branch: string) => void; disabled: boolean;
}) {
  if (!branch || !options || options.length < 2) return null;
  const i = options.indexOf(branch);
  return (
    <Group gap={0} wrap="nowrap" aria-label="Versions of this message">
      <BarButton label="Previous version" onClick={() => onSelect(options[i - 1])} disabled={disabled || i <= 0} testid="langgraph-branch-prev">
        <IconChevronLeft size={14} />
      </BarButton>
      <Text component="span" className={classes.branch} data-testid="langgraph-branch">{i + 1} / {options.length}</Text>
      <BarButton label="Next version" onClick={() => onSelect(options[i + 1])} disabled={disabled || i < 0 || i >= options.length - 1} testid="langgraph-branch-next">
        <IconChevronRight size={14} />
      </BarButton>
    </Group>
  );
}

export function MessageBar({ children, pinned }: { children: ReactNode; pinned?: boolean }) {
  return <Group className={classes.bar} data-pinned={pinned || undefined} gap={2} wrap="nowrap">{children}</Group>;
}
