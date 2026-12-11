// account-fee-rate.e2e.mjs — black-box browser verification for the account-level fee rate (A02).
// Node stdlib only. Drives Chrome through the DevTools Protocol: real UI login, real navigation,
// real clicks; the paper account list is intercepted to inject feeRate fixtures and every PATCH is
// intercepted and answered with a fake success (no write ever reaches the backend).
//
// Usage:
//   CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome \
//     node apps/web/tests/browser/account-fee-rate.e2e.mjs --out <dir>
//
// Env:
//   E2E_BASE       frontend base (default http://127.0.0.1:5173)
//   E2E_EMAIL      login account (default seed account)
//   E2E_PASSWORD   login password (default seed password)
//   E2E_MARKET     ?ac= market segment (default CRYPTO)
//
// Phases (one page load, each save reopens the edit form):
//   1. list fixture with feeRate "0.0008" — list/detail show 0.08%, edit input shows "0.08"
//   2. change to "0.1" and save          — PATCH body feeRate === "0.001"
//   3. clear the input and save          — PATCH body feeRate === null, header shows the default
//   4. type "abc"                        — save disabled, Chinese error, no PATCH sent
//   5. rename only (fee left empty)      — PATCH body has no feeRate key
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
const MARKET = process.env.E2E_MARKET ?? 'CRYPTO';
const VIEW_W = 1440;
const VIEW_H = 900;
const FEE_RATE_FIXTURE = '0.0008';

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

const targetUrl = `${BASE}/paper?ac=${encodeURIComponent(MARKET)}`;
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
const profileDir = mkdtempSync(join(tmpdir(), 'tp-account-fee-e2e-'));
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

// ---------- network capture / interception ----------
const net = {
  listRequests: [],
  patched: [],
  passthrough: [],
  fixture: null,
};
let patchCount = 0;
/** 非 null 时，PATCH 用该状态码 + 错误体回复（模拟后端 400，验证 messageZh 展示）。 */
let patchMock = null;

/** 用暂停请求自带的头去真实后端只读一次账户列表，再注入 feeRate。 */
async function fetchListWithFixture(paused) {
  const headers = {};
  const rawHeaders = paused.request.headers ?? {};
  if (Array.isArray(rawHeaders)) {
    for (const h of rawHeaders) headers[h.name] = h.value;
  } else {
    for (const [name, value] of Object.entries(rawHeaders)) headers[name] = value;
  }
  const url = paused.request.url;
  const res = await fetch(url, { method: 'GET', headers });
  if (!res.ok) throw new Fatal(`real paper account list returned HTTP ${res.status}`);
  const body = await res.json();
  const items = Array.isArray(body?.items) ? body.items : [];
  if (items.length === 0) throw new Fatal('seed account has no paper accounts to edit');
  // 页面按 createdAt desc 排序且只在所选市场内展示：目标取该市场第一条，退回全局第一条。
  const sorted = items
    .slice()
    .sort((a, b) => (Date.parse(b.createdAt) || 0) - (Date.parse(a.createdAt) || 0));
  const first = sorted.find((item) => item.assetClass === MARKET) ?? sorted[0];
  const fixture = {
    ...body,
    items: items.map((item) =>
      item.publicId === first.publicId ? { ...item, feeRate: FEE_RATE_FIXTURE } : item,
    ),
  };
  net.fixture = {
    firstPublicId: first.publicId,
    firstAssetClass: first.assetClass,
    itemCount: items.length,
    targetMatchesMarket: first.assetClass === MARKET,
  };
  return fixture;
}

function jsonHeaders() {
  return [
    { name: 'content-type', value: 'application/json' },
    { name: 'cache-control', value: 'no-store' },
  ];
}

// ---------- DOM readers ----------
async function readFeeDom(conn) {
  return conn.eval(`(() => {
    const testid = (id) => document.querySelector('[data-testid="' + id + '"]');
    const rows = [...document.querySelectorAll('.master-pane .strategy-item')].map((row) => ({
      text: row.textContent?.replace(/\\s+/g, ' ').trim() ?? '',
      fee: row.querySelector('[data-testid="account-fee-rate-row"]')?.textContent?.trim() ?? null,
      active: row.classList.contains('is-active'),
    }));
    const form = testid('account-rename-form');
    const feeInput = testid('account-fee-rate-input');
    const save = testid('account-rename-save');
    return {
      rows,
      detailFee: testid('account-fee-rate-detail')?.textContent?.trim() ?? null,
      formOpen: !!form,
      feeValue: feeInput ? feeInput.value : null,
      feePlaceholder: feeInput ? feeInput.getAttribute('placeholder') : null,
      feeAriaInvalid: feeInput ? feeInput.getAttribute('aria-invalid') : null,
      feeError: testid('account-fee-rate-error')?.textContent?.trim() ?? null,
      saveDisabled: save ? save.disabled : null,
      saveExists: !!save,
      nameValue: testid('account-rename-name') ? testid('account-rename-name').value : null,
    };
  })()`);
}

function parseBody(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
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
    let pathname = '';
    try {
      pathname = new URL(p.request.url).pathname;
    } catch {
      pathname = '';
    }
    const method = p.request.method;
    try {
      // 账户列表：读出真实数据、注入 feeRate 后回给页面（只读，不写库）。
      if (method === 'GET' && pathname === '/api/v1/paper/accounts') {
        net.listRequests.push({ path: pathname, ts: Date.now() });
        const fixture = await fetchListWithFixture(p);
        await conn.send('Fetch.fulfillRequest', {
          requestId: p.requestId,
          responseCode: 200,
          responseHeaders: jsonHeaders(),
          body: Buffer.from(JSON.stringify(fixture), 'utf8').toString('base64'),
        });
        return;
      }
      // 账户 PATCH：记请求体，用伪造成功响应回复，绝不放行到后端。
      if (method === 'PATCH' && /^\/api\/v1\/accounts\/[^/]+$/.test(pathname)) {
        patchCount += 1;
        const raw = p.request.postData ?? '';
        const body = parseBody(raw);
        net.patched.push({ raw, body, ts: Date.now() });
        if (patchMock) {
          await conn.send('Fetch.fulfillRequest', {
            requestId: p.requestId,
            responseCode: patchMock.status,
            responseHeaders: jsonHeaders(),
            body: Buffer.from(JSON.stringify(patchMock.body), 'utf8').toString('base64'),
          });
          return;
        }
        const account = {
          publicId: pathname.split('/').pop(),
          name: body?.name ?? '',
          notes: body?.notes ?? '',
          feeRate: body && Object.prototype.hasOwnProperty.call(body, 'feeRate') ? body.feeRate : null,
          category: 'CRYPTO',
          mode: 'PAPER',
          assetClass: MARKET,
          currency: 'USDT',
          cash: '100',
          status: 'ACTIVE',
          venue: 'BINANCE',
          balanceSource: 'SYSTEM',
          testAccount: false,
          frozenAt: null,
          frozenReason: null,
          authStatus: null,
          authVerifiedAt: null,
          authError: null,
          allocatedAmount: '0',
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        };
        await conn.send('Fetch.fulfillRequest', {
          requestId: p.requestId,
          responseCode: 200,
          responseHeaders: jsonHeaders(),
          body: Buffer.from(JSON.stringify(account), 'utf8').toString('base64'),
        });
        return;
      }
      net.passthrough.push({ method, path: pathname });
      await conn.send('Fetch.continueRequest', { requestId: p.requestId });
    } catch (err) {
      // 页面导航导致请求作废：忽略；其它错误由断言兜底。
      try {
        await conn.send('Fetch.continueRequest', { requestId: p.requestId });
      } catch {
        /* already gone */
      }
      net.passthrough.push({ method, path: pathname, error: redactText(String(err?.message ?? err)).slice(0, 200) });
    }
  });
  await conn.send('Fetch.enable', {
    patterns: [
      { urlPattern: '*/api/v1/paper/accounts*', requestStage: 'Request' },
      { urlPattern: '*/api/v1/accounts/*', requestStage: 'Request' },
    ],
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

  // ---- Phase 1: list fixture + edit form initial value ----
  startPhase('phase1-list-and-form');
  await openPaperPage(conn);
  const dom1 = await waitFor('fee rate fixture rendered', async () => {
    const dom = await readFeeDom(conn);
    return dom.rows.length > 0 && dom.detailFee ? dom : null;
  }, 20000);
  note('list fixture source', net.fixture);
  const activeRow = dom1.rows.find((r) => r.active) ?? dom1.rows[0];
  assertOk('account list row shows 0.08%', activeRow?.fee === '费率 0.08%', activeRow?.fee, '费率 0.08%');
  assertOk('detail header shows 0.08%', dom1.detailFee === '费率 0.08%', dom1.detailFee, '费率 0.08%');
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-open"]')`,
    'open rename form',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: dom.formOpen && dom.feeValue != null, feeValue: dom.feeValue };
    },
  );
  const form1 = await readFeeDom(conn);
  assertOk('edit input prefilled with 0.08', form1.feeValue === '0.08', form1.feeValue, '0.08');
  assertOk(
    'placeholder documents the default rate',
    form1.feePlaceholder === '默认 0.05%',
    form1.feePlaceholder,
    '默认 0.05%',
  );
  const hint = await conn.eval(
    `document.querySelector('#account-fee-rate-input')?.parentElement?.querySelector('p.small.muted')?.textContent?.trim() ?? null`,
  );
  assertOk(
    'hint says estimation-only and no real fee',
    typeof hint === 'string' && hint.includes('不会实际扣费') && hint.includes('默认'),
    hint,
    '说明含「留空使用默认」与「不会实际扣费」',
  );
  await shot(conn, 'phase1-list-and-form.png');

  // ---- Phase 2: change to 0.1% -> feeRate "0.001" ----
  startPhase('phase2-set-fee-rate');
  await typeInto(
    conn,
    `document.querySelector('[data-testid="account-fee-rate-input"]')`,
    '0.1',
    'fee rate input',
  );
  const beforePatch2 = patchCount;
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-save"]')`,
    'save fee rate 0.1',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: patchCount > beforePatch2 && !dom.formOpen, patchCount, formOpen: dom.formOpen };
    },
  );
  const patch2 = net.patched[net.patched.length - 1];
  assertOk('PATCH was sent', patchCount === beforePatch2 + 1, patchCount, beforePatch2 + 1);
  assertOk(
    'PATCH body feeRate is "0.001"',
    patch2?.body?.feeRate === '0.001',
    patch2?.body?.feeRate,
    '0.001',
  );
  assertOk(
    'PATCH body carries the unchanged name too',
    typeof patch2?.body?.name === 'string',
    patch2?.body?.name,
    'string',
  );
  await waitFor('detail fee updated to 0.1%', async () => {
    const dom = await readFeeDom(conn);
    return dom.detailFee === '费率 0.1%' ? dom : null;
  }, 10000);
  await shot(conn, 'phase2-set-fee-rate.png');

  // ---- Phase 3: clear -> feeRate null, default shown ----
  startPhase('phase3-clear-fee-rate');
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-open"]')`,
    'reopen rename form',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: dom.formOpen && dom.feeValue === '0.1', feeValue: dom.feeValue };
    },
  );
  await typeInto(
    conn,
    `document.querySelector('[data-testid="account-fee-rate-input"]')`,
    '',
    'fee rate input clear',
  );
  const beforePatch3 = patchCount;
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-save"]')`,
    'save cleared fee rate',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: patchCount > beforePatch3 && !dom.formOpen, patchCount, formOpen: dom.formOpen };
    },
  );
  const patch3 = net.patched[net.patched.length - 1];
  assertOk('clear sends feeRate: null', patch3?.body?.feeRate === null, patch3?.body?.feeRate, null);
  assertOk(
    'clear request still contains the feeRate key',
    patch3?.body != null && Object.prototype.hasOwnProperty.call(patch3.body, 'feeRate'),
    patch3?.body != null && Object.keys(patch3.body),
    'feeRate key present',
  );
  const dom3 = await waitFor('detail shows default rate', async () => {
    const dom = await readFeeDom(conn);
    return dom.detailFee === '费率 默认费率' ? dom : null;
  }, 10000);
  assertOk('detail header shows the default rate after clear', dom3.detailFee === '费率 默认费率', dom3.detailFee, '费率 默认费率');
  await shot(conn, 'phase3-clear-fee-rate.png');

  // ---- Phase 4: invalid input -> blocked, Chinese error, no PATCH ----
  startPhase('phase4-invalid-input');
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-open"]')`,
    'reopen rename form for invalid input',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: dom.formOpen && dom.feeValue === '', feeValue: dom.feeValue };
    },
  );
  await typeInto(
    conn,
    `document.querySelector('[data-testid="account-fee-rate-input"]')`,
    'abc',
    'fee rate input invalid',
  );
  const beforePatch4 = patchCount;
  const invalidDom = await waitFor('invalid fee rate error shown', async () => {
    const dom = await readFeeDom(conn);
    return dom.feeError ? dom : null;
  }, 5000);
  assertOk('invalid input shows a Chinese error', invalidDom.feeError === '不是数字', invalidDom.feeError, '不是数字');
  assertOk('invalid input marks the field invalid', invalidDom.feeAriaInvalid === 'true', invalidDom.feeAriaInvalid, 'true');
  assertOk('save button is disabled while invalid', invalidDom.saveDisabled === true, invalidDom.saveDisabled, true);
  // 尝试点一下被禁用的保存按钮，确认没有请求发出
  try {
    const rect = await getRect(conn, `document.querySelector('[data-testid="account-rename-save"]')`);
    if (rect) await dispatchClick(conn, rect);
  } catch {
    /* disabled buttons may not be clickable; the request count below is the assertion */
  }
  await sleep(800);
  assertOk('no PATCH was sent for invalid input', patchCount === beforePatch4, patchCount, beforePatch4);
  await shot(conn, 'phase4-invalid-input.png');

  // ---- Phase 5: rename only -> no feeRate key ----
  startPhase('phase5-rename-only');
  // 先把非法输入清空（回到 nil，不算改动），再改名称。
  await typeInto(
    conn,
    `document.querySelector('[data-testid="account-fee-rate-input"]')`,
    '',
    'fee rate input reset',
  );
  await typeInto(
    conn,
    `document.querySelector('[data-testid="account-rename-name"]')`,
    'E2E 费率回归账户',
    'account name input',
  );
  const beforePatch5 = patchCount;
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-save"]')`,
    'save rename only',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: patchCount > beforePatch5 && !dom.formOpen, patchCount, formOpen: dom.formOpen };
    },
  );
  const patch5 = net.patched[net.patched.length - 1];
  assertOk('rename-only PATCH was sent', patchCount === beforePatch5 + 1, patchCount, beforePatch5 + 1);
  assertOk(
    'rename-only body has no feeRate key',
    patch5?.body != null && !Object.prototype.hasOwnProperty.call(patch5.body, 'feeRate'),
    patch5?.body != null ? Object.keys(patch5.body) : null,
    'name + notes only',
  );
  assertOk(
    'rename-only body carries the new name',
    patch5?.body?.name === 'E2E 费率回归账户',
    patch5?.body?.name,
    'E2E 费率回归账户',
  );
  await shot(conn, 'phase5-rename-only.png');

  // ---- Phase 6: backend 400 -> messageZh shown on the page ----
  startPhase('phase6-backend-error');
  patchMock = {
    status: 400,
    body: { code: 'VALIDATION_ERROR', message: 'feeRate must be < 1', messageZh: '手续费率必须小于 1' },
  };
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-open"]')`,
    'reopen rename form for backend error',
    async () => {
      const dom = await readFeeDom(conn);
      return { ok: dom.formOpen, formOpen: dom.formOpen };
    },
  );
  const beforePatch6 = patchCount;
  await clickVerified(
    conn,
    `document.querySelector('[data-testid="account-rename-save"]')`,
    'save through mocked 400',
    async () => {
      const text = await conn.eval(
        `document.querySelector('[data-testid="paper-detail-error"]')?.textContent?.trim() ?? null`,
      );
      return { ok: patchCount > beforePatch6 && text != null, patchCount, text };
    },
  );
  const serverError = await conn.eval(
    `document.querySelector('[data-testid="paper-detail-error"]')?.textContent?.trim() ?? null`,
  );
  assertOk(
    'backend messageZh is shown after a 400',
    serverError === '手续费率必须小于 1',
    serverError,
    '手续费率必须小于 1',
  );
  // 失败后表单保持打开，便于用户修正后重试
  const dom6 = await readFeeDom(conn);
  assertOk('form stays open after a failed save', dom6.formOpen === true, dom6.formOpen, true);
  await shot(conn, 'phase6-backend-error.png');
  patchMock = null;

  note('intercepted PATCH bodies', net.patched.map((p) => p.body));
  note('paper list requests', net.listRequests.length);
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
    task: '2026-12-11-001-track-b-round1 / account-fee-rate-e2e',
    generatedAt: new Date().toISOString(),
    base: BASE,
    market: MARKET,
    browser: browser ?? null,
    fixture: net.fixture,
    phases: phases.map((p) => ({
      name: p.name,
      startedAt: p.startedAt,
      screenshots: p.screenshots,
      assertions: p.assertions,
    })),
    patchedRequests: net.patched.map((p) => ({
      body: p.body,
      hasFeeRateKey: p.body != null && Object.prototype.hasOwnProperty.call(p.body, 'feeRate'),
    })),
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
