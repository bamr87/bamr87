// The Graph page's parts (docs/FLEET-GRAPH.md, docs/prd/GRAPH-MODULE.md): the
// search, one node with its attributes and edges, the check, and the parts the
// drawings share — the legend, the family chips, the node picker and the
// overview's table twin. The rules they apply live in graphView.ts.
import { useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router';
import {
  Accordion,
  ActionIcon,
  Anchor,
  Autocomplete,
  Badge,
  Button,
  Chip,
  Code,
  CopyButton,
  Group,
  Popover,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import { SimpleGrid } from '../components/Layout';
import { useDebouncedValue } from '@mantine/hooks';
import {
  IconBookmark,
  IconCheck,
  IconCopy,
  IconFileText,
  IconHeading,
  IconSearch,
  IconTrash,
} from '@tabler/icons-react';
import { useGraph } from '../api/hooks';
import type { GraphCheckFinding, GraphSummary } from '../api/orchestrationTypes';
import { Empty, Load, Mono, Section, Status } from '../components/ui';
import { RunButton } from '../jobs/RunButton';
import { gh, to } from '../lib/links';
import { usePrefList } from '../lib/prefs';
import u from '../styles/utils.module.css';
import { severityTone } from './agentsView';
import {
  DEPTHS,
  VIEWS_KEY,
  attrRows,
  clampDepth,
  cleanViews,
  edgeRows,
  familyColor,
  findReady,
  groupCheck,
  issueFor,
  linkRows,
  saveView,
  searchReady,
  type CheckGroup,
  type RelClass,
  type SavedView,
} from './graphView';
import css from './GraphParts.module.css';
import { SeverityPill, WalkList } from './OrchestrationParts';

export function Search({
  kinds,
  kind,
  setKind,
  pick,
}: {
  kinds: string[];
  kind: string;
  setKind: (k: string) => void;
  pick: (node: string) => void;
}) {
  const [text, setText] = useState('');
  const [debounced] = useDebouncedValue(text, 300);
  const ready = findReady(debounced, kind);
  const q = useGraph('find', { text: debounced.trim(), kind, limit: 50 }, ready);
  return (
    <Stack gap="xs">
      <Group gap="sm" wrap="wrap" align="flex-end">
        <TextInput
          size="xs"
          className={u.flexFillWide}
          placeholder="an id or a label, two characters or more"
          aria-label="Search the graph"
          leftSection={<IconSearch size={14} />}
          value={text}
          onChange={(e) => setText(e.currentTarget.value)}
          data-testid="graph-search"
        />
        <Select
          size="xs"
          w={160}
          label="kind"
          clearable
          placeholder="any kind"
          data={kinds}
          value={kind || null}
          onChange={(v) => setKind(v ?? '')}
        />
      </Group>
      {ready ? (
        <Load q={q} rows={2}>
          {(f) =>
            f.nodes.length ? (
              <Stack gap={2} data-testid="graph-results">
                <Text size="xs" c="dimmed">
                  {f.count} match{f.count === 1 ? '' : 'es'}
                  {f.count > f.nodes.length ? `, the first ${f.nodes.length} shown` : ''}
                </Text>
                {f.nodes.map((n) => (
                  <Group key={n.id} gap={6} wrap="wrap">
                    <Badge size="xs" variant="default" tt="none">
                      {n.kind}
                    </Badge>
                    <Anchor
                      component="button"
                      type="button"
                      size="sm"
                      ff="monospace"
                      ta="left"
                      className={u.anywhere}
                      onClick={() => pick(n.id)}
                    >
                      {n.id}
                    </Anchor>
                    {n.label && n.label !== n.id.split(':').slice(1).join(':') ? (
                      <Text span size="xs" c="dimmed">
                        {n.label}
                      </Text>
                    ) : null}
                  </Group>
                ))}
              </Stack>
            ) : (
              <Empty>
                Nothing matches “{debounced.trim()}”{kind ? ` among ${kind} nodes` : ''}.
              </Empty>
            )
          }
        </Load>
      ) : (
        <Text size="xs" c="dimmed">
          Type two characters or more, or pick a kind (a kind on the Overview tab lists its nodes).
        </Text>
      )}
    </Stack>
  );
}

/** A node by search: type part of an id or label, pick one of the matches (or press Enter to let the graph resolve a unique tail). */
export function NodePicker({
  label,
  value,
  onPick,
  onType,
  testId,
}: {
  label: string;
  value: string;
  onPick: (node: string) => void;
  /** Every keystroke, for a form that submits later. */ onType?: (text: string) => void;
  testId?: string;
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const [debounced] = useDebouncedValue(text, 250);
  const q = useGraph(
    'find',
    { text: debounced.trim(), limit: 20 },
    searchReady(debounced) && debounced !== value
  );
  return (
    <Autocomplete
      size="xs"
      label={label}
      value={text}
      onChange={(v) => {
        setText(v);
        onType?.(v);
      }}
      placeholder="an id or a label"
      className={u.flexFillWide}
      data={(q.data?.nodes ?? []).map((n) => n.id)}
      limit={20}
      onOptionSubmit={onPick}
      data-testid={testId}
      styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' && text.trim()) onPick(text.trim());
      }}
    />
  );
}

const LINE: Record<RelClass, { dash: string; text: string }> = {
  depends: { dash: '', text: 'depends on: the arrow points at what it needs' },
  produces: { dash: '8 4', text: 'produces or governs: what the arrow points at depends on it' },
  none: { dash: '2 5', text: 'contains or names: no dependency' },
};

/** The families as chips that hide or show one: what a drawing of the whole graph leaves out. */
export function FamilyChips({
  families,
  hide,
  setHide,
  text,
  tip,
  testId,
}: {
  families: string[];
  hide: string[];
  setHide: (h: string[]) => void;
  text?: (family: string) => ReactNode;
  tip?: (family: string) => string;
  testId?: string;
}) {
  return (
    <Chip.Group
      multiple
      value={families.filter((f) => !hide.includes(f))}
      onChange={(v) => setHide(families.filter((f) => !v.includes(f)))}
    >
      <Group gap={6} wrap="wrap" data-testid={testId}>
        {families.map((fam) => {
          const chip = (
            <Chip
              key={fam}
              value={fam}
              size="xs"
              variant="outline"
              styles={{ label: { borderLeft: `4px solid ${familyColor(fam)}` } }}
            >
              {text ? text(fam) : fam}
            </Chip>
          );
          return tip ? (
            <Tooltip key={fam} label={tip(fam)}>
              {chip}
            </Tooltip>
          ) : (
            chip
          );
        })}
      </Group>
    </Chip.Group>
  );
}

/** What a drawing's colours and lines mean. */
export function Legend({ s }: { s: GraphSummary }) {
  return (
    <Stack gap={6} data-testid="graph-legend">
      <Group gap="sm" wrap="wrap">
        {(s.family_order ?? []).map((fam) => (
          <Group key={fam} gap={4} wrap="nowrap">
            <span
              aria-hidden
              style={{
                width: 10,
                height: 10,
                borderRadius: 2,
                background: familyColor(fam),
                display: 'inline-block',
              }}
            />
            <Text size="xs">{fam}</Text>
          </Group>
        ))}
      </Group>
      <Group gap="md" wrap="wrap">
        {(Object.keys(LINE) as RelClass[]).map((cls) => (
          <Group key={cls} gap={6} wrap="nowrap">
            <svg width="34" height="8" aria-hidden>
              <line
                x1="1"
                y1="4"
                x2="33"
                y2="4"
                stroke="var(--muted)"
                strokeWidth="1.6"
                strokeDasharray={LINE[cls].dash}
              />
            </svg>
            <Text size="xs" c="dimmed">
              {LINE[cls].text}
            </Text>
          </Group>
        ))}
      </Group>
    </Stack>
  );
}

/** The overview's twin: every pair of kinds the edges join, with the relations and how many edges. */
export function LinkTable({ s }: { s: GraphSummary }) {
  const rows = linkRows(s);
  return (
    <Table.ScrollContainer minWidth={560}>
      <Table verticalSpacing={2} fz="sm" data-testid="graph-links">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>from</Table.Th>
            <Table.Th>to</Table.Th>
            <Table.Th ta="right">edges</Table.Th>
            <Table.Th>relations</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={`${r.from}|${r.to}`}>
              <Table.Td>
                <Mono>{r.from}</Mono>
              </Table.Td>
              <Table.Td>
                <Mono>{r.to}</Mono>
              </Table.Td>
              <Table.Td ta="right">{r.count}</Table.Td>
              <Table.Td>
                <Text size="xs">{r.rels.map((x) => `${x.rel} ${x.count}`).join(' · ')}</Text>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/** One node in full: its attributes, every edge in and out, and the two walks as lists (the drawings' twin). */
export function NodeView({
  node,
  depth,
  setDepth,
}: {
  node: string;
  depth: number;
  setDepth: (d: number) => void;
}) {
  const q = useGraph('show', { node });
  return (
    <Section
      title={
        <>
          Node <Mono>{node}</Mono>
        </>
      }
      description="Its attributes, every edge in and out, and the two walks: what depends on it (impact) and what it depends on (lineage)."
    >
      <div data-testid="graph-node">
        <Load q={q}>
          {(d) => {
            const attrs = attrRows(d.node.attrs);
            const edges = edgeRows(d);
            return (
              <Stack gap="md">
                <Group gap="sm" wrap="wrap">
                  <Badge variant="default" tt="none">
                    {d.node.kind}
                  </Badge>
                  <Text fw={600}>{d.node.label}</Text>
                </Group>
                {attrs.length ? (
                  <Table.ScrollContainer minWidth={420}>
                    <Table verticalSpacing={2} fz="sm">
                      <Table.Thead>
                        <Table.Tr>
                          <Table.Th>attribute</Table.Th>
                          <Table.Th>value</Table.Th>
                        </Table.Tr>
                      </Table.Thead>
                      <Table.Tbody>
                        {attrs.map(([k, v]) => (
                          <Table.Tr key={k}>
                            <Table.Td>
                              <Mono>{k}</Mono>
                            </Table.Td>
                            <Table.Td>
                              <Mono>{v}</Mono>
                            </Table.Td>
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  </Table.ScrollContainer>
                ) : null}
                <Table.ScrollContainer minWidth={640}>
                  <Table verticalSpacing={4} fz="sm" data-testid="graph-edges">
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>direction</Table.Th>
                        <Table.Th>relation</Table.Th>
                        <Table.Th ta="right">count</Table.Th>
                        <Table.Th>nodes</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {edges.length ? (
                        edges.map((e) => (
                          <Table.Tr key={`${e.dir}:${e.rel}`}>
                            <Table.Td className={u.nowrap}>
                              {e.dir === 'out' ? 'out →' : '← in'}
                            </Table.Td>
                            <Table.Td>
                              <Mono>{e.rel}</Mono>
                            </Table.Td>
                            <Table.Td ta="right">{e.count}</Table.Td>
                            <Table.Td>
                              <Group gap={8} wrap="wrap">
                                {e.nodes.map((n) => (
                                  <Anchor
                                    key={n.id}
                                    component={Link}
                                    to={to.graph(n.id)}
                                    size="sm"
                                    ff="monospace"
                                    className={u.anywhere}
                                  >
                                    {n.id}
                                  </Anchor>
                                ))}
                                {e.count > e.nodes.length ? (
                                  <Text span size="xs" c="dimmed">
                                    +{e.count - e.nodes.length} more
                                  </Text>
                                ) : null}
                              </Group>
                            </Table.Td>
                          </Table.Tr>
                        ))
                      ) : (
                        <Table.Tr>
                          <Table.Td colSpan={4}>
                            <Empty>No edges.</Empty>
                          </Table.Td>
                        </Table.Tr>
                      )}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
                <Group gap="sm" align="center" wrap="wrap">
                  <Text size="sm">Walk depth</Text>
                  <SegmentedControl
                    size="xs"
                    value={String(depth)}
                    onChange={(v) => setDepth(clampDepth(v))}
                    data={DEPTHS.map((n) => String(n))}
                    aria-label="Walk depth"
                  />
                </Group>
                <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
                  <WalkList node={d.node.id} mode="impact" depth={depth} />
                  <WalkList node={d.node.id} mode="lineage" depth={depth} />
                </SimpleGrid>
              </Stack>
            );
          }}
        </Load>
      </div>
    </Section>
  );
}

export function Check() {
  const q = useGraph('check', { limit: 500 });
  return (
    <Section
      title="Check"
      description="What the graph finds wrong: an edge to a node nobody declared (error), a reference that does not resolve (warning), and the surface-parity notes — a route no MCP tool calls, a dash command no console operation runs (info). Each rule names its fix and the file to make it in; a finding copies as an issue to file."
      actions={<RunButton op="graph-check">Run the check as a job</RunButton>}
    >
      <div data-testid="graph-check">
        <Load q={q}>
          {(c) => {
            const groups = groupCheck(c);
            if (!groups.length) return <Status tone="good">Nothing to report.</Status>;
            const open = groups.filter((g) => g.severity !== 'info').map((g) => g.rule);
            return (
              <Stack gap="xs">
                <Group gap="xs">
                  {(['error', 'warn', 'info'] as const).map((s) => (
                    <Status key={s} tone={severityTone(s)}>
                      {c.tally[s] ?? 0} {s === 'warn' ? 'warning' : s === 'info' ? 'note' : 'error'}
                      {(c.tally[s] ?? 0) === 1 ? '' : 's'}
                    </Status>
                  ))}
                </Group>
                <Accordion multiple defaultValue={open} variant="separated">
                  {groups.map((g) => (
                    <Accordion.Item key={g.rule} value={g.rule} data-rule={g.rule}>
                      <Accordion.Control>
                        <Group gap="sm" wrap="wrap">
                          <SeverityPill severity={g.severity} />
                          <Mono>{g.rule}</Mono>
                          <Text span size="sm" c="dimmed">
                            {g.findings.length}
                          </Text>
                        </Group>
                      </Accordion.Control>
                      <Accordion.Panel>
                        {g.means ? <Text size="sm">{g.means}</Text> : null}
                        {g.fix ? (
                          <Text size="xs" c="dimmed" mb="xs">
                            Fix: <FixText fix={g.fix} file={g.file} />
                          </Text>
                        ) : null}
                        <Stack gap={2}>
                          {g.findings.map((f, i) => (
                            <Group key={`${f.node ?? ''}:${i}`} gap={6} wrap="wrap">
                              {f.node ? (
                                <Anchor
                                  component={Link}
                                  to={to.graph(f.node)}
                                  size="sm"
                                  ff="monospace"
                                  className={u.anywhere}
                                >
                                  {f.node}
                                </Anchor>
                              ) : null}
                              <Text span size="sm" className={u.anywhere}>
                                {f.message}
                              </Text>
                              {f.file && f.file !== g.file ? (
                                <Text span size="xs" c="dimmed">
                                  in <FileLink path={f.file} />
                                </Text>
                              ) : null}
                              <IssueCopy f={f} g={g} />
                            </Group>
                          ))}
                        </Stack>
                      </Accordion.Panel>
                    </Accordion.Item>
                  ))}
                </Accordion>
              </Stack>
            );
          }}
        </Load>
      </div>
    </Section>
  );
}

/** A value with a button that copies it. */
export function Copyable({
  label,
  value,
  testId,
}: {
  label: string;
  value: string;
  testId?: string;
}) {
  return (
    <Group gap="xs" wrap="nowrap" align="flex-start" data-testid={testId}>
      <Text size="xs" c="dimmed" className={css.twinLabel}>
        {label}
      </Text>
      <Code className={`${u.anywhere} ${u.flexFill}`}>{value}</Code>
      <CopyIcon value={value} what={label} />
    </Group>
  );
}

export function CopyIcon({ value, what, icon }: { value: string; what: string; icon?: ReactNode }) {
  return (
    <CopyButton value={value} timeout={1500}>
      {({ copied, copy }) => (
        <Tooltip label={copied ? 'Copied' : `Copy the ${what}`}>
          <ActionIcon
            size="sm"
            variant="subtle"
            color={copied ? 'teal' : 'gray'}
            onClick={copy}
            aria-label={`Copy the ${what}`}
          >
            {copied ? <IconCheck size={14} /> : (icon ?? <IconCopy size={14} />)}
          </ActionIcon>
        </Tooltip>
      )}
    </CopyButton>
  );
}

/** A rule's fix with its file linked: in place when the text names it, else after it. */
function FixText({ fix, file }: { fix: string; file: string | null }) {
  if (!file) return <>{fix}</>;
  const at = fix.indexOf(file);
  if (at < 0)
    return (
      <>
        {fix} · in <FileLink path={file} />
      </>
    );
  return (
    <>
      {fix.slice(0, at)}
      <FileLink path={file} />
      {fix.slice(at + file.length)}
    </>
  );
}

/** A hub file, linked to where it is read on GitHub. */
export function FileLink({ path }: { path: string }) {
  return (
    <Anchor
      href={gh.hubFile(path)}
      target="_blank"
      rel="noreferrer"
      size="xs"
      ff="monospace"
      className={u.anywhere}
    >
      {path}
    </Anchor>
  );
}

/** A finding as an issue's title and body, to copy: the page files nothing (docs/prd/GRAPH-MODULE.md guardrails). */
function IssueCopy({ f, g }: { f: GraphCheckFinding; g: CheckGroup }) {
  const issue = issueFor(f, g);
  return (
    <Group gap={0} wrap="nowrap" data-testid="graph-issue-copy">
      <CopyIcon value={issue.title} what="issue title" icon={<IconHeading size={14} />} />
      <CopyIcon value={issue.body} what="issue body" icon={<IconFileText size={14} />} />
    </Group>
  );
}

/** Views of the page saved by name in this browser, each the URL's query string. */
export function SavedViews({ search, go }: { search: string; go: (search: string) => void }) {
  const [views, setViews] = usePrefList<SavedView>(VIEWS_KEY, cleanViews);
  const [name, setName] = useState('');
  const save = () => {
    setViews(saveView(views, name, search));
    setName('');
  };
  return (
    <Popover position="bottom-end" shadow="md" width={320} trapFocus>
      <Popover.Target>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconBookmark size={14} />}
          data-testid="graph-views"
        >
          Views{views.length ? ` (${views.length})` : ''}
        </Button>
      </Popover.Target>
      <Popover.Dropdown>
        <Stack gap="xs">
          <Group gap="xs" wrap="nowrap" align="flex-end">
            <TextInput
              size="xs"
              label="Save this view as"
              value={name}
              onChange={(e) => setName(e.currentTarget.value)}
              className={u.flexFill}
              onKeyDown={(e) => {
                if (e.key === 'Enter') save();
              }}
              data-testid="graph-views-name"
            />
            <Button size="xs" onClick={save} disabled={!name.trim()}>
              Save
            </Button>
          </Group>
          {views.length ? (
            views.map((v) => (
              <Group key={v.name} gap={4} wrap="nowrap" justify="space-between">
                <Button
                  variant="subtle"
                  size="compact-xs"
                  onClick={() => go(v.search)}
                  className={u.flexFill}
                  justify="flex-start"
                >
                  {v.name}
                </Button>
                <ActionIcon
                  size="sm"
                  variant="subtle"
                  color="gray"
                  aria-label={`Forget the view ${v.name}`}
                  onClick={() => setViews(views.filter((x) => x.name !== v.name))}
                >
                  <IconTrash size={14} />
                </ActionIcon>
              </Group>
            ))
          ) : (
            <Text size="xs" c="dimmed">
              None saved yet.
            </Text>
          )}
          <Text size="xs" c="dimmed">
            Kept in this browser only.
          </Text>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}
