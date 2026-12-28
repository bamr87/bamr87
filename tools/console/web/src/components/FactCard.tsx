// A card of facts about the thing under the pointer or the keyboard focus. It opens after a short rest of
// the mouse and at once on keyboard focus, stays while the pointer is on it, and closes on Escape
// (WCAG 1.4.13). It holds no control: whatever can be opened is on the page its target links to, which is
// also where a tap goes, since a touch screen has no hover.
import { Popover, Text } from '@mantine/core';
import {
  useEffect,
  useId,
  useRef,
  useState,
  type FocusEvent,
  type PointerEvent,
  type ReactElement,
  type ReactNode,
} from 'react';
import classes from './FactCard.module.css';

export interface Fact {
  label: string;
  value: string;
  mono?: boolean;
}

const OPEN_MS = 180;
const CLOSE_MS = 140;
// Beside its target, where a tall card has the window's whole height; under it on a narrow page. Always inside the window.
const PLACE = {
  flip: {
    fallbackPlacements: ['left-start', 'bottom-start', 'top-start'] as (
      'left-start' | 'bottom-start' | 'top-start'
    )[],
  },
  shift: { padding: 8, crossAxis: true },
};
/** A value this short shares its line with the next fact. */
const SHORT = 12;

/** What the target spreads on itself. */
export interface CardTarget {
  'aria-describedby'?: string;
  onPointerEnter: (e: PointerEvent) => void;
  onPointerLeave: () => void;
  onFocus: (e: FocusEvent<HTMLElement>) => void;
  onBlur: () => void;
}

export function FactCard({
  card,
  children,
}: {
  card: ReactNode;
  children: (target: CardTarget) => ReactElement;
}) {
  const [opened, setOpened] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const id = useId();
  const set = (open: boolean, ms: number) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setOpened(open), ms);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!opened) return undefined;
    // Before the console's own keys: there Escape goes back a page (GlobalKeys), here it only closes the card.
    const close = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      e.preventDefault();
      setOpened(false);
    };
    window.addEventListener('keydown', close, true);
    return () => window.removeEventListener('keydown', close, true);
  }, [opened]);

  return (
    <Popover
      opened={opened}
      onChange={setOpened}
      withRoles={false}
      closeOnEscape={false}
      trapFocus={false}
      returnFocus={false}
      position="right-start"
      middlewares={PLACE}
      width={420}
      shadow="md"
      withinPortal
    >
      <Popover.Target>
        {children({
          'aria-describedby': opened ? id : undefined,
          onPointerEnter: (e) => {
            if (e.pointerType !== 'touch') set(true, OPEN_MS);
          },
          onPointerLeave: () => set(false, CLOSE_MS),
          onFocus: (e) => {
            if (e.currentTarget.matches(':focus-visible')) set(true, 0);
          },
          onBlur: () => set(false, 0),
        })}
      </Popover.Target>
      <Popover.Dropdown
        id={id}
        role="tooltip"
        className={classes.card}
        onPointerEnter={() => clearTimeout(timer.current)}
        onPointerLeave={() => set(false, CLOSE_MS)}
      >
        {card}
      </Popover.Dropdown>
    </Popover>
  );
}

/** Facts as a definition list; `wide` lays them in as many columns as the page has room for. */
export function Facts({ rows, wide }: { rows: Fact[]; wide?: boolean }) {
  return (
    <dl className={wide ? classes.wide : classes.facts}>
      {rows.map((f) => (
        <div
          key={f.label}
          className={classes.fact}
          data-short={f.value.length <= SHORT || undefined}
        >
          <dt>{f.label}</dt>
          <dd data-mono={f.mono || undefined}>{f.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The card's heading: what it is called, with the short id muted beside it. */
export function CardTitle({ title, id }: { title: string; id: string }) {
  return (
    <Text component="div" size="sm" fw={600} mb={6} className={classes.title}>
      {title}{' '}
      <Text span size="xs" c="dimmed" ff="monospace">
        {id}
      </Text>
    </Text>
  );
}
