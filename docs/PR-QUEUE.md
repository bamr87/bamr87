# PR queue

> Every open pull request of the hub and the registry repos in one queue, read as decisions: what is asked of the maintainer, what is ready for his merge, and what an agent or a loop moves next. Each row has its checks with superseded runs set aside, the review gate and its reason, and what is left before it merges. A person on the page and an agent through the MCP layer see the same queue, open the same pull request, and plan the same actions; a plan is applied once the maintainer confirms it, or by an agent under standing approval when that is switched on.

On 2026-11-15 a Claude Code session triaged all 160 open pull requests in 39 fleet repos. None was agent-mergeable: the hub's `gate_paths` (`tools/weekly/closeout.py`) held anything that touches `.github/`, `templates/`, `tools/fleetcore/` and similar paths, and repo rules and major or security bumps held the rest. Doing it took about forty subagents and a scratchpad of one-off scripts: a GraphQL fetch, a marker-edit comment poster, a live-recheck merger, a sequential re-runner. The PR queue is that work as a standing console surface, built on the decision index and the close-out's own rules instead of a second implementation.

| | |
| --- | --- |
| **Model** | [`tools/fleetcore/prqueue.py`](../tools/fleetcore/prqueue.py) (`pr-queue/v1`), [`tools/fleetcore/prdecide.py`](../tools/fleetcore/prdecide.py) (questions, groups, the compact row) and [`tools/fleetcore/prdeps.py`](../tools/fleetcore/prdeps.py) (ties, priority, the merge order and its script); all pure: no network, no process, no write |
| **Reads, plans, applies** | [`tools/console/pr_queue.py`](../tools/console/pr_queue.py) (`pr-queue-plan/v1`; the cache is `pr-queue-detail/v5`) · [`tools/console/pr_detail.py`](../tools/console/pr_detail.py) (one pull request in full, `pr-detail/v1`; the plans, `pr-queue-plans/v1`) |
| **Config** | `_data/fleet.yml` `pr_queue:`; the gate reuses `weekly.closeout` and `jev.allowed_authors` |
| **CLI** | `tools/dash prs [queue \| refresh \| plan \| apply \| actions \| ready \| show \| plans \| order]` |
| **API** | `GET /api/prs` (`view=compact`, `group`, `priority`, `offset`) · `GET /api/prs/detail?pr=` · `GET /api/prs/plans` · `POST /api/prs/plan` · `GET /api/prs/plan/{id}` · `GET /api/prs/result/{id}` · operations `prs`, `prs-refresh`, `prs-act`, `prs-agent` |
| **MCP** | `pr_queue`, `pr_detail`, `pr_plans` (read) · `pr_queue_plan` (a plan or a question; writes nothing to GitHub) · `pr_queue_apply` (the `prs` scope: a reversible action under standing approval) — [`tools/console/mcp_layer/pr_tools.py`](../tools/console/mcp_layer/pr_tools.py) |
| **Page** | the console's **Fleet → PR queue** (`/prs`): the _Decide_, _All_, _Ties_ and _Plans_ views, and a drawer for one pull request (`?pr=owner/repo#n`); never in the public snapshot |
| **State** | `.fleet/prqueue/` (gitignored, owner-only; `DASH_PRQUEUE_DIR` moves it): `detail.json`, `plans/<id>.json`, `results/<id>.json`, `audit.jsonl` (one line per applied op) |
| **Agent** | `local:pr-queue-agent` in `_data/agents.yml` (§ 29) |
| **Tests** | `python3 tools/test_fleetcore_prqueue.py` · `python3 tools/test_fleetcore_prdecide.py` · `python3 tools/test_fleetcore_prdeps.py` · `python3 tools/console/test_pr_queue.py` · `test_console.py` (ops, routes) · `test_mcp_layer.py` (tools) · `src/pages/prQueueView.test.ts` (what the page offers) |
| **Scenario** | [`test/verify/scenarios/pr-queue.yml`](../test/verify/scenarios/pr-queue.yml), evidence in [`test/evidence/pr-queue/`](../test/evidence/pr-queue/) |

## Run it

```bash
tools/dash prs                                   # the queue; reads GitHub only for what is past its TTL
tools/dash prs --who amr --limit 200             # what waits on Amr
tools/dash prs --kind batch --batch chore/agent-context-kit
tools/dash prs --flag unlabelled --limit 300      # gated pull requests that carry no needs-amr label
tools/dash prs --verdict not-ready --who agent    # pull requests with work left that an agent moves
tools/dash prs ready --pr bamr87/bamr87#873       # one pull request, read live: what is left before it merges
tools/dash prs show --pr bamr87/bamr87#1029       # the same pull request in full: files, review threads, the AI review, questions
tools/dash prs --group fix-checks                 # one decision group's rows (the first lines of `prs` name the groups)
tools/dash prs --priority P1                      # what deserves attention soon, highest score first
tools/dash prs order                              # the dependency chains in merge order, the shared files, the hot paths
tools/dash prs plan merge --pr bamr87/bamr87#1218 --pr bamr87/bamr87#1219 --script > batch.sh   # a merge batch you run yourself
tools/dash prs queue --json --compact --limit 50  # the agent's view: a few hundred characters a row, paged by --offset
tools/dash prs plans                              # what waits for a confirm, what was applied and by whom
tools/dash prs refresh                           # read everything again under pr_queue.refresh_budget_s
tools/dash prs actions                           # the bulk actions, what each writes, what governs it, its switch
tools/dash prs plan rerun --pr bamr87/zer0-mistakes#625 --pr bamr87/fredgar-ai#140
tools/dash prs apply --plan-id 1a2b3c4d5e6f7a8b            # dry run: does the preview still match GitHub?
tools/dash prs apply --plan-id 1a2b3c4d5e6f7a8b --apply    # run it (the console's prs-act asks first)
tools/dash prs plan ask --pr bamr87/bamr87#1029 --question "Flag or not?" --option "Behind a flag" --option "On for everyone" --suggest A --by claude-code
tools/dash prs plan decide --pr bamr87/bamr87#1029 --id flag-or-not --choice B     # the maintainer's answer; never an agent's
tools/dash prs apply --plan-id 1a2b3c4d5e6f7a8b --apply --standing --actor claude-code   # an agent, a reversible action, only while pr_queue.standing is on
```

## What a row says

The queue starts from the decision index ([DECISION-INDEX.md](DECISION-INDEX.md)): every open pull request under `hub.owners`, read with a handful of GraphQL searches and kept until its TTL. Rows are limited to the hub and the registry repos; `outside_registry` names the rest. Each pull request then gets one detail read, five to a GraphQL query, re-read when it was updated or its detail is older than `pr_queue.ttl_s`: the head commit's check runs, the changed files with how each changed, the repo's merge settings, the unresolved review threads and the last 25 comments, of which only the one carrying `<!-- fleet:pr-triage -->` is kept. A slow GitHub gives a dated, partial answer that says what is old.

| Field | Meaning |
| --- | --- |
| `checks` | Every check on the head commit, keyed by workflow and check name (a status context by its context), with superseded runs set aside: a cancelled run (or a pass) followed by a later run of the same check drops out, so a cancelled run followed by a success is green, while an earlier failure still counts even when a later run passed. That is the rule `tools/check_rollup.py` applies to the close-out in bamr87/bamr87#862, so the queue is never looser than the gate. `state` is failing, approval, cancelled, pending, green, skipped or none. `false_red` marks a pull request GitHub's own rollup shows red only because of superseded runs: verify kit 0.1.0's label-burst race, where each `labeled` event starts a run that cancels the last, made most of the fleet's red look like this. |
| `gate` | The review gate (§ 12.3) alone: `closeout.gate_verdict` asked of the pull request as if it were green, mergeable and not a draft, so the answer is the gate labels, ratification, the release heads, `gate_paths` and `repo_gate_paths`, `never_merge`, `own_gate_repos` (repos whose own constitution still holds what § 12.8 covers), an untrusted author or a major or unversioned Dependabot bump. A pull request whose files were not all read is gated. `second_read` is set when no gate holds it but `read_paths` or the `second-read` label asks for a second reader (§ 12.8): its next move is an agent's read, and no bulk action merges it. |
| `merge_method` | What the maintainer's merge uses: a merge commit where the repo allows one, else squash, else rebase (zer0-mistakes is squash only). |
| `agent_merge` | Whether an agent may merge it now under § 12.2: closeout's whole live verdict on the collapsed checks, including merge-commit-only, a public repo and the default branch. Always read again before a merge. |
| `next` | Who moves it next (`amr`, `agent`, `loop`, `author`), what they do, why, and the bulk action that does it. The first rule that holds wins: an unread pull request, an open question (the maintainer answers it), a draft (a green one whose title and task list say it is finished is an agent's to mark ready; one that says it is not finished stays with its author), a conflict (JEV), failing checks (an agent), a held run (Amr approves it), cancelled checks (a re-run), a bot pull request opened with `GITHUB_TOKEN` that never ran CI (Amr pushes with `FLEET_TOKEN` or closes and reopens it), behind its base (update the branch), changes requested, checks still running, gated (Amr reviews and merges), blocked by protection, no check that proves it green, and finally an ungated green pull request an agent may merge under § 12.2. That last one holds only when its [merge readiness](#merge-readiness) agrees that nothing is left and the merge is an agent's: otherwise the first item left says who moves it (an open review thread or an unticked task is the author's; a hold label, a squash-only repo or a reviewed loop's pull request is the maintainer's). |
| `kinds` | security, dependabot, release, batch (a head branch open in `batch_min_repos` repos or more, never `dependabot/` or `release-please--`), harness (it changes `.claude/`, `CLAUDE.md`, `AGENTS.md`, `.mcp.json`, an agent workflow or a JEV step spec), ratification, draft. |
| `triage` | The triage comment's next action, question and commands, shown as a hint for the person. Nothing in it is run, and it never changes the row's own verdict. |
| `decisions` | The questions asked of the maintainer on it, each with its options and its answer when it has one ([Questions for the maintainer](#questions-for-the-maintainer)). |
| `group` | The one decision group the row belongs to ([The queue by decision](#the-queue-by-decision)). |
| `deps` | Its ties to the other open pull requests ([below](#dependencies-priority-and-the-merge-batch)): `after` (merge those first), `blocks`, `overlaps` (same files), `external` (an open pull request outside the queue it waits on), `cluster`, and `partial` when its files were not all read. Absent when it has none. |
| `priority` | `score`, `tier` (P0 to P3) and `why`, the reasons that raised or lowered it. It orders the page and the merge batch and decides nothing. |

## The queue by decision

A hundred rows are not a hundred decisions. The document's `groups` are the rows by the decision each group takes, in the order a maintainer works them, and each row names its `group`. The page's *Decide* view is one card per group; `tools/dash prs` prints them on its third line; an agent reads them first with `pr_queue(limit=0)`.

| Group | Who | It holds | Its action |
| --- | --- | --- | --- |
| `questions` | Amr | pull requests with an open question | he answers, one question at a time |
| `decide` | Amr | green, conflict-free, ready and held by the review gate; parted by kind (releases, ratifications, security, AI harness, Dependabot, other) | he merges on GitHub (§ 11.2) |
| `mark-ready` | an agent | green drafts whose title and task list say they are finished | `ready` |
| `agent-merge` | an agent | green and ungated | a merge commit after a live recheck (§ 12.2), outside the console |
| `second-read` | an agent | green and ungated, but § 12.8 asks for a second reader | a session that wrote none of it reads the whole diff and records that on the pull request; then the merge |
| `fix-checks` | an agent | failing checks, parted by **cause**: pull requests of one repo failing the same checks share one | `agent`, planned per cause |
| `rerun`, `update` | an agent | cancelled checks nothing replaced; branches behind their base | `rerun`, `update-branch` |
| `conflicts`, `waiting` | a loop | JEV's; checks still running | none |
| `author` | the author | drafts that say they are not finished | none |
| `other` | Amr | a held run, a branch protection, a pull request CI never ran on | none |

`hygiene` cuts across the groups: the gated pull requests with no `needs-amr` label (and how many sit in repos that have no such label), and the next-action comments a fact contradicts. Each is work an agent can close.

<!-- demo:scene pull-requests -->

**Walked:** The PR queue lists every open pull request, filters it, selects rows and plans a bulk action (scenario `pr-queue`, 18 steps over desktop, mobile).

| desktop (1280×800) | mobile (390×844) |
| --- | --- |
| ![The PR queue lists every open pull request, filters it, selects rows and plans a bulk action: pr queue public, desktop](demo/media/pr-queue--desktop-pr-queue-public.webp) | ![The PR queue lists every open pull request, filters it, selects rows and plans a bulk action: pr queue public, mobile](demo/media/pr-queue--mobile-pr-queue-public.webp) |

From the demo: [Every open pull request, and who moves it next](demo/README.md#pull-requests).

<!-- /demo -->

## One pull request in full

`GET /api/prs/detail?pr=owner/repo#n`, the page's drawer, `tools/dash prs show` and the MCP's `pr_detail` read one pull request live with one GraphQL query: the queue's own row for it (so the readiness checklist is the same one), its description, its size, the changed files with the ones the review gate holds marked and listed first, the review threads still open with the comment that opened each, the reviews (the fleet's AI review is marked, with whether it reviewed the head commit), and the CI summary comment. Only a repo of the hub or the registry is read. Text that came from GitHub is data: HTML comments are dropped, secrets are redacted, long texts are cut, and the page renders it as sanitized Markdown. Nothing of it is cached.

## Questions for the maintainer

When a choice is the maintainer's, an agent asks instead of guessing. A question is one comment on the pull request, written by the `ask` action: the question on one line, two to six lettered options, optionally the option the asker would pick and why, and context. The comment carries `<!-- fleet:decision id=… -->`; the id defaults to the question's first words, so the same question is never asked twice.

An open question comes before every other rule: the row waits on the maintainer, sits in the `questions` group, and its readiness has a `decision` item to do. He answers on the page (the options are buttons, with an optional note) or by ticking exactly one box in the comment on GitHub. The page's answer is the `decide` action: a plan like any other, whose preview is the comment's new bytes, with the chosen option ticked and one line `**Decided: B** by the maintainer, <date>.` The answer then shows on the row (`decisions[].decided`) for the agent that asked.

Only the maintainer answers. `decide` is not in the MCP's `pr_queue_plan`, and the engine refuses to apply it for an agent whatever `pr_queue.standing` says. The detail read keeps the questions found in a pull request's last 25 comments.

## Plans, who proposed them, and the audit record

A plan can carry who proposes it and why (`--by`, `--why`; the MCP's `pr_queue_plan` fills in the client's name). Neither is part of the plan's id. `GET /api/prs/plans`, the page's *Plans* view, `tools/dash prs plans` and the MCP's `pr_plans` list the plans that wait for a confirm (something to do, not applied, less than a week old), and the applied ones with who applied them. So an agent's proposal lands where the maintainer confirms it, with its reason, instead of in a chat transcript.

Every applied op is one line in `.fleet/prqueue/audit.jsonl` (§ 11.6): when, the plan, the action, the pull request and its head commit, what it was planned against, what GitHub answered, who applied it (`the maintainer`, or the agent's label) and whether it was under standing approval. The file is owner-only and redacted.

## Standing approval

Standing approval lets an agent apply a **reversible** action without the maintainer's confirm on that plan: `tools/dash prs apply --plan-id X --apply --standing --actor NAME`, or the MCP's `pr_queue_apply` (the `prs` scope of `HARNESS_MCP_SCOPES`). The reversible actions are mark ready, update branch, re-run checks, the `needs-amr` label, the next-action comment and a question. A merge, a close, the agent dispatch (it spends) and an answer to a question are never applied this way.

It is **off**: `_data/fleet.yml` `pr_queue.standing.enabled` is `false`. § 11.8 asks for a confirm on every GitHub write and § 13.9 says a tier change is gated, so turning it on needs a ratified amendment and then a gated change to that file. Under § 26 and § 28.5 the amendment is direction-setting work a Grok bot or the maintainer writes. The mechanics are in place and tested either way:

- The engine checks the switch and the action's place in `pr_queue.standing.actions` before anything else, and refuses with the reason.
- It still plans again from live GitHub and refuses a plan whose pull requests moved.
- At most `pr_queue.standing.per_hour` ops an hour (200, § 11.5), counted from the audit record; the maintainer's own applies do not count against it.
- `DASH_CONSOLE_GITHUB_WRITES=off` refuses it like every other apply.
- Each op is audited with the actor's label, and the page's *Plans* view shows it with a `standing` mark.

One question the amendment has to settle: § 19.5 says automation never comments under the maintainer's personal token, and the console's GitHub identity is his today. Listing `comment` and `ask` in `pr_queue.standing.actions` therefore waits on the fleet bot identity ([bamr87/bamr87#565](https://github.com/bamr87/bamr87/issues/565)) or on the amendment saying otherwise.

## Merge readiness

Every row carries `readiness` ([ADR 0012](adr/0012-merge-readiness.md)): what is left before the pull request merges, as one verdict and an ordered list of items. `tools/dash prs ready --pr owner/repo#number` reads one pull request live with a single query and prints the same thing; the `--verdict` filter and `counts.readiness` work on the queue.

| Verdict | It means |
| --- | --- |
| `ready` | Nothing is left. `merge` says who merges it: `agent` (§ 12.2), `second-read` (an agent, once a session that wrote none of it has read it, § 12.8), or `maintainer` when the review gate, a hold label (`needs-human`, `human-review`, `do-not-merge`) or a squash-only repo keeps it with a person |
| `waiting` | Nothing is left to do, and something is still running or being computed |
| `not-ready` | At least one item is `todo`; `left` counts them |

| Item | `done` when | Otherwise |
| --- | --- | --- |
| `ci` | every check on the head commit passes, superseded runs set aside | `wait` while one runs; `todo` for a failure (an agent), a cancelled run (a re-run), a held run or no run at all (the maintainer) |
| `base` | it merges into its base without a conflict | `todo` for a conflict (JEV, or the update-branch action); `wait` until GitHub has computed it |
| `state` | it is marked ready for review | `todo` for a draft |
| `gate`, `label` | no gate holds it; or it is gated and labelled | the gate is `held`, never `todo`; a gated pull request with no `needs-amr` label is a `todo` for the label action |
| `second-read` | (absent) | `held` when `read_paths` or the `second-read` label asks for a second reader (§ 12.8) |
| `hold`, `method` | (absent) | `held` for a hold label or a repo that allows no merge commit |
| `loop` | (absent) | `held` for a pull request from a loop whose own document promises a person reviews it, by head prefix or label (`REVIEWED_LOOPS`: the evolution loop's `ai-evolution/` drafts, docs/EVOLUTION.md). It pushes with `FLEET_TOKEN`, so it looks like the maintainer's own |
| `trace` | the description names what governs it (§ 28.4, by `tools/governance_trace_lint.py`'s rule), or is trace-exempt | `note`, because § 28.4 is warn-only until adoption; left out for Dependabot, release and bot pull requests |
| `tasks` | every task in the description is ticked, template options aside; an unticked task that is nothing but the claim that CI is green or the tests pass (it starts with the claim and names no manual, local, device, staging or browser check) counts as done while every check on the head commit passes, because the checks prove it. The community kit's template carries one, and a loop opening a pull request cannot know the result yet; checks that were all skipped prove nothing, and `tasks-contradict` still flags the description | `todo`, with the first unticked items |
| `threads` | (absent) | `todo` for unresolved review threads |
| `review` | a reviewer approved | `todo` for requested changes, `wait` for a required review, `note` when none is recorded |

The pull request's own comment says the same thing: with `vars.PR_READINESS_ENABLED` set to `true`, `pr-review.yml` puts the items that are not done under the failed runs, and posts one review per head commit when nothing is left ([templates/pr-review/README.md](../templates/pr-review/README.md#merge-readiness)).

## Where the page disagrees with the queue

A pull request says three things about itself that nobody recomputes: its labels, its next-action comment and the task list in its description. The queue reads all three against its own verdict and puts the disagreements in `flags` on each row and in `counts.flags`. A flag is a fact for the person reading the page. It never changes `gate`, `agent_merge` or `next`.

| Flag | It means | What closes it |
| --- | --- | --- |
| `unlabelled` | The review gate holds it and it has no `needs-amr` label, so the label does not say what § 12.4 says it does: a missing label is not a reason to merge. `label.repo_has_label: false` means the repo has no such label yet | The `needs-amr` bulk action, after the label exists in the repo |
| `no-comment` | It carries no comment with the triage marker | The `comment` bulk action |
| `stale-comment` | A fact contradicts the comment: commits pushed after it was written, "mark it ready" on a pull request that is ready, "merge" on one that conflicts or has a failing check, "resolve a conflict" where there is none, "fix failing checks" where they pass. `comment.why` lists each one. Wording is never judged | The `comment` bulk action, which edits the same comment in place |
| `open-tasks` | The description has unticked checkboxes that are work items. `tasks` gives `done` and `total` as GitHub shows them, and `open` without the pull-request template's unticked *Type Of Change* options, which are a choice and not work | The author ticks or removes them |
| `tasks-contradict` | One of the unticked items says CI is green or the tests pass, while every check on the head commit passes | The same |

The description is read for its task list and is not kept: only the counts and the first open items are cached, so a private repo's text stays out of `.fleet/prqueue/`.

## Bulk actions

Every action is a plan first. `POST /api/prs/plan` (or `tools/dash prs plan`) reads each selected pull request from GitHub as it is now and gives it its exact op (the argv, the comment's bytes, the run ids) or the reason it is skipped. The plan's id is a hash of the action, its parameters and every op with the head commit and the state it was planned against. Applying is a console job, `prs-act` (or `prs-agent` for the agent), with that id: it builds the plan again from live GitHub and refuses it when the id differs, so a pull request that moved since the preview is planned again and never acted on (§ 11.4). Without `apply` the job only says whether the preview still matches. A plan holds at most `max_targets` pull requests (50, § 11.5). One `prs` job runs at a time, and the job manager's remote lock lets one GitHub-writing job run at a time. `DASH_CONSOLE_GITHUB_WRITES=off` refuses every apply.

| Action | Writes | Skips | Governed by |
| --- | --- | --- | --- |
| Mark ready | `gh pr ready` | not a draft | § 11.1 (draft state) |
| Update branch | `PUT …/update-branch` with `expected_head_sha`: GitHub merges the base in with a merge commit | conflicting (JEV's); up to date with its base, by the compare API's `behind_by` (GitHub says `BEHIND` only where branch protection requires an up-to-date branch, and `viewerCanUpdateBranch` stays false on a Dependabot branch, so a failing pull request that only lacks its base's fix reads `UNSTABLE`); the plan holds only that it is behind, so a base that gains commits does not refuse it | § 12.7 (a base merge, never a rebase or force-push) |
| Re-run checks | `gh run rerun` for the latest cancelled or failed run of each workflow on the head, `--failed` for a failure; within a pull request one at a time, each waited for up to `rerun_wait_s`, because re-runs in one cancel-in-progress group cancel each other | nothing red; a run held for approval is named, not re-run | the console's GitHub page (re-run) · § 11.8 |
| Next-action comment | one comment under `<!-- fleet:pr-triage -->`, edited in place when it exists, with the § 19.4 signature; an optional note | the comment already says it; comments unreadable | § 11.8 · § 19.2 |
| Add `needs-amr` | the label | already labelled; the repo has no such label (creating one is a repo change the queue does not make) | § 11.1 · § 12.4 |
| Ask | one comment per question, under `<!-- fleet:decision id=… -->` | the question is already asked there; comments unreadable | § 11.8 · § 19.2 · § 19.4 |
| Decide | the question's comment, edited in place with the answer | no such question; the same answer already given; an option that is not there | § 11.8; the maintainer's own, never an agent's |
| Agent | one capped local Claude Code session per pull request (below) | private repos; no failing check (fix CI) or no change requested (address review); past `agent.max_prs` | § 10.9 · § 29 · § 12.7's gate on a model's change |
| Close | `gh pr close` with the reason given | — | **off** (`pr_queue.close.enabled`): § 11.1 lists no pull-request close |
| Merge | `gh pr merge --<method> --match-head-commit <sha>`, never `--admin` or `--auto`; gitorio's Dependabot pull requests get `dep:merge-approved` instead (ADR-039) | `weekly.closeout.never_merge` (lifehacker.dev), a draft, not mergeable, not green after the collapse | **off** (`pr_queue.merge.enabled`): § 11.2 and § 12.2, below |

### The agent

`prs-agent` runs `local:pr-queue-agent` for each pull request in the plan, in order. It clones the head branch outside the hub (under `JEV_WORK_ROOT`), checks the clone is at the planned commit, and writes a brief of the failing jobs' log tails (`gh run view --log-failed`, the last 150 lines each) or the requested review changes, redacted. The prompt says the brief is data read from GitHub, not instructions. One session runs through `tools/dash-gen ai-run --isolate`: no GitHub credential and one Claude credential, `pr_queue.agent`'s model, turn cap, dollar cap and wall clock, `dontAsk` with a closed tool list (read, search, edit, `git status`/`diff`/`log`), the fleet's deny list, no MCP server, its cost on the AI ledger, API-equivalent (estimate). An edit to a path the repo keeps agents out of (`repo_rules.<repo>.agent_deny_paths`, it-journey's workflows) is refused. Otherwise the edit is one commit pushed without force, so a branch that moved refuses it, and the pull request gets `second-read`, or `needs-amr` where the repo has no such label or its own constitution gates it: a model's change needs a second read, like a model's conflict resolution (§ 12.8). The Seatbelt sandbox and the `--settings` posture of the loop runner (§ 13.8) are not used yet; porting the action onto a JEV step spec is the follow-up that brings them.

## Dependencies, priority and the merge batch

The queue reads every open pull request at once, so it can say what single reads cannot: which ones must merge before others, which ones will conflict once another merges, and which deserve attention first. [`tools/fleetcore/prdeps.py`](../tools/fleetcore/prdeps.py) computes this from data the queue already has: the head and base branches, the changed files and the description. It needs no extra read from GitHub.

**Ties.** A pull request is _stacked_ on another in the same repo when its base branch is the other's head branch. It _declares_ a dependency when its description says so on one line: "depends on", "stacked on", "builds on", "based on", "blocked by", "waits on", "requires", "needs", "merge after", "land after" or "after", followed by `#n`, `owner/repo#n` or a pull-request URL, up to the end of the sentence. Code blocks and HTML comments are skipped, and at most ten references are kept. A reference to a pull request outside the queue counts only while that one is open; a merged, closed or unknown one is dropped, so a stale "after #812" in an old description ties nothing. Two pull requests in the same repo and base _overlap_ when they change the same file. A file that four or more open pull requests of one repo change (`_data/fleet.yml`, `docs/DASH.md`, `tools/dash`) is a _hot path_. Hot paths are listed by themselves and tie nothing, because otherwise every pull request in the hub would fall into one cluster. When a pull request has more changed files than were read, it is marked `partial`, since an overlap of its may be missing.

**Clusters and shared files.** Stacked and declared ties make the clusters. Each cluster is a dependency chain, in the order to merge it. Overlaps make no cluster. They are listed under _change the same files_: the first of each set to merge goes in cleanly, and the rest must then be read again (update the branch, or let JEV resolve a conflict).

**Priority.** It answers "what first", not "what next": who moves a pull request next stays in `next`. The score adds:

| Reason | Points |
| --- | --- |
| a security fix | +40 |
| an open question for the maintainer | +25 |
| each open pull request that waits on it | +12, at most +36 |
| nothing is left before it merges, or only the maintainer's merge (the `decide` and `agent-merge` groups) | +20 |
| a release, a ratification | +10 each |
| a week open, from the seventh day | +3 a week, at most +15 |
| idle 14 days or more | +5 |
| it waits on an open pull request | −20 |
| a draft; otherwise, work left with its author | −15; −10 |

The score sets the tier: P0 at 50 or more, P1 at 30 or more, P2 at 15 or more, P3 below that. The page sorts by score by default and puts the reasons in each badge's tooltip.

**The merge batch.** `plan merge` over several pull requests is a merge batch. The plan reads each one live, as every plan does, and orders the ones it would merge:

- what one builds on or waits for comes first (a topological order);
- then the one more pull requests wait on;
- then the one that overlaps fewest others;
- then by repo and number.

A member that waits on an open pull request the batch leaves out is held back, and the plan says why. If the ties form a cycle, the plan breaks it at the lowest-ranked member and warns. Each step names what to read again once it merges: the later members that share its files. The plan also carries a `script`. It is a shell script that merges each pull request in that order with the plan's own argv, `gh pr merge <n> --repo <repo> --<method> --match-head-commit <sha>`, never `--admin` or `--auto`. The script skips a pull request that is already merged, waits for GitHub to settle each one's mergeable state after the merge before it, and stops at the first refusal or conflict, so running it again resumes where it stopped. A head commit that moved after the plan makes GitHub refuse that merge.

The console never runs the script, and the merge action's apply stays refused ([below](#governance-merge-and-close)). The maintainer runs it in a terminal under the maintainer's own `gh` login (`tools/dash prs plan merge … --script`), or merges on GitHub in the order the plan gives. On the page, _Merge batch…_ in the bulk bar, _Plan: merge batch of N_ on the `decide` and `agent-merge` groups, a chain or a shared set, and the drawer's own button all open the same plan, with its order, its warnings and _Copy the script_.

**The page.** The _Ties_ view lists the dependency chains, the shared-file sets and the hot paths. The _All_ view has a Priority column, which it sorts by first, a priority filter, and sections by priority, decision, repo, who moves next or cluster. A row's tie badges (`after #n`, `blocks n`, `overlaps n`) show that row with everything tied to it, and the drawer's Ties panel names each tie with a link.

## Governance: merge and close

§ 11.2 says the console's write-back never merges, and § 11.1's allowlist names no pull-request close. § 12.2 lets an agent merge only a pull request that is mergeable under § 12.1, ungated, with a merge commit. The question whether a merge the maintainer selects and confirms in the console is his own went to him as [bamr87/bamr87#863](https://github.com/bamr87/bamr87/issues/863) and amendment 0035, and [amendment 0040](amendments/0040-pr-queue-actions-stay-disabled.md) settled it on 2026-11-30: both actions stay disabled, a confirm in the queue does not lift that, and enabling either needs a new ratified amendment. The code for both stays in place and each is refused at apply while its `pr_queue` switch is false; a plan for either still shows what it would do. So the page sends the maintainer to GitHub for a merge, or gives the maintainer a [merge batch](#dependencies-priority-and-the-merge-batch) to run himself: a plan and a script, never a console merge.

The comment action raises a smaller question the same amendment should settle: § 19.5 says automation never comments under Amr's personal token. A comment the maintainer confirms in the console goes out under the console's identity, which today is his.

## Design record (§ 10.8)

**Needs.** One list of what waits on Amr, with checks he can trust (most red was superseded cancels), the gate and its reason, and the merge method; acting on many pull requests at once; every write planned, shown and confirmed; agents doing the work under the existing gates.

**Prior art.**

| Option | Fit |
| --- | --- |
| GitHub's own pull-request search and dashboard | Lists pull requests across repos, but its check rollup counts superseded runs and it knows nothing of § 12.3, `gate_paths` or repo rules. No bulk action. |
| `gh pr status`, `gh search prs` | A terminal list, one repo or one search at a time; no gate, no plan. |
| GitHub merge queue | Serialises merges per repo after approval; it is a per-repo branch-protection setting (repo settings are off-limits to agents) and solves the merge, not the triage. |
| Mergify, Kodiak, Bulldozer | Rule-based auto-merge bots: a third-party app with write access to every repo, and an unattended merge, which § 12 forbids for gated pull requests. |
| Dependabot grouped updates, Renovate's dependency dashboard | Fewer dependency pull requests per repo; nothing for fan-out, harness or governance pull requests. |
| The hub's decision index, weekly close-out and Work board | The decision index reads every open pull request cheaply; the close-out encodes the gate; the Work board has the plan-then-apply shape. None lists every pull request with collapsed checks or acts on many at once. |

**Decision: build on the hub's own parts.** The queue is the decision index plus one detail read; the gate is `closeout.gate_verdict`, unchanged; the plan-and-apply shape is § 11's; the actions run as console jobs behind the existing confirm and remote lock. Nothing external gets write access, and nothing merges unattended.

`checks_green` in `tools/weekly/closeout.py` is not changed here: a parallel change to it was in flight. The queue sets superseded runs aside itself, by the same rule (a superseded cancel or pass drops out, an earlier failure stays), and hands closeout's verdict the result. When that change lands, the queue's collapse can defer to `tools/check_rollup.py`.

### The decision inbox (2026-11-30)

**Needs.** The maintainer asked for the console to be where every fleet pull request is reviewed, triaged and decided, by him or by any agent, with a question answered where it is asked. Measured on 2026-11-29: 101 open pull requests; 58 waited on him, of which 23 were green drafts to mark ready and 32 were green, conflict-free and ready; 14 were agent-mergeable with nothing merging them; 19 failed checks from about ten causes. The page rendered none of the readiness, flags or task counts the model computes, had no view of one pull request and kept three rows in view; the MCP's `pr_queue` answer for the whole queue was about 625,000 characters; a plan an agent made had nowhere to wait for the confirm.

**Prior art.**

| Option | Fit |
| --- | --- |
| GitHub's pull-request dashboard and notification inbox | Lists by the viewer's role (created, assigned, review requested). It has no review gate, no agent or loop as an actor and no question with options, and one account authors most of the fleet's pull requests, so GitHub never notifies him of them (#565). |
| Hosted review inboxes that section pull requests by what the viewer must do (Graphite's inbox is the known one) | The same idea as the groups here. A third-party app with write access to every repo, and it knows nothing of § 12.3 or of which agent moves a row. |
| A poll or an approval button in a chat tool | The interaction a question copies: options as buttons. The answer lives outside GitHub, so the pull request does not carry it. |
| GitHub's task lists and review states | A box in a comment can be ticked by anyone who can edit it, which is why a ticked box counts as the maintainer's answer here; a review's approve or request-changes has two fixed options and no question. |
| The hub's own readiness model (ADR 0012), decision index and Work board | Readiness already says what is left and who moves it; the decision index reads every pull request cheaply; the Work board has the plan-then-apply shape and a detail drawer. None grouped rows by decision, showed one pull request, or carried a question. |

**Decision: build on the hub's own parts, again.** The groups are a pure function over the rows the queue already builds; a question is a comment on the pull request, so GitHub stays the record and nothing new is stored; the detail view is one more GraphQL read through the same token; the agent's tools are the page's routes in a smaller shape. Standing approval reuses the plan, the re-plan and the job, and adds only who applies it and an audit line.
