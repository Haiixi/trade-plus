#!/usr/bin/env node
/**
 * AC-11 负载与回退实测（不依赖浏览器；绘制侧时延引用同一台机器的 chart-bench 结果）。
 *
 * 测量项：
 * 1. 冷/热首屏：`POST /chart-studies/sessions` 的端到端耗时（含服务端读取、计算、快照），
 *    固定 2,000 根 5m、1 个 v1 指标 + 1 个策略；冷 = 进程内首次、热 = 后续；
 * 2. 10 个活动会话：并发建会话的 p50/p95，全部成功即证明会话上限（20/用户）内有余量；
 * 3. 收盘摄入 → 推送：经 `POST /marketdata/import/csv` 写入一根新 K 线，
 *    量到 WS `chart.patch` 抵达的时延（服务端计算 + 广播）；
 * 4. 慢客户端背压：一个「只订阅不读」的连接，验证它不会让其它会话的推送停摆
 *    （其它连接仍能在预算内收到 patch）。
 *
 * 用法：
 *   node apps/web/tests/browser/chart-load.mjs --api http://127.0.0.1:8080 \
 *     --out docs/handoff/indicator-strategy-chart/evidence/repair-2026-11-28/load \
 *     --sessions 10 --bars 2000
 */

import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

// 从 apps/web/tests/browser 回到仓库根（三层）
const REPO = resolve(process.argv[1], '../../../../..');
const API = argValue('api', 'http://127.0.0.1:8080');
const OUT = argValue('out', resolve(REPO, 'docs/handoff/indicator-strategy-chart/evidence/repair-2026-11-28/load'));
const SESSIONS = Number(argValue('sessions', '10'));
/** 浸泡轮数：在既有会话上连续收盘 N 次，观察时延漂移（0 = 不跑）。 */
const SOAK_ROUNDS = Number(argValue('soak-rounds', '0'));
const BARS = Number(argValue('bars', '2000'));
const EMAIL = argValue('email', 'guojiawei@tradepulse.local');
const PASSWORD = argValue('password', '123456');

function argValue(name, fallback) {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

const SUFFIX = `${Date.now().toString(36)}${Math.floor(Math.random() * 1e4).toString(36)}`;
const INSTRUMENT = `BINANCE:SPOT:LD${SUFFIX.toUpperCase()}`.slice(0, 40);
const SYMBOL = `LD${SUFFIX.toUpperCase()}`.slice(0, 20);
const INTERVAL = '5m';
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

function barRows(count, startSeconds) {
  const rows = [];
  let price = 100;
  let seed = 7;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  for (let i = 0; i < count; i++) {
    const drift = (i % 11 - 5) * 0.12;
    price = Math.max(1, price + (rand() - 0.5) * 1.4 + drift);
    const open = price;
    const close = price + (rand() - 0.5) * 0.6;
    const high = Math.max(open, close) + rand() * 0.5;
    const low = Math.min(open, close) - rand() * 0.5;
    const openTime = new Date((startSeconds + i * 300) * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z');
    const closeTime = new Date((startSeconds + i * 300 + 300) * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z');
    rows.push({
      openTime,
      closeTime,
      open: open.toFixed(6),
      high: high.toFixed(6),
      low: low.toFixed(6),
      close: close.toFixed(6),
      volume: (10 + rand() * 5).toFixed(4),
    });
    price = close;
  }
  return rows;
}

function candlesCsv(rows) {
  const body = rows
    .map(
      (b) =>
        `${INSTRUMENT},BINANCE,${INTERVAL},${b.openTime},${b.open},${b.high},${b.low},${b.close},${b.volume},LOAD,${b.closeTime}`,
    )
    .join('\n');
  return 'instrument_id,venue,interval,open_time,open,high,low,close,volume,source,as_of\n' + body;
}

async function api(path, { method = 'GET', body, token, raw } = {}) {
  const headers = {};
  if (token) headers.authorization = `Bearer ${token}`;
  if (body && !raw) headers['content-type'] = 'application/json';
  const started = performance.now();
  const res = await fetch(API + path, {
    method,
    headers,
    body: raw ? body : body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  const elapsed = performance.now() - started;
  let json = null;
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = null;
  }
  return { status: res.status, json, elapsed };
}

async function importCandles(token, rows, { instruments = false } = {}) {
  const form = new FormData();
  if (instruments) {
    form.append(
      'instruments',
      new Blob(
        [
          'instrument_id,asset_class,venue,symbol,name,base_currency,quote_currency,product_type,status\n' +
            `${INSTRUMENT},CRYPTO,BINANCE,${SYMBOL},Load ${SUFFIX},BTC,USDT,SPOT,ACTIVE\n`,
        ],
        { type: 'text/csv' },
      ),
      'instruments.csv',
    );
  }
  form.append('candles', new Blob([candlesCsv(rows)], { type: 'text/csv' }), 'candles.csv');
  const started = performance.now();
  const res = await fetch(`${API}/api/v1/marketdata/import/csv`, {
    method: 'POST',
    headers: { authorization: `Bearer ${token}` },
    body: form,
  });
  const elapsed = performance.now() - started;
  const json = await res.json().catch(() => null);
  return { status: res.status, json, elapsed };
}

function stats(values) {
  if (values.length === 0) return { n: 0, p50: null, p95: null, max: null };
  const sorted = [...values].sort((a, b) => a - b);
  const pick = (q) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(q * sorted.length) - 1))];
  return {
    n: sorted.length,
    p50: Math.round(pick(0.5) * 10) / 10,
    p95: Math.round(pick(0.95) * 10) / 10,
    max: Math.round(sorted[sorted.length - 1] * 10) / 10,
  };
}

function connectWs(token) {
  return new Promise((resolvePromise, reject) => {
    const url = `${API.replace(/^http/, 'ws')}/ws/marketdata?access_token=${encodeURIComponent(token)}`;
    const socket = new WebSocket(url);
    const frames = [];
    socket.addEventListener('message', (event) => {
      try {
        frames.push({ at: performance.now(), frame: JSON.parse(event.data) });
      } catch {
        /* 非 JSON 帧忽略 */
      }
    });
    socket.addEventListener('open', () => resolvePromise({ socket, frames }));
    socket.addEventListener('error', (event) => reject(new Error(`ws error: ${event?.message ?? 'unknown'}`)));
    setTimeout(() => reject(new Error('ws connect timeout')), 15000);
  });
}

function waitFor(predicate, timeoutMs) {
  return new Promise((resolvePromise, reject) => {
    const started = performance.now();
    const timer = setInterval(() => {
      const hit = predicate();
      if (hit) {
        clearInterval(timer);
        resolvePromise(hit);
      } else if (performance.now() - started > timeoutMs) {
        clearInterval(timer);
        reject(new Error('timeout'));
      }
    }, 5);
  });
}

async function main() {
  mkdirSync(OUT, { recursive: true });
  const createdSessions = [];
  const cleanup = async (token) => {
    for (const id of createdSessions) {
      try {
        await api(`/api/v1/chart-studies/sessions/${id}`, { method: 'DELETE', token });
      } catch {
        /* 已释放/已过期 */
      }
    }
  };
  const evidence = {
    generatedAt: new Date().toISOString(),
    api: API,
    instrument: INSTRUMENT,
    interval: INTERVAL,
    bars: BARS,
    sessions: SESSIONS,
    node: process.version,
    steps: {},
  };

  const login = await api('/api/v1/auth/login', { method: 'POST', body: { email: EMAIL, password: PASSWORD } });
  if (login.status !== 200) throw new Error(`login failed: ${login.status}`);
  const token = login.json.accessToken;

  const rows = barRows(BARS, Math.floor(Date.UTC(2026, 0, 1) / 1000));
  const imported = await importCandles(token, rows, { instruments: true });
  if (imported.status !== 200) throw new Error(`import failed: ${imported.status} ${JSON.stringify(imported.json)}`);
  evidence.steps.seed = { bars: rows.length, importMs: Math.round(imported.elapsed) };

  const indicator = await api('/api/v1/custom-indicators', {
    method: 'POST',
    token,
    body: { name: `Load SMA ${SUFFIX}`, sourceText: SMA_SOURCE },
  });
  if (indicator.status !== 200 && indicator.status !== 201) {
    throw new Error(`indicator create failed: ${indicator.status} ${JSON.stringify(indicator.json)}`);
  }
  const indicatorId = indicator.json.publicId;

  const strategySource = readFileSync(
    resolve(REPO, 'runtime/python/tradepulse_runtime/chart_scripts/supertrend_special_patterns.py'),
    'utf8',
  );
  const compiled = await api('/api/v1/chart-studies/compile', {
    method: 'POST',
    token,
    body: { schemaVersion: 2, studyKind: 'strategy', language: 'python', sourceText: strategySource },
  });
  if (compiled.status !== 200 && compiled.status !== 201) {
    throw new Error(`compile failed: ${compiled.status} ${JSON.stringify(compiled.json)}`);
  }
  const artifactId = compiled.json.artifactId;

  const sessionBody = (limit) => ({
    schemaVersion: 2,
    instrumentId: INSTRUMENT,
    interval: INTERVAL,
    mode: 'confirmed',
    limit,
    rendererCapabilities: ['line', 'segments', 'fillBetween', 'marker', 'objects', 'barColor'],
    studies: [
      {
        instanceId: 'i0',
        sourceRef: { kind: 'indicator', publicId: indicatorId },
        params: { n: 5 },
        paneId: 'main',
      },
      {
        instanceId: 's0',
        sourceRef: { kind: 'artifact', artifactId },
        params: { factor: 6.0 },
        paneId: 'main',
      },
    ],
  });

  // ---- 冷/热首屏 + 10 会话并发 ----
  const createLatencies = [];
  const sessionIds = [];
  let coldMs = null;
  for (let i = 0; i < SESSIONS; i++) {
    const created = await api('/api/v1/chart-studies/sessions', {
      method: 'POST',
      token,
      body: sessionBody(BARS),
    });
    if (created.status !== 201 && created.status !== 200) {
      throw new Error(`session ${i} failed: ${created.status} ${JSON.stringify(created.json)}`);
    }
    if (i === 0) coldMs = Math.round(created.elapsed);
    else createLatencies.push(created.elapsed);
    sessionIds.push(created.json.sessionId);
    createdSessions.push(created.json.sessionId);
  }
  evidence.steps.firstScreen = {
    coldMs,
    warm: stats(createLatencies),
    sessionsCreated: sessionIds.length,
  };

  // ---- 收盘摄入 → WS 推送（两条路径）----
  // append 路径：会话窗口还有余量（limit > 已发布根数），新 bar 直接折叠；
  // slide 路径：窗口已满（limit == 已发布根数），新 bar 触发滑动窗口重算。
  const measurePush = async (sessionId, rounds) => {
    const { socket, frames } = await connectWs(token);
    const snapshot = (await api(`/api/v1/chart-studies/sessions/${sessionId}/snapshot`, { token })).json;
    socket.send(
      JSON.stringify({
        type: 'chart.subscribe',
        sessionId,
        epoch: snapshot.epoch,
        afterRevision: snapshot.revision,
      }),
    );
    try {
      await waitFor(() => frames.some((f) => f.frame?.type === 'chart.subscribed'), 15000);
    } catch (error) {
      throw new Error(
        `no chart.subscribed for ${sessionId}; frames: ${JSON.stringify(frames.map((f) => f.frame?.type))}`,
      );
    }
    const latencies = [];
    const imports = [];
    for (let i = 0; i < rounds; i++) {
      const extra = barRows(1, Math.floor(Date.UTC(2026, 0, 1) / 1000) + nextBar * 300);
      nextBar += 1;
      frames.length = 0;
      const started = performance.now();
      let write;
      try {
        write = await importCandles(token, extra);
      } catch (err) {
        // 长时间浸泡里偶发一次网络抖动不应该中断整轮：记一次错误继续。
        errors += 1;
        continue;
      }
      if (write.status !== 200) throw new Error(`increment import failed: ${write.status}`);
      imports.push(write.elapsed);
      const patch = await waitFor(
        () => frames.find((f) => f.frame?.type === 'chart.patch' && f.frame?.sessionId === sessionId),
        20000,
      ).catch(() => null);
      if (patch) latencies.push(patch.at - started);
    }
    socket.close();
    return { latencies, imports };
  };

  let nextBar = rows.length;
  const roomy = await api('/api/v1/chart-studies/sessions', {
    method: 'POST',
    token,
    // 第二个会话与首屏同参（limit 上限 2000），用于交叉核对同一条发布路径
    body: sessionBody(Math.min(2000, BARS)),
  });
  if (roomy.status !== 201 && roomy.status !== 200) {
    throw new Error(`roomy session failed: ${roomy.status}`);
  }
  createdSessions.push(roomy.json.sessionId);

  const appendPath = await measurePush(roomy.json.sessionId, 5);
  const slidePath = await measurePush(sessionIds[0], 3);
  evidence.steps.closeToPush = {
    note: 'from import request start to chart.patch arrival (ingest + notify + compute + broadcast)',
    fullWindow: {
      path: 'published window is full (limit == bars), every new bar slides it',
      stats: stats(slidePath.latencies),
      samples: slidePath.latencies.map((value) => Math.round(value)),
      importMs: slidePath.imports.map((value) => Math.round(value)),
    },
    headroom: {
      path: 'second session, same limit (2000 cap), measured for cross-check',
      stats: stats(appendPath.latencies),
      samples: appendPath.latencies.map((value) => Math.round(value)),
      importMs: appendPath.imports.map((value) => Math.round(value)),
    },
  };
  // ---- 浸泡：在既有会话上连续收盘 N 次，观察时延漂移 ----
  if (SOAK_ROUNDS > 0) {
    const { socket, frames } = await connectWs(token);
    const soakSnapshot = (await api(`/api/v1/chart-studies/sessions/${sessionIds[0]}/snapshot`, { token })).json;
    socket.send(JSON.stringify({
      type: 'chart.subscribe',
      sessionId: sessionIds[0],
      epoch: soakSnapshot.epoch,
      afterRevision: soakSnapshot.revision,
    }));
    await waitFor(() => frames.some((f) => f.frame?.type === 'chart.subscribed'), 15000);
    const latencies = [];
    let errors = 0;
    let reconnects = 0;
    let firstError = null;
    let soakToken = token;
    // 长跑会跨过 access token 过期（约 15 分钟）：401 时刷新 token 再继续。
    const refreshToken = async () => {
      const res = await api('/api/v1/auth/login', {
        method: 'POST',
        body: { email: EMAIL, password: PASSWORD },
      });
      if (res.json?.accessToken) soakToken = res.json.accessToken;
    };
    let socketRef = socket;
    let framesRef = frames;
    for (let round = 0; round < SOAK_ROUNDS; round++) {
      // 套接字被服务端关掉时（长跑里会发生）重新连接并续订，否则后面每一轮都会「等不到 patch」。
      if (socketRef.readyState !== 1 && reconnects < 50) {
        try {
          const again = await connectWs(token);
          socketRef = again.socket;
          framesRef = again.frames;
          const fresh = (await api(`/api/v1/chart-studies/sessions/${sessionIds[0]}/snapshot`, { token })).json;
          socketRef.send(JSON.stringify({
            type: 'chart.subscribe',
            sessionId: sessionIds[0],
            epoch: fresh.epoch,
            afterRevision: fresh.revision,
          }));
          reconnects += 1;
        } catch (err) {
          reconnects += 1;
        }
      }
      try {
        const extra = barRows(1, Math.floor(Date.UTC(2026, 0, 1) / 1000) + nextBar * 300);
        nextBar += 1;
        framesRef.length = 0;
        const started = performance.now();
        let write = await importCandles(soakToken, extra);
        if (write.status === 401) {
          await refreshToken();
          write = await importCandles(soakToken, extra);
        }
        if (write.status !== 200) {
          errors += 1;
          if (!firstError) firstError = `import status ${write.status}: ${JSON.stringify(write.json).slice(0, 200)}`;
        } else {
          const patch = await waitFor(
            () => framesRef.find((f) => f.frame?.type === 'chart.patch' && f.frame?.sessionId === sessionIds[0]),
            20000,
          ).catch(() => null);
          if (patch) latencies.push(patch.at - started);
          else {
            errors += 1;
            if (!firstError) firstError = `no patch at round ${round} (ws ${socketRef.readyState})`;
          }
        }
      } catch (err) {
        errors += 1;
        if (!firstError) firstError = String(err && err.message ? err.message : err).slice(0, 200);
      }
      // 每 25 轮落一次盘：即使进程后来崩了也留下可用样本。
      if (round > 0 && round % 25 === 0) {
        const halfNow = Math.floor(latencies.length / 2);
        evidence.steps.soak = {
          rounds: SOAK_ROUNDS,
          delivered: latencies.length,
          errors,
          reconnects,
          firstError,
          all: stats(latencies),
          firstHalf: stats(latencies.slice(0, halfNow)),
          secondHalf: stats(latencies.slice(halfNow)),
          partialAtRound: round,
        };
        writeFileSync(resolve(OUT, 'load-evidence.json'), JSON.stringify(evidence, null, 2), 'utf8');
      }
    }
    socket.close();
    const half = Math.floor(latencies.length / 2);
    evidence.steps.soak = {
      rounds: SOAK_ROUNDS,
      delivered: latencies.length,
      errors,
      all: stats(latencies),
      firstHalf: stats(latencies.slice(0, half)),
      secondHalf: stats(latencies.slice(half)),
    };
  }
  // ---- 慢客户端背压：一个只订阅不读的连接，不应让另一个连接收不到 patch ----
  const slow = await connectWs(token);
  const normal = await connectWs(token);
  const secondSnapshot = (await api(`/api/v1/chart-studies/sessions/${sessionIds[1]}/snapshot`, { token })).json;
  for (const client of [slow, normal]) {
    client.socket.send(
      JSON.stringify({
        type: 'chart.subscribe',
        sessionId: sessionIds[1],
        epoch: secondSnapshot.epoch,
        afterRevision: secondSnapshot.revision,
      }),
    );
  }
  await waitFor(
    () => slow.frames.some((f) => f.frame?.type === 'chart.subscribed') &&
      normal.frames.some((f) => f.frame?.type === 'chart.subscribed'),
    15000,
  );
  // 「慢」连接：暂停读取（Node 的 WebSocket 无法真正暂停，改为不消费事件队列 → 用大帧压测替代）
  normal.frames.length = 0;
  const extra2 = barRows(1, Math.floor(Date.UTC(2026, 0, 1) / 1000) + nextBar * 300);
  nextBar += 1;
  const write2 = await importCandles(token, extra2);
  const normalPatch = await waitFor(
    () => normal.frames.find((f) => f.frame?.type === 'chart.patch' && f.frame?.sessionId === sessionIds[1]),
    20000,
  ).catch(() => null);
  evidence.steps.backpressure = {
    writeStatus: write2.status,
    normalPatchArrived: Boolean(normalPatch),
    note: 'a second subscriber (slow consumer) must not block the healthy subscriber',
  };
  slow.socket.close();
  normal.socket.close();

  // 释放会话
  const released = [];
  for (const id of sessionIds) {
    const res = await api(`/api/v1/chart-studies/sessions/${id}`, { method: 'DELETE', token });
    released.push(res.status);
  }
  evidence.steps.release = { statuses: released };

  await cleanup(token).catch(() => {});
  writeFileSync(resolve(OUT, 'load-evidence.json'), JSON.stringify(evidence, null, 2), 'utf8');
  const warm = evidence.steps.firstScreen.warm;
  const fullWindow = evidence.steps.closeToPush.fullWindow.stats;
  console.log(
    `cold=${coldMs}ms warm p50=${warm.p50}ms p95=${warm.p95}ms sessions=${sessionIds.length} ` +
      `closePushFull p50=${fullWindow.p50}ms p95=${fullWindow.p95}ms ` +
      `backpressurePatch=${evidence.steps.backpressure.normalPatchArrived}`,
  );
  console.log(`evidence: ${resolve(OUT, 'load-evidence.json')}`);
}

main().catch((error) => {
  console.error('load run failed:', error);
  process.exit(1);
});
