// chart-bench.mjs — AC-03 渲染预算基准：真实 CandleChart，CDP 驱动，帧间隔采样。
//
// 只依赖 Node 标准库（Node 22+ 自带 WebSocket）。流程：
//   1) 起一个 Vite dev server（或复用 --base），页面为 apps/web/bench.html；
//   2) 起 headless Chrome（--remote-debugging-port），按 DPR 与对象数逐个用例：
//      设置 deviceScaleFactor → 打开基准页 → 等图元就绪 → 记录 rAF 帧间隔，
//      期间用真实 Input 事件（滚轮缩放 + 水平拖拽）制造交互；
//   3) 另测 2000 根「末根更新」：反复替换最后一根 K 线，量「调用 → 下一帧」的耗时；
//   4) 输出 <out>/evidence.json（机器信息、DPR、用例、逐帧原始数据、p95、FPS）。
//
// 用法：
//   node apps/web/tests/browser/chart-bench.mjs --out <dir>
//        [--base http://127.0.0.1:5174] [--dpr 1,2] [--counts 58,176,275,900,1500,200,201,901]
//        [--bars 2000] [--ms 3000] [--headed]
//
// 判定（分档门限）在报告阶段给出，见 --enforce（默认不强制，只记录）。

import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..', '..', '..');
const VITE_DIR = resolve(REPO, 'apps/web');
const VITE_ENTRY = resolve(VITE_DIR, 'node_modules', 'vite', 'bin', 'vite.js');
const CHROME =
  process.env.CHROME_BIN ?? 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

function argValue(name, fallback) {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const OUT = resolve(argValue('out', ''));
const CUSTOM_BASE = argValue('base', '');
const DPRS = argValue('dpr', '1,2').split(',').map(Number);
const COUNTS = argValue('counts', '58,176,275,900,1500,200,201,901').split(',').map(Number);
const BARS = Number(argValue('bars', '2000'));
/** SMC 对象图层开关（AC-08）：1=画对象，0=不画，用于对照对象墨量。 */
const OBJS = Number(argValue('objs', '1'));
/** 逐 bar 着色开关（AC-09）：1=按涨跌给一半蜡烛上色。 */
const COLORS = Number(argValue('colors', '0'));
const INTERACT_MS = Number(argValue('ms', '3000'));
const HEADED = process.argv.includes('--headed');
const VITE_PORT = Number(argValue('vite-port', '5174'));
// Chrome 自己的设备缩放：比 Emulation 更彻底（canvas 后备存储会真的翻倍）。
const FORCE_SCALE = argValue('force-scale', '');
if (!OUT) {
  console.error('--out <dir> is required');
  process.exit(2);
}
mkdirSync(OUT, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- minimal CDP client ----------
class Cdp {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
    this.ready = new Promise((res, rej) => {
      this.ws.addEventListener('open', () => res());
      this.ws.addEventListener('error', (e) => rej(new Error(`ws error: ${e?.message ?? e}`)));
    });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { res, rej } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) rej(new Error(`${msg.error.message} (${msg.error.code})`));
        else res(msg.result);
        return;
      }
      if (msg.method) {
        for (const fn of this.listeners.get(msg.method) ?? []) fn(msg.params);
      }
    });
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          rej(new Error(`timeout ${method}`));
        }
      }, 120000);
    });
  }
  async evaluate(expression) {
    const r = await this.send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r.exceptionDetails) {
      throw new Error(`page eval failed: ${r.exceptionDetails.text} ${r.exceptionDetails.exception?.description ?? ''}`.slice(0, 500));
    }
    return r.result?.value;
  }
  close() {
    try {
      this.ws.close();
    } catch {
      /* ignore */
    }
  }
}

// ---------- processes ----------
let viteProc = null;
let chromeProc = null;

function startVite() {
  viteProc = spawn(
    process.execPath,
    [VITE_ENTRY, '--host', '127.0.0.1', '--port', String(VITE_PORT), '--strictPort'],
    { cwd: VITE_DIR, stdio: 'ignore', env: { ...process.env, TEMP: process.env.TEMP, TMP: process.env.TMP } },
  );
  viteProc.on('error', (e) => console.error('vite spawn error:', e.message));
}

async function waitForHttp(url, timeoutMs = 60000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.ok) return true;
    } catch {
      /* retry */
    }
    await sleep(400);
  }
  return false;
}

async function startChrome(profileDir, port) {
  const args = [
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profileDir}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-extensions',
    '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows',
    '--window-size=1440,900',
    ...(FORCE_SCALE ? [`--force-device-scale-factor=${FORCE_SCALE}`] : []),

    'about:blank',
  ];
  if (!HEADED) args.unshift('--headless=new');
  chromeProc = spawn(CHROME, args, { stdio: 'ignore' });
  chromeProc.on('error', (e) => console.error('chrome spawn error:', e.message));
  for (let i = 0; i < 100; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (res.ok) return await res.json();
    } catch {
      /* retry */
    }
    await sleep(300);
  }
  throw new Error('chrome debug port never came up');
}

// ---------- measurement ----------
function percentile(values, p) {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
  return sorted[idx];
}

function summarize(frames) {
  if (!frames || frames.length < 3) return { frames: frames?.length ?? 0, fps: 0, p95: null, p50: null };
  const deltas = [];
  for (let i = 1; i < frames.length; i++) deltas.push(frames[i] - frames[i - 1]);
  const span = frames[frames.length - 1] - frames[0];
  return {
    frames: frames.length,
    fps: span > 0 ? Number((((frames.length - 1) / span) * 1000).toFixed(2)) : 0,
    p50: Number(percentile(deltas, 50)?.toFixed(2)),
    p95: Number(percentile(deltas, 95)?.toFixed(2)),
    max: Number(Math.max(...deltas).toFixed(2)),
    deltas: deltas.map((d) => Number(d.toFixed(2))),
  };
}

async function driveInteraction(cdp, rect) {
  const cx = Math.round(rect.x + rect.w * 0.6);
  const cy = Math.round(rect.y + rect.h * 0.5);
  // 真实滚轮缩放（交互中最重的路径）
  for (let i = 0; i < 8; i++) {
    await cdp.send('Input.dispatchMouseEvent', {
      type: 'mouseWheel',
      x: cx,
      y: cy,
      deltaX: 0,
      deltaY: -120,
    });
    await sleep(60);
  }
  // 真实水平拖拽
  await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: cx, y: cy, button: 'left', clickCount: 1 });
  for (let step = 1; step <= 20; step++) {
    await cdp.send('Input.dispatchMouseEvent', {
      type: 'mouseMoved',
      x: cx - step * 12,
      y: cy,
      button: 'left',
    });
    await sleep(25);
  }
  await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: cx - 240, y: cy, button: 'left', clickCount: 1 });
}

async function measureCase(cdp, base, dpr, objects) {
  const url = `${base}/bench.html?bars=${BARS}&objects=${objects}&objs=${OBJS}&colors=${COLORS}`;
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1440,
    height: 900,
    deviceScaleFactor: dpr,
    mobile: false,
  });
  await cdp.send('Page.navigate', { url });
  const ready = await waitUntil(
    cdp,
    `(() => { const b = window.__bench; return !!(b && b.ready && document.querySelector('canvas')); })()`,
    30000,
  );
  if (!ready) {
    const pageError = await cdp.evaluate('window.__benchError ?? null').catch(() => null);
    const body = await cdp.evaluate('document.body?.innerText?.slice(0, 400) ?? null').catch(() => null);
    throw new Error(`bench page never became ready (${url}) pageError=${pageError} body=${body}`);
  }
  await sleep(900); // 让首帧、fitContent、字体度量稳定
  const counts = await cdp.evaluate('window.__bench.counts');
  const pixelsBefore = await cdp.evaluate('window.__bench.pixels()');
  const debug = await cdp.evaluate('window.__bench.debug()');
  if (process.env.BENCH_DEBUG) console.log('debug:', JSON.stringify(debug));

  if (!pixelsBefore || pixelsBefore.ink === 0) {
    throw new Error(`bench page drew nothing (objects=${objects}, counts=${JSON.stringify(counts)})`);
  }
  const rect = await cdp.evaluate(
    `(() => { const el = document.querySelector('canvas'); const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; })()`,
  );

  await cdp.evaluate('window.__bench.start()');
  await driveInteraction(cdp, rect);
  const sampled = await cdp.evaluate('window.__bench.stop()');
  const interaction = summarize(sampled.frames);
  const pixels = await cdp.evaluate('window.__bench.pixels()');

  // 末根更新：替换最后一根 K 线，量「setState 同步耗时」与「调用 → 首帧」耗时
  const updateRuns = [];
  for (let i = 0; i < 20; i++) {
    const sample = await cdp.evaluate(`(async () => {
      const t0 = performance.now();
      window.__bench.setLastClose(${(100 + i * 0.37).toFixed(4)});
      const js = performance.now() - t0;
      await new Promise((r) => requestAnimationFrame(r));
      return { js, frame: performance.now() - t0 };
    })()`);
    updateRuns.push({ js: Number(sample.js.toFixed(2)), frame: Number(sample.frame.toFixed(2)) });
    await sleep(60);
  }
  const frames = updateRuns.map((r) => r.frame);
  const lastBarUpdate = {
    runs: updateRuns,
    jsP50: Number(percentile(updateRuns.map((r) => r.js), 50)?.toFixed(2)),
    jsP95: Number(percentile(updateRuns.map((r) => r.js), 95)?.toFixed(2)),
    frameP50: Number(percentile(frames, 50)?.toFixed(2)),
    frameP95: Number(percentile(frames, 95)?.toFixed(2)),
    frameMax: Number(Math.max(...frames).toFixed(2)),
  };
  return { dpr, objects, objs: OBJS, counts, pixelsBefore, pixels, debug, interaction, lastBarUpdate };
}

async function waitUntil(cdp, expression, timeoutMs) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      if (await cdp.evaluate(expression)) return true;
    } catch {
      /* page maybe navigating */
    }
    await sleep(250);
  }
  return false;
}

// ---------- main ----------
const startedAt = new Date().toISOString();
let base = CUSTOM_BASE;
const chromeDir = mkdtempSync(join(tmpdir(), 'tp-bench-chrome-'));
const debugPort = Number(argValue('cdp-port', '9321'));

try {
  if (!base) {
    startVite();
    base = `http://127.0.0.1:${VITE_PORT}`;
    if (!(await waitForHttp(`${base}/bench.html`))) throw new Error('vite did not serve /bench.html');
  }
  const version = await startChrome(chromeDir, debugPort);
  const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page');
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.ready;
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');

  const env = await cdp.evaluate(`(() => ({
    ua: navigator.userAgent,
    dpr: window.devicePixelRatio,
    webgl: (() => { try { const c = document.createElement('canvas'); const gl = c.getContext('webgl2') || c.getContext('webgl'); if (!gl) return null; const ext = gl.getExtension('WEBGL_debug_renderer_info'); return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER); } catch (e) { return null; } })(),
    hardwareConcurrency: navigator.hardwareConcurrency,
    memory: navigator.deviceMemory ?? null,
  }))()`);

  const cases = [];
  for (const dpr of DPRS) {
    for (const objects of COUNTS) {
      const row = await measureCase(cdp, base, dpr, objects);
      cases.push(row);
      console.log(
        `dpr=${row.dpr} objects=${row.objects} counts=${JSON.stringify(row.counts)} ` +
          `fps=${row.interaction.fps} p95=${row.interaction.p95}ms updateFrameP95=${row.lastBarUpdate.frameP95}ms updateJsP95=${row.lastBarUpdate.jsP95}ms ` +
          `pxBefore=${JSON.stringify(row.pixelsBefore)} pxAfter=${JSON.stringify(row.pixels)}`,
      );
    }
  }
  const evidence = {
    tool: 'apps/web/tests/browser/chart-bench.mjs',
    startedAt,
    finishedAt: new Date().toISOString(),
    chrome: version.Browser ?? null,
    env,
    settings: { bars: BARS, counts: COUNTS, dprs: DPRS, interactMs: INTERACT_MS },
    cases,
  };
  writeFileSync(join(OUT, 'bench-evidence.json'), JSON.stringify(evidence, null, 2), 'utf8');
  console.log(`evidence: ${join(OUT, 'bench-evidence.json')}`);
  cdp.close();
} finally {
  try {
    chromeProc?.kill();
  } catch {
    /* ignore */
  }
  try {
    viteProc?.kill();
  } catch {
    /* ignore */
  }
  try {
    rmSync(chromeDir, { recursive: true, force: true });
  } catch {
    /* ignore */
  }
}
