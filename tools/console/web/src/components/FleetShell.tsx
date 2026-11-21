// The fleet app shell as the console's chrome: bamr87.github.io's <fleet-shell>,
// vendored byte for byte in ../vendor/fleet-shell/ (its README is the host API).
//
// The element has no shadow root. React renders its children — the skip link,
// the header, the navigation, the one <main> and the footer — and the element
// fills the two empty slots (the drawer's menu button, the colour-mode switch),
// turns the Apps link into the control that opens its launcher dialog, and
// appends that dialog as its own last child. It never moves what React
// rendered, so the two share the subtree.
//
// What the console adds:
//   launcher data  the console's /api/apps document (fleet-launcher/v1), or
//                  the public snapshot of it, read through api() and handed
//                  over as `launcherData`: the element's own fetch would carry
//                  no console token and know nothing of a connected console;
//   launching      an app chosen in the dialog opens in the portal
//                  (/apps/<id>) through the router, unless the click asked for
//                  a new tab; the dialog's "full list" link is the Apps page;
//   colour mode    the shell owns it: data-theme on <html> (the choice) and
//                  data-bs-theme (what it resolves to), stored under `theme`
//                  and set before the first paint by its snippet (index.html).
//                  shellColorSchemeManager() makes Mantine follow it.
//   layout         how the console places the shell's regions (the navigation
//                  as a rail beside the page from 48rem, the shell's drawer
//                  below; the assistant docked at the side): FleetShell.module.css.
import { useEffect, useRef, type MouseEvent as ReactMouseEvent, type ReactNode, type Ref } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { ScrollArea, type MantineColorScheme, type MantineColorSchemeManager } from '@mantine/core';
import {
  DEFAULT_STORAGE_KEY, effectiveMode, safeStorage, writeStored,
  type FleetShell as FleetShellElement, type LauncherApp, type LauncherDocument,
} from '../vendor/fleet-shell/fleet-shell.js';
import { asset } from '../api/backend';
import { useApps } from '../api/hooks';
import { to } from '../lib/links';
import classes from './FleetShell.module.css';

declare module 'react' {
  namespace JSX {
    interface IntrinsicElements {
      'fleet-shell': React.DetailedHTMLProps<React.HTMLAttributes<FleetShellElement>, FleetShellElement> & {
        'launcher-src'?: string;
        'launcher-trigger'?: string;
        variant?: 'strip';
        labels?: string;
      };
    }
  }
}

const MODES: readonly MantineColorScheme[] = ['light', 'dark', 'auto'];
const isMode = (value: unknown): value is MantineColorScheme => MODES.includes(value as MantineColorScheme);
const root = () => document.documentElement;
const storageKey = () => root().getAttribute('data-color-mode-key') || DEFAULT_STORAGE_KEY;
const shellOnPage = () => document.querySelector<FleetShellElement>('fleet-shell[data-enhanced]');

/**
 * Mantine's colour scheme, kept by the shell. `get` reads the mode the shell's
 * pre-paint snippet put on <html>; `subscribe` follows the shell's switch (and,
 * on a page with no shell — a console page framed in a Desktop window — another
 * tab's choice); `set` hands a change to the shell, which applies, stores and
 * announces it. Mantine stores nothing of its own.
 */
export function shellColorSchemeManager(): MantineColorSchemeManager {
  let onShell: ((event: Event) => void) | null = null;
  let onStorage: ((event: StorageEvent) => void) | null = null;
  return {
    get: (fallback) => {
      const mode = root().getAttribute('data-theme');
      return isMode(mode) ? mode : fallback;
    },
    set: (value) => {
      if (root().getAttribute('data-theme') === value) return; // already the shell's choice
      const shell = shellOnPage();
      if (shell) {
        shell.mode = value;
        return;
      }
      // No shell on this page: do what its snippet does.
      let dark = false;
      try {
        dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      } catch {
        /* No matchMedia: the system reads as light. */
      }
      root().setAttribute('data-theme', value);
      root().setAttribute('data-bs-theme', effectiveMode(value, dark));
      writeStored(safeStorage(() => window.localStorage), storageKey(), value);
    },
    subscribe: (onUpdate) => {
      onShell = (event) => {
        const mode = (event as CustomEvent<{ mode?: string }>).detail?.mode;
        if (isMode(mode)) onUpdate(mode);
      };
      onStorage = (event) => {
        if (event.key === storageKey() && isMode(event.newValue) && !shellOnPage()) onUpdate(event.newValue);
      };
      document.addEventListener('fleet-shell:modechange', onShell);
      window.addEventListener('storage', onStorage);
      // The shell may have settled the mode before Mantine subscribed.
      const now = root().getAttribute('data-theme');
      if (isMode(now)) onUpdate(now);
    },
    unsubscribe: () => {
      if (onShell) document.removeEventListener('fleet-shell:modechange', onShell);
      if (onStorage) window.removeEventListener('storage', onStorage);
    },
    clear: () => undefined,
  };
}

/** Close the shell's launcher dialog, if it is open (the palette takes the keyboard). */
export function closeLauncher(): void {
  document.querySelector('fleet-shell')?.closeLauncher();
}

// A key pressed while the shell's launcher or drawer is open is the shell's: it
// closes them on Escape before the console's global keys see the event, so they
// are marked here, in the capture phase, while still open.
const shellKeys = new WeakSet<Event>();
if (typeof document !== 'undefined') {
  document.addEventListener('keydown', (event) => {
    if (document.querySelector('dialog[open], fleet-shell[data-drawer="open"]')) shellKeys.add(event);
  }, true);
}

/** True when the shell's launcher or drawer was open as this key went down. */
export const shellOwnsKey = (event: Event): boolean => shellKeys.has(event);

const modified = (e: MouseEvent | ReactMouseEvent) => e.button > 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey;

export function FleetShell({
  layout, brand, tools, nav, navFoot, aside, assistOpen, footer, mainRef, children,
}: {
  /** page: the navigation as a rail beside the page; desktop: the bashOS desktop fills the page, the navigation is the drawer only. */
  layout: 'page' | 'desktop';
  /** Inside the brand link home: the mark, then the name in `fleet-shell__brand-text`. */
  brand: ReactNode;
  /** The console's own header controls, before the shell's launcher and colour-mode switch. */
  tools: ReactNode;
  /** The console's navigation, in the shell's navigation region; it scrolls. */
  nav: ReactNode;
  /** Kept at the foot of the navigation. */
  navFoot: ReactNode;
  /** The docked assistant. */
  aside: ReactNode;
  assistOpen: boolean;
  footer: ReactNode;
  mainRef: Ref<HTMLElement>;
  children: ReactNode;
}) {
  const ref = useRef<FleetShellElement>(null);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const apps = useApps();

  // A page reached some other way (the palette, a key) closes the drawer it was not chosen from.
  useEffect(() => {
    ref.current?.toggleDrawer(false);
  }, [pathname]);

  useEffect(() => {
    // The console's document carries more than the launcher reads (viewports, repos, counts); the shell ignores the rest.
    if (ref.current && apps.data) ref.current.launcherData = apps.data as unknown as LauncherDocument;
  }, [apps.data]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    // Whether the click that chose an app asked for a new tab: the launch event does not say.
    let newTab = false;
    const onClick = (event: MouseEvent) => {
      newTab = modified(event);
      const full = (event.target as Element | null)?.closest?.('.fleet-shell__launcher-foot a');
      if (full && !newTab) {
        event.preventDefault();
        el.closeLauncher();
        navigate(to.apps());
      }
    };
    const onLaunch = (event: Event) => {
      const { app, target } = (event as CustomEvent<{ app?: LauncherApp; target: string | null }>).detail;
      if (!app || newTab) return; // the link opens the app's own address
      event.preventDefault();
      navigate(to.app(app.id, { target: target ?? undefined }));
    };
    el.addEventListener('click', onClick, true);
    el.addEventListener('fleet-shell:launch', onLaunch);
    return () => {
      el.removeEventListener('click', onClick, true);
      el.removeEventListener('fleet-shell:launch', onLaunch);
    };
  }, [navigate]);

  // Until the launcher document has arrived the Apps link is a link: open the Apps page in place.
  const openApps = (e: ReactMouseEvent<HTMLAnchorElement>) => {
    if (e.defaultPrevented || modified(e)) return;
    e.preventDefault();
    navigate(to.apps());
  };

  return (
    <fleet-shell ref={ref} className={classes.root} data-layout={layout} data-assist={assistOpen ? 'open' : 'closed'}>
      {/* The shell focuses <main> itself; the address keeps no #main-content. */}
      <a className="fleet-shell__skip" href="#main-content" onClick={(e) => e.preventDefault()}>Skip to main content</a>
      <header className="fleet-shell__header">
        <span className="fleet-shell__menu" />
        <Link className="fleet-shell__brand" to="/">{brand}</Link>
        <div className={`fleet-shell__tools ${classes.tools}`}>
          {tools}
          <a className="fleet-shell__launcher" href={asset('apps')} onClick={openApps}
            aria-current={pathname === to.apps() ? 'page' : undefined}>Apps</a>
          <span className="fleet-shell__mode" />
        </div>
        {/* After the tools, so Tab reaches the header's controls before the long list. */}
        <nav className={`fleet-shell__nav ${classes.nav}`} aria-label="Console" id="console-nav">
          <ScrollArea className={classes.tree} type="auto" offsetScrollbars="y">{nav}</ScrollArea>
          <div className={classes.foot}>{navFoot}</div>
        </nav>
      </header>
      <div className="fleet-shell__body">
        <main id="main-content" className={`fleet-shell__main ${classes.main}`} tabIndex={-1} ref={mainRef}>{children}</main>
        <aside id="console-assist" className={classes.assist} aria-label="Assistant" hidden={!assistOpen}>{aside}</aside>
      </div>
      <footer className="fleet-shell__footer" hidden={layout === 'desktop'}>{footer}</footer>
    </fleet-shell>
  );
}
