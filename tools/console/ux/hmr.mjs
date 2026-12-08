// The hot-swap lint: a .tsx module that exports anything but components cannot be swapped in place by
// Vite's React Fast Refresh, so an edit to it reloads the whole tab — and a reload ends the assistant
// session paired with that tab. On 2026-12-02 an edit to pages/Overview.tsx (which also exported two
// helper functions) dropped a live pairing mid-walk; moving them to pages/levers.ts fixed it. This
// reports every such module so a UX session knows which files it can edit live.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

/**
 * A component's name, as React Fast Refresh reads it: PascalCase, so a capital first and a lower-case letter
 * somewhere. An ALL_CAPS constant is not one: RepoApp.tsx's `KIND_TEXT` reloaded the tab on 2026-12-02 while
 * the first version of this lint, which only looked at the first letter, called the module safe.
 */
export const isComponentName = (name) => /^[A-Z][A-Za-z0-9]*$/.test(name) && /[a-z]/.test(name);

/** Exported names of a module's source that are not components. */
export function nonComponentExports(source) {
  const names = [];
  const rx = /^export\s+(?:async\s+)?(?:function\*?|const|let|var|class)\s+([A-Za-z_$][\w$]*)/gm;
  for (const m of source.matchAll(rx)) if (!isComponentName(m[1])) names.push(m[1]);
  // `export { a, b as C } from '…'` and `export { a }` re-exports count by their exported name.
  for (const m of source.matchAll(/^export\s*\{([^}]*)\}/gm)) {
    for (const part of m[1].split(',')) {
      const name = part.trim().split(/\s+as\s+/).pop()?.trim();
      if (name && !name.startsWith('type ') && !isComponentName(name)) names.push(name);
    }
  }
  return names;
}

function* walk(dir) {
  for (const entry of readdirSync(dir)) {
    if (entry === 'node_modules' || entry === 'vendor') continue;
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) yield* walk(path);
    else if (path.endsWith('.tsx') && !/\.test\.tsx$/.test(path)) yield path;
  }
}

/** Every .tsx module under `src` that would reload the tab on edit, with the exports that cause it. */
export function hmrReport(src) {
  const out = [];
  for (const path of walk(src)) {
    const names = nonComponentExports(readFileSync(path, 'utf8'));
    if (names.length) out.push({ file: relative(src, path), exports: names });
  }
  return out.sort((a, b) => a.file.localeCompare(b.file));
}
