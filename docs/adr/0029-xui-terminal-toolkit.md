# ADR 0029 — xui, the terminal toolkit repository: the toolkit layers leave bashOS and the hub for one light repository, moved with their history, while bashOS stays the runtime and OS image and the hub stays the control plane

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1387 (merged 2026-12-18 by @bamr87)
- **Date**: 2026-12-17
- **Deciders**: proposed by an agent after the maintainer asked for a scan of everything terminal, OS and local-tool related in the fleet ("maybe we need a separate repo to house all of it … a tool kit and repo that can build, establish, navigate, monitor full systems and stacks from the terminal and the user's machine"); the maintainer decided on a new repository and its name the same day ("new repo, called xui"); the `bash-365` organisation as its home is this record's proposal; he accepts or rejects the rest of this record by merging the PR that adds it
- **Related**: [docs/TERMINAL-FRAMEWORK.md](../TERMINAL-FRAMEWORK.md) § 9 (decision 1 of 2026-10-01, amended by this record: decision 8), [docs/CONSOLIDATION.md](../CONSOLIDATION.md) (the import recipe: `git filter-repo` plus a merge commit, never a squash), [docs/PLATFORM.md](../PLATFORM.md) and [ADR 0003](0003-fleet-platform-nodes-iac-and-scale-out.md) (nodes), [ADR 0023](0023-edge-only-mac.md) (the edge-only Mac), [ADR 0026](0026-one-fleet-launcher.md) (the one port map the toolkit's exporter stays in), [tools/twindash/README.md](../../tools/twindash/README.md) (hub PR #1273), bash-365/bashos `chui/README.md`, `docs/BOOT.md`, `docs/ONE-OS.md` and `docs/AMRCHY.md`; constitution § 10.5 (hands off the Mac), § 10.6 (read-only tools), § 10.8 (prior art first), § 12.8 (second read), § 14.6 (repository settings are the maintainer's), § 20 (the editor is a front door), § 22 (repository cap)

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

**What was decided before.** [TERMINAL-FRAMEWORK.md](../TERMINAL-FRAMEWORK.md) § 9 decision 1 (owner, 2026-10-01) made bashOS the fleet's terminal framework and `bamr87/bashos` (now `bash-365/bashos`) its home, with TermForge joining as its JavaScript runtime and chui as the environment layer. Its Phase 1 planned a `bashos` core with the AI runtime behind a `bashos[ai]` extra, a `sh/` shell kit and a `spec/` directory of contracts. The status line still read "Phase 0 in progress, 2026-10-01" until this record.

**What happened instead (read-only scan of 2026-12-17 over the hub checkout, its submodules, `gh` metadata and this Mac's `~/.local`).** bashOS absorbed the terminal estate but never split: `chui/` (2026-10-17, squash-merged), `os/` (2026-10-30), `one-os/` (2026-11-13, from one-usb, one commit, no history), an `amrchy/` subtree (2026-11-13, a squashed copy of the 248 MB Omarchy fork, 5,291 tracked files) and `src/bashos/boot/` (2026-12-13). LangGraph is still a base dependency, the `textual<9` ceiling is still there, and TermForge (17.6k JavaScript lines, the fleet's only telnet and TTY server code) is still in bashcrawl. A machine or a shell that wants the terminal tooling today clones an AI runtime and an OS fork whose CI builds 30 GB ISO images.

**Duplication the scan found.** Seven dashboards (the hub's terminal dash, twindash's tmux boards, the Mac's pre-twindash `xe-dash`, the bashOS desktop Health app and `os-health`, the bashOS boot screen, Agents Observe, ryuoctl's dashboard, TermForge's procwatch and agentwatch). Three health-verdict implementations (`os-health`, `~/.local/share/xe-dash/box/health.py`, twindash `health`). Five bootstraps (hub `tools/setup.sh` and `tools/Brewfile`, hub `tools/setup-terminal.sh`, chui `install.sh` and its Brewfile, bashOS `os/install.sh`, one-os's flash wizard). Six remote-access paths to the same box (`xe`, `bashos remote`, `fleetcore/host.py` and `nodes.py`, twindash `session.py`, the one-os remote agent, Claude Desktop's `sshConfigs`) with three tunnel conventions (`xe tunnel` at +10000, the launchd link with `~/.dash-run/x870e.sock`, the hub's planned `node-link`). Three machine descriptions of x870e (`one-os/machines/x870e-dark-hero.yaml`, twindash `machines/x870e.toml`, `_data/fleet.yml` `nodes.hosts.x870e`) that never read each other. Keys v1 and theme v1 exist only in `tools/fleetcore/`, while the bashOS desktop still uses the pre-v1 chords.

**Code with no home in git.** `~/.local/share/xe-dash/box/` on the Mac (2,804 lines across `apps.py`, `net.py`, `health.py`, `exporter.py`, `dash.sh` and `gpu-tools.sh`), which `xe dash`, `health`, `apps` and `net` still run, and the pinned Agents Observe plugin build.

**Stale pointers.** `tools/setup-terminal.sh` cloned `bamr87/bashos` (the old account; GitHub redirects). `tools/tui/run.sh` defaulted to `ssh://forge`, a host retired on 2026-11-29. The Mac's `~/.local/bin/chui` and `twindash` pointed at retired checkouts (`~/github/chui`, whose remote was deleted on 2026-12-17, and `~/github/twindash`, superseded by the hub's `tools/twindash/`). The registry calls `bamr87/amrchy` `maintained: false` while it is pushed weekly and vendored.

**Constraints.** The import rule of [CONSOLIDATION.md](../CONSOLIDATION.md): every move keeps full history (`git filter-repo --to-subdirectory-filter`, then a merge commit or a fast-forward, never a squash); the October squashes cost four repositories their history and were repaired on 2026-12-17. Constitution § 22 caps the `bamr87` account at 42 repositories and pairs every new one with a consolidation; organisations are out of its scope (§ 22.4). Deploys, the Homebrew tap, systemd units on the node and every repository setting are the maintainer's (§ 10.5, § 14.6). A new tool is read-only by default (§ 10.6), and writes stay on the hub console's allowlisted, confirm-gated path (§ 11), which the hub's `fleet` MCP server reaches through the console's job API.

**If nothing is decided.** The toolkit keeps growing inside bashOS and the hub at once (twindash joined the hub four days before this record), the Mac's live `chui` and `xe` keep running from a checkout with no remote, and the `xe-dash` sources stay uncommitted.

## Decision

1. **A new repository, `xui`, holds the fleet's terminal toolkit: build, establish, navigate and monitor systems and stacks from the terminal and the user's machine.** It is proposed as `bash-365/xui`, beside `bash-365/bashos`, so § 22's cap on the `bamr87` account does not apply and no paired consolidation is forced; if the maintainer creates it under `bamr87` instead, § 22.2 applies and he names the repository it absorbs. The maintainer creates it (§ 14.6); an agent never does.

2. **It is a split, built by moving code with its history, not by writing new code.** Each move is a `git filter-repo` of the source with a path rename, landed in `xui` with a merge commit, so `git log` and `git blame` reach the original commits. bashOS stays what its README says it is, the terminal-first AI runtime and the OS image, and the hub stays the control plane of repositories. TERMINAL-FRAMEWORK § 9 decision 1 is amended, not reversed: bashOS remains the framework's runtime and OS image; the toolkit layers move to `xui`.

3. **Layout.**

   | Path | Comes from | Notes |
   | --- | --- | --- |
   | `bin/xui` | new, about 40 lines, bash 3.2 | the dispatcher, usable before any virtualenv exists: `env`, `node`, `twin`, `boot`, `console`, `doctor` |
   | `env/` | bashOS `chui/` | the macOS terminal environment, layout unchanged; `chui` stays the user-facing alias |
   | `node/` | bashOS `chui/custom/xe.zsh`, `chui/bin/xe-alerts`, the Mac's `xe-dash` and `xe-health` launchers | `xui node <machine> <verb>`, the generalised `xe`; every x870e literal (`deck`, `steamdeck.local`, the +10000 tunnel offset, the Klipper and krfb desktop backends, the launchd label) moves into `machines/x870e.toml`, and `xe` becomes an alias for `xui node x870e` |
   | `twin/` | hub `tools/twindash/` | as is, stdlib only; `machines/` moves up one level and is shared with `node/` and `boot/` |
   | `machines/` | `twin/machines/` | one TOML per machine, moved up a level at step 3 and read by `node/`, `twin/` and `boot/`; until then the file is `twin/machines/<name>.toml` |
   | `boot/` | bashOS `src/bashos/boot/` | stdlib already; its `boot.toml` keys fold into the machine TOML |
   | `console/` | bashOS `os/bin/bashos-console`, `os/config/tmux.conf`, `one-os/remote/agent/` | the shared tmux session and the remote session agent; `os/install.sh` keeps calling it; conditional on the amrchy question in decision 6, until then both stay in bashOS `os/` |
   | `legacy/xe-dash/` | the Mac's `~/.local/share/xe-dash/box/` | committed once so the history exists, then retired as twindash collectors absorb what `apps.py` and `net.py` still do alone |
   | `sh/xui.sh` | chui `tui.sh` (`say`, `choose`, `confirm`), one-os `scripts/lib.sh` | the shell kit TERMINAL-FRAMEWORK § 3.6 planned and never wrote: bash 3.2, gum, then fzf, then `select` |
   | `spec/` | hub `tools/fleetcore/keys.py` and `theme.py`, the twindash TOML schema, a copy of bashcrawl's `docs/schemas/terminal-protocol.v2.md` | data files; bashcrawl stays the Line protocol's source until the JavaScript move |
   | `plugin/` | new | a Claude Code marketplace manifest with read-only `/node`, `/twin` and `/boot` commands, and `xui.plugin.zsh` for oh-my-zsh |
   | `packaging/` | the ryuoctl pattern | a Homebrew formula for a `bash-365/homebrew-tap`, `pyproject.toml` for pipx, a PKGBUILD for Amrchy, systemd user units |

4. **How each consumer takes it.** The hub: submodule `projects/xui` with a registry row; `tools/dash twin` and `tools/dash node` become two `case` lines that `exec` the submodule's `bin/xui`; `tools/setup-terminal.sh` becomes a call to `xui env install`; `tools/fleetcore/keys.py` and `theme.py` read `projects/xui/spec/` with a fallback copy until the submodule is initialised everywhere; `tools/observability/prometheus/nodes/x870e/`, the `fleet-node` Grafana board, `tools/tui/`, `tools/fleetcore/`, `tools/console/`, `tools/xe_meter/` and `infra/` stay in the hub. bashOS: submodule `xui/`, with `bashos chui` and `bashos boot` forwarding to it for one release so nothing on the Mac or the box breaks; `os/install.sh` installs `xui console`; the desktop takes keys v1 from `xui/spec/`. The Mac: `brew install bash-365/tap/xui` or `pipx install` from git, then `xui env install`. x870e and later nodes: `xui twin deploy <machine>`, `xui boot install`, `xui console --attach`, one machine TOML per node in the repository. Claude Code: the plugin is read-only; writes stay on the hub console's allowlisted, confirm-gated path (§ 11), which the hub's `fleet` MCP server reaches through the console's job API.

5. **Migration order, smallest first.** (0) Housekeeping: this PR fixes the hub's two pointers; the `xe-dash` sources are committed with the seed; the Mac's two symlinks and `~/github/bashos` are the maintainer's to repoint (§ 10.5). (1) Seed, built 2026-12-17: twindash's own history (the second parent of the hub's import merge 3cf5a5d2, which kept root paths) rewritten with `git filter-repo --to-subdirectory-filter twin` and the hub's one later edit replayed on it; `chui/` from a bashOS clone (`--path chui/ --path-rename chui/:env/`), with the six archived `bamr87/chui` commits (the 2026-12-17 bundle) first, every later bashOS `chui/` change replayed on top with its author, and bashOS's own `chui/` history attached as a second parent; the `xe-dash` sources under `legacy/xe-dash/`. (2) `bin/xui` lands, the hub registers the submodule, then removes `tools/twindash/` and updates its 19 referencing files (the compose service, `_data/ports.yml`, `_data/fleet.yml`, feature HUB-164, `dash-gen/fleet_observe_node.py` and its tests, `xe_meter`, the tools README and SCHEMA, `docs/OBSERVABILITY.md`). (3) `xe` to `node/`, the only new code, and `twin/machines/` moves up to `machines/` for `node/`, `twin/` and `boot/` to share. (4) `boot/`, now that bash-365/bashos#178 is merged. (5) `console/`, if the amrchy question in decision 6 resolves that way. (6) `spec/`, the shell kit fanned out with `tools/fanout.sh` as dry-run PRs, `plugin/` and `packaging/`; the Homebrew formula needs a `bash-365/homebrew-tap` repository, a creation that is the maintainer's. (7) TermForge's telnet and TTY hosts, later, if the JavaScript runtime move is revived; bashcrawl's golden transcripts are the gate.

6. **What this record does not decide**, left to the maintainer and recorded here as open: whether `fleet-observe` and `fleet-infra` (two phase-1 experiments with no tests whose concerns the hub's `tools/observability/` and `infra/` already own) fold into the hub, the scan's condition for honouring the fewer-repositories goal; whether the amrchy-foundation plan proceeds (it decides whether `os/bin/bashos-console` belongs to the toolkit or to an Amrchy layer, and whether the `amrchy` registry row's `maintained: false` is corrected); and whether the Proxmox guests planned behind the X870E are the next machine set, which would give the machine TOML `kind: vm` and `host:` fields before `node/` is written.

## Consequences

**Positive**

- A machine or a shell takes the toolkit with a light clone, a formula or a pipx install, with no AI runtime, no OS fork and no ISO build attached.
- bashOS loses about 7,000 lines and two CI jobs (`chui.yml` and the boot tests) and becomes what its README claims; the hub loses a tool that machines, not repositories, consume.
- One machine file per node, read by `node/`, `twin/` and `boot/`, replaces three descriptions of x870e that never agreed.
- The `xe-dash` sources and the chui history that the October squash dropped get a home in git.
- Keys v1 and theme v1 become data both Textual apps read, the state TERMINAL-FRAMEWORK § 10 ("Not yet converged", item 2) intended.

**Negative**

- This record binds the hub. bashOS's side (the `xui/` submodule, the `bashos chui` and `bashos boot` forwarders for one release, then a major bump) needs bashOS's own decision record and pull request.
- One more repository row: registry, `.gitmodules`, the generated `projects/SCHEMA.md` and README span, `_data/cv_portfolio.json`, an F5 entry in `.vscode/launch.json` (§ 20), a `docs/LOOPS.md` row, and six kit fan-outs (standard-ci, sdlc, schema, prose, verify, agent-context), each a dry-run PR.
- bashOS carries forwarders for a release and then takes a major version bump when `bashos chui` and `bashos boot` go.
- `node/` cannot be generic until the machine TOML has `[ssh]` and `[desktop]` sections; until then `xe` stays a single-machine alias, and twindash's docker and NVIDIA paths stay untested.
- twindash moves four days after it entered the hub (PR #1273), and 19 hub files change twice.
- Every deploy in the plan (rsync to the box, the `twindash-exporter` and `bashos-boot-*` units, the tap repository, the Mac's symlinks) is a step the maintainer runs; an agent prepares the command.
- Scope creep is a risk TERMINAL-FRAMEWORK § 8 names; steps 0 to 2 ship before anyone writes `node/`.

## Alternatives considered

- **bashOS stays the home and executes the never-done Phase 1 split** (`bashos` core, `bashos[ai]`, twindash as `bashos twin`). No new row, but every consumer still clones the 5,291-file `amrchy/` subtree and a repository whose CI builds ISOs, bashOS's hard rules are all about the AI engine, moving `bin/bashos chui|boot` is a major bump either way, and the amrchy-foundation plan wants bashOS thinner, which pulls the other way.
- **The hub as the home** (`tools/twindash/` stays, chui joins `tools/`). The hub is the control plane of repositories and already carries 93,000 lines of runtime; a Mac or a node would clone the whole hub for a terminal environment, and the hub's AGENTS.md rules out a second implementation of anything the console owns.
- **Resurrecting the `chui` name for the whole toolkit.** An archived and now deleted name, and chui is one layer of five.
- **A Homebrew tap and PyPI package published from bashOS without a split.** Distribution without the split keeps every consumer's clone heavy and leaves twindash in the hub.
- **Doing nothing until the Proxmox plan decides the machine set.** The orphans and the stale pointers would stay as they are, and twindash would grow roots in the hub.

## Supersedes / Superseded by

- Supersedes: none. It amends [TERMINAL-FRAMEWORK.md](../TERMINAL-FRAMEWORK.md) § 9 decision 1 (recorded there as decision 8): bashOS remains the framework's runtime and OS image, and the toolkit layers move to `xui`.
- Superseded by: none
