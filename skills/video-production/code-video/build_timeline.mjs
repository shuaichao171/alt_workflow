// 以配音为时钟：旁白统一加速，测时长和句内停顿，把字幕短句卡到停顿上，输出 timeline.js 与拼好的旁白音轨。
import { spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';

// TEMPO：旁白整体加速倍数（1.15～1.25 听感仍自然）；LEAD 片头留白；GAP 句间隔；TAIL 片尾留白
const TEMPO = Number(process.env.TEMPO || 1.15), LEAD = 1.2, GAP = 0.5, TAIL = 3.2;
const script = JSON.parse(readFileSync('script.json', 'utf8'));
mkdirSync('audio/fast', { recursive: true });
const ff = args => spawnSync('ffmpeg', ['-hide_banner', ...args], { encoding: 'utf8' });

let t = LEAD; const clips = [];
for (const ln of script) {
  const out = `audio/fast/${ln.id}.wav`;
  ff(['-y', '-v', 'error', '-i', `audio/${ln.id}.wav`, '-af', `atempo=${TEMPO}`, '-ar', '48000', '-ac', '1', out]);
  const probe = spawnSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', out], { encoding: 'utf8' });
  const dur = Number(probe.stdout.trim());
  const sd = ff(['-i', out, '-af', 'silencedetect=noise=-40dB:d=0.18', '-f', 'null', '-']).stderr;
  const starts = [...sd.matchAll(/silence_start: ([\d.]+)/g)].map(m => +m[1]);
  const ends = [...sd.matchAll(/silence_end: ([\d.]+)/g)].map(m => +m[1]);
  const pauses = starts.map((s, i) => (s + (ends[i] ?? s)) / 2).filter(p => p > 0.3 && p < dur - 0.3);
  // 字幕短句：按标点切分，再按字数估算位置并吸附到最近的停顿
  const raw = ln.text.split(/(?<=[，。；：！？」])/).filter(s => s.trim());
  const merged = [];
  for (const s of raw) {
    const prev = merged.at(-1);
    if (prev !== undefined && (/^[」，。]/.test(s) || (prev.includes('「') && !prev.includes('」')) || prev.replace(/[，。；：「」]/g, '').length <= 2)) merged[merged.length - 1] = prev + s;
    else merged.push(s);
  }
  const phrases = merged.map(s => s.replace(/[，。；：]+$/, ''));
  const total = phrases.reduce((a, p) => a + p.length, 0);
  let acc = 0; const bounds = [0];
  for (let i = 0; i < phrases.length - 1; i++) {
    acc += phrases[i].length;
    const est = dur * acc / total;
    let best = est, bd = 0.9;
    for (const p of pauses) if (Math.abs(p - est) < bd && p > bounds.at(-1) + 0.4) { bd = Math.abs(p - est); best = p; }
    bounds.push(best);
  }
  bounds.push(dur);
  clips.push({ id: ln.id, start: +t.toFixed(3), dur: +dur.toFixed(3),
    subs: phrases.map((s, i) => ({ text: s, a: +(t + bounds[i]).toFixed(3), b: +(t + bounds[i + 1]).toFixed(3) })) });
  t += dur + GAP;
}
const total = +(t - GAP + TAIL).toFixed(2);
writeFileSync('timeline.js', `// 由 build_timeline.mjs 生成\nconst TIMELINE = ${JSON.stringify({ total, clips }, null, 1)};\n`);

// 拼接旁白音轨
const inputs = clips.flatMap(c => ['-i', `audio/fast/${c.id}.wav`]);
const delays = clips.map((c, i) => `[${i}]adelay=${Math.round(c.start * 1000)}:all=1[a${i}]`).join(';');
const mix = clips.map((_, i) => `[a${i}]`).join('') + `amix=inputs=${clips.length}:normalize=0,apad=whole_dur=${total}[v]`;
const r = ff(['-y', '-v', 'error', ...inputs, '-filter_complex', `${delays};${mix}`, '-map', '[v]', '-ar', '48000', '-ac', '1', 'audio/voice.wav']);
if (r.status) console.error(r.stderr);
console.log(`总时长 ${total}s`);
for (const c of clips) console.log(c.id, c.start, c.dur, c.subs.map(s => `${s.a}-${s.b} ${s.text}`).join(' | '));
