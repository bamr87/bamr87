# SDLC guide screenshots

> The screenshots [`docs/SDLC.md`](../../../SDLC.md) shows, what each one is evidence of, and how to take them again.

Captured on 2026-12-12 at 1440×900, then palette-quantized to keep the files small. The GitHub pages were read signed out, so they show only what the public sees. The console pages come from a read-only review copy of the console, started from a worktree at `fe0d3d5c` (the tip of `main` that day) with GitHub writes and credential edits switched off; the banners in two of them say so. No image shows a token, a secret or a private repository.

| File | Page | What the reader should notice |
| --- | --- | --- |
| `github-issue--desktop.png` | [bamr87/bamr87#1160](https://github.com/bamr87/bamr87/issues/1160) | The fleet labels in the sidebar, the house template in the body, the parent epic under the title |
| `github-pr-list--desktop.png` | [the hub's open pull requests](https://github.com/bamr87/bamr87/pulls) | Each row's labels, ticked-task count and check count |
| `github-pr-gated--desktop.png` | [bamr87/bamr87#1175](https://github.com/bamr87/bamr87/pull/1175) | The `needs-amr` label that marks a gated pull request |
| `github-pr-ci-comment--desktop.png` | the same pull request, further down | The sticky CI failure summary and the AI analysis under it |
| `github-pr-readiness--desktop.png` | [bamr87/bamr87#1254](https://github.com/bamr87/bamr87/pull/1254) | The merge-readiness table: what is left and who moves it |
| `github-actions-post-merge--desktop.png` | [Actions → `jev-number.yml`](https://github.com/bamr87/bamr87/actions/workflows/jev-number.yml) | One run on `main` for each merged pull request |
| `github-release-pr--desktop.png` | [bamr87/it-journey#990](https://github.com/bamr87/it-journey/pull/990) | A release pull request: the version, the generated changelog, `autorelease: pending` |
| `github-auto-merged-pr--desktop.png` | [bamr87/lifehacker.dev#995](https://github.com/bamr87/lifehacker.dev/pull/995), the end of the timeline | A pull request the repository's auto-merge lane merged: github-actions merged it after 11 checks passed and deleted its branch |
| `github-ratification-pr--desktop.png` | [bamr87/bamr87#1245](https://github.com/bamr87/bamr87/pull/1245) | A ratification-record pull request from `chore/jev-ratify`, labelled `governance` and `jev-ratify`, merged by the post-merge job |
| `console-work-board--desktop.png` | Harnesses → Work board (`/work`) | The lanes, the next-run cut line and the cards |
| `console-pr-queue--desktop.png` | Fleet → PR queue (`/prs`), the Decide view | The decision groups and the _Ready for your decision_ rows |
| `console-pr-detail--desktop.png` | `/prs?pr=bamr87/bamr87#1254` | One pull request's next step, merge command and readiness checklist |
| `console-switches--desktop.png` | Harnesses → Switches (`/switches`) | Each loop's toggle, effective state, live value and variable |
| `console-loops--desktop.png` | Harnesses → Loops (`/loops`) | One card per loop with its schedule and output age |
| `console-operations--desktop.png` | Operate → Operations (`/ops`) | The operation allowlist |

## Taking them again

Start a review copy of the console beside the running one, from the checkout whose page you want to show:

```bash
CONSOLE_PORT=4012 DASH_CONSOLE_GITHUB_WRITES=off DASH_CONSOLE_AUTH=off DASH_CONSOLE_JOBS="$(mktemp -d)" tools/console/run.sh
```

Open each page at 1440×900, wait for its data, and save the viewport as PNG under the same name. Then quantize each PNG to an 8-bit palette with no dithering (Pillow's `Image.quantize(colors=256, dither=Image.Dither.NONE)`, or any palette optimizer): that took this set from 2.7 MB to 1.05 MB at 45 dB PSNR or better, with no visible change. Use a signed-out browser for the GitHub pages. Look at every image before committing it: a guide image never shows a token, a secret, a credential or private data (constitution § 24.5). The Fleet project board is not captured because it is not public.
