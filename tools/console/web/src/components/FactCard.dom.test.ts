// @vitest-environment jsdom
// FactCard.tsx: a card opens on hover, says which target it describes, and closes on Escape without the
// console's own keys hearing it (there Escape leaves the page). A touch opens nothing: a tap follows the link.
import { MantineProvider } from '@mantine/core';
import { act, createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { FactCard, Facts } from './FactCard';

let root: Root;
const target = () => document.querySelector('a')!;
const card = () => document.querySelector('[role="tooltip"]');
const enter = (pointerType: string) =>
  act(async () => {
    const e = new MouseEvent('pointerover', { bubbles: true });
    Object.defineProperty(e, 'pointerType', { value: pointerType });
    target().dispatchEvent(e);
    await vi.advanceTimersByTimeAsync(400);
  });

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  }));
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  );
  root = createRoot(document.body.appendChild(document.createElement('div')));
  const facts = createElement(Facts, { rows: [{ label: 'Branch', value: 'fix/x' }] });
  await act(async () =>
    root.render(
      createElement(
        MantineProvider,
        { env: 'test' },
        createElement(FactCard, {
          card: facts,
          children: (t) => createElement('a', { href: '#s', ...t }, 'a session'),
        })
      )
    )
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('opens under a mouse and describes its target', async () => {
  await enter('mouse');
  expect(card()?.textContent).toContain('fix/x');
  expect(target().getAttribute('aria-describedby')).toBe(card()!.id);
});

it('stays shut under a touch', async () => {
  await enter('touch');
  expect(card()).toBeNull();
});

it('keeps Escape to itself while it is open', async () => {
  const page = vi.fn();
  window.addEventListener('keydown', page);
  const escape = () =>
    act(async () => {
      target().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await vi.advanceTimersByTimeAsync(400);
    });
  await enter('mouse');
  await escape();
  expect(card()).toBeNull();
  expect(page).not.toHaveBeenCalled();
  await escape();
  expect(page).toHaveBeenCalledOnce();
  window.removeEventListener('keydown', page);
});
