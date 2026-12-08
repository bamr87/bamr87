// A tool call and its result, as cards (Agent Chat UI's tool-calls.tsx, A29–A31): the call's name, id and
// arguments as a key/value table; the result as a table when it is JSON (a list shows its first five rows until
// expanded), else as text cut at four lines or 500 characters until expanded. The chat hides both with
// `?tools=hidden`; an interrupt is never hidden with them (AiMessage, Messages).
import { useMemo, useState } from 'react';
import type { DefaultToolCall, ToolMessage } from '@langchain/langgraph-sdk';
import { Button, Code, Group, Table, Text } from '@mantine/core';
import { IconChevronDown, IconChevronUp, IconTool } from '@tabler/icons-react';
import { External, Mono, Status } from '../components/ui';
import { cellText, isComplex, isHttpUrl, keyValueRows, parseToolContent, truncateText } from './util';
import classes from './Chat.module.css';

/** Rows of keys and values: complex values as pretty JSON, http(s) strings as links, the rest as text. */
export function KeyValueTable({ rows, testid }: { rows: [string, unknown][]; testid?: string }) {
  return (
    <Table className={classes.kv} fz="xs" verticalSpacing={4} data-testid={testid}>
      <Table.Tbody>
        {rows.map(([k, v]) => (
          <Table.Tr key={k}>
            <Table.Th scope="row" className={classes.kvKey}>{k}</Table.Th>
            <Table.Td className={classes.kvValue}>
              {isComplex(v) ? <Code block className={classes.json}>{cellText(v)}</Code>
                : isHttpUrl(v) ? <External href={v} size="xs">{v}</External> : cellText(v)}
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

export function ToolCallCard({ call }: { call: DefaultToolCall }) {
  const args = call.args ?? {};
  const rows = Object.entries(args);
  return (
    <div className={classes.card} data-testid="langgraph-tool-call">
      <Group gap={6} wrap="wrap" className={classes.cardHead}>
        <IconTool size={14} aria-hidden />
        <Text size="sm" fw={600} ff="monospace">{call.name}</Text>
        {call.id ? <Mono dim>{call.id}</Mono> : null}
      </Group>
      {rows.length ? <KeyValueTable rows={rows} /> : <Code block>{'{}'}</Code>}
    </div>
  );
}

const ROWS = 5;

export function ToolResultCard({ message }: { message: ToolMessage }) {
  const [expanded, setExpanded] = useState(false);
  const parsed = useMemo(() => parseToolContent(message.content), [message.content]);
  const list = parsed.kind === 'json' && Array.isArray(parsed.value) ? parsed.value : null;
  const cut = parsed.kind === 'text' ? truncateText(parsed.text) : null;
  const expandable = list ? list.length > ROWS : Boolean(cut?.truncated);
  return (
    <div className={classes.card} data-testid="langgraph-tool">
      <Group gap={6} wrap="wrap" className={classes.cardHead}>
        <Text size="sm" fw={600}>Result:</Text>
        <Text size="sm" ff="monospace">{message.name ?? 'tool'}</Text>
        {message.status === 'error' ? <Status tone="crit">error</Status> : null}
        {message.tool_call_id ? <Mono dim>{message.tool_call_id}</Mono> : null}
      </Group>
      <div className={classes.cardBody}>
        {parsed.kind === 'json' ? (
          <KeyValueTable rows={keyValueRows(list && !expanded ? list.slice(0, ROWS) : parsed.value)} />
        ) : (
          <pre className={classes.text}>{expanded || !cut ? parsed.text : cut.text}</pre>
        )}
      </div>
      {expandable ? (
        <Button
          variant="subtle" size="compact-xs" fullWidth radius={0} aria-expanded={expanded} data-testid="langgraph-tool-expand"
          leftSection={expanded ? <IconChevronUp size={14} /> : <IconChevronDown size={14} />} onClick={() => setExpanded((e) => !e)}
        >
          {expanded ? 'Show less' : list ? `Show all ${list.length} rows` : 'Show all'}
        </Button>
      ) : null}
    </div>
  );
}
