// docLinks.ts decides where every link and image of a hub document goes when
// it is read on the Docs page instead of on GitHub. Each rule here is one a
// real document depends on (docs/SDLC.md's screenshots, AGENTS.md's links into
// the constitution, the diagrams the docs name).
import { describe, expect, it } from 'vitest';
import {
  addressOf,
  docRoute,
  headingSlug,
  repoPath,
  resolveImage,
  resolveLink,
  type DocContext,
} from './docLinks';

const ctx = (from: string): DocContext => ({
  from,
  addresses: new Set([
    'AGENTS',
    'docs/README',
    'docs/constitution',
    'docs/SDLC',
    'docs/adr/README',
    'docs/adr/0001-record',
    'docs/changelog.d/README',
  ]),
  readmes: new Map([
    ['docs/', 'docs/README'],
    ['docs/adr/', 'docs/adr/README'],
    ['docs/changelog.d/', 'docs/changelog.d/README'],
  ]),
  images: new Set(['docs/assets/guides/SDLC/github-issue--desktop.png', 'docs/assets/unsized.svg']),
  sizes: new Map([['docs/assets/guides/SDLC/github-issue--desktop.png', [1440, 900] as const]]),
  asset: (p) => `/bamr87/${p}`,
});

describe('repoPath', () => {
  it("resolves against the document's folder, and a leading slash against the repository root", () => {
    expect(repoPath('../AGENTS.md', 'docs/SDLC.md')).toEqual(['AGENTS.md', '', false]);
    expect(repoPath('adr/', 'docs/SDLC.md')).toEqual(['docs/adr/', '', true]);
    expect(repoPath('/tools/dash', 'docs/adr/0001-record.md')).toEqual(['tools/dash', '', false]);
    expect(repoPath('constitution.md#1-mission', 'docs/SDLC.md')).toEqual([
      'docs/constitution.md',
      '#1-mission',
      false,
    ]);
  });

  it('leaves a URL with a scheme, or a protocol-relative one, alone', () => {
    expect(repoPath('https://example.com/a.md', 'docs/SDLC.md')).toBeNull();
    expect(repoPath('mailto:a@b.c', 'docs/SDLC.md')).toBeNull();
    expect(repoPath('//cdn.example/x.png', 'docs/SDLC.md')).toBeNull();
  });
});

describe('resolveLink', () => {
  it('keeps a link to another document of the set in the page, with its anchor', () => {
    expect(resolveLink('docs/constitution.md#1-mission', ctx('AGENTS.md'))).toEqual({
      kind: 'doc',
      to: '/documentation/docs/constitution#1-mission',
    });
    expect(resolveLink('../AGENTS.md', ctx('docs/SDLC.md'))).toEqual({
      kind: 'doc',
      to: '/documentation/AGENTS',
    });
  });

  it('opens a folder at its README, with or without the slash', () => {
    expect(resolveLink('adr/', ctx('docs/SDLC.md'))).toEqual({
      kind: 'doc',
      to: '/documentation/docs/adr/README',
    });
    expect(resolveLink('adr', ctx('docs/SDLC.md'))).toEqual({
      kind: 'doc',
      to: '/documentation/docs/adr/README',
    });
    expect(resolveLink('../changelog.d/', ctx('docs/adr/0001-record.md'))).toEqual({
      kind: 'doc',
      to: '/documentation/docs/changelog.d/README',
    });
  });

  it("turns a link to this document's own heading into an anchor", () => {
    expect(resolveLink('#the-gate', ctx('docs/SDLC.md'))).toEqual({
      kind: 'anchor',
      id: 'the-gate',
    });
    expect(resolveLink('SDLC.md#the-gate', ctx('docs/SDLC.md'))).toEqual({
      kind: 'anchor',
      id: 'the-gate',
    });
  });

  it('sends a diagram and an image of the set to the copies the site ships', () => {
    expect(
      resolveLink('docs/diagrams/hub-architecture.architecture.html', ctx('AGENTS.md'))
    ).toEqual({ kind: 'file', url: '/bamr87/diagrams/hub-architecture.architecture.html' });
    expect(
      resolveLink('assets/guides/SDLC/github-issue--desktop.png', ctx('docs/SDLC.md'))
    ).toEqual({
      kind: 'file',
      url: '/bamr87/doc-assets/docs/assets/guides/SDLC/github-issue--desktop.png',
    });
  });

  it('sends every other repository file to GitHub: a file as a blob, a folder as a tree', () => {
    expect(resolveLink('../tools/console/README.md', ctx('docs/SDLC.md'))).toEqual({
      kind: 'github',
      url: 'https://github.com/bamr87/bamr87/blob/main/tools/console/README.md',
    });
    expect(resolveLink('../_data/fleet.yml#L10', ctx('docs/SDLC.md'))).toEqual({
      kind: 'github',
      url: 'https://github.com/bamr87/bamr87/blob/main/_data/fleet.yml#L10',
    });
    expect(resolveLink('../templates/agent-context/', ctx('docs/SDLC.md'))).toEqual({
      kind: 'github',
      url: 'https://github.com/bamr87/bamr87/tree/main/templates/agent-context/',
    });
    expect(resolveLink('docs/not-a-document.md', ctx('AGENTS.md'))).toEqual({
      kind: 'github',
      url: 'https://github.com/bamr87/bamr87/blob/main/docs/not-a-document.md',
    });
  });

  it("keeps a generated page's own routes in the page, and spells a leading dot as the address does", () => {
    expect(
      resolveLink(
        '/documentation/api/python/tools/fleetcore/apps#tools.fleetcore.apps.launcher',
        ctx('tools/fleetcore/apps.py')
      )
    ).toEqual({
      kind: 'doc',
      to: '/documentation/api/python/tools/fleetcore/apps#tools.fleetcore.apps.launcher',
    });
    const withAgents = { ...ctx('AGENTS.md'), addresses: new Set(['_github/agents/test-writer']) };
    expect(resolveLink('.github/agents/test-writer.md', withAgents)).toEqual({
      kind: 'doc',
      to: '/documentation/_github/agents/test-writer',
    });
    expect(addressOf('.github/agents/test-writer.md')).toBe('_github/agents/test-writer');
  });

  it('leaves an absolute URL to open in a new tab', () => {
    expect(resolveLink('https://docs.github.com/x', ctx('AGENTS.md'))).toEqual({
      kind: 'external',
    });
  });
});

describe('resolveImage', () => {
  it('loads an image of the set from the site, and links to anything else instead (the page loads its own images only)', () => {
    expect(
      resolveImage('assets/guides/SDLC/github-issue--desktop.png', ctx('docs/SDLC.md'))
    ).toEqual({
      src: '/bamr87/doc-assets/docs/assets/guides/SDLC/github-issue--desktop.png',
      width: 1440,
      height: 900,
    });
    expect(resolveImage('assets/unsized.svg', ctx('docs/SDLC.md'))).toEqual({
      src: '/bamr87/doc-assets/docs/assets/unsized.svg',
    });
    expect(resolveImage('assets/missing.png', ctx('docs/SDLC.md'))).toEqual({
      href: 'https://github.com/bamr87/bamr87/blob/main/docs/assets/missing.png',
    });
    expect(resolveImage('https://img.shields.io/badge/x', ctx('docs/SDLC.md'))).toEqual({
      href: 'https://img.shields.io/badge/x',
    });
    expect(resolveImage('javascript:alert(1)', ctx('docs/SDLC.md'))).toEqual({ href: null });
    // A guide in a dot folder: the URL spells the dot as the address does (the Pages upload drops hidden folders).
    const dotted = {
      ...ctx('.github/docs/guide.md'),
      images: new Set(['.github/docs/img/flow.png']),
    };
    expect(resolveImage('img/flow.png', dotted)).toEqual({
      src: '/bamr87/doc-assets/_github/docs/img/flow.png',
    });
    expect(resolveLink('img/flow.png', dotted)).toEqual({
      kind: 'file',
      url: '/bamr87/doc-assets/_github/docs/img/flow.png',
    });
  });
});

describe('addresses and anchors', () => {
  it('round-trips an address through its route, segment by segment', () => {
    expect(docRoute('docs/changelog.d/README')).toBe('/documentation/docs/changelog.d/README');
    expect(addressOf('docs/changelog.d/README')).toBe('docs/changelog.d/README');
    expect(addressOf('/docs/HARNESS-OPS.md/')).toBe('docs/HARNESS-OPS');
    expect(addressOf('')).toBe('');
  });

  it('makes the anchors GitHub makes, numbering the repeats', () => {
    expect(headingSlug('1. Mission')).toBe('1-mission');
    expect(headingSlug('The two planes')).toBe('the-two-planes');
    expect(headingSlug('§ 12.3 — The gate')).toBe('-123--the-gate');
    expect(headingSlug('`tools/dash` — the CLI')).toBe('toolsdash--the-cli');
    const seen = new Map<string, number>();
    expect([
      headingSlug('Usage', seen),
      headingSlug('Usage', seen),
      headingSlug('Usage', seen),
    ]).toEqual(['usage', 'usage-1', 'usage-2']);
  });
});
