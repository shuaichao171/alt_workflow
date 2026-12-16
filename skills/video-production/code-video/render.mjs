// 用无头 Chrome 逐帧渲染页面：页面需提供 window.renderFrame(t)（同步或返回 Promise）。
// 用法：
//   node render.mjs stills <page.html> <outDir> t1 t2 ...        渲染若干静帧 PNG
//   node render.mjs video  <page.html> <out.mp4> <start> <end> [fps] [workers]
//       逐帧截图并通过管道交给 FFmpeg 编码（无声），多个浏览器标签并行渲染
//   node render.mjs probe  <page.html> <events.json> <总时长> [fps]
//       不截图，逐帧调用页面的 window.probeSfx 收集音效事件（供 sfx.mjs 使用）
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import {
  lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync,
  rmdirSync, unlinkSync, writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const CHROME = process.env.CHROME_EXE; // 本机路径见 private/paths.md 的 CHROME_EXE
if (!CHROME) { console.error('请先设置环境变量 CHROME_EXE'); process.exit(2); }
const W = 1920, H = 1080;
const [mode, pageArg, outArg, ...rest] = process.argv.slice(2);
const pageUrl = pathToFileURL(path.resolve(pageArg)).href;
const sleep = ms => new Promise(r => setTimeout(r, ms));

// Chrome 会创建子目录和链接。只移除链接本身，不进入它指向的目录。
function removeProfileTree(dir) {
  if (realpathSync(dir) !== dir) throw new Error(`目录路径已改变：${dir}`);
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const file = path.join(dir, entry.name);
    if (entry.isSymbolicLink() || entry.isFile()) unlinkSync(file);
    else if (entry.isDirectory()) removeProfileTree(file);
    else throw new Error(`无法确认临时项类型：${file}`);
  }
  rmdirSync(dir);
}

async function cleanProfile(profile, original) {
  for (let i = 0; ; i++) {
    const now = lstatSync(profile, { bigint: true, throwIfNoEntry: false });
    if (!now) return;
    if (!now.isDirectory() || now.dev !== original.dev || now.ino !== original.ino) {
      throw new Error('临时目录已被替换');
    }
    try {
      removeProfileTree(profile);
      if (lstatSync(profile, { throwIfNoEntry: false })) throw new Error('删除后路径仍存在');
      return;
    } catch (err) {
      // Windows 上子进程释放文件句柄可能略晚于主进程退出。
      if (i >= 5 || !['EBUSY', 'ENOTEMPTY', 'EPERM', 'EACCES', 'ENOENT'].includes(err.code)) throw err;
      await sleep(100 * (i + 1));
    }
  }
}

async function launch() {
  const profile = mkdtempSync(path.join(realpathSync(tmpdir()), 'cc-render-'));
  let original, proc, closed = false, procError;
  async function close() {
    try {
      if (proc?.pid && !closed) {
        proc.kill();
        for (let i = 0; !closed && i < 100; i++) await sleep(50);
        if (!closed) {
          proc.unref();
          throw procError || new Error('Chrome 未退出');
        }
      }
      if (!original) throw new Error('无法核实临时目录身份');
      await cleanProfile(profile, original);
    } catch (err) {
      console.error(`Chrome 临时目录未清理，请检查占用和权限：${profile}（${err.message}）`);
      process.exitCode ||= 1;
    }
  }
  try {
    original = lstatSync(profile, { bigint: true });
    proc = spawn(CHROME, [
      '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
      '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--mute-audio',
      '--allow-file-access-from-files', '--force-device-scale-factor=1', `--window-size=${W},${H}`,
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding', 'about:blank',
    ], { stdio: 'ignore' });
    proc.on('error', err => { procError = err; });
    proc.once('close', () => { closed = true; });
    // 从独占目录获取本次浏览器的端口，避免启动失败时连到别的 Chrome 实例。
    const portFile = path.join(profile, 'DevToolsActivePort');
    for (let i = 0; i < 100; i++) {
      if (procError) throw procError;
      if (closed) throw new Error(`Chrome 启动时退出，退出码 ${proc.exitCode}`);
      try {
        const port = Number(readFileSync(portFile, 'utf8').split('\n')[0]);
        if (Number.isInteger(port) && port > 0 && port <= 65535) return { port, close };
      } catch (err) {
        if (err.code !== 'ENOENT') throw err;
      }
      await sleep(100);
    }
    throw new Error('Chrome 启动超时');
  } catch (err) {
    await close();
    throw err;
  }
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
  } finally { await b.close(); }
} else if (mode === 'video') {
  const [start, end] = rest.slice(0, 2).map(Number);
  const fps = Number(rest[2] || 30), workers = Number(rest[3] || 4);
  const n = Math.round((end - start) * fps);
  const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
    '-c:v', 'libx264', '-preset', 'medium', '-crf', '17', '-pix_fmt', 'yuv420p', outArg], { stdio: ['pipe', 'inherit', 'inherit'] });
  await once(ff, 'spawn'); // 编码器启动失败时不创建 Chrome 临时目录
  const finished = once(ff, 'close');
  let b, encoderError;
  ff.stdin.on('error', err => { encoderError = err; });
  const t0 = Date.now();
  try {
    b = await launch();
    const tabs = await Promise.all(Array.from({ length: workers }, () => openTab(b.port)));
    const done = new Map(); let next = 0, written = 0;
    const flush = async () => {
      while (done.has(written)) {
        const buf = done.get(written); done.delete(written);
        if (encoderError) throw encoderError;
        if (!ff.stdin.writable) throw new Error('FFmpeg 已停止接收画面');
        if (!ff.stdin.write(buf)) await once(ff.stdin, 'drain');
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
  } finally {
    ff.stdin.end();
    await b?.close();
    await finished;
  }
  if (encoderError) throw encoderError;
  if (ff.exitCode !== 0) throw new Error(`FFmpeg 编码失败，退出码 ${ff.exitCode}`);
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
  } finally { await b.close(); }
  writeFileSync(outArg, JSON.stringify(ev));
  const count = {}; for (const [, k] of ev) count[k] = (count[k] || 0) + 1;
  console.log(`事件 ${ev.length} 个`, JSON.stringify(count), `→ ${outArg}`);
}
