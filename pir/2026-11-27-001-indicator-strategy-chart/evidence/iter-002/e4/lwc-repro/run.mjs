// 无界面 Chrome 驱动：加载 index.html，先测基线，再对内容不变的数据重复 setData，
// 每轮后输出折线颜色的逐列像素段（见 README 说明）。
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9251;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profileDir = mkdtempSync(join(tmpdir(), 'tp-lwc-repro-'));
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profileDir}`, '--window-size=1280,600', '--no-first-run', '--hide-scrollbars', '--mute-audio', 'about:blank'], { stdio: 'ignore' });
for (let i = 0; i < 100; i++) { try { const r = await fetch(`http://127.0.0.1:${PORT}/json/version`); if (r.ok) break; } catch {} await sleep(200); }
const tab = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json();
class CDP {
  constructor(url) { this.ws = new WebSocket(url); this.id = 0; this.pending = new Map(); this.ready = new Promise((res, rej) => { this.ws.onopen = () => res(); this.ws.onerror = rej; }); this.ws.onmessage = (ev) => { const m = JSON.parse(ev.data.toString()); if (m.id && this.pending.has(m.id)) { const { res, rej } = this.pending.get(m.id); this.pending.delete(m.id); m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result); } }; }
  send(method, params = {}) { const id = ++this.id; this.ws.send(JSON.stringify({ id, method, params })); return new Promise((res, rej) => this.pending.set(id, { res, rej })); }
  async eval(expression) { const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error('page exception: ' + JSON.stringify(r.exceptionDetails).slice(0, 400)); return r.result.value; }
}
const conn = new CDP(tab.webSocketDebuggerUrl);
await conn.ready;
await conn.send('Page.enable');
await conn.send('Page.startScreencast', { format: 'jpeg', quality: 20, maxWidth: 320, maxHeight: 200, everyFrame: true });
conn.ws.addEventListener('message', (ev) => { try { const m = JSON.parse(ev.data.toString()); if (m.method === 'Page.screencastFrame') conn.send('Page.screencastFrameAck', { sessionId: m.params.sessionId }).catch(() => {}); } catch {} });
// file:// 下 Chrome 阻止 module 脚本，必须经 HTTP 提供；由外部启动一个静态服务
await conn.send('Runtime.enable');
const pageErrors = [];
conn.ws.addEventListener('message', (ev) => {
  try {
    const m = JSON.parse(ev.data.toString());
    if (m.method === 'Runtime.exceptionThrown') pageErrors.push(JSON.stringify(m.params.exceptionDetails).slice(0, 300));
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') pageErrors.push('console.error: ' + (m.params.args ?? []).map((a) => a.value ?? a.description ?? '').join(' ').slice(0, 300));
  } catch {}
});
await conn.send('Page.navigate', { url: process.env.REPRO_URL ?? 'http://127.0.0.1:8931/index.html' });
await Promise.race([
  conn.eval('new Promise((res) => { const t = setInterval(() => { if (document.title === "ready") { clearInterval(t); res(); } }, 100); })'),
  sleep(15000).then(() => console.log('WARN: page not ready in 15s; title=', )),
]);
await sleep(1500);
if (pageErrors.length) console.log('page errors:', pageErrors.slice(0, 5).join(' | '));
let m = await conn.eval('window.__measure()');
console.log('baseline bear:', JSON.stringify(m.bear));
console.log('baseline bull:', JSON.stringify(m.bull));
m = await conn.eval('window.__measure()');
console.log('baseline again bear:', JSON.stringify(m.bear));
for (let round = 1; round <= 5; round++) {
  await conn.eval(`window.__repeatSetData(1)`);
  await sleep(900);
  m = await conn.eval('window.__measure()');
  console.log(`after repeatSetData round ${round}: bear=${JSON.stringify(m.bear)} bull=${JSON.stringify(m.bull)}`);
}
chrome.kill();
try { rmSync(profileDir, { recursive: true, force: true }); } catch {}
process.exit(0);
