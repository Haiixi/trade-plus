// market-signals.e2e.mjs — black-box browser verification for backend signal arrows (B37).
// Node stdlib only. Drives Chrome through the DevTools Protocol: real UI login, real navigation,
// real mouse moves; the signals API is intercepted with the Fetch domain to feed deterministic
// phases. Canvas pixels are compared across two page loads via a baseline stored in localStorage.
//
// Usage:
//   CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome \
//     node apps/web/tests/browser/market-signals.e2e.mjs --out <dir>
//
// Env:
//   E2E_BASE       frontend base (default http://127.0.0.1:5173)
//   E2E_EMAIL      login account (default seed account)
//   E2E_PASSWORD   login password (default seed password)
//   E2E_INSTRUMENT instrument id (default BINANCE:SWAP:BTC-USDT)
//   E2E_INTERVAL   interval (default 15m)
//
// Phases (each reloads the page):
//   1. no mock             — local backend has no /api/v1/signals: page must degrade quietly
//   2. fixtures            — first load an empty fixture and store a canvas baseline, then reload
//                            with 5 signals: mirror, hover thesis and pixel diff are asserted
//   3. HTTP 500            — quiet degradation again
//
// Writes <out>/evidence.json plus screenshots. Exits 0 only when every assertion passed.
// Credentials never reach the evidence files (login fields are only typed into the page).
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { redactText, writeEvidenceFile } from './evidenceRedact.mjs';

// ---------- CLI / env ----------
function argValue(name, fallback) {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const OUT = resolve(argValue('out', ''));
if (!OUT) {
  console.error('--out <dir> is required');
  process.exit(2);
}
mkdirSync(OUT, { recursive: true });

const BASE = (process.env.E2E_BASE ?? argValue('base', 'http://127.0.0.1:5173')).replace(/\/$/, '');
const EMAIL = process.env.E2E_EMAIL ?? 'guojiawei@tradepulse.local';
const PASSWORD = process.env.E2E_PASSWORD ?? '123456';
const INSTRUMENT = process.env.E2E_INSTRUMENT ?? 'BINANCE:SWAP:BTC-USDT';
const INTERVAL = process.env.E2E_INTERVAL ?? '15m';
const VIEW_W = 1440;
const VIEW_H = 900;
const BASELINE_STORAGE_KEY = 'tradepulse.e2e.signalBaseline';

function resolveChrome() {
  const explicit = process.env.CHROME_BIN;
  if (explicit) return explicit;
  const fallback = '/opt/chrome-testing/chrome-linux64/chrome';
  if (existsSync(fallback)) return fallback;
  console.error(
    'Chrome not found: set CHROME_BIN or install /opt/chrome-testing/chrome-linux64/chrome',
  );
  process.exit(2);
}
const CHROME = resolveChrome();

const marketPath = /^(BINANCE|OKX):/i.test(INSTRUMENT) ? 'crypto' : 'cn-stock';
const targetUrl = `${BASE}/markets/${marketPath}/${encodeURIComponent(INSTRUMENT)}?interval=${INTERVAL}`;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** 位置比较：四舍五入到 0.01px，避免亚像素抖动导致「永远不稳定」。 */
function rectEqual(a, b) {
  if (!a || !b) return false;
  const r = (v) => Math.round(v * 100) / 100;
  return r(a.x) === r(b.x) && r(a.y) === r(b.y) && r(a.w) === r(b.w) && r(a.h) === r(b.h);
}

// ---------- assertion ledger ----------
const phases = [];
let phase = null;
function startPhase(name) {
  phase = { name, startedAt: new Date().toISOString(), assertions: [], screenshots: [] };
  phases.push(phase);
  console.log(`\n[phase] ${name}`);
}
function assertOk(name, pass, observed, expected) {
  phase.assertions.push({ name, pass: !!pass, observed, expected });
  console.log(`  ${pass ? 'PASS' : 'FAIL'} ${name} :: observed=${JSON.stringify(observed)?.slice(0, 300)}`);
  return !!pass;
}
function note(name, observed) {
  phase.assertions.push({ name: `info: ${name}`, pass: true, observed });
}
class Fatal extends Error {}

async function waitFor(desc, poll, timeoutMs, check, intervalMs = 200) {
  const t0 = Date.now();
  let last;
  let lastError = null;
  for (;;) {
    try {
      last = await poll();
    } catch (err) {
      lastError = err;
      last = undefined;
    }
    if (check ? check(last) : !!last) return last;
    if (Date.now() - t0 > timeoutMs) {
      throw new Fatal(
        `timeout after ${timeoutMs}ms waiting for ${desc}; last=${JSON.stringify(last)?.slice(0, 400)} lastError=${String(lastError).slice(0, 200)}`,
      );
    }
    await sleep(intervalMs);
  }
}

// ---------- Chrome + CDP ----------
const profileDir = mkdtempSync(join(tmpdir(), 'tp-market-signals-e2e-'));
let chrome = null;
let chromeExited = false;
let cdpPort = null;

async function launchChrome() {
  chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--remote-debugging-port=0',
      '--remote-debugging-address=127.0.0.1',
      `--user-data-dir=${profileDir}`,
      `--window-size=${VIEW_W},${VIEW_H + 120}`,
      '--no-sandbox',
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-background-timer-throttling',
      '--disable-renderer-backgrounding',
      '--disable-backgrounding-occluded-windows',
      '--disable-dev-shm-usage',
      '--hide-scrollbars',
      '--mute-audio',
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  chrome.on('exit', () => {
    chromeExited = true;
  });
  chrome.on('error', (err) => {
    console.error('chrome spawn error:', redactText(String(err)));
  });
  const portFile = join(profileDir, 'DevToolsActivePort');
  const port = await waitFor(
    'DevToolsActivePort',
    async () => {
      if (chromeExited) throw new Fatal('chrome exited before the devtools port was written');
      if (!existsSync(portFile)) return null;
      const first = readFileSync(portFile, 'utf8').split('\n')[0]?.trim();
      return first && /^\d+$/.test(first) ? Number(first) : null;
    },
    30000,
  ).catch((err) => {
    throw new Fatal(`chrome devtools port not available: ${err.message}`);
  });
  cdpPort = port;
  await waitFor('devtools version endpoint', async () => {
    try {
      const res = await fetch(`http://127.0.0.1:${cdpPort}/json/version`);
      return res.ok ? await res.json() : null;
    } catch {
      return null;
    }
  }, 30000);
}

async function stopChrome() {
  if (!chrome || chromeExited) return;
  chrome.kill('SIGTERM');
  const t0 = Date.now();
  while (!chromeExited && Date.now() - t0 < 5000) await sleep(100);
  if (!chromeExited) {
    chrome.kill('SIGKILL');
    const t1 = Date.now();
    while (!chromeExited && Date.now() - t1 < 3000) await sleep(100);
  }
}

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.listeners = new Map();
    this.ready = new Promise((res, rej) => {
      this.ws.onopen = () => res();
      this.ws.onerror = () => rej(new Error('cdp websocket error'));
    });
    this.ws.onmessage = (ev) => {
      const m = JSON.parse(typeof ev.data === 'string' ? ev.data : ev.data.toString());
      if (m.id && this.pending.has(m.id)) {
        const { res, rej } = this.pending.get(m.id);
        this.pending.delete(m.id);
        if (m.error) rej(new Error(`CDP ${JSON.stringify(m.error)}`));
        else res(m.result);
        return;
      }
      if (m.method) {
        for (const fn of this.listeners.get(m.method) ?? []) {
          try {
            fn(m.params);
          } catch {
            /* listener errors must not kill the driver */
          }
        }
      }
    };
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => this.pending.set(id, { res, rej }));
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r.exceptionDetails) {
      throw new Error('page eval exception: ' + JSON.stringify(r.exceptionDetails).slice(0, 800));
    }
    return r.result.value;
  }
}

// ---------- page helpers ----------
async function getRect(conn, findExpr, scroll = true) {
  return conn.eval(`(() => {
    const el = (${findExpr});
    if (!el) return null;
    ${scroll ? "el.scrollIntoView({ block: 'center', behavior: 'instant' });" : ''}
    const r = el.getBoundingClientRect();
    if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || r.width <= 0 || r.height <= 0) return null;
    return { x: r.x, y: r.y, w: r.width, h: r.height };
  })()`);
}

/** 证据里的位置读数：保留两位小数，避免长浮点噪音。 */
function rectSummary(rect) {
  if (!rect) return null;
  const r = (v) => Math.round(v * 100) / 100;
  return { x: r(rect.x), y: r(rect.y), w: r(rect.w), h: r(rect.h) };
}

/**
 * 等目标位置稳定：每 200ms 读一次 getBoundingClientRect，连续 3 次 x/y/宽/高
 * 完全相同才返回。最多等 10 秒；超时也返回最后一次读数（照常点击，交给重试兜底）。
 */
async function waitStableRect(conn, findExpr) {
  const t0 = Date.now();
  let last = null;
  let streak = 0;
  let samples = 0;
  let lastError = null;
  for (;;) {
    let rect = null;
    try {
      rect = await getRect(conn, findExpr);
    } catch (err) {
      // 导航/重渲染期间执行上下文可能被销毁：当作「位置未就绪」，继续采样
      lastError = redactText(String(err?.message ?? err)).slice(0, 200);
      rect = null;
    }
    samples += 1;
    if (!rect) {
      last = null;
      streak = 0;
    } else if (last && rectEqual(last, rect)) {
      last = rect;
      streak += 1;
    } else {
      last = rect;
      streak = 1;
    }
    if (last && streak >= 3) {
      return { rect: last, stable: true, samples, waitedMs: Date.now() - t0 };
    }
    if (Date.now() - t0 > 10000) {
      return { rect: last, stable: false, samples, waitedMs: Date.now() - t0, lastError };
    }
    await sleep(200);
  }
}

/** 在给定位置派发一次真实鼠标点击。 */
async function dispatchClick(conn, rect) {
  const x = Math.round(rect.x + rect.w / 2);
  const y = Math.round(rect.y + rect.h / 2);
  await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
  await sleep(30);
  await conn.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
  await sleep(30);
  await conn.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  return { x, y };
}

/**
 * 效果可校验的点击：等位置稳定 → 点击 → 轮询校验；未生效则重新等稳定再点，最多 3 次。
 * 每次尝试都写 note（位置、稳定等待、尝试次数）；3 次都失败抛 Fatal 并带上各次位置。
 */
async function clickVerified(conn, findExpr, label, verify, opts = {}) {
  const { verifyTimeoutMs = 3000, maxAttempts = 3 } = opts;
  const attempts = [];
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const stable = await waitStableRect(conn, findExpr);
    const record = {
      attempt,
      maxAttempts,
      stable: stable.stable,
      samples: stable.samples,
      waitedMs: stable.waitedMs,
      rect: rectSummary(stable.rect),
    };
    if (!stable.rect) {
      record.passed = false;
      record.observed = 'target missing';
      attempts.push(record);
      note(`${label}: click attempt ${attempt}/${maxAttempts}`, record);
      await sleep(400);
      continue;
    }
    record.point = await dispatchClick(conn, stable.rect);
    let observed = null;
    let passed = false;
    let verifyError = null;
    const deadline = Date.now() + verifyTimeoutMs;
    for (;;) {
      try {
        observed = await verify();
        passed = !!observed?.ok;
        verifyError = null;
      } catch (err) {
        observed = { error: redactText(String(err?.message ?? err)).slice(0, 200) };
        passed = false;
        verifyError = observed.error;
      }
      if (passed || Date.now() >= deadline) break;
      await sleep(150);
    }
    record.passed = passed;
    record.observed = observed;
    if (verifyError) record.verifyError = verifyError;
    attempts.push(record);
    note(`${label}: click attempt ${attempt}/${maxAttempts}`, record);
    if (passed) return { attempts, clicks: attempts.length };
  }
  throw new Fatal(
    `${label}: click did not take effect after ${maxAttempts} attempts; positions=${JSON.stringify(attempts.map((a) => a.rect))}`,
  );
}

async function typeInto(conn, findExpr, text, label) {
  await clickVerified(
    conn,
    findExpr,
    `${label ?? 'input'}: focus`,
    async () =>
      conn.eval(`(() => {
        const el = (${findExpr});
        return { ok: !!el && document.activeElement === el, focused: document.activeElement?.getAttribute?.('name') ?? document.activeElement?.tagName ?? null };
      })()`),
    { verifyTimeoutMs: 2000 },
  );
  await conn.send('Input.dispatchKeyEvent', {
    type: 'keyDown',
    modifiers: 2,
    key: 'a',
    code: 'KeyA',
    windowsVirtualKeyCode: 65,
  });
  await conn.send('Input.dispatchKeyEvent', {
    type: 'keyUp',
    modifiers: 2,
    key: 'a',
    code: 'KeyA',
    windowsVirtualKeyCode: 65,
  });
  await conn.send('Input.insertText', { text });
  await sleep(150);
}

async function shot(conn, name) {
  const res = await conn.send('Page.captureScreenshot', { format: 'png' });
  const file = join(OUT, name);
  writeFileSync(file, Buffer.from(res.data, 'base64'));
  phase.screenshots.push(name);
  return file;
}
async function forceFrame(conn) {
  await conn.send('Page.captureScreenshot', { format: 'png' }).catch(() => {});
  await sleep(150);
}

// ---------- login / navigation ----------
async function loginIfNeeded(conn) {
  const form = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
  if (!form) return false;
  await typeInto(conn, `document.querySelector('form.login-card input[name=account]')`, EMAIL, 'account input');
  await typeInto(conn, `document.querySelector('form.login-card input[name=password]')`, PASSWORD, 'password input');
  await clickVerified(
    conn,
    `document.querySelector('form.login-card button[type=submit]')`,
    'login submit',
    async () => {
      const state = await conn.eval(`({ path: window.location.pathname, form: !!document.querySelector('form.login-card input[name=account]') })`);
      return { ok: typeof state?.path === 'string' && state.path.startsWith('/markets'), ...state };
    },
    { verifyTimeoutMs: 5000 },
  );
  await waitFor('post-login redirect to /markets', () => conn.eval('window.location.pathname'), 30000, (v) =>
    typeof v === 'string' && v.startsWith('/markets'),
  );
  return true;
}

async function openTargetPage(conn, label) {
  for (let attempt = 1; attempt <= 2; attempt++) {
    await conn.send('Page.navigate', { url: targetUrl });
    const state = await waitFor(
      `${label}: chart stack or login form (attempt ${attempt})`,
      async () => {
        const stack = await conn.eval(`!!document.querySelector('[data-testid="chart-stack"]')`);
        if (stack) return 'chart';
        const login = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
        if (login) return 'login';
        return null;
      },
      60000,
    );
    if (state === 'chart') return;
    await loginIfNeeded(conn);
  }
  throw new Fatal(`${label}: instrument page never rendered`);
}

async function ensureChartReady(conn, label) {
  await conn.eval(`document.querySelector('[data-testid="chart-stack"]')?.scrollIntoView({ block: 'center', behavior: 'instant' })`);
  await forceFrame(conn);
  const ink = await countChartInk(conn);
  if (!(ink.ink > 1000)) throw new Fatal(`${label}: chart canvas has no content (${ink.ink})`);
  // 等信号请求落地与首帧绘制
  await sleep(1200);
  await forceFrame(conn);
  return ink;
}

/** 主图多边形像素快照：每块画布一个 Uint32Array（ABGR），同页内比较用。 */
async function installPixelHelpers(conn) {
  await conn.eval(`(() => {
    window.__tzCapture = () => {
      const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
        .filter((cv) => cv.width >= 100 && cv.height >= 80);
      return canvases.map((cv) => {
        const ctx = cv.getContext('2d');
        if (!ctx) return null;
        const img = ctx.getImageData(0, 0, cv.width, cv.height);
        return { w: cv.width, h: cv.height, data: new Uint32Array(img.data.buffer.slice(0)) };
      }).filter(Boolean);
    };
    window.__tzCountDiff = (a, b) => {
      if (!a || !b) return { error: 'snapshot missing' };
      if (a.length !== b.length) return { error: 'canvas count differs', a: a.length, b: b.length };
      let diff = 0;
      let scanned = 0;
      for (let i = 0; i < a.length; i++) {
        if (a[i].w !== b[i].w || a[i].h !== b[i].h) return { error: 'canvas size differs', i };
        const x = a[i].data;
        const y = b[i].data;
        for (let j = 0; j < x.length; j++) {
          scanned += 1;
          const p = x[j];
          const q = y[j];
          if (p === q) continue;
          const pa = p & 255;
          const qa = q & 255;
          const pr = (p >>> 24) & 255;
          const qr = (q >>> 24) & 255;
          const pg = (p >>> 16) & 255;
          const qg = (q >>> 16) & 255;
          const pb = (p >>> 8) & 255;
          const qb = (q >>> 8) & 255;
          if (Math.max(Math.abs(pa - qa), Math.abs(pr - qr), Math.abs(pg - qg), Math.abs(pb - qb)) > 0) diff += 1;
        }
      }
      return { diff, scanned, canvases: a.length };
    };
  })()`);
}

async function countChartInk(conn) {
  await forceFrame(conn);
  return conn.eval(`(() => {
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')];
    let ink = 0;
    let scanned = 0;
    for (const cv of canvases) {
      const ctx = cv.getContext('2d');
      if (!ctx) continue;
      let img;
      try { img = ctx.getImageData(0, 0, cv.width, cv.height); } catch { continue; }
      const d = img.data;
      scanned += cv.width * cv.height;
      for (let i = 3; i < d.length; i += 4) if (d[i] > 0) ink += 1;
    }
    return { ink, scanned, canvases: canvases.length };
  })()`);
}

/** 把当前画布 PNG 存进 localStorage，供下一次页面加载做跨页像素比较。 */
async function storeCanvasBaseline(conn) {
  return conn.eval(`(() => {
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
      .filter((cv) => cv.width >= 100 && cv.height >= 80);
    const data = canvases.map((cv) => ({ w: cv.width, h: cv.height, url: cv.toDataURL('image/png') }));
    localStorage.setItem(${JSON.stringify(BASELINE_STORAGE_KEY)}, JSON.stringify(data));
    return { canvases: data.length, bytes: data.reduce((sum, d) => sum + d.url.length, 0) };
  })()`);
}

/** 当前画布 vs localStorage 基线：解码 PNG 后逐像素比较，返回差异像素数。 */
async function diffAgainstBaseline(conn) {
  return conn.eval(`(async () => {
    const raw = localStorage.getItem(${JSON.stringify(BASELINE_STORAGE_KEY)});
    if (!raw) return { error: 'baseline missing' };
    let baseline;
    try { baseline = JSON.parse(raw); } catch { return { error: 'baseline unreadable' }; }
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
      .filter((cv) => cv.width >= 100 && cv.height >= 80);
    if (canvases.length !== baseline.length) {
      return { error: 'canvas count differs', current: canvases.length, baseline: baseline.length };
    }
    let diff = 0;
    let scanned = 0;
    for (let i = 0; i < canvases.length; i++) {
      const cur = canvases[i];
      if (cur.width !== baseline[i].w || cur.height !== baseline[i].h) {
        return { error: 'canvas size differs', i, current: [cur.width, cur.height], baseline: [baseline[i].w, baseline[i].h] };
      }
      const blob = await (await fetch(baseline[i].url)).blob();
      const bmp = await createImageBitmap(blob);
      const off = document.createElement('canvas');
      off.width = bmp.width;
      off.height = bmp.height;
      const octx = off.getContext('2d');
      octx.drawImage(bmp, 0, 0);
      const b = octx.getImageData(0, 0, off.width, off.height).data;
      const c = cur.getContext('2d').getImageData(0, 0, cur.width, cur.height).data;
      for (let j = 0; j < c.length; j += 4) {
        scanned += 1;
        if (
          c[j] !== b[j] ||
          c[j + 1] !== b[j + 1] ||
          c[j + 2] !== b[j + 2] ||
          c[j + 3] !== b[j + 3]
        ) {
          diff += 1;
        }
      }
      bmp.close?.();
    }
    return { diff, scanned, canvases: canvases.length };
  })()`);
}

// ---------- signal DOM reads ----------
async function readSignalDom(conn) {
  return conn.eval(`(() => {
    const testid = (id) => document.querySelector('[data-testid="' + id + '"]');
    const mirror = testid('chart-signal-markers');
    const thesis = testid('chart-signal-thesis');
    const entries = thesis
      ? [...thesis.querySelectorAll('[data-signal-id]')].map((el) => ({
          id: el.getAttribute('data-signal-id'),
          side: el.getAttribute('data-side'),
          text: el.textContent?.trim() ?? '',
          lines: [...el.querySelectorAll('[data-testid="chart-signal-thesis-line"]')].map((line) => ({
            key: line.getAttribute('data-key'),
            text: line.textContent?.trim() ?? '',
          })),
        }))
      : [];
    return {
      stack: !!testid('chart-stack'),
      canvasCount: document.querySelectorAll('[data-testid="chart-main"] canvas').length,
      mirrorPresent: !!mirror,
      mirrorRows: mirror
        ? [...mirror.querySelectorAll('[data-signal-id]')].map((el) => el.textContent?.trim() ?? '')
        : [],
      thesisPresent: !!thesis,
      entries,
      ohlcTime: document.querySelector('.chart-ohlc-time')?.textContent ?? '',
      lang: document.documentElement.lang || null,
    };
  })()`);
}

const formatShanghai = (() => {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  });
  return (iso) => {
    const bag = {};
    for (const part of fmt.formatToParts(new Date(iso))) {
      if (part.type !== 'literal') bag[part.type] = part.value;
    }
    return `${bag.year}-${bag.month}-${bag.day} ${bag.hour}:${bag.minute}`;
  };
})();

/** 在图表主区里横向扫鼠标，直到 OHLC 时间等于目标 bar 时间（chart-studies 的悬停写法）。 */
async function hoverBarByTime(conn, targetLabel, label) {
  const rect = await getRect(conn, `document.querySelector('[data-testid="chart-main"]')`);
  if (!rect) throw new Fatal(`${label}: chart-main rect missing`);
  const y = Math.round(rect.y + rect.h * 0.55);
  const startX = Math.round(rect.x + rect.w - 12);
  const endX = Math.round(rect.x + rect.w * 0.5);
  const attempts = [];
  for (let x = startX; x > endX; x -= 6) {
    await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
    await sleep(70);
    const dom = await readSignalDom(conn);
    attempts.push({ x, time: dom.ohlcTime, thesis: dom.thesisPresent });
    if (dom.ohlcTime === targetLabel) {
      return { hit: true, x, y, time: dom.ohlcTime, dom, attempts: attempts.length };
    }
  }
  return { hit: false, x: null, y, time: null, dom: await readSignalDom(conn), attempts: attempts.length };
}

// ---------- network capture ----------
const net = {
  signalRequests: [],
  signalResponses: [],
  candles: null,
  pendingBodies: new Map(),
  exceptions: [],
};

/** 当前阶段的信号响应；null = 放行真实请求。 */
let signalMock = null;
/** 当前阶段是否拦截信号请求（phase 1 仍然走 Fetch 但直接 continue，记为 pass-through）。 */
let signalInterceptEnabled = true;

// ---------- fixtures ----------
function isoSeconds(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function buildFixtures(candles) {
  const bars = candles.slice().sort((a, b) => Date.parse(a.openTime) - Date.parse(b.openTime));
  if (bars.length < 60) throw new Fatal(`not enough candles for fixtures: ${bars.length}`);
  const now = Date.now();
  const intervalMs = 15 * 60 * 1000;
  const closed = bars.filter((b) => Date.parse(b.openTime) + intervalMs <= now);
  if (closed.length < 40) throw new Fatal(`not enough closed candles: ${closed.length}`);
  const last = bars[bars.length - 1];
  const base = Number(last.close);
  if (!Number.isFinite(base) || base <= 0) throw new Fatal('last close is not a positive number');
  const at = (fromEnd) => closed[closed.length - 1 - fromEnd].openTime;
  const round = (v) => (v >= 100 ? v.toFixed(1) : v.toFixed(6));
  const common = {
    instrumentId: INSTRUMENT,
    interval: INTERVAL,
    strength: '0.80000000',
    createdAt: isoSeconds(now - 3 * 3600_000),
  };
  const thesisFor = (side) => ({
    trend: {
      exec: side === 'BUY' ? 'BULL' : 'BEAR',
      htf: side === 'BUY' ? 'BULL' : 'BEAR',
    },
    trigger: {
      type: side === 'BUY' ? 'BOS' : 'CHOCH',
      anchor: at(6),
      level: round(base),
    },
    zone: {
      type: side === 'BUY' ? 'ORDER_BLOCK' : 'FVG',
      status: side === 'BUY' ? 'ACTIVE' : 'MITIGATED',
      top: round(base * 1.002),
      bottom: round(base * 0.998),
    },
  });
  const items = [
    {
      ...common,
      id: 9001,
      strategyPublicId: '11111111-1111-1111-1111-111111111111',
      bookPublicId: null,
      sourceName: '趋势 SMC 组合',
      side: 'BUY',
      barTime: at(3),
      payload: { thesis: thesisFor('BUY') },
    },
    // 悬停目标 bar：一条带 thesis 的卖出 + 一条没有 thesis 的买入（同一根 K 线）。
    {
      ...common,
      id: 9002,
      strategyPublicId: '11111111-1111-1111-1111-111111111111',
      bookPublicId: null,
      sourceName: '趋势 SMC 组合',
      side: 'SELL',
      barTime: at(5),
      payload: { thesis: thesisFor('SELL') },
    },
    {
      ...common,
      id: 9003,
      strategyPublicId: '22222222-2222-2222-2222-222222222222',
      bookPublicId: null,
      sourceName: '趋势 SMC 组合',
      side: 'BUY',
      barTime: at(8),
      payload: { thesis: thesisFor('BUY') },
    },
    {
      ...common,
      id: 9004,
      strategyPublicId: '33333333-3333-3333-3333-333333333333',
      bookPublicId: '44444444-4444-4444-4444-444444444444',
      sourceName: '趋势 SMC 组合',
      side: 'SELL',
      barTime: at(12),
      payload: { thesis: thesisFor('SELL') },
    },
    {
      ...common,
      id: 9005,
      strategyPublicId: '55555555-5555-5555-5555-555555555555',
      bookPublicId: null,
      sourceName: '自定义策略 A',
      side: 'BUY',
      barTime: at(5),
      payload: { reason: 'custom_reason_only' },
    },
  ];
  return {
    base,
    items,
    hoverBarTime: at(5),
    hoverLabel: formatShanghai(at(5)),
  };
}

function expectedMirrorRows(fixtures) {
  return fixtures.items
    .map((s) => {
      const sec = Math.floor(Date.parse(s.barTime) / 1000);
      const pos = s.side === 'BUY' ? 'belowBar' : 'aboveBar';
      return `ms:${s.id}|${s.side}|${pos}|${sec}`;
    })
    .sort();
}

// ---------- main ----------
let exitCode = 0;
let conn = null;

async function runScenario() {
  await launchChrome();
  const version = await (await fetch(`http://127.0.0.1:${cdpPort}/json/version`)).json();
  const tab = await (
    await fetch(`http://127.0.0.1:${cdpPort}/json/new?about:blank`, { method: 'PUT' })
  ).json();
  conn = new CDP(tab.webSocketDebuggerUrl);
  await conn.ready;
  await conn.send('Page.enable');
  await conn.send('Runtime.enable');
  await conn.send('Network.enable');
  // idle headless tabs emit no frames; the screencast keeps rAF-driven canvas repaints flowing
  await conn.send('Page.startScreencast', { format: 'jpeg', quality: 30, maxWidth: 640, maxHeight: 400, everyFrame: true });
  conn.on('Page.screencastFrame', (p) => {
    conn.send('Page.screencastFrameAck', { sessionId: p.sessionId }).catch(() => {});
  });
  conn.on('Runtime.exceptionThrown', (p) => {
    const text = p?.exceptionDetails?.exception?.description ?? p?.exceptionDetails?.text ?? 'exception';
    net.exceptions.push({ text: redactText(String(text)).slice(0, 300), ts: Date.now() });
  });

  const requestMeta = new Map();
  conn.on('Network.requestWillBeSent', (p) => {
    const url = p.request?.url ?? '';
    if (url.includes('/api/')) requestMeta.set(p.requestId, { method: p.request.method, url });
    if (url.includes('/api/v1/signals')) {
      net.signalRequests.push({ path: url.replace(/^https?:\/\/[^/]+/, ''), method: p.request.method, ts: Date.now() });
    }
  });
  conn.on('Network.responseReceived', (p) => {
    const meta = requestMeta.get(p.requestId);
    if (!meta) return;
    if (meta.url.includes('/api/v1/signals')) {
      net.signalResponses.push({ path: meta.url.replace(/^https?:\/\/[^/]+/, ''), status: p.response.status, ts: Date.now() });
    }
    if (meta.url.includes('/api/v1/marketdata/candles')) {
      net.pendingBodies.set(p.requestId, { kind: 'candles', url: meta.url, status: p.response.status });
    }
  });
  conn.on('Network.loadingFinished', async (p) => {
    const meta = net.pendingBodies.get(p.requestId);
    if (!meta) return;
    net.pendingBodies.delete(p.requestId);
    try {
      const body = await conn.send('Network.getResponseBody', { requestId: p.requestId });
      const text = body.base64Encoded ? Buffer.from(body.body, 'base64').toString('utf8') : body.body;
      if (meta.kind === 'candles') {
        const parsed = JSON.parse(text);
        if (Array.isArray(parsed?.items) && parsed.items.length > 0) net.candles = parsed.items;
      }
    } catch {
      /* body unavailable — caller reports the missing data */
    }
  });

  // Fetch domain: intercept signals only; other API traffic passes through untouched.
  conn.on('Fetch.requestPaused', async (p) => {
    try {
      if (!p.request.url.includes('/api/v1/signals')) {
        await conn.send('Fetch.continueRequest', { requestId: p.requestId });
        return;
      }
      if (!signalInterceptEnabled || !signalMock) {
        await conn.send('Fetch.continueRequest', { requestId: p.requestId });
        return;
      }
      const body = JSON.stringify(signalMock.body ?? {});
      const headers = [
        { name: 'content-type', value: 'application/json' },
        { name: 'cache-control', value: 'no-store' },
      ];
      await conn.send('Fetch.fulfillRequest', {
        requestId: p.requestId,
        responseCode: signalMock.status,
        responseHeaders: headers,
        body: Buffer.from(body, 'utf8').toString('base64'),
      });
    } catch {
      /* the tab may have navigated away mid-request */
    }
  });
  await conn.send('Fetch.enable', {
    patterns: [{ urlPattern: '*/api/v1/signals*', requestStage: 'Request' }],
  });

  // ---- Phase 0: login through the real UI ----
  startPhase('phase0-login');
  await conn.send('Page.navigate', { url: `${BASE}/login` });
  await waitFor('login form or already signed in', async () => {
    const form = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
    if (form) return 'form';
    const path = await conn.eval('window.location.pathname');
    return typeof path === 'string' && path.startsWith('/markets') ? 'session' : null;
  }, 30000);
  const hadForm = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
  if (hadForm) await loginIfNeeded(conn);
  const loginPath = await conn.eval('window.location.pathname');
  assertOk(
    'UI login redirects into the app',
    hadForm && typeof loginPath === 'string' && loginPath.startsWith('/markets'),
    loginPath,
    'login form submitted -> /markets...',
  );
  await shot(conn, 'phase0-login.png');

  // ---- Phase 1: no mock (local backend has no /api/v1/signals) ----
  startPhase('phase1-no-api');
  signalMock = null;
  const requestBase1 = net.signalRequests.length;
  const responseBase1 = net.signalResponses.length;
  await openTargetPage(conn, 'phase1');
  const ink1 = await ensureChartReady(conn, 'phase1');
  await waitFor('phase1 signals request', async () => {
    if (net.signalRequests.length <= requestBase1) return null;
    return net.signalRequests[net.signalRequests.length - 1];
  }, 30000, (v) => !!v);
  if (net.signalResponses.length > responseBase1) {
    await sleep(300);
  }
  const realStatus = net.signalResponses.length > responseBase1 ? net.signalResponses[net.signalResponses.length - 1].status : null;
  note('signals request status without a mock (expected 404/405 locally)', { status: realStatus });
  const dom1 = await readSignalDom(conn);
  assertOk('page is not crashed (chart stack present)', dom1.stack, dom1.stack, true);
  assertOk('chart canvas still has content', ink1.ink > 1000, ink1.ink, '> 1000 inked pixels');
  assertOk('no signal arrow mirror without a working API', !dom1.mirrorPresent, dom1.mirrorPresent, false);
  assertOk('no thesis container without a working API', !dom1.thesisPresent, dom1.thesisPresent, false);
  assertOk('the page did not throw uncaught exceptions', net.exceptions.length === 0, net.exceptions.slice(0, 3), '[]');
  await shot(conn, 'phase1-no-api.png');

  if (!net.candles) throw new Fatal('candle response was not captured during phase 1');
  const fixtures = buildFixtures(net.candles);
  note('fixture bars are anchored to real closed candles', {
    base: fixtures.base,
    hoverBarTime: fixtures.hoverBarTime,
    barTimes: fixtures.items.map((i) => i.barTime),
  });

  // ---- Phase 2: empty fixture baseline, then populated fixtures (same phase, page reloaded twice) ----
  startPhase('phase2-fixtures');
  signalMock = { status: 200, body: { items: [] } };
  await openTargetPage(conn, 'phase2-empty');
  await installPixelHelpers(conn);
  const requestBase2 = net.signalRequests.length;
  await ensureChartReady(conn, 'phase2-empty');
  await waitFor('phase2-empty signals request', async () => {
    if (net.signalRequests.length <= requestBase2) return null;
    return net.signalRequests[net.signalRequests.length - 1];
  }, 30000, (v) => !!v);
  await sleep(800);
  await forceFrame(conn);
  const emptyDom = await readSignalDom(conn);
  assertOk('empty fixture renders the chart', emptyDom.stack && emptyDom.canvasCount > 0, emptyDom.canvasCount, '> 0 canvases');
  assertOk('empty fixture shows no signal arrows', !emptyDom.mirrorPresent, emptyDom.mirrorPresent, false);
  assertOk('empty fixture shows no thesis container', !emptyDom.thesisPresent, emptyDom.thesisPresent, false);
  const baseline = await storeCanvasBaseline(conn);
  note('canvas baseline stored for the cross-load pixel diff', baseline);
  await shot(conn, 'phase2-empty-fixture.png');

  signalMock = { status: 200, body: { items: fixtures.items } };
  await openTargetPage(conn, 'phase2');
  const requestBase3 = net.signalRequests.length;
  await ensureChartReady(conn, 'phase2');
  await waitFor('phase2 signals request', async () => {
    if (net.signalRequests.length <= requestBase3) return null;
    return net.signalRequests[net.signalRequests.length - 1];
  }, 30000, (v) => !!v);
  const dom3 = await waitFor('phase2 signal mirror', async () => {
    const dom = await readSignalDom(conn);
    return dom.mirrorRows.length > 0 ? dom : null;
  }, 30000);
  const expectedRows = expectedMirrorRows(fixtures);
  const observedRows = [...dom3.mirrorRows].sort();
  assertOk(
    'mirror lists every fixture arrow',
    observedRows.length === expectedRows.length && observedRows.every((row, i) => row === expectedRows[i]),
    observedRows,
    expectedRows,
  );
  const parsedRows = dom3.mirrorRows.map((row) => {
    const [id, side, position, sec] = row.split('|');
    return { id, side, position, sec: Number(sec) };
  });
  const buyRows = parsedRows.filter((r) => r.side === 'BUY');
  const sellRows = parsedRows.filter((r) => r.side === 'SELL');
  assertOk('at least two buy arrows', buyRows.length >= 2, buyRows.length, '>= 2');
  assertOk('at least two sell arrows', sellRows.length >= 2, sellRows.length, '>= 2');
  assertOk('buy arrows sit below the bar', buyRows.every((r) => r.position === 'belowBar'), buyRows.map((r) => r.position), 'all belowBar');
  assertOk('sell arrows sit above the bar', sellRows.every((r) => r.position === 'aboveBar'), sellRows.map((r) => r.position), 'all aboveBar');
  const expectedTimes = new Set(fixtures.items.map((s) => Math.floor(Date.parse(s.barTime) / 1000)));
  assertOk(
    'arrow times equal the fixture barTime seconds',
    parsedRows.every((r) => expectedTimes.has(r.sec)) && parsedRows.length === fixtures.items.length,
    parsedRows.map((r) => r.sec),
    [...expectedTimes],
  );

  // Cross-load pixel diff: empty fixture page (phase 2) vs populated page (phase 3).
  await sleep(600);
  await forceFrame(conn);
  const pixelDiff = await diffAgainstBaseline(conn);
  note('canvas pixel diff vs the empty-fixture page', pixelDiff);
  assertOk('signal arrows change chart canvas pixels', pixelDiff.diff > 0, pixelDiff, 'diff > 0');

  // Hover the bar that carries both a thesis signal and a no-thesis signal.
  const hover = await hoverBarByTime(conn, fixtures.hoverLabel, 'phase2 hover');
  assertOk(
    `mouse hovers the signal bar ${fixtures.hoverLabel} (Asia/Shanghai)`,
    hover.hit,
    { time: hover.time, attempts: hover.attempts, x: hover.x },
    fixtures.hoverLabel,
  );
  const hoverDom = hover.dom;
  assertOk('thesis container appears on a signal bar', hoverDom.thesisPresent, hoverDom.thesisPresent, true);
  const thesisEntry = hoverDom.entries.find((e) => e.id === 'ms:9002');
  const plainEntry = hoverDom.entries.find((e) => e.id === 'ms:9005');
  assertOk('hover lists the thesis signal from the fixture', !!thesisEntry, hoverDom.entries.map((e) => e.id), 'ms:9002');
  assertOk('hover lists the no-thesis signal from the fixture', !!plainEntry, hoverDom.entries.map((e) => e.id), 'ms:9005');
  if (thesisEntry) {
    const keys = thesisEntry.lines.map((l) => l.key);
    assertOk(
      'thesis lines cover trend exec/htf, trigger, zone type and zone status',
      ['trend.exec', 'trend.htf', 'trigger.type', 'zone.type', 'zone.status'].every((k) => keys.includes(k)),
      keys,
      ['trend.exec', 'trend.htf', 'trigger.type', 'zone.type', 'zone.status'],
    );
    assertOk('thesis signal direction is sell', /\bSell\b|卖出/.test(thesisEntry.text) && thesisEntry.side === 'SELL', { side: thesisEntry.side, text: thesisEntry.text }, 'SELL / 卖出');
    assertOk('thesis signal shows its source name', thesisEntry.text.includes('趋势 SMC 组合'), thesisEntry.text, '趋势 SMC 组合');
    assertOk(
      'thesis values are localized (BEAR -> 看跌 / Bearish)',
      /看跌|Bearish/.test(thesisEntry.text),
      thesisEntry.text,
      '看跌 / Bearish',
    );
    assertOk(
      'zone type and status are localized (FVG / MITIGATED)',
      /缺口|FVG/.test(thesisEntry.text) && /已回踩|Mitigated/.test(thesisEntry.text),
      thesisEntry.text,
      '缺口 / 已回踩',
    );
  }
  if (plainEntry) {
    assertOk('no-thesis signal shows only direction and source', plainEntry.lines.length === 0, plainEntry.lines, '[]');
    assertOk('no-thesis direction is buy', /买入|\bBuy\b/.test(plainEntry.text) && plainEntry.side === 'BUY', { side: plainEntry.side, text: plainEntry.text }, 'BUY / 买入');
    assertOk('no-thesis signal shows its source name', plainEntry.text.includes('自定义策略 A'), plainEntry.text, '自定义策略 A');
  }
  await shot(conn, 'phase2-fixtures-hover.png');

  // ---- Phase 3: HTTP 500 ----
  startPhase('phase3-error');
  signalMock = { status: 500, body: { code: 'INTERNAL_ERROR', message: 'e2e forced failure' } };
  await openTargetPage(conn, 'phase3');
  const requestBase4 = net.signalRequests.length;
  const ink4 = await ensureChartReady(conn, 'phase3');
  await waitFor('phase3 signals request', async () => {
    if (net.signalRequests.length <= requestBase4) return null;
    return net.signalRequests[net.signalRequests.length - 1];
  }, 30000, (v) => !!v);
  await sleep(800);
  const dom4 = await readSignalDom(conn);
  assertOk('page is not crashed after HTTP 500', dom4.stack, dom4.stack, true);
  assertOk('HTTP 500 leaves no signal arrows', !dom4.mirrorPresent, dom4.mirrorPresent, false);
  assertOk('HTTP 500 leaves no thesis container', !dom4.thesisPresent, dom4.thesisPresent, false);
  assertOk('chart canvas still has content after HTTP 500', ink4.ink > 1000, ink4.ink, '> 1000 inked pixels');
  assertOk('HTTP 500 does not throw uncaught page exceptions', net.exceptions.length === 0, net.exceptions.slice(0, 3), '[]');
  await shot(conn, 'phase3-error.png');

  return version.Browser;
}

async function main() {
  let browser = null;
  try {
    browser = await runScenario();
  } catch (err) {
    console.error('[fatal]', redactText(err?.stack ?? String(err)).slice(0, 2000));
    if (phase) {
      phase.assertions.push({
        name: '__fatal__',
        pass: false,
        observed: redactText(String(err?.message ?? err)).slice(0, 1000),
      });
    }
  } finally {
    await stopChrome();
    try {
      rmSync(profileDir, { recursive: true, force: true });
    } catch {
      /* best effort */
    }
  }

  const all = phases.flatMap((p) => p.assertions);
  const failed = all.filter((a) => !a.pass);
  const evidence = {
    task: '2026-12-11-001-track-b-round2 / market-signals-e2e',
    generatedAt: new Date().toISOString(),
    base: BASE,
    instrumentId: INSTRUMENT,
    interval: INTERVAL,
    browser: browser ?? null,
    phases: phases.map((p) => ({
      name: p.name,
      startedAt: p.startedAt,
      screenshots: p.screenshots,
      assertions: p.assertions,
    })),
    signalsRequests: net.signalRequests.map((r) => ({ path: r.path, method: r.method })),
    signalsResponses: net.signalResponses,
    exceptions: net.exceptions,
    summary: { total: all.length, passed: all.length - failed.length, failed: failed.length },
  };
  writeEvidenceFile(join(OUT, 'evidence.json'), JSON.stringify(evidence, null, 2));
  console.log(
    `\n[summary] ${evidence.summary.passed}/${evidence.summary.total} assertions passed, ${evidence.summary.failed} failed`,
  );
  exitCode = failed.length === 0 ? 0 : 1;
  process.exit(exitCode);
}

main().catch((err) => {
  console.error('[fatal]', redactText(err?.stack ?? String(err)).slice(0, 2000));
  process.exit(1);
});
