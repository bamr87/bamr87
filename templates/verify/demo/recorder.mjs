// =============================================================================
// verify/demo/recorder.mjs — capture a page frame by frame, with the waiting cut out
// =============================================================================
// kit: verify (seeded from bamr87/bamr87 templates/verify/demo/)
//
// CDP Page.startScreencast streams a JPEG for every composited frame. pause()
// and resume() bracket anything a viewer should not sit through (a page load,
// a data fetch): frames inside a pause are dropped, and eff(t) maps a wall-clock
// time to video time with every pause removed, so the concat list's durations
// play the take back at the pace it was acted, minus the waits.
//
// A watchdog stops the process when a take passes maxFrames or maxWallMs: a hung
// page keeps the compositor busy, and a hung take once wrote 54 GB of frames.
// =============================================================================
import fs from 'node:fs';
import path from 'node:path';

const now = () => Date.now() / 1000;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class Recorder {
  constructor(cdp, dir, { maxFrames = 20000, maxWallMs = 30 * 60000, quality = 92, width = 1920, height = 1080 } = {}) {
    Object.assign(this, { cdp, dir, maxFrames, maxWallMs, quality, width, height });
    this.n = 0; this.frames = []; this.pauses = []; this.startT = null; this.pausedAt = null; this.endT = null; this.wall0 = null;
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(dir, { recursive: true });
  }

  async attach() {
    this.cdp.on('Page.screencastFrame', (ev) => this.onFrame(ev));
    await this.cdp.send('Page.startScreencast', { format: 'jpeg', quality: this.quality, maxWidth: this.width, maxHeight: this.height, everyNthFrame: 1 });
  }

  keep(t) {
    if (this.startT === null || t < this.startT) return false;
    if (this.endT !== null && t > this.endT) return false;
    if (this.pausedAt !== null && t >= this.pausedAt) return false;
    for (const [a, b] of this.pauses) if (t >= a && t < b) return false;
    return true;
  }

  write(t, data) {
    if (this.wall0 === null) this.wall0 = Date.now();
    if (this.n >= this.maxFrames || Date.now() - this.wall0 > this.maxWallMs) {
      console.error(`demo watchdog: stopping the take at ${this.n} frames, ${Math.round((Date.now() - this.wall0) / 1000)} s wall-clock (VERIFY_DEMO_MAX_FRAMES / VERIFY_DEMO_MAX_WALL_MIN)`);
      process.exit(3);
    }
    const f = path.join(this.dir, `f${String(this.n++).padStart(6, '0')}.jpg`);
    fs.writeFileSync(f, Buffer.from(data, 'base64'));
    this.frames.push({ t, f });
  }

  onFrame({ data, metadata, sessionId }) {
    this.cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
    if (this.keep(metadata.timestamp)) this.write(metadata.timestamp, data);
  }

  async snap(t) {
    const { data } = await this.cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: this.quality });
    this.write(t, data);
  }

  get started() { return this.startT !== null; }
  async begin() { this.startT = now(); await this.snap(this.startT); }
  pause() { if (this.pausedAt === null) this.pausedAt = now(); }
  async resume() {
    if (this.pausedAt === null) return;
    const t = now();
    this.pauses.push([this.pausedAt, t]);
    this.pausedAt = null;
    await this.snap(t + 0.0001); // the first frame after a cut is the settled page, not a stale one
  }
  /** Video seconds since begin(), at wall-clock `t` (default: now, or the pause start while paused). */
  eff(t) {
    if (this.startT === null) return 0;
    const at = t ?? this.pausedAt ?? now();
    let p = 0;
    for (const [a, b] of this.pauses) if (b <= at) p += b - a;
    return at - this.startT - p;
  }
  /** Seconds of the current pause so far (0 when not paused). */
  pausedFor() { return this.pausedAt === null ? 0 : now() - this.pausedAt; }

  async finish() {
    if (this.pausedAt !== null) await this.resume();
    this.endT = now();
    await sleep(300);
    await this.cdp.send('Page.stopScreencast').catch(() => {});
  }

  /** Write an ffmpeg concat list whose durations replay the take in video time. */
  writeList(file) {
    const fr = this.frames.filter((x) => this.keep(x.t)).sort((a, b) => a.t - b.t);
    if (!fr.length) throw new Error('no frames were captured');
    const lines = [];
    for (let i = 0; i < fr.length; i++) {
      const e0 = this.eff(fr[i].t);
      const e1 = i + 1 < fr.length ? this.eff(fr[i + 1].t) : this.eff(this.endT);
      lines.push(`file '${fr[i].f}'`, `duration ${Math.max(0.001, e1 - e0).toFixed(4)}`);
    }
    lines.push(`file '${fr[fr.length - 1].f}'`);
    fs.writeFileSync(file, `${lines.join('\n')}\n`);
    const seconds = this.eff(this.endT);
    return { frames: fr.length, seconds, fps: fr.length / seconds };
  }
}
