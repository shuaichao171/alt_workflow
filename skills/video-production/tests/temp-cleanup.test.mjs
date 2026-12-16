// node --test skills/video-production/tests/temp-cleanup.test.mjs
// Windows 上可用 TEST_SH 指定 Git 自带的 sh.exe。测试不启动浏览器或 FFmpeg。
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  mkdirSync, mkdtempSync, readdirSync, readFileSync, rmdirSync, unlinkSync, writeFileSync,
} from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const work = fileURLToPath(new URL('../../../_ai_work/', import.meta.url));
const render = fileURLToPath(new URL('../code-video/render.mjs', import.meta.url));
const sheet = fileURLToPath(new URL('../code-video/sheet.sh', import.meta.url)).replaceAll('\\', '/');
function sandbox(t) {
  mkdirSync(work, { recursive: true });
  const dir = mkdtempSync(path.join(work, 'video test '));
  t.after(() => rmdirSync(dir)); // 残留文件会使测试失败
  return dir;
}

test('sheet 保留已有 _seq，处理空格和空输入，传递复制及编码错误', t => {
  const dir = sandbox(t);
  const saved = path.join(dir, '_seq');
  const sentinel = path.join(saved, '01.png');
  mkdirSync(saved);
  writeFileSync(sentinel, 'keep');
  function run(stub, expectResidue = false) {
    const r = spawnSync(process.env.TEST_SH || 'sh', ['-c', stub + '\n. "$0"', sheet, '.', 'a b.png'],
      { cwd: dir, encoding: 'utf8', timeout: 10000 });
    assert.ifError(r.error);
    assert.equal(readFileSync(sentinel, 'utf8'), 'keep');
    if (!expectResidue) assert.ok(!readdirSync(dir).some(n => n.startsWith('.sheet.')), r.stderr);
    return r;
  }
  const empty = run('ffmpeg() { exit 91; }');
  assert.equal(empty.status, 2, empty.stderr);
  writeFileSync(path.join(dir, '2 b.png'), 'second');
  writeFileSync(path.join(dir, '1 a.png'), 'first');
  const ok = run('ffmpeg() { cat "${5%/*}/01.png" "${5%/*}/02.png"; }');
  assert.equal(ok.status, 0, ok.stderr);
  assert.equal(ok.stdout, 'firstsecond');
  assert.equal(run('ffmpeg() { return 47; }').status, 47);
  assert.equal(run('cp() { return 23; }').status, 23);
  const mixed = run('ffmpeg() { echo keep > "${5%/*}/foreign"; }', true);
  assert.notEqual(mixed.status, 0);
  const left = readdirSync(dir).find(f => /^\.sheet\.\w{10}$/.test(f));
  assert.ok(left && mixed.stderr.includes(left));
  assert.deepEqual(readdirSync(path.join(dir, left)), ['foreign']);
  unlinkSync(path.join(dir, left, 'foreign'));
  rmdirSync(path.join(dir, left));
  for (const f of ['1 a.png', '2 b.png']) unlinkSync(path.join(dir, f));
  unlinkSync(sentinel);
  rmdirSync(saved);
});

// 在子进程里模拟 Chrome，刻意延后 close 并在退出前最后一次写入配置。
const mock = `
  import cp from 'node:child_process';
  import { EventEmitter } from 'node:events';
  import fs from 'node:fs';
  import { syncBuiltinESMExports } from 'node:module';
  import path from 'node:path';
  import { pathToFileURL } from 'node:url';
  cp.spawn = (_, args) => {
    const prefix = '--user-data-dir=';
    const profile = args.find(a => a.startsWith(prefix)).slice(prefix.length);
    if (path.dirname(profile) !== fs.realpathSync('.') || !/^cc-render-\\w{6}$/.test(path.basename(profile)))
      throw new Error('unexpected profile directory');
    const proc = new EventEmitter();
    proc.pid = 42;
    fs.mkdirSync(path.join(profile, 'Default'));
    fs.writeFileSync(path.join(profile, 'DevToolsActivePort'), '9222\\n/devtools/browser/test');
    fs.symlinkSync(path.resolve('cc-render-keep'), path.join(profile, 'link'), 'junction');
    proc.kill = () => setTimeout(() => {
      fs.writeFileSync(path.join(profile, 'Default', 'state'), 'done');
      if (process.env.MOCK === 'replace') {
        fs.renameSync(profile, profile + '-old');
        fs.symlinkSync(path.resolve('cc-render-keep'), profile, 'junction');
      }
      proc.emit('close', 0);
    }, 70);
    return proc;
  };
  syncBuiltinESMExports();
  globalThis.fetch = async () => {
    if (process.env.MOCK === 'fail') throw new Error('mock tab failure');
    return { json: async () => ({ webSocketDebuggerUrl: 'mock' }) };
  };
  globalThis.WebSocket = class {
    constructor() { queueMicrotask(() => this.onopen()); }
    send(msg) {
      const { id, method } = JSON.parse(msg);
      this.onmessage({ data: JSON.stringify({ id, result: {} }) });
      if (method === 'Page.navigate') this.onmessage({ data: '{"method":"Page.loadEventFired"}' });
    }
    close() {}
  };
  await import(pathToFileURL(process.argv[1]));
`;

test('render 启动失败、渲染失败与正常退出均只清理独占配置目录，报告路径替换', t => {
  const dir = sandbox(t);
  const saved = path.join(dir, 'cc-render-keep');
  const sentinel = path.join(saved, 'keep');
  mkdirSync(saved);
  writeFileSync(sentinel, 'original');
  function run(mode) {
    const env = { ...process.env, MOCK: mode, TEMP: dir, TMP: dir, TMPDIR: dir,
      CHROME_EXE: path.join(dir, 'missing-chrome') };
    const args = mode === 'missing' ? [] : ['--input-type=module', '-e', mock];
    const r = spawnSync(process.execPath, [...args, render, 'stills', 'page.html', dir],
      { cwd: dir, env, encoding: 'utf8', timeout: 10000 });
    assert.ifError(r.error);
    assert.equal(readFileSync(sentinel, 'utf8'), 'original');
    if (mode !== 'replace') assert.deepEqual(readdirSync(dir), ['cc-render-keep'], r.stderr);
    return r;
  }
  assert.match(run('missing').stderr, /ENOENT/);
  assert.match(run('fail').stderr, /mock tab failure/);
  const ok = run('ok');
  assert.equal(ok.status, 0, ok.stderr);
  const replaced = run('replace');
  assert.notEqual(replaced.status, 0);
  assert.match(replaced.stderr, /临时目录已被替换/);
  const oldName = readdirSync(dir).find(f => /^cc-render-\w{6}-old$/.test(f));
  assert.ok(oldName && replaced.stderr.includes(oldName.slice(0, -4)));
  const old = path.join(dir, oldName);
  unlinkSync(old.slice(0, -4));
  unlinkSync(path.join(old, 'link'));
  unlinkSync(path.join(old, 'DevToolsActivePort'));
  unlinkSync(path.join(old, 'Default', 'state'));
  rmdirSync(path.join(old, 'Default'));
  rmdirSync(old);
  unlinkSync(sentinel);
  rmdirSync(saved);
});
