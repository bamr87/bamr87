# vendor/fleet-shell — the fleet app shell, vendored

> The `<fleet-shell>` custom element and the zer0 design tokens it is styled with, copied byte for byte from bamr87.github.io, so the console's header, skip link, launcher and colour-mode switch are the showcase's own and not a look-alike.

| File | What it is |
| --- | --- |
| `fleet-shell.js` | The element: one ES module with no dependencies. Defines `<fleet-shell>` and exports the logic that needs no page (`normalizeMode`, `effectiveMode`, `normalizeLauncher`, …). Imported once by `../../main.tsx`. |
| `fleet-shell.css` | Its stylesheet: tokens only (`var(--zer0-…)`). Imported by `../../main.tsx` after the token file. |
| `fleet-shell-mode.js` | The pre-paint snippet (UPS-FE-06). Not imported: `../../../vite.config.ts` writes it beside the page as `fleet-shell-mode.js`, and `../../../index.html` loads it as the first script in `<head>`, because the console's policy is `script-src 'self'` and allows no inline script. |
| `fleet-shell.d.ts` | Its TypeScript types. |
| `zer0-tokens.css` | The stock zer0 token file, every skin; `index.html` selects the `bashos` skin, the console's own palette. |
| `manifest.json` | The shell's version and the SHA-256 of each stamped `fleet-shell` file. |
| `zer0-design.lock.json` | The SHA-256 of the token file. |

**Never edited here.** Each stamped file's first line names its kit, version and a checksum of the rest. `tools/console/test_fleet_shell.py` fails when a file no longer matches `manifest.json` or the lock, when the manifest or lock is not the recorded one, and, where the `projects/bamr87.github.io` submodule has `assets/shell/`, when this copy has fallen behind it.

**Provenance.** Copied on 2026-11-20 from `assets/shell/` of bamr87/bamr87.github.io, branch `feat/app-shell`, commit `127bb3bf0e80c207b445502916b60d64f8909a5c` (a local worktree, not yet merged to that repo's `main`): fleet-shell v0.1.0, zer0-tokens v0.2.0. Governed by the maintainer's instruction of 2026-11-20; the amendment `design-system-ownership`, which moves the shell and the tokens out of the hub (constitution § 18.2 and § 18.3 still say the hub owns them), is not yet filed.

**Updating it.** Change the shell in bamr87.github.io `shell/` and the tokens in zer0-mistakes `packages/tokens` (their own gates: `node --test shell/test/`, `node shell/build.mjs --check`), then:

```bash
src=<bamr87.github.io checkout>/assets/shell
cp "$src"/{fleet-shell.css,fleet-shell.js,fleet-shell-mode.js,fleet-shell.d.ts,zer0-tokens.css,manifest.json,zer0-design.lock.json} tools/console/web/src/vendor/fleet-shell/
node <zer0-mistakes checkout>/packages/cli/zer0-design.mjs check --no-contrast tools/console/web/src/vendor/fleet-shell
python3 -c "import hashlib,sys; [print(hashlib.sha256(open(p,'rb').read()).hexdigest(), p) for p in sys.argv[1:]]" tools/console/web/src/vendor/fleet-shell/{manifest.json,zer0-design.lock.json}
```

Record the two printed hashes in `MANIFEST_SHA256` and `LOCK_SHA256` of `tools/console/test_fleet_shell.py`, update the provenance line above, and rebuild the page. A new major version of the shell can rename a class or drop a member: read its `shell/README.md` before re-vendoring.

What the console adds around it: `../../components/FleetShell.tsx` (the React wrapper, the launcher data and the colour-mode bridge to Mantine), `../../components/FleetShell.module.css` (how the console lays out the shell's regions) and `../../../public/color-mode-migrate.js` (carries a choice stored under the console's old key over to the shell's).
