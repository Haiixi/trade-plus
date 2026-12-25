import { readFileSync } from 'node:fs';
const API = 'http://127.0.0.1:8080';
const ROOT = 'C:/Users/13673/Documents/WorkSpace/dilco/haiixi/trade-pulse';
const DS = `${ROOT}/pir/2026-11-27-001-indicator-strategy-chart/evidence/r1/dataset-1500-5m.json`;
const REF = `${ROOT}/runtime/python/tradepulse_runtime/chart_scripts/supertrend_special_patterns.py`;
const RUN_SUFFIX = String(Date.now() % 1000000);
const INSTRUMENT = 'BINANCE:SPOT:TPSM' + RUN_SUFFIX; // fresh instrument per run
const SYMBOL = 'TPSM' + RUN_SUFFIX;
const json = async (res) => { const t = await res.text(); try { return JSON.parse(t); } catch { return t; } };
const post = (path, body, token, extra = {}) => fetch(API + path, { method: 'POST',
  headers: { 'content-type': 'application/json', ...(token ? { authorization: `Bearer ${token}` } : {}), ...extra },
  body: JSON.stringify(body) });

const email = `smoke-${Date.now()}@test.local`;
console.log('register', (await post('/api/v1/auth/register', { email, password: 'secret123' })).status);
const login = await (await post('/api/v1/auth/login', { email, password: 'secret123' })).json();
const token = login.accessToken;
const H = { authorization: `Bearer ${token}` };

const data = JSON.parse(readFileSync(DS, 'utf8'));
const bars = data.bars;
const row = (b) => `${INSTRUMENT},BINANCE,5m,${b.openTime},${b.open},${b.high},${b.low},${b.close},${b.volume},SMOKE,${b.closeTime}`;
async function importCsv(instruments, rows) {
  const fd = new FormData();
  if (instruments) fd.append('instruments', new Blob([instruments], { type: 'text/csv' }), 'instruments.csv');
  fd.append('candles', new Blob(['instrument_id,venue,interval,open_time,open,high,low,close,volume,source,as_of\n' + rows.map(row).join('\n')], { type: 'text/csv' }), 'candles.csv');
  const r = await fetch(`${API}/api/v1/marketdata/import/csv`, { method: 'POST', headers: H, body: fd });
  return { status: r.status, body: await json(r) };
}
const instCsv = `instrument_id,asset_class,venue,symbol,name,base_currency,quote_currency,product_type,status
${INSTRUMENT},CRYPTO,BINANCE,${SYMBOL},TP Smoke,BTC,USDT,SPOT,ACTIVE
`;
let t0 = Date.now();
console.log('import 420 history bars', JSON.stringify(await importCsv(instCsv, bars.slice(0, 420))), `${Date.now() - t0}ms`);

const smaSrc = [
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
let r = await post('/api/v1/custom-indicators', { name: 'smoke-sma', sourceText: smaSrc }, token);
const ind = await json(r); console.log('custom-indicator', r.status, ind.status, ind.publicId);

r = await post('/api/v1/chart-studies/compile', { schemaVersion: 2, studyKind: 'strategy', language: 'python', sourceText: readFileSync(REF, 'utf8') }, token);
const art = await json(r); console.log('compile', r.status, art.artifactId, (art.requiredCapabilities || []).join(','));

const body = { schemaVersion: 2, instrumentId: INSTRUMENT, interval: '5m', mode: 'confirmed', limit: 300,
  rendererCapabilities: ['line', 'histogram', 'segments', 'fillBetween', 'marker'],
  studies: [
    { instanceId: 'trend', sourceRef: { kind: 'artifact', artifactId: art.artifactId }, params: {}, paneId: 'main' },
    { instanceId: 'ma', sourceRef: { kind: 'indicator', publicId: ind.publicId }, params: { n: 5 }, paneId: 'main' } ] };
t0 = Date.now();
r = await post('/api/v1/chart-studies/sessions', body, token, { 'Idempotency-Key': crypto.randomUUID() });
const snap = await json(r); console.log('session', r.status, `${Date.now() - t0}ms`, 'revision', snap.revision, 'candles', snap.candles?.length, 'historyStart', snap.historyStart, 'asOf', snap.asOf);
for (const s of snap.studies || []) console.log('  study', s.instanceId, s.status, 'series', s.series.map(x => `${x.id}:${x.points.length}`).join(' '), 'fills', s.fills.map(f => `${f.a}<->${f.b}`).join(' '), 'events', s.events.length, JSON.stringify(Object.fromEntries(Object.entries(s.events.reduce((a, e) => (a[e.kind] = (a[e.kind] || 0) + 1, a), {})))));

const frames = [];
const ws = new WebSocket(`ws://127.0.0.1:8080/ws/marketdata?access_token=${encodeURIComponent(token)}`);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
ws.onmessage = (e) => frames.push(JSON.parse(e.data));
ws.send(JSON.stringify({ action: 'subscribe', instrumentId: INSTRUMENT, interval: '5m' }));
ws.send(JSON.stringify({ type: 'chart.subscribe', sessionId: snap.sessionId, epoch: snap.epoch, afterRevision: snap.revision }));
await new Promise((r) => setTimeout(r, 500));
console.log('after subscribe:', frames.map((f) => f.type).join(' '));
frames.length = 0;

// find the first bar after index 420 that carries an event in the reference run
const csv = readFileSync(`${ROOT}/pir/2026-11-27-001-indicator-strategy-chart/evidence/r1/reference_run.csv`, 'utf8').split(/\r?\n/).slice(1);
const eventsByOpen = new Map(csv.map((l) => { const c = l.split(','); return [c[0].trim(), (c[c.length - 1] || '').trim()]; }));
const idx = bars.findIndex((b, i) => i > 421 && eventsByOpen.get(b.openTime));
console.log('next event bar index', idx, bars[idx].openTime, 'expected events', JSON.stringify(eventsByOpen.get(bars[idx].openTime)));
console.log('import bars 420..' + idx, JSON.stringify(await importCsv(null, bars.slice(420, idx + 1))));
const deadline = Date.now() + 20000;
while (Date.now() < deadline && !frames.some((f) => f.type === 'chart.patch' && f.ops?.some((o) => o.op === 'event.upsert'))) await new Promise((r) => setTimeout(r, 200));
console.log('frames after increment:', frames.map((f) => f.type + (f.revision ? `(${f.baseRevision}->${f.revision})` : '')).join(' '));
const patch = frames.find((f) => f.type === 'chart.patch' && f.ops?.some((o) => o.op === 'event.upsert'));
if (patch) console.log('patch with events: asOf', patch.asOf, 'ops', patch.ops.map((o) => o.op).reduce((a, o) => (a[o] = (a[o] || 0) + 1, a), {}),
  'events', JSON.stringify(patch.ops.filter((o) => o.op === 'event.upsert').map((o) => `${o.row.kind}@${o.row.anchorTime}#${o.row.order} obs=${o.row.observedAt}`)));

r = await fetch(`${API}/api/v1/chart-studies/sessions/${snap.sessionId}/snapshot`, { headers: H });
const snap2 = await json(r); console.log('snapshot after', r.status, 'revision', snap2.revision, 'candles', snap2.candles?.length, 'events', snap2.studies[0].events.length);
console.log('delete session', (await fetch(`${API}/api/v1/chart-studies/sessions/${snap.sessionId}`, { method: 'DELETE', headers: H })).status);
await new Promise((r) => setTimeout(r, 300)); console.log('frames after delete:', frames.slice(-2).map((f) => f.type + (f.reason ? `(${f.reason}/${f.action})` : '')).join(' '));
ws.close();
