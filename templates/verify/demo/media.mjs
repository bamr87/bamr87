// =============================================================================
// verify/demo/media.mjs — frames + score → a finished video, with ffmpeg
// =============================================================================
// kit: verify (seeded from bamr87/bamr87 templates/verify/demo/)
//
// ffmpeg (with libx264) is the one tool a demo needs beyond Node and Playwright:
// $VERIFY_FFMPEG, else `ffmpeg` on PATH. Without it a demo still writes its
// frames, concat list, timeline, captions and score, and says how to finish.
// =============================================================================
import fs from 'node:fs';
import { spawnSync } from 'node:child_process';

export function findFfmpeg() {
  for (const bin of [process.env.VERIFY_FFMPEG, 'ffmpeg'].filter(Boolean)) {
    const r = spawnSync(bin, ['-hide_banner', '-encoders'], { encoding: 'utf8' });
    if (r.status === 0) return { bin, x264: /libx264/.test(r.stdout) };
  }
  return null;
}

function run(bin, args) {
  const r = spawnSync(bin, ['-hide_banner', '-nostdin', ...args], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  if (r.status !== 0) throw new Error(`ffmpeg failed (${r.status}): ${(r.stderr || '').trim().split('\n').slice(-3).join(' | ')}`);
  return r.stderr || '';
}

/** Concat list of JPEG frames → H.264 1080p, BT.709 TV range (players read full-range JPEG colours wrong otherwise). */
export function encodeVideo(ff, list, out, { fps = 60, crf = 17, width = 1920, height = 1080 } = {}) {
  run(ff.bin, ['-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', list,
    '-vf', `scale=${width}:${height}:flags=lanczos:in_range=pc:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,fps=${fps},format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv`,
    '-c:v', 'libx264', '-preset', 'slow', '-crf', String(crf), '-profile:v', 'high', '-tune', 'animation', '-movflags', '+faststart', out]);
}

/** Two-pass EBU R128 normalisation: measure, then a linear gain to `I` LUFS with a `TP` dBTP ceiling. */
export function loudnorm(ff, input, out, { I = -16, TP = -1.5, LRA = 11 } = {}) {
  const probe = run(ff.bin, ['-i', input, '-af', `loudnorm=I=${I}:TP=${TP}:LRA=${LRA}:print_format=json`, '-f', 'null', '-']);
  const m = JSON.parse(probe.slice(probe.lastIndexOf('{'), probe.lastIndexOf('}') + 1));
  const ln = `loudnorm=I=${I}:TP=${TP}:LRA=${LRA}:measured_I=${m.input_i}:measured_TP=${m.input_tp}:measured_LRA=${m.input_lra}:measured_thresh=${m.input_thresh}:offset=${m.target_offset}:linear=true`;
  run(ff.bin, ['-loglevel', 'error', '-y', '-i', input, '-af', `${ln},aresample=48000`, '-c:a', 'pcm_s24le', out]);
  return { measured_lufs: Number(m.input_i), target_lufs: I };
}

export function mux(ff, video, audio, out, { title = '' } = {}) {
  const args = ['-loglevel', 'error', '-y', '-i', video];
  if (audio) args.push('-i', audio, '-map', '0:v:0', '-map', '1:a:0', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-shortest');
  args.push('-c:v', 'copy', '-movflags', '+faststart');
  if (title) args.push('-metadata', `title=${title}`);
  run(ff.bin, [...args, out]);
}

/** Integrated loudness and true peak of a file's audio, for the report. */
export function measure(ff, file) {
  const s = run(ff.bin, ['-i', file, '-map', '0:a:0', '-af', 'ebur128=peak=true', '-f', 'null', '-']);
  const tail = s.slice(s.lastIndexOf('Summary'));
  const num = (re) => { const m = tail.match(re); return m ? Number(m[1]) : null; };
  return { lufs: num(/I:\s+(-?[\d.]+) LUFS/), true_peak_dbfs: num(/Peak:\s+(-?[\d.]+) dBFS/) };
}

const ts = (x) => {
  const ms = Math.max(0, Math.round(x * 1000)); const p = (v, n = 2) => String(v).padStart(n, '0');
  return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)},${p(ms % 1000, 3)}`;
};

/** Caption cues ({t, text}; an empty text clears) → SubRip. Each cue lasts until the next. */
export function writeSrt(cues, total, file) {
  const out = []; let k = 0;
  cues.forEach((c, i) => {
    if (!c.text) return;
    const end = i + 1 < cues.length ? cues[i + 1].t : total;
    out.push(`${++k}\n${ts(c.t + 0.15)} --> ${ts(end)}\n${c.text}\n`);
  });
  fs.writeFileSync(file, out.join('\n'));
  return k;
}
