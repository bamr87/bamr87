# NEW — The demo: every repo shows all of itself, from one recording its documents and evidence come from

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-26
- **Proposed by:** Claude Code, at Amr's direction on 2026-12-26: "build into the monorepo constitution and framework a demo requirement that applies to every repo and full end-to-end demo visually, and textually from a sandbox environment that can be showcased throughout the public site. this demo should be the basis/foundation of all documentation and test evidance that can be systematically generated, and covers all features and architectural foundations. everything should be part of the demo."
- **Ratified by:**
- **Affects:** constitution § 39 (new) and § 36.5 (the lite kit gains the demo kit); PRD: one new requirement, declared in [`demo-foundation.yml`](../../features/features.d/demo-foundation.yml)
- **Supersedes:** none
- **Related:** constitution § 10.8 (build, align, and reuse), § 14 (public site), § 15 (evidence), § 24 (visuals in guides), § 36.4 (freeze); standard [docs/DEMO.md](../../DEMO.md)

## Context

The fleet proves its features in three places that do not meet. Tests run in CI and leave a green mark. Scenarios are walked in a browser and leave screenshots under `test/evidence/`, one bundle for each pull request that made them. Documents describe commands and paste their output by hand. Nothing shows a repo whole, nothing says which features no one has ever watched work, and a pasted output is right only on the day it was pasted.

The parts of a better answer already exist: a feature index with stable ids, a browser runner, and a public site. What is missing is one story over them, run for real, that the documents quote.

## Build, align, and reuse review (§ 10.8)

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| [asciicast v2](https://docs.asciinema.org/manual/asciicast/v2/), the recording format of [asciinema](https://github.com/asciinema/asciinema) | GPL-3.0 (the tool; the format is documented and open) | Adopt | One JSON line per event. Other players can show the fleet's recordings, and the fleet did not invent a format. |
| [Playwright](https://github.com/microsoft/playwright), through the verify kit's runner | Apache-2.0 | Adopt | It already walks every scenario. A demo scene names a scenario instead of describing the walk again. |
| [xterm.js](https://github.com/xtermjs/xterm.js) | MIT | Adopt | The console already ships it. It plays the recording on the site with no new dependency. |
| [Mermaid](https://github.com/mermaid-js/mermaid) | MIT | Adopt | GitHub already draws it. The tour and `docs/ARCHITECTURE.md` draw the foundations with it, and the site now draws every Mermaid block it used to show as code. |
| [asciinema-player](https://github.com/asciinema/asciinema-player) | Apache-2.0 | Reference | It is a WebAssembly module, and the site's content security policy does not allow one. |
| [charmbracelet/vhs](https://github.com/charmbracelet/vhs) | MIT | Reference | It turns a script into a GIF of a terminal. A GIF cannot be read by a screen reader, searched, copied or compared, and it needs ttyd and ffmpeg. |
| [runmedev/runme](https://github.com/runmedev/runme) and [nedbat/cog](https://github.com/nedbat/cog) | Apache-2.0, MIT | Reference | Both run what a document contains, so each document is its own source. Here the run is the source and many documents quote it. |
| The join: one manifest over scenarios, tests and commands, its coverage of the feature index and the architecture, the sandbox, and the documents drawn from the record | — | Build | Nothing found does this over a feature index. It is two standard-library-plus-PyYAML files, [`tools/demo.py`](../../../tools/demo.py) and [`tools/demo_sandbox.py`](../../../tools/demo_sandbox.py). |

## Amendment

Add constitution § 39:

> ## 39. The demo
>
> _(amendment `demo-foundation`; standard [DEMO.md](../../DEMO.md); tool [`demo.py`](../../../tools/demo.py))_
>
> 1. **One demo per repo** — every fleet repository, at every tier, keeps one end-to-end demo of itself: a manifest that names the foundations the repo is built on and tells its story in scenes, and the recording of that story.
> 2. **Everything is in it** — every foundation is shown by at least one scene. Every implemented feature is shown by a scene, by its own scenarios or by its own tests, and one that nothing shows fails the check. There is no list of exceptions.
> 3. **To see and to read** — what renders is shown in pictures and what prints is shown as text, so a person, a screen reader and an agent can all follow the whole of it.
> 4. **Recorded in a sandbox** — a recording is made from a clone of a named commit, in a container that holds no credential and no capability, with no network while a scene runs. A recording made any other way is never published. A scene that fails is shown as failed.
> 5. **The source of documents and evidence** — documents quote the recording instead of pasting output or screenshots by hand, and a quote that no longer matches fails the check. A scene is evidence under § 15 and a visual under § 24, and the feature index is proved by the same scenarios and tests the demo runs.
> 6. **On the public site** — the hub's site shows its demo as a page of its own and links every repo's. A repo's own public site (§ 14) carries its tour.
> 7. **Kept true** — a pull request that adds a feature or a foundation also adds what shows it, and one that changes what a scene does records that scene again. Recording spends nothing on AI and has no schedule.
> 8. **Rollout** — the hub is held to this by its drift gate from the start. A repo receives the kit in one pull request, within the limits of § 36.1, and its checks warn until that pull request merges and fail after it. An archived repo cannot be written to and keeps what it has.

In § 36.5, the lite kit that an `experiment`-tier repository carries gains "the demo kit (§ 39)", as it gained the lint kit.

§ 38 is left for the `ui-ux-design-system` proposal, which claimed it first and is still open (#1451), so the two can merge in either order. § 34 stays unused: it is reserved by the draft Django amendment noted in amendment 0042.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-26. As the `build-align-reuse` and `ai-contributor-attribution` amendments did, its pull request adds the slug `demo-foundation` to `_data/fleet.yml` `flow.freeze.allow`. It adds no scheduled workflow and no registered agent. If Amr would rather wait for the freeze to end, the pull request can stay open.

## Consequences

- The hub's own demo comes with this amendment: the manifest, the recording, the tour and the page at `/demo`. Drift check (x) holds the hub to § 39 from the merge.
- A feature entry whose only test is `{ na: … }` no longer counts as shown. In the hub three implemented features were in that position, and each now has a scene.
- Four conformance rules, UPS-QA-70 to UPS-QA-73, report on every repo. They warn (`rollout: warn`) until the fleet has adopted the kit.
- About forty repositories owe one adoption pull request each. None is opened by this amendment. They wait for the `v2` release that carries `fleet-demo.yml`, so that each brings its workflow with it. After that the limits of § 36.1 set the pace, and `tools/fanout.sh --kit demo` opens each one.
- A pull request that adds a feature with a test or a scenario owes nothing more. The next recording picks it up, and until then the check reports it as not yet shown.
- Recordings are committed, so the repository grows with each one. The hub's record stays under the 512 KB limit of the structure contract, and its pictures are compressed and replaced, not kept beside the old ones.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
