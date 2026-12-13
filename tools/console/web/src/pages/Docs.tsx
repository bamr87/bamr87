// The hub's documentation in the page (tools/console/hub_docs.py): every piece
// of technical documentation the hub owns — the root documents of record, docs/,
// the READMEs and guides beside the code, the kits, the workflows, the AI layer,
// verification — and the generated API reference: the Python API Sphinx builds
// from the source and the console's HTTP API from its OpenAPI document.
// /documentation is the index, by section and folder, filtered with ?section=,
// ?q= and ?dir=; /documentation/<address> is one document, rendered from its
// committed text (or, for a Sphinx page, its HTML) with its links kept in the
// page (lib/docLinks.ts) and an outline beside it. The same documents come from
// a console and from the published snapshot, so the page reads alike on both.
import { useCallback, useMemo, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import {
  Anchor,
  Badge,
  Chip,
  Group,
  Select,
  Skeleton,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { IconArrowLeft, IconArrowRight, IconSearch } from '@tabler/icons-react';
import { asset } from '../api/backend';
import type { DocGroup, DocMeta, DocsIndex, HubDoc } from '../api/docsTypes';
import { useDoc, useDocs } from '../api/hooks';
import { ANCHOR_PREFIX, Markdown, type Heading, type Rewrite } from '../components/Markdown';
import { Banner, Empty, External, Load, Mono, PageHeader, Section } from '../components/ui';
import {
  addressOf,
  readMinutes,
  resolveImage,
  resolveLink,
  type DocContext,
} from '../lib/docLinks';
import { includesText } from '../lib/format';
import { gh, to } from '../lib/links';
import css from './Docs.module.css';

/** The documents a newcomer opens first, in this order, where the set has them. */
const START_HERE = [
  'AGENTS',
  'docs/README',
  'docs/DEVELOPMENT',
  'docs/constitution',
  'docs/DASH',
  'CATALOG',
];

const groupLabel = (g: DocGroup) =>
  g.dir ? `${g.title}${g.title === g.dir ? '' : ` — ${g.dir}`}` : g.title;
/** A generated page: the API reference. */
const generated = (address: string) => address === 'api' || address.startsWith('api/');

function DocRow({ d }: { d: DocMeta }) {
  return (
    <Link to={to.doc(d.address)} className={css.row}>
      <Group gap={8} wrap="nowrap" justify="space-between" align="baseline">
        <Text size="sm" fw={600} lineClamp={1}>
          {d.title}
        </Text>
        <Text size="xs" c="dimmed" className={css.minutes}>
          {readMinutes(d.words)} min
        </Text>
      </Group>
      <Group gap={6} wrap="nowrap">
        <Mono dim>{d.path}</Mono>
        {generated(d.address) ? (
          <Badge size="xs" variant="light" color="gray">
            generated
          </Badge>
        ) : null}
      </Group>
      {d.summary ? (
        <Text size="xs" c="dimmed" lineClamp={2} mt={2}>
          {d.summary}
        </Text>
      ) : null}
    </Link>
  );
}

export function DocsIndexPage() {
  const docs = useDocs();
  const [sp, setSp] = useSearchParams();
  const q = sp.get('q') ?? '';
  const dir = sp.get('dir') ?? '';
  const section = sp.get('section') ?? '';
  const set = (key: 'q' | 'dir' | 'section', value: string) => {
    const next = new URLSearchParams(sp);
    if (value) next.set(key, value);
    else next.delete(key);
    setSp(next, { replace: true });
  };
  return (
    <>
      <PageHeader
        title="Docs"
        description={
          <>
            All of the hub's technical documentation, read here with links between documents that
            stay in the page: the operator guides, standards, decisions and amendments; the READMEs
            and guides beside the code, the kits, the workflows, the AI layer and verification; and
            the API reference, generated from the source — the Python API by Sphinx and the
            console's HTTP API from its OpenAPI document. A written document is the committed file
            in{' '}
            <External href="https://github.com/bamr87/bamr87" size="sm">
              bamr87/bamr87
            </External>
            ; the one-line index of <Mono>docs/</Mono> is{' '}
            <Anchor component={Link} to={to.doc('docs/README')} size="sm">
              docs/README.md
            </Anchor>
            .
          </>
        }
      />
      <Load q={docs} rows={10}>
        {(ix) => {
          const groups = ix.groups
            .filter((g) => (!dir || g.dir === dir) && (!section || g.section === section))
            .map((g) => ({
              ...g,
              docs: g.docs.filter((d) => includesText([d.title, d.path, d.summary], q)),
            }))
            .filter((g) => g.docs.length);
          const shown = groups.reduce((n, g) => n + g.docs.length, 0);
          const byAddress = new Map(
            ix.groups.flatMap((g) => g.docs.map((d) => [d.address, d] as const))
          );
          const start = START_HERE.map((a) => byAddress.get(a)).filter((d): d is DocMeta =>
            Boolean(d)
          );
          const reference = ix.reference.python;
          const askingForReference = !q && !dir && (!section || section === 'API reference');
          return (
            <>
              <Chip.Group
                value={section || 'all'}
                onChange={(v) => set('section', v === 'all' ? '' : String(v))}
              >
                <Group gap={6} mb="sm" wrap="wrap" role="group" aria-label="Kind of documentation">
                  <Chip value="all" size="xs">
                    All ({ix.count})
                  </Chip>
                  {ix.sections
                    .filter((s) => s.count)
                    .map((s) => (
                      <Chip key={s.name} value={s.name} size="xs">
                        {s.name} ({s.count})
                      </Chip>
                    ))}
                </Group>
              </Chip.Group>
              <Group gap="sm" mb="sm" wrap="wrap">
                <TextInput
                  data-page-search
                  leftSection={<IconSearch size={15} />}
                  placeholder="Filter by title, path or summary…  ( / )"
                  value={q}
                  onChange={(e) => set('q', e.currentTarget.value)}
                  w={340}
                  aria-label="Filter the documents"
                />
                <Select
                  placeholder="Every folder"
                  clearable
                  searchable
                  value={dir || null}
                  onChange={(v) => set('dir', v ?? '')}
                  w={300}
                  aria-label="Folder"
                  data={ix.groups
                    .filter((g) => !section || g.section === section)
                    .map((g) => ({
                      value: g.dir,
                      label: `${g.dir || 'repository root'} (${g.docs.length})`,
                    }))}
                />
                <Text size="sm" c="dimmed">
                  {shown === ix.count
                    ? `${ix.count} documents in ${ix.groups.length} folders`
                    : `${shown} of ${ix.count}`}
                </Text>
              </Group>
              {askingForReference && !reference.present ? (
                <Banner tone="info" title="The Python API reference is not built here">
                  {reference.hint}
                </Banner>
              ) : null}
              {!q && !dir && !section && start.length ? (
                <Section
                  title="Start here"
                  mt={0}
                  description="How to work in the hub, where its documents are, how to run it, the rules every change answers to, and the architecture."
                >
                  <Stack gap={0}>
                    {start.map((d) => (
                      <DocRow key={d.address} d={d} />
                    ))}
                  </Stack>
                </Section>
              ) : null}
              {groups.length ? (
                groups.map((g, i) => (
                  <Section
                    key={g.dir}
                    mt={i === 0 && (q || dir || section) ? 0 : 'xl'}
                    title={groupLabel(g)}
                    description={g.summary || undefined}
                    actions={
                      g.readme ? (
                        <Anchor component={Link} to={to.doc(g.readme)} size="xs">
                          folder overview
                        </Anchor>
                      ) : undefined
                    }
                  >
                    <Stack gap={0}>
                      {g.docs.map((d) => (
                        <DocRow key={d.address} d={d} />
                      ))}
                    </Stack>
                  </Section>
                ))
              ) : (
                <Empty>
                  No document matches “{q}”
                  {dir ? (
                    <>
                      {' '}
                      in <Mono>{dir}</Mono>
                    </>
                  ) : null}
                  {section ? <> in {section}</> : null}.
                </Empty>
              )}
            </>
          );
        }}
      </Load>
    </>
  );
}

/** What resolving one document's links needs from the index. */
function contextFor(ix: DocsIndex | undefined, path: string): DocContext {
  const docs = ix?.groups.flatMap((g) => g.docs) ?? [];
  // A folder → its README: every written README, wherever its folder is listed, and each group's overview.
  const readmes = new Map(
    (ix?.groups ?? []).filter((g) => g.readme).map((g) => [g.dir, g.readme!] as const)
  );
  for (const d of docs) {
    const m = d.format === 'markdown' && /^(.*\/)(README|index)\.md$/i.exec(d.path);
    if (m) readmes.set(m[1], d.address);
  }
  return {
    from: path,
    addresses: new Set(docs.map((d) => d.address)),
    readmes,
    images: new Set(ix?.images ?? []),
    sizes: new Map(Object.entries(ix?.image_sizes ?? {})),
    asset,
  };
}

/** The document without its first H1 when that is its title: the page header already says it. */
const withoutTitle = (doc: HubDoc) => {
  if (doc.format === 'html') {
    // The heading's text is read by the browser's parser (an inert document: nothing runs), never by a regex.
    return (doc.html ?? '').replace(/<h1>[\s\S]*?<\/h1>/, (h1) =>
      (new DOMParser().parseFromString(h1, 'text/html').body.textContent ?? '')
        .replace(/¶/g, '')
        .trim() === doc.title.trim()
        ? ''
        : h1
    );
  }
  return (doc.markdown ?? '').replace(
    /^(?:\s*<!--[\s\S]*?-->\s*)?\s*#[ \t]+([^\n]*)\n/,
    (line, text: string) => (text.replace(/[`*_]/g, '').trim() === doc.title.trim() ? '' : line)
  );
};

function jump(slug: string) {
  const el = document.getElementById(ANCHOR_PREFIX + slug);
  if (!el) return;
  el.scrollIntoView({ block: 'start' });
  window.history.replaceState(window.history.state, '', `#${encodeURIComponent(slug)}`);
}

function Outline({ headings }: { headings: Heading[] }) {
  const items = headings.filter((h) => h.level === 2 || h.level === 3).slice(0, 150);
  if (items.length < 2) return null;
  return (
    <nav aria-label="On this page">
      <Text size="xs" fw={700} tt="uppercase" c="dimmed" mb={6}>
        On this page
      </Text>
      {items.map((h) => (
        <a
          key={h.slug}
          href={`#${h.slug}`}
          data-depth={h.level}
          className={css.outlineLink}
          onClick={(e) => {
            e.preventDefault();
            jump(h.slug);
          }}
        >
          {h.text}
        </a>
      ))}
    </nav>
  );
}

function Neighbours({ group, address }: { group?: DocGroup; address: string }) {
  const docs = group?.docs ?? [];
  const i = docs.findIndex((d) => d.address === address);
  if (i < 0 || docs.length < 2) return null;
  const prev = docs[i - 1];
  const next = docs[i + 1];
  return (
    <Group
      justify="space-between"
      mt="xl"
      pt="md"
      wrap="nowrap"
      gap="md"
      className={css.neighbours}
    >
      {prev ? (
        <Anchor component={Link} to={to.doc(prev.address)} size="sm">
          <IconArrowLeft size={13} /> {prev.title}
        </Anchor>
      ) : (
        <span />
      )}
      {next ? (
        <Anchor component={Link} to={to.doc(next.address)} size="sm" ta="right">
          {next.title} <IconArrowRight size={13} />
        </Anchor>
      ) : (
        <span />
      )}
    </Group>
  );
}

export function DocPage() {
  const { '*': splat = '' } = useParams();
  const address = addressOf(splat);
  const doc = useDoc(address);
  const docs = useDocs();
  const [headings, setHeadings] = useState<Heading[]>([]);
  const path = doc.data?.path || `${address}.md`;
  const ix = docs.data;
  const ctx = useMemo(() => contextFor(ix, path), [ix, path]);
  const link = useCallback(
    (href: string) => {
      const r = resolveLink(href, ctx);
      if (r.kind === 'doc') return { to: r.to };
      if (r.kind === 'anchor') return { anchor: r.id };
      if (r.kind === 'file') return { href: new URL(r.url, window.location.href).href };
      if (r.kind === 'github') return { href: r.url };
      return null;
    },
    [ctx]
  );
  const image = useCallback((src: string) => resolveImage(src, ctx), [ctx]);
  const rewrite = useMemo<Rewrite>(
    () => ({ link, image, anchors: true, onHeadings: setHeadings }),
    [link, image]
  );
  const group = ix?.groups.find((g) => g.docs.some((d) => d.address === address));
  return (
    <Load q={doc} rows={12}>
      {(d) => (
        <>
          <PageHeader
            crumbs={[
              { label: 'Docs', to: to.docs() },
              group
                ? {
                    label: group.dir || group.title,
                    to:
                      group.readme && group.readme !== d.address
                        ? to.doc(group.readme)
                        : `${to.docs()}?dir=${encodeURIComponent(group.dir)}`,
                  }
                : { label: d.dir || 'repository root' },
            ]}
            title={d.title}
            badges={
              <>
                <Badge variant="default" size="sm">
                  {readMinutes(d.words)} min read
                </Badge>
                {generated(d.address) ? (
                  <Badge variant="light" color="gray" size="sm">
                    {d.format === 'html' ? 'generated by Sphinx' : 'generated from OpenAPI'}
                  </Badge>
                ) : null}
              </>
            }
            actions={
              d.path ? (
                <External href={gh.hubFile(d.path)} size="xs">
                  {generated(d.address) ? 'source on GitHub' : 'on GitHub'}
                </External>
              ) : null
            }
            description={d.path ? <Mono dim>{d.path}</Mono> : null}
          />
          {ix === undefined && docs.isLoading ? (
            <Skeleton h={240} />
          ) : (
            <div className={css.reader}>
              <div className={css.body}>
                <Markdown
                  source={withoutTitle(d)}
                  format={d.format === 'html' ? 'html' : 'markdown'}
                  rewrite={rewrite}
                />
                <Neighbours group={group} address={d.address} />
              </div>
              <aside className={css.outline}>
                <Outline headings={headings} />
              </aside>
            </div>
          )}
        </>
      )}
    </Load>
  );
}
