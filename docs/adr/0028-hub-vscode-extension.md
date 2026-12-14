# ADR 0028 — The hub's VS Code extension: a fifth operator surface that attaches to the console's runtime, runs the console's pages from the same source, and adds only what an editor can

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1175 (merged 2026-12-14 by @bamr87)
- **Date**: 2026-12-10
- **Deciders**: proposed by an agent at the maintainer's request (2026-12-10: "review the entire monorepo/harness framework, and build a plan to create a vscode extension that wraps/extends/ports all of the frontend/backend framework functionality into the extension", then, on the plan, "add the first two drafts and start P0", the plan's P0 being phase V0 here); the maintainer accepts or rejects it by merging the PR that adds it
- **Related**: constitution § 10.5 (hands off the Mac), § 10.6 (read-only tools), § 10.8 (prior art first), § 11 (write-back), § 12.3 (gated changes), § 18 and § 33 (design consistency, the toolkit), § 20 (the editor is a front door), § 22 (repository cap), § 25 (MCP lifecycle); [ADR 0005](0005-console-as-fleet-portal.md) (decision 5 and phase P6, which this record refines), [ADR 0006](0006-django-management-backend.md) (decision 6: one identity for every surface), [ADR 0011](0011-one-framework-many-instances.md) (instances), [ADR 0013](0013-console-page-assistant.md) and [ADR 0014](0014-fleet-assistant-baseline.md) (phase P5: a link for VS Code webviews), [ADR 0016](0016-hub-structure-contract.md) (layers and ceilings), [ADR 0023](0023-edge-only-mac.md) (the edge-only Mac); [docs/FRONTEND-PLATFORM.md](../FRONTEND-PLATFORM.md), [docs/COCKPIT.md](../COCKPIT.md), [docs/specs/STACKS.md](../specs/STACKS.md) (the `ext` profile), [docs/specs/QUALITY.md](../specs/QUALITY.md) (UPS-QA-13); bamr87/githubai#156 (the rebuild's `packages/vscode`); the roadmap entries `hub-vscode-extension` and `vscode-extension-kit` (added by this PR, numbered at merge)
- **Tracking**: #1167

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

### Needs assessment

**Who needs what.** The maintainer asked for a VS Code extension that carries all of the framework's frontend and backend functionality. The hub has four operator surfaces and none of them lives in the editor: the dash CLI, the Harness Console's operations and API, the `fleet` MCP server and the console's pages. The editor reaches the hub only through launch entries that start a terminal, so it cannot show a job, a decision or a loop's state, and it cannot ask for a confirm.

**Evidence from the hub (read 2026-12-10).**

- The fleet graph counts 73 dash commands, 86 allowlisted operations, 111 API routes, 75 MCP tools and 53 pages (`tools/dash graph summary`).
- The runtime behind them is about 93,000 lines of Python outside the tests: the console (20,100), `tools/fleetcore/` (12,300), the JEV and weekly engines (23,500) and the generator (37,300). The page is 26,400 lines of TypeScript in 169 files.
- One process owns the gates. The console holds the operation allowlist and the job manager, and the browser page, the terminal dash and the MCP server are its clients ([tools/fleetcore/README.md](../../tools/fleetcore/README.md), "One runtime"). `POST /api/jobs` refuses a writing operation without `confirm`, `tools/dash ops run` exits 3 for the same reason, and the PR queue, the switches and the work board each plan before they apply.
- The console refuses a webview. Its Content-Security-Policy says `frame-ancestors 'self'`, it grants cross-origin access only to the origins it is configured with (the Pages origin by default) and only while a token is set, it answers only loopback `Host` values, and the terminal's WebSocket refuses a request with no `Origin` (`tools/console/app.py`, `tools/console/tui_bridge.py`).
- The page assumes a browser at the console's origin: a `BrowserRouter`, relative `/api` requests, root-absolute assets, the token in `localStorage`, and fourteen `window.open` calls. `EMBEDDED` is true inside any frame and drops the header and the sidebar (`tools/console/web/src/api/backend.ts`).
- The runtime is POSIX-only: a pseudo-terminal for the terminal dash, process groups for jobs, bash launchers.
- The editor front door is hand-kept. `.vscode/launch.json` holds 194 configurations (176 terminal launchers, 18 debuggers and extension hosts) and 32 pickers, and `.vscode/tasks.json` 51 tasks, held equal to the registries by `tools/test_vscode_launch.py`.
- The fleet already ships extensions: zer0-CMS (an activity-bar view and an MCP server definition provider), vs-sonic-pi, label-studio, and sub-packages in bash-365.com and law-ai. The draft rebuild bamr87/githubai#156 has a `packages/vscode` that runs its page over a message transport and asks for a confirm with a native modal. There is no shared kit: UPS-QA-13 names `templates/vscode-extension/` as its seed and marks it a gap.
- ADR 0006's `/api/v1/` is its health and version endpoints only (phase B1), so no generated client exists yet.

**Constraints that do not move.** An editor entry never carries a second implementation of anything the CLI, the console's job API or CI runs (§ 20.1). The § 11 gates hold on every surface. The account holds no new repository (§ 22). Nothing running on the maintainer's Mac changes before an approved deploy step (§ 10.5), and the Mac runs no standing containers (ADR 0023). A new tool is read-only by default (§ 10.6). The MCP server agents use stays registered as `fleet`, and a credential never travels to a client that does not need it (§ 25). Dependencies stay at latest.

**Why now.** ADR 0005 decided this surface on 2026-11-04 (decision 5, phase P6) and nothing of it is built. The githubai rebuild is building the same kind of extension for another product, so the pattern is being settled elsewhere first. Each page, loop and gate added since has added hand-kept launch entries.

### Prior art survey (§ 10.8)

- **Nx Console** (nrwl/nx-console): the editor UI of a monorepo tool, with project and task trees and forms generated from the tool's own schemas, running the workspace's own CLI. Fit: the shape to copy, a surface generated from the runtime's definitions that never re-implements them. Nothing to adopt: it reads Nx workspaces.
- **GitHub Pull Requests** (microsoft/vscode-pull-request-github): review, checkout and comment on pull requests in the editor, signed in through the editor's GitHub session. Fit: adopt for diff review; it is already in `.vscode/extensions.json`. It knows nothing of the fleet's review gate, decisions or plans, so the PR queue stays the console's.
- **GitHub Actions** (github/vscode-github-actions): one repository's runs, logs and dispatch. Fit: adopt per repository, already recommended. The workflow atlas and its lint are fleet-wide and stay the hub's.
- **Container Tools** (microsoft/vscode-containers): containers and images on a host. Fit: adopt, already recommended. The Containers page attributes a container to its project and node, which this cannot.
- **Jupyter** (microsoft/vscode-jupyter): attaches to a running server by address and token, or starts one for the workspace. Fit: borrow the attach-or-start pattern for the runtime modes below.
- **YAML** (redhat-developer/vscode-yaml): lets another extension attach a JSON Schema to a file pattern. Fit: adopt for `_data/fleet.yml`, with the schema `tools/dash config schema` already generates. Already recommended.
- **The editor's own parts**: tree views, tasks, terminal profiles, webviews, secret storage, and MCP server definition providers. Fit: adopt; they are the extension. The editor's built-in browser shows an address in a frame, and the console's policy forbids framing by any other origin, so it is not a way in (read from the policy, not tried).
- **zer0-CMS's extension** (in the fleet): an activity-bar view, commands and an MCP server definition provider. Fit: adopt its MCP registration; it is the one fleet extension that registers a server.
- **githubai's `packages/vscode`** (bamr87/githubai#156, an open draft): one page source with a `Transport` and a `Platform` interface, a bridge with path, method and header allowlists, and a native confirm. Fit: borrow the seams. Not a dependency: it is unmerged and behind its own `main`.
- **HarnessRouter** (from the star radar): one API over several agent harnesses. Not an editor surface. Skip.

**Build versus adopt.** Adopt the editor's extension points, the recommended extensions for the domains they already cover, the STACKS `ext` profile, zer0-CMS's MCP registration and githubai's bridge shape. Build the extension's shell, its runtime manager, the message transport in the console's own page source, and the native views over the console's documents. Do not build a TypeScript port of the runtime, a diff review, or a chat interface.

## Decision

1. **The extension is a fifth operator surface, kept in the hub.** It lives at `tools/vscode/`, in the `surfaces` layer of `_data/architecture.yml` beside `tools/console` and `tools/tui`, built on the STACKS `ext` profile from the kit the roadmap entry `vscode-extension-kit` describes (its skeleton lands with phase V1, so this extension is the kit's first consumer and not one more hand-rolled toolchain). Its identifier is `bamr87.fleet` and its commands begin `fleet.`; from 1.0.0 a command identifier is added, never renamed. No repository is created (§ 22).

2. **Wrap: the runtime stays the console process, and the extension is one more client of it.** Nothing in the allowlist, the job manager or a gate is re-implemented. The extension runs where the checkout is (`extensionKind: workspace`: the Mac, the devcontainer, a remote over SSH, WSL) and activates on a workspace that holds `tools/dash` and `_data/fleet.yml`. It picks one of four modes:

   | Mode | When | What works |
   | --- | --- | --- |
   | Attached | a console answers for this checkout (`DASH_CONSOLE_URL`, else the loopback address or the Unix socket; `/api/health` names the checkout it serves, the test `tools/dash ops` already applies, and `/api/instance` whose fleet) | everything the console allows |
   | Managed | no console answers and the setting allows starting one | the same: `tools/console/run.sh` as a child process on a free loopback port, with a token minted for that process and `DASH_CONSOLE_URL` set; it ends with the window |
   | Command line | the console cannot start | every operation through `tools/dash ops list`, `show` and `run`, with exit codes 3, 4, 5 and 6 shown as what they mean |
   | Snapshot | nothing can run | the static build's documents, read-only |

   Where a console already answers the extension attaches and never starts a second one. The Mac is attach-only (§ 10.5, ADR 0023). Another instance (`FLEET_HOME`, ADR 0011) is read-only for operations, as on every surface.

3. **Every request crosses the extension host, and a webview holds no credential.** A webview speaks a small message protocol (request, response, event, platform call) with an allowlist of paths and methods; the host turns a request into a call on loopback or the Unix socket. The console's frame, origin and host rules do not change. The console's token is kept in the editor's secret storage and appears in no setting, log, message or MCP definition.

4. **The gates stay the console's, and the confirming yes is a native modal.** The host strips any `confirm` a webview sends. For an operation the allowlist marks as writing to GitHub, destroying local data or spending Claude budget, it shows the operation's own description, and the plan's before and after where there is one, in a modal, and sends `confirm` only on a yes. A command that needs a yes typed at a terminal (`tools/dash loop run … --apply`, `protect --apply`, `weekly confirm --apply`) opens in an integrated terminal and is never automated. The extension has no call of its own to GitHub, `git push` or a model, and nothing in it merges, closes, deletes or changes a setting.

5. **Port: the pages are the console's own source, built a third time.** `tools/console/web` gains four seams: a transport (HTTP, snapshot, message), a platform (open outside, confirm, storage, theme), a router mode (in memory), and a declared host in place of the frame test behind `EMBEDDED`. A third build runs in a webview with relative assets. The extension loads the build of the checkout the console serves, so the page and the API are one commit, and carries a packaged copy as the fallback. Each page opens as an editor tab in the chrome-less rendering ADR 0005 introduced for the desktop's windows; the sidebar's place is taken by the native views of decision 6. Colours come from `--vscode-*` through the token file (UPS-FE-06). The Terminal page is not ported: a terminal profile runs `tools/dash tui`. A framed fleet app opens through the launcher at an address the registry declares (ADR 0005 decision 4), never at one a message supplies.

6. **Extend: native views read the console's documents and keep no list of their own.** A status bar item shows the runtime's mode and health, running jobs and waiting decisions. An activity-bar container holds trees for projects (`/api/fleet`), the inbox, decisions (`/api/decisions`), jobs (`/api/jobs`), loops (`/api/orchestration`) and the launcher (`/api/apps`, `fleet-launcher/v1`, the tree ADR 0005 names). The command palette lists the operations from `/api/ops`, or from `tools/dash ops list` in command-line mode, read at run time: the extension's source names no operation. Gate findings (drift, the SCHEMA lint, the workflow lint, the structure contract) appear as diagnostics, and `_data/fleet.yml` gets the generated schema.

7. **Agents reach the hub through the registered server.** The extension offers the `fleet` MCP server through a definition provider, by its existing entry point (`tools/console/mcp.sh`, stdio), with a row in `_data/mcp_servers.yml` and no second configuration file. Write tools stay off unless the operator sets the flags § 11.3 names. A chat participant, if one is built, calls those tools and nothing else. Pairing a session with an editor tab is ADR 0014's phase P5, delivered here as phase V5.

8. **Parity is held by the graph and by a test.** The fleet graph gains a part that reads the extension's manifest, and `tools/dash graph check` reports a console page the extension cannot open. A test holds the manifest equal to the page's navigation, as `tools/console/test_pages.py` holds the static routes.

9. **The seam with githubai.** The hub's extension is built now, in the hub, as ADR 0005 decided. It copies the seams bamr87/githubai#156 proved and depends on nothing in a draft. It builds no native view of a GitHub-generic area (the PR queue, GitHub Projects, Actions, the switches): those pages open as tabs, and their native views belong to githubai's extension under the direction of 2026-12-02. How the two extensions hand off to each other is decided in a phase section added to this record when githubai's extension ships. This record does not change [docs/COCKPIT.md](../COCKPIT.md) or ADR 0011: the extension is a surface of the console's runtime and not another front-door product.

10. **Distribution is a later, separate yes.** CI builds a VSIX and publishes nothing. Installing it in the maintainer's editor is an approved deploy step (§ 10.5). Publishing to the Marketplace or Open VSX needs a publisher credential in the token contract and is the maintainer's decision in phase V6.

11. **What this record does not decide.** Whether entries the extension generates may replace hand-kept launch entries changes § 20.1 to § 20.3 and needs its own amendment, which this record does not propose. Until then `.vscode/launch.json` is unchanged, and the extension adds its own F5 entry and `.vscode/README.md` line as § 20.3 requires.

### Phases

Nothing is implemented by this ADR. Each phase after V0 is its own pull request and a sub-issue of the tracking epic, with scope, acceptance criteria and guardrails (§ 10.2).

| Phase | What it delivers |
| --- | --- |
| V0 (this PR) | this record, the roadmap entries, the epic and its sub-issues |
| V1 | the kit's skeleton and the extension's scaffold; the four runtime modes; the status bar item; the operations palette with the native confirm; the Jobs tree with a job's log and cancel; the terminal dash as a terminal profile; the `fleet` MCP server through a definition provider; a VSIX from CI |
| V2 | the four seams in the page source and its third build; the bridge; every page as an editor tab; the `--vscode-*` mapping; snapshot mode |
| V3 | the native trees (projects, inbox, decisions, loops, the launcher); gate findings as diagnostics; the `_data/fleet.yml` schema |
| V4 | the graph part and the manifest parity test |
| V5 | ADR 0014 P5: a session pairs with an editor tab; an optional chat participant over the MCP tools |
| V6 | the devcontainer preinstall, a remote window on the x870e node, the publishing decision, a snapshot-only build for the browser editor, the kit's conformance check and fan-out |

## Consequences

**Positive**

- The editor can show state and ask for a confirm: a job, a decision, a loop and a gate finding sit beside the code they concern.
- No second implementation: the extension adds a surface and no code path, so a gate fixed in the console is fixed in the editor.
- The page is written once and runs in three places (the console, the public site, the editor), and a transport and a platform seam are what any other host of the page would need.
- The console's security rules stay as strict as they are: no origin is admitted and no frame rule is loosened.
- Agents in the editor get the `fleet` server with no hand-written configuration.
- The fleet's extensions get the kit UPS-QA-13 has been missing.

**Negative**

- A fifth surface to keep equal to the other four. The graph part and the parity test hold it, and they are new code to maintain.
- The page gains a third build target, and every page change has to pass in it.
- A packaged copy of the page can differ from a running console's; loading the checkout's own build avoids that only where there is a checkout.
- Managed mode puts a process manager in the extension: a start that fails, a port that is taken and a child that outlives its window are new failure modes.
- The page's main chunk is about 1.5 MB, loaded by each tab; streams (the live page, the LangGraph chat) need a chunked channel over messages.
- The runtime is POSIX-only, so native Windows is not supported; WSL and the devcontainer are.
- Two extensions will exist once githubai's ships, and the hand-off between them is undecided.
- With no lockfile, two builds of the VSIX a day apart can differ.

## Alternatives considered

- **Port the runtime to TypeScript inside the extension host**, as githubai's rebuild does with its in-process core. About 93,000 lines and a second implementation of every gate, which § 20.1 forbids and [docs/COCKPIT.md](../COCKPIT.md) already excludes. githubai can do it because it is a rebuild with no adopters.
- **Frame the running console in a webview**, the literal reading of ADR 0005's "hosts the shell in a webview". It needs the console to admit a `vscode-webview:` ancestor and to keep its token in the framed page's storage, which loosens the rule ADR 0005 set for a write-capable control plane, and it breaks in a remote window without port forwarding.
- **Let a webview call the console directly** by adding its origin to the console's allowlist. Each webview has its own origin, and the token would have to live in the webview.
- **Run the extension on the local side and reach a remote console** (`extensionKind: ui`). It could not run `tools/dash` in the workspace, so command-line mode and the terminal profile would be lost in the devcontainer and over SSH.
- **Wait for githubai's extension and add the fleet's views to it.** It is an unmerged draft, and the fleet-only areas (the lake, the nodes, the loops, content) do not belong in a product for any repository.
- **Make Gitorio the editor surface.** Gitorio is a browser application; framing it in the editor has the problems of framing the console.
- **Keep generating launch entries only.** A launch entry starts a terminal; it cannot show state or ask for a confirm.
- **A repository of its own for the extension.** § 22 forbids it without a paired consolidation, and the extension is built from the page source it would have to copy.

## Supersedes / Superseded by

- Supersedes: none. It refines ADR 0005 decision 5 and phase P6: the extension runs the shell's pages from the same source over a message transport, where that record said "hosts the shell in a webview".
- Superseded by: none
