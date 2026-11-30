// chart-studies.e2e.mjs — black-box real-browser E2E driver for the market chart studies.
// Node stdlib only (no dependencies). Drives Chrome via the DevTools Protocol:
// real navigation, real clicks / typing / wheel / drag, HTTP + WS capture via the Network
// domain, canvas pixel evidence via getImageData. Writes <out>/evidence.json + screenshots.
//
// Usage:
//   node apps/web/tests/browser/chart-studies.e2e.mjs --out <dir> [--base http://127.0.0.1:5173]
//        [--api http://127.0.0.1:8080] [--headed] [--cdp-port 9223]
//
// Prerequisites: backend at --api (clean tradepulse_e2e DB), Vite dev server at --base.
import { spawn, spawnSync } from 'node:child_process';
import netModule from 'node:net';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { recordWsConnection, redactText, writeEvidenceFile } from './evidenceRedact.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..', '..', '..');
const DATASET = resolve(REPO, 'pir/2026-11-27-001-indicator-strategy-chart/evidence/r1/dataset-1500-5m.json');
const REFERENCE_CSV = resolve(REPO, 'pir/2026-11-27-001-indicator-strategy-chart/evidence/iter-002/e3/reference_run.csv');
const STRATEGY_SRC_PATH = resolve(REPO, 'runtime/python/tradepulse_runtime/chart_scripts/supertrend_special_patterns.py');
const SMC_SRC_PATH = resolve(REPO, 'runtime/python/tradepulse_runtime/chart_scripts/smc_structure.py');
/** SMC 图层与对象的浏览器侧证据（AC-08）：E2E_WITH_SMC=1 时在 S12 之后追加。 */
const WITH_SMC = process.env.E2E_WITH_SMC === '1';
const CHROME = process.env.CHROME_BIN ?? 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

// ---------- CLI ----------
function argValue(name, fallback) {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const OUT = resolve(argValue('out', ''));
const BASE = argValue('base', 'http://127.0.0.1:5173');
const API = argValue('api', 'http://127.0.0.1:8080');
const HEADED = process.argv.includes('--headed');
const CDP_PORT = Number(argValue('cdp-port', '9223'));
const VIEW_W = 1440;
const VIEW_H = 900;
if (!OUT) {
  console.error('--out <dir> is required');
  process.exit(2);
}
mkdirSync(OUT, { recursive: true });
// --repeat N: 整场景连续跑 N 遍（每遍独立子进程、独立输出目录），任何一遍失败即停止
const REPEAT = Math.max(1, Number(argValue('repeat', '1')));
if (REPEAT > 1) {
  const selfPath = fileURLToPath(import.meta.url);
  let passed = 0;
  for (let i = 1; i <= REPEAT; i++) {
    const sub = join(OUT, 'run-' + i);
    console.log('===== repeat ' + i + '/' + REPEAT + ' -> ' + sub);
    const r = spawnSync(process.execPath, [selfPath, '--out', sub, '--base', BASE, '--api', API], { stdio: 'inherit' });
    const ok = r.status === 0;
    if (ok) passed += 1;
    console.log('===== repeat ' + i + ': ' + (ok ? 'PASS' : 'FAIL') + ' (exit ' + r.status + ')');
    if (!ok) break;
  }
  console.log('===== repeat summary: ' + passed + '/' + REPEAT + ' passed');
  process.exit(passed === REPEAT ? 0 : 1);
}

// ---------- small utils ----------
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jsonArg = (v) => JSON.stringify(v);

// ---------- assertion ledger ----------
const assertions = [];
let currentStep = 'setup';
function assertOk(name, pass, observed, expected) {
  assertions.push({ step: currentStep, name, pass: !!pass, observed, expected });
  return !!pass;
}
function note(name, observed) {
  assertions.push({ step: currentStep, name: `info: ${name}`, pass: true, observed });
}
async function step(name, fn) {
  currentStep = name;
  const t0 = Date.now();
  console.log(`[step] ${name} ...`);
  try {
    await fn();
    assertions.push({ step: name, name: '__step_done__', pass: true, ms: Date.now() - t0 });
    console.log(`[step] ${name} OK (${Date.now() - t0}ms)`);
  } catch (err) {
    console.log(`[step] ${name} FAILED (${Date.now() - t0}ms): ${redactText(String(err)).slice(0, 200)}`);
    assertions.push({
      step: name,
      name: '__step_failed__',
      pass: false,
      error: redactText(String(err && err.stack ? err.stack : err)).slice(0, 2000),
      ms: Date.now() - t0,
    });
    throw err;
  }
}
class Fatal extends Error {}
async function waitFor(desc, poll, timeoutMs, check, intervalMs = 250) {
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
    const ok = check ? check(last) : !!last;
    if (ok) return last;
    if (Date.now() - t0 > timeoutMs) {
      throw new Fatal(`timeout after ${timeoutMs}ms waiting for ${desc}; last=${JSON.stringify(last)?.slice(0, 400)} lastError=${String(lastError).slice(0, 200)}`);
    }
    await sleep(intervalMs);
  }
}

// ---------- expected events from the reference run (informational cross-check) ----------
function referenceEvents() {
  const rows = readFileSync(REFERENCE_CSV, 'utf8').split(/\r?\n/).slice(1).filter(Boolean);
  const out = new Map();
  for (const r of rows) {
    const cols = r.split(',');
    const ev = (cols[cols.length - 1] ?? '').trim();
    if (ev) out.set(cols[0].trim(), ev.split(';'));
  }
  return out;
}
const REF_EVENTS = referenceEvents();

// ---------- seeding data (Node side, real authenticated API) ----------
const SUFFIX = `E${String(Date.now() % 10000000)}`;
const INSTR_A = `BINANCE:SPOT:E2EA${SUFFIX}`;
const INSTR_B = `BINANCE:SPOT:E2EB${SUFFIX}`;
const INSTR_C = `BINANCE:SPOT:E2EC${SUFFIX}`;
const INSTR_D = `BINANCE:SPOT:E2ED${SUFFIX}`;
const SYMBOL_A = `E2EA${SUFFIX}`;
const SYMBOL_B = `E2EB${SUFFIX}`;
const SYMBOL_C = `E2EC${SUFFIX}`;
const SYMBOL_D = `E2ED${SUFFIX}`;
const EMAIL = `e2e-${SUFFIX.toLowerCase()}-${Date.now()}@test.local`;
const PASSWORD = 'secret123';

function aggregate(bars, groupSize) {
  const out = [];
  for (let i = 0; i + groupSize <= bars.length; i += groupSize) {
    const g = bars.slice(i, i + groupSize);
    out.push({
      openTime: g[0].openTime,
      closeTime: g[g.length - 1].closeTime,
      open: g[0].open,
      high: String(Math.max(...g.map((b) => Number(b.high)))),
      low: String(Math.min(...g.map((b) => Number(b.low)))),
      close: g[g.length - 1].close,
      volume: String(g.reduce((s, b) => s + Number(b.volume), 0)),
    });
  }
  return out;
}
function aggregateDaily(bars) {
  const byDay = new Map();
  for (const b of bars) {
    const day = b.openTime.slice(0, 10);
    const g = byDay.get(day);
    if (g) g.push(b);
    else byDay.set(day, [b]);
  }
  return [...byDay.values()].map((g) => ({
    openTime: g[0].openTime,
    closeTime: g[g.length - 1].closeTime,
    open: g[0].open,
    high: String(Math.max(...g.map((b) => Number(b.high)))),
    low: String(Math.min(...g.map((b) => Number(b.low)))),
    close: g[g.length - 1].close,
    volume: String(g.reduce((s, b) => s + Number(b.volume), 0)),
  }));
}
function candlesCsv(instrumentId, interval, bars) {
  const rows = bars.map((b) =>
    `${instrumentId},BINANCE,${interval},${b.openTime},${b.open},${b.high},${b.low},${b.close},${b.volume},E2E,${b.closeTime}`);
  return 'instrument_id,venue,interval,open_time,open,high,low,close,volume,source,as_of\n' + rows.join('\n');
}
const SMA_SOURCE = [
  'META = {',
  '    "overlay": True,',
  '    "warmup": 10,',
  '    "params": [{"key": "n", "type": "int", "default": 5, "min": 2, "max": 50}],',
  '    "series": [{"key": "sma", "type": "line", "color": "#f0b90b"}],',
  '}',
  '',
  '',
  'def compute(ctx):',
  '    bars = ctx["bars"]',
  '    n = int(ctx["params"]["n"])',
  '    out = []',
  '    for i in range(len(bars)):',
  '        if i + 1 < n:',
  '            continue',
  '        window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]',
  '        out.append({"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}})',
  '    return out',
  '',
].join('\n');
const SMA_NAME = `e2e-sma-${SUFFIX.toLowerCase()}`;

// 仅测试用的最小图表研究脚本（指标）：在 20 根标的 C 的最后 7 根上输出固定值。
// probe = [10,10,null,null,null,10,10]（受控缺口，洋红），dots = [10,null,10,null,10]
// （孤立单点，青色）。更早的 bar 全部输出空值。两种颜色在产品主图上独一无二
// （蜡烛 #4d8f5a/#b84c4c、SMA #f0b90b、策略 #E84A54/#00B883 都不相交）。
const GAP_PROBE_SRC = [
    'META = {',
    '    "schemaVersion": 2,',
    '    "kind": "indicator",',
    '    "name": "gap-probe",',
    '    "overlay": True,',
    '    "warmup": 0,',
    '    "params": [],',
    '    "series": [',
    '        {"id": "probe", "kind": "line", "title": "缺口", "visible": True, "color": "#FF00FF", "width": 2},',
    '        {"id": "dots", "kind": "line", "title": "单点", "visible": True, "color": "#00FFFF", "width": 2},',
    '    ],',
    '    "fills": [],',
    '    "events": [],',
    '    "capabilities": ["line", "segments"],',
    '}',
    '',
    '',
    'OFFSET = 13',
    'PROBE = [10.0, 10.0, None, None, None, 10.0, 10.0]',
    'DOTS = [10.0, None, 10.0, None, 10.0]',
    '',
    '',
    'def init(params):',
    '    return {}',
    '',
    '',
    'def step(ctx, state):',
    '    j = int(ctx["index"]) - OFFSET',
    '    probe = PROBE[j] if 0 <= j < len(PROBE) else None',
    '    dots = DOTS[j] if 0 <= j < len(DOTS) else None',
    '    return {"state": {}, "ops": [',
    '        {"op": "point", "layer": "probe", "value": probe, "segment": None},',
    '        {"op": "point", "layer": "dots", "value": dots, "segment": None},',
    '    ]}',
    '',
].join('\n');

async function apiPost(path, body, token, extra = {}) {
  const res = await fetch(API + path, {
    method: 'POST',
    headers: { 'content-type': 'application/json', ...(token ? { authorization: `Bearer ${token}` } : {}), ...extra },
    body: JSON.stringify(body),
  });
  const json = await res.json().catch(() => null);
  return { status: res.status, json };
}
async function importCandles(token, instCsv, candles) {
  const fd = new FormData();
  if (instCsv) fd.append('instruments', new Blob([instCsv], { type: 'text/csv' }), 'instruments.csv');
  if (candles) fd.append('candles', new Blob([candles], { type: 'text/csv' }), 'candles.csv');
  const res = await fetch(`${API}/api/v1/marketdata/import/csv`, {
    method: 'POST',
    headers: { authorization: `Bearer ${token}` },
    body: fd,
  });
  const json = await res.json().catch(() => null);
  return { status: res.status, json };
}

// ---------- Vite dev server + driver-owned TCP relay ----------
// Vite binds 127.0.0.1:<VITE_PORT>; the browser talks to <BASE> (default 5173) through a tiny
// stdlib TCP relay owned by the driver. S6 drops the relay to sever the browser's sockets
// (a real network loss for the page) WITHOUT restarting Vite — restarting Vite would trigger
// an HMR full page reload and wipe the in-memory study selection, which is not a reconnect.
const VITE_DIR = resolve(REPO, 'apps/web');
const VITE_ENTRY = resolve(VITE_DIR, 'node_modules', 'vite', 'bin', 'vite.js');
const BASE_PORT = new URL(BASE).port || '5173';
const VITE_PORT = process.env.E2E_NO_RELAY ? BASE_PORT : String(Number(BASE_PORT) + 1);
let viteProc = null;
let relayServer = null;
const relaySockets = new Set();
const droppableBridges = new Set();
function startViteProc() {
  viteProc = spawn(process.execPath, [VITE_ENTRY, '--host', '127.0.0.1', '--port', VITE_PORT, '--strictPort'], {
    cwd: VITE_DIR, stdio: 'ignore',
  });
  viteProc.on('error', (e) => console.error('vite spawn error:', e));
}
function startRelay() {
  return new Promise((res, rej) => {
    relayServer = netModule.createServer((client) => {
      // Plain byte pipe for EVERYTHING from byte zero (no manual forwarding, no buffering:
      // a relaying-first relay corrupted large POST bodies). A passive tap listener receives
      // a copy of the first chunk purely to CLASSIFY the connection: if it is the page's
      // marketdata WebSocket upgrade it is marked droppable so S6 can sever exactly those.
      // The Vite HMR websocket and all HTTP stay on never-dropped connections (killing HMR
      // would make the Vite client "recover" via location.reload() and wipe the study state).
      relaySockets.add(client);
      let upstream = null;
      const die = () => {
        try { client.destroy(); } catch { /* ignore */ }
        if (upstream) { try { upstream.destroy(); } catch { /* ignore */ } }
      };
      client.on('error', die);
      upstream = netModule.connect(Number(VITE_PORT), '127.0.0.1', () => {
        // pipe FIRST: every byte flows through untouched from the very first chunk
        client.pipe(upstream);
        upstream.pipe(client);
        // passive tap AFTER the pipes: additional 'data' listeners receive copies and this
        // one only classifies the connection (marketdata WS upgrade -> droppable by S6)
        client.on('data', function onFirst(chunk) {
          client.removeListener('data', onFirst);
          const isWsUpgrade = /upgrade:\s*websocket/i.test(chunk.toString('latin1'));
          const eol = chunk.indexOf('\r\n');
          const line = chunk.slice(0, eol === -1 ? chunk.length : eol).toString('latin1');
          if (isWsUpgrade && line.includes('/ws/marketdata')) {
            const bridge = { client, upstream };
            droppableBridges.add(bridge);
            client.on('close', () => droppableBridges.delete(bridge));
          }
        });
      });
      upstream.on('error', die);
      upstream.on('close', () => { try { client.destroy(); } catch { /* ignore */ } });
    });
    relayServer.once('error', rej);
    relayServer.listen(Number(BASE_PORT), '127.0.0.1', () => res());
  });
}
async function waitBase(up, timeoutMs = 40000) {
  const t0 = Date.now();
  for (;;) {
    let ok = false;
    try { const r = await fetch(`${BASE}/`); ok = r.ok; } catch { ok = false; }
    if (ok === up) return;
    if (Date.now() - t0 > timeoutMs) throw new Fatal(`base ${BASE} did not ${up ? 'start' : 'stop'} within ${timeoutMs}ms`);
    await sleep(250);
  }
}
/** Sever exactly the marketdata WebSocket bridges (real TCP FIN to the page); HMR stays up. */
async function dropRelay() {
  for (const bridge of [...droppableBridges]) {
    try { bridge.upstream?.destroy(); } catch { /* ignore */ }
    try { bridge.client.destroy(); } catch { /* ignore */ }
  }
  droppableBridges.clear();
  await sleep(200);
}

// ---------- Chrome + CDP ----------
const profileDir = mkdtempSync(join(tmpdir(), 'tp-chart-e2e-profile-'));
const chrome = spawn(CHROME, [
  ...(HEADED ? [] : ['--headless=new']),
  `--remote-debugging-port=${CDP_PORT}`,
  '--remote-debugging-address=127.0.0.1',
  `--user-data-dir=${profileDir}`,
  `--window-size=${VIEW_W},${VIEW_H + 120}`,
  '--no-first-run', '--no-default-browser-check',
  '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
  '--disable-backgrounding-occluded-windows', '--hide-scrollbars', '--mute-audio',
  'about:blank',
], { stdio: 'ignore' });
chrome.on('error', () => { /* spawn failure surfaces via devtools wait timeout */ });
// background frame driver: tiny pointer nudges keep the compositor producing frames so
// Lightweight Charts rAF-scheduled repaints actually run (idle headless produces none)
let frameDriver = null;
function startFrameDriver(getSend) {
  frameDriver = setInterval(() => { getSend().catch(() => {}); }, 450);
}
function stopFrameDriver() { if (frameDriver) { clearInterval(frameDriver); frameDriver = null; } }

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.listeners = new Map();
    this.ready = new Promise((res, rej) => { this.ws.onopen = () => res(); this.ws.onerror = () => rej(new Error('cdp websocket error')); });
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
          try { fn(m.params); } catch { /* listener errors must not kill capture */ }
        }
      }
    };
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  send(method, params = {}) {
    if (params && (Number.isNaN(params.x) || Number.isNaN(params.y) || (params.clip && (Number.isNaN(params.clip.x) || Number.isNaN(params.clip.y))))) {
    }
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => this.pending.set(id, { res, rej }));
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) {
      throw new Error('page eval exception: ' + JSON.stringify(r.exceptionDetails).slice(0, 600));
    }
    return r.result.value;
  }
}

async function waitForDevtools() {
  for (let i = 0; i < 150; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`);
      if (r.ok) return await r.json();
    } catch { /* retry */ }
    await sleep(200);
  }
  throw new Error('devtools endpoint not reachable');
}

// ---------- network / ws capture ----------
const net = {
  http: [],                 // every /api/ call {method, path, status, ts}
  pendingBodies: new Map(), // requestId -> meta of responses whose body we still need
  snapshots: [],            // parsed POST /api/v1/chart-studies/sessions 201 bodies (chronological)
  sessionsChrono: [],       // {ts, sessionId, interval, instrumentId} per captured session
  compiles: [],             // parsed POST /api/v1/chart-studies/compile 201 bodies
  historyPages: [],         // parsed POST /api/v1/chart-studies/sessions/{id}/history bodies
  wsConnections: [],        // webSocketCreated events
  wsHandshakes: [],         // webSocketHandshakeResponseReceived events (101 = success)
  wsFrames: [],             // {dir, conn, payload, ts}
  pageExceptions: [],
  consoleErrors: [],
};

function pushHttp(method, url, status, ts, bodyText, requestPostData) {
  const path = url.replace(/^https?:\/\/[^/]+/, '');
  net.http.push({ method, path, status, ts });
  if (bodyText && path.startsWith('/api/v1/chart-studies/')) {
    try {
      const parsed = JSON.parse(bodyText);
      if (method === 'POST' && path === '/api/v1/chart-studies/sessions' && status === 201) {
        net.snapshots.push(parsed);
        const candles = parsed.candles ?? [];
        net.sessionsChrono.push({
          ts, sessionId: parsed.sessionId, interval: parsed.interval, instrumentId: parsed.instrumentId,
          limit: requestPostData ? (JSON.parse(requestPostData).limit ?? null) : null,
          candleCount: candles.length,
          firstOpen: candles[0]?.openTime ?? null,
          lastOpen: candles[candles.length - 1]?.openTime ?? null,
          historyStart: parsed.historyStart ?? null,
          studies: (parsed.studies ?? []).map((st) => ({
            instanceId: st.instanceId,
            status: st.status,
            pointsPerSeries: Object.fromEntries((st.series ?? []).map((sr) => [sr.id, (sr.points ?? []).length])),
            eventCount: (st.events ?? []).length,
          })),
        });
      }
      if (method === 'POST' && path === '/api/v1/chart-studies/compile' && status >= 200 && status < 300) net.compiles.push({ ...parsed, ts });
      if (method === 'POST' && path.endsWith('/history')) net.historyPages.push(parsed);
    } catch { /* body not json */ }
  }
}

function chartWsFrames(dir) {
  return net.wsFrames.filter((f) => f.dir === dir && typeof f.payload === 'string' && f.payload.includes('"chart.'));
}
function parseFrames(list) {
  return list
    .map((f) => { try { return { ...f, frame: JSON.parse(f.payload) }; } catch { return f; } })
    .filter((f) => f.frame && typeof f.frame.type === 'string' && f.frame.type.startsWith('chart.'));
}
function chartPatches() {
  return parseFrames(chartWsFrames('recv')).filter((f) => f.frame.type === 'chart.patch');
}

// ---------- page helpers ----------
async function getRect(conn, findExpr) {
  return conn.eval(`(() => {
    const el = (${findExpr});
    if (!el) return null;
    el.scrollIntoView({ block: 'center', behavior: 'instant' });
    const r = el.getBoundingClientRect();
    if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || r.width <= 0 || r.height <= 0) return null;
    return { x: r.x, y: r.y, w: r.width, h: r.height };
  })()`);
}
// rect without scrolling (for screenshot clips: scrolling would move the clip target)
async function getRectNoScroll(conn, findExpr) {
  return conn.eval(`(() => {
    const el = (${findExpr});
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || r.width <= 0 || r.height <= 0) return null;
    return { x: r.x, y: r.y, w: r.width, h: r.height };
  })()`);
}
async function clickEl(conn, findExpr, label) {
  const rect = await waitFor(`element for click: ${label ?? findExpr}`, () => getRect(conn, findExpr), 15000);
  const x = Math.round(rect.x + rect.w / 2);
  const y = Math.round(rect.y + rect.h / 2);
  await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
  await conn.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
  await conn.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  await sleep(150);
  return { x, y };
}
// 幂等勾选：读取选项真实 checked 状态，仅在不符合预期时点击（绝不盲目切换）。
async function tickOption(conn, optionExpr, want, label) {
  const read = () => conn.eval(`(() => { const el = (${optionExpr}); return el ? (el.querySelector('input')?.checked ?? null) : null; })()`);
  const checked = await read();
  if (checked === want) return;
  await clickEl(conn, optionExpr, label);
  await waitFor(`option -> ${want}: ${label ?? ''}`, read, 10000, (v) => v === want);
}
// 返回 sinceTs 之后实际被订阅、且归属匹配的会话（StrictMode 双会话下只认被订阅的那个）。
async function liveSessionSince(conn, sinceTs, instrumentId, interval) {
  const subs = parseFrames(chartWsFrames('sent')).filter((f) => f.frame.type === 'chart.subscribe' && f.ts > sinceTs);
  const badgeLive = (await conn.eval(DOM.statusBadge)) === '实时';
  for (let i = subs.length - 1; i >= 0; i--) {
    const sid = subs[i].frame.sessionId;
    const sess = net.sessionsChrono.find((x) => x.sessionId === sid);
    if (!sess) continue;
    if (instrumentId && sess.instrumentId !== instrumentId) continue;
    if (interval && sess.interval !== interval) continue;
    const ack = parseFrames(chartWsFrames('recv')).some((f) => f.frame.type === 'chart.subscribed' && f.frame.sessionId === sid);
    if (ack && badgeLive) return sess;
  }
  return null;
}
async function typeInto(conn, findExpr, text, label) {
  await clickEl(conn, findExpr, label ?? 'input');
  await conn.send('Input.dispatchKeyEvent', { type: 'keyDown', modifiers: 2, key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 });
  await conn.send('Input.dispatchKeyEvent', { type: 'keyUp', modifiers: 2, key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 });
  await conn.send('Input.insertText', { text });
  await sleep(150);
}
async function shot(conn, outDir, name, clip) {
  const params = { format: 'png' };
  if (clip) params.clip = { x: clip.x, y: clip.y, width: clip.w, height: clip.h, scale: 1 };
  const res = await conn.send('Page.captureScreenshot', params);
  const file = join(outDir, name);
  writeFileSync(file, Buffer.from(res.data, 'base64'));
  return file;
}
async function pathOf(conn) {
  return conn.eval('window.location.pathname');
}

// ---------- pixel evidence via canvas bitmaps ----------
// The chart canvases are transparent; getImageData returns UNPREMULTIPLIED pixels, so opaque
// series ink (lines, candles, markers) sits at alpha >= 200 with its exact declared colour,
// while the 10%-opacity fill ink sits at alpha ~= 26 with the pure line colour preserved.
// Measurement = canvas bitmaps (always fresh after the wheel-nudge flush); PNG screenshots
// are kept separately as visual evidence only.
const INK_TARGETS = [
  { name: 'bullLine', rgb: [232, 74, 84], tol: 10, aMin: 200, aMax: 255 },   // #E84A54
  { name: 'bearLine', rgb: [0, 184, 131], tol: 10, aMin: 200, aMax: 255 },   // #00B883
  { name: 'markerGreen', rgb: [76, 175, 80], tol: 10, aMin: 200, aMax: 255 },  // #4CAF50
  { name: 'markerRed', rgb: [255, 82, 82], tol: 10, aMin: 200, aMax: 255 },    // #FF5252
  { name: 'sma', rgb: [240, 185, 11], tol: 10, aMin: 200, aMax: 255 },         // #f0b90b
  { name: 'smaBlend', rgb: [215, 140, 40], tol: 28, aMin: 150, aMax: 255 },    // #f0b90b >=50% blends
  { name: 'gapProbe', rgb: [255, 0, 255], tol: 10, aMin: 200, aMax: 255 },     // #FF00FF
  { name: 'gapDots', rgb: [0, 255, 255], tol: 10, aMin: 200, aMax: 255 },      // #00FFFF
  { name: 'fillBull', rgb: [232, 74, 84], tol: 40, aMin: 12, aMax: 56, fillBlend: true },
  { name: 'fillBear', rgb: [0, 184, 131], tol: 40, aMin: 12, aMax: 56, fillBlend: true },
];
// Background-adaptive fill-ink classifier, injected into every getImageData eval that
// needs it. When the canvas has an opaque background (1129 护眼主题 #eaf2e0), a fill pixel
// is "bg + k*(ink-bg)" with the effective ink alpha k; the accepted k band [12/255, 56/255]
// mirrors the transparent-canvas baseline aMin/aMax exactly. Transparent canvases keep the
// original per-target alpha-window logic untouched.
const FILL_BLEND_HELPERS_SRC = `
    const fillBlendHit = (r, g, b, L, bg) => {
      const vr = r - bg[0], vg = g - bg[1], vb = b - bg[2];
      const maxDev = Math.max(Math.abs(vr), Math.abs(vg), Math.abs(vb));
      if (maxDev < 6) return false;
      const wr = L[0] - bg[0], wg = L[1] - bg[1], wb = L[2] - bg[2];
      const denom = wr * wr + wg * wg + wb * wb;
      if (denom <= 0) return false;
      const k = (vr * wr + vg * wg + vb * wb) / denom;
      if (k < 12 / 255 || k > 56 / 255) return false;
      const er = vr - k * wr, eg = vg - k * wg, eb = vb - k * wb;
      return Math.abs(er) <= 10 && Math.abs(eg) <= 10 && Math.abs(eb) <= 10;
    };
    const detectBg = (d, w, h) => {
      const picks = [[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]].map(([x, y]) => {
        const j = (y * w + x) * 4;
        return [d[j], d[j + 1], d[j + 2], d[j + 3]];
      });
      let best = null, bestN = 0;
      for (const c of picks) {
        const n = picks.filter((o) => o[0] === c[0] && o[1] === c[1] && o[2] === c[2] && o[3] === c[3]).length;
        if (n > bestN) { best = c; bestN = n; }
      }
      const mode = best[3] === 255 ? 'opaque' : (best[3] === 0 ? 'transparent' : 'unknown');
      return { mode, rgb: [best[0], best[1], best[2]], alpha: best[3], unanimous: bestN === picks.length };
    };
`;
// force the compositor to produce a frame: the frame runs pending rAF callbacks, so
// Lightweight Charts' scheduled repaints execute before the canvas bitmap is read
async function forceFrame(conn) {
  await conn.send('Page.captureScreenshot', { format: 'png' }).catch(() => { /* ignore */ });
  await sleep(120);
}
async function countInk(conn, withDump = false) {
  await forceFrame(conn);
  return conn.eval(`(() => {
    const colors = ${jsonArg(INK_TARGETS)};
    ${FILL_BLEND_HELPERS_SRC}
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')];
    const counts = Object.fromEntries(colors.map((c) => [c.name, 0]));
    let scanned = 0;
    const dump = [];
    let bgReported = null;
    for (const cv of canvases) {
      const ctx = cv.getContext('2d');
      if (!ctx) continue;
      let img;
      try { img = ctx.getImageData(0, 0, cv.width, cv.height); } catch { continue; }
      scanned += cv.width * cv.height;
      const d = img.data;
      const bg = detectBg(d, cv.width, cv.height);
      const bgOpaque = bg.mode === 'opaque';
      if (!bgReported) bgReported = bg;
      const buckets = new Map();
      for (let i = 0; i < d.length; i += 4) {
        const a = d[i + 3];
        if (a === 0) continue;
        const r = d[i], g = d[i + 1], b = d[i + 2];
        for (const c of colors) {
          // 不透明画布：填充是「墨迹色以低 alpha 叠加在背景上」的混色，用背景自适应
          // 判定（k 带与透明基线的 aMin/aMax 对应）；透明画布逻辑一字不变。
          if (c.fillBlend && bgOpaque) {
            if (fillBlendHit(r, g, b, c.rgb, bg.rgb)) { counts[c.name] += 1; break; }
            continue;
          }
          if (a >= c.aMin && a <= c.aMax
            && Math.abs(r - c.rgb[0]) <= c.tol && Math.abs(g - c.rgb[1]) <= c.tol && Math.abs(b - c.rgb[2]) <= c.tol) {
            counts[c.name] += 1;
            break;
          }
        }
        if (${withDump ? 'true' : 'false'}) {
          const key = (r >> 4) + ',' + (g >> 4) + ',' + (b >> 4) + ',' + (a >> 6);
          const s = buckets.get(key);
          if (s) s.n += 1;
          else buckets.set(key, { rgb: [r, g, b], a, n: 1 });
        }
      }
      if (${withDump ? 'true' : 'false'}) {
        dump.push({ w: cv.width, h: cv.height, bg, top: [...buckets.values()].sort((x, y) => y.n - x.n).slice(0, 10) });
      }
    }
    counts.__canvases = canvases.length;
    counts.__scannedPx = scanned;
    counts.__bg = bgReported ? { mode: bgReported.mode, rgb: bgReported.rgb, alpha: bgReported.alpha } : null;
    if (${withDump ? 'true' : 'false'}) counts.__dump = dump;
    return counts;
  })()`);
}
// keep measuring until the canvas bitmaps satisfy `ok` (each attempt follows a paint flush)
async function settledPixels(conn, ok, timeoutMs = 12000) {
  // initial quiet settle: mimic a user pausing to look before touching anything
  await sleep(6000);

  const t0 = Date.now();
  let px = null;
  let first = true;
  while (Date.now() - t0 < timeoutMs) {
    await flushPaint(conn);
    px = await countInk(conn, first);
    if (first) {
      note('first-attempt canvas histogram', px.__dump ?? null);
      first = false;
    }
    if (!ok || ok(px)) return px;
    // brief quiet window; forceFrame above already ran the pending paint
    await sleep(1200);
  }
  return px;
}
// estimate number of visible bars: union opaque candle-coloured columns over scanlines of
// the pane canvas bitmaps, count runs. `coverage` flags merged runs at high density.

/** 蜡烛墨迹的水平范围：找最右一列的蜡烛像素（用于判断右侧是否留白）。 */
/** 蜡烛墨迹的水平范围：找最右一列的蜡烛像素（用于判断右侧是否留白）。 */
async function candleInkExtent(conn) {
  return conn.eval(`(() => {
    const near = (a, b, tol) => Math.abs(a - b) <= tol;
    // 深色主题的蜡烛是 (77,143,90)/(184,76,76)，浅色主题是 (0,150,136)/(239,83,80) 一类，
    // 这里按「绿/红且饱和度够高」宽松匹配，两种主题都能认出来。
    ${FILL_BLEND_HELPERS_SRC}
    const isCandle = (r, g, b) => {
      const greenish = g > r + 20 && g > b + 10 && g > 90;
      const reddish = r > g + 40 && r > b + 30 && r > 120;
      return greenish || reddish;
    };
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
      .filter((cv) => cv.width >= 200 && cv.height >= 100);
    let minCol = Infinity, maxCol = -1, width = 0;
    for (const cv of canvases) {
      const ctx = cv.getContext('2d');
      if (!ctx) continue;
      let img;
      try { img = ctx.getImageData(0, 0, cv.width, cv.height); } catch { continue; }
      const d = img.data, w = cv.width, h = cv.height;
      const bg = detectBg(d, w, h);
      const bgRgb = bg.mode === 'opaque' ? bg.rgb : null;
      width = Math.max(width, w);
      for (let y = 0; y < h; y++) {
        const row = y * w * 4;
        for (let x = 0; x < w; x++) {
          const i = row + x * 4;
          if (d[i + 3] < 200) continue;
          const r = d[i], g = d[i + 1], b = d[i + 2];
          if (!isCandle(r, g, b)) continue;
          // 不透明画布上排除趋势填充混色（bg+低 alpha*线色），否则填充会冒充蜡烛列
          if (bgRgb && (fillBlendHit(r, g, b, [232, 74, 84], bgRgb) || fillBlendHit(r, g, b, [0, 184, 131], bgRgb))) continue;
          if (x < minCol) minCol = x;
          if (x > maxCol) maxCol = x;
        }
      }
    }
    return { minCol: minCol === Infinity ? null : minCol, maxCol, width, canvases: canvases.length };
  })`);
}

async function estimateVisibleBars(conn) {
  await forceFrame(conn);
  return conn.eval(`(() => {
    const near = (a, b, tol) => Math.abs(a - b) <= tol;
    const isCandle = (r, g, b) =>
      (near(r, 77, 6) && near(g, 143, 6) && near(b, 90, 6)) ||
      (near(r, 184, 6) && near(g, 76, 6) && near(b, 76, 6)) ||
      (near(r, 44, 6) && near(g, 129, 6) && near(b, 80, 6)) ||
      (near(r, 179, 6) && near(g, 76, 6) && near(b, 69, 6));
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
      .filter((cv) => cv.width >= 500 && cv.height >= 200);
    let best = 0, bestCoverage = 0;
    for (const cv of canvases) {
      const ctx = cv.getContext('2d');
      if (!ctx) continue;
      let img;
      try { img = ctx.getImageData(0, 0, cv.width, cv.height); } catch { continue; }
      const d = img.data;
      const w = cv.width, h = cv.height;
      const col = new Uint8Array(w);
      for (const frac of [0.3, 0.4, 0.5, 0.6, 0.7]) {
        const y = Math.floor(h * frac) * w * 4;
        for (let x = 0; x < w; x++) {
          const i = y + x * 4;
          if (d[i + 3] >= 200 && isCandle(d[i], d[i + 1], d[i + 2])) col[x] = 1;
        }
      }
      let n = 0, inked = 0, inRun = false;
      for (let x = 0; x < w; x++) {
        if (col[x]) inked += 1;
        if (col[x] && !inRun) { n += 1; inRun = true; }
        else if (!col[x]) inRun = false;
      }
      const coverage = inked / w;
      if (n > best || (n === best && coverage > bestCoverage)) { best = n; bestCoverage = coverage; }
    }
    return { bars: best, coverage: Number(bestCoverage.toFixed(3)) };
  })()`);
}
// column-wise bull/bear colour presence -> alternation + visible break detection (opaque ink)
async function lineColumnProfile(conn) {
  await forceFrame(conn);
  return conn.eval(`(() => {
    const near = (a, b, tol) => Math.abs(a - b) <= tol;
    const bull = (r, g, b) => near(r, 232, 10) && near(g, 74, 10) && near(b, 84, 10);
    const bear = (r, g, b) => near(r, 0, 10) && near(g, 184, 10) && near(b, 131, 10);
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
      .filter((cv) => cv.width >= 500 && cv.height >= 200);
    const cols = new Map();
    for (const cv of canvases) {
      const ctx = cv.getContext('2d');
      if (!ctx) continue;
      let img;
      try { img = ctx.getImageData(0, 0, cv.width, cv.height); } catch { continue; }
      const d = img.data;
      const w = cv.width, h = cv.height;
      for (let y = 0; y < h; y += 4) {
        const row = y * w * 4;
        for (let x = 0; x < w; x++) {
          const i = row + x * 4;
          if (d[i + 3] < 200) continue;
          let e = cols.get(x);
          if (!e) { e = { bull: 0, bear: 0 }; cols.set(x, e); }
          if (bull(d[i], d[i + 1], d[i + 2])) e.bull++;
          else if (bear(d[i], d[i + 1], d[i + 2])) e.bear++;
        }
      }
    }
    const xs = [...cols.keys()].sort((a, b) => a - b);
    let transitions = 0, last = null, bullCols = 0, bearCols = 0;
    for (const x of xs) {
      const e = cols.get(x);
      const kind = e.bull > 0 ? 'bull' : (e.bear > 0 ? 'bear' : null);
      if (kind === 'bull') bullCols++;
      if (kind === 'bear') bearCols++;
      if (kind && last && kind !== last) transitions++;
      if (kind) last = kind;
    }
    return { transitions, bullCols, bearCols };
  })()`);
}

// ---- E4 additions: per-column ink profile, zoom/alignment probes (pixel-space) ----

// Column ink profile over the main-chart canvases (opaque ink only, a >= 200):
// candle-coloured runs (one per bar slot) + per-column pixel counts for the named colours.
// Scans every row, so bars squashed near a pane edge are still found.
const COLUMN_INKS = {
  bullLine: { rgb: [232, 74, 84], tol: 10 },   // #E84A54
  bearLine: { rgb: [0, 184, 131], tol: 10 },   // #00B883
  markerGreen: { rgb: [76, 175, 80], tol: 10 },  // #4CAF50
  markerRed: { rgb: [255, 82, 82], tol: 10 },  // #FF5252
  gapProbe: { rgb: [255, 0, 255], tol: 10 },   // #FF00FF
  gapDots: { rgb: [0, 255, 255], tol: 10 },    // #00FFFF
};
async function columnInkProfile(conn, names) {
  await forceFrame(conn);
  return conn.eval(`(() => {
    const names = ${jsonArg(names)};
    const palette = ${jsonArg(COLUMN_INKS)};
    const near = (a, b, tol) => Math.abs(a - b) <= tol;
    const isCandle = (r, g, b) =>
      (near(r, 77, 6) && near(g, 143, 6) && near(b, 90, 6)) ||
      (near(r, 184, 6) && near(g, 76, 6) && near(b, 76, 6)) ||
      (near(r, 44, 6) && near(g, 129, 6) && near(b, 80, 6)) ||
      (near(r, 179, 6) && near(g, 76, 6) && near(b, 69, 6));
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')]
      .filter((cv) => cv.width >= 200 && cv.height >= 100);
    const colorCols = Object.fromEntries(names.map((n) => [n, new Map()]));
    const colCandle = new Map();
    for (const cv of canvases) {
      const ctx = cv.getContext('2d');
      if (!ctx) continue;
      let img;
      try { img = ctx.getImageData(0, 0, cv.width, cv.height); } catch { continue; }
      const d = img.data;
      const w = cv.width, h = cv.height;
      for (let y = 0; y < h; y++) {
        const row = y * w * 4;
        for (let x = 0; x < w; x++) {
          const i = row + x * 4;
          const a = d[i + 3];
          if (a < 200) continue;
          const r = d[i], g = d[i + 1], b = d[i + 2];
          if (isCandle(r, g, b)) colCandle.set(x, (colCandle.get(x) ?? 0) + 1);
          for (let k = 0; k < names.length; k++) {
            const c = palette[names[k]];
            if (Math.abs(r - c.rgb[0]) <= c.tol && Math.abs(g - c.rgb[1]) <= c.tol && Math.abs(b - c.rgb[2]) <= c.tol) {
              const m = colorCols[names[k]];
              m.set(x, (m.get(x) ?? 0) + 1);
            }
          }
        }
      }
    }
    // merge adjacent candle columns into runs (1px gap tolerance for anti-aliasing)
    const xs = [...colCandle.keys()].sort((a, b) => a - b);
    const runs = [];
    let start = -9, prev = -9, ink = 0;
    const flush = () => { if (start >= 0) runs.push({ x0: start, x1: prev, cx: Math.round((start + prev) / 2), ink }); };
    for (const x of xs) {
      if (start < 0) { start = x; prev = x; ink = colCandle.get(x); continue; }
      if (x - prev <= 2) { prev = x; ink += colCandle.get(x); continue; }
      flush(); start = x; prev = x; ink = colCandle.get(x);
    }
    flush();
    const colors = {};
    for (const n of names) colors[n] = Object.fromEntries(colorCols[n]);
    const maxW = Math.max(...canvases.map((cv) => cv.width));
    const candle = [];
    for (let x = 0; x < maxW; x++) candle.push(colCandle.get(x) ?? 0);
    return { runs, colors, candle, canvasCount: canvases.length };
  })()`);
}
function slotInk(colorMap, from, to) {
  let total = 0;
  const perCol = {};
  for (const [xs, n] of Object.entries(colorMap ?? {})) {
    const x = Number(xs);
    if (x >= from && x <= to) { total += n; perCol[xs] = n; }
  }
  return { total, perCol };
}
// bars 0..9 of the real strategy: bear is 0.0 at bar 0, null bars 1..8, real from bar 9.
// NOTE (E4): the backend publishes strategy points only for compute indices >= warmup
// (120), so bars 1..8 are never published to the chart and the bar-0 gap cannot be
// pixel-verified on a live session. The equivalent property is verified on the real
// session's own null gaps (segments flanked by published values) below, and the exact
// [10,10,null,null,null,10,10] pattern is verified on instrument C.
// Bar↔column mapping is pixel-based: pan until the view clamps at the data start, then
// the candle blob span covers session bars 0..barCount-1 exactly (no crosshair reads —
// the legend mapping proved unreliable at fitContent density).
// One real wheel zoom tick. CDP's Input.dispatchMouseEvent(mouseWheel) is tried first;
// if it produces no visible effect (observed in this headless setup against the app's
// pane stacking), the same DOM WheelEvent a real user wheel produces is dispatched
// directly on the chart's pane canvas so LWC's own wheel handler processes it.
async function dragPan(conn, rect, dir) {
  const cx = Math.round(rect.x + rect.w / 2);
  const cy = Math.round(rect.y + rect.h / 2);
  await conn.eval(`(() => {
    window.__e4drag = { down: 0, move: 0, up: 0 };
    const host = document.querySelector('[data-testid="chart-main"]');
    host.addEventListener('mousedown', () => { window.__e4drag.down += 1; }, { capture: true });
    host.addEventListener('mousemove', () => { window.__e4drag.move += 1; }, { capture: true });
    host.addEventListener('mouseup', () => { window.__e4drag.up += 1; }, { capture: true });
  })()`);
  await conn.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: cx, y: cy, button: 'left', clickCount: 1 });
  const steps = 10;
  const dx = Math.round((rect.w * 0.55) / steps) * dir;
  for (let i = 1; i <= steps; i++) {
    await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: cx + dx * i, y: cy, button: 'left', buttons: 1 });
    await sleep(40);
  }
  await conn.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: cx + dx * steps, y: cy, button: 'left', clickCount: 1 });
  await sleep(500);
  const counts = await conn.eval('window.__e4drag ?? null');
  globalThis.__lastDragDiag = { counts, canvasX: cx - Math.round(rect.x), canvasY: cy - Math.round(rect.y), dxSteps: dx };
}
async function wheelZoomTick(conn, rect, deltaY, forceDom) {
  const px = Math.round(rect.x + rect.w / 2);
  const py = Math.round(rect.y + rect.h / 2);
  if (!forceDom) {
    await conn.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: px, y: py, deltaX: 0, deltaY });
    await sleep(150);
    return 'cdp';
  }
  await conn.eval(`(() => {
    const canvases = [...document.querySelectorAll('[data-testid="chart-main"] canvas')];
    const canvas = canvases.sort((a, b) => b.width * b.height - a.width * a.height)[0];
    const t = canvas ?? document.querySelector('[data-testid="chart-main"]');
    t.dispatchEvent(new WheelEvent('wheel', { deltaX: 0, deltaY: ${deltaY}, clientX: ${px}, clientY: ${py}, bubbles: true, cancelable: true, view: window }));
  })()`);
  await sleep(150);
  return 'dom';
}
// Real-strategy segment checks at full view (session bars 0..expectBars-1 clamped):
// every null gap between published segments must carry zero line ink, and the flanking
// segments must carry ink in their first/last bars' columns.
function buildGapChecks(pointsBySeries, barCount, openTimes) {
  const out = {};
  for (const sid of ['bull', 'bear']) {
    const pts = pointsBySeries.get(sid) ?? new Map();
    const valAt = (i) => (i < 0 || i >= barCount ? null : (pts.has(openTimes[i]) ? pts.get(openTimes[i]) : null));
    const segs = [];
    let i = 0;
    while (i < barCount) {
      if (valAt(i) == null) { i += 1; continue; }
      const start = i;
      while (i < barCount && valAt(i) != null) i += 1;
      segs.push({ start, end: i - 1 });
    }
    const gaps = [];
    for (let k = 1; k < segs.length; k++) {
      gaps.push({ series: sid, start: segs[k - 1].end + 1, end: segs[k].start - 1, leftSeg: segs[k - 1], rightSeg: segs[k] });
    }
    gaps.sort((a, b) => (b.end - b.start) - (a.end - a.start));
    out[sid] = { segments: segs, gaps };
  }
  return out;
}
// Calibrate the true bar↔column mapping from the rendered pixels:
// grid-search (b0 = bar index at x=0, s = px per bar) maximizing the correlation between
// the observed candle-ink column profile and the dataset's bar ranges (high-low), then
// validate against the rendered bull/bear line segments (known published bars).
// The chart pane shows the MARKET candles (a window of the dataset), not the study
// session's full candle list — the mapping must be measured, not assumed.
function calibrateMapping(prof, datasetBars, lineColors, published, label, seeds) {
  const candle = prof.candle;
  const width = candle.length;
  const smooth = (arr, r) => arr.map((_, i) => {
    let acc = 0, n = 0;
    for (let k = i - r; k <= i + r; k++) { if (k >= 0 && k < arr.length) { acc += arr[k]; n += 1; } }
    return acc / Math.max(1, n);
  });
  const obs = smooth(candle, 2);
  const range = datasetBars.map((b) => Number(b.high) - Number(b.low));
  let best = { corr: -2, b0: 0, s: 0 };
  const sampleCount = 160;
  const minSamples = 14;
  const corrAt = (b0, s) => {
    let sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, n = 0;
    for (let k = 0; k < sampleCount; k++) {
      const i = Math.round((k / (sampleCount - 1)) * (datasetBars.length - 1));
      const x = Math.round(b0 + i * s);
      if (x < 2 || x >= width - 2) continue;
      const ox = (obs[x - 1] + obs[x] + obs[x + 1]) / 3;
      const y = range[i];
      sx += ox; sy += y; sxx += ox * ox; syy += y * y; sxy += ox * y; n += 1;
    }
    if (n < minSamples) return -2;
    const cov = sxy / n - (sx / n) * (sy / n);
    const vx = sxx / n - (sx / n) ** 2;
    const vy = syy / n - (sy / n) ** 2;
    return cov / Math.sqrt(Math.max(1e-12, vx * vy));
  };
  // seeded candidates first (deterministic view transformations: fitContent window and
  // 1.1x-per-tick wheel zoom keep the mapping predictable); a seed is accepted only when
  // its correlation is decent AND the known line segments validate it
  for (const seed of (Array.isArray(seeds) ? seeds : (seeds ? [seeds] : []))) {
    if (!seed || !(seed.s > 0)) continue;
    let seedBest = { corr: -2, b0: seed.b0, s: seed.s };
    const dbRange = Math.max(6, seed.s * 4);
    const dbStep = Math.max(0.25, seed.s / 40);
    for (let db = -dbRange; db <= dbRange; db += dbStep) {
      for (let ds = seed.s * 0.8; ds <= seed.s * 1.25; ds += seed.s * 0.01) {
        const c = corrAt(seed.b0 + db, ds);
        if (c > seedBest.corr) seedBest = { corr: c, b0: seed.b0 + db, s: ds };
      }
    }
    // 接受标准以「已知线段验证」为准：C 探针标的的蜡烛全为等高平线，蜡烛
    // 相关性本身无信号（可能为随机低值）；A 标的行情波形自相似，相关性存在
    // 多个假峰。两种情况下唯一可靠的判据都是发布线段与观测墨迹的吻合。
    const done = finishCalibration(seedBest, lineColors, published, width, seedBest.b0, seedBest.s, datasetBars.length, label, 'seeded');
    if (done.validated) return done;
  }
  const peaks = [];
  for (let b0 = -1600; b0 <= 400; b0 += 1) {
    for (let s = 1.0; s <= 14.0; s += 0.1) {
      let sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, n = 0;
      for (let k = 0; k < sampleCount; k++) {
        const i = Math.round((k / (sampleCount - 1)) * (datasetBars.length - 1));
        const x = Math.round(b0 + i * s);
        if (x < 2 || x >= width - 2) continue;
        const ox = (obs[x - 1] + obs[x] + obs[x + 1]) / 3;
        const y = range[i];
        sx += ox; sy += y; sxx += ox * ox; syy += y * y; sxy += ox * y; n += 1;
      }
      if (n < minSamples) continue;
      const cov = sxy / n - (sx / n) * (sy / n);
      const vx = sxx / n - (sx / n) ** 2;
      const vy = syy / n - (sy / n) ** 2;
      const c = cov / Math.sqrt(Math.max(1e-12, vx * vy));
      if (c > 0.6) peaks.push({ corr: c, b0, s });
      if (c > best.corr) best = { corr: c, b0, s };
    }
  }
  peaks.sort((a, b) => b.corr - a.corr);
  const chosen = [];
  for (const pk of peaks) {
    if (chosen.some((ch) => Math.abs(ch.b0 - pk.b0) <= 10 && Math.abs(ch.s - pk.s) <= 0.3)) continue;
    chosen.push(pk);
    let refined = { corr: -2, b0: pk.b0, s: pk.s };
    for (let db = pk.b0 - 1.5; db <= pk.b0 + 1.5; db += 0.05) {
      for (let ds = Math.max(0.5, pk.s - 0.2); ds <= pk.s + 0.2; ds += 0.0025) {
        const c = corrAt(db, ds);
        if (c > refined.corr) refined = { corr: c, b0: db, s: ds };
      }
    }
    const done = finishCalibration(refined, lineColors, published, width, refined.b0, refined.s, datasetBars.length, label, 'global-validated');
    if (done.validated) return done;
  }
  for (let b0 = best.b0 - 1.5; b0 <= best.b0 + 1.5; b0 += 0.05) {
    for (let s = Math.max(0.5, best.s - 0.2); s <= best.s + 0.2; s += 0.0025) {
      let sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, n = 0;
      for (let k = 0; k < sampleCount; k++) {
        const i = Math.round((k / (sampleCount - 1)) * (datasetBars.length - 1));
        const x = Math.round(b0 + i * s);
        if (x < 2 || x >= width - 2) continue;
        const ox = (obs[x - 1] + obs[x] + obs[x + 1]) / 3;
        const y = range[i];
        sx += ox; sy += y; sxx += ox * ox; syy += y * y; sxy += ox * y; n += 1;
      }
      if (n < minSamples) continue;
      const cov = sxy / n - (sx / n) * (sy / n);
      const vx = sxx / n - (sx / n) ** 2;
      const vy = syy / n - (sy / n) ** 2;
      const c = cov / Math.sqrt(Math.max(1e-12, vx * vy));
      if (c > best.corr) best = { corr: c, b0, s };
    }
  }
  return finishCalibration(best, lineColors, published, width, best.b0, best.s, datasetBars.length, label, 'global');
}

function finishCalibration(best, lineColors, published, width, b0Used, sUsed, datasetBarCount, label, mode) {
  const best2 = { corr: best.corr, b0: b0Used, s: sUsed };
  // validate with the published line segments: per published bar, its slot must contain
  // observed ink (works for continuous lines AND point-like dots); observed ink far from
  // every published bar counts as extra
  let validated = true;
  const validation = {};
  const halfSlot = Math.max(1, Math.ceil(best2.s / 2));
  const fv = Math.max(0, Math.ceil(-best2.b0 / best2.s));
  const lv = Math.min(datasetBarCount - 1, Math.floor((width - 1 - best2.b0) / best2.s));
  for (const [inkName, points] of (published instanceof Map ? published.entries() : Object.entries(published ?? {}))) {
    const obsCols = Object.keys(lineColors[inkName] ?? {}).map(Number);
    // 只验证当前视窗内发布的 bar：视窗外的值不在画布上，不能算 miss。
    // 视窗内没有任何已发布 bar 的映射视为无效（我们的检查状态总有已发布段可见）
    const withValue = points.filter(([barIdx, v]) => v != null && barIdx >= fv && barIdx <= lv);
    if (withValue.length === 0) {
      validation[inkName] = { hitRate: 0, extraRate: obsCols.length ? 1 : 0 };
      validated = false;
      continue;
    }
    if (withValue.length === 0) continue;
    const xMin = Math.min(...obsCols, width);
    const xMax = Math.max(...obsCols, -1);
    if (xMax < xMin) {
      validation[inkName] = { hitRate: 0, extraRate: 1 };
      validated = false;
      continue;
    }
    let hitBars = 0;
    for (const [barIdx] of withValue) {
      const xc = best2.b0 + barIdx * best2.s;
      if (xc + halfSlot < xMin || xc - halfSlot > xMax) continue;
      const from = Math.max(xMin, Math.floor(xc - halfSlot));
      const to = Math.min(xMax, Math.ceil(xc + halfSlot));
      let has = false;
      for (const x of obsCols) if (x >= from && x <= to) { has = true; break; }
      if (has) hitBars += 1;
    }
    let extraCols = 0;
    for (const x of obsCols) {
      const nearBar = withValue.some(([barIdx]) => Math.abs(best2.b0 + barIdx * best2.s - x) <= halfSlot);
      if (!nearBar) extraCols += 1;
    }
    const hitRate = hitBars / withValue.length;
    const extraRate = obsCols.length ? extraCols / obsCols.length : 0;
    validation[inkName] = { hitRate: Number(hitRate.toFixed(3)), extraRate: Number(extraRate.toFixed(3)) };
    if (hitRate < 0.8 || extraRate > 0.3) validated = false;
  }
  const firstVisibleBar = Math.max(0, Math.ceil(-best2.b0 / best2.s));
  const lastVisibleBar = Math.min(datasetBarCount - 1, Math.floor((width - 1 - best2.b0) / best2.s));
  return {
    b0: best2.b0,
    s: best2.s,
    corr: Number(best2.corr.toFixed(4)),
    validated,
    validation,
    mode,
    barX: (i) => best2.b0 + i * best2.s,
    firstVisibleBar,
    lastVisibleBar,
    barsInView: Math.max(1, lastVisibleBar - firstVisibleBar + 1),
    width,
    label,
  };
}
// Recalibrate the mapping from the current pixels.
async function recalibrate(conn, bars, published, label, seed) {
  const prof = await columnInkProfile(conn, ['bullLine', 'bearLine', 'markerGreen', 'markerRed']);
  const cal = calibrateMapping(prof, bars.slice(0, 500), prof.colors, published, label, seed);
  return { cal, prof, candleCols: prof.candle };
}
// Align sampled bars + event anchors against a freshly calibrated mapping. Each sampled
// bar's ±2px column must show the snapshot's own bull/bear ink iff the point is non-null;
// each anchor column must show its marker colour.
async function alignmentCheck(conn, rect, label, expected, anchors, openTimes, published, datasetBars, seed) {
  const { cal, prof } = await recalibrate(conn, datasetBars.slice(0, 500), published, `${label}-cal`, seed);
  return alignmentRows(conn, label, expected, anchors, openTimes, cal, prof);
}
// rows/anchors given an explicit calibration (e.g. derived by profile shift after a pan)
function alignmentRows(conn, label, expected, anchors, openTimes, cal, prof) {
  const runs = prof.runs;
  if (!runs || runs.length < 2) throw new Fatal(`${label}: fewer than 2 candle column runs found`);
  const { firstVisibleBar, barsInView } = cal;
  const rows = [];
  const candidates = [...new Set([1, 2, 3, 4, 5, 6, 7, 8].map((k) => firstVisibleBar + Math.round((k / 9) * (barsInView - 1))))]
    .filter((bi) => bi >= 0 && bi < openTimes.length && expected.has(openTimes[bi]));
  const withValue = candidates.filter((bi) => expected.get(openTimes[bi]).bull != null || expected.get(openTimes[bi]).bear != null);
  const withNull = candidates.filter((bi) => expected.get(openTimes[bi]).bull == null || expected.get(openTimes[bi]).bear == null);
  // 全序列仿射校准在换段（SuperTrend 翻转）附近有 ~1 根 bar 的误差：段端点那一列
  // 的墨迹会落在相邻 bar 槽内，用 ±2px 的紧窗判定会把量测误差记成渲染缺陷。
  // 换段行为由 S11a 受控探针（probe/dots 逐 bar 图案 + 段间 0 像素）和下方
  // null-gap 检查负责；这里只采样「同段内部」的 bar（两侧邻居同值）。
  const sameSeries = (a, b) => (a == null) === (b == null);
  const stable = (bi) => {
    if (bi < 1 || bi >= openTimes.length - 1) return false;
    const cur = expected.get(openTimes[bi]);
    const prev = expected.get(openTimes[bi - 1]);
    const next = expected.get(openTimes[bi + 1]);
    if (!prev || !next) return false;
    return sameSeries(cur.bull, prev.bull) && sameSeries(cur.bull, next.bull)
      && sameSeries(cur.bear, prev.bear) && sameSeries(cur.bear, next.bear);
  };
  const pickedBars = new Set(withValue.filter(stable).slice(0, 4));
  const nullCandidates = withNull.filter(stable);
  if (nullCandidates.length > 0) pickedBars.add(nullCandidates[Math.floor(nullCandidates.length / 2)]);
  if (pickedBars.size === 0) pickedBars.add(withValue[0]);
  for (const barIndex of [...pickedBars].sort((a, b) => a - b)) {
    const t = openTimes[barIndex];
    const exp = expected.get(t);
    const cx = Math.round(cal.barX(barIndex));
    const tight = { from: cx - 2, to: cx + 2 };
    const bull = slotInk(prof.colors.bullLine, tight.from, tight.to);
    const bear = slotInk(prof.colors.bearLine, tight.from, tight.to);
    rows.push({
      barIndex, cx, t, checked: true,
      bullExpected: exp.bull, bullPx: bull.total,
      bearExpected: exp.bear, bearPx: bear.total,
      pass: (exp.bull == null ? bull.total === 0 : bull.total > 0)
        && (exp.bear == null ? bear.total === 0 : bear.total > 0),
    });
  }
  const lo = openTimes[firstVisibleBar];
  const hi = openTimes[Math.min(openTimes.length - 1, firstVisibleBar + barsInView - 1)];
  const inRange = anchors.filter((a) => a.anchorTime >= lo && a.anchorTime <= hi);
  const picked = [];
  const stride = Math.max(1, Math.floor(inRange.length / 3));
  for (let k = 0; k < inRange.length && picked.length < 3; k += stride) picked.push(inRange[k]);
  const anchorRows = [];
  for (const a of picked) {
    const barIndex = openTimes.indexOf(a.anchorTime);
    const cx = Math.round(cal.barX(barIndex));
    const half = Math.max(3, Math.round(cal.s / 2));
    const ink = slotInk(prof.colors[a.ink], cx - half, cx + half);
    const wide = slotInk(prof.colors[a.ink], cx - Math.max(half * 3, 12), cx + Math.max(half * 3, 12));
    anchorRows.push({
      anchorTime: a.anchorTime, kind: a.kind, order: a.order, ink: a.ink, barIndex, cx,
      px: ink.total, widePx: wide.total, perCol: ink.perCol,
      pass: ink.total > 0,
    });
  }
  return {
    label, candleRuns: runs.length, barsInView, spacing: Number(cal.s.toFixed(2)),
    firstVisibleBar, lastVisibleBar: cal.lastVisibleBar,
    calibration: { b0: Number(cal.b0.toFixed(2)), s: Number(cal.s.toFixed(3)), corr: cal.corr, validated: cal.validated, validation: cal.validation, mode: cal.mode },
    rows, anchorRows, anchorsInRange: inRange.length,
  };
}
// Repaint recovery: in an idle headless browser Lightweight Charts' scheduled repaints can
// lag behind its data changes, leaving canvas bitmaps partially drawn. The one interaction
// that demonstrably forces a full, correct repaint is toggling a study layer off and back
// on through the layer panel (real UI, net-zero state change). Never scrolls (scrolling
// would invalidate cached chart geometry); falls back to a neutral click when the layer
// panel is absent; parks the pointer off the chart afterwards.
async function flushPaint(conn) {
  const toggleRect = await getRectNoScroll(conn, `document.querySelector('[data-testid="chart-layer-series-s0-bear"]')`).catch(() => null);
  const visible = toggleRect && toggleRect.x >= 0 && toggleRect.y >= 0
    && toggleRect.x + toggleRect.w <= VIEW_W && toggleRect.y + toggleRect.h <= VIEW_H;
  if (visible) {
    const target = `document.querySelector('[data-testid="chart-layer-series-s0-bear"]')`;
    for (const step of ['flush off', 'flush on']) {
      const rect = await getRectNoScroll(conn, target);
      if (!rect) break;
      const x = Math.round(rect.x + rect.w / 2);
      const y = Math.round(rect.y + rect.h / 2);
      await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
      await conn.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
      await conn.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
      await sleep(250);
    }
  } else {
    const timeRect = await getRectNoScroll(conn, `document.querySelector('.chart-ohlc-time')`).catch(() => null);
    if (timeRect) {
      const x = Math.round(timeRect.x + Math.min(40, timeRect.w / 2));
      const y = Math.round(timeRect.y + timeRect.h / 2);
      await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
      await conn.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
      await conn.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
    }
  }
  await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 6, y: 6, button: 'none' });
  await sleep(400);
}
process.on('unhandledRejection', (err) => {
  console.error('[warn] unhandled rejection (continuing):', redactText(String(err)).slice(0, 300));
});

// ---------- DOM probes ----------
const DOM = {
  statusBadge: `document.querySelector('[data-testid="chart-study-status"]')?.textContent ?? null`,
  layersExists: `!!document.querySelector('[data-testid="chart-study-layers"]')`,
  layersText: `document.querySelector('[data-testid="chart-study-layers"]')?.textContent ?? ''`,
  layersError: `document.querySelector('[data-testid="chart-study-layers"] .field-error')?.textContent ?? null`,
  signalLegend: `document.querySelector('[data-testid="chart-signal-legend"]')?.textContent ?? null`,
  ohlcTime: `document.querySelector('.chart-ohlc-time')?.textContent ?? ''`,
  ohlcText: `document.querySelector('.chart-ohlc')?.textContent ?? ''`,
  layerCounts: `(() => {
    const out = {};
    for (const g of ['reversal', 'entry', 'exit']) {
      const el = document.querySelector('[data-testid="chart-layer-events-s0-' + g + '"]');
      out[g] = el ? { badge: el.querySelector('.badge')?.textContent ?? null, checked: el.querySelector('input')?.checked ?? null } : null;
    }
    return out;
  })()`,
  strategyBlockCount: `document.querySelectorAll('[data-testid$="-bull"]').length`,
  bullToggleCount: `document.querySelectorAll('[data-testid="chart-layer-series-s0-bull"]').length`,
  hl2ToggleExists: `!!document.querySelector('[data-testid="chart-layer-series-s0-hl2"]')`,
  fillToggles: `[...document.querySelectorAll('[data-testid^="chart-layer-fill-s0-"]')].map((el) => el.getAttribute('data-testid'))`,
  seriesToggles: `[...document.querySelectorAll('[data-testid^="chart-layer-series-s0-"]')].map((el) => el.getAttribute('data-testid'))`,
};

// The access token lives 15 minutes; long runs outlive it, so re-login through the real
// UI before late steps that navigate to a fresh instrument page.
// Navigate to the instrument page; if the 15-minute access token has expired the app
// bounces to the login form — log in through the real UI and retry the navigation once.
async function openInstrument(conn, label, instrId, symbol) {
  const url = `${BASE}/markets/crypto/${encodeURIComponent(instrId)}`;
  for (let attempt = 1; attempt <= 2; attempt++) {
    await conn.send('Page.navigate', { url });
    const state = await waitFor(`${label}: instrument head or login form (attempt ${attempt})`, async () => {
      const head = await conn.eval(`document.querySelector('.instrument-title')?.textContent ?? ''`);
      if (typeof head === 'string' && head.includes(symbol)) return 'head';
      const form = await conn.eval(`!!document.querySelector('form.login-card input[name=account]')`);
      if (form) return 'login';
      return null;
    }, 60000);
    if (state === 'head') return;
    await sleep(300);
    await typeInto(conn, `document.querySelector('form.login-card input[name=account]')`, EMAIL, `${label}: account input`);
    await typeInto(conn, `document.querySelector('form.login-card input[name=password]')`, PASSWORD, `${label}: password input`);
    await clickEl(conn, `document.querySelector('form.login-card button[type=submit]')`, `${label}: login submit`);
    await waitFor(`${label}: post-login redirect to /markets`, () => pathOf(conn), 30000,
      (v) => typeof v === 'string' && v.startsWith('/markets'));
  }
  throw new Fatal(`${label}: instrument page never rendered after re-login`);
}

// ---------- main scenario ----------
let chromeVersion = null;
let exitCode = 0;
const timings = { start: new Date().toISOString() };

async function runScenario() {
  const ver = await waitForDevtools();
  chromeVersion = ver.Browser;
  const tab = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?about:blank`, { method: 'PUT' })).json();
  const conn = new CDP(tab.webSocketDebuggerUrl);
  await conn.ready;
  await conn.send('Page.enable');
  await conn.send('Runtime.enable');
  await conn.send('Network.enable');
  // continuous frame production: idle headless tabs emit no BeginFrames, so rAF-driven
  // canvas repaints (Lightweight Charts) would never execute; screencast keeps them flowing
  await conn.send('Page.startScreencast', { format: 'jpeg', quality: 30, maxWidth: 640, maxHeight: 400, everyFrame: true });
  conn.on('Page.screencastFrame', (p) => {
    conn.send('Page.screencastFrameAck', { sessionId: p.sessionId }).catch(() => { /* ignore */ });
  });

  const requestMeta = new Map(); // requestId -> {method, url}
  conn.on('Network.webSocketCreated', (p) => {
    // store protocol//host/path + query param NAMES only — never the raw URL with tokens
    recordWsConnection(net.wsConnections, p.url, Date.now());
  });
  conn.on('Network.requestWillBeSent', (p) => {
    if (p.request?.url?.includes('/api/')) {
      // scrub at capture time: url/postData may embed credential-bearing query strings
      requestMeta.set(p.requestId, {
        method: p.request.method,
        url: redactText(p.request.url),
        postData: p.request.postData != null ? redactText(p.request.postData) : null,
      });
    }
  });
  conn.on('Network.responseReceived', (p) => {
    const meta = requestMeta.get(p.requestId);
    if (!meta) return;
    const wantsBody = meta.url.includes('/api/v1/chart-studies/');
    if (wantsBody) {
      net.pendingBodies.set(p.requestId, { method: meta.method, url: meta.url, status: p.response.status, ts: Date.now(), postData: meta.postData });
    } else {
      pushHttp(meta.method, meta.url, p.response.status, Date.now());
    }
  });
  conn.on('Network.loadingFinished', async (p) => {
    const meta = net.pendingBodies.get(p.requestId);
    if (!meta) return;
    net.pendingBodies.delete(p.requestId);
    try {
      const body = await conn.send('Network.getResponseBody', { requestId: p.requestId });
      const text = body.base64Encoded ? Buffer.from(body.body, 'base64').toString('utf8') : body.body;
      pushHttp(meta.method, meta.url, meta.status, meta.ts, text, meta.postData);
    } catch {
      pushHttp(meta.method, meta.url, meta.status, meta.ts);
    }
  });
  conn.on('Network.webSocketHandshakeResponseReceived', (p) => {
    net.wsHandshakes.push({ status: p.response.status, ts: Date.now() });
  });
  conn.on('Network.webSocketFrameSent', (p) => {
    net.wsFrames.push({ dir: 'sent', conn: p.requestId, payload: p.response.payloadData, ts: Date.now() });
  });
  conn.on('Network.webSocketFrameReceived', (p) => {
    net.wsFrames.push({ dir: 'recv', conn: p.requestId, payload: p.response.payloadData, ts: Date.now() });
  });
  conn.on('Runtime.exceptionThrown', (p) => {
    net.pageExceptions.push(redactText(JSON.stringify(p.exceptionDetails)).slice(0, 800));
  });
  conn.on('Runtime.consoleAPICalled', (p) => {
    if (p.type === 'error') {
      net.consoleErrors.push(redactText((p.args ?? []).map((a) => a.value ?? a.description ?? '').join(' ')).slice(0, 500));
    }
  });

  const lastSnapshot = () => (net.snapshots.length > 0 ? net.snapshots[net.snapshots.length - 1] : null);
  startFrameDriver(() => conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 8, y: 8, button: 'none' }));
  const STRATEGY_SRC = readFileSync(STRATEGY_SRC_PATH, 'utf8');

  // ---------- S0 Node-side seeding ----------
  await step('S0-node-seeding', async () => {
    const reg = await apiPost('/api/v1/auth/register', { email: EMAIL, password: PASSWORD });
    assertOk('register 201', reg.status === 201, reg.status, 201);
    const login = await apiPost('/api/v1/auth/login', { email: EMAIL, password: PASSWORD });
    const token = login.json?.accessToken;
    assertOk('login yields accessToken', !!token, login.status, 200);
    if (!token) throw new Fatal('login failed during seeding');

    const bars = JSON.parse(readFileSync(DATASET, 'utf8')).bars;
    const instCsv = 'instrument_id,asset_class,venue,symbol,name,base_currency,quote_currency,product_type,status\n'
      + `${INSTR_A},CRYPTO,BINANCE,${SYMBOL_A},E2E A ${SUFFIX},BTC,USDT,SPOT,ACTIVE\n`
      + `${INSTR_B},CRYPTO,BINANCE,${SYMBOL_B},E2E B ${SUFFIX},BTC,USDT,SPOT,ACTIVE\n`
      + `${INSTR_C},CRYPTO,BINANCE,${SYMBOL_C},E2E C ${SUFFIX},BTC,USDT,SPOT,ACTIVE\n`
      + `${INSTR_D},CRYPTO,BINANCE,${SYMBOL_D},E2E D ${SUFFIX},BTC,USDT,SPOT,ACTIVE\n`;
    const impA = await importCandles(token, instCsv, candlesCsv(INSTR_A, '5m', bars.slice(0, 420)));
    assertOk('import A 5m history bars 0..419', impA.status === 200 && impA.json?.candlesUpserted === 420,
      { status: impA.status, up: impA.json?.candlesUpserted }, { status: 200, up: 420 });
    const impA1h = await importCandles(token, null, candlesCsv(INSTR_A, '1h', aggregate(bars.slice(0, 420), 12)));
    assertOk('import A 1h aggregates (35 bars)', impA1h.status === 200 && impA1h.json?.candlesUpserted === 35,
      { status: impA1h.status, up: impA1h.json?.candlesUpserted }, { status: 200, up: 35 });
    const impA1d = await importCandles(token, null, candlesCsv(INSTR_A, '1d', aggregateDaily(bars.slice(0, 420))));
    assertOk('import A 1d aggregates (2 bars, keeps page off exchange sync)', impA1d.status === 200 && impA1d.json?.candlesUpserted === 2,
      { status: impA1d.status, up: impA1d.json?.candlesUpserted }, { status: 200, up: 2 });
    // C: 20 根 —受控缺口/单点探针的标的（最后 7 根携带探针值）
    const impC = await importCandles(token, null, candlesCsv(INSTR_C, '5m', bars.slice(0, 20)));
    assertOk('import C 5m bars 0..19 (gap probe instrument)', impC.status === 200 && impC.json?.candlesUpserted === 20,
      { status: impC.status, up: impC.json?.candlesUpserted }, { status: 200, up: 20 });
    const impC1d = await importCandles(token, null, candlesCsv(INSTR_C, '1d', aggregateDaily(bars.slice(0, 20))));
    assertOk('import C 1d aggregates (1 bar, keeps page off exchange sync)', impC1d.status === 200,
      { status: impC1d.status, up: impC1d.json?.candlesUpserted }, 200);
    // D: 恰好 120 根 —预热退出标的（warmup=120 → warmingUp；再收 1 根 → ready）
    const impD = await importCandles(token, null, candlesCsv(INSTR_D, '5m', bars.slice(0, 120)));
    assertOk('import D 5m bars 0..119 (warmup exit instrument)', impD.status === 200 && impD.json?.candlesUpserted === 120,
      { status: impD.status, up: impD.json?.candlesUpserted }, { status: 200, up: 120 });
    const impD1d = await importCandles(token, null, candlesCsv(INSTR_D, '1d', aggregateDaily(bars.slice(0, 120))));
    assertOk('import D 1d aggregates (1 bar, keeps page off exchange sync)', impD1d.status === 200,
      { status: impD1d.status, up: impD1d.json?.candlesUpserted }, 200);
    const impB = await importCandles(token, null, candlesCsv(INSTR_B, '5m', bars.slice(0, 400)));
    assertOk('import B 5m history bars 0..399', impB.status === 200 && impB.json?.candlesUpserted === 400,
      { status: impB.status, up: impB.json?.candlesUpserted }, { status: 200, up: 400 });
    const impB1h = await importCandles(token, null, candlesCsv(INSTR_B, '1h', aggregate(bars.slice(0, 400), 12)));
    assertOk('import B 1h aggregates (33 bars)', impB1h.status === 200 && impB1h.json?.candlesUpserted === 33,
      { status: impB1h.status, up: impB1h.json?.candlesUpserted }, { status: 200, up: 33 });
    const impB1d = await importCandles(token, null, candlesCsv(INSTR_B, '1d', aggregateDaily(bars.slice(0, 400))));
    assertOk('import B 1d aggregates (2 bars)', impB1d.status === 200 && impB1d.json?.candlesUpserted === 2,
      { status: impB1d.status, up: impB1d.json?.candlesUpserted }, { status: 200, up: 2 });

    const ind = await apiPost('/api/v1/custom-indicators', { name: SMA_NAME, sourceText: SMA_SOURCE }, token);
    assertOk('create v1 SMA indicator 201 (overlay, key sma, #f0b90b)',
      ind.status === 201 && !!ind.json?.publicId && ind.json?.overlay === true, ind.status, 201);

    globalThis.__seed = { token, bars };
  });

  const token = globalThis.__seed.token;
  const bars = globalThis.__seed.bars;

  // ---------- S1 login through the real form + open instrument A + 5m ----------
  await step('S1-login-and-open-A', async () => {
    await conn.send('Page.navigate', { url: `${BASE}/login` });
    await waitFor('login form', () => conn.eval(`!!document.querySelector('form.login-card input[name=account]')`), 30000);
    await sleep(400);
    await typeInto(conn, `document.querySelector('form.login-card input[name=account]')`, EMAIL, 'account input');
    await typeInto(conn, `document.querySelector('form.login-card input[name=password]')`, PASSWORD, 'password input');
    const accountVal = await conn.eval(`document.querySelector('form.login-card input[name=account]')?.value`);
    assertOk('account input carries typed email', accountVal === EMAIL, accountVal, EMAIL);
    await clickEl(conn, `document.querySelector('form.login-card button[type=submit]')`, 'login submit');
    await waitFor('post-login redirect to /markets/*', () => pathOf(conn), 30000,
      (v) => typeof v === 'string' && v.startsWith('/markets'));
    await conn.send('Page.navigate', { url: `${BASE}/markets/crypto/${encodeURIComponent(INSTR_A)}` });
    await waitFor('instrument head for A', () => conn.eval(`document.querySelector('.instrument-title')?.textContent ?? ''`), 60000,
      (v) => typeof v === 'string' && v.includes(SYMBOL_A));
    // crypto default period is 日 K (seeded, so no exchange sync); the test only ever clicks 5 分 / 1 小时
    await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '5 分')`, 'period 5m');
    await waitFor('candles drawn for A 5m', async () => {
      return conn.eval(`!!document.querySelector('[data-testid="chart-main"] canvas') && document.querySelector('.chart-ohlc')?.textContent?.includes('开') && !document.querySelector('.chart-ohlc')?.textContent?.includes('—')`);
    }, 30000);
    const ohlc = await conn.eval(DOM.ohlcText);
    assertOk('OHLC legend shows values', ohlc.includes('开') && !ohlc.includes('—'), ohlc.slice(0, 120), '开…（非空）');
    await shot(conn, OUT, '01-candles-before-mount.png');
  });

  // ---------- S2 compile & import the strategy through the page, tick the indicator ----------
  await step('S2-import-strategy-and-indicator', async () => {
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略');
    await clickEl(conn, `document.querySelector('[data-testid="chart-study-import-open"]')`, 'import open');
    const textarea = `document.querySelector('[data-testid="chart-study-import-textarea"]')`;
    await typeInto(conn, textarea, STRATEGY_SRC, 'strategy textarea');
    const taLen = await conn.eval(`${textarea}?.value?.length ?? 0`);
    assertOk('textarea carries the full reference source', taLen >= STRATEGY_SRC.length - 2, taLen, STRATEGY_SRC.length);
    await waitFor('compile submit enabled', () => conn.eval(`!document.querySelector('[data-testid="chart-study-import-submit"]').disabled`), 10000, (v) => v === true);
    // a transient dev-proxy hiccup (408/500) is retried like a real user re-clicking 编译
    let resultText = '';
    for (let attempt = 1; attempt <= 3 && !resultText.includes('编译成功'); attempt++) {
      if (attempt > 1) await waitFor('result cleared for re-compile', () =>
        conn.eval(`document.querySelector('[data-testid="chart-study-import-result"]')?.textContent ?? ''`),
        15000, (v) => typeof v === 'string' && v.length === 0).catch(() => {});
      await clickEl(conn, `document.querySelector('[data-testid="chart-study-import-submit"]')`, `compile submit #${attempt}`);
      resultText = await waitFor('compile result message', () =>
        conn.eval(`document.querySelector('[data-testid="chart-study-import-result"]')?.textContent ?? ''`),
        120000, (v) => typeof v === 'string' && v.length > 0);
    }
    assertOk('import result reports success', resultText.includes('编译成功'), resultText.slice(0, 200), '编译成功…');
    const compileHttp = net.http.filter((e) => e.path === '/api/v1/chart-studies/compile');
    assertOk('POST /chart-studies/compile 201 captured', compileHttp.some((e) => e.method === 'POST' && e.status === 201),
      compileHttp.map((e) => `${e.method} ${e.status}`), 'POST 201');
    const artifact = net.compiles[net.compiles.length - 1];
    const artifactId = artifact?.artifactId;
    assertOk('compile response has artifactId', !!artifactId, artifactId, 'string');
    globalThis.__artifactId = artifactId;
    globalThis.__artifactName = artifact?.name ?? null;

    await waitFor('new artifact auto-selected in picker', () =>
      conn.eval(`document.querySelector('[data-testid="chart-study-option-${artifactId}"] input')?.checked ?? null`),
      15000, (v) => v === true);
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成');

    // tick the v1 SMA indicator under 主图 → 自定义
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('主图'))`, 'picker 主图');
    const smaOption = `[...document.querySelectorAll('.picker-menu label.picker-option')].find((l) => l.textContent.includes(${jsonArg(SMA_NAME)}))`;
    await clickEl(conn, smaOption, 'custom SMA option');
    const smaChecked = await conn.eval(`${smaOption}?.querySelector('input')?.checked ?? null`);
    assertOk('SMA indicator ticked under 主图 → 自定义', smaChecked === true, smaChecked, true);
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成');
  });

  const artifactId = () => globalThis.__artifactId;

  // ---------- S3 mount assertions ----------
  await step('S3-mount-assertions', async () => {
    await waitFor('chart session live with both studies', async () => {
      const snap = lastSnapshot();
      const badge = await conn.eval(DOM.statusBadge);
      const layers = await conn.eval(DOM.layersText);
      return !!snap && snap.studies?.length === 2 && badge === '实时' && layers.includes(SMA_NAME);
    }, 60000);
    // 「实时」只代表会话订阅成功；策略/指标的研究计算（Python 运行时）可能仍在预热。
    // 预热未完成时画布上没有研究墨迹，像素断言会整体失真——这里等 study 就绪再量。
    await waitFor('strategy & indicator studies status ready (warmup done)', () => {
      const snap = lastSnapshot();
      const statuses = (snap?.studies ?? []).map((s) => s.status);
      return statuses.length >= 2 && statuses.every((s) => s === 'ready');
    }, 120000);
    const snap = lastSnapshot();
    const httpSessions = net.http.filter((e) => e.path === '/api/v1/chart-studies/sessions');
    assertOk('POST /chart-studies/sessions 201 captured', httpSessions.some((e) => e.method === 'POST' && e.status === 201),
      httpSessions.map((e) => `${e.method} ${e.status}`), 'POST 201');
    const sentSubs = parseFrames(chartWsFrames('sent')).filter((f) => f.frame.type === 'chart.subscribe');
    const recvSubs = parseFrames(chartWsFrames('recv')).filter((f) => f.frame.type === 'chart.subscribed');
    assertOk('WS chart.subscribe sent', sentSubs.length >= 1, sentSubs.length, '>=1');
    assertOk('WS chart.subscribed received', recvSubs.length >= 1, recvSubs.length, '>=1');

    const layersExists = await conn.eval(DOM.layersExists);
    const layersText = await conn.eval(DOM.layersText);
    assertOk('layer panel lists both studies', layersExists === true && layersText.includes(SMA_NAME),
      layersText.slice(0, 200), `策略名 + ${SMA_NAME}`);
    const badge = await conn.eval(DOM.statusBadge);
    assertOk('status badge is 实时 (live)', badge === '实时', badge, '实时');

    const strategyStudy = snap.studies.find((s) => s.sourceRef?.kind === 'artifact');
    assertOk('snapshot carries strategy instance s0', strategyStudy?.instanceId === 's0', strategyStudy?.instanceId, 's0');
    const seriesIds = strategyStudy.series.map((s) => s.id);
    assertOk('snapshot series ids exactly bull,bear,hl2', JSON.stringify(seriesIds) === JSON.stringify(['bull', 'bear', 'hl2']),
      seriesIds, ['bull', 'bear', 'hl2']);
    const hl2Decl = strategyStudy.series.find((s) => s.id === 'hl2');
    assertOk('hl2 declared visible:false', hl2Decl?.visible === false, hl2Decl?.visible, false);
    const fillPairs = strategyStudy.fills.map((f) => `${f.a}<->${f.b}`);
    assertOk('snapshot fills bull<->hl2 and bear<->hl2',
      fillPairs.includes('bull<->hl2') && fillPairs.includes('bear<->hl2'), fillPairs, ['bull<->hl2', 'bear<->hl2']);
    const bullNulls = strategyStudy.series.find((s) => s.id === 'bull').points.filter((p) => p.v == null).length;
    const bearNulls = strategyStudy.series.find((s) => s.id === 'bear').points.filter((p) => p.v == null).length;
    assertOk('bull/bear points contain nulls (segment breaks)', bullNulls > 0 && bearNulls > 0,
      { bullNulls, bearNulls }, '>0 / >0');
    assertOk('strategy study status ready', strategyStudy.status === 'ready', strategyStudy.status, 'ready');

    const seriesToggles = await conn.eval(DOM.seriesToggles);
    assertOk('visible series entries exactly s0-bull + s0-bear',
      seriesToggles.includes('chart-layer-series-s0-bull') && seriesToggles.includes('chart-layer-series-s0-bear') && seriesToggles.length === 2,
      seriesToggles, ['…s0-bull', '…s0-bear']);
    const hl2Toggle = await conn.eval(DOM.hl2ToggleExists);
    assertOk('hl2 has NO visible layer entry (hidden marker only)', hl2Toggle === false, hl2Toggle, false);
    const fillToggles = await conn.eval(DOM.fillToggles);
    assertOk('two fill layer entries', fillToggles.length === 2, fillToggles, 2);

    // event-group counts equal the captured snapshot counts
    const snapCounts = { reversal: 0, entry: 0, exit: 0 };
    for (const ev of strategyStudy.events) {
      const g = ev.kind.startsWith('reversal') ? 'reversal' : ev.kind.startsWith('open') ? 'entry' : 'exit';
      snapCounts[g] += 1;
    }
    const domCounts = await conn.eval(DOM.layerCounts);
    for (const g of ['reversal', 'entry', 'exit']) {
      assertOk(`event group ${g} count equals snapshot count`, Number(domCounts[g]?.badge) === snapCounts[g],
        { dom: Number(domCounts[g]?.badge), snapshot: snapCounts[g] }, 'equal');
    }
    // informational: reference-run counts over the same window
    const firstOpen = snap.candles[0]?.openTime;
    const lastOpen = snap.candles[snap.candles.length - 1]?.openTime;
    const refCounts = { reversal: 0, entry: 0, exit: 0 };
    for (const [t, kinds] of REF_EVENTS) {
      if (t >= firstOpen && t <= lastOpen) {
        for (const k of kinds) {
          const g = k.startsWith('reversal') ? 'reversal' : k.startsWith('open') ? 'entry' : 'exit';
          refCounts[g] += 1;
        }
      }
    }
    note('reference-run counts for the snapshot window (informational)', { window: [firstOpen, lastOpen], ...refCounts });

    // canvas pixel evidence — from freshly composited screenshots (no stale-bitmap reads)
    const px = await settledPixels(conn, (c) =>
      c.bullLine > 0 && c.bearLine > 0 && c.markerGreen > 0 && c.markerRed > 0 && (c.sma > 0 || c.smaBlend > 0) && c.fillBull > 0 && c.fillBear > 0, 60000);
    for (const key of ['bullLine', 'bearLine', 'markerGreen', 'markerRed', 'fillBull', 'fillBear']) {
      assertOk(`pixels ${key} > 0`, px[key] > 0, px[key], '>0');
    }
    assertOk('pixels sma > 0 (pure colour or >=50% blend)', px.sma > 0 || px.smaBlend > 0,
      { sma: px.sma, smaBlend: px.smaBlend }, '>0');
    globalThis.__pxMount = px;

    await shot(conn, OUT, '02-mounted-full.png');
    const chartRect = await getRectNoScroll(conn, `document.querySelector('.chart-shell')`);
    await shot(conn, OUT, '03-mounted-chart.png', chartRect);
  });

  // ---------- S4 zoom + pan to right edge ----------
  await step('S4-zoom-pan-right-edge', async () => {
    stopFrameDriver(); // the crosshair reads below race with the background pointer nudges
    const rect = await getRect(conn, `document.querySelector('[data-testid="chart-main"]')`);
    const cx = Math.round(rect.x + rect.w / 2);
    const cy = Math.round(rect.y + rect.h / 2);
    const strategyStudy0 = lastSnapshot().studies.find((s) => s.sourceRef?.kind === 'artifact');
    // expected values per openTime, straight from the session snapshot the page received
    const expected = new Map();
    const pointsBySeries = new Map();
    for (const sid of ['bull', 'bear']) {
      const pts = new Map();
      for (const p of strategyStudy0.series.find((x) => x.id === sid)?.points ?? []) {
        const v = p.v == null ? null : Number(p.v);
        pts.set(p.t, v);
        const row = expected.get(p.t) ?? { bull: null, bear: null };
        row[sid] = v;
        expected.set(p.t, row);
      }
      pointsBySeries.set(sid, pts);
    }
    const anchors = (strategyStudy0.events ?? [])
      .map((e) => ({
        anchorTime: e.anchorTime,
        kind: e.kind,
        order: e.order,
        ink: e.marker?.color === '#4CAF50' ? 'markerGreen' : e.marker?.color === '#FF5252' ? 'markerRed' : null,
      }))
      .filter((a) => a.ink);
    const sessionCandles = lastSnapshot().candles.length; // 420 for this session
    const openTimes = bars.slice(0, sessionCandles).map((b) => b.openTime);
    const est = await estimateVisibleBars(conn);

    // ---- calibrate the true bar↔column mapping from the rendered pixels ----
    const prof = await columnInkProfile(conn, ['bullLine', 'bearLine']);
    const published = new Map();
    for (const sid of ['bull', 'bear']) {
      const arr = [];
      for (let i = 0; i < sessionCandles; i++) {
        const t = openTimes[i];
        arr.push([i, pointsBySeries.get(sid).has(t) ? pointsBySeries.get(sid).get(t) : null]);
      }
      published.set(sid === 'bull' ? 'bullLine' : 'bearLine', arr);
    }
    const widthD = Math.max(
      prof.candle.length,
      ...Object.keys(prof.colors.bullLine ?? {}).map(Number),
      ...Object.keys(prof.colors.bearLine ?? {}).map(Number),
    ) + 1;
    const densify = (colorMap, width) => {
      const arr = new Array(width).fill(0);
      for (const [xs, n] of Object.entries(colorMap ?? {})) arr[Number(xs)] = n;
      return arr;
    };
    const widthPx = prof.candle.length;
    const seedsInit = [];
    for (const chartBars of new Set([300, sessionCandles])) {
      const sSeed = widthPx / chartBars;
      const firstBar = sessionCandles - chartBars;
      seedsInit.push({ b0: -firstBar * sSeed, s: sSeed });
    }
    const cal0 = calibrateMapping(prof, bars.slice(0, 500), prof.colors, published, 'S4-initial', seedsInit);
    note('S4 dense column profile + calibration', {
      calibration: { b0: Number(cal0.b0.toFixed(2)), s: Number(cal0.s.toFixed(3)), corr: cal0.corr, validated: cal0.validated, validation: cal0.validation, firstVisibleBar: cal0.firstVisibleBar, lastVisibleBar: cal0.lastVisibleBar },
      candle: prof.candle,
      candleRuns: prof.runs,
      bull: densify(prof.colors.bullLine, widthD),
      bear: densify(prof.colors.bearLine, widthD),
    });
    assertOk('bar↔column mapping calibrated (corr >= 0.5, validated by line segments)',
      cal0.corr >= 0.5 && cal0.validated, { corr: cal0.corr, validation: cal0.validation }, 'corr>=0.5 & validated');
    const barsBeforeZoom = cal0.barsInView;

    // ---- real-strategy null-gap check on the session's own published segments ----
    const gapPlan = buildGapChecks(pointsBySeries, sessionCandles, openTimes);
    const gapRows = [];
    let gapAllOk = true;
    let gapChecked = 0;
    for (const sid of ['bull', 'bear']) {
      const colorMap = prof.colors[sid === 'bull' ? 'bullLine' : 'bearLine'] ?? {};
      for (const gap of (gapPlan[sid]?.gaps ?? [])) {
        // only gaps fully inside the calibrated visible range
        if (gap.start < cal0.firstVisibleBar + 1 || gap.end > cal0.lastVisibleBar - 1) continue;
        const inner = { from: Math.ceil(cal0.barX(gap.start) + 2), to: Math.floor(cal0.barX(gap.end) - 2) };
        const ink = slotInk(colorMap, inner.from, inner.to);
        const flankHalf = Math.max(3, Math.ceil(cal0.s * 1.5));
        const leftOk = slotInk(colorMap, Math.round(cal0.barX(gap.leftSeg.end) - flankHalf), Math.round(cal0.barX(gap.leftSeg.end) + flankHalf)).total > 0;
        const rightOk = slotInk(colorMap, Math.round(cal0.barX(gap.rightSeg.start) - flankHalf), Math.round(cal0.barX(gap.rightSeg.start) + flankHalf)).total > 0;
        const ok = ink.total === 0 && leftOk && rightOk;
        gapAllOk = gapAllOk && ok;
        gapChecked += 1;
        gapRows.push({ series: sid, gapBars: [gap.start, gap.end], inner, px: ink.total, leftFlankPx: leftOk, rightFlankPx: rightOk, ok });
      }
    }
    assertOk('real-strategy null gaps: at least 4 gaps checked across bull/bear', gapChecked >= 4, gapChecked, '>=4');
    assertOk('real-strategy null gaps carry NO line ink and both flanking segments have ink (no bridge across gaps)',
      gapAllOk, gapRows, 'all pass');
    note('S4 real-strategy gap detail (session bars; points publish only at compute index >= warmup 120, so the pre-warmup range is not drawn by design)', gapRows);

    // ---- forced real wheel zoom: halve the visible bar count, measured by recalibration ----
    let ticks = 0;
    let zoomMechanisms = {};
    let forceDom = false;
    let barsNow = barsBeforeZoom;
    while (ticks < 24 && barsNow > Math.floor(barsBeforeZoom / 2)) {
      const mech = await wheelZoomTick(conn, rect, -120, forceDom);
      zoomMechanisms[mech] = (zoomMechanisms[mech] ?? 0) + 1;
      ticks += 1;
      await sleep(700); // quiet window lets LWC's rAF-scheduled repaint run
      const p2 = await columnInkProfile(conn, ['bullLine', 'bearLine']);
      const sSeed = cal0.s * Math.pow(1.1, ticks);
      const barAtCenter = ((rect.w / 2) - cal0.b0) / cal0.s;
      const c2 = calibrateMapping(p2, bars.slice(0, 500), p2.colors, published, 'S4-zooming', [
        { b0: (rect.w / 2) - barAtCenter * sSeed, s: sSeed },
        { b0: (rect.w / 2) - barAtCenter * (sSeed * 0.91), s: sSeed * 0.91 },
        { b0: (rect.w / 2) - barAtCenter * (sSeed * 1.1), s: sSeed * 1.1 },
      ]);
      barsNow = c2.barsInView;
      if (ticks === 3 && !forceDom && barsNow > barsBeforeZoom - 6) {
        // CDP wheel has no visible effect on this pane stacking: switch to the
        // canvas-targeted DOM WheelEvent (the exact event a real user wheel produces)
        forceDom = true;
        note('S4 zoom: CDP wheel had no effect, switching to canvas DOM WheelEvent', { barsNow, barsBeforeZoom });
      }
      if (ticks >= 8 && forceDom && barsNow > barsBeforeZoom - 6) {
        await shot(conn, OUT, '04a-zoom-stuck.png');
        throw new Fatal(`wheel zoom has no visible effect (bars ${barsNow} vs ${barsBeforeZoom} after ${ticks} ticks, mechanisms=${JSON.stringify(zoomMechanisms)})`);
      }
    }
    note('S4 zoom ticks', { ticks, mechanisms: zoomMechanisms, barsBeforeZoom, barsNow, forceDom });
    assertOk('a real wheel zoom happened (wheelTicks > 0)', ticks > 0, ticks, '>0');
    assertOk('visible bars after zoom at most half of pre-zoom (calibrated counts)',
      barsNow <= Math.floor(barsBeforeZoom / 2) + 2, { before: barsBeforeZoom, after: barsNow }, '<= half (+2)');

    // ---- alignment after zoom (freshly calibrated mapping) ----
    const seedZoom = {
      s: cal0.s * Math.pow(1.1, ticks),
      b0: (rect.w / 2) - ((rect.w / 2 - cal0.b0) / cal0.s) * cal0.s * Math.pow(1.1, ticks),
    };
    const zoomState = await recalibrate(conn, bars, published, 'after-zoom-cal', seedZoom);
    const zoomCandleCols = zoomState.candleCols;
    const alignZoom = alignmentRows(conn, 'after-zoom', expected, anchors, openTimes, zoomState.cal, zoomState.prof);
    const checkedRows = alignZoom.rows.filter((r) => r.checked);
    assertOk('after zoom: at least 3 sampled bars mapped to snapshot points', checkedRows.length >= 3, alignZoom.rows.length, '>=3 checked');
    assertOk('after zoom: every checked bar column matches its expected bull/bear ink',
      checkedRows.every((r) => r.pass), checkedRows.map((r) => ({ barIndex: r.barIndex, bull: [r.bullExpected, r.bullPx], bear: [r.bearExpected, r.bearPx] })), 'all pass');
    assertOk('after zoom: at least one sampled null-point bar has no line ink in its column',
      checkedRows.some((r) => (r.bullExpected == null && r.bullPx === 0) || (r.bearExpected == null && r.bearPx === 0)),
      checkedRows.map((r) => ({ bull: r.bullExpected, bear: r.bearExpected })), '>=1 null check');
    assertOk('after zoom: at least one event anchor in window and its column shows marker ink at the anchored bar',
      alignZoom.anchorRows.length >= 1 && alignZoom.anchorRows.every((a) => a.pass),
      alignZoom.anchorRows.map((a) => ({ t: a.anchorTime, ink: a.ink, px: a.px, barIndex: a.barIndex })), '>=1 verified');
    note('S4 after-zoom alignment detail', alignZoom);

    // ---- drag-pan: pan towards the data start. Near the left edge the page loads
    // older history (app behavior) and re-renders the chart, so the final state is
    // re-calibrated once it stabilises instead of being predicted. ----
    await dragPan(conn, rect, +1); // content moves right → view moves to older bars
    let calPan = null;
    let profPanP = null;
    let prevKey = '';
    const trace = [];
    for (let i = 0; i < 12; i++) {
      await sleep(1200);
      profPanP = await columnInkProfile(conn, ['bullLine', 'bearLine', 'markerGreen', 'markerRed']);
      const c = calibrateMapping(profPanP, bars.slice(0, 500), profPanP.colors, published, 'S4-after-pan');
      const key = `${c.b0.toFixed(1)}|${c.s.toFixed(2)}|${c.validated ? 'v' : 'x'}`;
      trace.push({ i, key, corr: c.corr, mode: c.mode, fv: c.firstVisibleBar, lv: c.lastVisibleBar, validation: c.validation });
      if (c.validated && key === prevKey) { calPan = c; break; }
      prevKey = key;
    }
    if (!calPan) {
      await shot(conn, OUT, '04a-pan-unstable.png');
      const widthDump = Math.max(
        profPanP.candle.length,
        ...Object.keys(profPanP.colors.bullLine ?? {}).map(Number),
        ...Object.keys(profPanP.colors.bearLine ?? {}).map(Number),
      ) + 1;
      const densify2 = (colorMap, width) => {
        const arr = new Array(width).fill(0);
        for (const [xs, n] of Object.entries(colorMap ?? {})) arr[Number(xs)] = n;
        return arr;
      };
      note('S4 after-pan dense column profile', {
        calibrationTrace: trace,
        candle: profPanP.candle,
        candleRuns: profPanP.runs,
        bull: densify2(profPanP.colors.bullLine, widthDump),
        bear: densify2(profPanP.colors.bearLine, widthDump),
      });
      throw new Fatal(`after pan: the mapping never stabilised into a validated calibration; trace=${JSON.stringify(trace)}`);
    }
    note('S4 after-pan mapping (stabilised)', { b0: Number(calPan.b0.toFixed(2)), s: Number(calPan.s.toFixed(3)), corr: calPan.corr, mode: calPan.mode, firstVisibleBar: calPan.firstVisibleBar, lastVisibleBar: calPan.lastVisibleBar, drag: globalThis.__lastDragDiag ?? null });
    const alignPan = alignmentRows(conn, 'after-pan', expected, anchors, openTimes, calPan, profPanP);
    const panChecked = alignPan.rows.filter((r) => r.checked);
    assertOk('after pan: at least 3 sampled bars mapped to snapshot points', panChecked.length >= 3, alignPan.rows.length, '>=3 checked');
    assertOk('after pan: every checked bar column matches its expected bull/bear ink',
      panChecked.every((r) => r.pass), panChecked.map((r) => ({ barIndex: r.barIndex, bull: [r.bullExpected, r.bullPx], bear: [r.bearExpected, r.bearPx] })), 'all pass');
    if (alignPan.anchorRows.length > 0) {
      assertOk('after pan: anchor columns show their marker colour at the anchored bar',
        alignPan.anchorRows.every((a) => a.pass), alignPan.anchorRows.map((a) => ({ t: a.anchorTime, ink: a.ink, px: a.px, barIndex: a.barIndex })), 'all pass');
    } else {
      note('after pan: no event anchor inside this window', { anchorsInRange: alignPan.anchorsInRange });
    }
    const profPanDump = await columnInkProfile(conn, ['bullLine', 'bearLine']);
    note('S4 after-pan dense column profile', {
      candle: profPanDump.candle,
      bull: densify(profPanDump.colors.bullLine, widthD),
      bear: densify(profPanDump.colors.bearLine, widthD),
    });
    note('S4 after-pan alignment detail', alignPan);

    const profile = await lineColumnProfile(conn);
    assertOk('both trend-line colours present in pixels', profile.bullCols > 0 && profile.bearCols > 0, profile, 'bull>0 & bear>0');
    assertOk('at least one visible colour break (bull<->bear transition)', profile.transitions >= 1, profile.transitions, '>=1');
    globalThis.__pxZoom = { est, profile, wheelTicks: ticks };
    globalThis.__zoomAlignment = {
      wheelTicks: ticks,
      zoomMechanisms,
      barsBeforeZoom,
      barsAfterZoom: barsNow,
      gapRows,
      calibrationInitial: { b0: Number(cal0.b0.toFixed(2)), s: Number(cal0.s.toFixed(3)), corr: cal0.corr, validated: cal0.validated, validation: cal0.validation, firstVisibleBar: cal0.firstVisibleBar, lastVisibleBar: cal0.lastVisibleBar },
      alignZoom, alignPan,
      note: 'bars 0..119 are below the strategy warmup (120) and are not published; the bar-0/9 gap is covered by the controlled probe on instrument C',
    };
    await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 8, y: 8, button: 'none' });
    await sleep(200);
    await shot(conn, OUT, '04-zoomed.png');
    globalThis.__wheelTicks = ticks;
  });

  startFrameDriver(() => conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 8, y: 8, button: 'none' }));
  // ---------- S5 live increment ----------
  await step('S5-live-increment', async () => {
    const sessionId = lastSnapshot().sessionId;
    const domBefore = await conn.eval(DOM.layerCounts);

    const imp = await importCandles(token, null, candlesCsv(INSTR_A, '5m', bars.slice(420, 446)));
    assertOk('import live bars 420..445 (26 bars)', imp.status === 200 && imp.json?.candlesUpserted === 26,
      { status: imp.status, up: imp.json?.candlesUpserted }, { status: 200, up: 26 });

    await waitFor('chart.patch revision 2', () => {
      return chartPatches().find((f) => f.frame.sessionId === sessionId && f.frame.revision === 2) ?? null;
    }, 30000);
    const patch = chartPatches().find((f) => f.frame.sessionId === sessionId && f.frame.revision === 2);
    assertOk('patch baseRevision 1 -> revision 2', patch.frame.baseRevision === 1 && patch.frame.revision === 2,
      { base: patch.frame.baseRevision, rev: patch.frame.revision }, { base: 1, rev: 2 });

    const ups = patch.frame.ops.filter((o) => o.op === 'event.upsert');
    assertOk('patch carries exactly 2 event.upsert ops', ups.length === 2, ups.length, 2);
    const revUps = ups.find((o) => o.row.kind === 'reversalUp');
    const entUps = ups.find((o) => o.row.kind === 'openLong');
    assertOk('upsert kinds reversalUp(order 0) + openLong(order 1)',
      !!revUps && revUps.row.order === 0 && !!entUps && entUps.row.order === 1,
      ups.map((o) => `${o.row.kind}#${o.row.order}`), ['reversalUp#0', 'openLong#1']);
    assertOk('events anchored at 2026-01-02T13:05:00Z',
      ups.every((o) => o.row.anchorTime === '2026-01-02T13:05:00Z'), ups.map((o) => o.row.anchorTime), '2026-01-02T13:05:00Z');
    assertOk('observedAt = 2026-01-02T13:10:00Z',
      ups.every((o) => o.row.observedAt === '2026-01-02T13:10:00Z'), ups.map((o) => o.row.observedAt), '2026-01-02T13:10:00Z');

    // expected DOM counts = applied state before + patch upserts - patch deletes
    // (the window shifts by 26 bars, so boundary events legitimately leave the state; see note below)
    const groupOf = (kind) => (kind.startsWith('reversal') ? 'reversal' : kind.startsWith('open') ? 'entry' : 'exit');
    const expected = {};
    for (const g of ['reversal', 'entry', 'exit']) expected[g] = Number(domBefore[g]?.badge ?? 0);
    for (const o of patch.frame.ops) {
      if (o.op === 'event.upsert') expected[groupOf(o.row.kind)] += 1;
      if (o.op === 'event.delete') expected[groupOf(o.id.split('@')[0])] -= 1;
    }
    await waitFor('layer counts settled after patch', async () => {
      const d = await conn.eval(DOM.layerCounts);
      return ['reversal', 'entry', 'exit'].every((g) => Number(d[g]?.badge ?? -1) === expected[g]);
    }, 15000);
    const domAfter = await conn.eval(DOM.layerCounts);
    for (const g of ['reversal', 'entry', 'exit']) {
      assertOk(`group ${g} count matches before + patch upserts - patch deletes`,
        Number(domAfter[g]?.badge) === expected[g], { dom: Number(domAfter[g]?.badge), expected: expected[g] }, 'equal');
    }
    note('net count change vs step 4 (window shifted 26 bars: boundary events removed; the two new events are in)',
      { before: domBefore, after: domAfter, patchDeletes: patch.frame.ops.filter((o) => o.op === 'event.delete').map((o) => o.id) });

    // hover the last bar: sweep real mouse moves from the right edge leftwards
    const rect = await getRect(conn, `document.querySelector('[data-testid="chart-main"]')`);
    const cy = Math.round(rect.y + rect.h / 2);
    let hit = null;
    for (let x = Math.round(rect.x + rect.w - 8); x > rect.x + rect.w * 0.5; x -= 12) {
      await conn.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y: cy, button: 'none' });
      await sleep(90);
      const t = await conn.eval(DOM.ohlcTime);
      const legend = await conn.eval(DOM.signalLegend);
      if (t === '2026-01-02 21:05' && legend && legend.length > 0) { hit = { x, t, legend }; break; }
    }
    assertOk('hover sweep lands on bar 2026-01-02 21:05 with a non-empty signal legend', !!hit, hit?.t ?? null, '2026-01-02 21:05');
    const legendText = hit?.legend ?? ((await conn.eval(DOM.signalLegend)) ?? '');
    assertOk('signal legend names 开多', legendText.includes('开多'), legendText.slice(0, 220), '开多');
    assertOk('signal legend names 进 (形态进)', legendText.includes('进'), '进 present', '进');
    if (legendText.includes('收盘确认')) {
      assertOk('confirm time 21:10 rendered', legendText.includes('21:10'), legendText.slice(0, 220), '21:10');
    } else {
      note('confirm time not rendered (allowed by spec)', legendText.slice(0, 220));
    }
    await shot(conn, OUT, '05-after-increment.png');

    // duplicate import: no further chart.patch within 5 s, revision stays 2
    const patchesBefore = chartPatches().filter((f) => f.frame.sessionId === sessionId).length;
    const t1 = Date.now();
    const imp2 = await importCandles(token, null, candlesCsv(INSTR_A, '5m', bars.slice(420, 446)));
    await sleep(5000);
    const sessionPatches = chartPatches().filter((f) => f.frame.sessionId === sessionId);
    const newPatches = sessionPatches.slice(patchesBefore);
    const maxRev = Math.max(...sessionPatches.map((f) => f.frame.revision));
    const serverSnap = await fetch(`${API}/api/v1/chart-studies/sessions/${sessionId}/snapshot`, {
      headers: { authorization: `Bearer ${token}` },
    }).then((r) => r.json());
    assertOk('duplicate import accepted (HTTP 200)', imp2.status === 200, imp2.status, 200);
    assertOk('no chart.patch within 5 s of duplicate import', newPatches.length === 0, newPatches.length, 0);
    assertOk('applied revision stays 2 (browser-observed patches)', maxRev === 2, maxRev, 2);
    assertOk('server snapshot revision stays 2 (idempotent re-import)', serverSnap.revision === 2, serverSnap.revision, 2);
    note('duplicate-import timing', { ms: Date.now() - t1, upserted: imp2.json?.candlesUpserted });
  });

  // ---------- S6 offline/reconnect ----------
  // emulateNetworkConditions offline alone does NOT sever an established WebSocket (verified),
  // so the drop is done for real: the driver destroys the relay's marketdata bridge sockets —
  // a genuine TCP loss for the page's WS. The Vite HMR websocket rides a never-dropped relay
  // path, so the Vite client never triggers its recovery page-reload. While the offline
  // emulation is on, the page's reconnect attempts fail; back online they succeed.
  await step('S6-offline-reconnect', async () => {
    const sessionId = lastSnapshot().sessionId;
    const sentCountBefore = chartWsFrames('sent').length;
    const recvCountBefore = chartWsFrames('recv').length;
    const handshakesBefore = net.wsHandshakes.length;
    const createdBefore = net.wsConnections.length;
    const tOffline = Date.now();
    await conn.send('Network.emulateNetworkConditions', { offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0 });
    await sleep(1000);
    await dropRelay();             // real TCP drop of the marketdata WS (and HMR, harmless)
    await sleep(4000);             // reconnect attempts fail while the network is "down"
    await conn.send('Network.emulateNetworkConditions', { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    const tOnline = Date.now();

    const handshake = await waitFor('successful WS handshake after back online', () =>
      net.wsHandshakes.find((h, i) => i >= handshakesBefore && h.status === 101 && h.ts >= tOnline) ?? null, 30000);
    assertOk('new WS connection opened (handshake 101)', !!handshake, handshake, '101 after online');
    assertOk('new WS socket created after the drop', net.wsConnections.length > createdBefore,
      { before: createdBefore, after: net.wsConnections.length }, '>');

    const resub = await waitFor('chart.subscribe with afterRevision 2 re-sent', () => {
      const frames = parseFrames(chartWsFrames('sent').slice(sentCountBefore))
        .filter((f) => f.frame.type === 'chart.subscribe' && f.frame.sessionId === sessionId);
      return frames.find((f) => f.frame.afterRevision === 2) ?? null;
    }, 30000);
    assertOk('chart.subscribe carries afterRevision 2', resub.frame.afterRevision === 2, resub.frame.afterRevision, 2);

    await waitFor('chart.subscribed received after reconnect', () => {
      const frames = parseFrames(chartWsFrames('recv').slice(recvCountBefore))
        .filter((f) => f.frame.type === 'chart.subscribed' && f.frame.sessionId === sessionId);
      return frames.length > 0 ? frames.length : null;
    }, 20000);
    const badge = await conn.eval(DOM.statusBadge);
    const err = await conn.eval(DOM.layersError);
    assertOk('layer panel still shows studies (no error state, badge 实时)',
      (await conn.eval(DOM.layersExists)) === true && err === null && badge === '实时',
      { badge, err }, '实时 / null');
    note('reconnect timings', {
      offlineMs: tOnline - tOffline,
      reconnectMs: Date.now() - tOnline,
      wsCreationsTotal: net.wsConnections.length,
      wsHandshakesTotal: net.wsHandshakes.length,
    });
    await flushPaint(conn);
    await shot(conn, OUT, '06-after-reconnect.png');
  });

  // ---------- S7 reversal display toggle ----------
  await step('S7-reversal-toggle', async () => {
    const pxBefore = await settledPixels(conn, (c) => c.bullLine > 0 && c.bearLine > 0 && c.markerGreen > 0 && c.markerRed > 0);
    await clickEl(conn, `document.querySelector('[data-testid="chart-layer-events-s0-reversal"]')`, 'reversal group toggle');
    await waitFor('reversal toggle unchecked', () =>
      conn.eval(`document.querySelector('[data-testid="chart-layer-events-s0-reversal"] input')?.checked ?? null`),
      10000, (v) => v === false);
    const counts = await conn.eval(DOM.layerCounts);
    const style = await conn.eval(`(() => {
      const el = document.querySelector('[data-testid="chart-layer-events-s0-reversal"]');
      return { opacity: getComputedStyle(el).opacity };
    })()`);
    assertOk('reversal toggle hidden (unchecked, dimmed)', counts.reversal.checked === false && Number(style.opacity) < 1,
      { checked: counts.reversal.checked, opacity: style.opacity }, 'false / <1');
    assertOk('reversal badge still reports the count (dimmed)', Number(counts.reversal.badge) > 0, counts.reversal.badge, '>0');
    await shot(conn, OUT, '07-reversal-hidden.png');
    const pxHidden = await settledPixels(conn, (c) =>
      c.markerGreen + c.markerRed < pxBefore.markerGreen + pxBefore.markerRed);
    const file05 = join(OUT, '05-after-increment.png');
    const file07 = join(OUT, '07-reversal-hidden.png');
    assertOk('07 screenshot differs from 05', !readFileSync(file05).equals(readFileSync(file07)),
      { bytes05: readFileSync(file05).length, bytes07: readFileSync(file07).length }, 'differ');
    assertOk('marker pixels decreased with reversal markers hidden',
      pxHidden.markerGreen + pxHidden.markerRed < pxBefore.markerGreen + pxBefore.markerRed,
      { before: pxBefore.markerGreen + pxBefore.markerRed, after: pxHidden.markerGreen + pxHidden.markerRed }, 'decreased');
    await clickEl(conn, `document.querySelector('[data-testid="chart-layer-events-s0-reversal"]')`, 'reversal group toggle (re-show)');
    await waitFor('reversal toggle re-checked', () =>
      conn.eval(`document.querySelector('[data-testid="chart-layer-events-s0-reversal"] input')?.checked ?? null`),
      10000, (v) => v === true);
    globalThis.__pxToggle = { before: pxBefore, hidden: pxHidden };
  });

  // ---------- S8 param change factor=4 ----------
  await step('S8-param-factor-4', async () => {
    const oldSession = lastSnapshot().sessionId;
    const snapshotsBefore = net.snapshots.length;
    // 参数面板默认收起（2026-11-30 布局修复）：读输入框前先展开对应面板。
    const panelToggle = `[data-testid="chart-study-param-${artifactId()}-panel"] .param-panel-toggle`;
    if ((await conn.eval(`document.querySelector('${panelToggle}')?.getAttribute('aria-expanded') ?? null`)) === 'false') {
      await clickEl(conn, `document.querySelector('${panelToggle}')`, 'expand param panel');
    }
    await waitFor('factor input present', () => conn.eval(`!!document.querySelector('[data-testid="chart-study-param-${artifactId()}-factor"]')`), 10000);
    const factorBefore = await conn.eval(`document.querySelector('[data-testid="chart-study-param-${artifactId()}-factor"]')?.value ?? null`);
    assertOk('factor input shows declared default 6 before change', factorBefore === '6' || factorBefore === '6.0' || Number(factorBefore) === 6, factorBefore, '6');
    await typeInto(conn, `document.querySelector('[data-testid="chart-study-param-${artifactId()}-factor"]')`, '4', 'factor input');
    const newSnap = await waitFor('new session POST with params.factor=4', () => {
      const s = net.snapshots.length > snapshotsBefore ? net.snapshots[net.snapshots.length - 1] : null;
      if (!s) return null;
      const st = s.studies.find((x) => x.sourceRef?.kind === 'artifact');
      return st?.params?.factor === 4 ? s : null;
    }, 30000);
    assertOk('new session snapshot params.factor == 4',
      newSnap.studies.find((x) => x.sourceRef?.kind === 'artifact')?.params?.factor === 4,
      newSnap.studies.find((x) => x.sourceRef?.kind === 'artifact')?.params?.factor, 4);
    await waitFor('previous session DELETE 204 observed', () =>
      net.http.some((e) => e.method === 'DELETE' && e.path === `/api/v1/chart-studies/sessions/${oldSession}` && e.status === 204) ? true : null,
      15000);
    assertOk('DELETE previous session returns 204', true, `DELETE ${oldSession} -> 204`, 204);
    await waitFor('single strategy block in layer panel', () => conn.eval(DOM.strategyBlockCount), 15000, (v) => v === 1);
    assertOk('exactly ONE strategy block (no duplicate layers)',
      (await conn.eval(DOM.strategyBlockCount)) === 1 && (await conn.eval(DOM.bullToggleCount)) === 1,
      { bullBlocks: await conn.eval(DOM.strategyBlockCount), s0Bull: await conn.eval(DOM.bullToggleCount) }, '1 / 1');
    await waitFor('status live again', () => conn.eval(DOM.statusBadge), 30000, (v) => v === '实时');
    const px = await settledPixels(conn, (c) => c.bullLine > 0 && c.bearLine > 0);
    assertOk('chart still shows both line colours', px.bullLine > 0 && px.bearLine > 0,
      { bull: px.bullLine, bear: px.bearLine }, '>0 / >0');
    globalThis.__pxParam = px;
    await shot(conn, OUT, '08-param-factor-4.png');
  });

  // ---------- S9 period switch 1h and back ----------
  await step('S9-period-switch-1h', async () => {
    const snapshotsBefore = net.snapshots.length;
    const click1hTs = Date.now();
    await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '1 小时')`, 'period 1h');
    const snap1h = await waitFor('new session with interval 1h', () => {
      // 按 ts 排序取最新：loadingFinished 完成顺序在会话churn时不可靠
      const created = net.sessionsChrono.filter((x) => x.ts > click1hTs && x.interval === '1h').sort((a, b) => a.ts - b.ts);
      return created[created.length - 1] ?? null;
    }, 30000);
    assertOk('new session snapshot interval == 1h', snap1h.interval === '1h', snap1h.interval, '1h');
    await waitFor('layer panel rebuilt and live for 1h', () => conn.eval(DOM.statusBadge), 30000, (v) => v === '实时');
    assertOk('no stale 5m layers: strategy block count == 1',
      (await conn.eval(DOM.strategyBlockCount)) === 1 && (await conn.eval(DOM.bullToggleCount)) === 1,
      { blocks: await conn.eval(DOM.strategyBlockCount) }, 1);
    await shot(conn, OUT, '09-period-1h.png');

    const snapshotsBefore2 = net.snapshots.length;
    let backOn5m = false;
    let click5mTs = 0;
    for (let attempt = 1; attempt <= 2 && !backOn5m; attempt++) {
      if (attempt > 1) {
        note('S9 5m re-click diagnostics', {
          period: await conn.eval(`[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.className?.includes('is-active'))?.textContent ?? null`),
          badge: await conn.eval(DOM.statusBadge),
          snapshots: net.snapshots.length,
        });
      }
      click5mTs = Date.now();
      await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '5 分')`, `period 5m (attempt ${attempt})`);
      try {
        await waitFor('back on a live 5m session', async () => {
          const live = await liveSessionSince(conn, click5mTs, null, '5m');
          if (!live) return false;
          const period = await conn.eval(`[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.className?.includes('is-active'))?.textContent ?? null`);
          return period === '5 分';
        }, 30000);
        backOn5m = true;
      } catch (err) {
        if (attempt >= 2) throw err;
      }
    }
    assertOk('switched back to 5m with live session', backOn5m && lastSnapshot()?.interval === '5m', { backOn5m, interval: lastSnapshot()?.interval }, '5m session live');
  });

  // ---------- S10 instrument switch (SPA navigation through the list) ----------
  await step('S10-instrument-switch-B', async () => {
    const oldSession = lastSnapshot().sessionId;
    const snapshotsBefore = net.snapshots.length;
    await clickEl(conn, `[...document.querySelectorAll('a')].find((a) => a.textContent === '返回列表')`, '返回列表');
    await waitFor('on market list page', () => pathOf(conn), 15000,
      (v) => typeof v === 'string' && v === '/markets/crypto');
    await typeInto(conn, `document.querySelector('input[placeholder="搜索代码、名称或交易对"]')`, SYMBOL_B, 'list search');
    const analysisLink = `[...document.querySelectorAll('tbody tr')]
      .filter((tr) => tr.textContent.includes(${jsonArg(SYMBOL_B)}))
      .map((tr) => [...tr.querySelectorAll('a')].find((a) => a.textContent === '分析'))[0]`;
    await clickEl(conn, analysisLink, 'row 分析 link for B');
    await waitFor('on instrument B page', () => pathOf(conn), 15000,
      (v) => typeof v === 'string' && v === `/markets/crypto/${encodeURIComponent(INSTR_B)}`);
    // period resets to the crypto default (1d, seeded); the test clicks only 5 分
    // SPA navigation remounts the analysis page with fresh state: re-tick the studies
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略 on B');
    await tickOption(conn, `document.querySelector('[data-testid="chart-study-option-${artifactId()}"]')`, true, 'tick strategy on B');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on B');
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('主图'))`, 'picker 主图 on B');
    await tickOption(conn, `[...document.querySelectorAll('.picker-menu label.picker-option')].find((l) => l.textContent.includes(${jsonArg(SMA_NAME)}))`, true, 'tick SMA on B');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on B');
    let snapB = null;
    for (let attempt = 1; attempt <= 2 && !snapB; attempt++) {
      const clickBTs = Date.now();
      await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '5 分')`, `period 5m on B (attempt ${attempt})`);
      try {
        snapB = await waitFor('new session for instrument B (5m, live)', async () => {
          // 以"周期点击后实际发送的 chart.subscribe"为准反查会话：StrictMode 双挂载下
          // 第一个 B/5m 会话会被立即释放（loadingFinished 完成顺序也可能乱序），
          // 只有被订阅的那个会话才是页面真正使用的。
          const subs = parseFrames(chartWsFrames('sent')).filter((f) => f.frame.type === 'chart.subscribe' && f.ts > clickBTs);
          const badgeLive = (await conn.eval(DOM.statusBadge)) === '实时';
          for (let i = subs.length - 1; i >= 0; i--) {
            const sid = subs[i].frame.sessionId;
            const sess = net.sessionsChrono.find((x) => x.sessionId === sid)
              ?? net.sessionsChrono.filter((x) => x.instrumentId === INSTR_B && x.interval === '5m').sort((a, b) => b.ts - a.ts)[0]
              ?? null;
            if (!sess || sess.instrumentId !== INSTR_B || sess.interval !== '5m') continue;
            const ack = parseFrames(chartWsFrames('recv')).some((f) => f.frame.type === 'chart.subscribed' && f.frame.sessionId === sid);
            if (ack && badgeLive) return { sessionId: sid, instrumentId: sess.instrumentId, interval: sess.interval };
          }
          return null;
        }, 30000);
      } catch (err) {
        note('S10 attempt diagnostics', {
          attempt,
          period: await conn.eval(`[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.className?.includes('is-active'))?.textContent ?? null`).catch(() => null),
          badge: await conn.eval(DOM.statusBadge).catch(() => null),
          sessionsTail: net.sessionsChrono.slice(-3).map((x) => ({ i: x.instrumentId, iv: x.interval, ts: x.ts })),
          err: String(err).slice(0, 120),
        });
        if (attempt >= 2) throw err;
        // attempt 2: re-tick the studies (the first re-tick may have raced the picker render)
        await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略 on B (retry)');
        await tickOption(conn, `document.querySelector('[data-testid="chart-study-option-${artifactId()}"]')`, true, 're-tick strategy on B');
        await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on B (retry)');
        await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('主图'))`, 'picker 主图 on B (retry)');
        await tickOption(conn, `[...document.querySelectorAll('.picker-menu label.picker-option')].find((l) => l.textContent.includes(${jsonArg(SMA_NAME)}))`, true, 're-tick SMA on B');
        await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on B (retry)');
      }
    }
    assertOk('new session snapshot instrumentId == B (subscribed)', snapB.instrumentId === INSTR_B && snapB.interval === '5m', snapB, 'B/5m');
    await waitFor('old A session DELETE 204 observed', () =>
      net.http.some((e) => e.method === 'DELETE' && e.path === `/api/v1/chart-studies/sessions/${oldSession}` && e.status === 204) ? true : null,
      15000);
    assertOk('old session DELETE 204 observed', true, `DELETE ${oldSession} -> 204`, 204);
    const pxB = await settledPixels(conn, (c) => c.bullLine > 0 && c.bearLine > 0, 30000);
    assertOk('strategy line colours drawn for B', pxB.bullLine > 0 && pxB.bearLine > 0,
      { bull: pxB.bullLine, bear: pxB.bearLine }, '>0 / >0');
    globalThis.__pxB = pxB;
    await shot(conn, OUT, '10-instrument-b.png');
  });

  // ---------- S11 remove strategy, then the indicator ----------
  await step('S11-remove-studies', async () => {
    const tS11 = Date.now();
    let s11Noted = false;
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略');
    const oldSession = lastSnapshot().sessionId;
    await tickOption(conn, `document.querySelector('[data-testid="chart-study-option-${artifactId()}"]')`, false, 'untick strategy artifact');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 (close before polling)');
    await waitFor('strategy session DELETE 204', () =>
      net.http.some((e) => e.method === 'DELETE' && e.path === `/api/v1/chart-studies/sessions/${oldSession}` && e.status === 204) ? true : null,
      15000);
    assertOk('DELETE /sessions/<id> 204 after untick', true, `DELETE ${oldSession} -> 204`, 204);
    await waitFor('layer panel gone', () => conn.eval(DOM.layersExists), 15000, (v) => v === false);
    assertOk('layer panel removed', (await conn.eval(DOM.layersExists)) === false, 'absent', 'absent');
    await waitFor('signal legend empty', () => conn.eval(DOM.signalLegend), 15000, (v) => v == null || v.length === 0);
    assertOk('signal legend empty', (await conn.eval(DOM.signalLegend)) == null, 'null', 'null');
    // strategy + marker colours ≈ 0 while SMA stays (legacy render path)
    const pxOff = await settledPixels(conn, (c) => {
      if (!s11Noted && Date.now() - tS11 > 25000) {
        s11Noted = true;
        note('S11 legacy SMA diagnostics', {
          customError: conn ? undefined : undefined,
          sma: c.sma, bull: c.bullLine, bear: c.bearLine,
        });
      }
      return c.bullLine <= 30 && c.bearLine <= 30 && c.markerGreen <= 30 && c.markerRed <= 30 && c.sma > 0;
    }, 45000);
    assertOk('strategy line colours ≈ 0 after remove', pxOff.bullLine <= 30 && pxOff.bearLine <= 30,
      { bull: pxOff.bullLine, bear: pxOff.bearLine }, '≈0 (<=30)');
    assertOk('marker colours ≈ 0 after remove', pxOff.markerGreen <= 30 && pxOff.markerRed <= 30,
      { green: pxOff.markerGreen, red: pxOff.markerRed }, '≈0 (<=30)');
    assertOk('SMA colour still > 0', pxOff.sma > 0, pxOff.sma, '>0');
    globalThis.__pxRemove = pxOff;
    await shot(conn, OUT, '11-after-remove.png');

    // untick the indicator too
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('主图'))`, 'picker 主图');
    const smaOption = `[...document.querySelectorAll('.picker-menu label.picker-option')].find((l) => l.textContent.includes(${jsonArg(SMA_NAME)}))`;
    await tickOption(conn, smaOption, false, 'untick SMA');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成');
    const pxClean = await settledPixels(conn, (c) => c.sma <= 30, 20000);
    assertOk('SMA colour count drops to ≈ 0', pxClean.sma <= 30, pxClean.sma, '≈0 (<=30)');
    globalThis.__pxClean = pxClean;
    await shot(conn, OUT, '12-clean.png');
  });

  // ---------- S11a controlled gap + isolated single points (instrument C, product UI) ----------
  await step('S11a-gap-probe', async () => {
    await openInstrument(conn, 'S11a', INSTR_C, SYMBOL_C);
    await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '5 分')`, 'period 5m on C');
    await waitFor('candles drawn for C 5m', async () => {
      return conn.eval(`!!document.querySelector('[data-testid="chart-main"] canvas') && document.querySelector('.chart-ohlc')?.textContent?.includes('开') && !document.querySelector('.chart-ohlc')?.textContent?.includes('—')`);
    }, 30000);

    // compile the indicator probe through the page (产物类别 = 指标)
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略 on C');
    await clickEl(conn, `document.querySelector('[data-testid="chart-study-import-open"]')`, 'import open on C');
    await clickEl(conn, `[...document.querySelectorAll('[aria-label="产物类别"] button')].find((b) => b.textContent === '指标')`, 'artifact kind 指标');
    await typeInto(conn, `document.querySelector('[data-testid="chart-study-import-textarea"]')`, GAP_PROBE_SRC, 'probe source textarea');
    let resultText = '';
    for (let attempt = 1; attempt <= 3 && !resultText.includes('编译成功'); attempt++) {
      if (attempt > 1) await waitFor('result cleared for re-compile (C)', () =>
        conn.eval(`document.querySelector('[data-testid="chart-study-import-result"]')?.textContent ?? ''`),
        15000, (v) => typeof v === 'string' && v.length === 0).catch(() => {});
      await clickEl(conn, `document.querySelector('[data-testid="chart-study-import-submit"]')`, `compile submit C #${attempt}`);
      resultText = await waitFor('compile result message (C)', () =>
        conn.eval(`document.querySelector('[data-testid="chart-study-import-result"]')?.textContent ?? ''`),
        120000, (v) => typeof v === 'string' && v.length > 0);
    }
    assertOk('probe import result reports success', resultText.includes('编译成功'), resultText.slice(0, 200), '编译成功…');
    const probeArtifact = net.compiles[net.compiles.length - 1];
    const probeArtifactId = probeArtifact?.artifactId;
    const probeArtifactName = probeArtifact?.name ?? 'gap-probe';
    assertOk('probe compile response has artifactId', !!probeArtifactId, probeArtifactId, 'string');
    assertOk('probe artifact compiled as kind=indicator', probeArtifact?.studyKind === 'indicator', probeArtifact?.studyKind, 'indicator');
    await waitFor('probe artifact auto-selected in picker', () =>
      conn.eval(`document.querySelector('[data-testid="chart-study-option-${probeArtifactId}"] input')?.checked ?? null`),
      15000, (v) => v === true);
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on C');

    const tMountC = Date.now();
    let sessC = null;
    try {
      // 编译成功即自动挂载：会话可能在完成点击之前就已订阅，因此不按 tMountC 过滤
      // subscribe 时间，直接认「最新一个 C/5m、带研究、已被订阅」的会话
      sessC = await waitFor('live C session with the probe study', async () => {
        const badge = await conn.eval(DOM.statusBadge);
        const layers = await conn.eval(DOM.layersText);
        if (badge !== '实时' || !layers.includes(probeArtifactName)) return null;
        const cand = net.sessionsChrono
          .filter((x) => x.instrumentId === INSTR_C && x.interval === '5m' && (x.studies?.length ?? 0) >= 1)
          .sort((a, b) => b.ts - a.ts)[0];
        if (!cand) return null;
        const acked = parseFrames(chartWsFrames('recv')).some((f) => f.frame.type === 'chart.subscribed' && f.frame.sessionId === cand.sessionId);
        return acked ? { sessionId: cand.sessionId, instrumentId: cand.instrumentId, interval: cand.interval } : null;
      }, 90000);
    } catch (err) {
      await shot(conn, OUT, '13a-c-session-stuck.png');
      const diag = await conn.eval("({ layers: document.querySelector('[data-testid=\"chart-study-layers\"]')?.textContent?.slice(0, 200) ?? null, badge: document.querySelector('[data-testid=\"chart-study-status\"]')?.textContent ?? null, title: document.querySelector('.instrument-title')?.textContent ?? null })");
      const lastPosts = net.http.filter((x) => x.path.includes('/chart-studies/sessions')).slice(-4).map((x) => `${x.method} ${x.status}`);
      throw new Fatal(`C session never went live; diag=${JSON.stringify(diag)} lastPosts=${JSON.stringify(lastPosts)} err=${String(err).slice(0, 100)}`);
    }
    assertOk('probe session live on C (5m)', sessC?.instrumentId === INSTR_C && sessC?.interval === '5m', sessC, 'C/5m live');
    const snapC = net.sessionsChrono
      .filter((x) => x.instrumentId === INSTR_C && x.interval === '5m' && (x.studies?.length ?? 0) >= 1)
      .sort((a, b) => b.ts - a.ts)[0];
    const probeStudy = (snapC?.studies ?? [])[0] ?? null;
    assertOk('probe snapshot has exactly one study with 2 series', snapC?.studies?.length === 1 && Object.keys(probeStudy?.pointsPerSeries ?? {}).length === 2,
      { studies: snapC?.studies?.length, series: Object.keys(probeStudy?.pointsPerSeries ?? {}) }, '1 study / 2 series');
    assertOk('probe study status ready (warmup 0, 20 bars)', probeStudy?.status === 'ready', probeStudy?.status, 'ready');

    // series + fill layer entries: probe/dots visible, no fills
    const probeToggles = await conn.eval(`[...document.querySelectorAll('[data-testid^="chart-layer-series-s0-"]')].map((el) => el.getAttribute('data-testid'))`);
    assertOk('probe/dots layer entries present', probeToggles.includes('chart-layer-series-s0-probe') && probeToggles.includes('chart-layer-series-s0-dots'),
      probeToggles, ['…s0-probe', '…s0-dots']);

    // opaque probe/dots ink must be on screen
    const pxProbe = await settledPixels(conn, (c) => c.gapProbe > 0 && c.gapDots > 0, 30000);
    assertOk('probe colour pixels > 0', pxProbe.gapProbe > 0, pxProbe.gapProbe, '>0');
    assertOk('dots colour pixels > 0', pxProbe.gapDots > 0, pxProbe.gapDots, '>0');

    // per-bar column checks (calibrated pixel-space): the probe/dots patterns themselves
    // anchor the mapping (their published values are exactly known), so the squashed
    // candle band does not matter
    const profC = await columnInkProfile(conn, ['gapProbe', 'gapDots']);
    const publishedC = new Map([
      ['gapProbe', Array.from({ length: 20 }, (_, i) => [i, i === 13 || i === 14 || i === 18 || i === 19 ? 10 : null])],
      ['gapDots', Array.from({ length: 20 }, (_, i) => [i, i === 13 || i === 15 || i === 17 ? 10 : null])],
    ]);
    const calC = calibrateMapping(profC, bars.slice(0, 20), profC.colors, publishedC, 'S11a-C', [
      { b0: 0, s: profC.candle.length / 20 },
      { b0: 0, s: profC.candle.length / 22 },
    ]);
    assertOk('C chart mapping calibrated (corr >= 0.5, validated by probe/dots patterns)',
      calC.corr >= 0.5 && calC.validated && calC.lastVisibleBar - calC.firstVisibleBar + 1 >= 18,
      { corr: calC.corr, validated: calC.validated, validation: calC.validation, firstVisibleBar: calC.firstVisibleBar, lastVisibleBar: calC.lastVisibleBar },
      'corr>=0.5 & validated & >=18 bars');
    const spacingC = calC.s;
    const halfC = Math.max(3, Math.floor(spacingC / 2));
    const perBar = [];
    let probePatternOk = true;
    let dotsPatternOk = true;
    for (let i = calC.firstVisibleBar; i <= calC.lastVisibleBar && i < 20; i++) {
      const cx = Math.round(calC.barX(i));
      const wantProbe = i === 13 || i === 14 || i === 18 || i === 19;
      const wantDots = i === 13 || i === 15 || i === 17;
      const probe = slotInk(profC.colors.gapProbe, cx - halfC, cx + halfC);
      const dots = slotInk(profC.colors.gapDots, cx - halfC, cx + halfC);
      const okProbe = wantProbe ? probe.total > 0 : probe.total === 0;
      const okDots = wantDots ? dots.total > 0 : dots.total === 0;
      probePatternOk = probePatternOk && okProbe;
      dotsPatternOk = dotsPatternOk && okDots;
      perBar.push({ bar: i, cx, probeWant: wantProbe, probePx: probe.total, dotsWant: wantDots, dotsPx: dots.total, ok: okProbe && okDots });
    }
    // 探针图 20 根 bar 在 fitContent 下不一定全部落进画布（spacing × 20 可能略大于
    // 画布宽度），因此按「可见窗口全覆盖」判定：左端最多缺 bar 0，右端必须在视野内。
    const visibleC = calC.lastVisibleBar - calC.firstVisibleBar + 1;
    assertOk('probe pattern covers every visible bar of the 20-bar chart', perBar.length === visibleC && visibleC >= 18
      && calC.firstVisibleBar <= 1 && calC.lastVisibleBar >= 19,
      { covered: perBar.length, visible: visibleC, firstVisibleBar: calC.firstVisibleBar, lastVisibleBar: calC.lastVisibleBar },
      'covered == visible, >=18 visible, first<=1, last>=19');
    assertOk('probe [10,10,null,null,null,10,10]: ink exactly on bars 13,14,18,19; zero on the gap bars 15,16,17 and everywhere else',
      probePatternOk, perBar.map((p) => ({ bar: p.bar, want: p.probeWant, px: p.probePx })), 'pattern exact');
    assertOk('dots [10,null,10,null,10]: isolated single points visible on bars 13,15,17; zero elsewhere',
      dotsPatternOk, perBar.map((p) => ({ bar: p.bar, want: p.dotsWant, px: p.dotsPx })), 'pattern exact');
    // strict inter-bar check: the whole x-range strictly between bar 14's slot and bar 18's slot
    // (including the 1-2px dead zones between candle runs) must be free of probe ink
    const gapFromC = Math.round(calC.barX(14) + halfC);
    const gapToC = Math.round(calC.barX(18) - halfC);
    const gapMidC = slotInk(profC.colors.gapProbe, gapFromC, gapToC);
    assertOk('no probe ink anywhere between bar 14 and bar 18 slots (no bridge across the gap)',
      gapToC > gapFromC && gapMidC.total === 0, { from: gapFromC, to: gapToC, px: gapMidC.total, perCol: gapMidC.perCol }, '0 px');
    globalThis.__gapProbe = {
      instrument: INSTR_C,
      artifactId: probeArtifactId,
      calibration: { b0: Number(calC.b0.toFixed(2)), s: Number(calC.s.toFixed(3)), corr: calC.corr, validated: calC.validated, firstVisibleBar: calC.firstVisibleBar, lastVisibleBar: calC.lastVisibleBar },
      spacing: Number(spacingC.toFixed(2)),
      perBar,
      gapRegion: { from: gapFromC, to: gapToC, px: gapMidC.total, perCol: gapMidC.perCol },
      pixels: { gapProbe: pxProbe.gapProbe, gapDots: pxProbe.gapDots },
      layerScale: globalThis.__layerScale ?? null,
    };
    await shot(conn, OUT, '13-gap-probe.png');

    // ---- 量程载体跟随图层显隐：取消勾选折线层后，其值不再撑大量程 ----
    // 探针/单点值都是 10.0，勾选时把价格轴拉到 0..120（蜡烛挤在顶部窄带）；
    // 蜡烛着色的垂直跨度 / 画布高度是量程是否收回的直接像素证据。
    const candleExtentFraction = async () => {
      await forceFrame(conn);
      return conn.eval(`(() => {
        const near = (a, b, tol) => Math.abs(a - b) <= tol;
        const isCandle = (r, g, b) =>
          (near(r, 77, 6) && near(g, 143, 6) && near(b, 90, 6)) ||
          (near(r, 184, 6) && near(g, 76, 6) && near(b, 76, 6)) ||
          (near(r, 44, 6) && near(g, 129, 6) && near(b, 80, 6)) ||
          (near(r, 179, 6) && near(g, 76, 6) && near(b, 69, 6));
        let lo = Infinity, hi = -1, h = 0;
        for (const cv of document.querySelectorAll('[data-testid="chart-main"] canvas')) {
          const ctx = cv.getContext('2d');
          if (!ctx || cv.width < 500 || cv.height < 100) continue;
          const img = ctx.getImageData(0, 0, cv.width, cv.height);
          const d = img.data, w = cv.width;
          h = Math.max(h, cv.height);
          for (let y = 0; y < cv.height; y++) for (let x = 0; x < w; x++) {
            const i = (y * w + x) * 4;
            if (d[i + 3] >= 200 && isCandle(d[i], d[i + 1], d[i + 2])) {
              if (y < lo) lo = y;
              if (y > hi) hi = y;
            }
          }
        }
        if (h <= 0 || hi < 0) return null;
        return Number(((hi - lo) / h).toFixed(3));
      })()`);
    };
    const extentTicked = await candleExtentFraction();
    // 取消勾选「缺口」（magenta 折线）：图元隐藏 + 量程载体 visible=false
    await clickEl(conn, `document.querySelector('[data-testid="chart-layer-series-s0-probe"]')`, 'untick 缺口 layer');
    await waitFor('缺口 layer unchecked', () =>
      conn.eval(`document.querySelector('[data-testid="chart-layer-series-s0-probe"] input')?.checked ?? null`),
      10000, (v) => v === false);
    const pxUntickedProbe = await settledPixels(conn, (c) => true, 20000);
    // 再取消勾选「单点」（cyan 单点）：两个 10.0 的量程来源都隐藏后，量程收回到蜡烛自身
    await clickEl(conn, `document.querySelector('[data-testid="chart-layer-series-s0-dots"]')`, 'untick 单点 layer');
    await waitFor('单点 layer unchecked', () =>
      conn.eval(`document.querySelector('[data-testid="chart-layer-series-s0-dots"] input')?.checked ?? null`),
      10000, (v) => v === false);
    const extentUnticked = await candleExtentFraction();
    assertOk('untick 缺口: probe line ink drops to 0 (display sync)', pxUntickedProbe.gapProbe === 0, pxUntickedProbe.gapProbe, 0);
    assertOk('untick both probe layers: candle vertical extent collapses onto its own price range (scale no longer stretched to 10.0)',
      extentTicked != null && extentUnticked != null && extentUnticked > extentTicked * 1.5,
      { extentTicked, extentUnticked }, 'after > before * 1.5');
    // 重新勾选两层：量程恢复拉伸，探针/单点墨迹回来
    await clickEl(conn, `document.querySelector('[data-testid="chart-layer-series-s0-probe"]')`, 'retick 缺口 layer');
    await clickEl(conn, `document.querySelector('[data-testid="chart-layer-series-s0-dots"]')`, 'retick 单点 layer');
    const pxReticked = await settledPixels(conn, (c) => c.gapProbe > 0 && c.gapDots > 0, 20000);
    const extentReticked = await candleExtentFraction();
    assertOk('retick both layers: probe/dots ink restored and extent stretched again',
      pxReticked.gapProbe > 0 && pxReticked.gapDots > 0 && extentReticked != null
        && extentReticked < (extentUnticked ?? 1) / 1.2,
      { gapProbe: pxReticked.gapProbe, gapDots: pxReticked.gapDots, extentReticked, extentUnticked }, 'restored');
    globalThis.__layerScale = { extentTicked, extentUnticked, extentReticked };
    await shot(conn, OUT, '15-layer-scale.png');

    // cleanup: untick the probe artifact
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略 on C (cleanup)');
    await tickOption(conn, `document.querySelector('[data-testid="chart-study-option-${probeArtifactId}"]')`, false, 'untick probe artifact');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on C (cleanup)');
    await waitFor('probe session DELETE 204 observed', () =>
      net.http.some((e) => e.method === 'DELETE' && e.path === `/api/v1/chart-studies/sessions/${sessC.sessionId}` && e.status === 204) ? true : null,
      15000);
    assertOk('probe session deleted', true, `DELETE ${sessC.sessionId} -> 204`, 204);
  });

  // ---------- S11b warmup exit via real close (instrument D, product UI) ----------
  await step('S11b-warmup-exit', async () => {
    await openInstrument(conn, 'S11b', INSTR_D, SYMBOL_D);
    await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '5 分')`, 'period 5m on D');
    await waitFor('candles drawn for D 5m', async () => {
      return conn.eval(`!!document.querySelector('[data-testid="chart-main"] canvas') && document.querySelector('.chart-ohlc')?.textContent?.includes('开') && !document.querySelector('.chart-ohlc')?.textContent?.includes('—')`);
    }, 30000);
    // mount the already-compiled reference strategy artifact on D (120 bars == warmup)
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略 on D');
    await tickOption(conn, `document.querySelector('[data-testid="chart-study-option-${artifactId()}"]')`, true, 'tick strategy on D');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on D');
    const tMountD = Date.now();
    let sessD = null;
    try {
      // 与 S11a 相同：不按 tMountD 过滤 subscribe 时间，直接认「最新一个 D/5m、
      // 带研究、已被订阅」的会话
      sessD = await waitFor('live D session with the strategy study', async () => {
        const badge = await conn.eval(DOM.statusBadge);
        const layers = await conn.eval(DOM.layersText);
        if (badge !== '实时' || !layers.includes(globalThis.__artifactName ?? '')) return null;
        const cand = net.sessionsChrono
          .filter((x) => x.instrumentId === INSTR_D && x.interval === '5m' && (x.studies?.length ?? 0) >= 1)
          .sort((a, b) => b.ts - a.ts)[0];
        if (!cand) return null;
        const acked = parseFrames(chartWsFrames('recv')).some((f) => f.frame.type === 'chart.subscribed' && f.frame.sessionId === cand.sessionId);
        return acked ? { sessionId: cand.sessionId, instrumentId: cand.instrumentId, interval: cand.interval } : null;
      }, 90000);
    } catch (err) {
      await shot(conn, OUT, '14a-d-session-stuck.png');
      const diag = await conn.eval("({ layers: document.querySelector('[data-testid=\"chart-study-layers\"]')?.textContent?.slice(0, 200) ?? null, badge: document.querySelector('[data-testid=\"chart-study-status\"]')?.textContent ?? null })");
      throw new Fatal(`D session never went live; diag=${JSON.stringify(diag)} err=${String(err).slice(0, 100)}`);
    }
    assertOk('strategy session live on D (5m)', sessD?.instrumentId === INSTR_D && sessD?.interval === '5m', sessD, 'D/5m live');
    const snapD = net.sessionsChrono
      .filter((x) => x.instrumentId === INSTR_D && x.interval === '5m' && (x.studies?.length ?? 0) >= 1)
      .sort((a, b) => b.ts - a.ts)[0];
    const stratD = (snapD?.studies ?? [])[0] ?? null;
    assertOk('D snapshot: strategy study with 120 candle bars', snapD?.candleCount === 120, snapD?.candleCount, 120);

    await waitFor('panel shows 预热中 (warming up)', async () => {
      const layers = await conn.eval(DOM.layersText);
      return layers.includes('预热中') && !layers.includes('就绪');
    }, 30000);
    const panelWarming = await conn.eval(DOM.layersText);
    assertOk('panel shows 预热中 before the extra close', panelWarming.includes('预热中') && !panelWarming.includes('就绪'),
      panelWarming.slice(0, 200), '预热中 (no 就绪)');
    assertOk('D snapshot study status warmingUp', stratD?.status === 'warmingUp', stratD?.status, 'warmingUp');

    // import bar 121 (bars[120]) through the real import endpoint
    const impD2 = await importCandles(token, null, candlesCsv(INSTR_D, '5m', bars.slice(120, 121)));
    assertOk('import D bar 121 (bars[120]) accepted', impD2.status === 200 && impD2.json?.candlesUpserted === 1,
      { status: impD2.status, up: impD2.json?.candlesUpserted }, { status: 200, up: 1 });

    const readyPatch = await waitFor('chart.patch carrying study.status=ready for D', () => {
      const frames = parseFrames(chartWsFrames('recv')).filter((f) => f.frame.type === 'chart.patch' && f.frame.sessionId === sessD.sessionId);
      return frames.find((f) => (f.frame.ops ?? []).some((o) => o.op === 'study.status' && o.status === 'ready')) ?? null;
    }, 30000);
    const readyOp = readyPatch.frame.ops.find((o) => o.op === 'study.status');
    assertOk('patch carries study.status op ready', readyOp?.op === 'study.status' && readyOp?.status === 'ready', readyOp, { op: 'study.status', status: 'ready' });
    assertOk('study.status op targets instance s0', readyOp?.instanceId === 's0', readyOp?.instanceId, 's0');
    note('D ready patch ops summary', {
      revision: readyPatch.frame.revision,
      baseRevision: readyPatch.frame.baseRevision,
      opCounts: readyPatch.frame.ops.reduce((m, o) => ({ ...m, [o.op]: (m[o.op] ?? 0) + 1 }), {}),
    });

    await waitFor('panel shows 就绪 after the close', async () => {
      const layers = await conn.eval(DOM.layersText);
      return layers.includes('就绪') && !layers.includes('预热中');
    }, 30000);
    const panelReady = await conn.eval(DOM.layersText);
    assertOk('panel shows 就绪 after the close', panelReady.includes('就绪') && !panelReady.includes('预热中'),
      panelReady.slice(0, 200), '就绪 (no 预热中)');
    await shot(conn, OUT, '14-warmup-ready.png');
    globalThis.__warmupExit = {
      instrument: INSTR_D,
      session: sessD.sessionId,
      barsBefore: snapD?.candleCount ?? null,
      snapshotStatusBefore: stratD?.status ?? null,
      panelBefore: panelWarming.slice(0, 400),
      importedBar: bars[120]?.openTime ?? null,
      patch: {
        revision: readyPatch.frame.revision,
        baseRevision: readyPatch.frame.baseRevision,
        op: { op: readyOp?.op, instanceId: readyOp?.instanceId, status: readyOp?.status },
      },
      panelAfter: panelReady.slice(0, 400),
    };

    // cleanup: untick the strategy on D
    await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`, 'picker 信号策略 on D (cleanup)');
    await tickOption(conn, `document.querySelector('[data-testid="chart-study-option-${artifactId()}"]')`, false, 'untick strategy on D');
    await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`, 'picker 完成 on D (cleanup)');
    await waitFor('D session DELETE 204 observed', () =>
      net.http.some((e) => e.method === 'DELETE' && e.path === `/api/v1/chart-studies/sessions/${sessD.sessionId}` && e.status === 204) ? true : null,
      15000);
    assertOk('D session deleted', true, `DELETE ${sessD.sessionId} -> 204`, 204);
  });

  // ---------- S12 console health (whole run) ----------
  await step('S12-console-health', async () => {
    assertOk('no Runtime.exceptionThrown during run', net.pageExceptions.length === 0, net.pageExceptions.length, 0);
    assertOk('no console.error during run', net.consoleErrors.length === 0, net.consoleErrors.length, 0);
  });

  // ---------- S13 (opt-in): mount the SMC layer in the real page ----------
  // AC-08 的浏览器侧证据：真页面里导入 SMC 结构脚本、勾选挂载，断言
  //   1) 会话快照里 SMC 研究的对象集合非空且字段合法（id/type/price/status）；
  //   2) 画布确实多出低透明度带状填充的墨迹（fillBear 计数增加）；
  // 不改变默认 15 步的行为，只有 E2E_WITH_SMC=1 时才跑。
  if (WITH_SMC) {
    await step('S13-smc-layer-in-page', async () => {
      await conn.send('Page.navigate', { url: `${BASE}/markets/crypto/${encodeURIComponent(INSTR_A)}` });
      await waitFor('A page for SMC', () => conn.eval(`document.querySelector('.instrument-title')?.textContent ?? ''`),
        30000, (v) => typeof v === 'string' && v.includes(SYMBOL_A));
      await clickEl(conn, `[...document.querySelectorAll('[aria-label="K 线周期"] button')].find((b) => b.textContent === '5 分')`,
        'period 5m for SMC');
      await waitFor('candles drawn before SMC', () =>
        conn.eval(`!!document.querySelector('[data-testid="chart-main"] canvas')`), 30000);
      const pxBefore = await settledPixels(conn, (c) => c.fillBear >= 0);

      // 会话窗口之外还要有更早的历史，否则 hasMore=false、「加载更早」按钮不出现，
      // 左边界翻页这条路径就无从触发。
      const firstMs = Date.parse(bars[0].openTime);
      const older = [];
      for (let i = 600; i >= 1; i--) {
        const t = firstMs - i * 300_000;
        const close = 100 + ((i * 7) % 11) * 0.5;
        older.push({
          openTime: new Date(t).toISOString().replace('.000Z', 'Z'),
          closeTime: new Date(t + 300_000).toISOString().replace('.000Z', 'Z'),
          open: close.toFixed(2),
          high: (close + 1).toFixed(2),
          low: (close - 1).toFixed(2),
          close: close.toFixed(2),
          volume: '9.5',
        });
      }
      globalThis.__backfilledFirst = older[0].openTime;
      const backfill = await importCandles(globalThis.__seed.token, null, candlesCsv(INSTR_A, '5m', older));
      assertOk('600 older bars seeded for history paging', backfill.status === 200,
        { status: backfill.status, up: backfill.json?.candlesUpserted }, 200);

      const SMC_SRC = readFileSync(SMC_SRC_PATH, 'utf8');
      assertOk('SMC source loaded', SMC_SRC.length > 5000, SMC_SRC.length, '>5000 chars');
      await clickEl(conn, `[...document.querySelectorAll('.picker-toggle')].find((b) => b.textContent.includes('信号策略'))`,
        'picker 信号策略 for SMC');
      await clickEl(conn, `document.querySelector('[data-testid="chart-study-import-open"]')`, 'import open for SMC');
      await typeInto(conn, `document.querySelector('[data-testid="chart-study-import-textarea"]')`, SMC_SRC, 'SMC textarea');
      await waitFor('SMC compile submit enabled',
        () => conn.eval(`!document.querySelector('[data-testid="chart-study-import-submit"]')?.disabled`), 15000);
      const tImport = Date.now();
      let smcResult = '';
      for (let attempt = 1; attempt <= 3 && !smcResult.includes('编译成功'); attempt++) {
        if (attempt > 1) await waitFor('SMC result cleared', () =>
          conn.eval(`document.querySelector('[data-testid="chart-study-import-result"]')?.textContent ?? ''`),
          15000, (v) => typeof v === 'string' && v.length === 0).catch(() => {});
        await clickEl(conn, `document.querySelector('[data-testid="chart-study-import-submit"]')`, `SMC submit #${attempt}`);
        smcResult = await waitFor('SMC compile result', () =>
          conn.eval(`document.querySelector('[data-testid="chart-study-import-result"]')?.textContent ?? ''`),
          180000, (v) => typeof v === 'string' && v.length > 0);
      }
      assertOk('SMC import succeeds', smcResult.includes('编译成功'), smcResult.slice(0, 200), '编译成功');
      const smcArtifact = [...net.compiles].reverse().find((c) => c.ts >= tImport) ?? net.compiles[net.compiles.length - 1];
      const smcArtifactId = smcArtifact?.artifactId;
      assertOk('SMC compile has artifactId', !!smcArtifactId, smcArtifactId, 'string');
      assertOk('SMC compiled as strategy kind', smcArtifact?.studyKind === 'strategy', smcArtifact?.studyKind, 'strategy');
      await waitFor('SMC artifact auto-selected', () =>
        conn.eval(`document.querySelector('[data-testid="chart-study-option-${smcArtifactId}"] input')?.checked ?? null`),
        15000, (v) => v === true);
      await clickEl(conn, `[...document.querySelectorAll('.picker-menu button')].filter((b) => b.textContent === '完成').pop()`,
        'picker done for SMC');

      const smcSnapshot = await waitFor('snapshot with SMC objects', () => {
        const snap = lastSnapshot();
        if (!snap) return null;
        const study = (snap.studies ?? []).find((s) => s.sourceRef?.artifactId === smcArtifactId);
        if (!study) return null;
        if (!Array.isArray(study.objects) || study.objects.length === 0) return null;
        return snap;
      }, 180000);
      const smcStudy = smcSnapshot.studies.find((s) => s.sourceRef?.artifactId === smcArtifactId);
      assertOk('SMC study carries objects', smcStudy.objects.length > 0, smcStudy.objects.length, '>0');
      // 对象类型由运行时校验（swing/structure/orderBlock/fvg/zone/prevLevel…），这里只断言
      // 每条对象都有 id、非空类型、合法状态与锚点；价格/区间由下面的专项断言覆盖。
      const badObjects = smcStudy.objects.filter((o) => typeof o.type !== 'string' || o.type.length === 0
        || !o.id || !o.anchorTime);
      assertOk('every SMC object has id/type/anchor', badObjects.length === 0, badObjects.slice(0, 2), 'none');
      const distinctTypes = new Set(smcStudy.objects.map((o) => o.type));
      const pricedObjects = smcStudy.objects.filter((o) => typeof o.price?.value === 'number');
      assertOk('SMC objects use several validated types', distinctTypes.size >= 3, distinctTypes.size, '>=3');
      const statuses = new Set(smcStudy.objects.map((o) => o.status));
      assertOk('SMC objects carry numeric price values', pricedObjects.length > 0, pricedObjects.length, '>0');
      assertOk('SMC object statuses are from the enum', [...statuses].every((s) => s === 'active' || s === 'mitigated' || s === 'confirmed'),
        [...statuses], 'active|mitigated|confirmed');
      globalThis.__smcObjects = smcStudy.objects.map((o) => ({ id: o.id, type: o.type, status: o.status }));
      // AC-09 前视层：同一价格有两层 —— 默认层 lookahead=off（收完才可见），
      // 前视外观层 id 前缀 lookahead:、meta.lookahead=on、点线且带 baseId 指回默认层。
      const lookaheadOff = smcStudy.objects.filter((o) => o.meta?.lookahead === 'off');
      const lookaheadOn = smcStudy.objects.filter((o) => o.meta?.lookahead === 'on');
      assertOk('both lookahead layers are present', lookaheadOff.length > 0 && lookaheadOn.length > 0,
        { off: lookaheadOff.length, on: lookaheadOn.length }, 'both > 0');
      assertOk('lookahead layer is a separate labelled overlay',
        lookaheadOn.every((o) => o.id.startsWith('lookahead:') && o.meta?.baseId && o.label.includes('†')),
        lookaheadOn.slice(0, 1).map((o) => ({ id: o.id, label: o.label, baseId: o.meta?.baseId })), 'id/baseId/†');
      assertOk('lookahead layer is visually distinct (dotted + dimmer)',
        lookaheadOn.every((o) => o.style?.lineStyle === 'dotted' && (o.style?.opacity ?? 1) < 0.4),
        lookaheadOn.slice(0, 1).map((o) => o.style), 'dotted + opacity<0.4');
      assertOk('default layer only becomes visible once the period closed',
        lookaheadOff.every((o) => o.firstVisibleTime >= o.confirmTime),
        lookaheadOff.slice(0, 1).map((o) => ({ f: o.firstVisibleTime, c: o.confirmTime })), 'f >= c');

      const pxAfter = await settledPixels(conn, (c) => c.fillBear > pxBefore.fillBear, 20000);
      assertOk('SMC layer adds band ink to the canvas', pxAfter.fillBear > pxBefore.fillBear,
        { before: pxBefore.fillBear, after: pxAfter.fillBear }, 'after > before');
      await shot(conn, OUT, '20-smc-layer.png');
    });

    // ---------- S15 (opt-in): 左边界翻页（研究层历史独立于 K 线分页） ----------
    await step('S15-smc-history-left-edge', async () => {
      const olderFirst = globalThis.__backfilledFirst ?? bars[0].openTime;
      const beforePages = net.historyPages.length;
      const button = `document.querySelector('[data-testid="chart-studies-load-older"]')`;
      for (let i = 0; i < 6; i++) {
        const present = await conn.eval(`!!${button}`);
        if (!present) break;
        await clickEl(conn, button, `load older #${i}`);
        await forceFrame(conn);
        await sleep(1500);
        const last = net.historyPages[net.historyPages.length - 1];
        if (net.historyPages.length > beforePages && last
          && (last.nextCursor === null || last.nextCursor === undefined)) break;
      }
      const pages = net.historyPages.slice(beforePages);
      assertOk('left-edge button fetched study history pages', pages.length >= 1, pages.length, '>=1');
      const allTimes = [];
      const firstTimes = [];
      let objectsSeen = 0;
      for (const page of pages) {
        const candles = page.candles ?? [];
        assertOk('history page carries candles', candles.length > 0, candles.length, '>0');
        const times = candles.map((c) => c.openTime);
        assertOk('candles ascend inside the page',
          times.every((v, k) => k === 0 || v > times[k - 1]), times.slice(0, 2), 'ascending');
        firstTimes.push(times[0]);
        allTimes.push(...times);
        for (const st of page.studies ?? []) objectsSeen += (st.objects ?? []).length;
      }
      for (let i = 1; i < firstTimes.length; i++) {
        assertOk(`page ${i} starts strictly earlier than page ${i - 1}`, firstTimes[i] < firstTimes[i - 1],
          { prev: firstTimes[i - 1], cur: firstTimes[i] }, 'cur < prev');
      }
      const unique = new Set(allTimes);
      assertOk('no candle is repeated across pages', unique.size === allTimes.length,
        { total: allTimes.length, unique: unique.size }, 'equal');
      assertOk('history pages carry study objects', objectsSeen > 0, objectsSeen, '>0');
      const lastPage = pages[pages.length - 1];
      assertOk('the study history reaches its start',
        !!lastPage && (lastPage.nextCursor === null || lastPage.nextCursor === undefined),
        lastPage?.nextCursor ?? null, null);
      assertOk('oldest page reaches the first available bar',
        allTimes.length > 0 && allTimes.reduce((a, b) => (a < b ? a : b)) <= olderFirst,
        { oldest: allTimes.length > 0 ? allTimes.reduce((a, b) => (a < b ? a : b)) : null, backfilledFirst: olderFirst },
        '<= first backfilled bar');
      await shot(conn, OUT, '22-smc-history-left-edge.png');
    });

    // ---------- S14 (opt-in): 断线期间补一根 bar，重连后对象集合必须收敛到权威快照 ----------
    await step('S14-smc-reconnect-objects', async () => {
      const sessionId = lastSnapshot().sessionId;
      const beforeIds = new Set((globalThis.__smcObjects ?? []).map((o) => o.id));
      const sentBefore = chartWsFrames('sent').length;
      const recvBefore = chartWsFrames('recv').length;
      const handshakesBefore = net.wsHandshakes.length;

      // 先断开网络，制造真实的「丢帧」窗口
      await conn.send('Network.emulateNetworkConditions', {
        offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0,
      });
      await dropRelay();
      await sleep(1000);

      // 断线期间服务端前进一个 revision（追加一根 bar，可能产生新对象）
      const lastBar = bars[bars.length - 1];
      const openMs = Date.parse(lastBar.openTime) + 300_000;
      const extraBar = {
        openTime: new Date(openMs).toISOString().replace('.000Z', 'Z'),
        closeTime: new Date(openMs + 300_000).toISOString().replace('.000Z', 'Z'),
        open: lastBar.close,
        high: (Number(lastBar.close) + 1).toFixed(2),
        low: (Number(lastBar.close) - 1).toFixed(2),
        close: (Number(lastBar.close) + 0.5).toFixed(2),
        volume: '12.5',
      };
      const write = await importCandles(globalThis.__seed.token, null, candlesCsv(INSTR_A, '5m', [extraBar]));
      assertOk('bar imported while the chart socket is down', write.status === 200, write.status, 200);
      await sleep(2500);
      await conn.send('Network.emulateNetworkConditions', {
        offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
      });
      const tOnline = Date.now();

      const handshake = await waitFor('SMC reconnect handshake', () =>
        net.wsHandshakes.find((h, i) => i >= handshakesBefore && h.status === 101 && h.ts >= tOnline) ?? null, 30000);
      assertOk('chart WS reconnects after the drop', !!handshake, handshake, '101');

      const resub = await waitFor('resubscribe with the last applied revision', () => {
        const frames = parseFrames(chartWsFrames('sent').slice(sentBefore))
          .filter((f) => f.frame.type === 'chart.subscribe' && f.frame.sessionId === sessionId);
        return frames.length > 0 ? frames[frames.length - 1] : null;
      }, 30000);
      assertOk('resubscribe carries afterRevision', typeof resub.frame.afterRevision === 'number',
        resub.frame.afterRevision, 'number');

      const resumed = await waitFor('chart.subscribed after reconnect', () => {
        const frames = parseFrames(chartWsFrames('recv').slice(recvBefore))
          .filter((f) => f.frame.type === 'chart.subscribed' && f.frame.sessionId === sessionId);
        return frames.length > 0 ? frames[0] : null;
      }, 30000);
      assertOk('server resumed the session at or beyond the client revision',
        resumed.frame.headRevision >= resub.frame.afterRevision,
        { head: resumed.frame.headRevision, after: resub.frame.afterRevision }, 'head >= after');

      // 客户端模型 = 断线前快照的对象 + 重连后收到的 object.upsert/delete（reset 则直接重拉）
      // 从「该会话当前权威快照」出发建客户端模型（不要用创建时的 201 响应体：
      // 它可能来自另一个实例/更早的 revision，会让对象集合天然对不上）。
      const baseline = await fetch(API + '/api/v1/chart-studies/sessions/' + sessionId + '/snapshot', {
        headers: { authorization: 'Bearer ' + globalThis.__seed.token },
      }).then((r) => r.json());
      const model = new Map((baseline.studies.flatMap((s) => s.objects ?? [])).map((o) => [o.id, o]));
      const reconnectFrames = parseFrames(chartWsFrames('recv').slice(recvBefore));
      let sawReset = false;
      let upserts = 0;
      for (const f of reconnectFrames) {
        if (f.frame.type === 'chart.reset') sawReset = true;
        if (f.frame.type !== 'chart.patch') continue;
        for (const op of f.frame.ops ?? []) {
          if (op.op === 'object.upsert') {
            if (op.row?.status === 'deleted') model.delete(op.row.id);
            else { model.set(op.row.id, op.row); upserts += 1; }
          } else if (op.op === 'object.delete') {
            model.delete(op.id);
          }
        }
      }

      const authoritative = await fetch(API + '/api/v1/chart-studies/sessions/' + sessionId + '/snapshot', {
        headers: { authorization: 'Bearer ' + globalThis.__seed.token },
      }).then((r) => r.json());
      const smcStudy = authoritative.studies.find((s) => (s.objects ?? []).length > 0);
      const authIds = new Set((smcStudy?.objects ?? []).map((o) => o.id));

      assertOk('reconnect delivered the missed revision',
        sawReset || resumed.frame.headRevision > resub.frame.afterRevision,
        { reset: sawReset, after: resub.frame.afterRevision, head: resumed.frame.headRevision },
        'reset or head > after');
      if (!sawReset) {
        const modelIds = new Set(model.keys());
        const same = modelIds.size === authIds.size && [...authIds].every((id) => modelIds.has(id));
        assertOk('client object model converges to the authoritative snapshot', same,
          { model: modelIds.size, server: authIds.size, upserts }, 'same id set');
      }
      // 断线期间服务端前进了一根 bar：脚本的生命周期上限允许每根 bar 淘汰/替换对象——
      // 换周期（日/周/月）时旧组撤销、新组同时发出（每组 base+前视层共 4 条，至多 3 组 = 12 条）、
      // 摆动点每个 (scope,side) 至多淘汰 1 条 = 4 条、结构线至多 1 条、摆动区间至多替换 3 条，
      // 合计至多 20 条；除此之外断线前的对象必须全部保留（重连收敛到权威快照由上面的等集断言覆盖）。
      // 被撤回的 id 必须属于生命周期管理的前缀集合（缺口/订单块等对象被意外丢弃时能抓到）。
      const lifecycleManaged = (id) => ['prev:', 'lookahead:prev:', 'swing-high:', 'swing-low:',
        'internal-high:', 'internal-low:', 'structure:', 'zone:', 'equal:'].some((p) => id.startsWith(p));
      const evicted = [...beforeIds].filter((id) => !authIds.has(id));
      assertOk('reconnect kept the pre-drop objects (lifecycle eviction bounded)',
        evicted.length <= 20 && evicted.every(lifecycleManaged),
        { before: beforeIds.size, after: authIds.size, evicted }, '<=20 evicted, lifecycle-managed');
      const err = await conn.eval(DOM.layersError);
      assertOk('layer panel has no error after reconnect', err === null, err, null);
      await shot(conn, OUT, '21-smc-reconnect.png');
    });

    // ---------- S16 (opt-in): 右侧留白开关 —— 打开后可向右拖出空白区 ----------
    if (process.env.E2E_FREE_RIGHT === '1') {
      await step('S16-free-right-blank', async () => {
        const rect = await getRect(conn, `document.querySelector('[data-testid="chart-main"]')`);
        const toggle = `document.querySelector('[data-testid="chart-free-right-toggle"]')`;
        const readRange = () => conn.eval(`(() => {
          const dbg = globalThis.__chartDebug;
          if (!dbg) return null;
          const r = dbg.range();
          return r ? { from: Number(r.from.toFixed(2)), to: Number(r.to.toFixed(2)) } : null;
        })()`);
        // 朝「空白」方向拖两次，取两次里更大的 to（图表刚改完选项时第一次拖动可能被吞）
        const dragToBlank = async () => {
          let maxTo = null;
          for (let i = 0; i < 2; i++) {
            await dragPan(conn, rect, -1);
            await sleep(400);
            const r = await readRange();
            if (r && (maxTo == null || r.to > maxTo)) maxTo = r.to;
          }
          return maxTo;
        };

        const text0 = await conn.eval(`(${toggle})?.textContent ?? ''`);
        assertOk('free-right toggle exists and starts off', text0.includes('关'), text0, '关');

        await sleep(400);
        const clampedTo = await dragToBlank();
        assertOk('chart exposes the dev range hook', clampedTo != null, clampedTo, 'number');

        await conn.eval(`(() => { const b = ${toggle}; if (b) b.click(); return !!b; })()`);
        await sleep(600);
        const text1 = await conn.eval(`(${toggle})?.textContent ?? ''`);
        assertOk('free-right toggle switches on', text1.includes('开'), text1, '开');

        const freeTo = await dragToBlank();
        assertOk('free-right lets the view pan past the last bar (blank space)',
          freeTo != null && clampedTo != null && freeTo > clampedTo + 3,
          { clampedTo, freeTo }, 'freeTo > clampedTo + 3');
        await shot(conn, OUT, '23-free-right-blank.png');

        await conn.eval(`(() => { const b = ${toggle}; if (b) b.click(); return !!b; })()`);
        await sleep(400);
        await dragPan(conn, rect, 1);
        await sleep(400);
        await dragPan(conn, rect, 1);
        await sleep(400);
        const back = await readRange();
        assertOk('turning free-right off clamps again',
          !!back && clampedTo != null && back.to <= clampedTo + 3,
          { clampedTo, backTo: back?.to ?? null }, 'backTo <= clampedTo + 3');
      });
    }


  }
}

function summarizeFrame(f) {
  if (!f || typeof f.type !== 'string' || !f.type.startsWith('chart.')) return { type: f?.type ?? '?' };
  const out = { type: f.type, sessionId: f.sessionId, epoch: f.epoch };
  if (f.type === 'chart.subscribe') out.afterRevision = f.afterRevision;
  if (f.type === 'chart.subscribed') { out.afterRevision = f.afterRevision; out.headRevision = f.headRevision; }
  if (f.type === 'chart.patch') {
    out.baseRevision = f.baseRevision;
    out.revision = f.revision;
    out.asOf = f.asOf;
    out.opCounts = {};
    out.eventRows = [];
    for (const op of f.ops ?? []) {
      out.opCounts[op.op] = (out.opCounts[op.op] ?? 0) + 1;
      if (op.op === 'event.upsert') {
        out.eventRows.push({ kind: op.row.kind, order: op.row.order, anchorTime: op.row.anchorTime, observedAt: op.row.observedAt });
      }
      if (op.op === 'event.delete') out.eventRows.push({ deletedId: op.id });
    }
  }
  if (f.type === 'chart.reset') { out.reason = f.reason; out.action = f.action; }
  if (f.type === 'chart.error') { out.code = f.code; out.message = f.message; }
  return out;
}

// ---------- driver bootstrap ----------
try {
  startViteProc();
  await startRelay();
  await waitBase(true);
  await runScenario();
} catch (err) {
  exitCode = 1;
  console.error('RUN FAILED:', redactText(err && err.stack ? err.stack : err));
} finally {
  timings.end = new Date().toISOString();
  stopFrameDriver();
  await dropRelay().catch(() => {});
  try { relayServer?.close(() => {}); } catch { /* ignore */ }
  for (const s of [...relaySockets]) { try { s.destroy(); } catch { /* ignore */ } }
  const httpChart = net.http.filter((e) => e.path.startsWith('/api/v1/chart-studies/'))
    .map((e) => ({ method: e.method, path: e.path, status: e.status, ts: e.ts }));
  const wsChart = [
    ...parseFrames(chartWsFrames('sent')).map((f) => ({ dir: 'sent', ts: f.ts, ...summarizeFrame(f.frame) })),
    ...parseFrames(chartWsFrames('recv')).map((f) => ({ dir: 'recv', ts: f.ts, ...summarizeFrame(f.frame) })),
  ].sort((a, b) => a.ts - b.ts);
  const stepTimings = assertions.filter((a) => a.name === '__step_done__' || a.name === '__step_failed__')
    .map((a) => ({ step: a.step, ok: a.pass, ms: a.ms }));
  const failed = assertions.filter((a) => a.pass === false && !a.name.startsWith('__'));
  const evidence = {
    environment: {
      chrome: chromeVersion,
      headless: !HEADED,
      viewport: { width: VIEW_W, height: VIEW_H, deviceScaleFactor: 1 },
      node: process.version,
      base: BASE,
      api: API,
      instrumentA: INSTR_A,
      instrumentB: INSTR_B,
      instrumentC: INSTR_C,
      instrumentD: INSTR_D,
      user: EMAIL,
      startedAt: timings.start,
      finishedAt: timings.end,
    },
    steps: stepTimings,
    assertions,
    failedAssertions: failed,
    httpChartStudyCalls: httpChart,
    sessions: net.sessionsChrono.map((x) => ({ ts: x.ts, sessionId: x.sessionId, instrumentId: x.instrumentId, interval: x.interval, limit: x.limit ?? null, candleCount: x.candleCount ?? null, firstOpen: x.firstOpen ?? null, lastOpen: x.lastOpen ?? null, historyStart: x.historyStart ?? null, studies: x.studies ?? null })),
    wsChartFrames: wsChart,
    pixelCounts: {
      mount: globalThis.__pxMount ?? null,
      zoom: globalThis.__pxZoom ?? null,
      toggle: globalThis.__pxToggle ?? null,
      param: globalThis.__pxParam ?? null,
      instrumentB: globalThis.__pxB ?? null,
      remove: globalThis.__pxRemove ?? null,
      clean: globalThis.__pxClean ?? null,
    },
    gapProbe: globalThis.__gapProbe ?? null,
    zoomAlignment: globalThis.__zoomAlignment ?? null,
    warmupExit: globalThis.__warmupExit ?? null,
    pageExceptions: net.pageExceptions,
    consoleErrors: net.consoleErrors,
    wsConnections: net.wsConnections,
    wsHandshakes: net.wsHandshakes,
  };
  // fail-closed guard: refuses to persist any credential-shaped content
  writeEvidenceFile(join(OUT, 'evidence.json'), JSON.stringify(evidence, null, 2));

  // readable per-run evidence texts (same fail-closed guard)
  const fmtRows = (rows) => rows.map((r) => JSON.stringify(r)).join('\n');
  try {
    const gp = globalThis.__gapProbe;
    const za = globalThis.__zoomAlignment;
    if (gp) {
      const lines = [
        'gap probe (controlled + real strategy), product UI, real Chrome',
        '',
        '== controlled probe: instrument C, 20 bars, indicator compiled via POST /chart-studies/compile (kind=indicator) ==',
        `artifactId=${gp.artifactId}`,
        `mapping: ${JSON.stringify(gp.calibration ?? {})} spacing≈${gp.spacing}px`,
        `total opaque ink: probe(#FF00FF)=${gp.pixels.gapProbe}px dots(#00FFFF)=${gp.pixels.gapDots}px`,
        '',
        'per-bar expected/observed (slot = candle run center ± floor(spacing/2)):',
        'probe  want pattern: bars 13,14,18,19 >0; bars 0..12,15,16,17 =0   ([10,10,null,null,null,10,10] on bars 13..19)',
        'dots   want pattern: bars 13,15,17 >0; others =0                   ([10,null,10,null,10] on bars 13..17)',
        ...gp.perBar.map((p) => `bar ${String(p.bar).padStart(2)} cx=${String(p.cx).padStart(4)} probe want=${p.probeWant ? '>0' : '=0'} got=${p.probePx} | dots want=${p.dotsWant ? '>0' : '=0'} got=${p.dotsPx} | ${p.ok ? 'OK' : 'MISMATCH'}`),
        '',
        `inter-slot gap region (strictly between bar 14 and bar 18 slots, x ${gp.gapRegion.from}..${gp.gapRegion.to}): probe px=${gp.gapRegion.px} (expect 0; pre-fix bug drew a bridging line here)`,
        ...Object.entries(gp.gapRegion.perCol ?? {}).map(([x, n]) => `  gap col ${x}: ${n}`),
        '',
        '== 量程载体跟随图层显隐 ==',
        '蜡烛着色垂直跨度 / 画布高度（量程被 10.0 拉伸时小，收回蜡烛自身量程时大）：',
        ...fmtRows(gp.layerScale ? [gp.layerScale] : []),
      ];
      if (za) {
        lines.push(
          '',
          '== real strategy (instrument A, session bars 0..419, left-clamped full view) ==',
          'NOTE: the backend publishes strategy points only for compute indices >= warmup (120);',
          'bars 1..8 (bear null between the bar-0 0.0 point and bar 9) are never published, so the',
          'bar-0/9 gap is verified via the controlled probe above; below are the live session gaps.',
          '',
          'null gaps between published segments (up to 2 widest per series): expect 0 px inside, ink on both flanks',
          fmtRows(za.gapRows ?? []),
        );
      }
      writeEvidenceFile(join(OUT, 'gap-probe.txt'), lines.join('\n') + '\n');
    }
  } catch (err) {
    console.error('gap-probe.txt write failed:', redactText(String(err)).slice(0, 300));
  }
  try {
    const za = globalThis.__zoomAlignment;
    if (za) {
      const lines = [
        'zoom + pan alignment (instrument A, product UI, real Chrome, calibrated pixel mapping)',
        `wheelTicks=${za.wheelTicks} (expect > 0: a real wheel zoom must have happened), mechanisms=${JSON.stringify(za.zoomMechanisms ?? {})}`,
        `bars in view before zoom (calibrated)=${za.barsBeforeZoom}`,
        `bars in view after zoom (calibrated)=${za.barsAfterZoom} (target <= ${Math.floor((za.barsBeforeZoom ?? 2) / 2)})`,
        `initial mapping=${JSON.stringify(za.calibrationInitial ?? {})}`,
        '',
        'alignment after zoom (calibrated window; sampled bar columns ±2px must match snapshot values):',
        fmtRows(za.alignZoom?.rows ?? []),
        `anchors in window=${za.alignZoom?.anchorsInRange ?? 0} checked:`,
        fmtRows(za.alignZoom?.anchorRows ?? []),
        '',
        'alignment after pan back to the data start (left-clamped window):',
        fmtRows(za.alignPan?.rows ?? []),
        `anchors in window=${za.alignPan?.anchorsInRange ?? 0} checked:`,
        fmtRows(za.alignPan?.anchorRows ?? []),
        '',
        `mapping note: ${za.note ?? ''}`,
      ];
      writeEvidenceFile(join(OUT, 'zoom-alignment.txt'), lines.join('\n') + '\n');
    }
  } catch (err) {
    console.error('zoom-alignment.txt write failed:', redactText(String(err)).slice(0, 300));
  }
  try {
    const we = globalThis.__warmupExit;
    if (we) {
      const lines = [
        'warmup exit (instrument D, 120 bars == strategy warmup 120, product UI)',
        `session=${we.session} snapshotBars=${we.barsBefore} snapshotStatus=${we.snapshotStatusBefore}`,
        '',
        'panel text before the extra close (expect 预热中, no 就绪):',
        we.panelBefore,
        '',
        `imported bar (via POST /marketdata/import/csv): openTime=${we.importedBar}`,
        `patch op: ${JSON.stringify(we.patch.op)} (frame revision=${we.patch.revision} baseRevision=${we.patch.baseRevision})`,
        '',
        'panel text after the close (expect 就绪, no 预热中):',
        we.panelAfter,
      ];
      writeEvidenceFile(join(OUT, 'warmup-exit.txt'), lines.join('\n') + '\n');
    }
  } catch (err) {
    console.error('warmup-exit.txt write failed:', redactText(String(err)).slice(0, 300));
  }

  const byStep = new Map();
  for (const a of assertions) {
    if (a.name.startsWith('__') || a.name.startsWith('info:')) continue;
    const row = byStep.get(a.step) ?? { pass: 0, fail: 0 };
    if (a.pass) row.pass += 1; else row.fail += 1;
    byStep.set(a.step, row);
  }
  console.log('\n=== PASS/FAIL by step ===');
  for (const [s, r] of byStep) {
    console.log(`${r.fail === 0 ? 'PASS' : 'FAIL'}  ${s.padEnd(28)} ${r.pass} ok, ${r.fail} failed`);
  }
  if (failed.length > 0) {
    console.log('\nFailed assertions:');
    for (const f of failed) {
      console.log(`  [${f.step}] ${f.name} — observed=${redactText(JSON.stringify(f.observed) ?? '').slice(0, 200)} expected=${redactText(JSON.stringify(f.expected) ?? '')}`);
    }
  }
  const allOk = exitCode === 0 && failed.length === 0 && stepTimings.every((s) => s.ok);
  console.log(`\nEvidence: ${join(OUT, 'evidence.json')}`);
  console.log(`Screenshots: ${OUT}`);
  console.log(`Wall time: ${(new Date(timings.end) - new Date(timings.start)) / 1000}s`);
  console.log(allOk ? 'RESULT: PASS' : 'RESULT: FAIL');
  try { chrome.kill(); } catch { /* already gone */ }
  try { viteProc?.kill(); } catch { /* ignore */ }
  await sleep(400);
  try { rmSync(profileDir, { recursive: true, force: true }); } catch { /* ignore */ }
  process.exit(allOk ? 0 : 1);
}
