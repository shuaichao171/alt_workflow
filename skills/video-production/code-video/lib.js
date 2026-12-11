// 通用工具：画面只由时间 t 决定；随机数全部带固定种子，不读系统时间。
const W = 1920, H = 1080, FPS = 30;

function mulberry32(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function hash2(x, y, s) {
  let h = (x * 374761393 + y * 668265263 + s * 2147483647) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}
function vnoise(x, y, s = 0) {
  const xi = Math.floor(x), yi = Math.floor(y), xf = x - xi, yf = y - yi;
  const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
  const a = hash2(xi, yi, s), b = hash2(xi + 1, yi, s), c = hash2(xi, yi + 1, s), d = hash2(xi + 1, yi + 1, s);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}
function fbm(x, y, s = 0, oct = 5) {
  let v = 0, amp = 0.5, f = 1;
  for (let i = 0; i < oct; i++) { v += amp * vnoise(x * f, y * f, s + i * 17); f *= 2; amp *= 0.5; }
  return v;
}
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, k) => a + (b - a) * k;
const smooth = (a, b, x) => { const k = clamp((x - a) / (b - a)); return k * k * (3 - 2 * k); };
const easeOut = k => 1 - Math.pow(1 - clamp(k), 3);
const easeInOut = k => { k = clamp(k); return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2; };

function mkCanvas(w, h) { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; }

// 深色宣纸：低分辨率噪声放大 + 纤维 + 暗角，只算一次
function makePaper(seed = 7) {
  const lw = 480, lh = 270, lo = mkCanvas(lw, lh), lc = lo.getContext('2d');
  const img = lc.createImageData(lw, lh);
  for (let y = 0; y < lh; y++) for (let x = 0; x < lw; x++) {
    const n = fbm(x / 60, y / 60, seed), m = fbm(x / 9, y / 9, seed + 99, 3);
    const k = 0.75 + 0.35 * n + 0.08 * m;
    const i = (y * lw + x) * 4;
    img.data[i] = 22 * k; img.data[i + 1] = 18 * k; img.data[i + 2] = 15 * k; img.data[i + 3] = 255;
  }
  lc.putImageData(img, 0, 0);
  const c = mkCanvas(W, H), g = c.getContext('2d');
  g.imageSmoothingQuality = 'high'; g.drawImage(lo, 0, 0, W, H);
  const r = mulberry32(seed);
  g.lineCap = 'round';
  for (let i = 0; i < 1400; i++) {
    const x = r() * W, y = r() * H, a = r() * Math.PI * 2, l = 8 + r() * 40;
    g.strokeStyle = `rgba(${r() < 0.5 ? '255,240,220' : '0,0,0'},${0.03 + r() * 0.05})`;
    g.lineWidth = 0.6 + r() * 0.8;
    g.beginPath(); g.moveTo(x, y);
    g.quadraticCurveTo(x + Math.cos(a + 0.6) * l * 0.5, y + Math.sin(a + 0.6) * l * 0.5, x + Math.cos(a) * l, y + Math.sin(a) * l);
    g.stroke();
  }
  const vg = g.createRadialGradient(W / 2, H / 2, H * 0.3, W / 2, H / 2, H * 1.05);
  vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(1, 'rgba(0,0,0,0.75)');
  g.fillStyle = vg; g.fillRect(0, 0, W, H);
  return c;
}

// 胶片颗粒：预生成 6 张，按帧号取用
let GRAIN = null;
function makeGrain() {
  GRAIN = [];
  for (let k = 0; k < 6; k++) {
    const c = mkCanvas(512, 512), g = c.getContext('2d'), im = g.createImageData(512, 512), r = mulberry32(1000 + k);
    for (let i = 0; i < im.data.length; i += 4) { const v = r() * 255; im.data[i] = im.data[i + 1] = im.data[i + 2] = v; im.data[i + 3] = 255; }
    g.putImageData(im, 0, 0); GRAIN.push(c);
  }
}
function drawGrain(ctx, t, alpha = 0.07) {
  const f = Math.floor(t * FPS), c = GRAIN[f % GRAIN.length];
  ctx.save(); ctx.globalAlpha = alpha; ctx.globalCompositeOperation = 'overlay';
  const ox = (f * 137) % 512, oy = (f * 251) % 512;
  for (let y = -oy; y < H; y += 512) for (let x = -ox; x < W; x += 512) ctx.drawImage(c, x, y);
  ctx.restore();
}

// 光晕：亮部缩小、模糊后叠加回原画面
const BLOOM = { small: null };
function bloom(ctx, strength = 0.55, radius = 6) {
  if (!BLOOM.small) BLOOM.small = mkCanvas(W / 4, H / 4);
  const s = BLOOM.small, g = s.getContext('2d');
  g.clearRect(0, 0, s.width, s.height);
  g.filter = `brightness(0.9) contrast(2.2) blur(${radius}px)`;
  g.drawImage(ctx.canvas, 0, 0, s.width, s.height);
  g.filter = 'none';
  ctx.save(); ctx.globalCompositeOperation = 'lighter'; ctx.globalAlpha = strength;
  ctx.imageSmoothingQuality = 'high'; ctx.drawImage(s, 0, 0, W, H); ctx.restore();
}

// 墨晕显现：在离屏画布上画好内容，再用一组随进度长大的噪声墨团做遮罩
const _ink = { a: null, m: null };
function inkReveal(ctx, p, seed, bounds, drawFn) {
  if (p <= 0) return;
  if (!_ink.a) { _ink.a = mkCanvas(W, H); _ink.m = mkCanvas(W, H); }
  const a = _ink.a.getContext('2d'), m = _ink.m.getContext('2d');
  a.setTransform(1, 0, 0, 1, 0, 0); a.clearRect(0, 0, W, H);
  a.save(); drawFn(a); a.restore(); // 阴影等状态不能留到遮罩合成，否则 destination-in 会被阴影再合成一次
  a.shadowBlur = 0; a.shadowColor = 'rgba(0,0,0,0)'; a.globalAlpha = 1; a.filter = 'none';
  if (p < 1) {
    m.setTransform(1, 0, 0, 1, 0, 0); m.clearRect(0, 0, W, H);
    const r = mulberry32(seed), [x, y, w, h] = bounds;
    m.fillStyle = '#fff'; m.filter = 'blur(10px)';
    for (let i = 0; i < 90; i++) {
      const cx = x + r() * w, cy = y + r() * h, delay = r() * 0.55, sz = (0.35 + r() * 0.65) * Math.max(w, h) * 0.24;
      const k = easeOut((p - delay) / 0.45);
      if (k <= 0) continue;
      m.beginPath();
      for (let j = 0; j <= 24; j++) {
        const ang = j / 24 * Math.PI * 2, rr = sz * k * (0.7 + 0.5 * vnoise(Math.cos(ang) * 2 + i, Math.sin(ang) * 2, seed));
        j ? m.lineTo(cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr) : m.moveTo(cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr);
      }
      m.fill();
    }
    m.filter = 'none';
    a.globalCompositeOperation = 'destination-in'; a.drawImage(_ink.m, 0, 0); a.globalCompositeOperation = 'source-over';
  }
  ctx.drawImage(_ink.a, 0, 0);
}

// 远山：分层噪声山脊线
function mountains(ctx, t, layers) {
  for (const L of layers) {
    ctx.save();
    const g = ctx.createLinearGradient(0, L.base - L.amp, 0, H);
    g.addColorStop(0, L.top); g.addColorStop(1, L.bottom);
    ctx.fillStyle = g; ctx.beginPath(); ctx.moveTo(0, H);
    const off = t * L.speed;
    for (let x = 0; x <= W; x += 8) {
      const n = fbm((x + off) / L.scale, 0.5, L.seed, 5);
      ctx.lineTo(x, L.base - n * L.amp);
    }
    ctx.lineTo(W, H); ctx.closePath(); ctx.fill(); ctx.restore();
  }
}

// 竖排文字
function vText(ctx, str, x, y, size, gap = 1.12) {
  let yy = y;
  for (const ch of str) { ctx.fillText(ch, x, yy); yy += size * gap; }
}

async function loadFonts(list) {
  await Promise.all(list.map(f => document.fonts.load(f, '曹操官渡赤壁年〇一二三四五六七八九十')));
}
