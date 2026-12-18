// The sidebar (ADR 0031, decisions 4 and 5), in two forms.
//
// Labelled: nine sections that fold, so the page you are on is always in view
// however long the list grows. The section holding the current page opens
// itself; the rest stay as you left them; one button over them shows or hides
// every section at once. A number beside a page is live — what needs attention
// there — and a folded section sums its own.
//
// Rail: nothing folds. Each section is one icon of its own; click, Enter or
// Space (or a hover that lingers) opens a flyout beside the rail naming the
// section's pages — the same links as the labelled sidebar. It is a disclosure
// over a list of links inside the nav landmark, never role="menu"; Escape or
// focus leaving closes it. A section of one page is that page's link.
import { useEffect, useId, useRef, useState, type FocusEvent, type KeyboardEvent } from 'react';
import { Link } from 'react-router';
import {
  Badge,
  Box,
  Collapse,
  Group,
  Indicator,
  NavLink,
  Popover,
  Stack,
  Text,
  Tooltip,
  UnstyledButton,
  VisuallyHidden,
} from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { IconChevronRight, IconChevronsDown, IconChevronsUp } from '@tabler/icons-react';
import { useJobs, useStateDoc } from '../api/hooks';
import { readPref, writePref } from '../lib/prefs';
import { FLAT, NAV, type NavItem, type NavSection } from '../nav';
import { to } from '../lib/links';
import { toneColor, type Tone } from '../theme';
import {
  HOVER_CLOSE_MS,
  HOVER_OPEN_MS,
  foldState,
  itemTip,
  sectionIcon,
  sectionName,
  showAllLabel,
  showAllNext,
} from './navRail';
import u from '../styles/utils.module.css';
import classes from './ShellNav.module.css';

const OPEN_KEY = 'console_nav_open';

interface Count { n: number; tone: Tone; says: string }

/** What needs attention, per page, from the documents the shell already holds. */
function useCounts(): Record<string, Count> {
  const state = useStateDoc();
  const jobs = useJobs();
  const out: Record<string, Count> = {};
  const add = (path: string, n: number, tone: Tone, says: string) => {
    if (n > 0) out[path] = { n, tone, says };
  };
  const attention = state.data?.harnesses?.totals?.attention ?? state.data?.harnesses?.attention?.length ?? 0;
  add(to.overview(), Number(attention), 'warn', 'attention items');
  add(to.inbox(), state.data?.triage?.inbox_total ?? state.data?.triage?.inbox?.length ?? 0, 'warn', 'flagged items');
  add(to.health(), (state.data?.health?.trip_wires ?? []).filter((w) => w.tripped).length, 'crit', 'trip wires tripped');
  add(to.jobs(), (jobs.data ?? []).filter((j) => j.status === 'running' || j.status === 'queued').length, 'info', 'jobs running');
  return out;
}

const toneOf = (count: Count) => (count.tone === 'info' ? 'var(--accent)' : toneColor[count.tone]);

function CountBadge({ count }: { count: Count }) {
  return (
    <Badge size="xs" variant="light" c="var(--ink)" color={toneOf(count)}>
      {count.n}<VisuallyHidden> {count.says}</VisuallyHidden>
    </Badge>
  );
}

/** A page as a labelled link: in the labelled sidebar, and in a rail flyout. */
function Item({
  item,
  active,
  count,
  keyHint,
  onFollow,
}: {
  item: NavItem;
  active: boolean;
  count?: Count;
  keyHint?: number;
  onFollow?: () => void;
}) {
  const Ico = item.icon;
  return (
    <NavLink
      component={Link}
      to={item.to}
      label={item.label}
      active={active}
      aria-current={active ? 'page' : undefined}
      leftSection={<Ico size={17} stroke={1.6} />}
      title={item.hint}
      onClick={onFollow}
      rightSection={
        count || keyHint ? (
          <Group gap={6} wrap="nowrap">
            {count ? <CountBadge count={count} /> : null}
            {keyHint ? (
              <Text size="xs" c="dimmed" ff="monospace">
                {keyHint}
              </Text>
            ) : null}
          </Group>
        ) : undefined
      }
    />
  );
}

function Section({ section, index, open, onToggle, activeItem, counts }: {
  section: NavSection; index: number; open: boolean; onToggle: () => void; activeItem?: NavItem; counts: Record<string, Count>;
}) {
  const id = useId();
  const inside = section.items.map((it) => counts[it.to]).filter((c): c is Count => Boolean(c));
  const sum = inside.reduce((n, c) => n + c.n, 0);
  return (
    <Box mb={2}>
      <UnstyledButton className={classes.section} onClick={onToggle} aria-expanded={open} aria-controls={id}>
        <IconChevronRight size={13} className={classes.chevron} />
        <Text size="xs" fw={700} tt="uppercase" lts={0.6} span>{section.label}</Text>
        <Box className={u.flexFill} />
        {!open && sum ? <CountBadge count={{ n: sum, tone: inside[0].tone, says: `in ${section.label}` }} /> : null}
        <Text size="xs" ff="monospace" span>{index + 1}</Text>
      </UnstyledButton>
      <Collapse expanded={open} transitionDuration={120} id={id}>
        {section.items.map((item) => <Item key={item.to} item={item} active={item === activeItem} count={counts[item.to]} />)}
      </Collapse>
    </Box>
  );
}

/** The one button over the sections: it says what it will do, and does it to every section. */
function ShowAll({ open, onChange }: { open: string[]; onChange: (next: string[]) => void }) {
  const { allOpen } = foldState(open);
  const Ico = allOpen ? IconChevronsUp : IconChevronsDown;
  return (
    <UnstyledButton
      className={classes.showAll}
      onClick={() => onChange(showAllNext(open))}
      aria-expanded={allOpen}
      data-testid="nav-show-all"
    >
      <Ico size={13} />
      <Text size="xs" span>
        {showAllLabel(open)}
      </Text>
    </UnstyledButton>
  );
}

/** A one-page section in the rail: that page's link, named by its tooltip (hover and focus) and its accessible name. */
function RailLink({ item, active, count }: { item: NavItem; active: boolean; count?: Count }) {
  const Ico = item.icon;
  return (
    <Tooltip
      label={itemTip(item, count)}
      position="right"
      events={{ hover: true, focus: true, touch: false }}
    >
      <UnstyledButton
        component={Link}
        to={item.to}
        className={classes.railItem}
        data-current={active || undefined}
        aria-current={active ? 'page' : undefined}
        aria-label={count ? `${item.label}, ${count.n} ${count.says}` : item.label}
      >
        <Indicator disabled={!count} color={count ? toneOf(count) : undefined} size={8} offset={1}>
          <Ico size={20} stroke={1.6} />
        </Indicator>
      </UnstyledButton>
    </Tooltip>
  );
}

type Fly = { label: string; by: 'hover' | 'click' } | null;

/** A section in the rail: its icon is a disclosure button; its flyout lists the section's pages as links. */
function RailSection({
  section,
  index,
  activeItem,
  counts,
  fly,
  setFly,
  canHover,
}: {
  section: NavSection;
  index: number;
  activeItem?: NavItem;
  counts: Record<string, Count>;
  fly: Fly;
  setFly: (next: Fly | ((now: Fly) => Fly)) => void;
  canHover: boolean;
}) {
  const base = useId();
  const button = useRef<HTMLButtonElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const open = fly?.label === section.label;
  const here = activeItem !== undefined && section.items.includes(activeItem);
  const inside = section.items.map((it) => counts[it.to]).filter((c): c is Count => Boolean(c));
  const sum = inside.reduce((n, c) => n + c.n, 0);
  const Ico = sectionIcon(section);
  const later = (fn: () => void, ms: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(fn, ms);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const close = (focusButton = false) => {
    window.clearTimeout(timer.current);
    setFly((now) => (now?.label === section.label ? null : now));
    if (focusButton) button.current?.focus();
  };
  // Hover is an addition: it waits before opening and grants grace on leaving, and a flyout opened
  // by a click stays until it is closed on purpose.
  const hoverIn = () => {
    if (canHover && !open)
      later(
        () => setFly((now) => (now?.by === 'click' ? now : { label: section.label, by: 'hover' })),
        HOVER_OPEN_MS
      );
    else window.clearTimeout(timer.current);
  };
  const hoverOut = () => {
    if (!canHover) return;
    later(
      () => setFly((now) => (now?.label === section.label && now.by === 'hover' ? null : now)),
      HOVER_CLOSE_MS
    );
  };
  const onClick = () => {
    window.clearTimeout(timer.current);
    setFly((now) =>
      now?.label === section.label && now.by === 'click'
        ? null
        : { label: section.label, by: 'click' }
    );
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape' && open) {
      e.stopPropagation();
      close(true);
    }
  };
  const onBlur = (e: FocusEvent<HTMLDivElement>) => {
    if (open && !e.currentTarget.contains(e.relatedTarget as Node | null)) close();
  };
  const headingId = `${base}-heading`;
  // Mantine names the dropdown only when it adds its own dialog roles, which a nav flyout must not carry.
  const flyoutId = `${base}-flyout`;
  return (
    <div onKeyDown={onKeyDown} onBlur={onBlur} onMouseEnter={hoverIn} onMouseLeave={hoverOut}>
      <Popover
        opened={open}
        onChange={(next) => {
          if (!next) close();
        }}
        position="right-start"
        offset={10}
        withinPortal={false}
        floatingStrategy="fixed"
        withRoles={false}
        closeOnEscape={false}
        returnFocus={false}
        trapFocus={false}
        width={260}
        shadow="md"
        radius="md"
      >
        <Popover.Target>
          <Tooltip
            label={`${section.label} · key ${index + 1}`}
            position="right"
            disabled={open}
            events={{ hover: false, focus: true, touch: false }}
          >
            <UnstyledButton
              ref={button}
              className={classes.railItem}
              data-current={here || undefined}
              data-open={open || undefined}
              aria-expanded={open}
              aria-controls={flyoutId}
              aria-label={sectionName(section.label, here, sum)}
              onClick={onClick}
            >
              <Indicator
                disabled={!sum}
                color={sum ? toneOf(inside[0]) : undefined}
                size={8}
                offset={1}
              >
                <Ico size={20} stroke={1.6} />
              </Indicator>
            </UnstyledButton>
          </Tooltip>
        </Popover.Target>
        <Popover.Dropdown p={6} className={classes.flyout} id={flyoutId}>
          <Group justify="space-between" wrap="nowrap" px={10} pt={4} pb={6}>
            <Text id={headingId} size="xs" fw={700} tt="uppercase" lts={0.6} c="dimmed">
              {section.label}
            </Text>
            <Text size="xs" c="dimmed" ff="monospace" aria-hidden>
              {index + 1}
            </Text>
          </Group>
          <ul className={classes.flyList} aria-labelledby={headingId}>
            {section.items.map((item) => (
              <li key={item.to}>
                <Item
                  item={item}
                  active={item === activeItem}
                  count={counts[item.to]}
                  onFollow={() => close()}
                />
              </li>
            ))}
          </ul>
        </Popover.Dropdown>
      </Popover>
    </div>
  );
}

/** The rail: one entry per section, in the sidebar's order; one flyout open at a time. */
function RailNav({ activeItem, counts }: { activeItem?: NavItem; counts: Record<string, Count> }) {
  const [fly, setFly] = useState<Fly>(null);
  // Hover opens a flyout only where the pointer can hover and is precise; touch and pens click.
  const canHover =
    useMediaQuery('(hover: hover) and (pointer: fine)', false, {
      getInitialValueInEffect: false,
    }) ?? false;
  // Arriving on another page closes whatever was open.
  useEffect(() => setFly(null), [activeItem]);
  return (
    <Stack gap={4}>
      {NAV.map((section, si) =>
        section.items.length === 1 ? (
          <RailLink
            key={section.label}
            item={section.items[0]}
            active={section.items[0] === activeItem}
            count={counts[section.items[0].to]}
          />
        ) : (
          <RailSection
            key={section.label}
            section={section}
            index={si}
            activeItem={activeItem}
            counts={counts}
            fly={fly}
            setFly={setFly}
            canHover={canHover}
          />
        )
      )}
    </Stack>
  );
}

export function ShellNav({ active, rail = false }: { active: number; rail?: boolean }) {
  const counts = useCounts();
  const activeItem = FLAT[active];
  const home = NAV.find((s) => activeItem && s.items.includes(activeItem))?.label;
  const [open, setOpen] = useState<string[]>(() => {
    const saved = readPref<string[]>(OPEN_KEY, []);
    return home && !saved.includes(home) ? [...saved, home] : saved;
  });
  const save = (next: string[]) => {
    setOpen(next);
    writePref(OPEN_KEY, next);
  };
  // Arriving in a folded section opens it. Folding the current section by hand
  // stays folded: this runs when the section changes, not when `open` does.
  useEffect(() => {
    if (home) setOpen((now) => {
      if (now.includes(home)) return now;
      const next = [...now, home];
      writePref(OPEN_KEY, next);
      return next;
    });
  }, [home]);
  // Bring the current page into view, after its section has finished unfolding.
  useEffect(() => {
    const t = window.setTimeout(() => document.querySelector('nav a[aria-current="page"]')?.scrollIntoView({ block: 'nearest' }), 160);
    return () => window.clearTimeout(t);
  }, [active, rail]);

  if (rail) return <RailNav activeItem={activeItem} counts={counts} />;
  return (
    <>
      <ShowAll open={open} onChange={save} />
      {NAV.map((section, si) => (
        // A section of one page is that page: there is nothing to fold.
        section.items.length === 1 ? (
          <Box key={section.label} mb={2}>
            <Item item={section.items[0]} active={section.items[0] === activeItem} count={counts[section.items[0].to]} keyHint={si + 1} />
          </Box>
        ) : (
          <Section key={section.label} section={section} index={si} open={open.includes(section.label)} activeItem={activeItem} counts={counts}
            onToggle={() => save(open.includes(section.label) ? open.filter((l) => l !== section.label) : [...open, section.label])} />
        )
      ))}
    </>
  );
}
