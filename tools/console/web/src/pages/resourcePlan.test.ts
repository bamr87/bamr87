// @vitest-environment jsdom
import { act, createElement as h } from 'react';
import { createRoot } from 'react-dom/client';
import { MantineProvider } from '@mantine/core';
import { describe, expect, it, vi } from 'vitest';
import type { WorkLoop } from '../api/types';
import { ResourceLedger } from './ResourceLedger';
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

  it('records only by request and replays a pinned billing reading without sending supply', async () => {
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
      mock.post.mockReset();
      await act(async () => root.render(h(MantineProvider, { children: h(ResourceLedger, { eligible: 7 }) })));
      expect(mock.post).not.toHaveBeenCalled();
      const row = { resource: 'actions.billed', entry: 52, unit: 'min', label: 'Billed', value: 80,
        supply: 100, stale: true, quality: 'reported', observed: '2026-12-19' };
      mock.post.mockResolvedValueOnce({ resources: [row], entries: [row] });
      await press('Record readings');
      expect(mock.post).toHaveBeenCalledWith('/api/capacity/record', {});
      expect(el.textContent).toContain('Historical');
      await press('Plan #52');
      await press('Use implementation queue');
      const input = el.querySelectorAll('input')[1];
      await act(async () => {
        Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')!.set!.call(input, '5');
        input.dispatchEvent(new window.Event('input', { bubbles: true }));
      });
      mock.post.mockResolvedValueOnce({ advisoryOnly: true, entry: 52, stale: true,
        rows: [{ ...row, shortfall: 15 }], orders: [{ feasible: 4, remaining: 3 }] });
      await press('Replay plan');
      expect(mock.post).toHaveBeenLastCalledWith('/api/capacity/replay', { entry: 52, quantity: 7, perJob: 5 });
      expect(el.textContent).toContain('4 fit · 3 deferred');
      mock.post.mockRejectedValueOnce(new Error('Ledger unavailable'));
      await press('Record readings');
      expect(el.textContent).not.toContain('4 fit');
      expect(el.textContent).toContain('Ledger unavailable');
    } finally {
      mock.post.mockReset();
      await act(async () => root.unmount());
      el.remove();
    }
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
