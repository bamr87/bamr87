// The Graph page's workbench (docs/prd/GRAPH-MODULE.md, G3): every action of the
// fleet graph run from the page, each beside the command a terminal runs and the
// MCP call an agent makes for the same answer, so the page teaches the other
// doors. `report` gives Markdown to paste into a pull request, `diff` what this
// checkout adds to or drops from a branch, `modules` the console's scorecard (G6),
// `export` a file to download. It reads
// and writes nothing on the server; its state is the URL's, and its rules live
// in graphView.ts.
import { useState, type ReactNode } from 'react';
import {
  Anchor,
  Badge,
  Button,
  Code,
  CopyButton,
  Group,
  List,
  Select,
  SegmentedControl,
  Stack,
  Table,
  Text,
  TextInput,
} from '@mantine/core';
import { Link } from 'react-router';
import { IconCheck, IconCopy, IconDownload, IconPlayerPlay } from '@tabler/icons-react';
import { useGraph } from '../api/hooks';
import type {
  GraphCheckFinding,
  GraphDiff,
  GraphExport,
  GraphModules,
  GraphNodeRef,
  GraphReport,
  GraphSummary,
  ModuleDimension,
} from '../api/orchestrationTypes';
import { Banner, Load, Mono, Section, Status } from '../components/ui';
import { to } from '../lib/links';
import u from '../styles/utils.module.css';
import { SeverityPill } from './OrchestrationParts';
import { Copyable, NodePicker } from './GraphParts';
import {
  DEPTHS,
  WB_ACTIONS,
  WB_FIELDS,
  WB_SAYS,
  cliFor,
  mcpFor,
  wbReady,
  type GraphState,
  type WbAction,
  type WbQuery,
} from './graphView';
import css from './GraphParts.module.css';

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

const queryOf = (st: GraphState): WbQuery => ({
  act: st.act,
  node: st.node,
  to: st.to,
  text: st.text,
  kind: st.kind,
  depth: st.depth,
  base: st.base,
});

function Form({
  draft,
  setDraft,
  kinds,
  run,
  depth,
  base,
}: {
  draft: WbQuery;
  setDraft: (q: WbQuery) => void;
  kinds: string[];
  run: () => void;
  depth: number;
  base: string;
}) {
  const f = WB_FIELDS[draft.act];
  const put = (p: Partial<WbQuery>) => setDraft({ ...draft, ...p });
  return (
    <Stack gap="xs">
      <Select
        size="xs"
        label="Action"
        value={draft.act}
        allowDeselect={false}
        data-testid="graph-wb-action"
        className={css.action}
        data={WB_ACTIONS.map((a) => ({ value: a, label: a }))}
        onChange={(v) => v && put({ act: v as WbAction })}
      />
      <Text size="xs" c="dimmed">
        {WB_SAYS[draft.act]}.
      </Text>
      <Group gap="sm" wrap="wrap" align="flex-end">
        {f.includes('node') ? (
          <NodePicker
            label={
              draft.act === 'report'
                ? 'node, or a hub file path'
                : draft.act === 'path'
                  ? 'from'
                  : 'node'
            }
            value={draft.node}
            onPick={(n) => put({ node: n })}
            onType={(n) => put({ node: n })}
            testId="graph-wb-node"
          />
        ) : null}
        {f.includes('to') ? (
          <NodePicker
            label="to"
            value={draft.to}
            onPick={(n) => put({ to: n })}
            onType={(n) => put({ to: n })}
            testId="graph-wb-to"
          />
        ) : null}
        {f.includes('text') ? (
          <TextInput
            size="xs"
            label="text"
            value={draft.text}
            onChange={(e) => put({ text: e.currentTarget.value })}
            className={u.flexFillWide}
          />
        ) : null}
        {f.includes('kind') ? (
          <Select
            size="xs"
            label="kind"
            placeholder="every kind"
            clearable
            value={draft.kind || null}
            data={kinds}
            onChange={(v) => put({ kind: v ?? '' })}
          />
        ) : null}
        {f.includes('base') ? (
          <TextInput
            size="xs"
            label="base: a branch, tag or commit"
            placeholder={base}
            value={draft.base}
            data-testid="graph-wb-base"
            onChange={(e) => put({ base: e.currentTarget.value.trim() })}
            onKeyDown={(e) => {
              if (e.key === 'Enter') run();
            }}
          />
        ) : null}
        {f.includes('depth') ? (
          <Stack gap={2}>
            <Text size="xs">depth</Text>
            <SegmentedControl
              size="xs"
              value={String(draft.depth)}
              onChange={(v) => put({ depth: Number(v) })}
              aria-label="Depth"
              data={DEPTHS.map((d) => ({ value: String(d), label: String(d) }))}
            />
          </Stack>
        ) : null}
        <Button
          size="xs"
          leftSection={<IconPlayerPlay size={14} />}
          onClick={run}
          disabled={!wbReady(draft)}
          data-testid="graph-wb-run"
        >
          Run
        </Button>
      </Group>
      <Stack gap={4} data-testid="graph-wb-twins">
        <Copyable label="terminal" value={cliFor(draft, depth)} testId="graph-wb-cli" />
        <Copyable label="MCP" value={mcpFor(draft, depth)} testId="graph-wb-mcp" />
      </Stack>
    </Stack>
  );
}

function NodeList({ rows, open }: { rows: GraphNodeRef[]; open: (id: string) => void }) {
  return (
    <List size="sm" spacing={2} listStyleType="none">
      {rows.map((n) => (
        <List.Item key={n.id}>
          <Button
            variant="subtle"
            size="compact-xs"
            ff="monospace"
            onClick={() => open(n.id)}
            className={u.anywhere}
          >
            {n.id}
          </Button>
        </List.Item>
      ))}
    </List>
  );
}

function FindingRows({ rows }: { rows: GraphCheckFinding[] }) {
  return (
    <Stack gap={2}>
      {rows.map((f, i) => (
        <Group key={`${f.rule}:${f.node ?? ''}:${i}`} gap={6} wrap="wrap">
          <SeverityPill severity={f.severity} />
          <Mono>{f.rule}</Mono>
          <Text span size="sm" className={u.anywhere}>
            {f.message}
          </Text>
        </Group>
      ))}
    </Stack>
  );
}

function ReportView({ r, draw }: { r: GraphReport; draw: (id: string) => void }) {
  return (
    <Stack gap="sm" data-testid="graph-wb-report">
      <Group gap="xs" wrap="wrap">
        <Text size="sm">
          {r.count} node(s) depend on it within {r.depth} step(s)
        </Text>
        {Object.entries(r.by_kind).map(([k, n]) => (
          <Badge key={k} variant="light" tt="none">
            {k} {n}
          </Badge>
        ))}
      </Group>
      <Group gap="xs">
        <CopyButton value={r.markdown}>
          {({ copied, copy }) => (
            <Button
              size="xs"
              variant="light"
              leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
              onClick={copy}
              data-testid="graph-wb-copy-md"
            >
              {copied ? 'Copied' : 'Copy as Markdown for a PR'}
            </Button>
          )}
        </CopyButton>
        {r.nodes[0] ? (
          <Button size="xs" variant="default" onClick={() => draw(r.nodes[0].id)}>
            Draw the impact
          </Button>
        ) : null}
      </Group>
      {r.regenerate.length ? (
        <Section mt="sm" title="Needs regenerating or refreshing">
          <Stack gap={2}>
            {r.regenerate.map((g) => (
              <Text key={g.node} size="sm">
                <Mono>{g.node}</Mono> {g.how} <Mono>{g.by}</Mono>
              </Text>
            ))}
          </Stack>
        </Section>
      ) : null}
      {r.findings.length ? (
        <Section mt="sm" title="Open findings on what it touches">
          <FindingRows rows={r.findings} />
        </Section>
      ) : null}
      <Code block className={css.doc}>
        {r.markdown}
      </Code>
    </Stack>
  );
}

function Sides({
  title,
  added,
  removed,
  render,
}: {
  title: string;
  added: number;
  removed: number;
  render: (side: 'added' | 'removed') => ReactNode;
}) {
  if (!added && !removed) return null;
  return (
    <Section mt="sm" title={`${title}: +${added} −${removed}`}>
      <Stack gap="xs">
        {added ? (
          <Stack gap={2}>
            <Text size="xs" c="teal">
              added
            </Text>
            {render('added')}
          </Stack>
        ) : null}
        {removed ? (
          <Stack gap={2}>
            <Text size="xs" c="red">
              removed
            </Text>
            {render('removed')}
          </Stack>
        ) : null}
      </Stack>
    </Section>
  );
}

function DiffView({ d, open }: { d: GraphDiff; open: (id: string) => void }) {
  const t = d.tally;
  return (
    <Stack gap="sm" data-testid="graph-wb-diff">
      <Text size="sm">
        <Mono>{d.base.label}</Mono> → <Mono>{d.head.label}</Mono>: {d.base.nodes.toLocaleString()} →{' '}
        {d.head.nodes.toLocaleString()} nodes, {d.base.edges.toLocaleString()} →{' '}
        {d.head.edges.toLocaleString()} edges
      </Text>
      {d.same ? (
        <Status tone="good">No difference: this checkout's control plane is the base's.</Status>
      ) : (
        <Group gap="xs" wrap="wrap">
          <Status tone="info">
            nodes +{t.nodes.added} −{t.nodes.removed} ~{t.nodes.changed}
          </Status>
          <Status tone="info">
            edges +{t.edges.added} −{t.edges.removed}
          </Status>
          <Status tone={t.findings.added ? 'warn' : 'good'}>
            findings +{t.findings.added} −{t.findings.removed}
          </Status>
        </Group>
      )}
      {d.inputs.length ? (
        <Banner tone="info" title="Read on one side only">
          {d.inputs.map((i) => `${i.path} (${i.base ? 'the base' : 'this checkout'})`).join(' · ')}:
          the other side has no such file. It was added or removed between the two, or it is
          uncommitted or ignored here, so part of the difference may come from it.
        </Banner>
      ) : null}
      {d.local.length ? (
        <Text size="xs" c="dimmed">
          Not compared, as only this machine has them (git ignores them): {d.local.join(' · ')}.
        </Text>
      ) : null}
      {d.truncated ? (
        <Text size="xs" c="dimmed">
          Lists are cut at 500; the terminal's <Mono>--json</Mono> has every row.
        </Text>
      ) : null}
      {Object.keys(d.by_kind).length ? (
        <Table.ScrollContainer minWidth={320}>
          <Table striped withTableBorder fz="sm" data-testid="graph-wb-diff-kinds">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>kind</Table.Th>
                <Table.Th>added</Table.Th>
                <Table.Th>removed</Table.Th>
                <Table.Th>changed</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {Object.entries(d.by_kind).map(([k, c]) => (
                <Table.Tr key={k}>
                  <Table.Td>{k}</Table.Td>
                  <Table.Td>{c.added}</Table.Td>
                  <Table.Td>{c.removed}</Table.Td>
                  <Table.Td>{c.changed}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      ) : null}
      <Sides
        title="Findings"
        added={t.findings.added}
        removed={t.findings.removed}
        render={(s) => <FindingRows rows={d.findings[s]} />}
      />
      <Sides
        title="Nodes"
        added={t.nodes.added}
        removed={t.nodes.removed}
        render={(s) => <NodeList rows={d.nodes[s]} open={s === 'added' ? open : () => undefined} />}
      />
      {d.nodes.changed.length ? (
        <Section mt="sm" title={`Nodes changed: ${t.nodes.changed}`}>
          <Stack gap={2}>
            {d.nodes.changed.map((n) => (
              <Text key={n.id} size="sm" className={u.anywhere}>
                <Mono>{n.id}</Mono>{' '}
                {Object.entries(n.changes)
                  .map(([k, v]) => `${k}: ${JSON.stringify(v.base)} → ${JSON.stringify(v.head)}`)
                  .join('; ')}
              </Text>
            ))}
          </Stack>
        </Section>
      ) : null}
      <Sides
        title="Edges"
        added={t.edges.added}
        removed={t.edges.removed}
        render={(s) => (
          <Stack gap={0}>
            {d.edges[s].map((e) => (
              <Text
                key={`${e.from}|${e.rel}|${e.to}`}
                size="sm"
                ff="monospace"
                className={u.anywhere}
              >
                {e.from} —{e.rel}→ {e.to}
              </Text>
            ))}
          </Stack>
        )}
      />
    </Stack>
  );
}

const SCORE_COLOR = ['red', 'yellow', 'teal'] as const;

function ModulesView({ m }: { m: GraphModules }) {
  const dims = Object.keys(m.dimensions) as ModuleDimension[];
  return (
    <Stack gap="xs" data-testid="graph-wb-modules">
      <Text size="sm">
        {m.count} modules, each dimension 0-2 ({m.max} at most), the lowest first: the order of the
        next build-out epics (<Mono>docs/MODULE-BUILDOUT.md</Mono>). A score's reason is its title.
      </Text>
      <Group gap="xs" wrap="wrap">
        {dims.map((d) => (
          <Badge key={d} variant="light" tt="none" title={m.dimensions[d]}>
            {d}: {m.tally[d]['0']} at 0
          </Badge>
        ))}
      </Group>
      <Table.ScrollContainer minWidth={560}>
        <Table striped withTableBorder fz="sm" data-testid="graph-wb-modules-table">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>module</Table.Th>
              <Table.Th>total</Table.Th>
              {dims.map((d) => (
                <Table.Th key={d}>{d}</Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {m.modules.map((r) => (
              <Table.Tr key={r.path}>
                <Table.Td>
                  <Anchor component={Link} to={r.path} size="sm">
                    {r.label}
                  </Anchor>{' '}
                  <Text span size="xs" c="dimmed">
                    {r.section}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" fw={600}>
                    {r.total}
                  </Text>
                </Table.Td>
                {dims.map((d) => (
                  <Table.Td key={d}>
                    <Badge
                      size="sm"
                      variant="light"
                      color={SCORE_COLOR[r.scores[d]] ?? 'gray'}
                      title={r.why[d]}
                      aria-label={`${d} ${r.scores[d]}: ${r.why[d]}`}
                    >
                      {r.scores[d]}
                    </Badge>
                  </Table.Td>
                ))}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Stack>
  );
}

function ExportView({ x, kind }: { x: GraphExport; kind: string }) {
  const name = `fleet-graph${kind ? `-${kind}` : ''}.json`;
  return (
    <Stack gap="xs" data-testid="graph-wb-export">
      <Text size="sm">
        {x.nodes.length.toLocaleString()} nodes and {x.edges.length.toLocaleString()} edges
        {kind ? ` touching ${kind}` : ''}.
      </Text>
      <Group gap="xs">
        <Button
          size="xs"
          variant="light"
          leftSection={<IconDownload size={14} />}
          onClick={() => download(name, `${JSON.stringify(x, null, 1)}\n`)}
        >
          Download {name}
        </Button>
      </Group>
      <Text size="xs" c="dimmed">
        A saved export is a base for <Mono>tools/dash graph diff --base-file {name}</Mono> at a
        terminal.
      </Text>
    </Stack>
  );
}

function Result({ q, set }: { q: WbQuery; set: (p: Partial<GraphState>) => void }) {
  const ans = useGraph(
    q.act,
    {
      node: q.node,
      to: q.to,
      text: q.text,
      kind: q.kind,
      depth: q.depth,
      base: q.base,
      limit: q.act === 'find' ? 200 : 500,
    },
    wbReady(q)
  );
  const open = (id: string) => set({ tab: 'node', node: id, open: [] });
  return (
    <Load q={ans}>
      {(doc) => {
        if (q.act === 'report')
          return (
            <ReportView
              r={doc as GraphReport}
              draw={(id) => set({ tab: 'node', node: id, mode: 'impact', open: [] })}
            />
          );
        if (q.act === 'diff') return <DiffView d={doc as GraphDiff} open={open} />;
        if (q.act === 'export') return <ExportView x={doc as GraphExport} kind={q.kind} />;
        if (q.act === 'modules') return <ModulesView m={doc as GraphModules} />;
        return (
          <Stack gap="xs" data-testid="graph-wb-json">
            {q.act === 'path' ? (
              <Group>
                <Button size="xs" variant="default" onClick={() => set({ tab: 'path' })}>
                  Draw the path
                </Button>
              </Group>
            ) : null}
            {['show', 'impact', 'lineage'].includes(q.act) ? (
              <Group>
                <Button
                  size="xs"
                  variant="default"
                  onClick={() =>
                    set({
                      tab: 'node',
                      mode: q.act === 'show' ? 'neighbourhood' : (q.act as 'impact' | 'lineage'),
                      open: [],
                    })
                  }
                >
                  Draw it
                </Button>
              </Group>
            ) : null}
            <Code block className={css.doc}>
              {JSON.stringify(doc, null, 2)}
            </Code>
          </Stack>
        );
      }}
    </Load>
  );
}

/** The workbench tab. Mount it with a key of the URL's state, so the form starts from what the URL says. */
export function Workbench({
  s,
  st,
  set,
}: {
  s: GraphSummary;
  st: GraphState;
  set: (p: Partial<GraphState>) => void;
}) {
  const ran = queryOf(st);
  const [draft, setDraft] = useState<WbQuery>(ran);
  const run = () => {
    if (wbReady(draft)) set({ ...draft });
  };
  return (
    <Stack gap="md" data-testid="graph-workbench">
      <Text size="sm" c="dimmed">
        Every question the graph answers, run here. Each shows the command a terminal runs and the
        MCP call an agent makes for the same document.
        {s.config ? (
          <>
            {' '}
            Left empty, depth is {s.config.depth}, a list holds {s.config.limit} rows and diff
            compares with <Mono>{s.config.diff_base}</Mono>:{' '}
            <Anchor component={Link} to={to.config(s.config.block)} data-testid="graph-wb-config">
              the {s.config.block} block
            </Anchor>{' '}
            of {s.config.file}.
          </>
        ) : null}
      </Text>
      <Form
        draft={draft}
        setDraft={setDraft}
        kinds={Object.keys(s.by_kind).sort()}
        run={run}
        depth={s.config?.depth ?? 3}
        base={s.config?.diff_base || 'origin/main'}
      />
      {wbReady(ran) ? (
        <Result q={ran} set={set} />
      ) : (
        <Text size="sm" c="dimmed">
          Pick a node, then Run.
        </Text>
      )}
    </Stack>
  );
}
