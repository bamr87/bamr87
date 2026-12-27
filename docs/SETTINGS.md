# Settings — one framework for configuration, runtime settings, integrations and preferences

> The plan behind [ADR 0021](adr/0021-one-settings-framework.md): every setting is declared once as a typed model, and the CLI, the API, the console's forms, the command palette and the editor are all derived from it. Status: S1 is built (the models of twelve sections, the one loader, the generated schema and `dash config validate | schema | explain`); S2 to S6 are not.

## The rule

Declare a setting once, in a pydantic model in `tools/fleetcore/settings/`. Its type, default, description, limits and UI hints live there. Validation, defaults, the JSON Schema, `dash config explain`, the API, the form, the palette entry and VS Code completion all come from that one declaration. Where the value is stored does not change.

## Where each setting lives

| Kind | Examples | Lives in | Who changes it | How |
| --- | --- | --- | --- | --- |
| Fleet configuration | `_data/fleet.yml` sections (toolchain, schedule, remediation, …) | git | the maintainer | the Configuration page, `dash config`, or an editor with completion; always a reviewed diff, committed by a person |
| Runtime settings | `DASH_CONSOLE_*`, `HARNESS_*`, `DATABASE_URL`, ports | the environment and `.env` of one deployment | the operator | `.env`; the console shows them read-only, secrets redacted |
| Integrations | GitHub, Claude, a remote console, the observability planes, MCP servers, clouds | names in `fleet.yml` `tokens:`; values in the environment, `.env`, GitHub secrets, `gh` or a browser session | the operator | the Integrations page: status, test, connect, disconnect; a value never leaves the server |
| Preferences | theme, nav sections, recent pages, terminal font, assistant mode | the browser; the account after [ADR 0006](adr/0006-django-management-backend.md) B3 | each person | the Preferences page, or in place (header theme menu, terminal font); takes effect at once |

Kill switches are fleet configuration with their own page (Harnesses → Switches) and their own rules (constitution § 17); this plan leaves them where they are. Records the database holds (accounts, jobs, preferences) are administered in Django's admin at `/admin/`.

## How it fits together

```mermaid
flowchart LR
  M["pydantic models<br/>tools/fleetcore/settings/"] --> L["one loader<br/>defaults + overlay + provenance"]
  M --> S["JSON Schema<br/>schemas/settings/"]
  R["RuntimeSettings<br/>pydantic-settings"] --> API
  L --> API["/api/settings<br/>preview → plan_id → apply op"]
  L --> CLI["dash config<br/>validate · schema · explain"]
  L --> MCP["MCP fleet_settings<br/>read-only"]
  S --> VS["VS Code completion<br/>redhat.vscode-yaml"]
  API -- "fields, values, errors by field" --> C["Configuration page<br/>field kind → Mantine input"]
  P["preference registry<br/>usePreference"] --> PP["Preferences page"]
  I["fleetcore/integrations.py"] --> IP["Integrations page"]
```

## What exists today

The inventory taken for ADR 0021 (2026-11-29). Paths are from the repository root.

| Problem | Evidence | Fixed in |
| --- | --- | --- |
| `fleet.yml` has no schema | 4,529 lines, 40-odd sections; only `switches:`, `learning:` and the harness standard carry a version; `schemas/` holds one event schema | S1 |
| Each module reads the file its own way | more than 50 non-test modules open it; about 25 private `load_config` / `load_fleet`; errors handled as `sys.exit(2)`, `{}` or a module's own exception | S1, then one reader per PR |
| Defaults are written twice | about 20 `DEFAULTS` dicts (`tools/uplift.py`, `tools/console/decision_index.py`, `.github/scripts/dash-gen/pr_ai_review.py`, `repo_scout.py`, `evolution.py`, `tools/fleetcore/stars.py`, …), held equal by tests | S1, then one reader per PR |
| One value written three ways | Node "20" in `toolchain:`, in `variables.NODE_VERSION`, and as the literal `'20'` fallback after `vars.NODE_VERSION` in eight reusable workflows; no test ties them | S1 (a check), later one derived value |
| ADR 0011's overlay is mostly unused | only `tools/console/core.py` reads through `fleetcore/instance.py`; switches, PR queue, decision index and dash-gen read the raw file | S1 |
| The environment is read ad hoc | about 150 names via `os.environ.get` in about 80 files; six `.env` parsers (`tools/fleet-config.py`, `tools/jev/common.py`, `tools/jev/headless.py`, `tools/console/mcp_layer/client.py`, `tools/fleetcore/mcp_server.py`, `tools/console/core_auth.py`); three boolean conventions; Django parses `DATABASE_URL` by hand | S2 |
| The config editor is a hand-kept allowlist | `CONFIG_SECTIONS` in `tools/console/core_config.py`: about 90 knobs typed by regular expression | S1 (derived), S4 (replaced) |
| Four different write flows | Config saves with a direct `PUT` and shows the diff afterwards; Work previews then posts without a `plan_id`; Switches and the PR queue use `plan_id` then an op; Voices previews, stages, then runs an op | S4 |
| Duplicated and stale surfaces | `/api/contract` duplicates `/api/config`; `capabilities` carries both `contract_editing` and `config_editing`; the palette's config list is hard-coded and misses `observability` and `ai_auth` | S4 |
| GitHub is connected from three places | `/auth` (Credentials), the panel on `/github`, `/connect` (the Pages build) | S5 |
| Preferences have no home | ten browser keys behind six helpers (`lib/prefs.ts`, `api/backend.ts`, `api/client.ts`, `pages/TerminalPage.tsx`, `pages/Desktop.tsx`, `api/ghdirect.ts`); unnamespaced on the shared `github.io` origin; no page lists or resets them | S3 |
| The theme | the toggle cannot go back to auto; the `data-theme` sync lives in the toggle button, which an embedded Desktop frame never mounts; no pre-paint, so a wrong-colour flash; the TUI is hard-coded dark | S3, S6 |
| No per-person store | Django has no models; the console is one operator with one token | S6 (after ADR 0006 B3) |
| The config form's field list is written twice | `pages/ConfigPage.tsx` already renders each field by its kind, but from `CONFIG_SECTIONS`, not from the file's schema; every editable field is a flat value | S1 |

<!-- demo:scene settings -->

```console
$ tools/dash config validate
settings: ok
```

```console
$ tools/dash config explain toolchain.python
Python version
  value      "3.12"
  from       framework file
  default    ""
  accepts    version, matching ^[0-9][0-9A-Za-z.+\-]{0,31}$
  edited in  the console or _data/fleet.yml
  docs       docs/DASH.md
```

From the demo: [Every setting can explain itself](demo/README.md#settings).

<!-- /demo -->

## The frontend, as a whole

The console's frontend (`tools/console/web/`) is React with Mantine, TanStack Query and React Router, built by Vite and published two ways: served by the local console, and built static for GitHub Pages under `/bamr87/`. The settings work plugs into the structure it already has rather than adding a layer beside it.

| Part of the console | Today | With this plan |
| --- | --- | --- |
| `src/api/client.ts` `api()` | one fetch that routes to the console, the static snapshot, GitHub directly or a remote console | unchanged; settings, runtime and integrations are three more endpoints behind it |
| `src/api/hooks.ts` | one TanStack Query hook per endpoint | `useSettings`, `useRuntime`, `useIntegrations`, `usePreview` added |
| `src/nav.ts` | nine sections on keys `1`–`9`; Settings = Config, Credentials, Connect | nine sections still; Settings = Preferences, Configuration, Integrations |
| `src/jobs/JobRunner.tsx` `runOp` | the one way to start an op, with the confirm modal | every settings write goes through it (`settings-apply`) |
| `src/components/CommandCenter.tsx` | Mantine Spotlight; a hard-coded config group | a settings group generated from `/api/settings` and the preference registry |
| `src/theme.ts`, `/theme.css` | Mantine mapped onto fleetcore's roles; the sync in the toggle | unchanged mapping; the sync moves into `ThemeProvider` |
| `src/lib/prefs.ts` and five other helpers | each writes storage its own way | replaced by `src/settings/` |
| `src/pages/ConfigPage.tsx` | one `switch` maps each field's kind to a Mantine input; fields from `CONFIG_SECTIONS`; saves with a direct `PUT` | the same `switch`, fed from the models; preview, confirm, errors on their fields, search, provenance; no form library |
| new: `src/settings/` | — | `registry.ts`, `usePreference.ts`, `ThemeProvider.tsx`; no console-only imports, so the FF-0032 shell package can carry it |

### What each mode can do

| Mode | Preferences | Configuration | Integrations |
| --- | --- | --- | --- |
| Local console (`tools/dash console`) | full | full: preview, confirm, write the working tree | full |
| Pages + a connected remote console | full | full, through the remote console | full |
| Pages + a GitHub token | full | read-only from the snapshot | the browser's GitHub token and console connection |
| Pages alone | full | read-only from the snapshot | the browser's own connections only |

`_data/` is public site data, so showing the configuration read-only on Pages exposes nothing new. Runtime settings, integration status and any configuration value that came from the build's environment are never in the snapshot.

## Libraries

| Library | Job | Why this one |
| --- | --- | --- |
| `pydantic` (v2) | the models, validation, JSON Schema | already installed through FastAPI; writes the schema from the types, so nothing is written twice |
| `pydantic-settings` | runtime settings from the environment and `.env` | one object for the console, Django, MCP, the TUI and JEV; `SecretStr` keeps values out of logs |
| `ruamel.yaml` (kept) | writes that keep comments and order | already used by the config editor and switches |
| `@mantine/hooks` `useLocalStorage` (kept) | browser storage with cross-tab sync | already installed |
| Django (kept) | account preferences and their admin | ADR 0006's backend |

## Phases

Each phase is one pull request and one sub-issue of the tracking epic opened after ADR 0021 is accepted. S3 can run beside S1.

### S1 — schema core

Built. Two choices made while building it:

- **The committed schema is what readers use, not the models.** The console's field list and `dash config explain` read `schemas/settings/fleet.schema.json`; only validation and the generator import pydantic. The console's core is also loaded by `dash ops`, `dash switches` and `dash weekly` on hosts that have PyYAML alone, so it must not need a new package to start.
- **A default is the reader's own fallback, not the file's value.** `remediation.max_candidates` is 4 in the file and 6 when the key is absent. `tools/test_fleetcore_settings.py` holds each model's default to its reader's copy until that reader moves.

- **Scope:** `tools/fleetcore/settings/` (`models.py`, `load.py`, `schema.py`) with models for the eleven sections the console edits today (toolchain, schedule, remediation, issue_pipeline, evolution, harness, harnesses, observability, ai_auth, rotation, variables) plus `hub`; the rest of the file passes through untyped. `load()` reads through `yamlio` and `instance.py`, validates, records provenance and caches. `schemas/settings/fleet.schema.json`, generated, with `--check` in `tools/check-drift.sh`. `tools/dash config validate | schema | explain <key>`. `.vscode/settings.json` maps the schema onto `_data/fleet.yml` for completion. `CONFIG_SECTIONS` built from the models. A model check that `variables.*_VERSION` equals `toolchain:`, and a test that the reusable workflows' literal fallbacks equal it too. The parser ledger in `_data/architecture.yml`, beside ADR 0016's.
- **Acceptance:** `dash config validate` passes on `main` and names the field path of a bad value; `/api/config` returns the same sections and fields as before (test); the schema check runs in the drift gate; `pydantic` is in `.github/scripts/dash-gen/requirements.txt`; `.vscode/launch.json` has the new subcommands (§ 20); `tools/fleetcore/README.md`, `tools/fleetcore/SCHEMA.md`, `schemas/README.md` and `schemas/SCHEMA.md` updated.
- **Guardrails:** no reader changes behaviour; unknown keys warn, never fail; nothing is written to `fleet.yml`; only `core_config.py` moves onto the loader in this PR.

### S2 — runtime settings

- **Scope:** `tools/fleetcore/settings/runtime.py` `RuntimeSettings`, one field per variable under its current name. `tools/console/app.py`, `tools/console/backend/settings.py`, the MCP server, the TUI and `tools/jev/` read it. The six `.env` parsers and the `truthy` helpers removed. `GET /api/settings/runtime`: name, group, source (environment, `.env`, default) and value, redacted when it is a secret.
- **Acceptance:** in `tools/console/` (Django's `backend/settings.py` included, whose helpers take their values from `RuntimeSettings` instead of an `os.environ` default), `tools/tui/`, `tools/jev/` and the MCP layer, no setting is read from `os.environ` except through `RuntimeSettings` (test). Two uses are not reads and stay: handing the environment to a child process (`core_jobs.py` builds a job's `env` from it), and `core_auth.py` setting a just-saved credential into the process environment, after which it calls `RuntimeSettings`' reload so the next read sees it; a planted secret appears in no response and no log (test); every existing environment-driven test passes unchanged.
- **Guardrails:** no variable is renamed (compose, `.env.example` and the docs keep working); `RuntimeSettings` never writes `.env` (`core_auth.py` keeps its confirmed persist path); Django keeps its loopback rules for the secret key.

### S3 — preferences

- **Scope:** `tools/console/web/src/settings/registry.ts` (every browser key: name, default, scope `device | session | account`, version, credential or not), `usePreference.ts` on Mantine's `useLocalStorage`, `ThemeProvider.tsx` (auto, light, dark; the one place `data-theme` and Mantine are synced), `public/theme-init.js` (pre-paint, same origin, no inline script), `pages/Preferences.tsx` at `/settings` (grouped: Appearance, Navigation, Terminal, Assistant, Connections; reset one or all; export and import without credentials). Keys namespaced by the build's base path; the ten existing keys migrated once and the old keys removed. The header's toggle becomes a menu with auto.
- **Acceptance:** no `localStorage` or `sessionStorage` reference outside `src/settings/` (test); an old value survives the upgrade; an embedded Desktop frame's colours match its parent's; no wrong-colour first paint; the Pages build passes, with `settings` in `snapshot.STATIC_ROUTES`; § 15 visual evidence.
- **Guardrails:** credentials are session-scoped by default, never exported, never shown; unit tests stub storage (web `SCHEMA.md`).

### S4 — configuration

- **Scope:** `GET /api/settings` (each section's JSON Schema, UI hints, values, provenance, and whether this console may edit it); `POST /api/settings/{section}/preview` returning `plan_id`, the diff and any errors; the `settings-apply` op. `tools/fleetcore/settings/write.py` lifted from `switches.py` and `core_config.py` (plan store, ruamel splice of only the touched keys, audit line, activity event), which `switches.py` then calls. `pages/ConfigPage.tsx` keeps its field `switch` and its own state, now fed from `/api/settings`, and gains the preview and confirm, each error shown on its field, a search across every field, a provenance badge per field, and the runtime settings as a read-only section; a field kind gets a new case only when a model needs one, and no form library is added. The palette's settings group generated. The static snapshot gains `settings.json` (schema and values) so Pages renders the same forms read-only; it carries only values whose provenance is a file in git (a model default, the framework file or the instance overlay), and a value that came from the build's environment is left out, so a CI variable never reaches the public site. MCP `fleet_settings`, read-only. No validator runs in the browser: the preview returns pydantic's errors by field path and the page shows each on its field. `/api/contract` and `contract_editing` removed. The service lives in `fleetcore`, so ADR 0006 B5 ports the route as a thin Django view with the rest of the config family.
- **Acceptance:** every write previews and confirms in a Mantine modal (the `test_console.py` rule holds); what lands equals the previewed diff (test); a field not marked `x-edit: console` is refused by the API (test); an invalid value is refused at preview and pydantic's message appears on that field (test); Pages renders read-only; a value overridden by the build's environment is absent from `settings.json` (test); the palette finds "python" and opens `/config/toolchain`; § 15 visual evidence.
- **Guardrails:** never commits; never edits an unmarked key; no GitHub write here (`config sync` stays its own op under § 11); switches are not editable from this page.

### S5 — integrations

- **Scope:** `tools/fleetcore/integrations.py`, building the list from `tokens:`, `ai_auth:`, `observability:`, `_data/mcp_servers.yml`, `clouds:` and the remote console; `GET /api/integrations`; `pages/Integrations.tsx` with one card each (status; what it unlocks, from `/api/capabilities`; credential names and where each comes from; Test, a read-only probe op; Connect and Disconnect through `/api/auth/*`, `/api/github/*` and the browser functions in `api/backend.ts`). `/auth` and `/connect` redirect through `lib/legacy.ts`; the header chips point here.
- **Acceptance:** GitHub is set up from this one page in every mode; every integration's Test runs; a planted secret appears in no response (test); the old routes redirect; § 15 visual evidence.
- **Guardrails:** no new place stores a credential; a value is held only in the input that sends it; writing `.env` still needs the confirm.

### S6 — account preferences

- **Scope:** a Django app `tools/console/backend/preferences/` (model, migration, admin, `GET` and `PATCH /api/v1/me/preferences` with a version for conflicts); a pydantic `Preferences` model whose schema both sides validate against; `usePreference` syncs `account`-scoped keys when someone is signed in; the TUI reads its theme through `fleetcore/client.py`.
- **Acceptance:** a preference set in one browser appears in another after sign-in; signed out and on Pages everything behaves as in S3; the admin lists the rows; the TUI follows the theme.
- **Guardrails:** the schema refuses credentials in preferences; a row never holds fleet configuration (ADR 0006 decision 3).
- **Needs:** ADR 0006 B3 (accounts and sign-in).

### Later

Not committed by ADR 0021: the remaining `fleet.yml` sections, then the other `_data` registries (ports, health thresholds, voices) on the same models and the same page; unknown keys made failures once a section is complete; `variables.*_VERSION` derived from `toolchain:` instead of checked against it; the `src/settings/` module carried to the fleet's front-ends in the FF-0032 shell package.

## Migration map

| Today | After |
| --- | --- |
| `CONFIG_SECTIONS` and `_coerce` in `core_config.py` | the models' `x-edit: console` fields and pydantic validation |
| about 25 private loaders and about 20 `DEFAULTS` dicts | `fleetcore.settings.load()` and model defaults, one reader per PR |
| `GET/PUT /api/config`, `GET/PUT /api/contract` | `GET /api/settings`, `POST /api/settings/{section}/preview`, op `settings-apply` |
| six `.env` parsers, three boolean conventions | `RuntimeSettings` |
| `/auth`, `/connect`, the panel on `/github` | `/integrations` (the old routes redirect) |
| six storage helpers and ten loose keys | `src/settings/` registry and `usePreference` |
| `ThemeToggle` and its effect in `Shell.tsx` | `ThemeProvider` and the header theme menu |
| the hard-coded palette config list | generated from `/api/settings` and the registry |
| the TUI's `self.theme = "bashos-dark"` | the theme preference |

## Guardrails for every phase

- Git stays the source of truth for fleet configuration, and no write is committed by a tool; the person commits.
- A secret value is never returned, logged, exported or stored in the browser beyond its input; tests plant one and look for it.
- Every console write is a preview, a confirm in a Mantine modal and an op that plans again (constitution § 11).
- Switch state stays in `switches:` and changes only through the Switches page and `switches-apply` (§ 17).
- Each phase updates the nearest `README.md` and `SCHEMA.md`, the feature index fragment for what a user can see, `.vscode/launch.json` for a new surface, and `snapshot.STATIC_ROUTES` for a new route.

## Open questions for the maintainer

1. Should the Configuration page also offer "open a pull request" (as Voices does), besides editing the working tree? The plan's default is no until after S4.
2. After S1, should `variables.*_VERSION` be derived from `toolchain:` (one value) or only checked against it? The plan's default is a check first.
3. Where should the loader live for the generators? `.github/scripts/dash-gen/` is the lowest layer of the structure contract and may not import `fleetcore`, and 22 of the 53 modules left in the reader ledger are there. The plan's default, before the first of them moves, is a new lowest layer that holds `yamlio`, `identity`, `instance` and `settings`.
4. Should the Preferences page also be reachable from a header menu, besides the nav? The plan's default is the nav item plus the theme menu in the header.

## Related

- [ADR 0021](adr/0021-one-settings-framework.md) — the decision
- [ADR 0006](adr/0006-django-management-backend.md), [ADR 0011](adr/0011-one-framework-many-instances.md), [ADR 0016](adr/0016-hub-structure-contract.md) — what it builds on
- [DESIGN-HARMONIZATION.md](DESIGN-HARMONIZATION.md), [FRONTEND-PLATFORM.md](FRONTEND-PLATFORM.md) — the shell and tokens the settings module joins
- [CONSOLE-PAGES.md](CONSOLE-PAGES.md) — how the Pages build differs from the local console
