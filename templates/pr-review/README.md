# templates/pr-review — the fleet's one PR comment

> A thin caller of the hub's reusable `pr-review.yml`, which summarizes every CI failure on a pull request in one sticky comment, so nobody has to open a log to learn why a check failed, adds an AI analysis of each failed run to that comment, and posts each repo check's findings inline on the diff, once.

| File | Purpose |
| --- | --- |
| `pr-review.yml` | The per-repo stub: a `workflow_run` of every workflow, calling `bamr87/bamr87/.github/workflows/pr-review.yml` |
| `pr-events.yml` | The pull-request events that start no CI (marked ready, labelled, edited, …), on `pull_request`: one job that does nothing and holds no token. `pr-review.yml` runs when it finishes ([why](#pull-request-events-without-pull_request_target)) |
| `VERSION` | Kit provenance and changelog |
| `archive/` | Byte-exact earlier stubs (`pr-review-<version>.yml`), so `--upgrade` recognises an untouched seed |

## What the comment says

For each failed job: the failed step, the reason taken from its log, what kind of failure it is, whether the PR probably caused it, and what to do next. A short log excerpt sits behind a fold.

- **Why** comes from the failed step's own output: a traceback's exception, a failing test's line, or an error annotation. If the step printed no clear error, the comment says so instead of guessing.
- **Caused by this PR?** compares the same job on the default branch. If it also failed there, the PR probably isn't the cause.
- **Runs that never started** are covered too: a PR from `github-actions[bot]` held for approval, or a workflow GitHub refused.

A failed push to the default branch is reported on the PR that merged it, so a broken `main` reaches whoever merged.

While something is failing, or merge readiness has something left, the sticky also counts the findings on the head commit's diff, by severity, and how many of them are over the inline caps.

## AI analysis (§ 19.11)

Under the deterministic summary, each failed run also gets an AI analysis in the same comment: what most likely went wrong, whether the pull request caused it, the one log line that shows it, a confidence, and the smallest fix with commands to verify it. The summary reads the log with patterns; the analysis reads the log, the workflow file and the pull request's diff together, so it can say *why*.

| What | How |
| --- | --- |
| When | Once per failed run attempt. Every time a workflow on the PR finishes, `ci-failure` counts the failed runs on the head commit that have no analysis yet; the `ai-analysis` job starts only when there is one. A re-run is a new attempt and gets a new analysis. A run held for approval gets none: the summary already says what to do |
| What the model sees | Per failed run: the fleet's own reading of each failed job (step, reason, class, whether it fails on the default branch), the failed step's last 160 log lines, and the workflow file at the head commit; then the PR's changed files and a diff excerpt. Everything from the PR is fenced as untrusted data, and the whole prompt stays under 90 KB |
| The model | `claude-sonnet-5-5` through the hub's `claude-run` action, OAuth only, **no tools, one turn** (`max-turns: 1`, `permission-mode: default`), capped at $1 per pass (`budget.call_sites` `pr-review.yml:ai-analysis`). One turn means a tool call a log talks it into can never feed a result back into the answer |
| Its answer | One JSON object per pass, validated field by field (an unknown run id is dropped, a value outside its set falls back to the cautious one, every string is bounded). Every string is scrubbed of token shapes and escaped, so nothing renders as a link, image, mention or HTML; a URL shows as code. Commands go in a fenced block that the answer cannot close |
| Who gets one | A pull request from an `OWNER`, `MEMBER` or `COLLABORATOR`, from a bot in `_data/fleet.yml` `pr_review.ai_analysis.trusted_bots` (Dependabot, `github-actions[bot]`, …), or one carrying the `ai-analysis` label. Anyone else's gets a note that it waits for that label. The label is read through the API when a workflow on the PR finishes, never as a job condition on a label event (a label checked in an `if:` authorizes a PR at one moment, which CodeQL reports as a time-of-check flaw), so after adding it a maintainer re-runs the failed workflow, or waits for the next one to finish |
| When it cannot run | The block says why: no `CLAUDE_CODE_OAUTH_TOKEN` reached the job, the call failed (a spent usage window, an outage), or the answer broke the contract. It is tried again on the next pass, at most `max_tries` (2) times per run attempt |
| What it never does | Fail a check, approve, review code beyond the log and diff, or run anything from the PR. Each block ends by saying it was written by AI and can be wrong |

Each block is keyed by a hidden `<!-- fleet:ai-analysis {"run":…,"attempt":…,"status":…} -->` header inside one `<!-- fleet:ai-analyses -->` region. `pr_review.py` rebuilds the comment from scratch as runs finish and carries each block whose run still fails at the same attempt; a fixed or re-run workflow drops its block. Only a comment a bot wrote is read for blocks, so a person's comment that starts with the marker cannot stop an analysis or pass for one. The `ai-analysis` job runs after `ci-failure`, and a pull-request event (`pr-events.yml` finishing) is another run of the same file in the same concurrency group, so the comment is never edited twice at once, and each pass analyses every failed run that still has no block, so a pass the group cancelled loses nothing. The job summary keeps every block whole.

Turn it off in one repo with the variable `PR_AI_ANALYSIS_ENABLED` set to `false`; `PR_REVIEW_ENABLED=false` still stops everything. The same pass runs from a workstation, through `dash ai run` and its ledger, capped by the same call site (§ 10.9):

```bash
python3 .github/scripts/dash-gen/pr_ai_analysis.py local --repo bamr87/<repo> --pr <n>          # prints the blocks
python3 .github/scripts/dash-gen/pr_ai_analysis.py local --repo bamr87/<repo> --pr <n> --post   # and writes them
```

A fleet repo needs kit 0.3.0 or later, whose stub passes `CLAUDE_CODE_OAUTH_TOKEN` (and nothing else) to the reusable workflow. **Seed 0.3.0 or later only after the `v2` tag carries the `ai-analysis` job:** an older reusable workflow does not declare that secret, and a caller that passes an undeclared secret does not start. A 0.2.0 stub keeps working and gets the "no credential" note.

## Findings: how a repo check reports

A repo-specific check (a docs warden, a content-quality or docs-quality check, a linter) does not comment on the PR itself (§ 19.1). It writes its findings to a file and uploads it as an artifact named exactly `fleet-findings`; `pr-review.yml` reads it when the check's workflow finishes and posts the findings as inline comments, all the new ones of a pass in one review (§ 19.3).

```yaml
      - name: Report findings to pr-review
        if: ${{ !cancelled() }}
        uses: actions/upload-artifact@v7
        with:
          name: fleet-findings
          path: fleet-findings.jsonl
          retention-days: 7
```

The file is UTF-8 JSON lines, one finding per line, each line ended by `\n` (a `\r\n` ending is fine; a raw U+2028 or NEL inside a string is not a line break), with exactly these six keys:

| Key | Value |
| --- | --- |
| `path` | The file, relative to the repository root (no leading `/`, no `..`) |
| `line` | The line in the PR's version of the file, a positive integer (a `\n`-ended line, as git counts them) |
| `rule` | The check's rule id: letters, digits and `. _ : / -`, at most 80 characters. An id ending in `:file` (Prettier's `prettier:file`) is a finding about the whole file: emit at most one per file, anchored on its first line |
| `severity` | `error`, `warning` or `note` |
| `message` | What is wrong, plain text, 1 to 1,000 characters (markdown is escaped) |
| `kind` | `code`, `content` or `docs` |

```json
{"path": "docs/setup.md", "line": 12, "rule": "MD013", "severity": "warning", "message": "Line is 140 characters; the limit is 120.", "kind": "docs"}
```

What happens to each finding:

- **Only lines the PR adds** get a comment. A finding anywhere else, or in a file the PR does not touch, is listed in the job summary and not posted, so a repo-wide dump never reaches the PR.
- **Once per (path, line, rule).** Each comment carries a hidden key, `<!-- fleet:finding key=<sha1 of path:line:rule> -->`. A later push with the same finding posts nothing new; a finding that moves to another line is a new one. A `:file` rule is keyed on `(path, rule)` alone (`<sha1 of path:*:rule>`), so a push that shifts its first line does not post it again. Only keys on comments posted by a bot count, outdated ones included, so a key once posted is never posted again.
- **One review per pass.** Every new comment of a pass goes out in a single `POST /pulls/{n}/reviews` with `event: COMMENT`, so a pass is one timeline entry and one notification, never one per finding (bamr87/bamr87#1224 got 19 reviews in 17 seconds that way). The review never approves and never requests changes (§ 19.5); its body counts the new comments by check and ends with `<!-- fleet:source=findings … -->`. GitHub refuses a whole review when one comment's line does not resolve (HTTP 422) without saying which, so a refused review is split in half and each half tried again, down to the one comment it will not take: a bad line costs only itself.
- **Severity first, signature last.** Each comment opens with its severity and rule and ends with `<!-- fleet:source=<check> trigger=<event> run=<run-url> -->`, where `<check>` is the uploading workflow's name.
- **Scope (§ 19.6).** `content` and `docs` findings are dropped on a PR opened by `dependabot[bot]` or from a `release-please--*` branch. `code` findings still post.
- **Strict validation.** The artifact comes from the PR's own code. It is read in memory, never extracted or executed. A line that is not valid JSON (or JSON Python cannot hold, such as a 5,000-digit number), a missing or extra key, a value outside the table above, a string UTF-8 cannot hold (a `\ud800` escape decodes to a lone surrogate), a zip the reader cannot open (a member name flagged UTF-8 that is not), a zip over 1 MiB, more than 2 MiB of `.jsonl` or more than 500 findings rejects the whole artifact: nothing from it is posted, the CI-failure sticky is still written, and the job summary says why.
- **Caps.** At most 5 finding comments from one check, and 10 from all checks together, are open on a pull request's diff at once. The caps count the bot's finding comments still on their line, so a later pass on the same commit cannot post past them; a comment whose line the author fixed goes out of date and frees its place. What is over a cap is never dropped: the sticky (while it exists) counts it, the review's body says how many, and the job summary lists each one with `over the cap`. Errors come first, so a cap keeps the worst. A refusal that is not about one line (a locked conversation, a 403) stops the pass at once, and so do 5 single comments refused in a row; the rest wait for the next pass. Each review re-reads every check's latest artifact for the head commit, so a review the concurrency group cancelled loses nothing.
- **Job summary.** Every finding and what happened to it (posted, already on the PR, over a cap, not on a line the PR adds, skipped, waiting, refused) goes to the run's `$GITHUB_STEP_SUMMARY`. Cost, usage and test tables belong there too, never in a comment (§ 19.8).

A workflow with several jobs uploads one artifact per job under its own name, then merges them into one `fleet-findings` with `actions/upload-artifact/merge`. The check still decides its own pass or fail: findings say where, the check status says whether.

## How it behaves

This follows constitution § 19: one comment per PR, found by its marker and edited in place, deleted when nothing is failing, ending in the fleet signature, and posted as `github-actions[bot]`. It never approves, merges or changes code. It reads only `GITHUB_TOKEN`-visible data and spends about a dozen API calls per failure, plus one call per review to look for findings artifacts.

It uses a `workflow_run` trigger because that is the only event that sees every workflow. GitHub fires no `check_run` or `check_suite` event for a check Actions created.

`workflow_run` runs from the default branch, so the stub takes effect once merged. To turn it off in one repo, set the repository variable `PR_REVIEW_ENABLED` to `false`.

Since 0.2.0 the stub declares its own workflow-level `concurrency` group, `pr-review-caller-<head sha>`, with `cancel-in-progress: false`: one review per head commit at a time, and a later completion queues rather than cancels, so no update is dropped. Some repos require a concurrency group on every workflow (githubai's `tests/test_workflows.py`). The key matches the reusable workflow's `pr-review-<head sha>` group, but the name must differ: GitHub cancels a run whose caller and called workflow hold the same group, reporting a deadlock.

## Merge readiness

With the repository variable `PR_READINESS_ENABLED` set to `true`, the same comment also says what is left before the pull request merges ([ADR 0012](../../docs/adr/0012-merge-readiness.md)). It is off by default.

| The pull request | What appears on it |
| --- | --- |
| has work left: a failing check, a conflict, a draft, a gated change with no `needs-amr` label, unticked tasks, unresolved review threads, requested changes | The one comment, with the failed runs first and a table of what is left under them: each item, and who moves it. The items that are done sit behind a fold |
| is waiting on a running check or a required review | The same comment, saying so |
| has nothing left | The comment is deleted, and one review is posted on that head commit: "Ready to merge", every item, and who merges it (the maintainer for a gated pull request, an agent under § 12.2 otherwise). A later commit that is ready gets its own |

The review is a comment. It never approves, never counts as a required review (§ 19.5), and says in its first line that no code was reviewed: it records the fleet's mechanical checks, which is stage A of the ADR.

`.github/scripts/dash-gen/pr_readiness.py` writes it: it calls `pr_review.py` for everything about a failed run and adds the rest. The items come from the PR queue's model, read for that one pull request with a single query, so the comment, `tools/dash prs ready --pr` and the console agree ([docs/PR-QUEUE.md](../../docs/PR-QUEUE.md#merge-readiness)). Every string that comes from the pull request (a task's words, a file path, a check's name) is escaped before it reaches the comment.

The comment is also brought up to date on the pull-request events that start no CI: opened, reopened, marked ready, converted to a draft, pushed to, labelled, unlabelled and edited. Those events start `pr-events.yml`, and `pr-review.yml` runs when it finishes, under the rule the failure summary already follows: it checks out the hub's tooling, never the pull request. The kit carries `pr-events.yml` from 0.5.0; a repo on an older stub updates the section only when a workflow finishes.

## Pull-request events without `pull_request_target`

Since 2026-12-02 GitHub refuses the `pull_request_target` event on a public repository unless the repository has an Actions policy that allows it ([GitHub's page](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target)). A refused run ends `startup_failure` with no job, and the reason is only on the run's web page. Kit 0.4.0 took the eight readiness events through that trigger, and the hub's AI review ran on it, so from 2026-12-03 neither started. Nothing here needs that event any more:

| What | Before | Now |
| --- | --- | --- |
| Merge readiness on a pull-request event | `pr-review.yml` on `pull_request_target`, with the token that writes | `pr-events.yml` on `pull_request`: no token, no secret, one job that only finishes. `pr-review.yml` runs on its `workflow_run`, from the default branch, and writes as before |
| The AI review | `pr-ai-review.yml` on `pull_request_target` | `pr-ai-review.yml` on `pull_request`, with every checkout named ([How it runs](#how-it-runs)) |

What changes for a pull request:

- **The comment follows an event by one short run.** `pr-events.yml` takes a runner for a few seconds; with readiness off its job is skipped and no runner starts. A pull request that edits or deletes `pr-events.yml` runs its own copy, which costs only its own comment's freshness: the comment still updates when its CI finishes.
- **A pull request with a merge conflict starts no `pull_request` run**, so its comment updates when the conflict is gone. It is not ready to merge in the meantime.
- **A fork's pull request is not reviewed by AI in CI.** A fork's `pull_request` run gets no secret. The pull request gets one line saying so, and a maintainer reviews it from a terminal (`tools/dash prs review --pr owner/repo#n`). GitHub treats a run that Dependabot itself starts the same way; none reaches the reviewer, because a Dependabot pull request is reviewed only on a `review` label (§ 19.6). That label is the maintainer's event, which by [GitHub's wording](https://docs.github.com/en/code-security/reference/supply-chain-security/troubleshoot-dependabot/dependabot-on-actions) gets the repo's secrets; it has not been tried here. If a run ever reaches the reviewer without the credential, the job fails with a message that says so.
- **A pull request that changes `pr-ai-review.yml` is not reviewed by its own copy.** The posting pass compares the file at the reviewed commit with the base branch's and, when they differ, posts one line and nothing the run wrote.

The other way to start these workflows again is the policy GitHub's page describes: in each repository, Settings → Actions → Policies, an event rule whose allowed events include `pull_request_target` (REST: `POST /repos/{owner}/{repo}/actions/policies`, rule `restrict_action_events`). The rule is an allowlist, so it must also list every other event the workflows it covers use, and `bamr87` is a personal account, so it is set repo by repo. That is a settings change, which is the maintainer's to make (constitution § 4); the kit does not depend on it.

## AI review

A pull request that is marked ready is read once by a model, which comments with what it found and who does what next (constitution § 19.7; [ADR 0012](../../docs/adr/0012-merge-readiness.md), stage B). It runs in the hub from `.github/workflows/pr-ai-review.yml`, which is also a reusable workflow: a fleet repo's stub (kit 0.6.0, seeded once `v2` carries it) calls it on the same three events and passes `hub-ref` and the repo's `CLAUDE_CODE_OAUTH_TOKEN`. A called workflow sees the caller's event, variables and repository, so every rule below holds there unchanged; only the hub's tooling is checked out by name (`bamr87/bamr87` at `hub-ref`). The model, the turn cap, the dollar cap and the daily cap are the hub's (`_data/fleet.yml` `pr_ai_review`).

| When | What happens |
| --- | --- |
| A pull request is opened ready, or a draft is marked ready, by an author with write-level standing (owner, member, collaborator) | It is reviewed |
| Anyone with triage rights adds the `review` label | It is reviewed, whoever wrote it and whether or not it is a draft |
| A push, an edit, any other label | Nothing. A review is never repeated on a push (§ 19.7); add the label again after new commits |
| A Dependabot, release or bot pull request | Nothing, unless it is given the label (§ 19.6) |
| A commit that already has its review | Nothing: one review per head commit |
| The repo has used the day's reviews (`max_per_day`), a commit was pushed after the request, or the diff holds only generated, vendored or binary files | One line on the pull request saying so, and how to ask again |
| The pull request comes from a fork, or changes `pr-ai-review.yml` itself | One line saying so. A maintainer reviews it from a terminal: `tools/dash prs review --pr owner/repo#n` |

### What it posts

Two things, both through `pr-review.yml`, both as `github-actions[bot]`:

- **Findings on the diff.** Each finding on a line the pull request adds is an inline comment with its severity and a rule id `ai-review/<category>` (correctness, security, rules, tests, docs, design). They travel through the `fleet-findings` channel described above, so they are deduplicated and capped like any check's.
- **One review per head commit.** It opens with a short summary, counts the findings, lists the ones that are not on an added line, and ends with the next actions. It is a comment: it never approves and never requests changes (§ 19.5), and it says its findings are advisory.

### Who does what next

The review names who moves each action, and gives the hand-off for it. The model chooses who; the hand-off text is fixed, so a diff cannot write a command into it.

| Who | Used for | The hand-off the review prints |
| --- | --- | --- |
| An agent | Mechanical work a coding agent can do from the findings alone: a fix, a missing test, a doc update | A maintainer comments `@claude address the AI review findings on this pull request`, which starts the repo's mention handler (`claude.yml`) |
| The author | A change only whoever opened the pull request can judge | Push the change to the branch |
| The maintainer | A decision: scope, risk, a rule being bent, anything touching governance, secrets, budgets, permissions or deploys | A decision, not work |

The review recommends and hands off. It starts nothing by itself: a bot's comment cannot trigger the mention handler, by design, so spending on a fix is still one comment from a person. Starting the fix without a person is stage C of ADR 0012.

### How it runs

| Job | Holds | Does |
| --- | --- | --- |
| `plan` in `pr-ai-review.yml` | A read-only token | `pr_ai_review.py plan` decides whether this pull request gets a review now and writes the brief: the diff with the new file's line number beside each line, the description, and what the PR queue already knows (so the reviewer does not report a failing check). Files past the size caps are named and left out |
| `review` in `pr-ai-review.yml` | The Claude credential, and a token that reads contents only and never reaches the agent | One session through the fleet route `claude-run`: an exact model, a turn cap and a dollar cap from `_data/fleet.yml` `pr_ai_review`. Read, Grep and Glob only. Then `pr_ai_review.py collect` holds the reply to the contract and uploads `fleet-findings` and `fleet-review` |
| `ci-failure` in `pr-review.yml` | The token that writes on pull requests | Its pass posts the findings inline and then, because the workflow that finished is the AI review, the review itself (`pr_review.ai_review_of`). No step was added for it |

The pull request's code is never checked out, on any job. The workflow runs on `pull_request`, where a checkout with no `ref:` is the pull request's merge commit, so every checkout names its ref: the hub's tooling at the default branch (or the caller's `hub-ref`), and the pull request's base commit for the reviewer to read. The reviewer's working directory holds the hub's tooling, the base commit (the code before the change) and the diff as text, so no `.claude/` settings, hook or `CLAUDE.md` from the pull request can load. The diff is still text someone else wrote, so the reply is treated as untrusted twice: `collect` keeps only what fits the contract (an item that does not is dropped and counted; a reply with no summary fails the job), and the posting pass validates the artifact again and escapes every word before it reaches the review.

On `pull_request` the workflow file itself is read from the pull request's merge commit, so a pull request that edits `pr-ai-review.yml` runs its own copy. The posting pass runs from the default branch and believes a run only when the pull request left that file as its base branch has it (`pr_ai_review.workflow_is_the_bases`: the file at the reviewed commit equals the file at the base's tip, or at the commit the branch forked from). The reviewed commit is the run's own, so a later push to the pull request changes nothing; the base is read as it stands when the review is posted, and only someone who can push to the base branch moves it. Otherwise it posts one line and nothing the run wrote. Someone who can push a branch to the repo can already run a workflow with its secrets, so the event gives them nothing new, and a fork's run gets no secret at all.

Which label was added is read by the script, never by a job condition. A label checked in an `if:` authorizes a pull request at one moment, and code scanning reports any checkout after it as a check a later push can outrun. So every `labeled` event reaches the plan step, which turns away any label but `review`, and turns away a pull request whose head moved after the event.

A review that was attempted and failed (a spent usage window, a reply that is not a review) fails the `review` job, and the CI-failure comment explains it like any other failed check. Re-run the job, or add the label again.

### Switch, caps and settings

| Setting | Value | Where |
| --- | --- | --- |
| Kill switch | `vars.PR_AI_REVIEW_ENABLED` must be `true`: off until set, as every new loop is. `vars.PR_REVIEW_ENABLED` set to `false` stops it too, because nothing would post it | `_data/fleet.yml` `switches.loops` `hub/pr-ai-review` |
| Model, turns, dollars | `claude-sonnet-5-5`, 25 turns, $4 a review, API-equivalent (estimate) | `pr_ai_review`, `budget.call_sites` `pr-ai-review.yml:review` |
| Reviews a day | 30 for the repo, in one UTC day | `pr_ai_review.max_per_day` |
| Size | 80 files, 40 kB a file, 240 kB a review, 30 findings | `pr_ai_review` |
| Files never read | Lockfiles, build output, vendored trees, binaries, and the repo's generated files | The script's defaults, plus `pr_ai_review.skip_paths` |

```bash
gh variable set PR_AI_REVIEW_ENABLED -R bamr87/bamr87 --body true    # arm it
gh workflow run pr-ai-review.yml -R bamr87/bamr87 -f pr=123          # a dry run: the review is in the run's summary, nothing is posted
tools/dash prs review --pr bamr87/bamr87#123                         # the same review in a local session; prints, posts nothing
```

The dry run works with the switch off, so the loop can be tried before it is armed. The local run is a capped session through `dash-gen ai-run --isolate`, with its cost on the AI ledger (§ 10.9).

### The `fleet-review` artifact

One file, `fleet-review.json`, with `schema: fleet-review/v1`, the `repo`, `number` and `head_sha` it reviewed, and either `status: reviewed` (`model`, `summary`, `findings`, `actions`, `files_reviewed`, `files_total`, `dropped`) or `status: skipped` with a `reason` (`daily-cap`, `moved`, `nothing-to-review`, `fork`; the posting pass writes `changed-workflow` itself). The posting pass rejects a document with a missing or extra key, a value outside its bounds, or a `repo`, `number` or `head_sha` that is not the run's own, and then posts nothing.

## Seeding

```bash
tools/fanout.sh --kit pr-review --target <name|all>                       # dry run
tools/fanout.sh --kit pr-review --target <name|all> --apply               # one PR per repo
tools/fanout.sh --kit pr-review --target <name|all> --upgrade --apply     # refresh untouched older stubs
```

The stubs call the hub at `@v2`, so a repo adopts them after the tag that carries what they call. The stub needs a `v2` cut that carries the readiness and `ai-analysis` jobs. `pr-events.yml` (0.5.0) calls nothing in the hub, so it seeds against the current `v2`. The AI review's stub (0.6.0) also needs that cut to carry the reusable `pr-ai-review.yml`, and lands in the kit only then, because `tools/test_template_pins.py` refuses a kit pin its ref cannot serve.

The switches are repo variables, projected from the hub's `_data/fleet.yml` `variables:` (`PR_READINESS_ENABLED`, `PR_AI_REVIEW_ENABLED`, `PR_AI_ANALYSIS_ENABLED`) by `tools/dash config sync --apply` on demand and by `token-rotation.yml` weekly. A repo that wants one off sets its own variable to `false` and drops it from the projection with a per-repo override.

`--upgrade` replaces a repo's stub only when it is byte-identical to the current template or to a shape in `archive/`; a hand-edited copy is left alone. Snapshot the outgoing stub into `archive/pr-review-<version>.yml` (with `__KIT_VERSION__` rendered) before changing the template. To refresh a stub that was appended to an open PR rather than merged, set `FANOUT_BRANCH` and `FANOUT_BASE_BRANCH` to that PR's head branch and `FANOUT_PR_APPEND=1`.

The findings channel lives in the reusable workflow, not the stub, so a seeded repo gets it with the next `v2` minor cut and no stub change. So do its one review per pass and its caps: the stub and the kit's version are unchanged by them.

## Moving the comment bots onto it

The workflow atlas rule `pr-comment` (warn) flags any workflow step that posts on a pull request by itself: `gh pr comment` or `gh pr review`, a `gh api` or `curl` write to a PR's comments or reviews, a sticky-comment action, or `github-script` creating a review or a PR comment. List a repo's sites with `tools/dash workflows lint --root projects/<repo>`.

The fan-out is one pull request per repo, each in that repo, and none is executed by the change that added the findings channel. Each replaces a check's own comment step with a `fleet-findings` upload (or, for a table, a job summary) and seeds the stub if the repo has none:

| Order | Repo | What moves | Why first |
| --- | --- | --- | --- |
| 1 | year-of-ai.github.io | `docs-warden.yml` writes its `--json` findings as `fleet-findings` (`kind: docs`) and drops `marocchino/sticky-pull-request-comment` | 16 of the audit's comments, 9 invalid, 6 on Dependabot PRs |
| 2 | it-journey | `content-quality.yml` `brand-gate` uploads findings (`kind: content`) instead of `gh pr comment`, which posted again on every push | Named in the audit |
| 3 | README | `docs-quality-check.yaml` uploads findings (`kind: docs`) instead of a `peter-evans/create-or-update-comment` dump; pr-review keeps only the lines the PR adds | It posted 40,038 repo-wide issues as one comment |
| 4 | lifehacker.dev | The `usage_report.rb` AI-usage meter writes to `$GITHUB_STEP_SUMMARY` (§ 19.8); no artifact | 29 meter comments, 25 as Amr |
| 5 | bamr87 (the hub) | `fleet-verify.yml`'s verify sticky and `jev-number.yml`'s ratify note | The two `pr-comment` warnings on the hub's own tree |

ai-world-view.github.io carries the same `docs-warden.yml` as year-of-ai and follows it. The rule stays a warning everywhere until a repo's fan-out PR lands (§ 19.9); turning it into a failure for a repo that has moved is a later change.

## Not built yet

- **The AI review's fleet stub (kit 0.6.0).** `pr-ai-review.yml` is reusable; its fleet caller joins the kit after the `v2` cut that carries it, then one fan-out pull request per repo.
- **An eval set for the reviewer (§ 13.1).** About 20 past pull requests with the findings a review must and must not report. Until it exists the findings are advisory: they never fail a build, and merge readiness does not count them. With it, an `error` finding becomes a `todo` item in the readiness list, as ADR 0012 stage B describes.
- **Handing work off without a person (ADR 0012, stage C).** The review names who does what and prints the hand-off. Starting the agent from an `error` finding, at most twice and then `needs-amr`, is the next stage; so is letting the PR queue's `address-review` task take a comment-only review as its brief.
- **The other two reviews.** The completeness review (§ 15.5, bamr87/bamr87#492) and the direction review (§ 28.3) are separate reviewers with their own markers; this one reviews the code.
- **Identity (§ 19.5):** posting as the fleet app instead of `github-actions[bot]` is bamr87/bamr87#565.
