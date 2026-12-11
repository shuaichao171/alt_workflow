// 用无头 Chrome 逐帧渲染页面：页面需提供 window.renderFrame(t)（同步或返回 Promise）。
// 用法：
//   node render.mjs stills <page.html> <outDir> t1 t2 ...        渲染若干静帧 PNG
//   node render.mjs video  <page.html> <out.mp4> <start> <end> [fps] [workers]
//       逐帧截图并通过管道交给 FFmpeg 编码（无声），多个浏览器标签并行渲染
//   node render.mjs probe  <page.html> <events.json> <总时长> [fps]
//       不截图，逐帧调用页面的 window.probeSfx 收集音效事件（供 sfx.mjs 使用）
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const CHROME = process.env.CHROME_EXE; // 本机路径见 private/paths.md 的 CHROME_EXE
if (!CHROME) { console.error('请先设置环境变量 CHROME_EXE'); process.exit(2); }
const W = 1920, H = 1080;
const [mode, pageArg, outArg, ...rest] = process.argv.slice(2);
const pageUrl = pathToFileURL(path.resolve(pageArg)).href;
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function launch() {
  const profile = mkdtempSync(path.join(tmpdir(), 'cc-render-'));
  const port = 9400 + Math.floor(Math.random() * 400);
  const proc = spawn(CHROME, [
    '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--mute-audio',
    '--allow-file-access-from-files', '--force-device-scale-factor=1', `--window-size=${W},${H}`,
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding', 'about:blank',
  ], { stdio: 'ignore' });
  let ver;
  for (let i = 0; i < 100; i++) {
    try { ver = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json(); break; } catch { await sleep(100); }
  }
  if (!ver) throw new Error('Chrome 未启动');
  return { proc, port, profile, close() { proc.kill(); setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch {} }, 1500); } };
}

async function openTab(port) {
  const t = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0; const pending = new Map(); const waiters = [];
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(JSON.stringify(m.error))) : p.res(m.result); }
    else if (m.method) { for (const w of waiters) if (w.method === m.method) { waiters.splice(waiters.indexOf(w), 1); w.res(m.params); break; } }
  };
  const send = (method, params = {}) => new Promise((res, rej) => { // 超时即报错，避免卡死的标签页让渲染无限等待
    const i = ++id, timer = setTimeout(() => { pending.delete(i); rej(new Error(`${method} 超时`)); }, 90000);
    pending.set(i, { res: v => { clearTimeout(timer); res(v); }, rej: e => { clearTimeout(timer); rej(e); } }); ws.send(JSON.stringify({ id: i, method, params })); });
  const once = method => new Promise(res => waiters.push({ method, res }));
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  const loaded = once('Page.loadEventFired');
  await send('Page.navigate', { url: pageUrl });
  await loaded;
  // 等字体与预计算准备好
  const ready = await send('Runtime.evaluate', { expression: 'window.ready ? window.ready() : Promise.resolve()', awaitPromise: true });
  if (ready.exceptionDetails) throw new Error(JSON.stringify(ready.exceptionDetails));
  return {
    async frame(t, format = 'png') {
      const r = await send('Runtime.evaluate', { expression: `Promise.resolve(window.renderFrame(${t}))`, awaitPromise: true });
      if (r.exceptionDetails) throw new Error(`t=${t}: ` + JSON.stringify(r.exceptionDetails.exception?.description || r.exceptionDetails));
      const shot = await send('Page.captureScreenshot', format === 'png' ? { format: 'png' } : { format: 'jpeg', quality: 95 });
      return Buffer.from(shot.data, 'base64');
    },
    async evaluate(expr) {
      const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception?.description || r.exceptionDetails));
      return r.result.value;
    },
    close() { ws.close(); },
  };
}

if (mode === 'stills') {
  const b = await launch();
  try {
    const tab = await openTab(b.port);
    mkdirSync(outArg, { recursive: true });
    for (const t of rest.map(Number)) {
      const buf = await tab.frame(t);
      const f = path.join(outArg, `t${t.toFixed(2).padStart(6, '0')}.png`);
      writeFileSync(f, buf); console.log(f);
    }
    tab.close();
  } finally { b.close(); }
} else if (mode === 'video') {
  const [start, end] = rest.slice(0, 2).map(Number);
  const fps = Number(rest[2] || 30), workers = Number(rest[3] || 4);
  const n = Math.round((end - start) * fps);
  const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
    '-c:v', 'libx264', '-preset', 'medium', '-crf', '17', '-pix_fmt', 'yuv420p', outArg], { stdio: ['pipe', 'inherit', 'inherit'] });
  const b = await launch();
  const t0 = Date.now();
  try {
    const tabs = await Promise.all(Array.from({ length: workers }, () => openTab(b.port)));
    const done = new Map(); let next = 0, written = 0;
    const flush = async () => {
      while (done.has(written)) {
        const buf = done.get(written); done.delete(written);
        if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
        written++;
        if (written % 150 === 0) console.log(`${written}/${n} 帧，${((Date.now() - t0) / 1000).toFixed(0)} s`);
      }
    };
    await Promise.all(tabs.map(async tab => {
      while (true) {
        const i = next++; if (i >= n) break;
        while (i - written > workers * 8) await sleep(5); // 控制内存
        done.set(i, await tab.frame(start + i / fps, 'jpeg'));
        await flush();
      }
    }));
    await flush();
    tabs.forEach(t => t.close());
  } finally { b.close(); }
  ff.stdin.end();
  await new Promise(r => ff.on('close', r));
  console.log(`完成 ${n} 帧，用时 ${((Date.now() - t0) / 1000).toFixed(1)} s → ${outArg}`);
}
 else if (mode === 'probe') {
  const total = Number(rest[0]), fps = Number(rest[1] || 30), n = Math.ceil(total * fps), CH = 300;
  const b = await launch(); const t0 = Date.now(); const ev = [];
  try {
    const tab = await openTab(b.port);
    for (let f = 0; f < n; f += CH) {
      ev.push(...JSON.parse(await tab.evaluate(`window.probeSfx(${f}, ${Math.min(n, f + CH)}, ${fps})`)));
      if ((f / CH) % 10 === 0) console.log(`${f}/${n} 帧，${((Date.now() - t0) / 1000).toFixed(0)} s`);
    }
    tab.close();
  } finally { b.close(); }
  writeFileSync(outArg, JSON.stringify(ev));
  const count = {}; for (const [, k] of ev) count[k] = (count[k] || 0) + 1;
  console.log(`事件 ${ev.length} 个`, JSON.stringify(count), `→ ${outArg}`);
}
