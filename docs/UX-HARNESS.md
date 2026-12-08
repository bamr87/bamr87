# UX Harness — continuous UI/UX audit for the fleet

> Continuous UI/UX audit for the fleet: the `ux-audit` kit's computational gate and the hub's critique loop.

> **Status:** v0 kit (`templates/ux-audit/` 0.1.0): the computational gate is real; the hub critique loop is designed here and capped in `_data/fleet.yml` but not wired as a cron yet. **Runtime and live planes** (`tools/console/ux/`, 2026-12-02): the audit of rendered pages against [`docs/specs/FRONTEND.contract.yml`](specs/FRONTEND.contract.yml), its history, its evals, and the paired live session, as `tools/dash ux` and the fleet MCP tools `ux_audit`, `ux_hmr`, `ux_history`, `ux_dev`.

## Why it lives in bamr87

bamr87 is the control plane: `_data/projects.yml` decides **which** repos are in scope, `templates/ux-audit/` defines **what** gets seeded, `_data/fleet.yml` caps **how often / how much**, and leaf repos run the gate. That matches the existing harness pattern (`docs/HARNESS.md`, `docs/HARNESS-OPS.md`).

## Scope rule

A repo is UX-in-scope when:

1. `ux.enabled` is true on its `_data/projects.yml` entry, **or**
2. `ux` is omitted but `live_url` is set and `status` is not `archived` (pilot default).

Out of scope: pure libs/CLIs/content unless they opt in with `ux.enabled: true`.

### `ux:` registry fields

```yaml
ux:
  enabled: true
  tier: active          # active | experiment | content
  surfaces:             # optional override of leaf ux.yml
    - url: https://example.com/
      role: home
  personas: [first-time, returning]
  preview:              # documented for leaf; not executed by the hub
    command: "npm run preview"
    ready_url: http://127.0.0.1:4173/
  baselines: none       # none | visual | journey
```

## Kit

`templates/ux-audit/` (see its README) seeds:

- `ux.yml` manifest example
- `scripts/ux_audit.py` — UPS-FE-60 R1–R13 (stdlib)
- `scripts/collect_evidence.mjs` — Playwright + axe evidence MVP
- `.github/workflows/ux-gate.yml`
- specialist prompts + agent consumption guide

Fan-out is **OPT-IN** (`tools/fanout.sh --kit ux-audit`). Never part of the default standardize artifact set.

## Two planes

| Plane | Trigger | Blocking? | Output |
| --- | --- | --- | --- |
| Leaf computational gate | PR paths touching UI | Yes (R-rules) | annotations / job fail |
| Evidence collector | PR or dispatch | Advisory in 0.1.0 | `evidence/` artifact |
| Hub critique loop | schedule / manual (roadmap) | No — draft PRs only | ranked findings |
| Runtime audit (`tools/console/ux/audit.mjs`) | `tools/dash ux audit`, MCP `ux_audit`, `console-web.yml` (its rules and evals, then every page of the public build in three layouts, with whole-page pictures) | No — every norm `rollout: warn` | findings by check, a verdict per norm and story, the trend |
| Live session (`tools/dash ux serve` + the page bridge) | a person and a paired Claude Code session | No | edits that hot-swap into the person's tab, then a PR |

## The contract: standards, stories, guardrails

[`docs/specs/FRONTEND.contract.yml`](specs/FRONTEND.contract.yml) is the runtime twin of [`docs/specs/FRONTEND.md`](specs/FRONTEND.md), in the shape of the other spec contracts: a **norm** per standard (the adopted `UPS-FE-*` rows a rendered page can be checked for, and proposed `UX-*` norms no spec row states yet), the **checks** that evaluate it, the **limits** those checks use, and the user **stories** each norm protects ("as an operator who opens a page from the nav, I want the page to say it is the page I asked for, so I can find it again"). The checks are DOM reads, so one contract guards the React console, the Jekyll sites and the Django templates alike; a norm that only some platforms can be checked for says so (`requires: [react-vite]`).

Every audit scores each norm (`pass`; `warn` while it carries `rollout: warn`; `fail` once it gates; `unverified` when none of its checks ran) and each story (the worst of its norms). The contract is the guardrail: an agent holds pages to it and proposes a norm it relied on as `status: proposed`, and adopting one into `docs/specs/FRONTEND.md`, or making a norm gate by deleting its `rollout: warn`, is a contract change for the direction side (constitution § 28, § 33.7).

## Evaluated and observed

- **The harness's own accuracy.** `tools/dash ux eval` scores the rules against labelled pages (`tools/console/ux/evals/cases.json`: the before and after of each fix, every false positive the first run reported, the noise filters, the hot-swap lint): precision and recall per check, held at 100% by `node --test tools/console/ux/ux.test.mjs`, which `console-web.yml` runs on every pull request that touches the page or the harness.
- **The UI over time.** Every audit appends its counts, its norm and story verdicts and its findings' signatures to `$HOME/.cache/fleet-ux/history.jsonl`; `tools/dash ux history` and `ux_history` say what is new and what got fixed since the last run of the same audit.
- **The live loop.** The dev server's log records whether each edit hot-swapped or reloaded the tab (a reload ends the pairing); `tools/dash ux dev` and `ux_dev` read it back, so an agent knows its change reached the person's screen.

## The functional walk

The audit reads pages; `tools/dash ux walk` uses them (`tools/console/ux/walk.mjs`). It opens every page the console's nav declares and, with `--apps`, every repo the app portal lists at `/apps/<id>`; on each it selects every tab, opens and closes every disclosure and types into a filter field, and records whether the page loaded, threw, showed an error (on arrival or after a control) or failed one of its own requests, and whether each control responded; a page with more controls than `--controls` (12) says how many were left. It is read-only twice over: it touches three kinds of control, none inside a dialog, the nav or the header, none unnamed or whose name says it acts, and never a plain button, a submit, Enter or a link; and the browser blocks every request that is not a GET, HEAD or OPTIONS, so a control that would write anyway changes nothing and fails its page (a framed page of another origin, such as Grafana, which reads with POST, is blocked as well and is a warning). It runs headless for a gate or a schedule and `--headed` on the desktop for a person to watch, writes a report and a history line per run, and exits 1 when a page failed, or 2 when there was nothing to walk: no nav, or `--apps` and no readable app list. The order in which it touches controls is one function (`policy`); the next step is a local model (the node's Ollama) choosing the next safe action from the page's accessibility snapshot, recorded as roadmap entry `local-llm-ui-explorer`.

## The live plane

`tools/dash ux serve` runs the console page from a branch on a dev server against the running console's API. The person opens it and pairs it with a Claude Code session from the assistant dock (with `HARNESS_MCP_SCOPES=page` for `page_navigate` and `page_click`). The session audits, takes the person's tab to each problem and rings it (`page_highlight`), edits the code, sees the edit land (`ux_dev`), confirms what the person now sees (`page_snapshot`) and re-audits the pages it touched. The skill [`.claude/skills/ux-evolve/`](../.claude/skills/ux-evolve/SKILL.md) is that loop. A page module that exports anything but components reloads the tab on edit and ends the pairing: `ux_hmr` lists them, and the session batches those edits.

### Design record (constitution § 10.8)

- **Need.** The 2026-12-02 session walked the console by hand through a paired page: one page outline per page in the agent's context (up to 40,000 characters each), no record of what had been checked, a reload that silently ended the pairing, and four critical "findings" that were requests the walker cancelled itself. The fleet had standards (`docs/specs/FRONTEND.md`) and a source-level gate (the `ux-audit` kit) but nothing that judged a rendered page's navigation and organization, nothing an agent could call, and no history.
- **Prior art.** axe-core (adopted already, in the kit's evidence collector: accessibility rules, not navigation or organization); Lighthouse CI (performance and accessibility budgets, UPS-FE-53: borrowed as the shape of a budgeted check); pa11y (an axe runner: nothing to add over axe); Playwright (adopted: the browser for the walker, as for `verify/`); Storybook and Chromatic (component and visual review: the § 33 toolkit already places them; they do not walk an information architecture); React's own `validateDOMNesting` (read through the console: it found the invalid nesting on five pages).
- **Build vs adopt.** Build the runtime rules (no tool above checks that a page's heading matches the nav that opened it, that two choices read differently, or that a section is scannable) and the live loop; adopt Playwright and the page bridge; keep axe in the kit and add its results as checks of the same contract when a leaf adopts both. Small, dependency-free judgement (`rules.mjs`, pure functions) so it is testable and portable.

## Caps (`_data/fleet.yml` → `ux_audit:`)

Keep critique under the same throughput/budget discipline as other harnesses. Defaults are conservative; raise deliberately.

## Roadmap

1. ~~Schema + kit MVP~~ (this change)
2. Fan-out to pilot live_url repos
3. `dash-gen` → `_data/ux_registry.yml` + `/ux/` dash page (the audit's history is its first input: `ux_history`)
3a. ~~Runtime audit, contract, history and live session~~ (`tools/console/ux/`, 2026-12-02); next: axe results as contract checks, the audit against each leaf's `live_url`, the history in the lake
4. Hub critique workflow with specialist prompts and re-gate
5. Visual baselines (UPS-FE-61) where leaves opt in

## References

- `docs/specs/FRONTEND.md` — UPS-FE-50…61
- `templates/ux-audit/` — kit
- `bamr87/law-ai` `scripts/ux_audit.py` — app-specific reference rules
