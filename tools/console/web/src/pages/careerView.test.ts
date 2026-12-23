import { describe, expect, it } from 'vitest';
import type { Career, CareerRole } from '../api/careerTypes';
import {
  byTheme,
  composeMessage,
  filterRoles,
  mailto,
  matchServices,
  searchSkills,
  slidesOf,
  span,
  systemsOf,
  usedAt,
} from './careerView';

const role = (id: string, over: Partial<CareerRole> = {}): CareerRole => ({
  id,
  company: id.toUpperCase(),
  title: 'T',
  start: '2020-01',
  industry: '',
  scope: '',
  location: '',
  summary: '',
  systems: [],
  highlights: [],
  ...over,
});
const service = (id: string) => ({
  id,
  title: id,
  text: '',
  does: [],
  fit: '',
  platforms: [],
  time: '',
});
const career = {
  themes: { erp: 'ERP', data: 'Data', ai: 'AI' },
  roles: [
    role('a', {
      systems: ['QAD', 'SQL'],
      projects: { erp: 1 },
      highlights: [
        { theme: 'erp', text: 'x' },
        { theme: 'data', text: 'y' },
      ],
    }),
    role('b', {
      end: '2021-12',
      systems: ['SQL'],
      projects: { data: 4 },
      highlights: [{ theme: 'data', text: 'z' }],
    }),
  ],
  projects: [{ name: 'p', url: '', text: '', tech: ['SQL'] }],
  services: [service('one'), service('two'), service('three')],
  problems: [
    { id: 'p1', text: 'P1', services: ['two', 'one'] },
    { id: 'p2', text: 'P2', services: ['one'] },
  ],
} as unknown as Career;

describe('roles', () => {
  it('spans read from the text', () => {
    expect(career.roles.map(span)).toEqual(['Jan 2020 – present', 'Jan 2020 – Dec 2021']);
  });
  it('a theme keeps the roles that did it, and only those highlights', () => {
    expect(filterRoles(career.roles, 'erp', null).map((r) => [r.id, r.highlights.length])).toEqual([
      ['a', 1],
    ]);
    expect(filterRoles(career.roles, 'data', 'QAD').map((r) => r.id)).toEqual(['a']);
    expect(filterRoles(career.roles, null, null)).toHaveLength(2);
  });
  it('counts engagements and systems', () => {
    expect(byTheme(career).map((t) => [t.id, t.count])).toEqual([
      ['data', 4],
      ['erp', 1],
    ]);
    expect(systemsOf(career.roles)[0]).toEqual({ system: 'SQL', companies: ['A', 'B'] });
  });
});

describe('skills', () => {
  const groups = [
    { category: 'Languages', items: ['Python', 'SQL'] },
    { category: 'ERP', items: ['QAD'] },
  ];
  it('matches an item or a whole category', () => {
    expect(searchSkills(groups, 'py')).toEqual([{ category: 'Languages', items: ['Python'] }]);
    expect(searchSkills(groups, 'erp')).toEqual([groups[1]]);
    expect(searchSkills(groups, 'nope')).toEqual([]);
  });
  it('knows where one was used', () => {
    const at = usedAt(career, 'SQL');
    expect([at.roles.length, at.projects.length]).toEqual([2, 1]);
  });
});

describe('matchServices', () => {
  it('ranks by the picked problems and says why', () => {
    expect(matchServices(career, [])).toEqual([]);
    expect(matchServices(career, ['p1']).map((m) => m.service.id)).toEqual(['two', 'one']);
    expect(matchServices(career, ['p1', 'p2']).map((m) => [m.service.id, m.because])).toEqual([
      ['one', ['P1', 'P2']],
      ['two', ['P1']],
    ]);
  });
});

describe('the message', () => {
  it('writes only what was filled in', () => {
    expect(
      composeMessage('Hi Amr,', {
        name: '',
        services: [],
        systems: ' ',
        problem: '',
        timeline: null,
      }).body
    ).toBe('Hi Amr,\n\nThanks,');
  });
  it('cannot add a header or a recipient through a field', () => {
    const url = mailto(
      'a@b.c',
      composeMessage('Hi Amr,', {
        name: 'N',
        services: ['ERP'],
        systems: '',
        problem: 'x&bcc=evil@x.y\nz?',
        timeline: null,
      })
    );
    expect(url.startsWith('mailto:a@b.c?subject=Consulting%3A%20ERP&body=')).toBe(true);
    expect(url.split('&')).toHaveLength(2);
    expect(url).toContain('%0D%0A');
  });
});

describe('slidesOf', () => {
  it('cuts at headings, names a part by its section, and leaves a code fence whole', () => {
    const md =
      'intro\n\n## One\n\ntext\n\n---\n\n## Two\n\n### A\n\n```sh\n## not a heading\n```\n\n### B\n\nb';
    expect(slidesOf('Page', md)).toEqual([
      { title: 'Page', markdown: 'intro' },
      { title: 'One', markdown: 'text' },
      { title: 'Two: A', markdown: '```sh\n## not a heading\n```' },
      { title: 'Two: B', markdown: 'b' },
    ]);
  });
});
