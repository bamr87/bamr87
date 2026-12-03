// "Ask about this": a question about one thing on the page — a job, a pull request, a project, a workflow —
// handed to the docked assistant for the person to read and send (assist/session.ts askAbout). It sends
// nothing: sending spends Claude budget, so the dock asks first, like every spend (jobs/JobRunner.tsx).
// The session gets the page's brief (tools/console/assist_briefs.py) and, while the dock is open, the page.
import { Button, Tooltip } from '@mantine/core';
import { IconSparkles } from '@tabler/icons-react';
import { hasConsole } from '../api/backend';
import { askAbout } from '../assist/session';

export function AskAgent({ question, label = 'Ask the assistant' }: { question: string; label?: string }) {
  if (!hasConsole()) return null; // the published page has no assistant
  return (
    <Tooltip label="Opens the assistant with this question for you to read and send. Sending spends Claude budget, and asks first." withArrow multiline w={260}>
      <Button size="xs" variant="light" leftSection={<IconSparkles size={14} />} onClick={() => askAbout(question)} data-testid="ask-agent">
        {label}
      </Button>
    </Tooltip>
  );
}
