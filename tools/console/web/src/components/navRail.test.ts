// ADR 0031's rules for the sidebar's two forms. In the rail a section is one
// icon and its pages are named only in its flyout, so a bare icon has to stay
// findable: every section has an icon of its own, none of them a page's, and
// every page a unique name. The rail never replaces the drawer's labels on a
// phone. And the one button over the sections always says what it will do.
import { describe, expect, it } from 'vitest';
import { FLAT, NAV } from '../nav';
import {
  FOLDABLE,
  HOVER_CLOSE_MS,
  HOVER_OPEN_MS,
  foldState,
  hasSectionIcon,
  itemTip,
  railShown,
  sectionIcon,
  sectionName,
  showAllLabel,
  showAllNext,
} from './navRail';

describe('railShown', () => {
  it('is the person’s choice where the sidebar sits beside the page', () => {
    expect(railShown(true, true)).toBe(true);
    expect(railShown(false, true)).toBe(false);
  });

  it('never shrinks the phone’s drawer to icons', () => {
    expect(railShown(true, false)).toBe(false);
    expect(railShown(false, false)).toBe(false);
  });
});

describe('a section in the rail is one icon', () => {
  it('every section that folds has an icon of its own', () => {
    expect(NAV.filter((s) => s.items.length > 1 && !hasSectionIcon(s)).map((s) => s.label)).toEqual(
      []
    );
  });

  it('no two sections share an icon, and no folding section’s icon is a page’s', () => {
    const sections = NAV.map(sectionIcon);
    expect(new Set(sections).size).toBe(sections.length);
    const pages = new Set(FLAT.map((item) => item.icon));
    const folding = NAV.filter((s) => s.items.length > 1);
    expect(folding.filter((s) => pages.has(sectionIcon(s))).map((s) => s.label)).toEqual([]);
  });

  it('a section of one page shows that page’s icon', () => {
    for (const s of NAV.filter((x) => x.items.length === 1))
      expect(sectionIcon(s)).toBe(s.items[0].icon);
  });

  it('nine sections at most, so keys 1–9 reach every one (ADR 0031, decision 3)', () => {
    expect(NAV.length).toBeLessThanOrEqual(9);
    expect(new Set(NAV.map((s) => s.label)).size).toBe(NAV.length);
  });

  it('its name says the section, whether the page is in it, and what needs attention', () => {
    expect(sectionName('Fleet', false, 0)).toBe('Fleet');
    expect(sectionName('Fleet', true, 0)).toBe('Fleet, current section');
    expect(sectionName('Fleet', true, 82)).toBe('Fleet, current section, 82 need attention');
  });

  it('hover waits before opening and grants grace on leaving (300–500ms)', () => {
    expect(HOVER_OPEN_MS).toBeGreaterThanOrEqual(300);
    expect(HOVER_OPEN_MS).toBeLessThanOrEqual(500);
    expect(HOVER_CLOSE_MS).toBeGreaterThanOrEqual(500);
  });
});

describe('a page is named wherever its icon stands alone', () => {
  it('every page has an icon and a unique name', () => {
    expect(FLAT.filter((item) => !item.icon || !item.label.trim()).map((item) => item.to)).toEqual(
      []
    );
    const names = FLAT.map((item) => item.label);
    expect(names.filter((name, i) => names.indexOf(name) !== i)).toEqual([]);
  });

  it('the tooltip names the page first, then what it is for, then its number', () => {
    const home = FLAT[0];
    expect(itemTip(home).startsWith(home.label)).toBe(true);
    expect(itemTip({ ...home, hint: undefined })).toBe(home.label);
    const inbox = { ...home, label: 'Inbox', hint: undefined };
    expect(itemTip(inbox, { n: 31, says: 'flagged items' })).toBe('Inbox · 31 flagged items');
  });
});

describe('Show all sections / Hide all sections', () => {
  it('folding sections are every section of more than one page', () => {
    expect(FOLDABLE.length).toBe(NAV.filter((s) => s.items.length > 1).length);
    expect(FOLDABLE).not.toContain('Overview');
  });

  it('reads “Show all sections” while any section is folded, and opens every one', () => {
    for (const open of [[], [FOLDABLE[0]], FOLDABLE.slice(1)]) {
      expect(showAllLabel(open)).toBe('Show all sections');
      expect(showAllNext(open)).toEqual(FOLDABLE);
    }
  });

  it('reads “Hide all sections” when every one is open, and folds them all', () => {
    expect(showAllLabel([...FOLDABLE])).toBe('Hide all sections');
    expect(showAllNext([...FOLDABLE])).toEqual([]);
  });

  it('a one-page section in a saved list (an old choice) changes nothing', () => {
    expect(foldState(['Overview'])).toEqual({ allOpen: false, allFolded: true });
    expect(foldState([...FOLDABLE, 'Overview'])).toEqual({ allOpen: true, allFolded: false });
  });
});
