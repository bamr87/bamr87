---
title: Reviewing 485 GitHub Actions workflows before changing one
date: 2026-12-18
categories:
    - devops
    - ai
tags:
    - github-actions
    - ci-cd
    - conventions
    - claude-code
    - monorepo
    - code-review
excerpt: The ask was to review every workflow in about forty repositories and plan how to harmonize them. The useful part was not reading YAML. It was turning the files into rows that can be counted, reading what the workflows actually post, and finding out that the plan's shape had been decided earlier the same day.
draft: true
lastmod: 2026-12-18T12:00:00.000Z
---

The ask was two sentences: review all the GitHub Actions workflows across all the repositories, looking at structure, patterns, names and dependencies, and build a plan to harmonize and simplify them. Also assess the comments they carry and the output they produce.

The hub at [bamr87/bamr87](https://github.com/bamr87/bamr87) manages about forty repositories. Together they hold 485 workflow files and 59,418 lines of YAML. Nobody reviews that by reading it. This post is about how the review was done, what it found, and what changed in how I would ask an agent to do it again.

## Get only the files you need

A workflow review needs one directory from each repository. Git can fetch exactly that:

```bash
git clone --depth 1 --filter=blob:none --sparse --no-tags https://github.com/OWNER/REPO
```

```bash
git -C REPO sparse-checkout set .github
```

`--depth 1` skips history, `--filter=blob:none` skips file contents until they are checked out, and `--sparse` checks out only the root. The second command then pulls the blobs under `.github/` and nothing else. Each repository took about a second, where a full clone of a content site can take minutes.

## Turn files into rows

The first instinct is to open the largest file and start forming opinions. The better first step is a table with one row per workflow file and a column for everything that can be read by machine: the display name, triggers, jobs, permissions, every `uses:` reference and how it is pinned, the count of comment lines, and whether the file posts a comment or writes a job summary.

The hub already had a parser and a linter for its own workflows. Running that same parser over every repository gave findings that mean the same thing everywhere. A second parser written for the review would have disagreed with the first in small ways, and every disagreement would have needed explaining.

**Tip for working with an agent:** ask it to find the tool the repository already uses to read the thing you are reviewing, and to reuse it. Then ask for the table before the opinion.

## What the rows showed

Counting changes what looks important. A few results:

- **Seven file names are 227 of the 485 files.** `ci`, `claude`, `conformance`, `release`, `markdown-oneline`, `pr-review` and `verify` come from shared kits. The fleet is more uniform than it looks from inside any one repository.
- **The kits moved and the copies did not.** One kit was at version 0.5.0 while 26 of its 28 copies were still 0.1.0. Grouping files by name and comparing a hash of each, with comments and whitespace stripped, shows drift in one pass.
- **The display name has five styles.** One capitalised word, the bare file name, sentence case, Title Case and an emoji prefix. The name is what a person sees in the Actions sidebar and in every check on a pull request.
- **A quarter of all lines are comments.** The median header is 11 lines and the longest is 99. Many of those lines are history: incident dates, run ids, timings. That history has a better home in the commit message and the topic's document.
- **49 references point at `@main`.** A reusable workflow called at a branch changes every caller's CI on each merge, with no review on the caller's side and no way to roll one repository back.

## Read what the workflows say, not only what they are

The request included "the output of the workflows". The YAML shows that a step can post a comment. It does not show how often it does.

The GitHub API does. Listing the 300 newest issue and pull-request comments of a repository, then grouping them by author and by their first line, took one call per hundred comments. In one repository 132 of the 300 were the same cost table, posted on every pull request an agent opened. In another, four workflows posted five kinds of comment, most of them new on every push instead of edited in place, and one thread had collected fourteen.

No reading of the workflow files would have ranked those problems first. The comments themselves did.

## Check what has already been decided

Before proposing anything, the agent searched the repository's issues and open pull requests. Two things turned up.

A survey from eight days earlier had covered pinning, branch protection, security scanning and auto-merge, and seven of its issues were still open. Repeating that work would have produced a second list of the same findings.

And a pull request opened earlier that day proposed new operating rules: a limit on open pull requests per repository, routine green changes merged without waiting, a freeze on new scheduled workflows, and a lighter kit for experimental repositories. That set the shape of the plan before a line of it was written. A plan that added a new checking loop, or opened sixty pull requests at once, would have contradicted rules the maintainer had just asked for.

So the plan became five phases in a fixed order: retire what is not needed, bring the shared callers up to date, consolidate the families that were copied between repositories, then apply the naming, comment and output conventions, and last, enforce them. Retiring comes first because there is no point in renaming a file that is about to be deleted.

**Tip for working with an agent:** have it read the open pull requests and the newest decisions before it plans. A repository's direction is often in a change that has not merged yet.

## A few things about GitHub Actions worth knowing

- **A check is named by its jobs.** For a reusable workflow, the check a branch rule requires is `<caller job> / <called job>`, such as `ci / ci`. Renaming a workflow's display name does not change it. Renaming a job does.
- **`workflow_run` couples workflows by display name**, so a rename can silently detach a follower.
- **A pull request opened with the job's own `GITHUB_TOKEN` starts no workflows.** If automation opens a pull request that must be tested, it needs a different credential.
- **A job summary is the place for tables.** Cost, usage and test tables written to `$GITHUB_STEP_SUMMARY` stay with the run. Posted as comments, they bury the conversation.
- **`|| true` and `continue-on-error` make a run green.** They do not make it correct. A job that checked nothing should say so.

## What I would do differently

**Ask for the base of every number.** Several counts in the first draft were wrong in ways only a recheck found. A search for squash merges matched a workflow that greps for the word `--squash` in order to block it. A count of steps with no name included every `uses: actions/checkout` step, which never has one. A count of experimental-tier files was off by four. None of these changed the plan, but each would have been quoted later. The agent rechecked every figure with a second script before the document was committed, and that pass is worth asking for by name.

**Keep mechanical fan-out out of the main thread.** Attaching and cloning forty repositories produces a great deal of tool output and no insight. Handing that to a sub-agent, with an exact recipe and a request for a one-table report, kept the working context for the analysis.

**Size the plan to be merged.** An earlier refactor in this repository touched 130 files in one pull request and was closed unmerged after nine days. The plan here is written as slices of one repository and one concern each, because a plan that cannot be reviewed is not a plan.

The review produced one document and no workflow changes. That is the right amount for a first step: the decisions it lists belong to the maintainer, and every slice after it is small enough to read.
