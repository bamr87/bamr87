// =============================================================================
// verify/demo/music.mjs — an original background score, composed to a demo's timeline
// =============================================================================
// kit: verify (seeded from bamr87/bamr87 templates/verify/demo/)
//
// Zero dependencies: wavetable and sine-table oscillators, RBJ biquads, a
// Freeverb-style reverb and a seeded noise source, so the same timeline always
// renders the same 32-bit float WAV. 120 BPM in A minor (Am9 | Fmaj9 | Cadd9 |
// G6/9, two bars each): a pad swell under the title card, a groove from the
// first chapter that builds, a peak from the `peak` mark (a demo's montage or
// last act), and a resolve on the end card. Nothing is sampled or looped from
// anyone else's music.
//
//   import { renderScore } from './music.mjs';
//   renderScore({ seconds, downbeat, peak, outro }, 'music.wav');
//   node verify/demo/music.mjs timeline.json music.wav   (timeline.json from a demo run)
// =============================================================================
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const SR = 48000;
const TAU = Math.PI * 2;

// ---------------------------------------------------------------- primitives
function rngFrom(seed) {
  let a = seed >>> 0;
  const u = () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const normal = () => { let x = 0; while (x === 0) x = u(); return Math.sqrt(-2 * Math.log(x)) * Math.cos(TAU * u()); };
  return { u, normal };
}
const hz = (m) => 440 * 2 ** ((m - 69) / 12);
const SINE = (() => { const n = 8192; const t = new Float32Array(n + 1); for (let i = 0; i <= n; i++) t[i] = Math.sin((TAU * i) / n); return t; })();
const sinT = (ph) => { const x = (ph / TAU) % 1; const p = (x < 0 ? x + 1 : x) * 8192; const i = p | 0; return SINE[i] + (SINE[i + 1] - SINE[i]) * (p - i); };

/** One cycle of a band-limited waveform from harmonic amplitudes (index 0 = fundamental). */
function wavetable(amps, size = 4096) {
  const t = new Float32Array(size + 1);
  for (let k = 0; k < amps.length; k++) {
    if (!amps[k]) continue;
    for (let i = 0; i <= size; i++) t[i] += amps[k] * Math.sin((TAU * (k + 1) * i) / size);
  }
  return t;
}
function oscTable(table, f, n, phase0 = 0) {
  const size = table.length - 1; const out = new Float32Array(n);
  let p = phase0 * size; const inc = (f * size) / SR;
  for (let i = 0; i < n; i++) { const j = p | 0; out[i] = table[j] + (table[j + 1] - table[j]) * (p - j); p += inc; if (p >= size) p -= size; }
  return out;
}

/** RBJ cookbook biquad, applied in place. */
function biquad(x, kind, f, q = Math.SQRT1_2) {
  const w = (TAU * f) / SR; const cw = Math.cos(w); const al = Math.sin(w) / (2 * q);
  let b0, b1, b2; const a0 = 1 + al, a1 = -2 * cw, a2 = 1 - al;
  if (kind === 'lowpass') { b0 = (1 - cw) / 2; b1 = 1 - cw; b2 = b0; }
  else if (kind === 'highpass') { b0 = (1 + cw) / 2; b1 = -(1 + cw); b2 = b0; }
  else { b0 = al; b1 = 0; b2 = -al; } // bandpass, 0 dB peak
  const B0 = b0 / a0, B1 = b1 / a0, B2 = b2 / a0, A1 = a1 / a0, A2 = a2 / a0;
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (let i = 0; i < x.length; i++) { const y = B0 * x[i] + B1 * x1 + B2 * x2 - A1 * y1 - A2 * y2; x2 = x1; x1 = x[i]; y2 = y1; y1 = y; x[i] = y; }
  return x;
}
const hp4 = (x, f) => biquad(biquad(x, 'highpass', f, 0.5412), 'highpass', f, 1.3066); // 4th-order Butterworth
const band = (x, lo, hi) => biquad(biquad(x, 'highpass', lo), 'lowpass', hi);

class Bus {
  constructor(n) { this.L = new Float32Array(n); this.R = new Float32Array(n); this.n = n; }
  /** Mix a mono signal at `at` seconds with equal-power pan (-1..1). */
  place(at, sig, gain = 1, pan = 0) {
    const i0 = Math.round(at * SR); const a = ((pan + 1) * Math.PI) / 4; const gl = gain * Math.cos(a), gr = gain * Math.sin(a);
    const j0 = Math.max(0, i0), j1 = Math.min(this.n, i0 + sig.length);
    for (let j = j0; j < j1; j++) { const s = sig[j - i0]; this.L[j] += s * gl; this.R[j] += s * gr; }
  }
  placeStereo(at, l, r, gain = 1) {
    const i0 = Math.round(at * SR); const j0 = Math.max(0, i0), j1 = Math.min(this.n, i0 + l.length);
    for (let j = j0; j < j1; j++) { this.L[j] += l[j - i0] * gain; this.R[j] += r[j - i0] * gain; }
  }
}

/** Freeverb-style stereo reverb (8 damped combs + 4 allpasses per side). */
function reverb(L, R, { room = 0.84, damp = 0.3, wet = 0.3 } = {}) {
  const combs = [1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617].map((d) => Math.round((d * SR) / 44100));
  const alls = [556, 441, 341, 225].map((d) => Math.round((d * SR) / 44100));
  const side = (x, spread) => {
    const out = new Float32Array(x.length);
    const cb = combs.map((d) => ({ buf: new Float32Array(d + spread), i: 0, s: 0 }));
    const ab = alls.map((d) => ({ buf: new Float32Array(d + spread), i: 0 }));
    for (let n = 0; n < x.length; n++) {
      const inp = x[n] * 0.015; let acc = 0;
      for (const c of cb) { const y = c.buf[c.i]; c.s = y * (1 - damp) + c.s * damp; c.buf[c.i] = inp + c.s * room; if (++c.i >= c.buf.length) c.i = 0; acc += y; }
      for (const a of ab) { const b = a.buf[a.i]; const y = -acc + b; a.buf[a.i] = acc + b * 0.5; if (++a.i >= a.buf.length) a.i = 0; acc = y; }
      out[n] = acc;
    }
    return out;
  };
  const wl = side(L, 0), wr = side(R, 23);
  for (let n = 0; n < L.length; n++) { L[n] += wet * wl[n]; R[n] += wet * wr[n]; }
}

// ---------------------------------------------------------------- instruments
function makeInstruments(rng) {
  const cache = new Map();
  const memo = (key, fn) => { if (!cache.has(key)) cache.set(key, fn()); return cache.get(key); };
  const noise = (n) => { const x = new Float32Array(n); for (let i = 0; i < n; i++) x[i] = rng.normal(); return x; };

  const padNote = (m, dur, bright) => memo(`pad${m}/${dur.toFixed(2)}/${bright.toFixed(1)}`, () => {
    const n = Math.round((dur + 1.2) * SR); const out = new Float32Array(n); const tilt = 2.2 - bright;
    for (const cents of [-6, 0, 6]) {
      const f = hz(m) * 2 ** (cents / 1200); const kmax = Math.min(14, Math.floor(15000 / f));
      const tab = wavetable(Array.from({ length: kmax }, (_, k) => 1 / (k + 1) ** tilt));
      const v = oscTable(tab, f, n, rng.u());
      for (let i = 0; i < n; i++) out[i] += v[i] / 3;
    }
    for (let i = 0; i < n; i++) { const t = i / SR; out[i] *= Math.min(1, t / 0.7) * (t < dur ? 1 : Math.exp(-(t - dur) / 0.37)); }
    return out;
  });
  const pluck = (m, bright) => memo(`pl${m}/${bright.toFixed(1)}`, () => {
    const n = Math.round(0.7 * SR); const out = new Float32Array(n); const f = hz(m);
    for (let k = 1; k <= 8 && k * f < 14000; k++) {
      const dk = 1 / 0.28 + k * (5.5 - 2.5 * bright); const amp = 1 / k ** 1.1;
      for (let i = 0; i < n; i++) { const t = i / SR; out[i] += sinT(TAU * k * f * t) * Math.exp(-t * dk) * amp; }
    }
    for (let i = 0; i < 144; i++) out[i] *= i / 144;
    return out;
  });
  const bell = (m, decay) => memo(`bell${m}/${decay}`, () => {
    const n = Math.round(decay * 2.4 * SR); const out = new Float32Array(n); const f = hz(m);
    const parts = [[1, 1, 1], [2, 0.45, 0.6], [2.76, 0.22, 0.35], [5.4, 0.1, 0.18]];
    for (let i = 0; i < n; i++) { const t = i / SR; let s = 0; for (const [r, a, d] of parts) s += a * sinT(TAU * f * r * t) * Math.exp(-t / (decay * d)); out[i] = s * Math.min(1, i / 96); }
    return out;
  });
  const bassNote = (m, dur) => memo(`bass${m}/${dur.toFixed(3)}`, () => {
    const n = Math.round((dur + 0.15) * SR); const out = new Float32Array(n); const f = hz(m);
    for (let i = 0; i < n; i++) {
      const t = i / SR;
      const s = sinT(TAU * f * t) + 0.28 * sinT(TAU * 2 * f * t) * Math.exp(-t / 0.12) + 0.12 * sinT(TAU * 3 * f * t) * Math.exp(-t / 0.06);
      const env = Math.min(1, t / 0.004) * (t < dur ? 0.75 + 0.25 * Math.exp(-t / 0.08) : 0.75 * Math.exp(-(t - dur) / 0.03));
      out[i] = s * env;
    }
    return out;
  });
  const kick = memo('kick', () => {
    const n = Math.round(0.42 * SR); const out = new Float32Array(n); const click = hp4(noise(n), 2500); let ph = 0;
    for (let i = 0; i < n; i++) { const t = i / SR; ph += (TAU * (44 + 82 * Math.exp(-t / 0.032))) / SR; out[i] = Math.tanh(1.6 * (Math.sin(ph) * Math.exp(-t / 0.26) + click[i] * Math.exp(-t / 0.0025) * 0.25)); }
    return out;
  });
  const clap = memo('clap', () => {
    const n = Math.round(0.32 * SR); const x = band(noise(n), 900, 3200);
    for (let i = 0; i < n; i++) {
      const t = i / SR; let e = 0;
      for (const d of [0, 0.011, 0.022]) if (t >= d) e += Math.exp(-(t - d) / 0.009) * (d < 0.02 ? 0.7 : 1);
      if (t >= 0.022) e += Math.exp(-(t - 0.022) / 0.11) * 0.55;
      x[i] *= e * 0.9;
    }
    return x;
  });
  const hat = (open) => memo(`hat${open}`, () => {
    const n = Math.round((open ? 0.32 : 0.07) * SR); const x = hp4(noise(n), 7200);
    for (let i = 0; i < n; i++) x[i] *= Math.exp(-i / SR / (open ? 0.11 : 0.022));
    return x;
  });
  const crash = (dur) => { const n = Math.round(dur * SR); const l = hp4(noise(n), 4500), r = hp4(noise(n), 4500); for (let i = 0; i < n; i++) { const e = Math.exp(-i / SR / 0.85) * 0.5; l[i] *= e; r[i] *= e; } return [l, r]; };
  const boom = memo('boom', () => { const n = Math.round(1.6 * SR); const out = new Float32Array(n); let ph = 0; for (let i = 0; i < n; i++) { const t = i / SR; ph += (TAU * (38 + 30 * Math.exp(-t / 0.08))) / SR; out[i] = Math.sin(ph) * Math.exp(-t / 0.55); } return out; });
  const riser = (dur) => {
    const n = Math.round(dur * SR); const x = noise(n); const lo = biquad(Float32Array.from(x), 'lowpass', 900), hi = hp4(Float32Array.from(x), 2800);
    const out = new Float32Array(n); let ph = 0;
    for (let i = 0; i < n; i++) { const k = i / n; ph += (TAU * (220 + 880 * k * k)) / SR; out[i] = ((1 - k) * lo[i] + k * hi[i] + 0.12 * Math.sin(ph)) * k ** 2.2; }
    return out;
  };
  return { padNote, pluck, bell, bassNote, kick, clap, hat, crash, boom, riser };
}

// ---------------------------------------------------------------- arrangement
const CHORDS = [ // [bass, pad voicing, arp tones]
  [45, [60, 64, 67, 71], [69, 72, 76, 79, 83, 84]], // Am9
  [41, [57, 60, 64, 67], [65, 69, 72, 76, 79, 81]], // Fmaj9
  [48, [60, 64, 67, 74], [67, 72, 74, 76, 79, 84]], // Cadd9
  [43, [59, 62, 64, 69], [67, 71, 74, 76, 79, 83]], // G6/9
];

/**
 * Render the score to a WAV file.
 * @param {{seconds:number, downbeat?:number, peak?:number, outro?:number, seed?:number}} plan
 *   seconds: total length · downbeat: when the groove starts (after the title card) ·
 *   peak: when the last act starts (densest section) · outro: when the end card shows.
 */
export function renderScore(plan, outPath) {
  const total = Number(plan.seconds);
  const t0 = Number(plan.downbeat ?? 3.5);
  const bar = 2.0, beat = bar / 4, six = bar / 16;
  const barAt = (b) => t0 + b * bar;
  const R = Math.max(8, Math.round((Number(plan.peak ?? total * 0.65) - t0) / bar));
  const O = Math.max(R + 2, Math.round((Number(plan.outro ?? total - 7) - t0) / bar));
  const rng = rngFrom(plan.seed ?? 87);
  const I = makeInstruments(rng);
  const n = Math.round((total + 0.05) * SR);
  const drums = new Bus(n), bass = new Bus(n), pads = new Bus(n), arps = new Bus(n), fx = new Bus(n), bells = new Bus(n);
  const kicks = [];
  const chord = (b) => CHORDS[Math.floor(b / 2) % 4];

  // intro: an Am9 swell under the title card, a riser into the downbeat
  CHORDS[0][1].forEach((m) => pads.place(0, I.padNote(m, t0 + 0.4, 0.3), 0.3, ((m % 5) - 2) / 4));
  fx.place(t0 - 2.2, I.riser(2.2), 0.16);
  fx.place(t0, I.boom, 0.55); fx.placeStereo(t0, ...I.crash(3), 0.22);

  for (let b = 0; b < O; b++) {
    const s = barAt(b); const [root, voicing, tones] = chord(b);
    const peak = b >= R, fill = b === R - 1;
    if (b % 2 === 0) {
      const bright = peak ? 1 : Math.min(1, Math.round((0.3 + 0.03 * b) * 10) / 10);
      voicing.forEach((m, i) => pads.place(s, I.padNote(m, 2 * bar - 0.1, bright), peak ? 0.34 : 0.3, -0.5 + i / 3));
    }
    for (let q = 0; q < 4; q++) {
      if (fill && q > 0) continue;
      if (b % 16 === 15 && q >= 2 && !peak) continue;
      drums.place(s + q * beat, I.kick, 0.95); kicks.push(s + q * beat);
    }
    for (let e = 0; e < 8; e++) {
      if (fill && e > 1) break;
      const m = root + ((peak && (e === 3 || e === 7)) || e === 7 ? 12 : 0);
      bass.place(s + (e * bar) / 8, I.bassNote(m, (bar / 8) * 0.7), 0.36);
    }
    if (b >= 4) {
      for (let x = 0; x < 16; x++) {
        if (peak || x % 4 === 2) drums.place(s + x * six + (rng.u() - 0.5) * 0.006, I.hat(false), (x % 4 === 2 ? 0.1 : 0.055) * (0.85 + rng.u() * 0.25), 0.25);
      }
      if (b % 4 === 3) drums.place(s + 14 * six, I.hat(true), 0.07, -0.2);
      const pat = [0, 2, 4, 1, 3, 5, 2, 4];
      for (let x = 0; x < 16; x++) {
        if (fill && x >= 8) break;
        const m = tones[pat[x % 8]] + (peak && x % 2 ? 12 : 0) - 12;
        arps.place(s + x * six, I.pluck(m, peak ? 1 : 0.6), 0.16 * (x % 4 === 0 ? 1 : 0.72), x % 2 ? 0.35 : -0.35);
      }
    }
    if (b >= 8 && !fill) for (const q of [1, 3]) drums.place(s + q * beat, I.clap, 0.32);
    if (fill) { for (let x = 4; x < 16; x++) drums.place(s + x * six, I.clap, 0.1 + 0.22 * (x / 16) ** 2); fx.place(s, I.riser(bar), 0.18); }
    if (peak && b % 2 === 0) [voicing[3] + 12, voicing[2] + 12, voicing[3] + 14].forEach((m, j) => bells.place(s + j * beat * 1.5, I.bell(m, 1.4), 0.1, 0.4 - 0.4 * j));
  }
  fx.placeStereo(barAt(R), ...I.crash(3), 0.2); fx.place(barAt(R), I.boom, 0.35);

  // outro: the drums stop; Am9 rings out under the end card with a slow bell arpeggio
  const so = barAt(O);
  fx.placeStereo(so, ...I.crash(3.5), 0.24); fx.place(so, I.boom, 0.45);
  [...CHORDS[0][1], 76].forEach((m, i) => pads.place(so, I.padNote(m, Math.max(0.5, total - so), 0.6), 0.3, -0.6 + i * 0.3));
  [69, 72, 76, 79, 83, 88].forEach((m, j) => bells.place(so + 0.35 + j * 0.42, I.bell(m, 2.6), 0.13, -0.5 + j * 0.2));
  bass.place(so, I.bassNote(33, Math.max(0.3, total - so - 0.2)), 0.45);

  // sidechain: pads, bass and arp duck under each kick
  const duck = new Float32Array(n).fill(1);
  for (const k of kicks) { const i = Math.round(k * SR), j = Math.min(n, i + Math.round(0.45 * SR)); for (let x = i; x < j; x++) duck[x] = Math.min(duck[x], 1 - 0.55 * Math.exp(-(x - i) / SR / 0.11)); }
  for (const bus of [pads, bass, arps]) for (let x = 0; x < n; x++) { bus.L[x] *= duck[x]; bus.R[x] *= duck[x]; }
  // ping-pong delay on the arp (dotted eighth), then one shared reverb send
  const d = Math.round(0.375 * SR);
  const srcL = Float32Array.from(arps.L), srcR = Float32Array.from(arps.R);
  for (let tap = 1; tap <= 3; tap++) { const g = 0.34 ** tap; const [to, from] = tap % 2 ? [arps.R, srcL] : [arps.L, srcR]; for (let x = d * tap; x < n; x++) to[x] += g * from[x - d * tap]; }
  const sendL = new Float32Array(n), sendR = new Float32Array(n);
  for (const [bus, amt] of [[pads, 0.45], [arps, 0.3], [bells, 0.55], [drums, 0.1]]) for (let x = 0; x < n; x++) { sendL[x] += bus.L[x] * amt; sendR[x] += bus.R[x] * amt; }
  const rvL = Float32Array.from(sendL), rvR = Float32Array.from(sendR); reverb(rvL, rvR, { wet: 1 });
  const L = new Float32Array(n), Rr = new Float32Array(n);
  for (let x = 0; x < n; x++) {
    L[x] = drums.L[x] + bass.L[x] + pads.L[x] + arps.L[x] + fx.L[x] + bells.L[x] + (rvL[x] - sendL[x]);
    Rr[x] = drums.R[x] + bass.R[x] + pads.R[x] + arps.R[x] + fx.R[x] + bells.R[x] + (rvR[x] - sendR[x]);
  }
  for (const ch of [L, Rr]) {
    biquad(ch, 'highpass', 32);
    const low = biquad(Float32Array.from(ch), 'lowpass', 120);
    for (let x = 0; x < n; x++) ch[x] -= 0.25 * low[x];
  }
  // sections breathe: a quiet open, a build, full for the last act; fades at both ends
  const pts = [[0, 0.5], [t0 - 0.3, 0.62], [t0, 0.74], [barAt(4), 0.8], [barAt(R) - 0.5, 0.88], [barAt(R), 1], [so - 0.3, 1], [so, 0.9], [total, 0.9]];
  const env = (t) => { for (let i = 1; i < pts.length; i++) if (t <= pts[i][0]) { const [a, va] = pts[i - 1], [b2, vb] = pts[i]; return b2 > a ? va + ((vb - va) * (t - a)) / (b2 - a) : vb; } return pts.at(-1)[1]; };
  let peakAbs = 0;
  for (let x = 0; x < n; x++) {
    const t = x / SR; const g = env(t) * Math.min(1, t / 0.6) * Math.min(1, Math.max(0, (total - t) / 2.2));
    L[x] *= g; Rr[x] *= g; peakAbs = Math.max(peakAbs, Math.abs(L[x]), Math.abs(Rr[x]));
  }
  let peak2 = 0;
  for (let x = 0; x < n; x++) { L[x] = Math.tanh((1.15 * L[x]) / peakAbs); Rr[x] = Math.tanh((1.15 * Rr[x]) / peakAbs); peak2 = Math.max(peak2, Math.abs(L[x]), Math.abs(Rr[x])); }
  const norm = 10 ** (-1 / 20) / peak2;
  writeWavFloat(outPath, L, Rr, norm);
  return { seconds: total, downbeat: t0, peak_at: barAt(R), outro_at: so, bars: O };
}

function writeWavFloat(file, L, R, gain = 1) {
  const n = L.length; const data = Buffer.alloc(n * 8); const hdr = Buffer.alloc(44);
  for (let i = 0; i < n; i++) { data.writeFloatLE(L[i] * gain, i * 8); data.writeFloatLE(R[i] * gain, i * 8 + 4); }
  hdr.write('RIFF', 0); hdr.writeUInt32LE(36 + data.length, 4); hdr.write('WAVE', 8); hdr.write('fmt ', 12);
  hdr.writeUInt32LE(16, 16); hdr.writeUInt16LE(3, 20); hdr.writeUInt16LE(2, 22); hdr.writeUInt32LE(SR, 24);
  hdr.writeUInt32LE(SR * 8, 28); hdr.writeUInt16LE(8, 32); hdr.writeUInt16LE(32, 34); hdr.write('data', 36); hdr.writeUInt32LE(data.length, 40);
  fs.writeFileSync(file, Buffer.concat([hdr, data]));
}

/** The plan a demo timeline implies: `marks` from verify/demo (title-off, peak, end-card-on). */
export function planFromTimeline(tl) {
  const mark = (k) => (tl.marks || []).find((m) => m.key === k)?.at;
  return { seconds: tl.stats.seconds, downbeat: (mark('title-off') ?? 3.25) + 0.25, peak: mark('peak'), outro: mark('end-card-on') };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const [tlPath, out] = process.argv.slice(2);
  if (!tlPath || !out) { console.error('usage: node music.mjs <timeline.json> <out.wav>'); process.exit(2); }
  const t = Date.now();
  console.log(JSON.stringify({ ...renderScore(planFromTimeline(JSON.parse(fs.readFileSync(tlPath, 'utf8'))), out), ms: Date.now() - t }));
}
