// 用代码合成卡点音效：读 audio/sfx_events.json（render.mjs probe 从画面采到的事件）与 timeline.js，
// 每类事件一种合成音色；转场加 whoosh。随机数带固定种子，输出 audio/sfx.wav（48 kHz 立体声）。
import { readFileSync, writeFileSync } from 'node:fs';

const TL = JSON.parse(readFileSync('timeline.js', 'utf8').replace(/^[\s\S]*?const TIMELINE = /, '').replace(/;\s*$/, ''));
const EV = JSON.parse(readFileSync('audio/sfx_events.json', 'utf8'));
const SR = 48000, DUR = TL.total, N = Math.ceil(DUR * SR), TAU = Math.PI * 2;
const L = new Float32Array(N), R = new Float32Array(N);
function mulberry32(a) { return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const rnd = mulberry32(11);
// 把单声道发声函数 fn(t秒)→样本 写到时间 at，长度 len，pan -1..1
let G = 1; // 当前事件的整体增益（循环动画里重复出现的同类事件会被调低）
function put(at, len, fn, gain = 1, pan = 0) {
  gain *= G; const i0 = Math.round(at * SR), n = Math.round(len * SR), gl = gain * Math.min(1, 1 - pan), gr = gain * Math.min(1, 1 + pan);
  for (let k = 0; k < n; k++) { const i = i0 + k; if (i < 0 || i >= N) continue; const v = fn(k / SR, k); L[i] += v * gl; R[i] += v * gr; }
}
const env = (t, a, d) => (t < a ? t / a : Math.exp(-(t - a) / d));
// 简单一阶滤波噪声源
function noiseLP(cut) { let y = 0; const a = 1 - Math.exp(-TAU * cut / SR); return () => (y += (rnd() * 2 - 1 - y) * a); }
function bandNoise(fc) { const lp = noiseLP(fc * 1.6), lp2 = noiseLP(fc * 0.6); return () => lp() - lp2(); }

const VOICES = {
  // 挥砍：带通噪声扫频
  swing(at) { let y1 = 0, y2 = 0; put(at - 0.06, 0.2, t => { const fc = 600 + 3500 * (t / 0.2); const a = 1 - Math.exp(-TAU * fc / SR); const x = rnd() * 2 - 1; y1 += (x - y1) * a; y2 += (y1 - y2) * a; return (y1 - y2) * 3 * Math.sin(Math.PI * t / 0.2); }, 0.55, 0.15); },
  // 命中：低频冲击 + 短促噪声
  hit(at) { const nz = noiseLP(3000); let ph = 0; put(at, 0.28, t => { ph += TAU * (40 + 110 * Math.exp(-t / 0.04)) / SR; return Math.sin(ph) * env(t, 0.002, 0.08) * 0.9 + nz() * env(t, 0.001, 0.02) * 0.8; }, 0.7); },
  // 伤害数字：明亮短钟音
  dmg(at) { put(at, 0.35, t => Math.sin(TAU * 1568 * t + 1.2 * Math.sin(TAU * 3136 * t) * env(t, 0.001, 0.05)) * env(t, 0.002, 0.09), 0.22, 0.25); },
  // 落空：下滑音
  miss(at) { let ph = 0; put(at, 0.32, t => { ph += TAU * (700 - 1300 * t) / SR; return (Math.sin(ph) + 0.3 * Math.sin(2 * ph)) * env(t, 0.005, 0.12); }, 0.25, -0.1); },
  // 怪物前摇：低沉上扬嗡鸣
  wind(at) { let ph = 0; const nz = noiseLP(400); put(at, 0.5, t => { ph += TAU * (70 + 90 * t / 0.5) / SR; const s = Math.sin(ph) + 0.5 * Math.sin(2 * ph) + 0.25 * Math.sin(3 * ph); return (s * 0.6 + nz() * 0.6) * Math.sin(Math.PI * t / 0.5); }, 0.35, -0.2); },
  // 按键：机械键盘咔嗒
  key(at) { const nz = noiseLP(6000); put(at, 0.09, t => nz() * env(t, 0.0005, 0.006) + Math.sin(TAU * 180 * t) * env(t, 0.001, 0.02) * 0.8 + Math.sin(TAU * 2400 * t) * env(t, 0.0005, 0.008) * 0.4, 0.5, 0.05); },
  // 播放头越过帧标记：清脆滴答
  mark(at) { put(at, 0.08, t => Math.sin(TAU * 2093 * t) * env(t, 0.001, 0.018), 0.22, 0.3); },
  // 代码出现：一串快速轻敲
  code(at) { for (let k = 0; k < 7; k++) { const nz = noiseLP(5000); put(at + k * 0.07 + rnd() * 0.02, 0.03, t => nz() * env(t, 0.0005, 0.005), 0.1, 0.35); } },
  // 代码高亮切换：柔和提示音
  hl(at) { put(at, 0.18, t => (Math.sin(TAU * 988 * t) + 0.4 * Math.sin(TAU * 1976 * t)) * env(t, 0.004, 0.05), 0.08, 0.3); },
  // 数据包：双音数字声
  blip(at) { put(at, 0.09, t => Math.sin(TAU * (t < 0.04 ? 1320 : 1760) * t) * env(t, 0.002, 0.03), 0.16, -0.25); },
  // 要点出现 / 一般弹字：轻柔落音
  soft(at) { let ph = 0; put(at, 0.2, t => { ph += TAU * (900 - 400 * t) / SR; return Math.sin(ph) * env(t, 0.003, 0.05); }, 0.12); },
  pop(at) { VOICES.soft(at); },
  // 转场：滤波噪声 whoosh
  whoosh(at, g = 1) { const len = 0.7; let y1 = 0, y2 = 0; put(at - len * 0.6, len, t => { const u = t / len, fc = 300 + 2500 * Math.sin(Math.PI * u); const a = 1 - Math.exp(-TAU * fc / SR); const x = rnd() * 2 - 1; y1 += (x - y1) * a; y2 += (y1 - y2) * a; return (y1 - y2) * 2.5 * Math.pow(Math.sin(Math.PI * u), 2); }, 0.3 * g); },
};
// 同类事件的最小间隔（秒），防止循环动画过密
const GAP = { swing: 0.18, hit: 0.15, dmg: 0.15, miss: 0.2, wind: 0.3, key: 0.08, mark: 0.08, code: 1, hl: 0.25, blip: 0.12, soft: 0.15, pop: 0.15 };
const last = {}; let used = 0;
for (const [t, k] of EV.sort((a, b) => a[0] - b[0])) {
  if (!VOICES[k] || t < 0.3 || t > DUR - 1) continue;
  if (last[k] !== undefined && t - last[k] < (GAP[k] ?? 0.1)) continue;
  G = last[k] !== undefined && t - last[k] < 1.5 ? 0.55 : 1;
  last[k] = t; VOICES[k](t); used++;
  G = 1;
}
// 转场：两段之间的切点
const CL = TL.clips;
for (let i = 1; i < CL.length; i++) VOICES.whoosh((CL[i - 1].start + CL[i - 1].dur + CL[i].start) / 2, 0.8);

// 柔和限幅后写 16 位 WAV
let peak = 0; for (let n = 0; n < N; n++) peak = Math.max(peak, Math.abs(L[n]), Math.abs(R[n]));
const g = peak > 0.95 ? 0.95 / peak : 1, out = Buffer.alloc(44 + N * 4);
out.write('RIFF', 0); out.writeUInt32LE(36 + N * 4, 4); out.write('WAVEfmt ', 8); out.writeUInt32LE(16, 16);
out.writeUInt16LE(1, 20); out.writeUInt16LE(2, 22); out.writeUInt32LE(SR, 24); out.writeUInt32LE(SR * 4, 28);
out.writeUInt16LE(4, 32); out.writeUInt16LE(16, 34); out.write('data', 36); out.writeUInt32LE(N * 4, 40);
for (let n = 0; n < N; n++) {
  out.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(Math.tanh(L[n] * g * 1.2) * 32767))), 44 + n * 4);
  out.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(Math.tanh(R[n] * g * 1.2) * 32767))), 46 + n * 4);
}
writeFileSync('audio/sfx.wav', out);
console.log(`音效 ${DUR}s：采用 ${used}/${EV.length} 个画面事件 + ${CL.length - 1} 个转场`);
