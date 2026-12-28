// The demo: the fleet's hub shown end to end from one recording made in a sandbox (constitution § 39,
// docs/DEMO.md). One walk with stops, each a terminal to replay or read, or the screens of a browser;
// then what the hub is built on, and every feature with what showed it. The model is demoView.ts.
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import {
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Group,
  NavLink,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
  UnstyledButton,
} from '@mantine/core';
import { useElementSize } from '@mantine/hooks';
import {
  IconArrowLeft,
  IconArrowRight,
  IconPlayerPlay,
  IconPlayerStop,
  IconSearch,
} from '@tabler/icons-react';
import { asset } from '../api/backend';
import { useData } from '../api/hooks';
import { DataTable } from '../components/DataTable';
import { SimpleGrid, SplitPage } from '../components/Layout';
import { External, Load, PageHeader, Section, StatTile, Status } from '../components/ui';
import { duration, when } from '../lib/format';
import { gh, to } from '../lib/links';
import u from '../styles/utils.module.css';
import {
  chaptersOf,
  stopFor,
  type Chapter,
  type DemoDoc,
  type DemoFeature,
  type DemoFoundation,
  type Screen,
  type Stop,
  type Walk,
} from './demoView';
import classes from './Demo.module.css';

const DemoTerminal = lazy(() => import('./DemoTerminal'));

/** Below this the 110 columns of a recording are too small to read, so the page opens on the text. */
const TERMINAL_MIN = 700;
const PHONE_MAX = 480;
const HOLD_MS = 4500;
const LEVEL = {
  seen: 'Seen in the browser',
  run: 'Run in the terminal',
  tested: 'Its tests ran',
} as const;
const DEVICE: Record<string, string> = { desktop: 'Desktop', tablet: 'Tablet', mobile: 'Phone' };

function AsText({ screens }: { screens: Screen[] }) {
  return (
    <pre className={classes.text}>
      {screens.map((s, i) => (
        <span key={i}>
          <span className={classes.cmd}>$ {s.cmd}</span>
          {`\n${s.text}\n${s.cut ? `… ${s.cut} more lines\n` : ''}${i < screens.length - 1 ? '\n' : ''}`}
        </span>
      ))}
    </pre>
  );
}

function Pictures({ walk, media, narrow }: { walk: Walk; media: string; narrow: boolean }) {
  // A phone opens on the phone's pictures, which it can show at their own size.
  const [choice, setViewport] = useState<string | null>(null);
  const viewport = choice ?? (narrow ? 'mobile' : 'desktop');
  const [at, setAt] = useState(0);
  const view = walk.views.find((v) => v.viewport === viewport) ?? walk.views[0];
  const shot = view?.shots[Math.min(at, view.shots.length - 1)];
  const src = (file: string) => asset(`doc-assets/${media}/${file}`);
  return (
    <Stack gap="xs">
      <Group justify="space-between" gap="xs">
        <Text size="sm" c="dimmed">
          {walk.ok ? `${walk.steps} steps walked, all passed` : `${walk.steps} steps walked`}
        </Text>
        {walk.views.length > 1 ? (
          <SegmentedControl
            size="xs"
            value={view.viewport}
            onChange={setViewport}
            aria-label="Screen size"
            data={walk.views.map((v) => ({
              value: v.viewport,
              label: DEVICE[v.viewport] ?? v.viewport,
            }))}
          />
        ) : null}
      </Group>
      {walk.problems.map((p) => (
        <Alert key={p} color="red" title="This walk failed">
          {p}
        </Alert>
      ))}
      {shot ? (
        <div className={classes.stage}>
          <a href={src(shot.file)} target="_blank" rel="noopener">
            <img
              src={src(shot.file)}
              width={shot.width}
              height={shot.height}
              className={shot.viewport === 'desktop' ? classes.picture : classes.device}
              alt={`${walk.title}: ${shot.name.replace(/-/g, ' ')}, ${DEVICE[shot.viewport] ?? shot.viewport} size`}
            />
          </a>
        </div>
      ) : (
        <Text size="sm" c="dimmed">
          This walk left no picture.
        </Text>
      )}
      {view && view.shots.length > 1 ? (
        <Group gap="xs">
          {view.shots.map((s, i) => (
            <UnstyledButton
              key={s.file}
              onClick={() => setAt(i)}
              aria-label={s.name.replace(/-/g, ' ')}
              aria-pressed={s === shot}
            >
              <img
                src={src(s.file)}
                alt=""
                className={classes.thumb}
                data-active={s === shot || undefined}
                loading="lazy"
              />
            </UnstyledButton>
          ))}
        </Group>
      ) : null}
    </Stack>
  );
}

function Stage({
  stop,
  media,
  playing,
  setPlaying,
  onDone,
}: {
  stop: Stop;
  media: string;
  playing: boolean;
  setPlaying: (on: boolean) => void;
  onDone: () => void;
}) {
  const { ref, width } = useElementSize();
  const [choice, setChoice] = useState<'terminal' | 'text' | null>(null);
  const as = choice ?? (width >= TERMINAL_MIN ? 'terminal' : 'text');
  const bad = stop.screens.filter((s) => !s.ok);
  // On tour a page too narrow for the terminal shows the text instead, for as long as a picture.
  useEffect(() => {
    if (!playing || as !== 'text') return undefined;
    const timer = window.setTimeout(onDone, HOLD_MS);
    return () => window.clearTimeout(timer);
  }, [playing, as, onDone]);
  return (
    <Stack gap="md" ref={ref}>
      {!stop.recorded ? (
        <Alert color="yellow">This scene is not in the recording yet.</Alert>
      ) : null}
      {bad.map((s) => (
        <Alert key={s.cmd} color="red" title="This command failed">
          {s.cmd}: {s.error}
        </Alert>
      ))}
      {stop.screens.length && width ? (
        <Stack gap="xs">
          <Group justify="space-between" gap="xs">
            <Button
              size="xs"
              variant="light"
              leftSection={playing ? <IconPlayerStop size={14} /> : <IconPlayerPlay size={14} />}
              onClick={() => {
                setChoice('terminal');
                setPlaying(!playing);
              }}
            >
              {playing ? 'Stop' : 'Play'}
            </Button>
            <SegmentedControl
              size="xs"
              value={as}
              onChange={(v) => {
                setPlaying(false);
                setChoice(v as 'terminal' | 'text');
              }}
              aria-label="Show the recording as"
              data={[
                { value: 'terminal', label: 'Terminal' },
                { value: 'text', label: 'Text' },
              ]}
            />
          </Group>
          <div className={classes.stage}>
            {as === 'terminal' ? (
              <Suspense fallback={<AsText screens={stop.screens} />}>
                <DemoTerminal
                  screens={stop.screens}
                  width={width}
                  playing={playing}
                  onDone={onDone}
                />
              </Suspense>
            ) : (
              <AsText screens={stop.screens} />
            )}
          </div>
        </Stack>
      ) : null}
      {width
        ? stop.walks.map((w) => (
            <Pictures key={w.id} walk={w} media={media} narrow={width < PHONE_MAX} />
          ))
        : null}
    </Stack>
  );
}

function Player({ d, chapters, current }: { d: DemoDoc; chapters: Chapter[]; current: Stop }) {
  const navigate = useNavigate();
  const stops = useMemo(() => chapters.flatMap((c) => c.stops), [chapters]);
  const at = stops.indexOf(current);
  const chapter = chapters.find((c) => c.stops.includes(current))!;
  const [playing, setPlaying] = useState(false);
  const [touring, setTouring] = useState(false);
  const [finished, setFinished] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const go = useCallback(
    (s: Stop | undefined) => {
      if (s) navigate(to.demo(s.id), { preventScrollReset: true });
    },
    [navigate]
  );
  const next = stops[at + 1];

  const step = useCallback(() => {
    if (next) go(next);
    else setTouring(false);
  }, [go, next]);

  // On tour each stop plays by itself: a terminal until it is done, a picture for as long as it takes to read.
  useEffect(() => {
    setFinished(false);
    setPlaying(touring && current.screens.length > 0);
  }, [current, touring]);
  useEffect(() => {
    const still = current.screens.length === 0;
    if (!touring || !(still || finished)) return undefined;
    const timer = window.setTimeout(step, still ? HOLD_MS : 1800);
    return () => window.clearTimeout(timer);
  }, [current, touring, finished, step]);
  const done = useCallback(() => {
    setFinished(true);
    if (!touring) setPlaying(false);
  }, [touring]);

  // The list follows the walk inside its own box; the page itself never moves.
  useEffect(() => {
    const box = list.current;
    const row = box?.querySelector<HTMLElement>('[data-active]');
    if (!box || !row) return;
    const [b, r] = [box.getBoundingClientRect(), row.getBoundingClientRect()];
    if (r.top < b.top || r.bottom > b.bottom) box.scrollTop += r.top - b.top - box.clientHeight / 3;
  }, [current]);

  const names = new Map(d.foundations.map((f) => [f.id, f.title]));
  const titles = new Map(d.features.map((f) => [f.id, f.title]));
  return (
    <SplitPage
      picker={
        <Select
          label="Stop"
          searchable
          value={current.id}
          allowDeselect={false}
          onChange={(id) => go(stops.find((s) => s.id === id))}
          data={chapters.map((c) => ({
            group: c.title,
            items: c.stops.map((s) => ({ value: s.id, label: s.title })),
          }))}
        />
      }
      rail={
        <Paper
          ref={list}
          p={6}
          className={classes.stops}
          component="nav"
          aria-label="The demo's stops"
        >
          {chapters.map((c) => (
            <Box key={c.id} mb="xs">
              <Text size="xs" fw={600} c="dimmed" px={10} py={4}>
                {c.title}
              </Text>
              {c.stops.map((s) => (
                <NavLink
                  key={s.id}
                  component={Link}
                  to={to.demo(s.id)}
                  preventScrollReset
                  active={s === current}
                  label={s.title}
                  py={5}
                  rightSection={
                    s.ok ? null : (
                      <Status tone={s.recorded ? 'crit' : 'warn'}>
                        {s.recorded ? 'failed' : 'new'}
                      </Status>
                    )
                  }
                />
              ))}
            </Box>
          ))}
        </Paper>
      }
    >
      <Stack gap="sm">
        <Group justify="space-between" align="center" gap="xs">
          <Text size="xs" c="dimmed">
            {chapter.title} · {at + 1} of {stops.length}
          </Text>
          <Group gap="xs">
            <Button
              size="xs"
              variant="default"
              leftSection={<IconArrowLeft size={14} />}
              disabled={!at}
              onClick={() => go(stops[at - 1])}
            >
              Back
            </Button>
            <Button
              size="xs"
              variant="default"
              rightSection={<IconArrowRight size={14} />}
              disabled={!next}
              onClick={() => go(next)}
            >
              Next
            </Button>
            <Button
              size="xs"
              leftSection={touring ? <IconPlayerStop size={14} /> : <IconPlayerPlay size={14} />}
              onClick={() => setTouring(!touring)}
            >
              {touring ? 'Stop the tour' : 'Play the tour'}
            </Button>
          </Group>
        </Group>
        <div className={classes.say} aria-live="polite">
          <Title order={2} fz="lg">
            {current.title}
          </Title>
          <Text size="sm" maw={760}>
            {current.say}
          </Text>
        </div>
        <Stage
          key={current.id}
          stop={current}
          media={d.media}
          playing={playing}
          setPlaying={(on) => {
            setTouring(false);
            setPlaying(on);
          }}
          onDone={done}
        />
        <Group gap={6}>
          <Text size="xs" c="dimmed">
            Shows
          </Text>
          {current.foundations.map((f) => (
            <Badge key={f} variant="light" tt="none">
              {names.get(f) ?? f}
            </Badge>
          ))}
          {current.features.map((f) => (
            <Badge key={f} variant="default" tt="none" title={titles.get(f)}>
              {f}
            </Badge>
          ))}
        </Group>
      </Stack>
    </SplitPage>
  );
}

function Foundation({
  f,
  names,
  stops,
}: {
  f: DemoFoundation;
  names: Map<string, string>;
  stops: Map<string, Stop>;
}) {
  return (
    <Card padding="md">
      <Text fw={600} size="sm">
        {f.docs ? (
          <Anchor component={Link} to={to.doc(f.docs.replace(/\.md$/, ''))} inherit>
            {f.title}
          </Anchor>
        ) : (
          f.title
        )}
      </Text>
      <Text size="sm" mt={4}>
        {f.summary}
      </Text>
      <Text size="xs" c="dimmed" mt="xs">
        {f.needs.length
          ? `Built on ${f.needs.map((n) => names.get(n)?.toLowerCase()).join(', ')}`
          : 'Built on nothing else'}
      </Text>
      <Text size="xs" c="dimmed" ff="monospace" className={u.anywhere}>
        {f.paths.join('  ')}
      </Text>
      <Text size="xs" mt="xs">
        Watch:{' '}
        {f.scenes.map((id, i) => (
          <span key={id}>
            {i ? ', ' : ''}
            <Anchor component={Link} to={to.demo(id)} size="xs">
              {stops.get(id)?.title ?? id}
            </Anchor>
          </span>
        ))}
      </Text>
    </Card>
  );
}

function EveryFeature({ d, chapters }: { d: DemoDoc; chapters: Chapter[] }) {
  const [q, setQ] = useState('');
  const [level, setLevel] = useState('all');
  const titles = useMemo(
    () => new Map(chapters.flatMap((c) => c.stops.map((s) => [s.id, s.title] as const))),
    [chapters]
  );
  const needle = q.trim().toLowerCase();
  const rows = d.features.filter(
    (f) =>
      (level === 'all' || f.level === level) &&
      (!needle || `${f.id} ${f.title}`.toLowerCase().includes(needle))
  );
  const watch = (f: DemoFeature) => [
    ...new Set([
      ...f.scenes,
      ...f.proofs.map((p) => stopFor(chapters, p)).filter((x): x is string => Boolean(x)),
    ]),
  ];
  const tests = (f: DemoFeature) => f.proofs.filter((p) => p.startsWith('test:')).length;
  return (
    <Section
      title="Every feature"
      description="Every feature the hub's index calls implemented, and how the recording showed it."
    >
      <Group gap="sm" mb="sm">
        <TextInput
          size="xs"
          value={q}
          onChange={(e) => setQ(e.currentTarget.value)}
          placeholder="Find a feature"
          aria-label="Find a feature"
          leftSection={<IconSearch size={14} />}
        />
        <SegmentedControl
          size="xs"
          value={level}
          onChange={setLevel}
          aria-label="How it was shown"
          data={[
            { value: 'all', label: `All ${d.totals.features.total}` },
            { value: 'seen', label: `Seen ${d.totals.features.seen}` },
            { value: 'run', label: `Run ${d.totals.features.run}` },
            { value: 'tested', label: `Tested ${d.totals.features.tested}` },
          ]}
        />
      </Group>
      <DataTable
        rows={rows}
        rowKey={(f) => f.id}
        rowLabel={(f) => f.title}
        tone={(f) => !f.ok && 'crit'}
        empty="No feature matches."
        maxHeight={560}
        minWidth={640}
        columns={[
          {
            key: 'id',
            header: 'Id',
            sort: (f) => f.id,
            render: (f) => (
              <Text size="xs" ff="monospace" className={u.nowrap}>
                {f.id}
              </Text>
            ),
          },
          {
            key: 'title',
            header: 'Feature',
            sort: (f) => f.title,
            render: (f) => <Text size="sm">{f.title}</Text>,
          },
          {
            key: 'level',
            header: 'How',
            width: 190,
            sort: (f) => f.level,
            render: (f) => (
              <Status tone={f.ok ? 'good' : 'crit'}>{f.ok ? LEVEL[f.level] : 'Failed'}</Status>
            ),
          },
          {
            key: 'watch',
            header: 'Shown by',
            render: (f) => (
              <Text size="xs">
                {watch(f).map((id, i) => (
                  <span key={id}>
                    {i ? ', ' : ''}
                    <Anchor component={Link} to={to.demo(id)} size="xs">
                      {titles.get(id)}
                    </Anchor>
                  </span>
                ))}
                {watch(f).length && tests(f) ? ', ' : ''}
                {tests(f) ? `${tests(f)} test file${tests(f) === 1 ? '' : 's'}` : ''}
              </Text>
            ),
          },
        ]}
      />
    </Section>
  );
}

function Fleet() {
  const index = useData<{
    repos?: {
      name: string;
      repo_url: string;
      branch: string;
      demo?: { tour: string; recorded: string; totals: DemoDoc['totals'] };
    }[];
    totals?: { repos_scanned: number };
  }>('features_index');
  const others = (index.data?.repos ?? []).filter((r) => r.demo && r.name !== 'bamr87');
  return (
    <Section
      title="The rest of the fleet"
      description="Every repository keeps a demo of its own, made the same way."
    >
      {others.length ? (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="sm">
          {others.map((r) => (
            <Card key={r.name} padding="md">
              <External href={`${r.repo_url}/blob/${r.branch}/${r.demo!.tour}`}>{r.name}</External>
              <Text size="sm">
                {r.demo!.totals.scenes.total} scenes, {r.demo!.totals.features.total} features
              </Text>
              <Text size="xs" c="dimmed">
                Recorded {r.demo!.recorded}
              </Text>
            </Card>
          ))}
        </SimpleGrid>
      ) : (
        <Text size="sm" c="dimmed">
          No other repository has recorded its demo yet. Each one joins this list when it does.
        </Text>
      )}
    </Section>
  );
}

export function Demo() {
  const { stop = '' } = useParams();
  const data = useData<DemoDoc>('demo');
  const chapters = useMemo(() => (data.data?.chapters ? chaptersOf(data.data) : []), [data.data]);
  const stops = useMemo(
    () => new Map(chapters.flatMap((c) => c.stops.map((s) => [s.id, s] as const))),
    [chapters]
  );
  const current = stops.get(stop) ?? chapters[0]?.stops[0];
  return (
    <Load q={data} rows={6}>
      {(d) => {
        if (!d?.chapters || !current)
          return <PageHeader title="Demo" description="Nothing has been recorded yet." />;
        const t = d.totals;
        const all = (c: { total: number; ok: number }) =>
          c.ok === c.total ? 'all passed' : `${c.total - c.ok} failed`;
        const tone = (c: { total: number; ok: number }) =>
          c.ok === c.total ? undefined : ('crit' as const);
        const names = new Map(d.foundations.map((f) => [f.id, f.title]));
        return (
          <>
            <PageHeader
              title="Demo"
              description={d.summary}
              actions={
                <External href={gh.hubFile('docs/DEMO.md')} size="sm">
                  How it is made
                </External>
              }
            />
            <SimpleGrid cols={{ base: 2, md: 4 }} spacing="sm" mb="lg">
              <StatTile
                label="Features shown"
                value={t.features.total}
                tone={tone(t.features)}
                sub={`${t.features.seen} seen, ${t.features.run} run, ${t.features.tested} tested`}
              />
              <StatTile
                label="Commands run"
                value={t.commands.total}
                tone={tone(t.commands)}
                sub={all(t.commands)}
              />
              <StatTile
                label="Screens walked"
                value={t.scenarios.total}
                tone={tone(t.scenarios)}
                sub={all(t.scenarios)}
              />
              <StatTile
                label="Test files run"
                value={t.tests.total}
                tone={tone(t.tests)}
                sub={all(t.tests)}
              />
            </SimpleGrid>
            <Player d={d} chapters={chapters} current={current} />
            <Section
              title="What it is built on"
              description="The parts of the hub, each after the parts it needs, with the scenes that show it."
            >
              <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="sm">
                {d.foundations.map((f) => (
                  <Foundation key={f.id} f={f} names={names} stops={stops} />
                ))}
              </SimpleGrid>
            </Section>
            <EveryFeature d={d} chapters={chapters} />
            <Fleet />
            <Text size="xs" c="dimmed" mt="xl" maw={860}>
              Recorded {when(d.recorded.at)} at{' '}
              <Anchor
                href={`https://github.com/${d.repo}/commit/${d.recorded.commit}`}
                target="_blank"
                rel="noopener"
                size="xs"
                ff="monospace"
              >
                {d.recorded.commit.slice(0, 7)}
              </Anchor>{' '}
              in {duration(d.recorded.seconds * 1000)}, in a throwaway container with no network and
              no credential. The hub&apos;s documents quote this same recording;{' '}
              <Anchor component={Link} to={to.doc(d.tour.replace(/\.md$/, ''))} size="xs">
                read it as one document
              </Anchor>
              .
            </Text>
          </>
        );
      }}
    </Load>
  );
}
