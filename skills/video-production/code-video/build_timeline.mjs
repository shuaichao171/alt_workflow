// 生成 timeline.js：每段文案一个片段，字幕按标点切成短句。
// 默认（无配音）以阅读速度为时钟：每个短句停留 max(MIN, 字数/CPS + PAD) 秒。
// VOICE=1 时改用配音为时钟（需 audio/<id>.wav）：旁白统一加速，字幕吸附到句内停顿，并拼出 audio/voice.wav。
import { spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';

const VOICE = process.env.VOICE === '1';
// CPS：字幕阅读速度（字/秒，5～7 较舒适；画面信息越密越慢）；PAD 每句额外停留；MIN 单句最短
const CPS = Number(process.env.CPS || 6), PAD = Number(process.env.PAD || 0.35), MIN = Number(process.env.MIN || 1.5);
// TEMPO：旁白整体加速倍数（仅配音模式）；LEAD 片头留白；GAP 段间隔；TAIL 片尾留白
const TEMPO = Number(process.env.TEMPO || 1.15), LEAD = 1.2, GAP = Number(process.env.GAP || 0.6), TAIL = 3.2;
const script = JSON.parse(readFileSync('script.json', 'utf8'));
const ff = args => spawnSync('ffmpeg', ['-hide_banner', ...args], { encoding: 'utf8' });

// 字幕短句：按标点切分，合并过短的碎片与引号内的半句
function splitPhrases(text) {
  const raw = text.split(/(?<=[，。；：！？」])/).filter(s => s.trim());
  const merged = [];
  for (const s of raw) {
    const prev = merged.at(-1);
    if (prev !== undefined && (/^[」，。]/.test(s) || (prev.includes('「') && !prev.includes('」')) || prev.replace(/[，。；：「」]/g, '').length <= 2)) merged[merged.length - 1] = prev + s;
    else merged.push(s);
  }
  return merged.map(s => s.replace(/[，。；：]+$/, ''));
}

let t = LEAD; const clips = [];
if (VOICE) mkdirSync('audio/fast', { recursive: true });
for (const ln of script) {
  const phrases = splitPhrases(ln.text);
  let bounds, dur;
  if (!VOICE) {
    const lens = phrases.map(p => Math.max(MIN, p.replace(/[「」]/g, '').length / CPS + PAD));
    bounds = [0]; for (const d of lens) bounds.push(bounds.at(-1) + d);
    dur = bounds.at(-1);
  } else {
    const out = `audio/fast/${ln.id}.wav`;
    ff(['-y', '-v', 'error', '-i', `audio/${ln.id}.wav`, '-af', `atempo=${TEMPO}`, '-ar', '48000', '-ac', '1', out]);
    const probe = spawnSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', out], { encoding: 'utf8' });
    dur = Number(probe.stdout.trim());
    const sd = ff(['-i', out, '-af', 'silencedetect=noise=-40dB:d=0.18', '-f', 'null', '-']).stderr;
    const starts = [...sd.matchAll(/silence_start: ([\d.]+)/g)].map(m => +m[1]);
    const ends = [...sd.matchAll(/silence_end: ([\d.]+)/g)].map(m => +m[1]);
    const pauses = starts.map((s, i) => (s + (ends[i] ?? s)) / 2).filter(p => p > 0.3 && p < dur - 0.3);
    const total = phrases.reduce((a, p) => a + p.length, 0);
    let acc = 0; bounds = [0];
    for (let i = 0; i < phrases.length - 1; i++) {
      acc += phrases[i].length;
      const est = dur * acc / total;
      let best = est, bd = 0.9;
      for (const p of pauses) if (Math.abs(p - est) < bd && p > bounds.at(-1) + 0.4) { bd = Math.abs(p - est); best = p; }
      bounds.push(best);
    }
    bounds.push(dur);
  }
  clips.push({ id: ln.id, start: +t.toFixed(3), dur: +dur.toFixed(3),
    subs: phrases.map((s, i) => ({ text: s, a: +(t + bounds[i]).toFixed(3), b: +(t + bounds[i + 1]).toFixed(3) })) });
  t += dur + GAP;
}
const total = +(t - GAP + TAIL).toFixed(2);
writeFileSync('timeline.js', `// 由 build_timeline.mjs 生成\nconst TIMELINE = ${JSON.stringify({ total, clips }, null, 1)};\n`);

if (VOICE) { // 拼接旁白音轨
  const inputs = clips.flatMap(c => ['-i', `audio/fast/${c.id}.wav`]);
  const delays = clips.map((c, i) => `[${i}]adelay=${Math.round(c.start * 1000)}:all=1[a${i}]`).join(';');
  const mix = clips.map((_, i) => `[a${i}]`).join('') + `amix=inputs=${clips.length}:normalize=0,apad=whole_dur=${total}[v]`;
  const r = ff(['-y', '-v', 'error', ...inputs, '-filter_complex', `${delays};${mix}`, '-map', '[v]', '-ar', '48000', '-ac', '1', 'audio/voice.wav']);
  if (r.status) console.error(r.stderr);
}
console.log(`总时长 ${total}s（${VOICE ? '配音' : '字幕'}模式）`);
for (const c of clips) console.log(c.id, c.start, c.dur, c.subs.map(s => `${s.a}-${s.b} ${s.text}`).join(' | '));
