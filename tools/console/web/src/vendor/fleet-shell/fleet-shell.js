/*! fleet-shell v0.1.0 | fleet-shell.js | sha256:a6abac9cfde4be98a4e90898297f338b66c4a89bde43e0f9d99282916eb296de | generated from shell/ in bamr87/bamr87.github.io: change the source, not this file */
/*
 * <fleet-shell>: the fleet app shell as one custom element with no
 * dependencies. It enhances markup the page already contains (the skip link,
 * the header, the navigation, <main>, the footer all work without it) and
 * adds what needs JavaScript: the colour-mode switch, the mobile drawer and
 * the launcher dialog. It has no shadow root; the page's content stays in the
 * page. Host API: shell/README.md.
 *
 * The first half of this file is plain logic with no DOM in it, exported so a
 * host and the tests (node --test shell/test/) can use it directly.
 */

export const VERSION = "0.1.0";

// ---------------------------------------------------------------------------
// Colour mode (UPS-FE-06)
// ---------------------------------------------------------------------------

export const MODES = ["light", "dark", "auto"];
export const DEFAULT_STORAGE_KEY = "theme";

/** `value` if it is a mode, else `fallback` if that is one, else "auto". */
export function normalizeMode(value, fallback = "auto") {
  if (MODES.includes(value)) return value;
  return MODES.includes(fallback) ? fallback : "auto";
}

/**
 * The mode a page starts in: the visitor's stored choice, else the configured
 * default. A lock pins the default; a locked "auto" is read as dark, as the
 * zer0-mistakes theme reads it.
 */
export function resolveMode({ stored = null, fallback = "auto", locked = false } = {}) {
  const base = normalizeMode(fallback);
  if (locked) return base === "auto" ? "dark" : base;
  return MODES.includes(stored) ? stored : base;
}

/** What a mode resolves to right now: "light" or "dark". */
export function effectiveMode(mode, prefersDark = false) {
  const m = normalizeMode(mode);
  if (m === "auto") return prefersDark ? "dark" : "light";
  return m;
}

/**
 * The storage object, or null when the browser refuses to hand it over. Merely
 * reading `localStorage` throws in a sandboxed frame, so the access itself is
 * guarded, not only the calls on it.
 */
export function safeStorage(get = () => globalThis.localStorage) {
  try {
    return get() ?? null;
  } catch {
    return null;
  }
}

/** Read a key; null when storage is missing or throws. */
export function readStored(storage, key) {
  try {
    return storage ? storage.getItem(key) : null;
  } catch {
    return null;
  }
}

/** Write a key; false when storage is missing or throws (full, blocked). */
export function writeStored(storage, key, value) {
  try {
    if (!storage) return false;
    storage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

/** The colour-mode settings a host declares on <html>. `get` reads one attribute. */
export function readModeConfig(get = () => null) {
  return {
    fallback: normalizeMode(get("data-color-mode-default")),
    key: get("data-color-mode-key") || DEFAULT_STORAGE_KEY,
    locked: get("data-color-mode-lock") === "true",
  };
}

// ---------------------------------------------------------------------------
// Launcher (fleet-launcher/v1)
// ---------------------------------------------------------------------------

export const LAUNCHER_SCHEMA = "fleet-launcher/";

export const TYPE_LABELS = {
  site: "Site",
  app: "App",
  console: "Console",
  game: "Game",
  ext: "Extension",
};

/**
 * A link the launcher may render: an absolute http(s) address or a path on
 * this site. Anything else (javascript:, data:, a protocol-relative address)
 * is dropped, because the document comes over the network.
 */
export function safeUrl(value) {
  if (typeof value !== "string") return null;
  const url = value.trim();
  if (/^https?:\/\/[^\s/]/i.test(url) && !/\s/.test(url)) return url;
  if (url.startsWith("/") && !url.startsWith("//") && !/\s/.test(url)) return url;
  return null;
}

const text = (value) => (typeof value === "string" ? value.trim() : "");

/**
 * Read a launcher document into the shape the dialog renders. Throws when the
 * document is not a `fleet-launcher/*` one. Unknown keys are ignored, apps
 * without a name are skipped, and unsafe addresses are dropped.
 */
export function normalizeLauncher(doc) {
  if (!doc || typeof doc !== "object" || typeof doc.schema !== "string" || !doc.schema.startsWith(LAUNCHER_SCHEMA)) {
    throw new Error("not a fleet-launcher document");
  }
  const apps = [];
  const seen = new Set();
  for (const raw of Array.isArray(doc.apps) ? doc.apps : []) {
    if (!raw || typeof raw !== "object") continue;
    const name = text(raw.name) || text(raw.id);
    if (!name) continue;
    let id = text(raw.id) || name;
    while (seen.has(id)) id += "-";
    seen.add(id);
    const targets = [];
    for (const t of Array.isArray(raw.targets) ? raw.targets : []) {
      const url = t && typeof t === "object" ? safeUrl(t.url) : null;
      if (!url || targets.some((x) => x.url === url)) continue;
      targets.push({ id: text(t.id) || text(t.kind) || "target", kind: text(t.kind), label: text(t.label) || text(t.kind) || "Open", url });
    }
    const direct = safeUrl(raw.url);
    if (direct && !targets.some((t) => t.url === direct)) targets.unshift({ id: "live", kind: "live", label: "Live", url: direct });
    apps.push({
      id,
      name,
      type: text(raw.type),
      description: text(raw.description),
      status: text(raw.status),
      category: text(raw.category),
      framework: text(raw.framework),
      repoUrl: safeUrl(raw.repo_url),
      targets,
      href: targets.length ? targets[0].url : null,
    });
  }
  return { schema: doc.schema, apps };
}

/** A short, readable form of an address for the meta line: host and path. */
export function displayUrl(url) {
  const m = /^https?:\/\/([^/?#]+)([^?#]*)/i.exec(url || "");
  if (!m) return url || "";
  const path = m[2].replace(/\/+$/, "");
  return m[1].replace(/^www\./i, "") + path;
}

/** The text a search runs over. */
function haystack(app) {
  return [app.name, app.id, app.type, TYPE_LABELS[app.type] || "", app.description, app.category, app.framework, app.status]
    .join(" ")
    .toLowerCase();
}

/**
 * The apps that match a query, best first. Every word of the query must appear
 * somewhere in the app; an app whose name starts with the query comes before
 * one whose name contains it, which comes before a match elsewhere. The
 * document's own order breaks ties, and an empty query returns it untouched.
 */
export function filterApps(apps, query) {
  const words = text(query).toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return apps.slice();
  const phrase = words.join(" ");
  const ranked = [];
  apps.forEach((app, index) => {
    const hay = haystack(app);
    if (!words.every((w) => hay.includes(w))) return;
    const name = app.name.toLowerCase();
    const rank = name.startsWith(phrase) ? 0 : words.every((w) => name.includes(w)) ? 1 : 2;
    ranked.push({ app, rank, index });
  });
  ranked.sort((a, b) => a.rank - b.rank || a.index - b.index);
  return ranked.map((r) => r.app);
}

// ---------------------------------------------------------------------------
// Contract check (UPS-FE-10, UPS-FE-11)
// ---------------------------------------------------------------------------

/**
 * What a page-variant shell is missing, as a list of sentences. `facts` is a
 * plain description of the markup (see FleetShell#facts), so this runs anywhere.
 */
export function auditShell(facts) {
  const problems = [];
  if (!facts.skipFirst) problems.push('the first focusable element is not a skip link with class "fleet-shell__skip"');
  else if (facts.skipHref !== "#main-content") problems.push('the skip link does not point at "#main-content"');
  if (facts.mainCount !== 1) problems.push(`expected exactly one <main>, found ${facts.mainCount}`);
  else if (facts.mainId !== "main-content") problems.push('<main> does not have id="main-content"');
  if (!facts.header) problems.push('no header with class "fleet-shell__header"');
  if (!facts.footer) problems.push('no footer with class "fleet-shell__footer"');
  for (const label of facts.unlabelled || []) problems.push(`${label} has no aria-label or aria-labelledby`);
  return problems;
}

// ---------------------------------------------------------------------------
// Text
// ---------------------------------------------------------------------------

export const LABELS = {
  menu: "Menu",
  mode: "Colour mode",
  light: "Light",
  dark: "Dark",
  auto: "Auto",
  modeSet: "Colour mode: {mode}",
  modeAuto: "Colour mode: auto, {resolved} now",
  launcherTitle: "Apps and sites",
  launcherSearch: "Search apps and sites",
  launcherAll: "{total} apps and sites",
  launcherSome: "{count} of {total} shown",
  launcherNone: "Nothing matches that search",
  launcherLoading: "Loading the list",
  launcherError: "The list could not be loaded",
  launcherPage: "Open the full list as a page",
  close: "Close",
  repository: "Repository",
  noAddress: "No public address",
};

/** Fill `{name}` slots in a label. */
export function fill(template, values = {}) {
  return String(template).replace(/\{(\w+)\}/g, (m, k) => (k in values ? String(values[k]) : m));
}

// ---------------------------------------------------------------------------
// The element
// ---------------------------------------------------------------------------

const ICONS = {
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  light: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  dark: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  auto: '<circle cx="12" cy="12" r="9"/><path d="M12 3v18M12 7l6.5 0M12 12h9M12 17h6.5"/>',
};

const NARROW = "(max-width: 47.9375rem)";
const DARK = "(prefers-color-scheme: dark)";
let serial = 0;

const HTMLElementBase = globalThis.HTMLElement ?? class {};

export class FleetShell extends HTMLElementBase {
  static get observedAttributes() {
    return ["launcher-src"];
  }

  #abort = null;
  #generated = [];
  #marked = [];
  #uid = "";
  #labels = { ...LABELS };
  #layer = null;
  #live = null;
  #modeConfig = null;
  #modeInputs = [];
  #menuButton = null;
  #dialog = null;
  #triggers = [];
  #lastTrigger = null;
  #launcherShown = false;
  #launcher = null;
  #launcherData = null;
  #loading = null;

  connectedCallback() {
    if (this.ownerDocument.readyState === "loading") {
      this.ownerDocument.addEventListener("DOMContentLoaded", () => this.isConnected && this.#enhance(), { once: true });
    } else {
      this.#enhance();
    }
  }

  disconnectedCallback() {
    this.#teardown();
  }

  attributeChangedCallback(name, before, after) {
    if (name === "launcher-src" && before !== after) {
      this.#launcher = null;
      this.#loading = null;
      if (this.#abort && !this.#triggers.length) this.#setupLauncher();
    }
  }

  // ---- Public API ---------------------------------------------------------

  /** The chosen colour mode: "light", "dark" or "auto". */
  get mode() {
    return normalizeMode(this.ownerDocument.documentElement.getAttribute("data-theme"), this.#config().fallback);
  }

  set mode(value) {
    this.#setMode(normalizeMode(value, this.mode), { persist: true, announce: true });
  }

  /** Text overrides, merged over LABELS. Set before the element connects, or call refresh(). */
  get labels() {
    return { ...this.#labels };
  }

  set labels(value) {
    this.#labels = { ...LABELS, ...(value && typeof value === "object" ? value : {}) };
  }

  /** A launcher document handed over directly; when set, launcher-src is not fetched. */
  get launcherData() {
    return this.#launcherData;
  }

  set launcherData(doc) {
    this.#launcherData = doc ?? null;
    this.#launcher = null;
    this.#loading = null;
    if (this.#abort && !this.#triggers.length) this.#setupLauncher();
    if (this.#dialog?.open) this.#loadLauncher();
  }

  /** Open the launcher dialog. Returns false when it cannot be shown. */
  openLauncher(trigger = null) {
    const dialog = this.#ensureDialog();
    if (!dialog || typeof dialog.showModal !== "function") return false;
    this.toggleDrawer(false);
    this.#lastTrigger = trigger || this.ownerDocument.activeElement;
    if (!dialog.open) dialog.showModal();
    this.#launcherShown = true;
    for (const t of this.#triggers) t.setAttribute("aria-expanded", "true");
    const search = dialog.querySelector(".fleet-shell__launcher-search");
    search.value = "";
    search.focus();
    this.#emit("fleet-shell:launcher-open");
    this.#loadLauncher();
    return true;
  }

  closeLauncher() {
    if (this.#dialog?.open) this.#dialog.close();
    this.#launcherClosed();
  }

  /**
   * Open, close or (with no argument) toggle the mobile drawer. It only opens
   * where the navigation is a drawer: below 48rem. Returns whether it is open.
   */
  toggleDrawer(force) {
    if (!this.#menuButton) return false;
    const wasOpen = this.getAttribute("data-drawer") === "open";
    const open = (force === undefined ? !wasOpen : Boolean(force)) && this.#isNarrow();
    if (open === wasOpen) return open;
    const doc = this.ownerDocument;
    this.setAttribute("data-drawer", open ? "open" : "closed");
    this.#menuButton.setAttribute("aria-expanded", String(open));
    for (const region of this.querySelectorAll(".fleet-shell__body, .fleet-shell__footer")) {
      region.toggleAttribute("inert", open);
    }
    doc.documentElement.toggleAttribute("data-fleet-shell-lock", open);
    if (open) this.querySelector(".fleet-shell__nav a, .fleet-shell__nav button")?.focus();
    this.#emit("fleet-shell:drawer", { open });
    return open;
  }

  /** The markup facts auditShell() reads. */
  facts() {
    const focusable = this.querySelector('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])');
    const mains = this.ownerDocument.querySelectorAll("main");
    const unlabelled = [];
    for (const el of this.querySelectorAll("nav, aside")) {
      if (el.closest("main") || el.closest("[data-fleet-shell-generated]")) continue;
      if (!el.hasAttribute("aria-label") && !el.hasAttribute("aria-labelledby")) {
        unlabelled.push(`<${el.localName} class="${el.className}">`);
      }
    }
    return {
      skipFirst: Boolean(focusable?.classList.contains("fleet-shell__skip")),
      skipHref: focusable?.getAttribute("href") ?? null,
      mainCount: mains.length,
      mainId: mains[0]?.id ?? null,
      header: Boolean(this.querySelector(".fleet-shell__header")),
      footer: Boolean(this.querySelector(".fleet-shell__footer")),
      unlabelled,
    };
  }

  /** What this page-variant shell is missing (an empty list means none). */
  audit() {
    return auditShell(this.facts());
  }

  /** Drop everything the element added and add it again (after the host changed its markup). */
  refresh() {
    this.#teardown();
    if (this.isConnected) this.#enhance();
  }

  // ---- Set-up and tear-down ----------------------------------------------

  #enhance() {
    if (this.#abort) return;
    this.#abort = new AbortController();
    this.#uid = `fleet-shell-${++serial}`;
    const custom = this.getAttribute("labels");
    if (custom) {
      try {
        this.labels = JSON.parse(custom);
      } catch {
        /* Not JSON: keep the default text. */
      }
    }

    this.#layer = this.#make("div", { class: "fleet-shell__layer" });
    this.#live = this.#make("div", { class: "fleet-shell__sr", role: "status", "aria-live": "polite" });
    this.#layer.append(this.#live);
    this.append(this.#layer);
    this.#generated.push(this.#layer);

    this.#setupSkip();
    this.#setupMode();
    this.#setupDrawer();
    this.#setupLauncher();

    this.setAttribute("data-enhanced", "");
    this.#emit("fleet-shell:ready", { version: VERSION });
  }

  #teardown() {
    if (!this.#abort) return;
    if (this.getAttribute("data-drawer") === "open") this.toggleDrawer(false);
    this.closeLauncher();
    this.#abort.abort();
    this.#abort = null;
    for (const node of this.#generated) node.remove();
    for (const [el, name, previous] of this.#marked) {
      if (previous === null) el.removeAttribute(name);
      else el.setAttribute(name, previous);
    }
    this.#generated = [];
    this.#marked = [];
    this.#modeInputs = [];
    this.#triggers = [];
    this.#menuButton = this.#dialog = this.#layer = this.#live = this.#modeConfig = this.#lastTrigger = null;
    this.removeAttribute("data-drawer");
    this.removeAttribute("data-enhanced");
  }

  #make(tag, attrs = {}, content = "") {
    const el = this.ownerDocument.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    el.setAttribute("data-fleet-shell-generated", "");
    if (content) el.textContent = content;
    return el;
  }

  #icon(name) {
    const svg = this.ownerDocument.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "fleet-shell__icon");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.innerHTML = ICONS[name]; // a constant from this file, never page or network data
    return svg;
  }

  /** Set an attribute on a host node and remember what it was, so tear-down restores it. */
  #mark(el, name, value) {
    this.#marked.push([el, name, el.getAttribute(name)]);
    el.setAttribute(name, value);
  }

  #on(target, type, handler, options = {}) {
    target.addEventListener(type, handler, { ...options, signal: this.#abort.signal });
  }

  #emit(type, detail = {}, cancelable = false) {
    return this.dispatchEvent(new CustomEvent(type, { bubbles: true, cancelable, detail }));
  }

  #say(message) {
    if (!this.#live) return;
    this.#live.textContent = "";
    // A changed text node is what a screen reader announces; set it on the next frame.
    const view = this.ownerDocument.defaultView;
    (view?.requestAnimationFrame ?? ((fn) => fn()))(() => {
      if (this.#live) this.#live.textContent = message;
    });
  }

  // ---- Skip link ----------------------------------------------------------

  #setupSkip() {
    const skip = this.querySelector(".fleet-shell__skip");
    if (!skip) return;
    this.#on(skip, "click", () => {
      const id = (skip.getAttribute("href") || "").replace(/^#/, "");
      const target = id && this.ownerDocument.getElementById(id);
      if (!target) return;
      // <main> is not focusable by itself; without this the next Tab starts over at the header.
      if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
      target.focus();
    });
  }

  // ---- Colour mode --------------------------------------------------------

  #config() {
    const root = this.ownerDocument.documentElement;
    return readModeConfig((name) => root.getAttribute(name));
  }

  #isNarrow() {
    try {
      return this.ownerDocument.defaultView.matchMedia(NARROW).matches;
    } catch {
      return true;
    }
  }

  #prefersDark() {
    try {
      return this.ownerDocument.defaultView.matchMedia(DARK).matches;
    } catch {
      return false;
    }
  }

  #setupMode() {
    const slot = this.querySelector(".fleet-shell__mode");
    if (!slot) return; // no slot: the colour mode belongs to something else on this page
    const config = (this.#modeConfig = this.#config());
    const view = this.ownerDocument.defaultView;
    const storage = safeStorage(() => view.localStorage);
    const mode = resolveMode({ stored: readStored(storage, config.key), fallback: config.fallback, locked: config.locked });
    this.#setMode(mode, { persist: false, announce: false });
    if (config.locked) return;

    const set = this.#make("fieldset", { class: "fleet-shell__mode-set" });
    set.append(this.#make("legend", { class: "fleet-shell__sr" }, this.#labels.mode));
    for (const value of MODES) {
      const label = this.#make("label", { class: "fleet-shell__mode-option" });
      const input = this.#make("input", { type: "radio", name: `${this.#uid}-mode`, value });
      input.checked = value === mode;
      const face = this.#make("span", { class: "fleet-shell__mode-face" });
      face.append(this.#icon(value), this.#make("span", { class: "fleet-shell__mode-label" }, this.#labels[value]));
      label.append(input, face);
      set.append(label);
      this.#modeInputs.push(input);
      this.#on(input, "change", () => input.checked && this.#setMode(value, { persist: true, announce: true }));
    }
    slot.append(set);
    this.#generated.push(set);

    // Follow the system while the mode is auto, and another tab when it changes the choice.
    try {
      this.#on(view.matchMedia(DARK), "change", () => {
        if (this.mode === "auto") this.#setMode("auto", { persist: false, announce: false });
      });
    } catch {
      /* No matchMedia: auto stays where it resolved. */
    }
    this.#on(view, "storage", (event) => {
      if (event.key === config.key && MODES.includes(event.newValue)) {
        this.#setMode(event.newValue, { persist: false, announce: false });
      }
    });
  }

  #setMode(mode, { persist, announce }) {
    const root = this.ownerDocument.documentElement;
    const config = this.#modeConfig || this.#config();
    const resolved = effectiveMode(mode, this.#prefersDark());
    const changed = root.getAttribute("data-theme") !== mode || root.getAttribute("data-bs-theme") !== resolved;
    root.setAttribute("data-theme", mode);
    root.setAttribute("data-bs-theme", resolved);
    for (const input of this.#modeInputs) input.checked = input.value === mode;
    if (persist && !config.locked) {
      writeStored(safeStorage(() => this.ownerDocument.defaultView.localStorage), config.key, mode);
    }
    if (announce) {
      const name = this.#labels[resolved].toLowerCase();
      this.#say(
        mode === "auto"
          ? fill(this.#labels.modeAuto, { resolved: name })
          : fill(this.#labels.modeSet, { mode: this.#labels[mode].toLowerCase() }),
      );
    }
    if (changed || announce) this.#emit("fleet-shell:modechange", { mode, resolved });
  }

  // ---- Mobile drawer ------------------------------------------------------

  #setupDrawer() {
    const slot = this.querySelector(".fleet-shell__menu");
    const nav = this.querySelector(".fleet-shell__nav");
    const header = this.querySelector(".fleet-shell__header");
    if (!slot || !nav || !header) return;
    if (!nav.id) this.#mark(nav, "id", `${this.#uid}-nav`);

    const button = this.#make("button", {
      type: "button",
      class: "fleet-shell__menu-button",
      "aria-expanded": "false",
      "aria-controls": nav.id,
    });
    button.append(this.#icon("menu"), this.#make("span", { class: "fleet-shell__sr" }, this.#labels.menu));
    slot.append(button);
    this.#generated.push(button);
    this.#menuButton = button;
    this.setAttribute("data-drawer", "closed");

    const doc = this.ownerDocument;
    const isOpen = () => this.getAttribute("data-drawer") === "open";
    this.#on(button, "click", () => this.toggleDrawer());
    this.#on(doc, "keydown", (event) => {
      if (event.key === "Escape" && isOpen() && !this.#dialog?.open) {
        this.toggleDrawer(false);
        button.focus();
      }
    });
    // The veil is the header's ::before, so a click on it reports the header itself.
    this.#on(header, "click", (event) => {
      if (isOpen() && event.target === header && event.clientY > header.getBoundingClientRect().bottom) {
        this.toggleDrawer(false);
      }
    });
    this.#on(nav, "click", (event) => {
      if (isOpen() && event.target.closest?.("a[href]")) this.toggleDrawer(false);
    });
    try {
      this.#on(doc.defaultView.matchMedia(NARROW), "change", (event) => {
        if (!event.matches) this.toggleDrawer(false);
      });
    } catch {
      /* No matchMedia: the drawer closes by its button. */
    }
  }

  // ---- Launcher -----------------------------------------------------------

  #setupLauncher() {
    const inside = [...this.querySelectorAll(".fleet-shell__launcher")];
    let outside = [];
    const selector = this.getAttribute("launcher-trigger");
    if (selector) {
      try {
        outside = [...this.ownerDocument.querySelectorAll(selector)].filter((el) => !this.contains(el));
      } catch {
        /* Not a selector: only the shell's own launcher link opens the dialog. */
      }
    }
    const found = [...inside, ...outside];
    if (!found.length) return;
    if (!this.getAttribute("launcher-src") && !this.#launcherData) return; // nothing to list yet: the link stays a link
    if (typeof this.ownerDocument.createElement("dialog").showModal !== "function") return;
    this.#triggers = found;

    const dialogId = `${this.#uid}-launcher`;
    for (const trigger of this.#triggers) {
      const isButton = trigger.localName === "button";
      if (!isButton) this.#mark(trigger, "role", "button");
      this.#mark(trigger, "aria-haspopup", "dialog");
      this.#mark(trigger, "aria-expanded", "false");
      this.#mark(trigger, "aria-controls", dialogId);
      this.#on(trigger, "click", (event) => {
        // A modified click keeps its meaning: open the static page in a new tab or window.
        if (event.defaultPrevented || event.button > 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        if (this.openLauncher(trigger)) event.preventDefault();
      });
      if (!isButton) {
        this.#on(trigger, "keydown", (event) => {
          if (event.key === " " && this.openLauncher(trigger)) event.preventDefault();
        });
      }
    }
    this.#ensureDialog(); // now, so aria-controls on the triggers names an element that exists
  }

  #ensureDialog() {
    if (this.#dialog || !this.#layer) return this.#dialog;
    const id = `${this.#uid}-launcher`;
    const L = this.#labels;
    const dialog = this.#make("dialog", { id, class: "fleet-shell__launcher-dialog", "aria-labelledby": `${id}-title` });

    const head = this.#make("div", { class: "fleet-shell__launcher-head" });
    const close = this.#make("button", { type: "button", class: "fleet-shell__close" });
    close.append(this.#icon("close"), this.#make("span", { class: "fleet-shell__sr" }, L.close));
    head.append(this.#make("h2", { id: `${id}-title`, class: "fleet-shell__launcher-title" }, L.launcherTitle), close);

    const label = this.#make("label", { class: "fleet-shell__sr", for: `${id}-search` }, L.launcherSearch);
    const search = this.#make("input", {
      id: `${id}-search`,
      class: "fleet-shell__launcher-search",
      type: "search",
      placeholder: L.launcherSearch,
      autocomplete: "off",
      spellcheck: "false",
      "aria-controls": `${id}-list`,
    });
    const status = this.#make("p", { class: "fleet-shell__launcher-status", role: "status", "aria-live": "polite" });
    const list = this.#make("ul", { id: `${id}-list`, class: "fleet-shell__launcher-list", "aria-labelledby": `${id}-title` });
    dialog.append(head, label, search, status, list);

    const page = this.#triggers.map((t) => t.getAttribute("href")).find(Boolean);
    if (page) {
      const foot = this.#make("p", { class: "fleet-shell__launcher-foot" });
      const link = this.#make("a", { href: page }, L.launcherPage);
      foot.append(link);
      dialog.append(foot);
    }

    this.#on(close, "click", () => this.closeLauncher());
    this.#on(search, "input", () => this.#renderLauncher());
    this.#on(dialog, "click", (event) => {
      if (event.target === dialog) this.closeLauncher(); // a click on the backdrop
    });
    this.#on(dialog, "keydown", (event) => this.#launcherKeys(event));
    // A close the browser made by itself (a back gesture) still ends here.
    this.#on(dialog, "close", () => this.#launcherClosed());
    this.#on(list, "click", (event) => {
      const link = event.target.closest?.("a[data-app]");
      if (!link) return;
      const app = this.#launcher?.apps.find((a) => a.id === link.getAttribute("data-app"));
      const proceed = this.#emit("fleet-shell:launch", { app, target: link.getAttribute("data-target"), url: link.href }, true);
      if (!proceed) {
        event.preventDefault(); // the host opens it its own way
        this.closeLauncher();
      }
    });

    this.#layer.append(dialog);
    this.#dialog = dialog;
    return dialog;
  }

  /**
   * The dialog is shut: mark the controls, hand focus back, tell the host. Run
   * at once by closeLauncher(), not on the dialog's `close` event, which the
   * browser fires a task later; that event calls it again and finds nothing to do.
   */
  #launcherClosed() {
    if (!this.#launcherShown) return;
    this.#launcherShown = false;
    for (const t of this.#triggers) t.setAttribute("aria-expanded", "false");
    const back = this.#lastTrigger;
    this.#lastTrigger = null;
    if (back?.isConnected) back.focus();
    this.#emit("fleet-shell:launcher-close");
  }

  /** Arrow keys walk the list; Home and End jump inside it. Tab is the dialog's own. */
  #launcherKeys(event) {
    const dialog = this.#dialog;
    if (event.key === "Escape") {
      // One press always closes. Left to the browser, the first Escape in a
      // search field that has text only clears the field.
      event.preventDefault();
      this.closeLauncher();
      return;
    }
    const search = dialog.querySelector(".fleet-shell__launcher-search");
    const links = [...dialog.querySelectorAll(".fleet-shell__launcher-list a.fleet-shell__app-main")];
    const at = links.indexOf(this.ownerDocument.activeElement);
    const inSearch = this.ownerDocument.activeElement === search;
    let next = null;
    if (event.key === "ArrowDown") next = inSearch ? links[0] : links[at + 1];
    else if (event.key === "ArrowUp") next = inSearch ? null : at <= 0 ? search : links[at - 1];
    else if (event.key === "Home" && at >= 0) next = links[0];
    else if (event.key === "End" && at >= 0) next = links[links.length - 1];
    else return;
    if (next || event.key === "ArrowUp" || event.key === "ArrowDown") event.preventDefault();
    next?.focus();
  }

  async #loadLauncher() {
    if (this.#launcher) return this.#renderLauncher();
    const status = this.#dialog.querySelector(".fleet-shell__launcher-status");
    status.textContent = this.#labels.launcherLoading;
    this.#loading ??= this.#fetchLauncher();
    const loading = this.#loading;
    try {
      const doc = await loading;
      if (loading !== this.#loading) return; // the source changed while this was in flight
      this.#launcher = normalizeLauncher(doc);
    } catch (error) {
      if (loading !== this.#loading) return;
      this.#loading = null;
      status.textContent = this.#labels.launcherError;
      this.#emit("fleet-shell:launcher-error", { error: String(error?.message || error) });
      return;
    }
    this.#renderLauncher();
  }

  async #fetchLauncher() {
    if (this.#launcherData) return this.#launcherData;
    const src = this.getAttribute("launcher-src") || "";
    if (src.startsWith("#")) {
      const node = this.ownerDocument.getElementById(src.slice(1));
      if (!node) throw new Error(`no element with id ${src.slice(1)}`);
      return JSON.parse(node.textContent);
    }
    const response = await this.ownerDocument.defaultView.fetch(src, {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  #renderLauncher() {
    const dialog = this.#dialog;
    if (!dialog || !this.#launcher) return;
    const L = this.#labels;
    const list = dialog.querySelector(".fleet-shell__launcher-list");
    const status = dialog.querySelector(".fleet-shell__launcher-status");
    const query = dialog.querySelector(".fleet-shell__launcher-search").value;
    const all = this.#launcher.apps;
    const shown = filterApps(all, query);
    const doc = this.ownerDocument;

    const el = (tag, cls, content) => {
      const node = doc.createElement(tag);
      if (cls) node.className = cls;
      if (content) node.textContent = content;
      return node;
    };

    const items = shown.map((app) => {
      const item = el("li", "fleet-shell__app");
      const main = el(app.href ? "a" : "div", "fleet-shell__app-main");
      const kind = TYPE_LABELS[app.type] || app.type;
      const where = app.href ? displayUrl(app.href) : L.noAddress;
      if (app.href) {
        main.href = app.href;
        main.setAttribute("data-app", app.id);
        main.setAttribute("data-target", app.targets[0].id);
      }
      main.append(el("span", "fleet-shell__app-name", app.name));
      main.append(el("span", "fleet-shell__app-meta", [kind, where].filter(Boolean).join(" · ")));
      if (app.description) main.append(el("span", "fleet-shell__app-desc", app.description));
      item.append(main);

      const links = el("span", "fleet-shell__app-links");
      for (const target of app.targets.slice(1)) {
        const a = el("a", "", target.label);
        a.href = target.url;
        a.setAttribute("data-app", app.id);
        a.setAttribute("data-target", target.id);
        a.setAttribute("aria-label", `${app.name}: ${target.label}`);
        links.append(a);
      }
      if (app.repoUrl) {
        const a = el("a", "", L.repository);
        a.href = app.repoUrl;
        a.setAttribute("aria-label", `${app.name}: ${L.repository}`);
        links.append(a);
      }
      if (links.childElementCount) item.append(links);
      return item;
    });
    list.replaceChildren(...items);

    status.textContent = !shown.length
      ? L.launcherNone
      : shown.length === all.length
        ? fill(L.launcherAll, { total: all.length })
        : fill(L.launcherSome, { count: shown.length, total: all.length });
  }
}

if (globalThis.customElements && !globalThis.customElements.get("fleet-shell")) {
  globalThis.customElements.define("fleet-shell", FleetShell);
}
