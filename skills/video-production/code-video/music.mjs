// 用代码合成科技感配乐（A 小调）：和弦铺底 + 低音 + FM 钟音琶音 + 轻鼓 + 重拍前的上升音效与冲击音。
// 节拍与画面共用 beats.js；随机数带固定种子。输出 audio/music.wav（48 kHz 立体声）。
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
const { beatTimes } = createRequire(import.meta.url)('./beats.js');

const TL = JSON.parse(readFileSync('timeline.js', 'utf8').replace(/^[\s\S]*?const TIMELINE = /, '').replace(/;\s*$/, ''));
const B = beatTimes(TL);
const SR = 48000, DUR = TL.total, N = Math.ceil(DUR * SR);
const L = new Float32Array(N), R = new Float32Array(N), wetL = new Float32Array(N), wetR = new Float32Array(N);
function mulberry32(a) { return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const rnd = mulberry32(7);
const hz = m => 440 * Math.pow(2, (m - 69) / 12);
const add = (buf, i, v) => { if (i >= 0 && i < N) buf[i] += v; };
const TAU = Math.PI * 2;

// 每个节拍一个和弦（MIDI），能量 e 控制亮度与密度
const CHORDS = [[45, 57, 60, 64, 71], [41, 57, 60, 64, 69], [48, 55, 60, 64, 71], [43, 55, 59, 62, 69], [40, 55, 59, 62, 67], [41, 57, 60, 64, 72]];
const chordOf = i => i === B.length - 1 ? [45, 57, 60, 64, 71] : CHORDS[i % CHORDS.length];
const beatIdx = t => { let i = 0; while (i < B.length - 1 && t >= B[i + 1].t0) i++; return i; };

// 1. 铺底：每个音几支微失谐的正弦叠加少量泛音，和弦之间 1.2 s 交叉淡化
let lpL = 0, lpR = 0;
for (let n = 0; n < N; n++) {
  const t = n / SR, i = beatIdx(t), env = Math.min(1, t / 3) * Math.min(1, (DUR - t) / 3.5);
  const x = Math.min(1, (t - B[i].t0) / 1.2), e = B[i].e;
  let l = 0, r = 0;
  for (const [ci, w] of [[i, x], [Math.max(0, i - 1), 1 - x]]) {
    if (w <= 0) continue;
    chordOf(ci).forEach((m, k) => {
      const f = hz(m + (k === 0 ? 0 : 12 * (k > 3 ? 0 : 0))), amp = (k === 0 ? 0.5 : 0.16) * w;
      const ph = TAU * f * t, d = TAU * f * 0.004 * t;
      const s = Math.sin(ph) + 0.25 * Math.sin(2 * ph) * e + 0.1 * Math.sin(3 * ph) * e;
      l += (s * 0.6 + Math.sin(ph + d) * 0.4) * amp; r += (s * 0.6 + Math.sin(ph - d) * 0.4) * amp;
    });
  }
  const sw = 0.8 + 0.2 * Math.sin(t * 0.5);
  l *= 0.09 * env * sw; r *= 0.09 * env * sw;
  lpL += (l - lpL) * 0.12; lpR += (r - lpR) * 0.12;
  L[n] += lpL; R[n] += lpR; wetL[n] += lpL * 0.3; wetR[n] += lpR * 0.3;
}

// 2. FM 钟音
function bell(t0, midi, amp, pan = 0.5, dec = 2.2) {
  const f = hz(midi), s0 = Math.floor(t0 * SR), len = Math.floor(SR * dec * 1.6);
  for (let n = 0; n < len; n++) {
    const t = n / SR, mi = 2.2 * Math.exp(-t * 6);
    const s = Math.sin(TAU * f * t + mi * Math.sin(TAU * f * 3.5 * t)) * Math.exp(-t * 3 / dec) * Math.min(1, n / 60) * amp;
    add(L, s0 + n, s * (1 - pan) * 1.4); add(R, s0 + n, s * pan * 1.4); add(wetL, s0 + n, s * 0.6); add(wetR, s0 + n, s * 0.6);
  }
}
const STEP = 60 / 100 / 2; // 每分钟 100 拍的八分音符
B.forEach((b, i) => { // 每个节拍：三个音的短动机
  const ch = chordOf(i);
  [3, 4, 2].forEach((k, j) => bell(b.t0 + 0.9 + j * 0.28, ch[k] + 12, 0.07 + 0.04 * b.e, 0.3 + j * 0.2));
});
for (let t = B[0].t0 + 0.9, s = 0; t < B.at(-1).t0 + 1.5; t += STEP, s++) { // 能量 ≥ 0.6 的段落铺琶音，≥ 0.8 时加密
  const i = beatIdx(t), e = B[i].e, ch = chordOf(i);
  if (e < 0.6 || (e < 0.8 && s % 2)) continue;
  const pat = [1, 2, 3, 4, 3, 2, 4, 1], m = ch[pat[s % 8]] + (s % 16 >= 8 ? 12 : 0);
  bell(t, m, 0.035 + 0.035 * e, 0.25 + 0.5 * ((s * 0.37) % 1), 1.2);
}

// 3. 轻鼓（能量 ≥ 0.8 的段落每拍一下）与冲击音
function kick(t0, amp) {
  const s0 = Math.floor(t0 * SR), len = Math.floor(SR * 0.5); let ph = 0;
  for (let n = 0; n < len; n++) { const t = n / SR; ph += TAU * (45 + 90 * Math.exp(-t * 30)) / SR; const s = Math.sin(ph) * Math.exp(-t * 9) * amp; add(L, s0 + n, s); add(R, s0 + n, s); }
}
for (let t = B[0].t0 + 0.9; t < B.at(-1).t0; t += STEP * 2) { const e = B[beatIdx(t)].e; if (e >= 0.8) kick(t, 0.16 * e); }
function impact(t0, amp) {
  const s0 = Math.floor(t0 * SR), len = Math.floor(SR * 3), r = mulberry32(Math.floor(t0 * 100)); let ph = 0, nl = 0;
  for (let n = 0; n < len; n++) {
    const t = n / SR; ph += TAU * (32 + 80 * Math.exp(-t * 7)) / SR; nl += ((r() * 2 - 1) - nl) * 0.08;
    const s = (Math.sin(ph) * Math.exp(-t * 1.6) + nl * 0.5 * Math.exp(-t * 5)) * amp;
    add(L, s0 + n, s); add(R, s0 + n, s); add(wetL, s0 + n, s * 0.5); add(wetR, s0 + n, s * 0.5);
  }
}
function riser(t1, len, amp) {
  const s0 = Math.floor((t1 - len) * SR), m = Math.floor(len * SR), r = mulberry32(Math.floor(t1 * 31)); let a = 0, b = 0;
  for (let n = 0; n < m; n++) {
    const k = n / m, c = 0.01 + 0.25 * k * k; a += ((r() * 2 - 1) - a) * c; b += (a - b) * c;
    const s = (a - b) * k * k * amp; add(L, s0 + n, s); add(R, s0 + n, s * 0.9); add(wetL, s0 + n, s); add(wetR, s0 + n, s);
  }
}
B.forEach(b => { if (b.big) { const hit = b.t0 + 1.2; riser(hit, 2.4, 0.5); impact(hit, 0.55); } });

// 4. 混响（Schroeder）
function reverb(x, offs) {
  const y = new Float32Array(N);
  for (const [d, g] of [[1557, 0.85], [1617, 0.84], [1491, 0.86], [1422, 0.85]].map(([d, g]) => [Math.round((d + offs) * SR / 44100), g])) {
    const buf = new Float32Array(d); let i = 0, f = 0;
    for (let n = 0; n < N; n++) { const o = buf[i]; f = o * 0.7 + f * 0.3; buf[i] = x[n] + f * g; i = (i + 1) % d; y[n] += o * 0.25; }
  }
  for (const d of [225, 556].map(d => Math.round((d + offs) * SR / 44100))) {
    const buf = new Float32Array(d); let i = 0;
    for (let n = 0; n < N; n++) { const b = buf[i], v = -y[n] * 0.5 + b; buf[i] = y[n] + b * 0.5; y[n] = v; i = (i + 1) % d; }
  }
  return y;
}
const rl = reverb(wetL, 0), rr = reverb(wetR, 23);
let peak = 0;
for (let n = 0; n < N; n++) { L[n] += rl[n] * 0.7; R[n] += rr[n] * 0.7; peak = Math.max(peak, Math.abs(L[n]), Math.abs(R[n])); }

const g = 0.89 / peak, out = Buffer.alloc(44 + N * 4);
out.write('RIFF', 0); out.writeUInt32LE(36 + N * 4, 4); out.write('WAVEfmt ', 8); out.writeUInt32LE(16, 16);
out.writeUInt16LE(1, 20); out.writeUInt16LE(2, 22); out.writeUInt32LE(SR, 24); out.writeUInt32LE(SR * 4, 28);
out.writeUInt16LE(4, 32); out.writeUInt16LE(16, 34); out.write('data', 36); out.writeUInt32LE(N * 4, 40);
for (let n = 0; n < N; n++) {
  out.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(L[n] * g * 32767))), 44 + n * 4);
  out.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(R[n] * g * 32767))), 46 + n * 4);
}
writeFileSync('audio/music.wav', out);
console.log(`配乐 ${DUR}s；节拍：`, B.map(b => `${b.title}@${b.t0.toFixed(2)}`).join(' '));
