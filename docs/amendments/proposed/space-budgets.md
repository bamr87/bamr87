<!-- kit: governance v0.1.0 -->

# NEW — Space budgets: files, builds and stored artifacts stay small, within limits set at the hub

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-28
- **Proposed by:** Claude Code, at Amr's request on 2026-12-28: "do the banner conversion and image cleanup PR. also draft a constituional requirement for these kinds of space optimizations and practices with configurable options at the hub."
- **Ratified by:**
- **Affects:** constitution § 41 (new); PRD and feature ids: none
- **Supersedes:** none (extends § 36.5; container images stay under § 21)
- **Related:** the work that prompted it, [bash-365/bash-365.com#125](https://github.com/bash-365/bash-365.com/pull/125) (merged) and [bash-365/bash-365.com#126](https://github.com/bash-365/bash-365.com/pull/126) (open); constitution § 8, § 10.8, § 13, § 18.4, § 21, § 26, § 36.4, § 36.5, § 36.6; amendment [0048](../0048-lint-everywhere.md) (the lint kit); [`docs/specs/FRONTEND.md`](../../specs/FRONTEND.md) UPS-FE-41

## Context

On 2026-12-28, the public site of bash-365.com grew to 207 MiB when it took in copies of the organization's other sites. Azure's Free plan accepts 250 MB for one environment. Looking for room showed how the space had been used:

- 39 preview banners saved as PNG took 68.0 MiB. The same pictures as JPEG, at the same dimensions and quality 85, take 8.9 MiB, and the most altered one, compared side by side at twice the size, showed no visible difference.
- 13 large images that nothing used took 26.1 MiB. One of them was cut off partway and could not be opened in full.
- The banner generator received JPEG from one provider and converted it to PNG. Converting the files without changing the generator would have lost the saving again, one post at a time.
- Azure's Free plan has three preview environments. Open pull requests held all three, so the deploy check of every later pull request failed for a reason that had nothing to do with the change.

With the first two fixed in #126, the site is 122 MiB.

The rest of the fleet has the same pattern. On 2026-12-28, four repositories held 121 PNG files over 500 KB, 103 MiB together:

| Repository            | Files in the tree | PNG files over 500 KB |
| --------------------- | ----------------: | --------------------: |
| bamr87/zer0-mistakes  |           159 MiB |           79 (63 MiB) |
| bamr87/lifehacker.dev |           135 MiB |           23 (24 MiB) |
| bamr87/it-journey     |            95 MiB |           12 (10 MiB) |
| bamr87/zer0-CMS       |            71 MiB |             7 (6 MiB) |

Existing rules cover only parts of this:

- The lint kit refuses a file over 1,000 KB, but only when a commit touches it. It says nothing about format, unused files or total size.
- `_data/architecture.yml` caps a committed `_data` file at 512 KB, in the hub only.
- The site quality kit can cap what one page downloads, but not the size of the site.
- UPS-FE-41 asks for post banners at `assets/images/previews/<slug>.png`. The fleet's own standard names the heavier format.
- In the hub, 28 of 31 artifact uploads set a retention period, from 1 to 30 days. The other three use the repository's default, which GitHub sets to 90 days.

## Build, align, and reuse review (§ 10.8)

Internal reuse comes first. Licenses were read from GitHub on 2026-12-28.

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| Lint kit (`templates/lint/`), `check-added-large-files` from [pre-commit-hooks](https://github.com/pre-commit/pre-commit-hooks) | MIT | Reuse | Already limits one file to 1,000 KB in every repository and tier. The value stays; this section names it. |
| `tools/conformance.py` and the UPS contracts | hub | Extend | Already grades each repository, with a warn-only rollout. The format, unused-file and retention checks belong here. |
| `_data/fleet.yml` | hub | Extend | The home of fleet settings, with per-repository overrides in `image_overrides` and `variable_overrides`. `space:` follows them. |
| Site quality kit (`templates/site-quality/`) | hub | Reuse | Its Lighthouse size budgets cover the weight of one page. No second page-weight check. |
| The size step in bash-365.com's `azure-swa.yml` | — | Reuse | A short shell step that reports size by folder, warns at 90% and fails at the limit. It moves into the shared workflow. |
| [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU | Adopt | Converted and measured the banners. Installs with `pip` on any runner. |
| [sharp](https://github.com/lovell/sharp) | Apache-2.0 | Align | The same job in Node, for a repository that already builds with it. |
| [calibreapp/image-actions](https://github.com/calibreapp/image-actions) | GPL-3.0 | Reject | Commits compressed files to pull requests by itself. It does not fix the generator or rename references. |
| [github/git-sizer](https://github.com/github/git-sizer) | MIT | Reference | Measures git history, which this section does not limit. |
| Git LFS | — | Reject | Moves large files elsewhere and leaves them just as large for the reader. |
| A new repository or service | — | Build: rejected | § 36.6, one home per concern. |

## The options

A proposed first version of the block. **Nothing reads it yet, and this pull request does not add it:** it lands with the checks, after ratification.

```yaml
# Space budgets (constitution § 41). Most specific wins: defaults, then kinds, then overrides.
space:
  defaults:
    committed_file: { max_kb: 1000, level: error } # the lint kit's value today
    image: { max_kb: 500, max_width_px: 1920, quality: 85, level: warn }
    unused_files: { keep: [], level: warn }
    output: { host: github-pages, warn_at_percent: 90, level: error }
    artifacts: { retention_days: 30, level: warn }
    previews: { close_with_pull_request: true, level: warn }
  hosts: # what each host accepts; not ours to change
    github-pages: { max_mb: 1000 }
    azure-swa-free: { max_mb: 250, all_environments_mb: 500, max_files: 15000, previews: 3 }
  kinds: {} # app, api, lib, cli, ext, site, content
  overrides:
    bash-365.com: # the name in _data/projects.yml
      output: { host: azure-swa-free }
      reason: Deploys to Azure Static Web Apps on the Free plan.
```

Why these numbers:

| Option | Value | Reason |
| --- | --- | --- |
| `committed_file.max_kb` | 1000 | In force now. The lint kit is the same file in every repository, so this option has no per-repository value; `.github/lint-exclude` stays the way to exempt a path. |
| `image.max_kb` | 500 | The largest of bash-365.com's 84 banners is 395 KB as JPEG. |
| `image.max_width_px` | 1920 | Nine large images still in use on bash-365.com go from 19.2 to 2.9 MiB at this width. |
| `output.warn_at_percent` | 90 | What bash-365.com uses. |
| `artifacts.retention_days` | 30 | The longest period any hub workflow sets today. |
| `hosts` | see above | [Azure Static Web Apps quotas](https://learn.microsoft.com/en-us/azure/static-web-apps/quotas) and [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits), read on 2026-12-28. |

## Amendment

Add constitution § 41:

> ## 41. Space budgets
>
> _(amendment `space-budgets`)_
>
> 1. **Space has a budget** — every repository keeps four things no larger than the people who use them need: the files it commits, the output it publishes (a site, an app bundle, a package or an extension), the artifacts its workflows store, and the preview environments it holds open. Container images stay under § 21 and AI spend under § 13.
> 2. **The options live at the hub** — `_data/fleet.yml` `space:` holds every limit: the defaults, each host's own limits, and values per kind of repository and per repository. The most specific value wins, option by option. Each rule has a level: `off`, `warn` or `error`. A value set for one repository carries a reason, and one that loosens a rule also carries an end date. Repositories read the options and keep no copy of them. Changing a value is an ordinary pull request; changing this section is an amendment.
> 3. **The right format at the right size** — a photo or a painted picture is saved in a lossy format (JPEG, WebP or AVIF). PNG is for transparency, and for screenshots and drawings that come out smaller that way. No image is larger or wider than the `image` options allow. The tool that makes a file writes it in the right format: a pull request that converts files also changes their generator, templates and documentation, so that the next file does not undo the saving.
> 4. **Nothing unused ships** — a file that nothing uses is removed, and git history is its archive. Before removing one, the author searches the source as well as the built output, opens the file, and lists it in the pull request with its size and what it shows. A file kept on purpose is named in the `unused_files.keep` option.
> 5. **Measured on every build** — a build that publishes writes the size of its output, by folder, into its run summary. It warns when the output passes `output.warn_at_percent` of the host's limit and fails above the limit itself, before the deploy does.
> 6. **Stored things expire** — every artifact a workflow uploads sets a retention period within the `artifacts.retention_days` option. A preview environment closes with its pull request. When a host has no free preview left, the failed check says so and names the pull requests that hold them.
> 7. **Saving space loses nothing** — readers see no difference: pages are compared before and after, and a published address that changes is redirected or named in the pull request as one that stops working. Git history is never rewritten to save space unless Amr approves it for that repository.
> 8. **Scripts, not agents** — checks and conversions are deterministic tier-0 steps. They run in the lint kit (§ 36.5), in the build and in `tools/conformance.py`, and add no scheduled workflow and no AI call.
> 9. **Rollout** — Claude Code implements this after ratification (§ 26). Checks warn in a repository until its adoption pull request lands, and use the configured level after that. A repository at the `experiment` tier carries only the lint kit's file limit (§ 36.5). Archived repositories, upstream files in a fork, and paths in `.github/lint-exclude` are exempt.

§ 41 is the next free section on `main` after § 40 (amendment 0053). If another amendment takes it first, this one moves to the next free section.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-28. Following the `universal-documentation-standard` and `frontend-github-source-link` precedent, this pull request adds the slug `space-budgets` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision. If he would rather wait for the freeze to end, the pull request can stay open, or be closed and refiled after 2027-01-31.

## Consequences

- One place at the hub answers how large a file, an image, a site or an artifact may be, and one line there changes the answer for a repository.
- Nothing fails because of this amendment alone. Checks do not exist yet, and they warn first.
- Follow-up after ratification, by Claude Code (§ 26), in this order:
  1. Add the `space:` block, its prose in `docs/FLEET-CONFIG.md`, and a test that every value has a reader.
  2. Change UPS-FE-41 so that it no longer names `.png`, and add UPS rows for the format, unused-file, output and retention rules, marked `rollout: warn`.
  3. Add the checks to `tools/conformance.py`, and move the size step into the shared build workflow.
  4. Fix the other generators that write PNG banners, starting with `bamr87/zer0-image-generator`, before converting files in the four repositories above.
- An unused-file check can be wrong: a script may build a file name at run time, or another repository may link to the file. That is why it starts at `warn`, has a `keep` list, and never deletes anything itself.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
