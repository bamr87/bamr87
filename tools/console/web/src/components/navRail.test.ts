// The rail shows a page as its icon alone, so the rules here are the ones that
// keep a bare icon findable: every page has an icon and a name to put in its
// tooltip, every section a distinct name for its chevron, and the rail never
// replaces the drawer's labels on a phone.
import { describe, expect, it } from 'vitest';
import { FLAT, NAV } from '../nav';
import { itemTip, railShown, sectionTip } from './navRail';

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

describe('a page in the rail is its icon', () => {
  it('every page has an icon and a name', () => {
    const bare = FLAT.filter(
      (item) => typeof item.icon !== 'object' && typeof item.icon !== 'function'
    ).map((item) => item.label);
    expect(bare).toEqual([]);
    expect(FLAT.filter((item) => !item.label.trim())).toEqual([]);
  });

  it('every page name is unique, so a tooltip tells two icons apart', () => {
    const names = FLAT.map((item) => item.label);
    expect(names.filter((name, i) => names.indexOf(name) !== i)).toEqual([]);
  });

  it('the tooltip names the page first, then what it is for', () => {
    const home = FLAT[0];
    expect(itemTip(home).startsWith(home.label)).toBe(true);
    expect(itemTip({ ...home, hint: undefined })).toBe(home.label);
  });

  it('the tooltip says the number the rail shows only as a dot', () => {
    const page = { ...FLAT[0], label: 'Inbox', hint: undefined };
    expect(itemTip(page, { n: 31, says: 'flagged items' })).toBe('Inbox · 31 flagged items');
  });
});

describe('a section in the rail is its chevron', () => {
  it('every section that folds has a distinct name', () => {
    const folding = NAV.filter((s) => s.items.length > 1).map((s) => s.label);
    expect(new Set(folding).size).toBe(folding.length);
  });

  it('the chevron names its section and the key that goes there, and says when it is folded', () => {
    const fleet = NAV.findIndex((s) => s.label === 'Fleet');
    expect(sectionTip(NAV[fleet], fleet, true)).toBe(
      `Fleet · ${NAV[fleet].items.length} pages · key ${fleet + 1}`
    );
    expect(sectionTip(NAV[fleet], fleet, false)).toContain('folded');
  });
});
