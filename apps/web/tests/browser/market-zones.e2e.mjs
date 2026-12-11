// market-zones.e2e.mjs — black-box browser verification for the market zone panel (B10/B36/B38).
// Node stdlib only. Drives Chrome through the DevTools Protocol: real UI login, real navigation,
// real clicks; the zone API is intercepted with the Fetch domain to feed four deterministic phases.
//
// Usage:
//   CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome \
//     node apps/web/tests/browser/market-zones.e2e.mjs --out <dir>
//
// Env:
//   E2E_BASE       frontend base (default http://127.0.0.1:5173)
//   E2E_EMAIL      login account (default seed account)
//   E2E_PASSWORD   login password (default seed password)
//   E2E_INSTRUMENT instrument id (default BINANCE:SWAP:BTC-USDT)
//   E2E_INTERVAL   interval (default 15m)
//
// Phases (each reloads the page):
//   1. real API            — panel exists, row count == items.length, source badge matches response
//   2. fixtures            — backend source, 4 rows, invalidation prices, countdowns, pixel diff
//   3. HTTP 500            — backend unavailable, retry button, chart canvas still has ink
//   4. empty list          — backend no zones, empty state
//
// Writes <out>/evidence.json plus one screenshot per phase. Exits 0 only when every assertion passed.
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
const profileDir = mkdtempSync(join(tmpdir(), 'tp-market-zones-e2e-'));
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
        // 点击导致导航时旧执行上下文会被销毁：视为「尚未生效」继续轮询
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
  // 聚焦也是可校验的点击：点完 activeElement 必须是目标输入框，否则重试。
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
      `${label}: zone panel or login form (attempt ${attempt})`,
      async () => {
        const panel = await conn.eval(`!!document.querySelector('[data-testid="market-zone-panel"]')`);
        if (panel) return 'panel';
        const login = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
        if (login) return 'login';
        return null;
      },
      60000,
    );
    if (state === 'panel') return;
    await loginIfNeeded(conn);
  }
  throw new Fatal(`${label}: instrument page never rendered`);
}

async function ensureExpanded(conn) {
  const expanded = await conn.eval(
    `document.querySelector('[data-testid="market-zone-toggle"]')?.getAttribute('aria-expanded')`,
  );
  if (expanded === 'true') {
    note('zone panel already expanded (0 clicks)', { aria: 'true' });
    return 0;
  }
  const result = await clickVerified(
    conn,
    `document.querySelector('[data-testid="market-zone-toggle"]')`,
    'zone panel toggle',
    async () => {
      const state = await conn.eval(`(() => {
        const el = document.querySelector('[data-testid="market-zone-toggle"]');
        return {
          aria: el?.getAttribute('aria-expanded') ?? null,
          stored: localStorage.getItem('tradepulse.marketZones.expanded'),
        };
      })()`);
      return { ok: state?.aria === 'true', ...state };
    },
    { verifyTimeoutMs: 3000 },
  );
  // 重试成功不算失败：位置抖动时第 2、3 次点击生效是正常的；3 次都失败已由 clickVerified 抛致命错误。
  note('zone panel expanded', { clicks: result.clicks });
  return result.clicks;
}

const BADGE_ZH = {
  backend: '后端区域',
  'local-loading': '区域加载中',
  'local-empty': '后端无区域',
  'local-error': '后端不可用',
};

async function readZoneDom(conn) {
  return conn.eval(`(() => {
    const testid = (id) => document.querySelector('[data-testid="' + id + '"]');
    const badge = testid('market-zone-source');
    const rows = [...document.querySelectorAll('[data-testid="market-zone-row"]')].map((row) => {
      const text = (id) => row.querySelector('[data-testid="' + id + '"]')?.textContent?.trim() ?? null;
      return {
        zoneId: row.getAttribute('data-zone-id'),
        type: text('market-zone-type'),
        direction: text('market-zone-direction'),
        status: text('market-zone-status'),
        range: text('market-zone-range'),
        anchor: text('market-zone-anchor'),
        countdown: text('market-zone-countdown'),
        invalidation: text('market-zone-invalidation'),
      };
    });
    return {
      panel: !!testid('market-zone-panel'),
      expanded: document.querySelector('[data-testid="market-zone-toggle"]')?.getAttribute('aria-expanded') === 'true',
      source: badge?.getAttribute('data-source') ?? null,
      sourceText: badge?.textContent?.trim() ?? null,
      rows,
      localPreviewVisible: !!testid('market-zone-local-preview'),
      showChecked: testid('market-zone-show')?.querySelector('input')?.checked ?? null,
      retryVisible: !!testid('market-zone-retry'),
      emptyVisible: !!testid('market-zone-empty'),
      emptyText: testid('market-zone-empty')?.textContent?.trim() ?? null,
      chartCanvasCount: document.querySelectorAll('[data-testid="chart-main"] canvas').length,
    };
  })()`);
}

/** 多边形像素快照：每块画布一个 Uint32Array（ABGR），用于两次状态间的差异计数。 */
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

// ---------- network capture ----------
const net = {
  zonesRequests: [],
  zoneResponses: [],
  zoneBodies: [],
  candles: null,
  pendingBodies: new Map(),
};

/** 当前阶段的区域接口响应；null = 放行真实请求。 */
let zoneMock = null;

// ---------- fixtures ----------
function isoSeconds(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function buildFixtures(candles) {
  const bars = candles.slice().sort((a, b) => Date.parse(a.openTime) - Date.parse(b.openTime));
  if (bars.length < 60) throw new Fatal(`not enough candles for fixtures: ${bars.length}`);
  const last = bars[bars.length - 1];
  const base = Number(last.close);
  if (!Number.isFinite(base) || base <= 0) throw new Fatal('last close is not a positive number');
  const anchorAt = (fromEnd) => bars[bars.length - 1 - fromEnd].openTime;
  const confirmAfter = (iso) => isoSeconds(Date.parse(iso) + 15 * 60 * 1000);
  const now = Date.now();
  const round = (v) => (v >= 100 ? v.toFixed(1) : v.toFixed(6));
  const obBottom = base * 0.999;
  const obTop = base * 1.001;
  const fvgBottom = base * 1.0015;
  const fvgTop = base * 1.0035;
  const invBottom = base * 0.9985;
  const invTop = base * 0.9995;
  const swingBottom = base * 0.9975;
  const swingTop = base * 0.9985;
  const common = {
    instrumentId: INSTRUMENT,
    interval: INTERVAL,
    source: 'E2E',
    strength: '0.8',
    meta: {},
    invalidatedAt: null,
    createdAt: isoSeconds(now - 3 * 3600_000),
    updatedAt: isoSeconds(now - 3600_000),
  };
  return {
    base,
    items: [
      {
        ...common,
        publicId: 'e2e-ob-bull',
        zoneType: 'ORDER_BLOCK',
        direction: 'BULL',
        top: round(obTop),
        bottom: round(obBottom),
        anchorTime: anchorAt(40),
        confirmedAt: confirmAfter(anchorAt(40)),
        status: 'ACTIVE',
        expiresAt: isoSeconds(now + 3600_000),
        anchorIndex: 10,
        confirmIndex: 11,
      },
      {
        ...common,
        publicId: 'e2e-fvg-bear',
        zoneType: 'FVG',
        direction: 'BEAR',
        top: round(fvgTop),
        bottom: round(fvgBottom),
        anchorTime: anchorAt(30),
        confirmedAt: confirmAfter(anchorAt(30)),
        status: 'ACTIVE',
        expiresAt: isoSeconds(now + 7200_000),
        anchorIndex: 20,
        confirmIndex: 21,
      },
      {
        ...common,
        publicId: 'e2e-invalidated',
        zoneType: 'SWING',
        direction: 'BULL',
        top: round(invTop),
        bottom: round(invBottom),
        anchorTime: anchorAt(20),
        confirmedAt: confirmAfter(anchorAt(20)),
        status: 'INVALIDATED',
        expiresAt: null,
        anchorIndex: 30,
        confirmIndex: 31,
      },
      {
        ...common,
        publicId: 'e2e-swing-active',
        zoneType: 'SWING',
        direction: 'BULL',
        top: round(swingTop),
        bottom: round(swingBottom),
        anchorTime: anchorAt(10),
        confirmedAt: confirmAfter(anchorAt(10)),
        status: 'ACTIVE',
        expiresAt: null,
        anchorIndex: 40,
        confirmIndex: 41,
      },
    ],
  };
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

  const requestMeta = new Map();
  conn.on('Network.requestWillBeSent', (p) => {
    const url = p.request?.url ?? '';
    if (url.includes('/api/')) requestMeta.set(p.requestId, { method: p.request.method, url });
  });
  conn.on('Network.responseReceived', (p) => {
    const meta = requestMeta.get(p.requestId);
    if (!meta) return;
    if (meta.url.includes('/api/v1/zones')) {
      net.zoneResponses.push({ url: meta.url, status: p.response.status, ts: Date.now() });
      net.pendingBodies.set(p.requestId, { kind: 'zones', url: meta.url, status: p.response.status });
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
      } else if (meta.kind === 'zones') {
        net.zoneBodies.push(text);
      }
    } catch {
      /* body unavailable — caller reports the missing data */
    }
  });

  // Fetch domain: intercept every zone request; continue it unless the current phase mocks it.
  conn.on('Fetch.requestPaused', async (p) => {
    try {
      if (!p.request.url.includes('/api/v1/zones')) {
        await conn.send('Fetch.continueRequest', { requestId: p.requestId });
        return;
      }
      net.zonesRequests.push({ url: p.request.url, ts: Date.now() });
      if (!zoneMock) {
        await conn.send('Fetch.continueRequest', { requestId: p.requestId });
        return;
      }
      const body = JSON.stringify(zoneMock.body ?? {});
      const headers = [
        { name: 'content-type', value: 'application/json' },
        { name: 'cache-control', value: 'no-store' },
      ];
      await conn.send('Fetch.fulfillRequest', {
        requestId: p.requestId,
        responseCode: zoneMock.status,
        responseHeaders: headers,
        body: Buffer.from(body, 'utf8').toString('base64'),
      });
    } catch {
      /* the tab may have navigated away mid-request */
    }
  });
  await conn.send('Fetch.enable', {
    patterns: [{ urlPattern: '*/api/v1/zones*', requestStage: 'Request' }],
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

  // ---- Phase 1: real API ----
  startPhase('phase1-real-api');
  zoneMock = null;
  const responseBase = net.zoneResponses.length;
  const bodyBase = net.zoneBodies.length;
  await openTargetPage(conn, 'phase1');
  await ensureExpanded(conn);
  await waitFor('real zone response', async () => {
    if (net.zoneResponses.length <= responseBase) return null;
    if (net.zoneBodies.length <= bodyBase) return null;
    return net.zoneResponses[net.zoneResponses.length - 1];
  }, 30000);
  const realResponse = net.zoneResponses[net.zoneResponses.length - 1];
  const dom1 = await waitFor('phase1 zone rows settle', async () => {
    const dom = await readZoneDom(conn);
    return dom.source && dom.source !== 'local-loading' ? dom : null;
  }, 20000);
  assertOk('real API request returned HTTP 200', realResponse.status === 200, realResponse.status, 200);
  let realItems = [];
  let realParseError = null;
  try {
    const zonesRes = await fetchRealZones();
    realItems = zonesRes.items;
  } catch (err) {
    realParseError = redactText(String(err));
  }
  if (realParseError) {
    assertOk('real zone response body is readable', false, realParseError, 'JSON with items[]');
  } else {
    assertOk('real zone response body is readable', true, `${realItems.length} items`, 'JSON with items[]');
  }
  const expectedSource1 = expectedRealSource(realItems, Date.now());
  assertOk('zone panel exists', dom1.panel, dom1.panel, true);
  assertOk('zone panel is expanded', dom1.expanded, dom1.expanded, true);
  assertOk('zone row count equals real response items', dom1.rows.length === realItems.length, dom1.rows.length, realItems.length);
  assertOk('source badge matches real response', dom1.source === expectedSource1, dom1.source, expectedSource1);
  assertOk('source badge text matches the source', dom1.sourceText === BADGE_ZH[expectedSource1], dom1.sourceText, BADGE_ZH[expectedSource1]);
  await shot(conn, 'phase1-real-api.png');

  if (!net.candles) throw new Fatal('candle response was not captured during phase 1');
  const fixtures = buildFixtures(net.candles);
  note('fixture prices are anchored to the latest candle', { base: fixtures.base, anchorTimes: fixtures.items.map((i) => i.anchorTime) });

  // ---- Phase 2: fixture zones ----
  startPhase('phase2-fixtures');
  zoneMock = { status: 200, body: { items: fixtures.items, page: 0, size: 200, total: fixtures.items.length } };
  await openTargetPage(conn, 'phase2');
  await ensureExpanded(conn);
  const dom2 = await waitFor('phase2 fixture rows', async () => {
    const dom = await readZoneDom(conn);
    return dom.rows.length === 4 ? dom : null;
  }, 20000);
  const byId = new Map(dom2.rows.map((r) => [r.zoneId, r]));
  const ob = byId.get('e2e-ob-bull');
  const fvg = byId.get('e2e-fvg-bear');
  const swing = byId.get('e2e-swing-active');
  const invalidated = byId.get('e2e-invalidated');
  assertOk('source badge is backend', dom2.source === 'backend', dom2.source, 'backend');
  assertOk('source badge text is 后端区域', dom2.sourceText === BADGE_ZH.backend, dom2.sourceText, BADGE_ZH.backend);
  assertOk('row count is 4', dom2.rows.length === 4, dom2.rows.length, 4);
  assertOk('bullish order block row rendered', !!ob, !!ob, true);
  assertOk('bearish FVG row rendered', !!fvg, !!fvg, true);
  assertOk('active swing row rendered', !!swing, !!swing, true);
  assertOk('invalidated zone row rendered', !!invalidated, !!invalidated, true);
  if (ob) {
    assertOk('order block type label', ob.type === '订单块', ob.type, '订单块');
    assertOk('order block direction label', ob.direction === '看涨', ob.direction, '看涨');
    assertOk('order block status label', ob.status === '有效', ob.status, '有效');
  }
  if (fvg) {
    assertOk('FVG type label', fvg.type === '缺口', fvg.type, '缺口');
    assertOk('FVG direction label', fvg.direction === '看跌', fvg.direction, '看跌');
  }
  if (invalidated) assertOk('invalidated status label', invalidated.status === '已失效', invalidated.status, '已失效');
  // 失效价：看涨取 bottom、看跌取 top（与页面同一个 toLocaleString 口径）
  const expectedInvalidation = await conn.eval(`(() => {
    const fmt = (v) => Number(v).toLocaleString(undefined, { maximumFractionDigits: 8 });
    return {
      ob: fmt(${JSON.stringify(fixtures.items[0].bottom)}),
      fvg: fmt(${JSON.stringify(fixtures.items[1].top)}),
      obRange: fmt(${JSON.stringify(fixtures.items[0].bottom)}) + ' – ' + fmt(${JSON.stringify(fixtures.items[0].top)}),
    };
  })()`);
  assertOk('bullish order block invalidation equals bottom', ob?.invalidation === expectedInvalidation.ob, ob?.invalidation, expectedInvalidation.ob);
  assertOk('bearish FVG invalidation equals top', fvg?.invalidation === expectedInvalidation.fvg, fvg?.invalidation, expectedInvalidation.fvg);
  assertOk('order block price range text', ob?.range === expectedInvalidation.obRange, ob?.range, expectedInvalidation.obRange);
  assertOk('order block shows a remaining countdown (not 无有效期)', !!ob && ob.countdown !== '无有效期' && /\d/.test(ob.countdown), ob?.countdown, 'digits with time units');
  assertOk('order block anchor time rendered', !!ob && !!ob.anchor && ob.anchor !== '—', ob?.anchor, 'localized datetime');
  assertOk('swing with empty expiresAt shows 无有效期', swing?.countdown === '无有效期', swing?.countdown, '无有效期');
  assertOk('local preview switch appears for backend source', dom2.localPreviewVisible, dom2.localPreviewVisible, true);
  await shot(conn, 'phase2-fixtures.png');

  // Pixel evidence: show zones → hide zones → compare canvas bitmaps.
  await installPixelHelpers(conn);
  await conn.eval(`document.querySelector('[data-testid="chart-stack"]')?.scrollIntoView({ block: 'center', behavior: 'instant' })`);
  await forceFrame(conn);
  await sleep(1800);
  await forceFrame(conn);
  await conn.eval('window.__tzOnSnapshot = window.__tzCapture()');
  const onInk = await countChartInk(conn);
  note('chart canvases captured with zones on', onInk);

  const showBefore = await conn.eval(`document.querySelector('[data-testid="market-zone-show"] input')?.checked`);
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="market-zone-show"]')`,
    'show zones switch off',
    async () => {
      const checked = await conn.eval(`document.querySelector('[data-testid="market-zone-show"] input')?.checked ?? null`);
      return { ok: checked === !showBefore, checked };
    },
  );
  await conn.eval(`document.querySelector('[data-testid="chart-stack"]')?.scrollIntoView({ block: 'center', behavior: 'instant' })`);
  await forceFrame(conn);
  await sleep(1200);
  await forceFrame(conn);
  await conn.eval('window.__tzOffSnapshot = window.__tzCapture()');
  const pixelDiff = await conn.eval('window.__tzCountDiff(window.__tzOnSnapshot, window.__tzOffSnapshot)');
  note('canvas bitmap diff between zones-on and zones-off', pixelDiff);
  assertOk('hiding backend zones changes chart canvas pixels', pixelDiff.diff > 0, pixelDiff, 'diff > 0');

  // Toggle back on so the page is left in the normal state.
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="market-zone-show"]')`,
    'show zones switch on',
    async () => {
      const checked = await conn.eval(`document.querySelector('[data-testid="market-zone-show"] input')?.checked ?? null`);
      return { ok: checked === showBefore, checked };
    },
  );
  await conn.eval(`document.querySelector('[data-testid="chart-stack"]')?.scrollIntoView({ block: 'center', behavior: 'instant' })`);
  await forceFrame(conn);
  await shot(conn, 'phase2-fixtures-zones-on.png');

  // ---- Phase 3: HTTP 500 ----
  startPhase('phase3-error');
  zoneMock = { status: 500, body: { code: 'INTERNAL_ERROR', message: 'e2e forced failure' } };
  await openTargetPage(conn, 'phase3');
  await ensureExpanded(conn);
  const dom3 = await waitFor('phase3 error state', async () => {
    const dom = await readZoneDom(conn);
    return dom.source === 'local-error' ? dom : null;
  }, 20000);
  assertOk('source badge is backend unavailable', dom3.source === 'local-error', dom3.source, 'local-error');
  assertOk('source badge text is 后端不可用', dom3.sourceText === BADGE_ZH['local-error'], dom3.sourceText, BADGE_ZH['local-error']);
  assertOk('retry button appears', dom3.retryVisible, dom3.retryVisible, true);
  const ink3 = await countChartInk(conn);
  assertOk('chart canvas still has content', ink3.ink > 1000, ink3.ink, '> 1000 inked pixels');
  await shot(conn, 'phase3-error.png');

  // ---- Phase 4: empty list ----
  startPhase('phase4-empty');
  zoneMock = { status: 200, body: { items: [], page: 0, size: 200, total: 0 } };
  await openTargetPage(conn, 'phase4');
  await ensureExpanded(conn);
  const dom4 = await waitFor('phase4 empty state', async () => {
    const dom = await readZoneDom(conn);
    return dom.source === 'local-empty' ? dom : null;
  }, 20000);
  assertOk('source badge is backend no zones', dom4.source === 'local-empty', dom4.source, 'local-empty');
  assertOk('source badge text is 后端无区域', dom4.sourceText === BADGE_ZH['local-empty'], dom4.sourceText, BADGE_ZH['local-empty']);
  assertOk('empty state appears', dom4.emptyVisible, dom4.emptyVisible, true);
  assertOk('empty state text is non-empty', !!dom4.emptyText, dom4.emptyText, 'non-empty text');
  assertOk('no zone rows in the empty state', dom4.rows.length === 0, dom4.rows.length, 0);
  await shot(conn, 'phase4-empty.png');

  return version.Browser;
}

/** 真实区域响应体：来自 Network 域捕获的最后一个 200 响应（页面鉴权头不落盘）。 */
async function fetchRealZones() {
  if (net.zoneBodies.length === 0) {
    throw new Error('zone response body was not captured');
  }
  return JSON.parse(net.zoneBodies[net.zoneBodies.length - 1]);
}

function expectedRealSource(items, nowMs) {
  const live = items.some((zone) => {
    const status = zone.status;
    if (!['ACTIVE', 'MITIGATED', 'PROVISIONAL'].includes(status)) return false;
    if (zone.expiresAt && Date.parse(zone.expiresAt) <= nowMs) return false;
    const top = Number(zone.top);
    const bottom = Number(zone.bottom);
    if (!(Number.isFinite(top) && Number.isFinite(bottom) && top > 0 && bottom > 0 && top > bottom)) return false;
    return Number.isFinite(Date.parse(zone.anchorTime));
  });
  return live ? 'backend' : 'local-empty';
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
    task: '2026-12-11-001-track-b-round1 / market-zones-e2e',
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
    zonesRequests: net.zonesRequests.map((r) => ({ path: r.url.replace(/^https?:\/\/[^/]+/, '') })),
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
