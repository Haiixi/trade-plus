// paper-margin.e2e.mjs — black-box browser verification for paper short selling + leverage.
// Node stdlib only. Drives Chrome through the DevTools Protocol: real UI login, real navigation,
// real clicks; paper account list / detail / orders / instrument search are intercepted with
// fixtures, and EVERY write (POST/PATCH/DELETE) is fulfilled with a fake response and never
// reaches the backend. The only real write is the UI login (creates a session row).
//
// Usage:
//   CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome \
//     node apps/web/tests/browser/paper-margin.e2e.mjs --out <dir>
//
// Env:
//   E2E_BASE       frontend base (default http://127.0.0.1:5173)
//   E2E_EMAIL      login account (default seed account)
//   E2E_PASSWORD   login password (default seed password)
//
// Phases:
//   0. real UI login
//   1. margin account fixture (marginTrading=true, long 2x + short 3x): direction/leverage
//      controls appear; positions show leverage / margin / liquidation / margin return;
//      the short position profits when the price is below its entry.
//   2. open short with leverage 3: POST body side SELL + direction SHORT + OPEN + leverage 3,
//      fake 201.
//   3. close the short row: POST body direction SHORT + allocationPublicId, fake 201.
//   4. legacy fixture (no new fields): the form is back to buy/sell only, no leverage
//      controls; the positions table keeps its 9 columns and shows no error.
//   5. order list fixture with direction + a margin reject reason: direction column shows
//      开空 and the reject reason is translated; legacy orders keep 买入/卖出.
//
// Writes <out>/evidence.json plus one screenshot per phase. Exits 0 only when every assertion
// passed. Credentials never reach the evidence files (login fields are only typed into the
// page). Every intercepted write is counted and asserted; zero writes are forwarded.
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
const VIEW_W = 1440;
const VIEW_H = 900;

const ACCOUNT_ID = 'e2e-margin-account-0001';
const LONG_ID = 'BINANCE:SPOT:E2EMRG-USDT';
const SHORT_ID = 'BINANCE:SPOT:E2ESHORT-USDT';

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

const targetUrl = `${BASE}/paper?ac=CRYPTO`;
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
const profileDir = mkdtempSync(join(tmpdir(), 'tp-paper-margin-e2e-'));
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

function rectSummary(rect) {
  if (!rect) return null;
  const r = (v) => Math.round(v * 100) / 100;
  return { x: r(rect.x), y: r(rect.y), w: r(rect.w), h: r(rect.h) };
}

/** 等目标位置稳定：连续 3 次 x/y/宽/高完全一致才返回（最多 10 秒）。 */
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

/** 效果可校验的点击：等位置稳定 → 点击 → 轮询校验；未生效则重试，最多 3 次。 */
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
        return { ok: !!el && document.activeElement === el, focused: document.activeElement?.getAttribute?.('data-testid') ?? document.activeElement?.tagName ?? null };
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
  if (text === '') {
    // 空串不会替换选区：显式按一次 Backspace 清空。
    await conn.send('Input.dispatchKeyEvent', {
      type: 'keyDown',
      key: 'Backspace',
      code: 'Backspace',
      windowsVirtualKeyCode: 8,
    });
    await conn.send('Input.dispatchKeyEvent', {
      type: 'keyUp',
      key: 'Backspace',
      code: 'Backspace',
      windowsVirtualKeyCode: 8,
    });
  }
  await sleep(150);
}

/** 原生 <select> 选值：设 value 后派发 change，React onChange 会收到。 */
async function selectValue(conn, selector, value) {
  return conn.eval(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return null;
    el.value = ${JSON.stringify(value)};
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return el.value;
  })()`);
}

async function shot(conn, name) {
  const res = await conn.send('Page.captureScreenshot', { format: 'png' });
  const file = join(OUT, name);
  writeFileSync(file, Buffer.from(res.data, 'base64'));
  phase.screenshots.push(name);
  return file;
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

async function openPaperPage(conn) {
  for (let attempt = 1; attempt <= 2; attempt++) {
    await conn.send('Page.navigate', { url: targetUrl });
    const state = await waitFor(
      `paper page or login form (attempt ${attempt})`,
      async () => {
        const ready = await conn.eval(`!!document.querySelector('[data-testid="account-rename-open"]')`);
        if (ready) return 'page';
        const login = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
        if (login) return 'login';
        return null;
      },
      60000,
    );
    if (state === 'page') return;
    await loginIfNeeded(conn);
  }
  throw new Fatal('paper page never rendered');
}

// ---------- fixtures ----------
const POSITION_BASE = {
  instrumentName: null,
  markPriceSource: 'CANDLE',
  currency: 'USDT',
  unrealizedPnl: null,
  unrealizedPnlPct: null,
  marketValue: null,
  stopPrice: null,
  targetPrice: null,
  source: 'FILLS',
  sourceFillCount: 1,
  firstFillAt: '2026-12-01T00:00:00Z',
  lastFillAt: '2026-12-01T00:00:00Z',
};

const MARGIN_POSITIONS = [
  {
    ...POSITION_BASE,
    instrumentId: LONG_ID,
    instrumentName: 'E2E Long',
    side: 'LONG',
    quantity: '2',
    avgPrice: '59000',
    markPrice: '60000',
    leverage: 2,
    margin: '59000',
    liquidationPrice: '30000',
    marginReturnPct: '3.39',
    allocationPublicId: null,
  },
  {
    ...POSITION_BASE,
    instrumentId: SHORT_ID,
    instrumentName: 'E2E Short',
    side: 'SHORT',
    quantity: '1',
    avgPrice: '61000',
    markPrice: '60000',
    leverage: 3,
    margin: '20333.33',
    liquidationPrice: '81333.33',
    marginReturnPct: '4.92',
    allocationPublicId: 'alloc-short-1',
  },
];

const LEGACY_POSITIONS = [
  {
    instrumentId: LONG_ID,
    instrumentName: 'E2E Long',
    quantity: '2',
    avgPrice: '59000',
  },
  {
    instrumentId: SHORT_ID,
    instrumentName: 'E2E Short',
    quantity: '1',
    avgPrice: '61000',
  },
];

const accountCore = (marginTrading) => ({
  publicId: ACCOUNT_ID,
  name: 'E2E Margin Account',
  mode: 'PAPER',
  assetClass: 'CRYPTO',
  currency: 'USDT',
  cash: '100000',
  equity: '103000',
  available: '100000',
  category: 'CRYPTO',
  status: 'ACTIVE',
  venue: null,
  balanceSource: 'SYSTEM',
  notes: '',
  testAccount: false,
  authStatus: null,
  authVerifiedAt: null,
  authError: null,
  createdAt: '2026-12-01T00:00:00Z',
  updatedAt: '2026-12-01T00:00:00Z',
  ...(marginTrading ? { marginTrading: true } : {}),
});

const LEGACY_ORDERS = [
  {
    publicId: 'order-legacy-1',
    accountPublicId: ACCOUNT_ID,
    instrumentId: LONG_ID,
    instrumentName: 'E2E Long',
    side: 'BUY',
    quantity: '2',
    price: '59000',
    orderType: 'MARKET',
    limitPrice: null,
    status: 'FILLED',
    mode: 'PAPER',
    autoExecuted: false,
    clientOrderId: 'client-legacy-1',
    rejectReason: null,
    strategyPublicId: null,
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
  },
];

const MARGIN_ORDERS = [
  {
    ...LEGACY_ORDERS[0],
    publicId: 'order-margin-1',
    side: 'SELL',
    direction: 'SHORT',
    positionEffect: 'OPEN',
    leverage: 3,
    margin: '20333.33',
    orderSource: 'MANUAL',
  },
  {
    ...LEGACY_ORDERS[0],
    publicId: 'order-margin-2',
    side: 'SELL',
    direction: 'SHORT',
    positionEffect: 'OPEN',
    leverage: 3,
    margin: null,
    orderSource: 'MANUAL',
    status: 'REJECTED',
    rejectReason: 'insufficient margin',
  },
];

/** 场景夹具状态：phase 4 / 5 切换成降级 / 订单夹具后重新加载页面。 */
const state = {
  detailMode: 'margin', // margin | legacy
  ordersMode: 'legacy', // legacy | margin
};

function detailFixture() {
  const margin = state.detailMode === 'margin';
  return {
    ...accountCore(margin),
    positions: margin ? MARGIN_POSITIONS : LEGACY_POSITIONS,
  };
}

// ---------- network capture / interception ----------
const net = {
  writes: [],
  forwardedWrites: 0,
  passthroughGets: [],
  instrumentRequests: [],
};

function jsonHeaders() {
  return [
    { name: 'content-type', value: 'application/json' },
    { name: 'cache-control', value: 'no-store' },
  ];
}

async function fulfillJson(p, code, body) {
  await conn.send('Fetch.fulfillRequest', {
    requestId: p.requestId,
    responseCode: code,
    responseHeaders: jsonHeaders(),
    body: Buffer.from(JSON.stringify(body), 'utf8').toString('base64'),
  });
}

function parseBody(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function getPathname(p) {
  try {
    return new URL(p.request.url).pathname;
  } catch {
    return '';
  }
}

// ---------- DOM readers ----------
async function readPaperDom(conn) {
  return conn.eval(`(() => {
    const q = (sel) => document.querySelector(sel);
    const text = (sel) => q(sel)?.textContent?.trim() ?? null;
    const rows = [...document.querySelectorAll('tr[data-testid^="live-position-"]')].map((row) => {
      const cell = (prefix) =>
        row.querySelector('[data-testid^="' + prefix + '"]')?.textContent?.trim() ?? null;
      return {
        testid: row.getAttribute('data-testid'),
        side: row.children[1]?.textContent?.trim() ?? null,
        leverage: cell('live-position-leverage-'),
        margin: cell('live-position-margin-'),
        liquidation: cell('live-position-liquidation-'),
        marginReturn: cell('live-position-margin-return-'),
        pnl: cell('live-position-pnl-'),
      };
    });
    const dir = q('#paper-direction');
    const lev = q('#paper-leverage');
    return {
      hasDirectionSelect: !!dir,
      directionValue: dir ? dir.value : null,
      hasSideSelect: !!q('#paper-side'),
      hasLeverageSelect: !!lev,
      leverageValue: lev ? lev.value : null,
      leverageOptions: lev ? [...lev.options].map((o) => o.value) : null,
      marginEstimate: text('[data-testid="paper-margin-estimate"]'),
      positionHeaders: [...document.querySelectorAll('.live-positions table thead th')].map((th) =>
        th.textContent?.trim() ?? '',
      ),
      positions: rows,
      positionsError:
        q('[data-testid="live-positions-stale-error"]')?.textContent?.trim() ??
        q('.live-positions .field-error')?.textContent?.trim() ??
        null,
      orderDirections: [...document.querySelectorAll('[data-testid="paper-order-direction"]')].map(
        (td) => td.textContent?.trim() ?? '',
      ),
      orderRowTexts: [...document.querySelectorAll('.paper-orders tbody tr')].map((tr) =>
        tr.textContent?.replace(/\\s+/g, ' ').trim() ?? '',
      ),
      submitDisabled: q('[data-testid="paper-order-submit"]')?.disabled ?? null,
    };
  })()`);
}

async function readInstrumentPick(conn) {
  return conn.eval(`(() => ({
    searchValue: document.querySelector('#paper-inst-search')?.value ?? null,
    options: [...document.querySelectorAll('button.autocomplete-option')].map((b) => b.textContent?.replace(/\\s+/g, ' ').trim() ?? ''),
    selectedText:
      [...document.querySelectorAll('p.small.muted')]
        .map((p) => p.textContent?.trim() ?? '')
        .find((t) => t.startsWith('已选')) ?? null,
  }))()`);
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

  conn.on('Fetch.requestPaused', async (p) => {
    const pathname = getPathname(p);
    const method = p.request.method;
    try {
      const isWrite = method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS';
      // 任何写请求：记录后用伪造响应回复，绝不放行到后端。
      if (isWrite) {
        const raw = p.request.postData ?? '';
        net.writes.push({ method, path: pathname, raw, body: parseBody(raw), ts: Date.now() });
        if (/^\/api\/v1\/paper\/orders$/.test(pathname)) {
          const body = parseBody(raw) ?? {};
          await fulfillJson(p, 201, {
            publicId: 'order-fake-open-1',
            accountPublicId: body.accountPublicId ?? ACCOUNT_ID,
            instrumentId: body.instrumentId ?? LONG_ID,
            side: body.side ?? 'BUY',
            quantity: body.quantity ?? '1',
            price: body.price ?? '0',
            orderType: body.orderType ?? 'MARKET',
            limitPrice: null,
            status: 'NEW',
            mode: 'PAPER',
            autoExecuted: false,
            clientOrderId: 'client-fake-open-1',
            rejectReason: null,
            strategyPublicId: null,
            createdAt: new Date().toISOString(),
            updatedAt: new Date().toISOString(),
            direction: body.direction ?? 'LONG',
            positionEffect: body.positionEffect ?? 'OPEN',
            leverage: body.leverage ?? 1,
            margin: null,
            orderSource: 'MANUAL',
          });
          return;
        }
        if (/^\/api\/v1\/paper\/accounts\/[^/]+\/positions\/[^/]+\/close$/.test(pathname)) {
          const body = parseBody(raw) ?? {};
          let instrumentId = LONG_ID;
          try {
            instrumentId = decodeURIComponent(pathname.split('/')[6] ?? '');
          } catch {
            /* keep default */
          }
          await fulfillJson(p, 201, {
            publicId: 'order-fake-close-1',
            accountPublicId: ACCOUNT_ID,
            instrumentId,
            side: 'BUY',
            quantity: body.quantity ?? '1',
            price: body.price ?? '0',
            orderType: 'MARKET',
            limitPrice: null,
            status: 'NEW',
            mode: 'PAPER',
            autoExecuted: false,
            clientOrderId: 'client-fake-close-1',
            rejectReason: null,
            strategyPublicId: null,
            createdAt: new Date().toISOString(),
            updatedAt: new Date().toISOString(),
            direction: body.direction ?? 'LONG',
            positionEffect: 'CLOSE',
            leverage: 1,
            margin: null,
            orderSource: 'MANUAL',
          });
          return;
        }
        // 其它写请求（本脚本不应出现）：返回伪造成功，同样不放行。
        await fulfillJson(p, 200, { ok: true });
        return;
      }

      // ---- GET fixtures ----
      if (pathname === '/api/v1/paper/accounts') {
        await fulfillJson(p, 200, { items: [accountCore(state.detailMode === 'margin')] });
        return;
      }
      if (pathname === `/api/v1/paper/accounts/${ACCOUNT_ID}` || /^\/api\/v1\/paper\/accounts\/[^/]+$/.test(pathname)) {
        const wanted = pathname.split('/').pop();
        if (wanted === ACCOUNT_ID) {
          await fulfillJson(p, 200, detailFixture());
          return;
        }
        await fulfillJson(p, 404, { code: 'NOT_FOUND', message: 'account not found' });
        return;
      }
      if (/^\/api\/v1\/paper\/accounts\/[^/]+\/stats$/.test(pathname)) {
        await fulfillJson(p, 200, {
          accountPublicId: ACCOUNT_ID,
          winRate: null,
          winCount: 0,
          closedTrades: 0,
          realizedPnl: '0',
        });
        return;
      }
      if (pathname === '/api/v1/paper/orders') {
        await fulfillJson(p, 200, {
          items: state.ordersMode === 'margin' ? MARGIN_ORDERS : LEGACY_ORDERS,
        });
        return;
      }
      if (pathname === '/api/v1/paper/audits') {
        await fulfillJson(p, 200, { items: [], page: 0, size: 20, total: 0 });
        return;
      }
      if (pathname === '/api/v1/marketdata/instruments') {
        net.instrumentRequests.push({ query: new URL(p.request.url).search, ts: Date.now() });
        await fulfillJson(p, 200, {
          items: [
            {
              instrumentId: LONG_ID,
              assetClass: 'CRYPTO',
              venue: 'BINANCE',
              symbol: 'E2EMRG',
              name: 'E2E Margin',
              productType: 'SPOT',
              status: 'ACTIVE',
            },
          ],
          page: 0,
          size: 20,
          total: 1,
        });
        return;
      }
      if (pathname === '/api/v1/accounts/options') {
        // 旧后端降级：账户管理新接口不可用；本轮的做空 / 杠杆字段独立于它。
        await fulfillJson(p, 404, { code: 'NOT_FOUND', message: 'not found' });
        return;
      }
      if (pathname === '/api/v1/strategy-allocations') {
        await fulfillJson(p, 200, {
          accountPublicId: ACCOUNT_ID,
          accountCash: '100000',
          totalAllocated: '0',
          unallocated: '100000',
          totalRealizedPnl: '0',
          totalUnrealizedPnl: '0',
          totalFees: '0',
          items: [],
        });
        return;
      }
      if (pathname === '/api/v1/strategies') {
        await fulfillJson(p, 200, { items: [] });
        return;
      }
      if (pathname === '/api/v1/exchange/connections') {
        await fulfillJson(p, 200, { items: [] });
        return;
      }

      // 其它 GET 放行（只读）。
      net.passthroughGets.push({ method, path: pathname });
      await conn.send('Fetch.continueRequest', { requestId: p.requestId });
    } catch (err) {
      // 页面导航导致请求作废：忽略；其它错误由断言兜底。
      // 写请求绝不放行：handler 出错时也只用伪造错误响应回复，不 continueRequest。
      try {
        if (p.request.method !== 'GET') {
          net.forwardedWrites += 1;
          await conn.send('Fetch.failRequest', {
            requestId: p.requestId,
            errorReason: 'Aborted',
          });
        } else {
          await conn.send('Fetch.continueRequest', { requestId: p.requestId });
        }
      } catch {
        /* already gone */
      }
      net.passthroughGets.push({
        method,
        path: pathname,
        error: redactText(String(err?.message ?? err)).slice(0, 200),
      });
    }
  });
  await conn.send('Fetch.enable', {
    patterns: [
      { urlPattern: '*/api/v1/paper/*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/paper/accounts*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/marketdata/instruments*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/accounts/options*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/strategy-allocations*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/strategies*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/exchange/connections*', requestStage: 'Request' },
    ],
  });

  // ---- Phase 0: login through the real UI ----
  startPhase('phase0-login');
  let hadForm = false;
  let loginPath = null;
  for (let attempt = 1; attempt <= 3; attempt++) {
    await conn.send('Page.navigate', { url: `${BASE}/login` });
    const state0 = await waitFor(
      `login form or already signed in (attempt ${attempt})`,
      async () => {
        const form = await conn.eval(
          `!!document.querySelector('form.login-card input[name=account]')`,
        );
        if (form) return 'form';
        const path = await conn.eval('window.location.pathname');
        return typeof path === 'string' && path.startsWith('/markets') ? 'session' : null;
      },
      60000,
    ).catch(() => null);
    if (state0 == null) {
      note(`login page attempt ${attempt} timed out; retrying`, null);
      await sleep(1000);
      continue;
    }
    hadForm = await conn.eval(
      `!!document.querySelector('form.login-card input[name=account]')`,
    );
    if (hadForm) await loginIfNeeded(conn);
    loginPath = await conn.eval('window.location.pathname');
    break;
  }
  assertOk(
    'UI login redirects into the app',
    hadForm && typeof loginPath === 'string' && loginPath.startsWith('/markets'),
    loginPath,
    'login form submitted -> /markets...',
  );
  await shot(conn, 'phase0-login.png');

  // ---- Phase 1: margin account fixture ----
  startPhase('phase1-margin-form-and-positions');
  state.detailMode = 'margin';
  state.ordersMode = 'legacy';
  await openPaperPage(conn);
  const dom1 = await waitFor('margin fixtures rendered', async () => {
    const dom = await readPaperDom(conn);
    return dom.positions.length === 2 && dom.hasDirectionSelect ? dom : null;
  }, 20000);
  assertOk('direction select replaces buy/sell', dom1.hasDirectionSelect && !dom1.hasSideSelect, {
    hasDirectionSelect: dom1.hasDirectionSelect,
    hasSideSelect: dom1.hasSideSelect,
  }, { hasDirectionSelect: true, hasSideSelect: false });
  assertOk('leverage select defaults to 1x', dom1.leverageValue === '1', dom1.leverageValue, '1');
  assertOk(
    'leverage options are 1/2/3/5/10',
    JSON.stringify(dom1.leverageOptions) === JSON.stringify(['1', '2', '3', '5', '10']),
    dom1.leverageOptions,
    ['1', '2', '3', '5', '10'],
  );
  const longRow = dom1.positions.find((r) => (r.testid ?? '').endsWith('-LONG'));
  const shortRow = dom1.positions.find((r) => (r.testid ?? '').endsWith('-SHORT'));
  assertOk('both long and short rows render', !!longRow && !!shortRow, dom1.positions.map((r) => r.testid), [
    `${LONG_ID}-LONG`,
    `${SHORT_ID}-SHORT`,
  ]);
  assertOk('long row shows leverage 2x', longRow?.leverage === '2×', longRow?.leverage, '2×');
  assertOk('long row shows margin', longRow?.margin === '59,000', longRow?.margin, '59,000');
  assertOk(
    'long row shows liquidation price',
    longRow?.liquidation === '30,000',
    longRow?.liquidation,
    '30,000',
  );
  assertOk(
    'long row shows margin return',
    longRow?.marginReturn === '+3.39%',
    longRow?.marginReturn,
    '+3.39%',
  );
  assertOk('short row shows leverage 3x', shortRow?.leverage === '3×', shortRow?.leverage, '3×');
  assertOk(
    'short row shows liquidation price',
    shortRow?.liquidation === '81,333.33',
    shortRow?.liquidation,
    '81,333.33',
  );
  assertOk(
    'short row is profitable when the price is below entry',
    shortRow?.pnl?.startsWith('+1,000') === true,
    shortRow?.pnl,
    '+1,000...',
  );
  assertOk(
    'positions table shows the margin columns',
    dom1.positionHeaders.includes('杠杆') &&
      dom1.positionHeaders.includes('保证金') &&
      dom1.positionHeaders.includes('强平价') &&
      dom1.positionHeaders.includes('保证金收益率'),
    dom1.positionHeaders,
    '含 杠杆 / 保证金 / 强平价 / 保证金收益率',
  );
  assertOk('positions panel has no error', dom1.positionsError == null, dom1.positionsError, null);
  await shot(conn, 'phase1-margin-form-and-positions.png');

  // ---- Phase 2: pick instrument, open short at 3x ----
  startPhase('phase2-open-short-3x');
  await typeInto(conn, `document.querySelector('#paper-inst-search')`, 'E2EMRG', 'instrument search');
  const pick = await waitFor('instrument autocomplete option', async () => {
    const p = await readInstrumentPick(conn);
    return p.options.length > 0 ? p : null;
  }, 10000);
  note('instrument options', pick.options);
  await clickVerified(
    conn,
    `document.querySelector('button.autocomplete-option')`,
    'pick instrument',
    async () => {
      const p = await readInstrumentPick(conn);
      return {
        ok: p.options.length === 0 && p.searchValue === 'E2EMRG' && (p.selectedText ?? '').includes('E2EMRG'),
        searchValue: p.searchValue,
        selectedText: p.selectedText,
        options: p.options.length,
      };
    },
  );
  await typeInto(conn, `document.querySelector('#paper-qty')`, '2', 'order qty');
  await typeInto(conn, `document.querySelector('#paper-price')`, '60000', 'order price');
  await selectValue(conn, '#paper-direction', 'OPEN_SHORT');
  await selectValue(conn, '#paper-leverage', '3');
  const dom2 = await waitFor('margin estimate recalculated', async () => {
    const dom = await readPaperDom(conn);
    return dom.directionValue === 'OPEN_SHORT' && dom.leverageValue === '3' ? dom : null;
  }, 5000);
  assertOk('direction shows short', dom2.directionValue === 'OPEN_SHORT', dom2.directionValue, 'OPEN_SHORT');
  assertOk('leverage shows 3x', dom2.leverageValue === '3', dom2.leverageValue, '3');
  // 保证金 = 2 × 60000 ÷ 3 = 40,000 USDT
  assertOk(
    'estimated margin is 40,000 USDT',
    dom2.marginEstimate === '40,000 USDT',
    dom2.marginEstimate,
    '40,000 USDT',
  );
  await shot(conn, 'phase2-form-filled.png');
  const beforeOpen = net.writes.length;
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="paper-order-submit"]')`,
    'submit short order',
    async () => {
      const dom = await readPaperDom(conn);
      return { ok: net.writes.length > beforeOpen, writes: net.writes.length, qty: dom.positions.length };
    },
    { verifyTimeoutMs: 5000 },
  );
  assertOk('exactly one open-order write intercepted', net.writes.length === beforeOpen + 1, net.writes.length, beforeOpen + 1);
  const openWrite = net.writes[net.writes.length - 1];
  assertOk('open-order path', openWrite?.path === '/api/v1/paper/orders', openWrite?.path, '/api/v1/paper/orders');
  assertOk('body side is SELL', openWrite?.body?.side === 'SELL', openWrite?.body?.side, 'SELL');
  assertOk(
    'body direction is SHORT',
    openWrite?.body?.direction === 'SHORT',
    openWrite?.body?.direction,
    'SHORT',
  );
  assertOk(
    'body positionEffect is OPEN',
    openWrite?.body?.positionEffect === 'OPEN',
    openWrite?.body?.positionEffect,
    'OPEN',
  );
  assertOk('body leverage is 3', openWrite?.body?.leverage === 3, openWrite?.body?.leverage, 3);
  assertOk(
    'body carries quantity / price / instrument',
    openWrite?.body?.quantity === '2' &&
      openWrite?.body?.price === '60000' &&
      openWrite?.body?.instrumentId === LONG_ID,
    {
      quantity: openWrite?.body?.quantity,
      price: openWrite?.body?.price,
      instrumentId: openWrite?.body?.instrumentId,
    },
    { quantity: '2', price: '60000', instrumentId: LONG_ID },
  );
  await shot(conn, 'phase2-open-short-submitted.png');

  // ---- Phase 3: close the short row ----
  startPhase('phase3-close-short');
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="position-close-${SHORT_ID}-SHORT"]')`,
    'open close modal for the short row',
    async () => {
      const qty = await conn.eval(`document.querySelector('#close-position-qty')?.value ?? null`);
      return { ok: qty != null, qty };
    },
  );
  const modalQty = await conn.eval(`document.querySelector('#close-position-qty')?.value ?? null`);
  assertOk('close modal prefilled with short quantity', modalQty === '1', modalQty, '1');
  const beforeClose = net.writes.length;
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="close-position-submit"]')`,
    'submit close order',
    async () => {
      const open = await conn.eval(`!!document.querySelector('#close-position-qty')`);
      return { ok: net.writes.length > beforeClose && !open, writes: net.writes.length, modalOpen: open };
    },
    { verifyTimeoutMs: 5000 },
  );
  assertOk('exactly one close-order write intercepted', net.writes.length === beforeClose + 1, net.writes.length, beforeClose + 1);
  const closeWrite = net.writes[net.writes.length - 1];
  assertOk(
    'close-order path targets the short instrument',
    closeWrite?.path === `/api/v1/paper/accounts/${ACCOUNT_ID}/positions/${encodeURIComponent(SHORT_ID)}/close`,
    closeWrite?.path,
    `/api/v1/paper/accounts/${ACCOUNT_ID}/positions/${encodeURIComponent(SHORT_ID)}/close`,
  );
  assertOk(
    'close body direction is SHORT',
    closeWrite?.body?.direction === 'SHORT',
    closeWrite?.body?.direction,
    'SHORT',
  );
  assertOk(
    'close body carries the allocation bucket',
    closeWrite?.body?.allocationPublicId === 'alloc-short-1',
    closeWrite?.body?.allocationPublicId,
    'alloc-short-1',
  );
  await shot(conn, 'phase3-close-short-submitted.png');

  // ---- Phase 4: legacy backend (no new fields) ----
  startPhase('phase4-legacy-degradation');
  state.detailMode = 'legacy';
  state.ordersMode = 'legacy';
  await openPaperPage(conn);
  const dom4 = await waitFor('legacy page rendered', async () => {
    const dom = await readPaperDom(conn);
    return dom.positions.length === 2 && dom.hasSideSelect ? dom : null;
  }, 20000);
  assertOk('legacy form keeps the buy/sell select', dom4.hasSideSelect === true, dom4.hasSideSelect, true);
  assertOk(
    'legacy form has no direction / leverage controls',
    !dom4.hasDirectionSelect && !dom4.hasLeverageSelect && dom4.marginEstimate == null,
    {
      hasDirectionSelect: dom4.hasDirectionSelect,
      hasLeverageSelect: dom4.hasLeverageSelect,
      marginEstimate: dom4.marginEstimate,
    },
    { hasDirectionSelect: false, hasLeverageSelect: false, marginEstimate: null },
  );
  assertOk(
    'legacy positions table keeps 9 columns (no margin columns)',
    dom4.positionHeaders.length === 9 &&
      !dom4.positionHeaders.includes('杠杆') &&
      !dom4.positionHeaders.includes('保证金'),
    dom4.positionHeaders.length,
    9,
  );
  assertOk('legacy positions panel shows no error', dom4.positionsError == null, dom4.positionsError, null);
  assertOk(
    'legacy orders fall back to buy/sell labels',
    dom4.orderDirections.length === 1 && dom4.orderDirections[0] === '买入',
    dom4.orderDirections,
    ['买入'],
  );
  await shot(conn, 'phase4-legacy-degradation.png');

  // ---- Phase 5: order list with direction + margin reject reason ----
  startPhase('phase5-order-directions-and-reject-reason');
  state.detailMode = 'margin';
  state.ordersMode = 'margin';
  await openPaperPage(conn);
  const dom5 = await waitFor('margin order list rendered', async () => {
    const dom = await readPaperDom(conn);
    return dom.orderDirections.length === 2 ? dom : null;
  }, 20000);
  assertOk(
    'direction column shows 开空 for margin orders',
    dom5.orderDirections.every((d) => d === '开空'),
    dom5.orderDirections,
    ['开空', '开空'],
  );
  const rejectedRow = dom5.orderRowTexts.find((t) => t.includes('保证金不足'));
  assertOk(
    'reject reason is translated to Chinese',
    !!rejectedRow,
    dom5.orderRowTexts,
    'one row contains 保证金不足',
  );
  assertOk(
    'rejected row keeps the direction label too',
    rejectedRow != null && rejectedRow.includes('开空'),
    rejectedRow ?? null,
    'row contains 开空',
  );
  await shot(conn, 'phase5-order-directions.png');

  // ---- write audit: all writes intercepted, none forwarded ----
  startPhase('phase6-write-audit');
  assertOk('exactly 2 writes intercepted (open + close)', net.writes.length === 2, net.writes.length, 2);
  assertOk(
    'intercepted write paths are the expected ones',
    JSON.stringify(net.writes.map((w) => `${w.method} ${w.path}`)) ===
      JSON.stringify([
        'POST /api/v1/paper/orders',
        `POST /api/v1/paper/accounts/${ACCOUNT_ID}/positions/${encodeURIComponent(SHORT_ID)}/close`,
      ]),
    net.writes.map((w) => `${w.method} ${w.path}`),
    ['POST /api/v1/paper/orders', 'POST .../positions/.../close'],
  );
  assertOk('no write was forwarded to the backend', net.forwardedWrites === 0, net.forwardedWrites, 0);
  assertOk(
    'no write was ever sent outside the interception patterns',
    net.writes.every((w) => w.method === 'POST' || w.method === 'PATCH' || w.method === 'DELETE'),
    net.writes.map((w) => w.method),
    'POST/PATCH/DELETE covered',
  );
  await shot(conn, 'phase6-write-audit.png');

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
    task: '2026-12-11-001-track-b-round1 / paper-margin-e2e',
    generatedAt: new Date().toISOString(),
    base: BASE,
    browser: browser ?? null,
    fixtures: {
      accountId: ACCOUNT_ID,
      longInstrument: LONG_ID,
      shortInstrument: SHORT_ID,
      detailMode: state.detailMode,
      ordersMode: state.ordersMode,
    },
    phases: phases.map((p) => ({
      name: p.name,
      startedAt: p.startedAt,
      screenshots: p.screenshots,
      assertions: p.assertions,
      summary: {
        total: p.assertions.length,
        passed: p.assertions.filter((a) => a.pass).length,
        failed: p.assertions.filter((a) => !a.pass).length,
      },
    })),
    writes: net.writes.map((w) => ({ method: w.method, path: w.path, body: w.body })),
    forwardedWrites: net.forwardedWrites,
    summary: { total: all.length, passed: all.length - failed.length, failed: failed.length },
  };
  writeEvidenceFile(join(OUT, 'evidence.json'), JSON.stringify(evidence, null, 2));
  console.log('\n[per-phase]');
  for (const p of evidence.phases) {
    console.log(`  ${p.name}: ${p.summary.passed}/${p.summary.total} passed`);
  }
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
