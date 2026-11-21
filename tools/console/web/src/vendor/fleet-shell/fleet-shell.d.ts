/*! fleet-shell v0.1.0 | fleet-shell.d.ts | sha256:7cfa18d774202bbd211786d68e18cb53e0c8348e3fbe861254b4cc7958804970 | generated from shell/ in bamr87/bamr87.github.io: change the source, not this file */
// Types for fleet-shell.js, for a TypeScript host that imports or vendors it.

export declare const VERSION: string;

export type ColorMode = "light" | "dark" | "auto";
export type ResolvedMode = "light" | "dark";

export declare const MODES: readonly ColorMode[];
export declare const DEFAULT_STORAGE_KEY: string;

export declare function normalizeMode(value: unknown, fallback?: unknown): ColorMode;
export declare function resolveMode(options?: { stored?: string | null; fallback?: string | null; locked?: boolean }): ColorMode;
export declare function effectiveMode(mode: unknown, prefersDark?: boolean): ResolvedMode;

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}
export declare function safeStorage(get?: () => StorageLike | null | undefined): StorageLike | null;
export declare function readStored(storage: StorageLike | null, key: string): string | null;
export declare function writeStored(storage: StorageLike | null, key: string, value: string): boolean;
export declare function readModeConfig(get?: (attribute: string) => string | null): { fallback: ColorMode; key: string; locked: boolean };

/** One address an app answers at. `kind` is "live" or "local" in the hub's documents. */
export interface LauncherTarget {
  id: string;
  kind: string;
  label: string;
  url: string;
}

/** An app as the launcher dialog renders it. */
export interface LauncherApp {
  id: string;
  name: string;
  type: string;
  description: string;
  status: string;
  category: string;
  framework: string;
  repoUrl: string | null;
  targets: LauncherTarget[];
  /** The first target's address, or null when the app has none. */
  href: string | null;
}

/** A `fleet-launcher/v1` document, as `tools/dash apps json` in bamr87/bamr87 writes it. Only these keys are read. */
export interface LauncherDocument {
  schema: string;
  apps: Array<{
    id?: string;
    name?: string;
    type?: string | null;
    description?: string;
    status?: string | null;
    category?: string | null;
    framework?: string | null;
    url?: string | null;
    repo_url?: string | null;
    targets?: Array<{ id?: string; kind?: string; label?: string; url?: string }>;
    [key: string]: unknown;
  }>;
  [key: string]: unknown;
}

export declare const LAUNCHER_SCHEMA: string;
export declare const TYPE_LABELS: Record<string, string>;
export declare function safeUrl(value: unknown): string | null;
export declare function normalizeLauncher(doc: unknown): { schema: string; apps: LauncherApp[] };
export declare function displayUrl(url: string): string;
export declare function filterApps(apps: LauncherApp[], query: string): LauncherApp[];

export interface ShellFacts {
  skipFirst: boolean;
  skipHref: string | null;
  mainCount: number;
  mainId: string | null;
  header: boolean;
  footer: boolean;
  unlabelled?: string[];
}
export declare function auditShell(facts: ShellFacts): string[];

export declare const LABELS: Record<string, string>;
export declare function fill(template: string, values?: Record<string, unknown>): string;

export declare class FleetShell extends HTMLElement {
  /** The chosen colour mode. Setting it applies, stores and announces it. */
  mode: ColorMode;
  /** Text overrides, merged over LABELS. */
  labels: Record<string, string>;
  /** A launcher document handed over directly; when set, `launcher-src` is not fetched. */
  launcherData: LauncherDocument | null;
  openLauncher(trigger?: Element | null): boolean;
  closeLauncher(): void;
  toggleDrawer(force?: boolean): boolean;
  facts(): ShellFacts;
  audit(): string[];
  refresh(): void;
}

export interface FleetShellEventMap {
  "fleet-shell:ready": CustomEvent<{ version: string }>;
  "fleet-shell:modechange": CustomEvent<{ mode: ColorMode; resolved: ResolvedMode }>;
  "fleet-shell:drawer": CustomEvent<{ open: boolean }>;
  "fleet-shell:launcher-open": CustomEvent<Record<string, never>>;
  "fleet-shell:launcher-close": CustomEvent<Record<string, never>>;
  "fleet-shell:launcher-error": CustomEvent<{ error: string }>;
  /** Cancelable: call preventDefault() to open the app your own way. */
  "fleet-shell:launch": CustomEvent<{ app: LauncherApp | undefined; target: string | null; url: string }>;
}

declare global {
  interface HTMLElementTagNameMap {
    "fleet-shell": FleetShell;
  }
  interface HTMLElementEventMap extends FleetShellEventMap {}
}
