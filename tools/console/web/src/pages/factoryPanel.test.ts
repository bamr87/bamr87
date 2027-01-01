// @vitest-environment jsdom
import { createElement as h } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import type { StateDoc } from '../api/types';
import { FactoryPanel } from './FactoryPanel';

const backend = vi.hoisted(() => ({ value: 'snapshot', jobs: vi.fn() }));
vi.mock('../api/hooks', () => ({
  useJobs: backend.jobs,
  useWork: () => ({ data: { sources: { issue_pipeline: { full: false } }, loops: [
    { id: 't3', label: 'Complete', eligible: 3, cap: 4, next_run: 2, drain_days: 1 },
    { id: 'human', label: 'Review', eligible: 6 },
  ] } }),
  useNodes: () => ({ data: { nodes: [{ name: 'XE', status: 'unprobed' }] } }),
  useData: () => ({ data: { totals: { truncated: true, runs_missed: 67 } } }),
}));
vi.mock('../api/backend', () => ({ mode: () => backend.value, FRONT_DOOR: 'home' }));

function render(view: string, mode: string) {
  backend.value = mode;
  backend.jobs.mockReset().mockReturnValue({ data: [
    { id: 'a', status: 'failed', op: 'tests', created: '2026-10-01' },
    { id: 'b', status: 'running', state: 'stalled', op: 'tests', created: '2026-12-01' },
  ] });
  const state = { health: {}, pipeline: { totals: {} }, harnesses: {} } as StateDoc;
  const html = renderToStaticMarkup(h(MantineProvider, { children:
    h(MemoryRouter, { initialEntries: ['/overview?factory=' + view] }, h(FactoryPanel, { state })),
  }));
  const dom = new DOMParser().parseFromString(html, 'text/html');
  return { text: dom.body.textContent, links: Array.from(dom.links, a => a.getAttribute('href')) };
}

describe('Factory panel', () => {
  it('reports incomplete supply without enabling dispatch', () => {
    const panel = render('capacity', 'snapshot');
    expect(panel.text).toContain('12 fit');
    expect(panel.text).toContain('Limited by Output');
    expect(panel.text).toContain('Uncapped');
    expect(panel.text).toContain('No confirmed capacity');
    expect(panel.text).toContain('67 runs missed');
    expect(panel.text).toContain('Projection or ceiling unavailable');
    expect(backend.jobs).not.toHaveBeenCalled();
  });
  it('does not request console jobs on the snapshot', () => {
    const snapshot = render('test', 'snapshot');
    expect(snapshot.links).toContain('/connect');
    expect(snapshot.links).not.toContain('/ops/tests');
    expect(backend.jobs).not.toHaveBeenCalled();
  });
  it('links to the latest test run and reports stalled jobs', () => {
    const local = render('test', 'console');
    expect(local.links).toContain('/ops/tests');
    expect(local.links).toContain('/jobs/b');
    expect(local.links).not.toContain('/jobs/a');
    expect(local.text).toContain('stalled');
  });
  it('uses an operation form for connected evaluations', () => {
    const remote = render('evaluate', 'remote');
    expect(remote.links.some(path => path?.startsWith('/ops/observe-evaluate?params='))).toBe(true);
    expect(remote.links).not.toContain('/connect');
  });
});
