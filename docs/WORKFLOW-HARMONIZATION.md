# Workflow harmonization

> The 2026-12-18 review of every GitHub Actions workflow in the fleet (485 files in 44 repositories) and the plan that follows from it: subtract first, converge the kit layer, consolidate the copied families, then hold names, comments and output to one short contract.

|  |  |
| --- | --- |
| **Read** | The hub's 50 workflows, 42 of the 43 owned registry repositories and `bash-365/.github`, at each default branch's head on 2026-12-18. `schema-lang` could not be read. `skills` and `archify` are external upstreams and were not read. `amrchy` is a fork: its 8 workflows are its upstream's, so they are counted here and exempt from the plan. |
| **Method** | Every file parsed with the atlas's own `parse_workflow()` and `lint_workflow()` ([WORKFLOW-ATLAS.md](WORKFLOW-ATLAS.md)), plus a one-off count of names, comments, references and output. The 300 newest issue and pull-request comments of four repositories were read for what workflows actually post. No run history was read: the lake was not on the machine. |
| **Earlier passes** | [WORKFLOW-OPTIMIZATION.md](WORKFLOW-OPTIMIZATION.md) (minutes and waste), [ADR 0007](adr/0007-workflow-studio.md) (status you can trust), the 2026-12-10 CI/CD survey (#1178, closed in the backlog reset; its open slices are #1179, #1180, #1182, #1183, #1185, #1186, #1187). This pass covers what those did not: structure, names, comments and output. |
| **Rules it serves** | Constitution § 10, § 12, § 17, § 19 and the proposed § 36 ([#1389](https://github.com/bamr87/bamr87/pull/1389)); [BRANCHING.md](BRANCHING.md); UPS-QA-20, 21, 22, 30 and UPS-WORK-10, 17 ([specs](specs/README.md)); the [workflow standards](../.github/workflows/README.md#standards). |

This is a plan, so it is deleted when it has shipped (UPS-DOC-06). Nothing here changes a rule: the conventions under [The contract](#the-contract) become rules in phase 4, in the pull request that changes the standards and the atlas.

## What the review found

### Already consistent

- Seven kit workflows are 227 of the 485 files: `ci` 40, `claude` 37, `conformance` 34, `release` 32, `markdown-oneline` 30, `pr-review` 29, `verify` 25.
- 478 files are kebab-case `.yml`. `actions/checkout` is at `v7` in 478 of 491 uses, and 40 of the 44 repositories carry Dependabot.
- 410 files set a concurrency group, 465 set top-level permissions, and every scheduled workflow that reaches a model reads a kill switch.
- The hub's own tree has no atlas error and five warnings.

### Structure

| Finding | Evidence |
| --- | --- |
| The kits moved and the copies did not | `pr-review` 0.1.0 in 26 of 28 copies (kit 0.5.0); `agent-context` 0.7.0 in 33 of 35 (0.8.0); `verify` 0.1.0 ×9, 0.2.0 ×2, 0.3.0 ×13 (0.3.1); `sdlc` 0.1.0 ×19 (0.2.1); `ai-runner` 0.2.0 ×8 (0.4.1). `fanout.yml` is dispatch-only and nothing runs `--upgrade`. |
| `ci.yml` is a thin caller in half the fleet | 20 are the kit's caller, 13 added their own jobs to it (Rust, Go, Kotlin, Terraform, Docker) because `standard-ci.yml` detects only Node, Python and Ruby, and 7 are bespoke (`zer0-mistakes` 595 lines, `law-ai` 517). An edited copy is skipped by every later upgrade (UPS-QA-20). |
| `markdown-oneline.yml` is copied, not called | 30 full copies, 8 variants, 2,533 lines. |
| Two sites carry the same pipeline twice | `year-of-ai.github.io` and `ai-world-view.github.io` share 14 workflows beyond the kit set (5,668 lines); 10 of the 14 pairs have drifted apart. |
| One job has many homes | AI review of a pull request: at least 10 workflows beside the fleet's `pr-ai-review.yml`. Issue automation: the hub's pipeline, the `issue-autopilot` kit, two copies of it and at least five more. Auto-merge: 8 workflows in 5 repositories. Deploying a site: 8 file names. CodeQL: 7 copies under 2 names. `release-please.yml` exists as a reusable workflow in the hub (26 callers) and in `bamr87/.github` (3 callers). |
| Experiment repositories carry the full kit | 15 experiment-tier repositories hold 89 workflow files, 63 of them beyond the lite kit of `ci.yml` and `claude.yml` (§ 36.5). 54 of the 63 are heavy-kit callers. |
| Logic lives in YAML | 15 files are over 450 lines (`issue-pipeline.yml` 1,174, `quest-perfection.yml` 1,078), and 10 files hold a single `run:` block of more than 80 lines. |
| One caller was seeded unrendered | `bash-365/posthog-xe` `release.yml` triggers on `branches: [__DEFAULT_BRANCH__]`, so a push to `main` never starts it. |

### Names

| Finding | Evidence |
| --- | --- |
| The display name has five styles | One capitalised word 176 (`CI`, `Release`), the file stem 107, Sentence case 71, Title Case 70, an emoji prefix 50 (`it-journey` 26, the hub 19), lowercase 9. The hub alone uses four: `🩺 Fleet Pulse`, `fleet-verify`, `Fleet PM review`, `prettier`. The kits disagree with each other: `CI`, `PR review`, `markdown-oneline`, `evolve`. |
| One job has several names | `zer0-doctor.yml` has three display names across five callers; CodeQL is `codeql.yml` and `codeql-analysis.yml`; a site deploy is `pages`, `deploy-pages`, `deploy`, `docs`, `cv-publish`, `deploy-lsat-pages`, `sync-gh-pages` or `azure-swa`. |
| A write token has more than 15 names | `FLEET_TOKEN` in 42 files, `LIFECYCLE_PAT` 14, `PAT_TOKEN` 13, `AUTO_PR_GITHUB_TOKEN` 13, then seven `<WORKFLOW>_GITHUB_TOKEN` names and at least four one-offs. Each is one more credential to expire. |
| A kill switch reads two ways | All are `<NAME>_ENABLED`, but 38 read `== 'true'` (off when unset) and 33 read `!= 'false'` (on when unset). The name does not say which. |
| The bot signs commits under 11 names | `github-actions[bot]` in 61 places, the fleet's `bamr87-bot` in 2, and nine ad-hoc names such as `lifehacker-triage[bot]` and `claude-grow` (UPS-QA-30). |
| Stragglers | 3 `.yaml` files (`README`), 7 `factory--*.yml` files with a double dash, and 19 concurrency groups keyed on `github.workflow`, which is the display name. |

### References

| Finding | Evidence |
| --- | --- |
| 49 references to a fleet workflow or action at `@main` | 46 files in 21 repositories (UPS-WORK-10): `claude-run` ×11, `fleet-verify.yml` ×10, `ai-lane.yml` ×9, `zer0-CMS` workflows ×8, `claude-auth` ×6, `bamr87/.github` ×3, `fleet-conformance.yml` ×2. Three are the hub's own `weekly-*.yml` callers, which [WORKFLOW-VERSIONING.md](WORKFLOW-VERSIONING.md) says call by local path. |
| About 270 literal toolchain versions | Python 3.12 ×83, 3.x ×35, 3.13 ×14, 3.11 ×6; Node 20, 22, 24 and 26; Ruby 3.3 ×59, 3.2 ×9, 3.4 ×2. 48 read a variable or an input, which is the rule (UPS-QA-21). |
| Two pinning rules | The standard says actions ride major tags, and the atlas fails a SHA; the open #1183 asks for 95% SHA pins. Both cannot hold. Today 1,396 references are major tags and 8 are SHAs. Settled by decision 2 below. |
| About 25 stale action majors | `checkout@v5` ×8, `upload-artifact@v4` ×4, `download-artifact@v4` and `v5` ×5, and single uses of six more. |
| Triggers GitHub refuses, or the standard avoids | `pull_request_target` in 3 files, refused since 2026-12-02 (#1179). `workflow_run` in 8 files outside the sanctioned `pr-review` stub. |

### Branch and delivery rules

| Rule | What the files do |
| --- | --- |
| A merge commit, never a squash (§ 12.2) | Six workflows squash: `it-journey` `content-auto-merge`, `cms-daily-loop` and `dependabot-auto-merge`; `zer0-mistakes` `issue-pr-auto-merge` and `auto-merge`; `gitorio` `factory--gitorio-factory-4`. A seventh, `githubai` `claude-auto-merge.yml`, squashes unless told otherwise. |
| An automated review never approves (§ 19.5) | `githubai` `claude-auto-merge.yml` runs `gh pr review --approve`. |
| Nothing is pushed to `main` | 23 bare pushes in 4 repositories (`year-of-ai` 10, `ai-world-view` 9, `it-journey` 2, `zer0-mistakes` 2). `publish-data` is a hub-local action, so a spoke has nothing shared to call. |
| One trunk | 6 files still trigger on `master` (`it-journey` 4, `fredgar-ai` 2) and one on `develop` (`bashcrawl` `ci.yml`); none of those branches exists. (`githubai` `agent-handoff.yml` triggers on pushes to `claude/**` on purpose: it hands a session branch on.) |
| A pull request that must run CI is not opened with the job token | 6 sites in 4 repositories. |
| Every model call is capped | 33 Claude call sites carry no dollar cap (`lifehacker.dev` 13, `it-journey` 11, `gitorio` 4, `zer0-mistakes` 4, `csv-vscoode` 1), and 12 scheduled sites lack the usage-limit pairing. |
| Least privilege and a timeout | 151 of 553 jobs set no timeout, in 21 repositories. 85 files grant `contents: write` at the top level where a job should. |
| The factory does not grow (§ 36.4) | 114 scheduled workflows exist: the hub 23, `it-journey` 15, `bash-365.com` 13, `lifehacker.dev` 12, `zer0-mistakes` 10. Ten fire on the hour, all in spokes. |

### Comments in the files

- **A quarter of every workflow is comment.** 14,958 of 59,418 lines. The header alone has a median of 11 lines; 63 files carry 26 or more, and the longest is 99 lines on a 322-line file (the hub's `python-tests.yml`).
- **Headers hold history.** They record incidents, run ids, timings and pull-request numbers, whose home is the topic document or the commit message (UPS-DOC-01). A hub loop is described in four places: its header, its row in the workflows README, its row in [LOOPS.md](LOOPS.md) and its own document. The README still says the hub has 31 workflows; it has 50.
- **43 files have no header** (`year-of-ai` 10, `ai-world-view` 7, `it-journey` 6, `rewind-arcade` 4), and 180 of about 1,470 `run:` steps have no `name:`.
- **Kit callers carry template residue.** A rendered caller says "main is substituted with the repo's default branch on adoption", some name the retired `standardize-fanout.yml`, and eight `evolve.yml` copies still say "fill the four `__PLACEHOLDERS__`".
- **Decoration.** 266 banner lines in 63 files, 690 emoji in 122 files, and 83 emoji step names, 63 of them in `it-journey`.

### What workflows post and print

- **Checks comment on pull requests by themselves.** 30 workflows in 11 repositories, 8 of them through a sticky-comment action (§ 19.1 to 19.3). In `it-journey` four workflows post five kinds of comment; 235 of its 300 newest comments are the bot's, 238 carry no marker, 31 were edited in place and one thread collected 14.
- **A cost table is posted on every AI pull request in `lifehacker.dev`.** 132 of its 300 newest comments, with the data stored in the comment as base64. § 19.8 sends cost tables to the job summary. Those comments, and 52 repeats of one `auto-update` message on a single pull request, are posted as `bamr87`, which § 19.5 rules out.
- **The signature is rare.** `fleet:source=` (§ 19.4) is on 0 of `lifehacker.dev`'s 300, 8 of `it-journey`'s and 61 of `zer0-mistakes`'.
- **Summaries have no common shape.** 99 files write a job summary and 271 write neither a summary nor an annotation. Headings mix `##` and `###`, and most open with an emoji and a title, not an outcome.
- **Issues and artifacts.** 36 `gh issue create` sites in 9 repositories, where the hub's rule is one tracking issue per concern through `upsert-issue`, also hub-local. Artifacts are kept for 1, 3, 7, 14, 30 or 90 days.
- **Green that did nothing.** 265 `|| true` and 101 `continue-on-error: true`, and `standard-ci.yml` can pass without testing anything (#329).

## The contract

One page of conventions, each held by an atlas rule in phase 4. Rules that already exist are linked, not restated.

### What a repository carries

A workflow file in a spoke is one of two things. A **caller** runs a fleet job: it is the kit's file, byte for byte, calls the hub at a tag and is never edited in the repository. A **product workflow** is the repository's own build, test, deploy or content loop. A copy of fleet logic is neither, and is a defect.

| Tier | Callers |
| --- | --- |
| experiment | `ci.yml`, `claude.yml` (the lite kit, § 36.5), plus `release.yml` (UPS-REPO-21, and each repo's own constitution) and `markdown-oneline.yml` (UPS-QA-05); `verify.yml` only where it starts the app and runs scenarios |
| active | the lite kit, `pr-review.yml`, `release.yml`, `conformance.yml`, `markdown-oneline.yml`; `verify.yml` with an app; `site-quality.yml` with a site |
| fork | its upstream's own |

### Names

| Thing | Rule | Example |
| --- | --- | --- |
| File | Kebab-case `.yml`. A fleet job has the kit's name; a product workflow is `<area>` or `<area>-<verb>`. The stem is the workflow's id everywhere below. | `ci.yml`, `pages.yml`, `content-review.yml` |
| Common jobs | One name each: `ci`, `release`, `pages` (a site), `deploy` (an app), `codeql`, `link-check`, `site-quality`. | `pages.yml`, never `deploy-pages.yml` |
| `name:` | The stem in plain words: sentence case, no emoji, no parentheses. A reusable workflow keeps its stem, so a caller's check reads `ci / standard-ci`. | `Fleet pulse`, `PR review`, `standard-ci` |
| Job id | A short kebab noun or verb. A kit's job ids never change: they are the check names a ruleset requires. | `ci`, `build`, `deploy` |
| Step | Every `run:` step has a `name:`, imperative and in sentence case. | `Run the drift gate` |
| Kill switch | `<STEM>_ENABLED`, projected from `_data/fleet.yml` so it is never unset (§ 17.2). | `FLEET_PULSE_ENABLED` |
| Concurrency | `<stem>-${{ github.ref }}` for a gate, `<stem>` for a loop. Never `github.workflow`. | `ci-${{ github.ref }}` |
| Write token | `FLEET_TOKEN`, or the release app. No per-workflow PAT. |  |
| Artifact | `<stem>-<what>`, kept 14 days unless the workflow says why. | `verify-evidence` |
| Commit identity | The fleet bot and its noreply address (UPS-QA-30). |  |

### References

The existing rules, with the gaps closed: fleet workflows and actions at `@v2` and never `@main` (UPS-WORK-10); the hub calls its own by `./`; the hub is the one home for a fleet reusable workflow, and a product workflow other repositories call is tagged by its owner; toolchain versions from `vars.*` (UPS-QA-21); `utilities/publish-data` and `utilities/upsert-issue` join the versioned interface so a spoke can call them. An action from GitHub (`actions/*`, `github/*`) or from the fleet rides its major tag. An action from any other publisher is a full commit SHA with the version in a trailing comment, moved by Dependabot in one grouped pull request per repository.

### Comments

- **The header is at most ten lines.** Line one says what the workflow does, in one sentence. Then only what a reader needs before touching it: what it writes, its switch and its document. No dates, run ids, timings or pull-request numbers: the document and the commit hold those.
- **A caller's header is two lines:** the kit stamp, and "change the kit, not this file".
- **An inline comment says why a line is surprising**, never what the next step does. The step's `name:` says that.
- **No banners and no emoji**, in comments or names.
- **The header is the source.** The workflows README tables and the LOOPS.md rows are generated from it by the atlas, which already parses it, so three hand-kept descriptions become one (UPS-DOC-05).

### Output

| Channel | Rule |
| --- | --- |
| Pull request | Only `pr-review.yml` posts (§ 19). A check uploads a `fleet-findings` artifact. No sticky-comment action, no `gh pr comment`, no approval. |
| Job summary | Every workflow a person may have to read writes one: `### <name>: <outcome>`, at most one table, and a last line saying what to do next. Cost and usage tables go here (§ 19.8). A reusable workflow writes it once for every caller. |
| Annotations | `::error file=,line=` for a finding on a file, `::warning` for a degraded run such as a spent usage window, `::notice` for the one-line result. |
| Issues | One tracking issue per concern, updated in place and closed when clean, through `upsert-issue`. |
| Commits | The fleet bot, a Conventional Commit subject, `[skip ci]` on a data commit, and never a bare push: `publish-data`. |
| Exit | A job that checked nothing says "Not verified", as `fleet-verify.yml` does. A failure that is ignored on purpose (`continue-on-error`, or a command forced to succeed) carries a comment naming what is ignored. |

## The plan

The order is the point: retire before converging, converge before polishing. Every slice is one pull request in one repository for one concern, inside the limits of § 36.1 (5 open in a spoke, 15 in the hub, 60 in the fleet), and a routine one merges on green. The plan adds no scheduled workflow, no agent and no amendment, so it fits inside the freeze.

| # | Phase | Slices | Done when | Tracked by |
| --- | --- | --- | --- | --- |
| 0 | Decide | Done 2026-12-18: Amr took the six recommendations below. | The answers are recorded here. |  |
| 1 | Subtract | (a) Render `posthog-xe` `release.yml`. (b) The experiment tier sheds what no rule requires: `conformance.yml` and `pr-review.yml` in 9 repositories and `godotgo`'s empty `verify.yml` (see [Phase 1 scope](#phase-1-scope)). (c) Dead triggers: `master` and `develop`, in 3 repositories. (d) Switch off the scheduled agents that fail § 36.7's test, from `tools/dash agents`, including the 5 experiment-tier `evolve.yml` lanes. (e) Copies of a hub job: `lint-workflows` ×2, unstamped `site-quality` ×3, `codeql-analysis` renamed. | No experiment repository carries more than the experiment row of [What a repository carries](#what-a-repository-carries) and its own product workflows. |  |
| 2 | Converge the kit layer | Hub first, one pull request each: the three `./` self-references and the three missing concurrency groups; `markdown-oneline.yml` as a reusable workflow; `standard-ci.yml` detects Cargo, Go, Gradle, OpenTofu and shell, and no longer passes empty (#329); kit headers lose their template residue. Amr cuts the tag. Then one "kit callers to current" pull request per active repository (29), which also moves every `@main` to the tag. | No `@main`. Every caller is byte-equal to its kit. | #1182, #329 |
| 3 | Consolidate the families | One family at a time. (a) Pull-request comments become `fleet-findings`, and the cost table becomes a summary: `it-journey`, `lifehacker.dev`, `zer0-mistakes`, the two twin sites, `githubai`. (b) One auto-merge gate, with a merge commit and no approval. (c) The twin sites call one set of shared workflows. (d) Site deploys become `pages.yml`. (e) The PAT names collapse to `FLEET_TOKEN`: a plan, since secrets are Amr's to apply. (f) Bare pushes go through `publish-data`. | The atlas reports no `pr-comment`, `bare-push` or `pr-token` finding in the fleet. | #1187, #1185 |
| 4 | Conventions | The contract goes into the [workflow standards](../.github/workflows/README.md#standards) with five atlas rules at `warn`: `name-style`, `header`, `toolchain-literal`, `bot-identity`, `merge-method`. The hub applies them to itself in four pull requests: reusable workflows, gates, loops, then the README and LOOPS tables generated from the headers. A spoke takes them with its phase 2 and 3 pull requests and whenever a file is touched, never in a rename-only pull request. | The hub lints clean on the five rules. |  |
| 5 | Hold the line | `tools/dash workflows sync` and `--fleet lint` run in the existing weekly close-out. A rule moves from `warn` to `error` when its fleet count reaches zero, and the UPS rows lose their `rollout: warn`. | A new `@main`, squash or emoji name fails its pull request. | #1183 |

### Phase 1 scope

Amendment `flow-first` ([#1389](https://github.com/bamr87/bamr87/pull/1389), merged 2026-12-19) ratified § 36.5: an experiment-tier repository carries the lite kit, and the governance, SDLC, conformance, PR-review, evolve, community and AI-ready kits apply from the active tier, so a spoke may remove them. Within the workflows, that leaves:

- **`conformance.yml` and `pr-review.yml` go.** UPS-WORK-17 now excepts the experiment tier, so dropping the stub fails no row.
- **`release.yml` stays.** UPS-REPO-21 still binds every repository, and each experiment repository's constitution, `AGENTS.md` and `CONTRIBUTING.md` name release-please (`djangoerp`'s app version and tests read its manifest), so removing it is an amendment in each repository.
- **`markdown-oneline.yml` stays.** UPS-QA-05 binds every repository, and § 36.5 names the lint kit, not the prose kit.
- **`evolve.yml` waits for slice (d).** Each lane is off until `EVOLVE_ENABLED` is set and is listed in its repository's `fleet.manifest.yml`; § 36.7 already switches off an idle agent.
- **`verify.yml` stays where it is real.** `law-ai`, `outbox` and `djangoerp` start their app and run scenarios; only `godotgo`'s was empty.
- **`pull_request_target` is a design change.** The three workflows that use it auto-merge bot pull requests, which a `pull_request` run cannot do with the same token. They stay with #1179 and phase 3 (b).

Two repositories need more than a pull request:

- **`it-journey`'s Warden Pact** (`AGENTS.md`) says an agent never modifies `.github/workflows/`, and that a prompt cannot override it. Its four `master` triggers, and every later phase's change to its 38 workflows, need Amr to make the change or to amend the pact.
- **`recon-engine`'s constitution** names `.github/workflows/conformance.yml` in its quality gates (§ 7), so dropping the caller there is an amendment, which Amr ratifies by merging.

Phase 1 pull requests: bash-365/posthog-xe#4 (a); bamr87/law-ai#299, bamr87/outbox#27, bash-365/djangoerp#71, bamr87/godotgo#55, bamr87/netprobe#31, bamr87/zer0-id#25 and bamr87/sec-lab#33 (b); bamr87/fredgar-ai#181 and bamr87/bashcrawl#175 (c). `kvlite` was archived (registry, 2026-12-24) with bamr87/kvlite#28 still open, and `fleet-observe` was retired into the hub (§ 36.6).

## Decisions

Amr decided all six on 2026-12-18 by taking the recommendation for each. The one name still to confirm is in decision 6.

| # | Question | Decided |
| --- | --- | --- |
| 1 | The display-name style. | Sentence case with no emoji. The kit callers and the hub's plain names already fit. About 225 files change: 96 that show their file stem (38 of them `markdown-oneline` and `evolve`, which phases 1 and 2 rewrite anyway), 70 in Title Case, 50 with an emoji. The hub's change in phase 4 and a spoke's on touch. |
| 2 | Major tags or SHA pins. | Major tags for GitHub's own actions and the fleet's; a full SHA with a version comment for the 28 actions from 21 other publishers (242 uses, 2 of them pinned by SHA today), kept fresh by Dependabot. The atlas `sha-pin` rule changes to say so in phase 4, which settles #1183. A kit caller takes its pin from the kit, so one kit release moves it everywhere. |
| 3 | The experiment tier. | All of it moves to the lite kit. `law-ai` and `godotgo` keep their own product workflows and lose only the heavy-kit callers. An experiment that publishes a package keeps `release.yml`. Applied within the ratified standards: see [Phase 1 scope](#phase-1-scope). |
| 4 | Second homes for reusable workflows. | The hub is the home. The three callers of `bamr87/.github`'s `release-please.yml` move to the hub's and that copy is retired; `publish.yml` stays where UPS-QA-32 names it. `zer0-CMS` tags the three workflows other sites call. |
| 5 | The per-repository AI loops. | § 36.7's test decides: no accepted outcome in 30 days, off. It applies once #1389 is ratified. AI review of a pull request is the fleet's `pr-ai-review.yml` and nothing else. |
| 6 | Where the twin sites' shared workflows live. | In the repository that owns their framework, as tagged reusable workflows. The candidate is `year-of-ai/year-of-ai.github.io`: it alone carries `genome-sync.yml`, the gate for the framework's genome, and both sites' workflows guard the same `lineage/framework/**` paths. Amr confirms the name when phase 3 (c) opens. |

## Measures

| Measure | 2026-12-18 | Target |
| --- | --- | --- |
| Workflow files, lines | 485, 59,418 | about 420, under 50,000 |
| Comment share of lines | 25% | under 20%, no header over ten lines |
| References at `@main` | 49 | 0 |
| Third-party action uses pinned by SHA | 2 of 242 | all |
| Kit callers on the current version | `pr-review` 0 of 28 | all |
| Workflows that post on a pull request by themselves | 30 | 0 |
| Display-name styles, emoji names | 5, 50 | 1, 0 |
| Workflows that squash or approve | 7 | 0 |
| Names for a write token | more than 15 | 2 |
| Literal toolchain versions | about 270 | 0 outside a matrix |
| Claude call sites with no cap, jobs with no timeout | 33, 151 | 0, 0 |
| Bare pushes to a default branch | 23 | 0 |

The file and line targets are estimates. The rest are counts the atlas can repeat once phase 4's rules exist: `tools/dash workflows sync`, then `tools/dash workflows --fleet lint`.
