// @vitest-environment jsdom
import { act, createElement as h } from 'react';
import { createRoot } from 'react-dom/client';
import { MantineProvider } from '@mantine/core';
import { describe, expect, it, vi } from 'vitest';
import type { WorkLoop } from '../api/types';
import { CapacityScenario } from './CapacityScenario';
import { scenario } from './resourcePlan';

const mock = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('../api/client', () => ({ post: mock.post }));
vi.mock('../api/backend', () => ({ mode: () => 'console' }));

describe('Connected capacity plan', () => {
  it('shares a single pool across ordered batches with different unit requirements', () => {
    const pool = { resource: 'GPU', unit: 'min', supply: 360, unavailable: 0, used: 0, committed: 0 };
    const doc = scenario([{ ...pool, perJob: 24 }], 20, 5, [12]);
    expect(doc.resources).toEqual([pool]);
    expect(doc.orders).toEqual([
      { id: 'A', quantity: 20, requirements: { GPU: 24 } },
      { id: 'B', quantity: 5, requirements: { GPU: 12 } },
    ]);
  });

  it('previews only on request, invalidates edited results and never falls back after failure', async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} unobserve() {} });
    const el = document.createElement('div');
    document.body.appendChild(el);
    const root = createRoot(el);
    const press = (label: string) => act(async () => {
      const button = Array.from(el.querySelectorAll('button')).find(b => b.textContent?.includes(label));
      expect(button).toBeDefined();
      button!.click();
    });
    try {
      await act(async () => root.render(h(MantineProvider, { children: h(CapacityScenario, {
        loops: [{ id: 't2', eligible: 26 } as WorkLoop],
      }) })));
      expect(mock.post).not.toHaveBeenCalled();
      mock.post.mockImplementationOnce(async (_path, req) => ({
        schema: req.schema, advisoryOnly: true, rows: req.resources,
        orders: [{ id: 'A', feasible: 11, remaining: 9, limiting: ['GPU'] }],
      }));
      await press('Preview capacity');
      expect(mock.post).toHaveBeenCalledWith('/api/capacity/preview', expect.objectContaining({
        orders: [expect.objectContaining({ quantity: 20 })],
      }));
      expect(el.textContent).toContain('11 fit');
      await press('Use implementation queue');
      expect(el.textContent).not.toContain('11 fit');
      await act(async () => el.querySelector<HTMLInputElement>('input[type=checkbox]')!.click());
      mock.post.mockRejectedValueOnce(new Error('Planning service unavailable'));
      await press('Preview capacity');
      expect(mock.post.mock.calls[1][1].orders.map((o: { quantity: number }) => o.quantity)).toEqual([26, 5]);
      expect(el.textContent).toContain('Planning service unavailable');
      expect(el.textContent).not.toContain('12 fit');
    } finally {
      await act(async () => root.unmount());
      el.remove();
    }
  });
});
