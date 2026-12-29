// One repository on the Space map (GET /api/space/{repo}, docs/SPACE-MAP.md): the Map draws its folders and files by
// size, count or lines and colours them by type, by last change or by what is worth a review; Review lists each
// finding with its files, why it matters and what to do; Files is the plain table. The address holds the folder, the
// picked file, the measure and the colour, so Back goes up and a view can be sent to someone. Read-only: a finding
// leaves the page as text to paste into an issue.
import { useEffect, useMemo, useState } from 'react';
import {
  Anchor,
  Badge,
  Box,
  Breadcrumbs,
  Button,
  CopyButton,
  Group,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Tabs,
  Text,
  TextInput,
  Tooltip,
  UnstyledButton,
} from '@mantine/core';
import { IconCheck, IconCopy } from '@tabler/icons-react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { hasConsole } from '../api/backend';
import { useSpaceFleet, useSpaceRepo } from '../api/hooks';
import type {
  SpaceFinding,
  SpaceItem,
  SpaceKind,
  SpaceMeasure,
  SpaceRepoDoc,
} from '../api/spaceTypes';
import { AskAgent } from '../components/AskAgent';
import { HBars } from '../components/Charts';
import { DataTable } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import {
  Banner,
  Empty,
  External,
  Load,
  LocalOnly,
  Mono,
  PageHeader,
  Section,
  StatTile,
  Status,
  type Tone,
} from '../components/ui';
import { to } from '../lib/links';
import classes from './Space.module.css';
import { FileCard, FolderPanel, Legend, Map, Swatch } from './SpaceParts';
import {
  COLOURS,
  KIND_COLOR,
  MEASURES,
  TABS,
  because,
  crumbs,
  fileOf,
  files,
  inside,
  isShown,
  issueText,
  kindLabels,
  marks,
  onGitHub,
  oneOf,
  places,
  share,
  size,
  tiles,
  tree,
  type Colour,
  type SpaceFile,
} from './spaceView';

type Ready = Extract<SpaceRepoDoc, { available: true }>;
type Set = (next: Record<string, string | undefined>, replace?: boolean) => void;

const TONE: Record<string, Tone> = { error: 'crit', warn: 'warn', info: 'info' };
const LEVEL: Record<string, string> = {
  error: 'over the limit',
  warn: 'worth a look',
  info: 'suggestion',
};

export function SpaceRepo() {
  const { repo = '' } = useParams();
  return (
    <>
      <PageHeader
        title={`Space map: ${repo}`}
        crumbs={[{ label: 'Space map', to: to.space() }, { label: repo }]}
        actions={hasConsole() ? <Switcher repo={repo} /> : null}
      />
      {hasConsole() ? (
        <Body key={repo} repo={repo} />
      ) : (
        <LocalOnly what="The space map reads the checkouts on the operator's machine" />
      )}
    </>
  );
}

function Switcher({ repo }: { repo: string }) {
  const navigate = useNavigate();
  const q = useSpaceFleet();
  return (
    <>
      <AskAgent
        question={`Use fleet_space with repo=${repo}. What is the most useful clean-up or reorganization in this repository, and what should be checked before doing it?`}
      />
      <Select
        size="xs"
        searchable
        aria-label="Open another repository"
        placeholder="Another repository"
        data={(q.data?.repos ?? []).map((r) => r.name)}
        value={null}
        onChange={(v) => v && navigate(to.space(v))}
      />
    </>
  );
}

function Body({ repo }: { repo: string }) {
  const q = useSpaceRepo(repo);
  return (
    <Load q={q}>
      {(doc) =>
        doc.available ? (
          <Repo doc={doc} />
        ) : (
          <Banner tone="warn" title={`${doc.name} cannot be read here`}>
            The reason: {doc.reason}. <Mono>{`git submodule update --init ${doc.path}`}</Mono>{' '}
            checks it out.
          </Banner>
        )
      }
    </Load>
  );
}

function Repo({ doc }: { doc: Ready }) {
  const [sp, setSp] = useSearchParams();
  const tab = oneOf(TABS, sp.get('tab'), 'map');
  const list = useMemo(() => doc.files_table.map(fileOf), [doc]);
  const set: Set = (next, replace = false) => {
    const qs = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(next)) v ? qs.set(k, v) : qs.delete(k);
    setSp(qs, { replace, preventScrollReset: true });
  };
  const found = doc.findings.reduce((n, f) => n + f.count, 0);
  const times = doc.bytes ? doc.history_bytes / doc.bytes : 0;
  return (
    <>
      <Text size="xs" c="dimmed" mb="sm">
        <External href={onGitHub(doc, '', true)} size="xs">
          {doc.nwo || doc.name} @ {doc.head.slice(0, 9)}
        </External>
        {doc.committed_at ? ` · committed ${doc.committed_at.slice(0, 10)}` : ''} ·{' '}
        <Anchor component={Link} to={to.project(doc.name)} size="xs">
          project page
        </Anchor>
      </Text>
      {doc.limits.override ? (
        <Banner tone="info" title="This repository has limits of its own">
          {doc.limits.override}
        </Banner>
      ) : null}
      <SimpleGrid cols={{ base: 2, lg: 4 }}>
        <StatTile
          label="Committed"
          value={size(doc.bytes)}
          sub={`${files(doc.files)}, ${doc.lines.toLocaleString('en-US')} lines of text`}
        />
        <StatTile
          label="To review"
          value={size(doc.review.bytes)}
          sub={
            doc.exempt
              ? `${doc.exempt}: the space limits do not apply`
              : `${files(doc.review.files)}, ${share(doc.review.bytes, doc.bytes)} of what is committed`
          }
        />
        <StatTile
          label="Git history"
          value={size(doc.history_bytes)}
          sub={`${doc.commits.toLocaleString('en-US')} commits${times >= 1.5 ? `, ${times.toFixed(times < 10 ? 1 : 0)}× the files` : ''}`}
        />
        <StatTile
          label="Largest file"
          value={size(Math.max(0, ...list.map((f) => f.bytes)))}
          sub={<LargestFile list={list} repo={doc.name} />}
        />
      </SimpleGrid>
      <Tabs
        value={tab}
        onChange={(v) => set({ tab: v === 'map' ? undefined : (v ?? undefined) })}
        keepMounted={false}
        mt="lg"
      >
        <Tabs.List mb="md">
          <Tabs.Tab value="map">Map</Tabs.Tab>
          <Tabs.Tab
            value="review"
            rightSection={
              <Badge size="xs" variant="light">
                {found.toLocaleString('en-US')}
              </Badge>
            }
          >
            Review
          </Tabs.Tab>
          <Tabs.Tab value="files">Files</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="map">
          <MapTab doc={doc} list={list} sp={sp} set={set} />
        </Tabs.Panel>
        <Tabs.Panel value="review">
          <ReviewTab doc={doc} sp={sp} set={set} />
        </Tabs.Panel>
        <Tabs.Panel value="files">
          <FilesTab doc={doc} list={list} sp={sp} set={set} />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

function LargestFile({ list, repo }: { list: SpaceFile[]; repo: string }) {
  const f = list.reduce<SpaceFile | null>((a, b) => (a && a.bytes >= b.bytes ? a : b), null);
  return f ? (
    <Anchor component={Link} to={onMap(repo, f.path)} size="xs" className={classes.path}>
      {f.path}
    </Anchor>
  ) : (
    'no files'
  );
}

const onMap = (repo: string, file: string): string =>
  to.space(repo, { path: file.slice(0, Math.max(0, file.lastIndexOf('/'))), file });

function MapTab({
  doc,
  list,
  sp,
  set,
}: {
  doc: Ready;
  list: SpaceFile[];
  sp: URLSearchParams;
  set: Set;
}) {
  const by = oneOf(
    MEASURES.map((m) => m.value),
    sp.get('by'),
    'bytes' as SpaceMeasure
  );
  const colour = oneOf(
    COLOURS.map((m) => m.value),
    sp.get('colour'),
    'type' as Colour
  );
  const type = sp.get('type') ?? '';
  const path = sp.get('path') ?? '';
  const picked = list.find((f) => f.path === sp.get('file'));
  const [now] = useState(() => Date.now() / 1000);
  const marked = useMemo(() => marks(doc.findings, list), [doc, list]);
  const shown = useMemo(() => (type ? list.filter((f) => f.kind === type) : list), [list, type]);
  const folder = useMemo(() => tree(shown, path), [shown, path]);
  const data = useMemo(
    () => tiles(folder, { by, colour, marks: marked, now, kinds: kindLabels(doc.kinds_order) }),
    [folder, by, colour, marked, now, doc]
  );
  const typed = (k: SpaceKind | undefined) => set({ type: k }, true);
  const open = (p: string) => set({ path: p, file: undefined });
  return (
    <>
      <Group justify="space-between" gap="sm" mb="xs" wrap="wrap">
        <Group gap="xs" wrap="wrap">
          <SegmentedControl
            size="xs"
            value={by}
            onChange={(v) => set({ by: v === 'bytes' ? undefined : v }, true)}
            data={MEASURES}
            aria-label="Size the boxes by"
          />
          <SegmentedControl
            size="xs"
            value={colour}
            onChange={(v) => set({ colour: v === 'type' ? undefined : v }, true)}
            data={COLOURS}
            aria-label="Colour the boxes by"
          />
        </Group>
        <Legend
          colour={colour}
          order={doc.kinds_order}
          present={doc.kinds}
          type={type}
          onType={typed}
        />
      </Group>
      <Group gap="xs" mb="xs" wrap="wrap">
        <Breadcrumbs separatorMargin={4} fz="sm" aria-label="The open folder">
          {[{ name: doc.name, path: '' }, ...crumbs(path)].map((c, i, all) =>
            i === all.length - 1 ? (
              <Text key={c.path} size="sm" fw={600}>
                {c.name}
              </Text>
            ) : (
              <Anchor
                key={c.path}
                component="button"
                type="button"
                size="sm"
                onClick={() => open(c.path)}
              >
                {c.name}
              </Anchor>
            )
          )}
        </Breadcrumbs>
        {type && colour !== 'type' ? (
          <Button size="compact-xs" variant="default" onClick={() => typed(undefined)}>
            Only {kindLabels(doc.kinds_order)[type]?.toLowerCase() ?? type}: show every type
          </Button>
        ) : null}
      </Group>
      <div className={classes.explorer}>
        {data.length ? (
          <Map
            data={data}
            picked={picked?.path}
            label={`${path || doc.name} by ${by === 'bytes' ? 'size' : by}, coloured by ${COLOURS.find((x) => x.value === colour)!.label.toLowerCase()}. The list beside it has the same folders and files.`}
            onPick={(t) => (t.folder ? open(t.path) : set({ file: t.path }, true))}
          />
        ) : (
          <Empty>
            {folder.files
              ? 'Nothing here has lines of text to size by.'
              : `No ${type ? `${(kindLabels(doc.kinds_order)[type] ?? type).toLowerCase()} ` : ''}files in ${path ? `${path}/` : 'this repository'}.`}
          </Empty>
        )}
        <Stack gap="md">
          {picked ? (
            <FileCard
              repo={doc}
              file={picked}
              order={doc.kinds_order}
              findings={doc.findings}
              rules={doc.rules}
              now={now}
              onClose={() => set({ file: undefined }, true)}
            />
          ) : null}
          <FolderPanel
            repo={doc}
            folder={folder}
            only={type ? kindLabels(doc.kinds_order)[type] : undefined}
            whole={doc[by]}
            order={doc.kinds_order}
            by={by}
            findings={doc.findings}
            rules={doc.rules}
            picked={picked?.path ?? ''}
            onOpen={open}
            onFile={(p) => set({ file: p }, true)}
          />
        </Stack>
      </div>
    </>
  );
}

const FAMILIES = [
  {
    id: 'bloat',
    title: 'Make it smaller',
    description:
      'What takes space without earning it. Each is a question: search for the file and open it before removing it.',
  },
  {
    id: 'organize',
    title: 'Organize it',
    description:
      'Where the shape of the repository makes it harder to work in. Suggestions; nothing fails on them.',
  },
] as const;

function ReviewTab({ doc, sp, set }: { doc: Ready; sp: URLSearchParams; set: Set }) {
  const rule = sp.get('rule') ?? '';
  const path = sp.get('path') ?? '';
  if (doc.exempt)
    return (
      <Empty>
        This repository is {doc.exempt}, so the space limits do not apply to it (constitution §
        41.9). Its map still shows what it holds.
      </Empty>
    );
  if (!doc.findings.length)
    return (
      <Empty>
        Nothing to review: no file is over a limit, copied, unnamed or built, and no folder or
        source file is over the sizes the map points out.
      </Empty>
    );
  const all = doc.findings
    .map((f) => ({
      ...f,
      items: path
        ? f.items.filter(
            (i) => inside(i.path, path) || (i.others ?? []).some((o) => inside(o, path))
          )
        : f.items,
    }))
    .filter((f) => f.items.length);
  const shown = all.filter((f) => !rule || f.rule === rule);
  return (
    <>
      <Group gap={6} wrap="wrap" role="group" aria-label="Show one finding">
        {all.map((f) => (
          <UnstyledButton
            key={f.rule}
            className={classes.key}
            data-on={rule === f.rule || undefined}
            aria-pressed={rule === f.rule}
            onClick={() => set({ rule: rule === f.rule ? undefined : f.rule }, true)}
          >
            {doc.rules[f.rule].title}{' '}
            <Text span size="xs" fw={600}>
              {f.items.length.toLocaleString('en-US')}
            </Text>
          </UnstyledButton>
        ))}
        {path ? (
          <Button
            size="compact-xs"
            variant="default"
            onClick={() => set({ path: undefined }, true)}
          >
            Only in {path}/: show the whole repository
          </Button>
        ) : null}
      </Group>
      {!shown.length ? (
        <Empty>
          Nothing to review {rule ? 'for this finding ' : ''}
          {path ? `in ${path}/` : 'here'}.
        </Empty>
      ) : null}
      {FAMILIES.map((fam) => {
        const mine = shown.filter((f) => f.family === fam.id);
        return mine.length ? (
          <Section key={fam.id} title={fam.title} description={fam.description}>
            <Stack gap="md">
              {mine.map((f) => (
                <Finding key={f.rule} doc={doc} f={f} set={set} open={rule === f.rule} />
              ))}
            </Stack>
          </Section>
        ) : null;
      })}
    </>
  );
}

const FIRST = 8;

function Finding({ doc, f, set, open }: { doc: Ready; f: SpaceFinding; set: Set; open: boolean }) {
  const rule = doc.rules[f.rule];
  const [more, setMore] = useState(open);
  const bytes = f.items.reduce((n, i) => n + i.bytes, 0);
  const items = more ? f.items.slice(0, 200) : f.items.slice(0, FIRST);
  const where = f.items.length > FIRST ? places(f.items) : [];
  const text = issueText(doc, { ...f, count: f.items.length, bytes }, rule);
  return (
    <Paper p="md" data-space-finding={f.rule}>
      <Group justify="space-between" align="flex-start" gap="xs" wrap="wrap">
        <Group gap="xs" wrap="wrap">
          <Text fw={600}>{rule.title}</Text>
          <Status
            tone={TONE[f.level]}
            title={
              rule.law
                ? 'A limit of constitution § 41, set in _data/fleet.yml `space.defaults`'
                : 'Pointed out by the map; the size it starts at is in _data/fleet.yml `space.review`'
            }
          >
            {LEVEL[f.level]}
          </Status>
          <Text size="sm" c="dimmed">
            {f.items.length.toLocaleString('en-US')} · {size(bytes)}
          </Text>
        </Group>
        <Group gap="xs">
          {f.rule !== 'history' ? (
            <Button
              size="compact-xs"
              variant="default"
              onClick={() =>
                set({ tab: undefined, colour: 'review', rule: undefined, file: undefined })
              }
            >
              Show on the map
            </Button>
          ) : null}
          <CopyButton value={text} timeout={2000}>
            {({ copied, copy }) => (
              <Tooltip label="The finding and its files as Markdown, to paste into an issue">
                <Button
                  size="compact-xs"
                  variant="default"
                  leftSection={copied ? <IconCheck size={13} /> : <IconCopy size={13} />}
                  onClick={copy}
                >
                  {copied ? 'Copied' : 'Copy as an issue'}
                </Button>
              </Tooltip>
            )}
          </CopyButton>
        </Group>
      </Group>
      <Text size="sm" c="dimmed" mt={4} maw={900}>
        {rule.why} {rule.fix}
      </Text>
      {f.rule === 'history' ? null : (
        <>
          {where.length > 1 ? (
            <Stack gap={4} mt="sm">
              <Text size="xs" fw={600}>
                Where they are, by size in MB
              </Text>
              <HBars
                rows={where.map((w) => ({
                  path: w.path || '(the top folder)',
                  mb: Math.round((w.bytes / 1048576) * 10) / 10,
                  count: w.count,
                  raw: w.path,
                }))}
                label="path"
                value="mb"
                extra={(r) => ` · ${files(Number(r.count))}`}
                onPick={(r) => set({ path: String(r.raw) || undefined, rule: f.rule }, true)}
              />
            </Stack>
          ) : null}
          <Box mt="sm">
            <DataTable<SpaceItem>
              rows={items}
              rowKey={(i) => i.path}
              minWidth={520}
              columns={[
                {
                  key: 'path',
                  header: 'Path',
                  render: (i) => <ItemPath doc={doc} i={i} rule={f.rule} />,
                  sort: (i) => i.path,
                },
                ...(f.items.some((i) => because(f.rule, i))
                  ? [
                      {
                        key: 'why',
                        header: 'Holds',
                        render: (i: SpaceItem) => <Text size="sm">{because(f.rule, i)}</Text>,
                      },
                    ]
                  : []),
                {
                  key: 'bytes',
                  header: f.rule === 'copy' ? 'Extra copies' : 'Size',
                  num: true,
                  render: (i) => size(i.bytes),
                  sort: (i) => i.bytes,
                },
                {
                  key: 'gh',
                  header: '',
                  title: 'On GitHub',
                  render: (i) => (
                    <External href={onGitHub(doc, i.path, i.folder)} size="xs">
                      open
                    </External>
                  ),
                },
              ]}
            />
          </Box>
          {f.items.length > items.length ? (
            <Button
              size="compact-xs"
              variant="subtle"
              mt={6}
              onClick={() => setMore(true)}
              disabled={more}
            >
              {more
                ? `The first ${items.length} of ${f.items.length.toLocaleString('en-US')}: open a folder above for the rest`
                : f.items.length <= 200
                  ? `Show all ${f.items.length}`
                  : `Show 200 of ${f.items.length.toLocaleString('en-US')}`}
            </Button>
          ) : null}
        </>
      )}
    </Paper>
  );
}

function ItemPath({ doc, i, rule }: { doc: Ready; i: SpaceItem; rule: string }) {
  const link = (p: string, folder?: boolean) => (
    <Anchor
      component={Link}
      to={folder ? to.space(doc.name, { path: p }) : onMap(doc.name, p)}
      className={classes.path}
    >
      {p || '(the top folder)'}
      {folder && p ? '/' : ''}
    </Anchor>
  );
  return (
    <>
      {link(i.path, i.folder)}
      {rule === 'copy'
        ? (i.others ?? []).slice(0, 5).map((o) => (
            <div key={o}>
              <Text span size="xs" c="dimmed">
                also{' '}
              </Text>
              {link(o)}
            </div>
          ))
        : null}
      {rule === 'copy' && (i.others ?? []).length > 5 ? (
        <Text size="xs" c="dimmed">
          and {i.others!.length - 5} more
        </Text>
      ) : null}
    </>
  );
}

const MOST = 200;

function FilesTab({
  doc,
  list,
  sp,
  set,
}: {
  doc: Ready;
  list: SpaceFile[];
  sp: URLSearchParams;
  set: Set;
}) {
  const type = sp.get('type') ?? '';
  const path = sp.get('path') ?? '';
  // Typed text lives here and reaches the address after a pause: a box bound to the address drops letters.
  const [text, setText] = useState(sp.get('q') ?? '');
  const wanted = sp.get('q') ?? '';
  useEffect(() => {
    if (text === wanted) return undefined;
    const t = window.setTimeout(() => set({ q: text || undefined }, true), 250);
    return () => window.clearTimeout(t);
  });
  const hits = useMemo(
    () =>
      list.filter((f) => isShown(f, { path, kind: type, text })).sort((a, b) => b.bytes - a.bytes),
    [list, path, type, text]
  );
  const labels = kindLabels(doc.kinds_order);
  return (
    <>
      <Group gap="xs" mb="sm" wrap="wrap" align="flex-end">
        <TextInput
          size="xs"
          label="Path contains"
          value={text}
          onChange={(e) => setText(e.currentTarget.value)}
          placeholder="previews/ or .png"
        />
        <Select
          size="xs"
          label="Type"
          clearable
          placeholder="Every type"
          data={doc.kinds_order
            .filter((k) => doc.kinds[k.id])
            .map((k) => ({ value: k.id, label: k.label }))}
          value={type || null}
          onChange={(v) => set({ type: v ?? undefined }, true)}
        />
        {path ? (
          <Button size="xs" variant="default" onClick={() => set({ path: undefined }, true)}>
            Only in {path}/: show the whole repository
          </Button>
        ) : null}
      </Group>
      <Text size="xs" c="dimmed" mb="xs" role="status">
        {files(hits.length)}, {size(hits.reduce((n, f) => n + f.bytes, 0))}
        {hits.length > MOST ? `; the ${MOST} largest are listed` : ''}
      </Text>
      <DataTable<SpaceFile>
        rows={hits.slice(0, MOST)}
        rowKey={(f) => f.path}
        rowLabel={(f) => f.path}
        href={(f) => onMap(doc.name, f.path)}
        minWidth={720}
        initialSort={{ key: 'bytes', desc: true }}
        columns={[
          {
            key: 'path',
            header: 'Path',
            render: (f) => <span className={classes.path}>{f.path}</span>,
            sort: (f) => f.path,
          },
          {
            key: 'kind',
            header: 'Type',
            render: (f) => (
              <Group gap={6} wrap="nowrap">
                <Swatch color={KIND_COLOR[f.kind]} />
                <span className={classes.oneLine}>{labels[f.kind]}</span>
              </Group>
            ),
            sort: (f) => labels[f.kind],
          },
          {
            key: 'bytes',
            header: 'Size',
            num: true,
            render: (f) => <span className={classes.oneLine}>{size(f.bytes)}</span>,
            sort: (f) => f.bytes,
          },
          {
            key: 'lines',
            header: 'Lines',
            num: true,
            render: (f) => f.lines?.toLocaleString('en-US') ?? '—',
            sort: (f) => f.lines,
          },
          {
            key: 'changed',
            header: 'Last change',
            num: true,
            render: (f) => (
              <span className={classes.oneLine}>
                {f.changed === null ? '—' : new Date(f.changed * 1000).toISOString().slice(0, 10)}
              </span>
            ),
            sort: (f) => f.changed,
          },
          {
            key: 'commits',
            header: 'Commits',
            num: true,
            title: 'Commits that changed it',
            render: (f) => f.commits.toLocaleString('en-US'),
            sort: (f) => f.commits,
          },
        ]}
        empty="No file matches."
      />
    </>
  );
}
