// What the two Space map pages share: the bar of file types, the legend, and the open folder's list, which is the
// drawing's keyboard and screen-reader twin.
import { lazy, Suspense, useState, type CSSProperties, type ReactNode } from 'react';
import {
  Anchor,
  Button,
  CloseButton,
  Group,
  Paper,
  Skeleton,
  Stack,
  Text,
  Tooltip,
  UnstyledButton,
} from '@mantine/core';
import { IconFile, IconFolder } from '@tabler/icons-react';
import { Link } from 'react-router';
import type {
  SpaceFinding,
  SpaceKind,
  SpaceKindInfo,
  SpaceKinds,
  SpaceMeasure,
  SpaceRepoFacts,
  SpaceRule,
} from '../api/spaceTypes';
import { External } from '../components/ui';
import { to } from '../lib/links';
import classes from './Space.module.css';
import {
  AGES,
  KIND_COLOR,
  MARKS,
  ageBand,
  ageColor,
  amount,
  files,
  findingsAt,
  joined,
  mostly,
  onGitHub,
  share,
  size,
  type Colour,
  type Folder,
  type SpaceFile,
  type Tile,
} from './spaceView';

const Treemap = lazy(() => import('./SpaceTreemap'));

const vars = (v: Record<string, string | number>) => v as CSSProperties;

/** The drawing, with its room kept while its library loads. */
export function Map(p: {
  data: Tile[];
  label: string;
  picked?: string;
  onPick: (t: Tile) => void;
}) {
  return (
    <Suspense fallback={<Skeleton className={classes.map} />}>
      <Treemap {...p} />
    </Suspense>
  );
}

export const Swatch = ({ color }: { color: string }) => (
  <span className={classes.swatch} style={vars({ '--swatch': color })} aria-hidden />
);

/** A repository or a folder by file type, as one bar. The words are in its label and in each part's tooltip. */
export function Mix({
  kinds,
  order,
  by = 'bytes',
  height = 10,
}: {
  kinds: SpaceKinds;
  order: SpaceKindInfo[];
  by?: SpaceMeasure;
  height?: number;
}) {
  const parts = order.filter((k) => (kinds[k.id]?.[by] ?? 0) > 0);
  const whole = parts.reduce((n, k) => n + kinds[k.id]![by], 0);
  const say = (k: SpaceKindInfo) =>
    `${k.label}: ${amount(kinds[k.id]![by], by)} (${share(kinds[k.id]![by], whole)})`;
  return (
    <div
      className={classes.mix}
      role="img"
      aria-label={parts.map(say).join(', ') || 'nothing'}
      style={vars({ '--mix-height': `${height}px` })}
    >
      {parts.map((k) => (
        <Tooltip key={k.id} label={say(k)}>
          <span
            className={classes.part}
            style={vars({ '--grow': kinds[k.id]![by], '--swatch': KIND_COLOR[k.id] })}
          />
        </Tooltip>
      ))}
    </div>
  );
}

/** What the colours mean. By type it is also the filter: one type at a time, pressed again to show all. */
export function Legend({
  colour,
  order,
  present,
  type,
  onType,
}: {
  colour: Colour;
  order: SpaceKindInfo[];
  present: SpaceKinds;
  type?: string;
  onType?: (k: SpaceKind | undefined) => void;
}) {
  if (colour !== 'type') {
    const steps: { key: string; label: string; color: string }[] =
      colour === 'age'
        ? AGES.map((a) => ({ key: String(a.id), label: a.label, color: ageColor(a.id) }))
        : MARKS.map((m) => ({ key: m.id, label: m.label, color: m.color }));
    return (
      <Group
        gap={4}
        wrap="wrap"
        aria-label={colour === 'age' ? 'Colours, by last change' : 'Colours, by review'}
        role="group"
      >
        {steps.map((s) => (
          <span key={s.key} className={classes.key}>
            <Swatch color={s.color} />
            {s.label}
          </span>
        ))}
      </Group>
    );
  }
  return (
    <Group
      gap={4}
      wrap="wrap"
      aria-label={onType ? 'Show one file type' : 'Colours, by file type'}
      role="group"
    >
      {order
        .filter((k) => present[k.id])
        .map((k) => {
          const body = (
            <>
              <Swatch color={KIND_COLOR[k.id]} />
              {k.label}
            </>
          );
          return (
            <Tooltip
              key={k.id}
              label={`${k.holds}: ${files(present[k.id]!.files)}, ${size(present[k.id]!.bytes)}`}
            >
              {onType ? (
                <UnstyledButton
                  className={classes.key}
                  data-on={type === k.id || undefined}
                  data-off={(type && type !== k.id) || undefined}
                  aria-pressed={type === k.id}
                  onClick={() => onType(type === k.id ? undefined : k.id)}
                >
                  {body}
                </UnstyledButton>
              ) : (
                <span className={classes.key}>{body}</span>
              )}
            </Tooltip>
          );
        })}
    </Group>
  );
}

const ROWS = 12;

/** One line of the open folder: a button that goes in, or picks the file. */
function Row({
  name,
  folder,
  value,
  whole,
  by,
  color,
  on,
  onClick,
}: {
  name: string;
  folder: boolean;
  value: number;
  whole: number;
  by: SpaceMeasure;
  color: string;
  on?: boolean;
  onClick: () => void;
}) {
  const Icon = folder ? IconFolder : IconFile;
  return (
    <UnstyledButton
      className={classes.row}
      data-on={on || undefined}
      onClick={onClick}
      title={name}
    >
      <Icon size={14} className={classes.icon} aria-hidden />
      <Text span size="sm" className={classes.rowName}>
        {name}
        {folder ? '/' : ''}
      </Text>
      <Text span size="xs" c="dimmed">
        {amount(value, by)}
      </Text>
      <span
        className={classes.rowBar}
        style={vars({ '--swatch': color, '--pct': `${whole ? (100 * value) / whole : 0}%` })}
        aria-hidden
      />
    </UnstyledButton>
  );
}

/** The open folder in words: how big, what types, what there is to review in it, and what is directly inside. */
export function FolderPanel({
  repo,
  folder,
  only,
  whole,
  order,
  by,
  findings,
  rules,
  picked,
  onOpen,
  onFile,
}: {
  repo: SpaceRepoFacts;
  folder: Folder;
  /** The one file type being shown, in words; the panel then counts only it. */
  only?: string;
  /** The repository in the same measure, for this folder's share of it. */
  whole: number;
  order: SpaceKindInfo[];
  by: SpaceMeasure;
  findings: SpaceFinding[];
  rules: Record<string, SpaceRule>;
  picked: string;
  onOpen: (path: string) => void;
  onFile: (path: string) => void;
}) {
  const [all, setAll] = useState<string | null>(null); // the folder whose whole list was asked for
  const inner = [
    ...folder.folders
      .map((d) => joined(d))
      .map((d) => ({
        key: `${d.path}/`,
        name: d.name,
        path: d.path,
        folder: true,
        value: d[by],
        color: KIND_COLOR[mostly(d.kinds, by)],
      })),
    ...folder.own.map((f) => ({
      key: f.path,
      name: f.name,
      path: f.path,
      folder: false,
      value: by === 'files' ? 1 : (f[by] ?? 0),
      color: KIND_COLOR[f.kind],
    })),
  ].sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));
  const open = all === folder.path ? inner : inner.slice(0, ROWS);
  const found = only ? [] : findingsAt(findings, folder.path); // a finding counts every type
  return (
    <Stack gap="sm">
      <div>
        <Group justify="space-between" gap="xs" wrap="nowrap">
          <Text fw={600} className={classes.path}>
            {folder.path ? `${folder.path}/` : 'The whole repository'}
            {only ? `: ${only.toLowerCase()} only` : ''}
          </Text>
          <External href={onGitHub(repo, folder.path, true)} size="xs">
            GitHub
          </External>
        </Group>
        <Text size="xs" c="dimmed">
          {size(folder.bytes)} · {files(folder.files)}
          {folder.lines ? ` · ${folder.lines.toLocaleString('en-US')} lines` : ''}
          {folder.path ? ` · ${share(folder[by], whole)} of the repository` : ''}
        </Text>
      </div>
      <Mix kinds={folder.kinds} order={order} by={by} />
      {found.length ? (
        <Stack gap={2}>
          <Text size="xs" fw={600}>
            To review here
          </Text>
          {found.map(({ finding, items }) => (
            <Anchor
              key={finding.rule}
              component={Link}
              to={to.space(repo.name, { tab: 'review', rule: finding.rule, path: folder.path })}
              size="xs"
            >
              {rules[finding.rule].title}: {items.length.toLocaleString('en-US')} ·{' '}
              {size(items.reduce((n, i) => n + i.bytes, 0))}
            </Anchor>
          ))}
        </Stack>
      ) : null}
      <div role="group" aria-label={`Inside ${folder.path || 'the repository'}`}>
        {open.map((r) => (
          <Row
            key={r.key}
            name={r.name}
            folder={r.folder}
            value={r.value}
            whole={folder[by]}
            by={by}
            color={r.color}
            on={r.path === picked}
            onClick={() => (r.folder ? onOpen(r.path) : onFile(r.path))}
          />
        ))}
        {inner.length > open.length ? (
          <Button size="compact-xs" variant="subtle" onClick={() => setAll(folder.path)}>
            Show all {inner.length.toLocaleString('en-US')}
          </Button>
        ) : null}
      </div>
    </Stack>
  );
}

const day = (epoch: number | null): string =>
  epoch === null ? 'unknown (a shallow clone)' : new Date(epoch * 1000).toISOString().slice(0, 10);

/** The file picked on the map: what it is, when it last changed, and why it is listed for review if it is. */
export function FileCard({
  repo,
  file,
  order,
  findings,
  rules,
  now,
  onClose,
}: {
  repo: SpaceRepoFacts;
  file: SpaceFile;
  order: SpaceKindInfo[];
  findings: SpaceFinding[];
  rules: Record<string, SpaceRule>;
  now: number;
  onClose: () => void;
}) {
  const band = ageBand(file.changed, now);
  const fact = (label: string, value: ReactNode) => (
    <Text size="xs">
      <Text span size="xs" c="dimmed">
        {label}{' '}
      </Text>
      {value}
    </Text>
  );
  return (
    <Paper p="sm" data-space-file>
      <Group justify="space-between" align="flex-start" wrap="nowrap" gap="xs">
        <Text className={classes.path} fw={600}>
          {file.path}
        </Text>
        <CloseButton size="sm" aria-label="Close this file" onClick={onClose} />
      </Group>
      <Stack gap={2} mt={6}>
        {fact('Type', order.find((k) => k.id === file.kind)?.label ?? file.kind)}
        {fact(
          'Size',
          `${size(file.bytes)}${file.lines ? `, ${file.lines.toLocaleString('en-US')} lines` : ''}`
        )}
        {fact(
          'Last change',
          `${day(file.changed)}${band === null ? '' : `, ${AGES[band].label} ago`}`
        )}
        {file.commits ? fact('Commits', file.commits.toLocaleString('en-US')) : null}
        {findingsAt(findings, file.path).map(({ finding }) => (
          <Anchor
            key={finding.rule}
            component={Link}
            to={to.space(repo.name, { tab: 'review', rule: finding.rule })}
            size="xs"
          >
            {rules[finding.rule].title}
          </Anchor>
        ))}
        <External href={onGitHub(repo, file.path)} size="xs">
          Open on GitHub
        </External>
      </Stack>
    </Paper>
  );
}
