# verify/demo — your scenarios, filmed

> Seeded by the hub's verify kit (bamr87/bamr87 `templates/verify/`, since 0.4.0). The scenarios in `verify/scenarios/` are the repo's frontend test suite; `node verify/runner.mjs --demo` plays the same scenarios as one narrated 1080p video of the product. One script, so the demo can never show something the tests do not check.

## Run it

```bash
node verify/runner.mjs --start                 # test: start the app in a sandbox, run every scenario → evidence
node verify/runner.mjs --start --demo          # demo: the same scenarios, recorded → ~/.cache/verify-demo/<repo>/
node verify/runner.mjs --start --demo --only a,b   # a short cut of two scenes
```

`--start` reads `verify/verify.yml` `sandbox:` (a free port, a temp dir, no tokens, a browser that reaches only the app). Without it, the runner uses an app you already started (`--base URL`). A demo needs `ffmpeg` with libx264 (`$VERIFY_FFMPEG` or on PATH); without it, the frames, captions and timeline are kept and the runner says how to finish. `$VERIFY_CHROMIUM` points both modes at a Chromium you already have.

Output (`--demo-out DIR`, `$VERIFY_DEMO_OUT`, verify.yml `demo.out`, else `~/.cache/verify-demo/<repo>/`): `<name>.mp4` (H.264 1080p60, BT.709, AAC at -16 LUFS), `<name>.srt` (the captions, already burned in), `timeline.json` (chapters, marks, scene spans, caption cues), `demo-report.json` (every step's result) and `shots/`. Keep videos out of git: link them from an evidence README.

## Write a scene

A scenario becomes a scene with a `demo:` block and a few demo-only steps. A test run skips the demo-only steps; a demo acts every step on camera, cuts the waiting, and still checks every `expect`.

```yaml
id: search
feature: APP-012
start: /                         # a test opens this first; a demo continues from the scene before
title: "Search finds a post by its title"
demo:
  chapter: Search                # the chapter lower-third (default: the title)
  headline: Find anything in two keystrokes
  narration: "<b>{{api:/api/posts|total}}</b> posts, one search box."
steps:
  - click: 'input[type="search"]'
  - type: "verify"
  - caption: "Results update as you type."
  - expect: { visible: 'text=Verify every change' }
  - ring: { selector: 'text=Verify every change', tag: "best match", ms: 1400 }
  - hold: 800
  - screenshot: search
```

| Demo-only step | What it does on camera |
| --- | --- |
| `caption: "<html>"` | The narration line in the caption band; the previous one stays up long enough to read (`demo.reading_cps`, 18 characters a second). `""` clears it. |
| `chapter: { title, headline, verb }` | A numbered lower-third and the agent panel's spinner verb. Automatic after a scene's first navigation unless the scene places one. |
| `say: "<html>"` · `prompt: "text"` · `tool: { name, args, out: [lines] }` · `done: "text"` | Lines in the optional agent-transcript panel (`demo.transcript`). |
| `ring: { selector, tag, ms }` | A highlight around an element, with a tag. |
| `hold: ms` | Let a moment land. |
| `card: { eyebrow, title, subtitle, pills, foot }` / `card: null` | A full-screen card mid-take (title and end cards come from `demo:`). |

`{{api:/path|field.path}}` in any step or caption quotes the app's own JSON when the step runs, so a number on screen is the number the page shows. `expect: { api: { get, status, has, min } }` checks that data in a test run too.

## How it records

`stage.html` is a 1600x900 page rendered at device scale 1.2: the app framed in a browser window (its URL in the bar), the optional transcript panel, the caption band, the cursor, ripples, rings, lower-thirds and cards. `director.mjs` drives it. Every navigation and data fetch runs inside a pause of `recorder.mjs`, so the video jumps from action to settled page. The cursor glides between targets and clicks with a ripple, and typing is visible. A watchdog stops a take at 20000 frames or 30 minutes (`VERIFY_DEMO_MAX_FRAMES`, `VERIFY_DEMO_MAX_WALL_MIN`). `music.mjs` composes a score to the take's timeline: a swell under the title card, a groove from the first chapter, a peak at `demo.peak`, and a resolve on the end card. It is synthesised and deterministic, so the same timeline always gives the same audio. `media.mjs` encodes the video, normalises the audio and muxes them.

In the demo browser only, the app's `frame-ancestors` and `X-Frame-Options` headers are dropped so the stage can frame it. An app that changes when framed (one that checks `self !== top`) can ship a `demo.frame_init` script that runs before its own. Text matching verify.yml `redact:` (every screenshot, test and demo) or `demo.redact` (the demo only) is blurred, and `demo.dismiss` selectors (cookie banners) are clicked once when they show. The app itself is not changed.
