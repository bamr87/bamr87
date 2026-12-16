// The sidebar folded to a rail of icons: the same sections and pages in the
// same order, each page named by its tooltip and its accessible name instead
// of a visible label, each section's header reduced to the chevron that folds
// it. Whether the sidebar is a rail is a choice this browser remembers, like
// which sections are open (lib/prefs.ts).
import type { NavItem, NavSection } from '../nav';

export const RAIL_KEY = 'console_nav_rail';

/** A 39px-wide target round a 19px icon: the navbar's 10px padding either side and its 1px border take the rest. */
export const RAIL_WIDTH = 60;

/**
 * Whether the sidebar is drawn as a rail. Only where it sits beside the page
 * (the AppShell breakpoint, sm, and up): below that the sidebar is a
 * full-width drawer the burger opens, and icons there would only hide the
 * labels it has room for.
 */
export const railShown = (preferred: boolean, besidePage: boolean): boolean =>
  preferred && besidePage;

/** What a page's icon says on hover: its name, what it is for, and the number its dot stands for. */
export const itemTip = (item: NavItem, count?: { n: number; says: string }): string =>
  `${item.hint ? `${item.label} — ${item.hint}` : item.label}${count ? ` · ${count.n} ${count.says}` : ''}`;

/** What a section's chevron says on hover: which section it folds, and the key that goes there. */
export const sectionTip = (section: NavSection, index: number, open: boolean): string =>
  `${section.label} · ${section.items.length} pages · key ${index + 1}${open ? '' : ' · folded: click to show its pages'}`;
