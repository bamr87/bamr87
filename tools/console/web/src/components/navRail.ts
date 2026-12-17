// The sidebar's two forms and their rules (ADR 0031, decisions 4 and 5).
// Labelled, its sections fold, and one button shows or hides every section at
// once. As a rail, nothing folds: each section is one icon of its own, and its
// pages open in a flyout beside the rail — a disclosure over a list of links,
// never role="menu" (W3C APG disclosure navigation). A section of one page is
// that page's link. Whether the sidebar is a rail is a choice this browser
// remembers, like which sections are open (lib/prefs.ts).
import {
  IconAdjustmentsHorizontal,
  IconBooks,
  IconBrain,
  IconReportMoney,
  IconRocket,
  IconStack2,
  IconTelescope,
  IconUserCircle,
  type Icon,
} from '@tabler/icons-react';
import { NAV, type NavItem, type NavSection } from '../nav';

export const RAIL_KEY = 'console_nav_rail';

/** A 39px-wide target round a 20px icon: the navbar's 10px padding either side and its 1px border take the rest. */
export const RAIL_WIDTH = 60;

/** Hover opens a flyout only after this long, and leaving keeps it this long (NN/g, Baymard: 300–500ms). */
export const HOVER_OPEN_MS = 300;
export const HOVER_CLOSE_MS = 500;

/**
 * Whether the sidebar is drawn as a rail. Only where it sits beside the page
 * (the AppShell breakpoint, sm, and up): below that the sidebar is a
 * full-width drawer the burger opens, and icons there would only hide the
 * labels it has room for.
 */
export const railShown = (preferred: boolean, besidePage: boolean): boolean =>
  preferred && besidePage;

/** Each folding section's icon in the rail: one no page uses, so a section never reads as one of its pages. */
const SECTION_ICONS: Record<string, Icon> = {
  Profile: IconUserCircle,
  Fleet: IconStack2,
  Harnesses: IconBrain,
  Spend: IconReportMoney,
  Observe: IconTelescope,
  Content: IconBooks,
  Operate: IconRocket,
  Settings: IconAdjustmentsHorizontal,
};

/** A section's icon in the rail; a section of one page is that page, and shows the page's icon. */
export const sectionIcon = (section: NavSection): Icon =>
  (section.items.length === 1 ? undefined : SECTION_ICONS[section.label]) ?? section.items[0].icon;

/** Whether a section has an icon of its own (a test holds every folding section to it). */
export const hasSectionIcon = (section: NavSection): boolean => section.label in SECTION_ICONS;

/** What a page's icon says on hover: its name, what it is for, and the number its dot stands for. */
export const itemTip = (item: NavItem, count?: { n: number; says: string }): string =>
  `${item.hint ? `${item.label} — ${item.hint}` : item.label}${count ? ` · ${count.n} ${count.says}` : ''}`;

/** A section icon's accessible name: the section, whether the current page is in it, and what needs attention there. */
export const sectionName = (label: string, current: boolean, attention: number): string =>
  [label, current ? 'current section' : '', attention ? `${attention} need attention` : '']
    .filter(Boolean)
    .join(', ');

/** The sections that fold: a section of one page is that page, with nothing to fold. */
export const FOLDABLE: string[] = NAV.filter((s) => s.items.length > 1).map((s) => s.label);

/** Whether every folding section is open, and whether every one is folded. */
export const foldState = (open: string[]): { allOpen: boolean; allFolded: boolean } => ({
  allOpen: FOLDABLE.every((label) => open.includes(label)),
  allFolded: !FOLDABLE.some((label) => open.includes(label)),
});

/** The one button over the sections: it says what it will do (GOV.UK's accordion). */
export const showAllLabel = (open: string[]): string =>
  foldState(open).allOpen ? 'Hide all sections' : 'Show all sections';

/** What the button leaves open: every folding section, or none. */
export const showAllNext = (open: string[]): string[] =>
  foldState(open).allOpen ? [] : [...FOLDABLE];
