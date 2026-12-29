// The Space map of the fleet (GET /api/space, tools/fleetcore/space.py, docs/SPACE-MAP.md): how much every repository
// commits and of what, where a clean-up would free the most (constitution § 41), and the files several repositories
// each keep. A repository opens on its own map (SpaceRepo.tsx). Read from the console's checkouts and never
// published: the file names of private repositories are in it.
import { useMemo, useState } from 'react';
import { Anchor, Badge, Group, SegmentedControl, Text } from '@mantine/core';
import { Link, useNavigate } from 'react-router';
import { hasConsole } from '../api/backend';
import { useSpaceFleet } from '../api/hooks';
import type { SpaceFleetDoc, SpaceFleetRow, SpaceMeasure } from '../api/spaceTypes';
import { AskAgent } from '../components/AskAgent';
import { DataTable } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import { Load, LocalOnly, Mono, PageHeader, Section, StatTile } from '../components/ui';
import { to } from '../lib/links';
import classes from './Space.module.css';
import { Legend, Map, Mix } from './SpaceParts';
import { MEASURES, files, fleetTiles, share, size, whereToStart, type Start } from './spaceView';

export function Space() {
  return (
    <>
      <PageHeader
        title="Space map"
        description="What every repository commits, by size, type and folder, and what is worth cleaning up. Read from git at each checkout's HEAD, so build output and other ignored files on this machine are not counted."
        actions={
          <AskAgent question="Use fleet_space. Which three clean-ups across the fleet would free the most space, and what would each one need checked first?" />
        }
      />
      {hasConsole() ? (
        <Body />
      ) : (
        <LocalOnly what="The space map reads the checkouts on the operator's machine" />
      )}
    </>
  );
}

function Body() {
  const q = useSpaceFleet();
  return <Load q={q}>{(doc) => <Fleet doc={doc} />}</Load>;
}

function Fleet({ doc }: { doc: SpaceFleetDoc }) {
  const navigate = useNavigate();
  const [by, setBy] = useState<SpaceMeasure>('bytes');
  const [shared, setShared] = useState<'repos' | 'files'>('repos');
  const data = useMemo(() => fleetTiles(doc, by), [doc, by]);
  const t = doc.totals;
  const heaviest = [...doc.repos].sort((a, b) => b.history_bytes - a.history_bytes)[0];
  return (
    <>
      <SimpleGrid cols={{ base: 2, lg: 4 }}>
        <StatTile
          label="Committed"
          value={size(t.bytes)}
          sub={`${files(t.files)} in ${t.repos} repositories`}
        />
        <StatTile
          label="To review"
          value={size(t.review.bytes)}
          sub={`${files(t.review.files)}, ${share(t.review.bytes, t.bytes)} of what is committed`}
        />
        <StatTile
          label="Git history"
          value={size(t.history_bytes)}
          sub={
            heaviest
              ? `every version ever committed; ${heaviest.name} has the most, ${size(heaviest.history_bytes)}`
              : undefined
          }
        />
        <StatTile
          label="Same file in several repositories"
          value={size(doc.shared.extra)}
          sub={`${files(doc.shared.files)}, beyond the first copy of each`}
        />
      </SimpleGrid>

      <Section
        title="What the fleet holds"
        description="Each box is a repository, split by file type. Open one to see its folders and files."
        actions={
          <SegmentedControl
            size="xs"
            value={by}
            onChange={(v) => setBy(v as SpaceMeasure)}
            data={MEASURES}
            aria-label="Size the boxes by"
          />
        }
      >
        <Group mb="xs">
          <Legend colour="type" order={doc.kinds} present={t.kinds} />
        </Group>
        <Map
          data={data}
          label={`Repositories by ${by === 'bytes' ? 'size' : by}, split by file type. The table “Every repository” below has the same numbers.`}
          onPick={(tile) => {
            const [repo, type] = tile.path.split('?');
            navigate(to.space(repo, { type }));
          }}
        />
      </Section>

      <Section
        title="Where to start"
        description="The largest groups of files to review, across every repository. A file is counted once, under the most certain finding about it. Each is a question: open a file before removing it."
      >
        <DataTable<Start>
          rows={whereToStart(doc)}
          rowKey={(r) => r.key}
          rowLabel={(r) => `${r.title}, ${r.repo}`}
          href={(r) => to.space(r.repo, { tab: 'review', rule: r.rule })}
          minWidth={340}
          columns={[
            {
              key: 'repo',
              header: 'Repository',
              render: (r) => <Mono>{r.repo}</Mono>,
              sort: (r) => r.repo,
            },
            { key: 'title', header: 'Finding', render: (r) => r.title, sort: (r) => r.title },
            {
              key: 'files',
              header: 'Files',
              num: true,
              render: (r) => r.files.toLocaleString('en-US'),
              sort: (r) => r.files,
            },
            {
              key: 'bytes',
              header: 'Size',
              num: true,
              render: (r) => <Size n={r.bytes} />,
              sort: (r) => r.bytes,
            },
          ]}
          empty="Nothing to review in any repository."
        />
      </Section>

      <Section title="Every repository">
        <DataTable<SpaceFleetRow>
          rows={doc.repos}
          rowKey={(r) => r.name}
          rowLabel={(r) => r.name}
          href={(r) => to.space(r.name)}
          keys
          minWidth={820}
          initialSort={{ key: 'bytes', desc: true }}
          columns={[
            {
              key: 'name',
              header: 'Repository',
              render: (r) => (
                <Group gap={6} wrap="nowrap">
                  <Mono>{r.name}</Mono>
                  {r.exempt ? (
                    <Badge size="xs" variant="default" miw="max-content">
                      {r.exempt}
                    </Badge>
                  ) : null}
                </Group>
              ),
              sort: (r) => r.name,
            },
            {
              key: 'bytes',
              header: 'Size',
              num: true,
              render: (r) => <Size n={r.bytes} />,
              sort: (r) => r.bytes,
            },
            {
              key: 'mix',
              header: 'By type',
              width: 170,
              render: (r) => <Mix kinds={r.kinds} order={doc.kinds} />,
            },
            {
              key: 'files',
              header: 'Files',
              num: true,
              render: (r) => r.files.toLocaleString('en-US'),
              sort: (r) => r.files,
            },
            {
              key: 'lines',
              header: 'Lines',
              num: true,
              render: (r) => r.lines.toLocaleString('en-US'),
              sort: (r) => r.lines,
            },
            {
              key: 'history',
              header: 'Git history',
              num: true,
              title: 'Every version ever committed, as git stores it here',
              render: (r) => <Size n={r.history_bytes} />,
              sort: (r) => r.history_bytes,
            },
            {
              key: 'review',
              header: 'To review',
              num: true,
              title: 'Files a finding says could be smaller or gone, each counted once',
              render: (r) =>
                r.review.files ? (
                  <span className={classes.oneLine}>
                    {size(r.review.bytes)} · {share(r.review.bytes, r.bytes)}
                  </span>
                ) : (
                  '—'
                ),
              sort: (r) => r.review.bytes,
            },
            {
              key: 'organize',
              header: 'To organize',
              num: true,
              title: 'Crowded folders, long source files and deep paths',
              render: (r) => organize(doc, r) || '—',
              sort: (r) => organize(doc, r),
            },
          ]}
        />
        {doc.absent.length ? (
          <Text size="xs" c="dimmed" mt="xs">
            Not counted: {doc.absent.map((a) => `${a.name} (${a.reason})`).join(', ')}.
          </Text>
        ) : null}
      </Section>

      <Section
        title="The same file in several repositories"
        description="Byte for byte the same content, committed in each. Some of these are kits the hub hands out on purpose; the rest could live in one place."
        actions={
          <SegmentedControl
            size="xs"
            value={shared}
            onChange={(v) => setShared(v as 'repos' | 'files')}
            data={[
              { value: 'repos', label: 'By repositories' },
              { value: 'files', label: 'By file' },
            ]}
            aria-label="List shared files by"
          />
        }
      >
        {shared === 'repos' ? (
          <DataTable
            rows={doc.shared.groups.slice(0, 15)}
            rowKey={(g) => g.repos.join(' ')}
            minWidth={520}
            columns={[
              {
                key: 'repos',
                header: 'Repositories',
                render: (g) => <RepoNames names={g.repos} />,
                sort: (g) => g.repos.join(' '),
              },
              {
                key: 'files',
                header: 'Files',
                num: true,
                render: (g) => g.files.toLocaleString('en-US'),
                sort: (g) => g.files,
              },
              {
                key: 'extra',
                header: 'Beyond one copy',
                num: true,
                render: (g) => <Size n={g.extra} />,
                sort: (g) => g.extra,
              },
              {
                key: 'example',
                header: 'For example',
                render: (g) => <Mono dim>{g.example}</Mono>,
              },
            ]}
            empty="No file is in more than one repository."
          />
        ) : (
          <DataTable
            rows={doc.shared.items}
            rowKey={(i) => `${i.where[0].repo}/${i.where[0].path}`}
            minWidth={620}
            maxHeight={480}
            columns={[
              {
                key: 'path',
                header: 'File',
                render: (i) => <Mono>{i.where[0].path}</Mono>,
                sort: (i) => i.where[0].path,
              },
              {
                key: 'where',
                header: 'In',
                render: (i) => <RepoNames names={i.where.map((w) => w.repo)} />,
              },
              {
                key: 'bytes',
                header: 'Size',
                num: true,
                render: (i) => <Size n={i.bytes} />,
                sort: (i) => i.bytes,
              },
              {
                key: 'extra',
                header: 'Beyond one copy',
                num: true,
                render: (i) => <Size n={i.extra} />,
                sort: (i) => i.extra,
              },
            ]}
            empty="No file is in more than one repository."
          />
        )}
      </Section>
    </>
  );
}

const organize = (doc: SpaceFleetDoc, r: SpaceFleetRow): number =>
  Object.entries(r.findings).reduce(
    (n, [rule, f]) => n + (doc.rules[rule]?.family === 'organize' ? f.count : 0),
    0
  );

const Size = ({ n }: { n: number }) => <span className={classes.oneLine}>{size(n)}</span>;

const FEW = 4;
function RepoNames({ names }: { names: string[] }) {
  return (
    <Text size="sm">
      {names.slice(0, FEW).map((n, i) => (
        <span key={n}>
          {i ? ', ' : ''}
          <Anchor component={Link} to={to.space(n)} size="sm">
            {n}
          </Anchor>
        </span>
      ))}
      {names.length > FEW ? (
        <Text
          span
          size="sm"
          c="dimmed"
          title={names.slice(FEW).join(', ')}
        >{` and ${names.length - FEW} more`}</Text>
      ) : null}
    </Text>
  );
}
