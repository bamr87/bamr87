// The small pieces every page is built from, each a Mantine primitive with the
// console's semantics on top. Status is always icon + label (never colour
// alone); every repo name, operation and source links somewhere.
import type { ReactNode } from 'react';
import { Link } from 'react-router';
import {
  Alert, Anchor, Badge, Box, Breadcrumbs, Button, ColorSwatch, Group, Loader, Paper, Progress, Skeleton, Stack, Text, Title, Tooltip,
  VisuallyHidden,
} from '@mantine/core';
import { IconAlertTriangle, IconExternalLink, IconInfoCircle } from '@tabler/icons-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Level } from '../api/types';
import { to } from '../lib/links';
import { repoName } from '../lib/format';
import { toneColor, type Tone } from '../theme';
import { usePageTitle } from './pageTitle';
import u from '../styles/utils.module.css';
import layout from './Layout.module.css';

export type { Tone } from '../theme';
const GLYPH: Record<Tone, string> = { good: '✓', warn: '⚠', crit: '✖', info: '●' };
const LEVEL_COLOR: Record<Level, string> = { red: 'var(--critical)', amber: 'var(--warning)', green: 'var(--good)' };

/** A status pill: glyph + label, coloured by tone through the fleetcore roles. */
export function Status({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  const pill = (
    <Badge variant={tone === 'info' ? 'default' : 'light'} color={toneColor[tone]} size="sm" leftSection={<span aria-hidden>{GLYPH[tone]}</span>}>
      {children}
    </Badge>
  );
  return title ? <Tooltip label={title}>{pill}</Tooltip> : pill;
}

/** A run/workflow conclusion as a status pill. */
export function Conclusion({ value }: { value?: string | null }) {
  if (value === 'success') return <Status tone="good">success</Status>;
  if (value === 'failure' || value === 'timed_out' || value === 'startup_failure') return <Status tone="crit">{value}</Status>;
  if (value === 'cancelled') return <Status tone="warn">cancelled</Status>;
  return <Text span c="dimmed" size="sm">{value || '—'}</Text>;
}

/** A health level as a dot (with the level name for screen readers) and an optional label. */
export function LevelDot({ level, label }: { level?: Level | null; label?: ReactNode }) {
  if (!level) return <Text span c="dimmed">·</Text>;
  return (
    <Group component="span" gap={6} wrap="nowrap" display="inline-flex" title={level}>
      <ColorSwatch component="span" color={LEVEL_COLOR[level]} size={10} withShadow={false} />
      <VisuallyHidden>{level}</VisuallyHidden>
      {label !== undefined ? <Text span size="sm">{label}</Text> : null}
    </Group>
  );
}

// Not exported: a module that exports only components is hot-swapped on edit (tools/console/ux/hmr.mjs).
const severityTone = (ratio: number): Tone => (ratio >= 1 ? 'crit' : ratio >= 0.7 ? 'warn' : 'info');

/** A value against its cap. */
export function Meter({ value, cap, tone }: { value: number; cap: number; tone?: Tone }) {
  const ratio = cap ? value / cap : 0;
  const t = tone ?? severityTone(ratio);
  return (
    <Progress
      value={Math.min(100, Math.max(0, 100 * ratio))}
      color={t === 'info' ? 'var(--accent)' : toneColor[t]}
      aria-valuenow={value}
      aria-valuemax={cap}
      aria-label={`${value} of ${cap}`}
    />
  );
}

export function StatTile({
  label, value, sub, meter, href, tone,
}: { label: ReactNode; value: ReactNode; sub?: ReactNode; meter?: ReactNode; href?: string; tone?: Tone }) {
  const body = (
    // label, value and sub are any node a page passes (a badge, a group): a div, never a <p>, may hold them.
    <Stack gap={4}>
      <Text component="div" size="sm" c="dimmed">{label}</Text>
      <Group gap={8} align="baseline">
        <Text component="div" fz={26} fw={600} lh={1.1} className={u.anywhere} c={tone === 'crit' ? 'var(--critical)' : undefined}>{value}</Text>
      </Group>
      {meter}
      {sub ? <Text component="div" size="xs" c="dimmed">{sub}</Text> : null}
    </Stack>
  );
  return href ? (
    <Paper p="md" component={Link} to={href} className={u.tileLink}>
      {body}
    </Paper>
  ) : (
    <Paper p="md">{body}</Paper>
  );
}

export interface Crumb {
  label: ReactNode;
  to?: string;
}

export function PageHeader({
  title, description, crumbs, actions, badges,
}: { title: ReactNode; description?: ReactNode; crumbs?: Crumb[]; actions?: ReactNode; badges?: ReactNode }) {
  usePageTitle(typeof title === 'string' ? title : undefined);
  return (
    <Stack gap={6} mb="lg" className={layout.header} data-page-header>
      {crumbs?.length ? (
        <Breadcrumbs separatorMargin={6} fz="sm">
          {crumbs.map((c, i) =>
            c.to ? <Anchor key={i} component={Link} to={c.to} size="sm">{c.label}</Anchor> : <Text key={i} size="sm" c="dimmed">{c.label}</Text>,
          )}
        </Breadcrumbs>
      ) : null}
      <Group justify="space-between" align="flex-start" wrap="wrap" gap="sm">
        <Group gap="sm" align="center" wrap="wrap">
          <Title order={1} fz={22}>{title}</Title>
          {badges}
        </Group>
        {actions ? <Group gap="xs" wrap="wrap">{actions}</Group> : null}
      </Group>
      {description ? <Text size="sm" c="dimmed" maw={900}>{description}</Text> : null}
    </Stack>
  );
}

export function Section({
  title, description, actions, children, mt = 'xl',
}: { title: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; mt?: string | number }) {
  return (
    <Box mt={mt} className={layout.section}>
      <Group justify="space-between" align="flex-end" mb={description ? 4 : 8} wrap="wrap" gap="xs">
        <Title order={2} fz={15} className={u.anywhere}>
          {title}
        </Title>
        {actions ? (
          <Group gap="xs" wrap="wrap">
            {actions}
          </Group>
        ) : null}
      </Group>
      {description ? <Text size="sm" c="dimmed" mb="sm" maw={900}>{description}</Text> : null}
      {children}
    </Box>
  );
}

export function Banner({ tone, children, title }: { tone: Tone; children: ReactNode; title?: ReactNode }) {
  const color = tone === 'crit' ? 'red' : tone === 'warn' ? 'yellow' : tone === 'good' ? 'teal' : 'gray';
  const icon = tone === 'info' || tone === 'good' ? <IconInfoCircle size={18} /> : <IconAlertTriangle size={18} />;
  return (
    <Alert color={color} variant="light" icon={icon} title={title} my="sm">
      {children}
    </Alert>
  );
}

export function External({ href, children, size }: { href?: string | null; children: ReactNode; size?: string }) {
  if (!href) return <>{children}</>;
  return (
    <Anchor href={href} target="_blank" rel="noopener noreferrer" size={size} inline>
      {children}
      <IconExternalLink size={12} className={u.iconInline} />
    </Anchor>
  );
}

/** A registry project name (or an owner/name) → its drill-down page. */
export function RepoLink({ name, nwo }: { name?: string | null; nwo?: string | null }) {
  const n = name || repoName(nwo);
  if (!n) return <Text span c="dimmed">fleet</Text>;
  return (
    <Anchor component={Link} to={to.project(n)} ff="monospace" fz="sm">
      {nwo && nwo !== n ? nwo : n}
    </Anchor>
  );
}

/** Code in running text. A short name (an id, a key) stays on one line, so a table cannot crush it to a letter per line; a path or a command may break anywhere. */
export function Mono({ children, dim }: { children: ReactNode; dim?: boolean }) {
  const name = typeof children === 'string' && /^\S{1,24}$/.test(children);
  return <Text span ff="monospace" fz={12.5} c={dim ? 'dimmed' : undefined} className={name ? u.nowrap : u.anywhere}>{children}</Text>;
}

function Retry({ q }: { q: UseQueryResult<unknown> }) {
  return <Button size="compact-xs" variant="default" loading={q.isFetching} onClick={() => void q.refetch()}>Try again</Button>;
}

/** Loading / error states for one query; renders children whenever there is data. */
export function Load<T>({ q, children, rows = 4 }: { q: UseQueryResult<T>; children: (data: T) => ReactNode; rows?: number }) {
  if (q.data === undefined) {
    if (q.isError) {
      const missing = (q.error as { status?: number }).status === 404;
      return (
        <Banner tone={missing ? 'warn' : 'crit'} title={missing ? 'Not found' : 'Could not load'}>
          <Group gap="sm" justify="space-between"><Text size="sm">{(q.error as Error).message}</Text>{missing ? null : <Retry q={q} />}</Group>
        </Banner>
      );
    }
    return (
      <Stack gap="xs" aria-busy role="status" aria-label="Loading">
        {Array.from({ length: rows }, (_, i) => <Skeleton key={i} h={28} />)}
      </Stack>
    );
  }
  // A failed refresh does not take away what was already on the page.
  return (
    <>
      {q.isError ? (
        <Banner tone="warn" title="Showing the last answer">
          <Group gap="sm" justify="space-between"><Text size="sm">Refreshing this failed: {(q.error as Error).message}</Text><Retry q={q} /></Group>
        </Banner>
      ) : null}
      {children(q.data)}
    </>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <Group gap="xs"><Loader size="xs" /><Text size="sm" c="dimmed">{label ?? 'loading…'}</Text></Group>
  );
}

/** What the published snapshot says where a console would offer a lever. */
export function LocalOnly({ what }: { what: ReactNode }) {
  return (
    <Banner tone="info" title="Runs on a console">
      {what} — this published page shows it read-only. <Anchor component={Link} to={to.connect()}>Connect a console</Anchor> to use it here.
    </Banner>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <Text size="sm" c="dimmed" py="sm">{children}</Text>;
}
