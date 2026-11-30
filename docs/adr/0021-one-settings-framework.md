# ADR 0021 — One settings framework: every setting declared once as a typed model, and the console's Settings built from it

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1023 (merged 2026-11-30 by @bamr87)
- **Date**: 2026-11-29
- **Deciders**: proposed by an agent at the maintainer's request (2026-11-29: rebuild the settings and configuration framework for the monorepo and the console's UI/UX on standard libraries, so configuration, settings and personalization are managed through the console and integrated across the platform; "seamless integrations, configurations and other administrative functions … keep it simple")
- **Related**: constitution § 17 (switches have one source), § 18 (one design language, one shell); [ADR 0006](0006-django-management-backend.md) decision 3 (git holds what the constitution governs; the database holds what git never held) and phase B3 (accounts); [ADR 0011](0011-one-framework-many-instances.md) decision 3 (defaults plus an overlay); [ADR 0016](0016-hub-structure-contract.md) decision 6 (one loader for `_data/fleet.yml` in the lowest layer); roadmap FF-0032 (the shell); the plan [docs/SETTINGS.md](../SETTINGS.md)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

The hub has one control-plane file and no settings framework. The full inventory is in [docs/SETTINGS.md](../SETTINGS.md#what-exists-today); the forces are these.

- **The file has no schema.** `_data/fleet.yml` is 4,529 lines in 40-odd sections. Three sections carry their own version marker (`switches/v1`, `learning/v1`, the harness standard); the file as a whole is validated by nothing. `schemas/` holds one event schema and no config schema.
- **Everyone reads it their own way.** More than 50 non-test modules open the file themselves through about 25 private `load_config` / `load_fleet` functions, each with its own error handling, and about 20 `DEFAULTS` dicts restate values the file already holds. Tests hold the copies equal after the fact. `fleetcore/yamlio.py` caches the read but types nothing, and only `console/core.py` reads through ADR 0011's overlay (`fleetcore/instance.py`).
- **One value is written three ways.** Node "20" is in `toolchain:`, in `variables.NODE_VERSION`, and as a literal fallback in eight reusable workflows (`inputs.x || vars.Y || '20'`); nothing ties them together, and the console's editor says CI falls back to `toolchain:`, which it does not.
- **The environment is read ad hoc.** About 150 variable names are read with `os.environ.get` across about 80 files, through six separate `.env` parsers and three conventions for a boolean. Django's `settings.py` parses `DATABASE_URL` by hand.
- **The console's Settings are three pages that overlap.** Config is a hand-kept allowlist of about 90 knobs (`CONFIG_SECTIONS` in `tools/console/core_config.py`) validated by regular expressions; it saves with a direct `PUT` and shows the diff after the write, while switches, voices and the work board each preview first, in three different ways. GitHub is connected from three places (`/auth`, the panel on `/github`, `/connect`). The command palette's config list is hard-coded and misses two of the eleven sections. `/api/contract` duplicates `/api/config`.
- **Personal preferences have no home.** Ten browser keys sit behind six storage helpers, unnamespaced on the `github.io` origin every Pages site shares, and no page lists or resets them. The theme toggle cannot return to "auto", and the code that keeps fleetcore's `data-theme` in step with Mantine lives inside the toggle button, so an embedded Desktop frame can disagree with its parent. The TUI's theme is hard-coded dark. Django has no models yet, so nothing is kept per person.
- **The config form is fed by a list written twice.** `pages/ConfigPage.tsx` already renders each field from its kind (a checkbox, a select, a number input, a text input), but the fields it renders come from `CONFIG_SECTIONS`, written by hand beside the file it describes. Every one of the 92 editable fields is a single value (41 integers, 15 booleans, 12 decimals, 11 crons, 5 versions, 4 plain values, 3 choices, one list), the nested ones addressed by a dotted path such as `caps.max_turns`.

ADR 0016 already names "one loader for `_data/fleet.yml` in the lowest layer" as the third repair and says splitting the file is small only after it. ADR 0011 already split defaults from the instance overlay but left the readers on the raw file. Without a decision, every new loop adds another private loader, another defaults dict and another hand-built form.

## Decision

1. **Four kinds of setting, and each keeps its home.** Nothing moves between homes; a database row never overrides a file (ADR 0006 decision 3); switch state stays in `switches:` (§ 17.2).

   | Kind | Examples | Lives in | Changed by |
   | --- | --- | --- | --- |
   | Fleet configuration | `_data/fleet.yml` sections, later the other `_data/*.yml` registries | git | the console's form, the CLI or an editor; reviewed as a diff, committed by a person |
   | Runtime settings | `DASH_CONSOLE_*`, `HARNESS_*`, `DATABASE_URL`, ports | the environment and `.env` of one deployment | the operator, in `.env`; the console shows them read-only |
   | Integrations | GitHub, Claude, a remote console, the observability planes, MCP servers, clouds | credential names in `fleet.yml` `tokens:`; values in the environment, `.env`, GitHub secrets, `gh` or a browser session | the console's Integrations page, through the endpoints that exist today; a value never leaves the server |
   | Preferences | theme, open nav sections, recent pages, terminal font, assistant mode | the browser; the account once ADR 0006 B3 lands | the person, instantly |

2. **Every setting is declared once, as a pydantic model.** A new package, `tools/fleetcore/settings/`, holds one pydantic v2 model per `fleet.yml` section: type, default, description, constraints and UI hints (`json_schema_extra`: `x-edit: console | file`, `x-widget`, `x-docs`). Everything else is derived from it: validation, the defaults the private `DEFAULTS` dicts restate today, a JSON Schema in `schemas/settings/` (generated, drift-checked), `tools/dash config explain`, the API, the console form, the palette entries, and completion in VS Code through the `redhat.vscode-yaml` extension the workspace already recommends.

3. **One loader.** `fleetcore.settings.load()` reads through `yamlio`, merges the framework defaults and the instance overlay through `instance.py` (ADR 0011), validates, records where each value came from (model default, framework file, instance overlay, environment), and caches the result. It is ADR 0016's one loader. Unknown keys warn until a section's model is complete, then fail. The modules that parse the file themselves are listed in a ledger that only shrinks (ADR 0016's mechanism), and each one moves in its own pull request, deleting its `DEFAULTS` dict as it goes.

4. **One runtime settings object.** `fleetcore.settings.runtime.RuntimeSettings` (pydantic-settings) reads the environment and `.env` once, with secrets typed `SecretStr`. The FastAPI app, Django's `settings.py`, the MCP server, the TUI and JEV read it, and the six `.env` parsers and three boolean conventions go. The console shows each runtime setting's name, source and value, redacted when it is a secret.

5. **One write path for everything the console changes.** Preview returns a `plan_id` and the exact diff; the person confirms in a Mantine modal through `runOp`; the op plans again and refuses if anything moved; ruamel writes back only the touched keys; an audit line and a fleet activity event are recorded; nothing is committed. This is the path switches already use, lifted into `fleetcore/settings/write.py` and shared. The fields a form may edit are those marked `x-edit: console`, which replaces `CONFIG_SECTIONS` while keeping it an allowlist.

6. **One settings module in the frontend.** `tools/console/web/src/settings/` holds three parts the whole console uses: a typed registry of every browser key with a `usePreference` hook on Mantine's `useLocalStorage` (keys namespaced, the ten existing keys migrated once, credentials session-scoped by default); a `ThemeProvider` with auto, light and dark that is the one place `data-theme` and Mantine are kept in step, applied before first paint by a same-origin script (allowed by `script-src 'self'`; no inline script); and the `useSettings` query hooks behind `api()`. It imports nothing console-specific, so the FF-0032 shell package can carry it to the fleet. **No form library is added.** The Configuration page keeps the renderer it has (the `switch` in `pages/ConfigPage.tsx` that maps a field's kind to a Mantine input), fed from the models instead of `CONFIG_SECTIONS`; a kind gets a new case only when a model needs one. Validation stays on the server: the preview step runs pydantic and returns its errors by field path for the page to show on each field, so no validator runs in the browser and the console's CSP is untouched.

7. **The Settings section has three pages.** It stays nav section 9 (key `9`).

   | Page | Route | Works on Pages |
   | --- | --- | --- |
   | Preferences | `/settings` | yes: browser only |
   | Configuration | `/config`, `/config/:section` (kept, so the seven pages that link into it keep working) | read-only, from the snapshot; editing needs a connected console |
   | Integrations | `/integrations`; `/auth` and `/connect` redirect to it | the browser's own GitHub token and console connection; the rest needs a console |

   The palette's settings group is generated from the settings index and reaches every field and preference. Switches stay under Harnesses (they are operations, not configuration), and Django's admin stays the administration of database records; the console does not rebuild either.

8. **Integrations are derived, not registered again.** `fleetcore/integrations.py` builds the list from what is already declared (`tokens:`, `ai_auth:`, `observability:`, `_data/mcp_servers.yml`, `clouds:`, the remote console): each entry names its credentials, its status, a read-only probe op, the connect and disconnect actions that exist today, and its doc.

9. **Account preferences follow sign-in.** After ADR 0006 B3, a Django `preferences` app keeps one row per user (a JSON document validated by the pydantic `Preferences` model, and a version) behind `/api/v1/me/preferences`, with the admin over it. The hook syncs account-scoped keys when someone is signed in; signed out and on Pages nothing changes. The TUI reads its theme the same way through `fleetcore/client.py`.

### Libraries

| Side | Added | Kept |
| --- | --- | --- |
| Python | `pydantic` (declared; today it arrives only through FastAPI), `pydantic-settings` | `ruamel.yaml`, PyYAML, Django |
| Web | none | Mantine and its hooks, TanStack Query, React Router |

All unpinned, per the always-latest policy. Two packages in all, both Python and both the common, maintained choice for their job; neither brings a second configuration vocabulary.

### Phases

Each phase is its own pull request and becomes a sub-issue of the tracking epic opened after acceptance (constitution § 10.2). Scope, acceptance and guardrails per phase are in [docs/SETTINGS.md](../SETTINGS.md#phases).

| Phase | Delivers | Needs |
| --- | --- | --- |
| S0, this pull request | This record and the plan | — |
| S1, schema core | `fleetcore/settings/` with models for the eleven console-editable sections (`toolchain` and `variables` among them) plus `hub`; the one loader; the generated schema and its drift check; `dash config validate`, `schema` and `explain`; `CONFIG_SECTIONS` derived from the models with `/api/config` unchanged; the parser ledger | — |
| S2, runtime | `RuntimeSettings` read by the console, Django, MCP, TUI and JEV; the six `.env` parsers removed; runtime settings shown read-only | S1 |
| S3, preferences | `web/src/settings/` registry, hook and `ThemeProvider`; the Preferences page; key migration | — (can run beside S1) |
| S4, configuration | `/api/settings` (index, schema, values, provenance) with preview and the `settings-apply` op; the Configuration page fed from it, with preview, confirm, errors on their fields, search and provenance; the generated palette group; `/api/contract` removed | S1, S3 |
| S5, integrations | `fleetcore/integrations.py` and the Integrations page; `/auth` and `/connect` redirected | S2, S4 |
| S6, account preferences | the Django `preferences` app, `/api/v1/me/preferences`, sync in the hook, the TUI's theme | S3, ADR 0006 B3 |

Later, and not committed by this record: the remaining sections and the other `_data` registries (ports, health thresholds, voices) on the same models and form, unknown keys turned into failures, and the settings module carried to the fleet in the FF-0032 shell package.

## Consequences

**Positive**

- A setting is added in one place and appears with validation, a default, a description, an editor, a palette entry and editor completion; nothing else is written by hand.
- About 25 private loaders, about 20 defaults dicts and six `.env` parsers go; the tests that hold copies equal shrink with them.
- Every console write previews before it writes, in one flow the person learns once.
- Preferences become visible, resettable, namespaced and, once signed in, portable; the theme stops flashing and stops disagreeing between frames.
- GitHub, Claude and the other connections are managed from one page that shows what each unlocks and never shows a value.
- Validation has one implementation, pydantic on the server; the browser shows its messages on the field, so a value cannot pass one side and fail the other.

**Negative**

- `pydantic` becomes a declared dependency of `dash-gen` and of CI runs that load settings (one wheel).
- The generated schema is one more drift check, and the model and file must move together.
- The console keeps owning its field renderer, one `switch` over field kinds. A nested section, which no editable field is today, needs a case added when one first appears.
- Errors appear at preview rather than on each keystroke, except for what the input itself enforces (a number field, an enum's choices, a required value).
- Modelling a 4,500-line file takes many small pull requests; until the last one lands, some readers still parse the file themselves.
- New and redirected routes touch `snapshot.STATIC_ROUTES`, `lib/legacy.ts` and the literal-string checks in `test_pages.py`.

## Alternatives considered

- **Dynaconf, or Hydra with OmegaConf** — each adds a second configuration vocabulary on top of the YAML and emits no JSON Schema, so forms and editor completion would still be written by hand.
- **Hand-written JSON Schema with the `jsonschema` library** — the schema and the Python types would be written twice; pydantic writes the schema from the types.
- **react-jsonschema-form with its Mantine theme (`@rjsf/mantine`)** — the first draft of this record. It is generic and handles deep nesting, but it brings five packages, its ajv validator compiles with `new Function` (so it must be precompiled at build time under the console's `script-src 'self'`), and cron, version and model fields would need custom widgets anyway. Every editable field is a flat value, which the Configuration page already renders.
- **A new renderer on `@mantine/form`** — the second draft. One package instead of five, but it rewrites a page that already renders every editable field, and the page's own state is enough for a form this size.
- **JSON Forms** — no maintained Mantine renderer set, so the console would carry its own renderers.
- **react-hook-form with zod** — the schema would be restated in TypeScript, a second source to drift.
- **Configuration in the Django database** — contradicts ADR 0006 decision 3 and § 17.2; git stays the source and the review gate.
- **OpenFeature or a feature-flag service** — the switch map is already the fleet's flag system; a second would split § 17's single source.
- **django-environ** — serves Django only; `RuntimeSettings` serves the console, MCP, TUI and JEV too.
- **Split `fleet.yml` into files first** — ADR 0016 orders one loader first; after S1 a split changes one function.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
