// The site's long-form pages and its writing: pages/profile/<slug>.md and
// pages/posts/YYYY-MM-DD-<slug>.md, served by site_docs.py (live) or the
// snapshot (public). The Markdown is the repo's own, sanitized on render.
// Writing (/blog) lays those posts beside the writing index, _data/writing.yml:
// a featured article and a sample from every publication in the fleet, each
// linked where it lives (writingView.ts; docs/CONTENT-ATLAS.md).
import { Link, useParams, useSearchParams } from 'react-router';
import { useState } from 'react';
import { Anchor, Badge, Button, Card, Group, Select, Skeleton, Stack, Text, TextInput } from '@mantine/core';
import { IconBrandGithub, IconExternalLink, IconSearch } from '@tabler/icons-react';
import { asset, hasConsole } from '../api/backend';
import { useData, useSite, useSitePage, useSitePost } from '../api/hooks';
import type { WritingIndex } from '../api/types';
import { DataTable } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import { Markdown } from '../components/Markdown';
import { Banner, Empty, External, Load, Mono, PageHeader, Section } from '../components/ui';
import { RunButton } from '../jobs/RunButton';
import { fmt } from '../lib/format';
import { gh, to } from '../lib/links';
import u from '../styles/utils.module.css';
import css from './Writing.module.css';
import { filterPieces, HUB, whereOf, writingModel, type Piece, type Shelf } from './writingView';

export function ProfilePage({ slug }: { slug: string }) {
  const page = useSitePage(slug);
  return (
    <Load q={page} rows={8}>
      {(p) => (
        <div className={u.prose}>
          <PageHeader title={p.title} description={p.description}
            actions={<External href={gh.hubFile(`pages/profile/${p.slug}.md`)} size="xs">edit</External>} />
          <Markdown source={p.markdown} />
        </div>
      )}
    </Load>
  );
}

export function Blog() {
  const site = useSite();
  const writing = useData<WritingIndex>('writing');
  const [params, setParams] = useSearchParams();
  const source = params.get('source');
  const q = params.get('q') ?? '';
  const [everything, setEverything] = useState(false);
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };
  return (
    <>
      <PageHeader
        title="Writing"
        description={<>This site's posts beside a sample of every publication in the fleet, in {site.data?.profile.handle ? `the ${site.data.profile.handle} account` : 'this account'} and outside it. Each article is linked where it lives and never copied here.{hasConsole() ? null : <> <Anchor href={asset('feed.xml')} size="sm">Atom feed</Anchor>.</>}</>}
        actions={hasConsole() ? <RunButton op="content-writing" params={{ verify: true }}>Refresh the index</RunButton> : null}
      />
      <Load q={site} rows={6}>
        {(s) => {
          const m = writingModel(s.posts, writing.data, { ...HUB_SHELF, owner: s.profile.handle ?? '' }, to.post);
          const shelves = new Map(m.shelves.map((x) => [x.id, x]));
          const shown = filterPieces(m.pieces, source, q);
          const counts = new Map<string, number>();
          for (const p of m.pieces) counts.set(p.source, (counts.get(p.source) ?? 0) + 1);
          return (
            <>
              <Text size="sm" mb="md">
                <b>{fmt(m.total)}</b> articles across <b>{m.shelves.length}</b> publications under {m.owners.join(', ')}.
                {writing.data ? <> Index refreshed {writing.data.generated}{m.copies ? <>; {m.copies} {m.copies === 1 ? 'article' : 'articles'} found at two addresses {m.copies === 1 ? 'is' : 'are'} listed once</> : null}.</> : null}
              </Text>
              {writing.isError ? <Banner tone="warn" title="The writing index is missing">Only this site's posts are shown. Run <Mono>tools/dash content writing</Mono> to build <Mono>_data/writing.yml</Mono>.</Banner> : null}
              <Section title="Featured" description="One piece from each publication: the one its author marked, else its newest substantial piece." mt={0}>
                {writing.isLoading ? <Skeleton h={180} /> : (
                  <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
                    {m.shelves.map((sh) => <FeaturedCard key={sh.id} shelf={sh} />)}
                  </SimpleGrid>
                )}
              </Section>
              <Section
                title="All writing"
                description={<>Newest first: every post on this site and each publication's sample, {shown.length === m.pieces.length ? `${shown.length} pieces` : `${shown.length} of ${m.pieces.length} pieces`}. A publication's full archive is on its own site.</>}
                actions={
                  <>
                    <TextInput size="xs" aria-label="Search the writing" placeholder="Search" leftSection={<IconSearch size={14} />} value={q} onChange={(e) => set({ q: e.currentTarget.value || null })} w={180} />
                    <Select size="xs" aria-label="Publication" placeholder="All publications" clearable value={source} onChange={(v) => set({ source: v })} w={220}
                      data={m.shelves.map((sh) => ({ value: sh.id, label: `${sh.label} (${counts.get(sh.id) ?? 0})` }))} />
                  </>
                }
              >
                {shown.length ? (
                  <Stack gap={0} maw={900}>
                    {(everything ? shown : shown.slice(0, FIRST)).map((p) => <PieceRow key={p.key} piece={p} shelf={shelves.get(p.source)} onSource={(id) => set({ source: id })} />)}
                    {!everything && shown.length > FIRST ? (
                      <Button variant="default" size="xs" mt="sm" w="fit-content" onClick={() => setEverything(true)}>Show all {shown.length}</Button>
                    ) : null}
                  </Stack>
                ) : <Empty>Nothing matches. Clear the search or pick another publication.</Empty>}
              </Section>
              <Section title="Publications" description="Where each publication lives, who owns it on GitHub, and how much it has published.">
                <DataTable
                  rows={m.shelves} rowKey={(sh) => sh.id} rowLabel={(sh) => sh.label} minWidth={720} dense
                  initialSort={{ key: 'total', desc: true }}
                  columns={[
                    { key: 'label', header: 'publication', sort: (sh) => sh.label, render: (sh) => (
                      <Stack gap={0}>
                        <Text size="sm" fw={600}>{sh.label}</Text>
                        {sh.blurb ? <Text size="xs" c="dimmed" lineClamp={2}>{sh.blurb}</Text> : null}
                        {sh.members.length ? <Text size="xs" c="dimmed">{sh.members.length} sites: {sh.members.map((x) => siteName(x.key)).join(', ')}</Text> : null}
                        {sh.error ? <Text size="xs" c="red">Not read at the last refresh: {sh.error}</Text> : null}
                      </Stack>
                    ) },
                    { key: 'owner', header: 'account', sort: (sh) => sh.owner, render: (sh) => <Mono>{sh.owner}</Mono> },
                    { key: 'kind', header: 'kind', sort: (sh) => sh.kind, render: (sh) => sh.kind },
                    { key: 'total', header: 'articles', num: true, sort: (sh) => sh.total, render: (sh) => <>{fmt(sh.total)}{sh.drafts ? <Text span size="xs" c="dimmed"> + {sh.drafts} {sh.drafts === 1 ? 'draft' : 'drafts'}</Text> : null}</> },
                    { key: 'latest', header: 'latest', sort: (sh) => sh.latest, render: (sh) => <span className={u.nowrap}>{sh.latest ?? '—'}</span> },
                    { key: 'where', header: 'read it', render: (sh) => (sh.id === HUB ? <Text size="sm">here</Text>
                      : sh.home ? <External href={sh.home} size="sm">{whereOf(sh.home)}</External>
                        : sh.repo ? <External href={gh.repo(sh.repo)} size="sm">GitHub</External> : '—') },
                  ]}
                />
              </Section>
            </>
          );
        }}
      </Load>
    </>
  );
}

/** A network member's directory as a name: north-korea → North Korea, 1776 → 1776. */
const siteName = (key: string) => key.split('-').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');

/** Rows of the list before "Show all". */
const FIRST = 20;

const HUB_SHELF = { label: 'This site', blurb: 'Notes on enterprise architecture, DevOps, cloud and practical AI workflows.' };

function FeaturedCard({ shelf }: { shelf: Shelf }) {
  const p = shelf.featured;
  const member = p?.member ? shelf.members.find((x) => x.key === p.member)?.title ?? p.member : null;
  const inner = (
    <Stack gap={6} h="100%">
      <Group justify="space-between" gap={6} wrap="nowrap">
        <Text size="xs" fw={700} tt="uppercase" c="dimmed" truncate>{shelf.label}</Text>
        <Badge size="xs" variant="light" color="gray" className={u.nowrap}>{shelf.kind}</Badge>
      </Group>
      {p ? (
        <>
          <Text fw={600} lineClamp={2}>{p.title}</Text>
          <Text size="xs" c="dimmed">{[p.date, `${p.minutes} min read`, member].filter(Boolean).join(' · ')}</Text>
          {p.draft ? <Badge size="xs" variant="light" color="yellow" w="fit-content">draft — not published</Badge> : null}
          {p.excerpt ? <Text size="sm" lineClamp={3}>{p.excerpt}</Text> : null}
        </>
      ) : <Text size="sm" c="dimmed">Nothing published yet.</Text>}
      <Group justify="space-between" gap={6} mt="auto" pt={4} wrap="nowrap">
        <Text size="xs" c="blue" truncate>{p ? (p.internal ? 'Read it here' : `Read on ${p.where}`) : ''}{p && !p.internal ? <IconExternalLink size={12} className={u.iconInline} /> : null}</Text>
        <Badge size="xs" variant="outline" color="gray" leftSection={<IconBrandGithub size={10} />} className={u.nowrap}>{shelf.owner}</Badge>
      </Group>
    </Stack>
  );
  // This site's posts open inside the site; everything else in a new tab, where it lives.
  if (!p) return <Card withBorder padding="md" radius="md" h="100%">{inner}</Card>;
  const label = `${shelf.label}: ${p.title}`;
  return p.internal
    ? <Card withBorder padding="md" radius="md" h="100%" className={u.tileLink} aria-label={label} component={Link} to={p.href}>{inner}</Card>
    : <Card withBorder padding="md" radius="md" h="100%" className={u.tileLink} aria-label={label} component="a" href={p.href} target="_blank" rel="noopener noreferrer">{inner}</Card>;
}

function PieceRow({ piece: p, shelf, onSource }: { piece: Piece; shelf?: Shelf; onSource: (id: string) => void }) {
  const member = p.member ? shelf?.members.find((x) => x.key === p.member)?.title ?? p.member : null;
  return (
    <Group wrap="nowrap" align="flex-start" gap="md" py="sm" className={css.row} data-piece data-source={p.source}>
      <Text size="xs" c="dimmed" w={78} className={u.nowrap} mt={3}>{p.date ?? 'undated'}</Text>
      <Stack gap={2} className={u.flexFill}>
        <Group gap={6} wrap="wrap">
          {p.internal
            ? <Anchor fw={600} size="sm" component={Link} to={p.href}>{p.title}</Anchor>
            : <Anchor fw={600} size="sm" href={p.href} target="_blank" rel="noopener noreferrer">{p.title}<IconExternalLink size={12} className={u.iconInline} /></Anchor>}
          {p.draft ? <Badge size="xs" variant="light" color="yellow">draft — not published</Badge> : null}
        </Group>
        <Text size="xs" c="dimmed">
          <Anchor component="button" type="button" size="xs" c="dimmed" onClick={() => onSource(p.source)}>{shelf?.label ?? p.source}</Anchor>
          {member ? ` · ${member}` : ''} · {p.minutes} min{p.internal || p.where.toLowerCase() === (shelf?.label ?? p.source).toLowerCase() ? '' : ` · ${p.where}`}
        </Text>
        {p.excerpt ? <Text size="sm" c="dimmed" lineClamp={2}>{p.excerpt}</Text> : null}
      </Stack>
    </Group>
  );
}

export function Post() {
  const { slug = '' } = useParams();
  const post = useSitePost(slug);
  return (
    <Load q={post} rows={10}>
      {(p) => (
        <div className={u.prose}>
          <PageHeader crumbs={[{ label: 'Writing', to: to.blog() }, { label: p.date }]} title={p.title}
            badges={p.draft ? <Badge variant="light" color="yellow">draft — not published</Badge> : null}
            description={<>{p.date} · {Math.max(1, Math.round(p.words / 200))} min read</>} />
          <Markdown source={p.markdown} />
          {p.tags.length ? <Group gap={4} mt="lg">{p.tags.map((t) => <Badge key={t} variant="default" size="sm">{t}</Badge>)}</Group> : null}
        </div>
      )}
    </Load>
  );
}
