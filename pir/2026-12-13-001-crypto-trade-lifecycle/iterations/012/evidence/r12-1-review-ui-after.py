#!/usr/bin/env python3
"""R12-1 页面回放：用新探测捕获的真实响应回放真实 apps/web 组件。

输入：`r12-1-legacy-freeze-chain-<stamp>.json`（由 `r12-1-legacy-freeze-chain.py` 生成，
`uiCapture.paused` / `uiCapture.resumed` 保存 S4 场景冻结/解冻后暂停期与恢复后的真实 API 响应：
列表 GET /api/v1/trade-tasks、详情、诊断、各页签（信号/计划/订单/成交/持仓/影子订单/运行日志）、
options、accounts、strategies；`uiCapture.resumeResponse` 保存真实 POST resume-by-reason 响应）。
路径由命令行参数传入，不自动挑选、不编造数据。

回放内容（全部使用真实组件 TradesPage / TradeDetail / TradeStatusBadge / ShadowOrdersPanel，
esbuild 离线打包 + headless Chrome；window.fetch 仅把捕获的真实响应按原路径返回）：
  1. 暂停期 `TradesPage` 列表：状态徽标「已暂停」+「暂停原因账户冻结」可见；切换按钮「恢复」可用；
     summary 已暂停数 > 0 显示「恢复因冻结暂停的交易」入口；点击入口打开批量恢复弹窗，选择账户并提交，
     断言 POST /api/v1/trade-tasks/resume-by-reason 请求体为 {accountPublicId, reason:"ACCOUNT_FROZEN"}，
     弹窗显示真实响应的「恢复 1 个，失败 0 个」，关闭后列表重新拉取并显示「运行中」/切换按钮「关闭」/
     恢复入口消失（状态更新）。
  2. 暂停期 `TradeDetail`：状态徽标「已暂停」+「暂停原因账户冻结」可见；切换按钮文案「恢复」且未禁用，
     点击触发 onToggleTask 回调（真正请求由页面层发出，见说明）；「运行日志」页签含导入/暂停事件行；
     「计划」页签含暂停期 DRAFT 计划与「未自动执行」说明；「订单」页签为空。
  3. 暂停期 `ShadowOrdersPanel`（PAPER 账户的 TradeDetail 隐藏影子订单页签，故用真实组件直接回放
     捕获的影子行）：原因列展示暂停原因标签与 reasonDetail 文本。
  4. 恢复后 `TradesPage` / `TradeDetail` / 日志 / 计划 / 订单页签：显示「运行中」、无暂停原因、
     切换按钮「关闭」、恢复入口消失；日志含「恢复」与「恢复交易运行」；计划含「已执行」；订单含「已成交」。
不伪造任何响应：捕获缺失或结构不符时直接 FAIL。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract_capture(data: dict, key: str) -> dict:
    cap = (data.get("uiCapture") or {}).get(key)
    if not isinstance(cap, dict):
        raise SystemExit(f"[FATAL] JSON 缺少 uiCapture.{key}（需要先运行 r12-1-legacy-freeze-chain.sh run）")
    for required in ("listResponse", "detail", "options", "accounts", "strategies"):
        if required not in cap:
            raise SystemExit(f"[FATAL] uiCapture.{key} 缺少 {required}")
    return cap


JS_TEMPLATE = r"""
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { TradesPage } from './src/features/trades/pages/TradesPage';
import { TradeDetail } from './src/features/trades/components/TradeDetail';
import { ShadowOrdersPanel } from './src/features/position/components/ShadowOrdersPanel';
import { AuthProvider } from './src/features/auth/AuthContext';
import { LanguageProvider } from './src/shared/i18n';

const DATA = __DATA__;
const MODE = __MODE__; // 'pausedFlow' | 'resumedView'

const state = {
  phase: MODE === 'resumedView' ? 'resumed' : 'paused',
  resumeRequests: [],
  resumeResponse: DATA.resumeResponse || null,
  enableRequests: [],
  fetchLog: [],
  clicked: {},
};

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body === undefined ? null : body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function currentCapture() {
  return state.phase === 'resumed' ? DATA.resumed : DATA.paused;
}

window.fetch = async (url, init) => {
  const text = String(url);
  const method = (init && init.method ? init.method : 'GET').toUpperCase();
  let path = text;
  try {
    const u = new URL(text, 'http://127.0.0.1:18080');
    path = u.pathname;
  } catch (e) {
    // keep raw
  }
  let parsedBody = null;
  if (init && init.body) {
    try { parsedBody = JSON.parse(String(init.body)); } catch (e) { parsedBody = String(init.body); }
  }
  state.fetchLog.push({ method, path, hasBody: !!parsedBody });
  const cap = currentCapture();

  if (method === 'POST' && path === '/api/v1/trade-tasks/resume-by-reason') {
    state.resumeRequests.push(parsedBody);
    state.phase = 'resumed';
    const resp = state.resumeResponse || { httpStatus: 200, body: { resumed: 0, failed: [] } };
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  if (method === 'POST' && /\/api\/v1\/trade-tasks\/[^/]+\/enable$/.test(path)) {
    const id = path.split('/')[4];
    state.enableRequests.push({ id, body: parsedBody });
    const detail = (cap.detail && cap.detail.body) || {};
    return jsonResponse({ ok: true, task: detail, noticeZh: null }, 200);
  }
  if (path === '/api/v1/trade-tasks/options') return jsonResponse((cap.options || {}).body);
  if (path === '/api/v1/paper/accounts') return jsonResponse((cap.accounts || {}).body);
  if (path === '/api/v1/strategies') return jsonResponse((cap.strategies || {}).body);
  if (path === '/api/v1/trade-tasks' || path === '/api/v1/trade-tasks/') {
    const resp = cap.listResponse || {};
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  let m = path.match(/^\/api\/v1\/trade-tasks\/([^/]+)$/);
  if (m) {
    const resp = cap.detail || {};
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  m = path.match(/^\/api\/v1\/trade-tasks\/([^/]+)\/diagnosis$/);
  if (m) {
    const resp = cap.diagnosis || {};
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  m = path.match(/^\/api\/v1\/trade-tasks\/([^/]+)\/(signals|plans|orders|fills|positions|shadow-orders|logs)$/);
  if (m) {
    const tab = m[2];
    const page = cap[tab] && cap[tab].body ? cap[tab].body : { items: [], page: 0, size: 20, total: 0 };
    return jsonResponse(page, 200);
  }
  return jsonResponse({ items: [], page: 0, size: 20, total: 0 }, 404);
};

window.__confirmCalls = 0;
window.confirm = () => { window.__confirmCalls += 1; return true; };

function toPanelData(captured) {
  const items = ((captured || {}).items || []).map(row => ({
    publicId: row.publicId,
    signalId: null,
    planId: null,
    instrumentId: row.instrumentId,
    barInterval: row.interval,
    period: 'INTRADAY',
    side: row.side,
    entryPrice: row.entryPrice,
    stopPrice: row.stopPrice,
    targetPrice: row.targetPrice,
    quantity: row.quantity,
    notional: row.notional,
    reason: row.reason,
    reasonDetail: row.reasonDetail,
    status: row.status,
    openedAt: row.openedAt,
    closePrice: null,
    closedAt: row.closedAt,
    closeReason: row.closeReason,
    pnl: row.pnl,
    returnPct: row.returnPct,
  }));
  return {
    items,
    page: 0,
    size: 20,
    total: items.length,
    summary: { open: items.length, closed: 0, wins: 0, losses: 0, winRate: null, totalPnl: null, avgReturnPct: null },
  };
}

const root = createRoot(document.getElementById('root'));
const pausedCap = DATA.paused;
const resumedCap = DATA.resumed;
const taskId = (pausedCap.detail && pausedCap.detail.body && pausedCap.detail.body.publicId) || '';
const accountId = (pausedCap.detail && pausedCap.detail.body && pausedCap.detail.body.accountPublicId) || '';

root.render(
  <LanguageProvider>
    <AuthProvider>
      <MemoryRouter initialEntries={['/trades']}>
        <div id="trades-page-wrap" data-testid="harness-trades-page">
          <TradesPage />
        </div>
        <div id="detail-paused-wrap">
          {taskId ? (
            <TradeDetail publicId={taskId} refreshToken={0} onBack={() => {}}
              onToggleTask={() => { state.clicked['detail-paused'] = 'yes'; }}
              toggleBusyId={null} />
          ) : null}
        </div>
        <div id="detail-resumed-wrap">
          {taskId ? (
            <TradeDetail publicId={taskId} refreshToken={0} onBack={() => {}}
              onToggleTask={() => { state.clicked['detail-resumed'] = 'yes'; }}
              toggleBusyId={null} />
          ) : null}
        </div>
        <div id="panel-paused">
          <ShadowOrdersPanel data={toPanelData((pausedCap['shadow-orders'] || {}).body)}
            loading={false} error={null} filter="ALL"
            onFilterChange={() => {}} onPageChange={() => {}} onRefresh={() => {}} />
        </div>
        <div id="panel-resumed">
          <ShadowOrdersPanel data={toPanelData((resumedCap['shadow-orders'] || {}).body)}
            loading={false} error={null} filter="ALL"
            onFilterChange={() => {}} onPageChange={() => {}} onRefresh={() => {}} />
        </div>
      </MemoryRouter>
    </AuthProvider>
  </LanguageProvider>
);

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

function tableRows(section) {
  return Array.from(section.querySelectorAll('tbody tr')).map(tr =>
    Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim()));
}

function tabPanelRows(section) {
  const panel = section.querySelector('.trade-tab-panel');
  return panel ? tableRows(panel) : [];
}

function tabButton(section, label) {
  return Array.from(section.querySelectorAll('[role="tab"]')).find(b => b.innerText.trim() === label) || null;
}

function clickTabByLabel(section, label) {
  const btn = tabButton(section, label);
  if (btn) btn.click();
  return !!btn;
}

function setNativeSelectValue(el, value) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set;
  setter.call(el, value);
  el.dispatchEvent(new Event('change', { bubbles: true }));
}

async function waitFor(fn, timeoutMs = 5000, interval = 80) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try { const v = fn(); if (v) return v; } catch (e) {}
    await sleep(interval);
  }
  return null;
}

async function run() {
  const out = { mode: MODE, taskId, accountId, fetchLog: null, trades: {}, pausedDetail: {}, resumedDetail: {}, panels: {}, pausedFlow: {} };

  // ---- TradesPage initial (paused or resumed) ----
  await sleep(1400);
  const tradesWrap = document.getElementById('trades-page-wrap');
  const pageSection = tradesWrap.querySelector('[data-testid="trades-page"]');
  out.trades.pageFound = !!pageSection;
  if (pageSection) {
    const rows = tableRows(pageSection);
    const row = rows.find(r => r.some(c => c.includes(taskId.slice(0, 8)))) || rows[0] || [];
    const badge = pageSection.querySelector('[data-testid="trade-status-badge"]');
    const pauseReason = pageSection.querySelector('.trade-pause-reason');
    const switchBtn = pageSection.querySelector('[data-testid^="trade-switch-"]');
    const resumeBtn = pageSection.querySelector('[data-testid="trades-resume-btn"]');
    const summary = pageSection.querySelector('[data-testid="trades-summary"]');
    out.trades = {
      pageFound: true,
      rowCount: rows.length,
      rows,
      rowText: row.join(' | '),
      badgeText: badge ? badge.innerText.trim() : null,
      pauseReasonText: pauseReason ? pauseReason.innerText.trim() : null,
      pauseReasonVisible: !!pauseReason && !!pauseReason.offsetParent,
      switchText: switchBtn ? switchBtn.innerText.trim() : null,
      switchDisabled: switchBtn ? !!switchBtn.disabled : null,
      resumeBtnFound: !!resumeBtn,
      resumeBtnText: resumeBtn ? resumeBtn.innerText.trim() : null,
      summaryText: summary ? summary.innerText : null,
    };
  }

  // ---- TradeDetail paused: initial + tabs ----
  const dp = document.getElementById('detail-paused-wrap');
  await sleep(900);
  const dpSection = dp.querySelector('[data-testid="trade-detail"]');
  if (dpSection) {
    const badge = dpSection.querySelector('[data-testid="trade-status-badge"]');
    const pauseReason = dpSection.querySelector('.trade-pause-reason');
    const switchBtn = dpSection.querySelector('[data-testid="trade-detail-switch"]');
    out.pausedDetail.badgeText = badge ? badge.innerText.trim() : null;
    out.pausedDetail.pauseReasonText = pauseReason ? pauseReason.innerText.trim() : null;
    out.pausedDetail.pauseReasonVisible = !!pauseReason && !!pauseReason.offsetParent;
    out.pausedDetail.switchText = switchBtn ? switchBtn.innerText.trim() : null;
    out.pausedDetail.switchDisabled = switchBtn ? !!switchBtn.disabled : null;
    out.pausedDetail.fullText = dpSection.innerText;
    if (switchBtn && !switchBtn.disabled) {
      switchBtn.click();
      out.pausedDetail.clickAttempted = true;
      await sleep(120);
      out.pausedDetail.clicked = state.clicked['detail-paused'] || null;
    } else {
      out.pausedDetail.clickAttempted = false;
    }
    out.pausedDetail.logTabFound = clickTabByLabel(dpSection, '运行日志');
    await sleep(700);
    out.pausedDetail.logsPanelText = (dpSection.querySelector('.trade-tab-panel') || {}).innerText || '';
    out.pausedDetail.logRows = tabPanelRows(dpSection);
    clickTabByLabel(dpSection, '计划');
    await sleep(600);
    out.pausedDetail.plansRows = tabPanelRows(dpSection);
    clickTabByLabel(dpSection, '订单');
    await sleep(600);
    out.pausedDetail.ordersRows = tabPanelRows(dpSection);
    out.pausedDetail.ordersPanelText = (dpSection.querySelector('.trade-tab-panel') || {}).innerText || '';
    out.pausedDetail.tabs = Array.from(dpSection.querySelectorAll('[role="tab"]')).map(b => b.innerText.trim());
  }

  // ---- TradeDetail resumed (sync state after resume request if needed) ----
  // In pausedFlow, state.phase may become resumed after clicking resume; in resumedView it is started resumed.
  if (MODE === 'pausedFlow' && state.phase !== 'resumed') {
    // resumeClick handled below first
  }

  // ---- ShadowOrdersPanel paused ----
  await sleep(200);
  const panelPaused = document.getElementById('panel-paused');
  const pRows = tableRows(panelPaused);
  out.panels.paused = {
    headers: Array.from(panelPaused.querySelectorAll('thead th')).map(th => th.innerText.trim()),
    rows: pRows,
    reasonCells: pRows.map(r => r[8] ?? null),
    text: panelPaused.innerText,
    capturedCount: (((pausedCap['shadow-orders'] || {}).body || {}).items || []).length,
  };

  // ---- TradesPage resume entry flow (only pausedFlow) ----
  if (MODE === 'pausedFlow' && pageSection) {
    const resumeBtn = pageSection.querySelector('[data-testid="trades-resume-btn"]');
    out.pausedFlow.resumeBtnFound = !!resumeBtn;
    if (resumeBtn) {
      resumeBtn.click();
      await sleep(350);
      const modal = document.querySelector('[role="dialog"]');
      out.pausedFlow.modalFound = !!modal;
      out.pausedFlow.modalTitle = modal ? (modal.querySelector('h2') || {}).innerText || null : null;
      const select = document.getElementById('trade-resume-account');
      if (select && accountId) {
        setNativeSelectValue(select, accountId);
        await sleep(250);
      }
      out.pausedFlow.selectedAccount = select ? select.value : null;
      const submitBtn = modal
        ? Array.from(modal.querySelectorAll('button')).find(b => b.innerText.trim() === '立即恢复')
        : null;
      out.pausedFlow.submitDisabled = submitBtn ? !!submitBtn.disabled : null;
      if (submitBtn && !submitBtn.disabled) {
        submitBtn.click();
        await waitFor(() => document.querySelector('[data-testid="resume-result"]'), 4000);
        await sleep(500);
      }
      const resultBox = document.querySelector('[data-testid="resume-result"]');
      // 结果文本位于 resume-result 内的 role=status 行；按钮「确认」也在同一容器内，不能把容器整体 innerText 当作结果文本
      const resultStatus = resultBox ? resultBox.querySelector('[role="status"]') : null;
      out.pausedFlow.resultText = resultBox
        ? (resultStatus ? resultStatus.innerText.trim() : resultBox.innerText.trim())
        : null;
      out.pausedFlow.resumeRequests = state.resumeRequests;
      // close modal via confirm button inside resume-result
      if (resultBox) {
        const confirmBtn = Array.from(resultBox.querySelectorAll('button')).find(b => b.innerText.trim() === '确认');
        if (confirmBtn) confirmBtn.click();
      }
      await waitFor(() => {
        const sec = tradesWrap.querySelector('[data-testid="trades-page"]');
        const b = sec ? sec.querySelector('[data-testid="trade-status-badge"]') : null;
        return b && b.innerText.trim() === '运行中';
      }, 4000);
      await sleep(300);
      const pageSection2 = tradesWrap.querySelector('[data-testid="trades-page"]');
      const rows2 = pageSection2 ? tableRows(pageSection2) : [];
      const row2 = rows2.find(r => r.some(c => c.includes(taskId.slice(0, 8)))) || rows2[0] || [];
      const badge2 = pageSection2 ? pageSection2.querySelector('[data-testid="trade-status-badge"]') : null;
      const pause2 = pageSection2 ? pageSection2.querySelector('.trade-pause-reason') : null;
      const switch2 = pageSection2 ? pageSection2.querySelector('[data-testid^="trade-switch-"]') : null;
      const resume2 = pageSection2 ? pageSection2.querySelector('[data-testid="trades-resume-btn"]') : null;
      out.pausedFlow.afterResume = {
        phase: state.phase,
        rowText: row2.join(' | '),
        badgeText: badge2 ? badge2.innerText.trim() : null,
        pauseReasonText: pause2 ? pause2.innerText.trim() : null,
        switchText: switch2 ? switch2.innerText.trim() : null,
        resumeBtnFound: !!resume2,
        summaryText: pageSection2 && pageSection2.querySelector('[data-testid="trades-summary"]')
          ? pageSection2.querySelector('[data-testid="trades-summary"]').innerText : null,
      };
    }
    out.finalFetchLogCount = state.fetchLog.length;
  }

  // ---- In resumedView or after pausedFlow resume, sync resumed detail capture ----
  // TradeDetail resumed container was mounted while state was paused in pausedFlow; re-render by
  // updating its key is not possible without React; instead for pausedFlow we read the resumed list
  // page above, and for resumedView the separate detail container is already resumed.
  if (MODE === 'resumedView') {
    const dr = document.getElementById('detail-resumed-wrap');
    await sleep(1200);
    const drSection = dr.querySelector('[data-testid="trade-detail"]');
    if (drSection) {
      const badge = drSection.querySelector('[data-testid="trade-status-badge"]');
      const pauseReason = drSection.querySelector('.trade-pause-reason');
      const switchBtn = drSection.querySelector('[data-testid="trade-detail-switch"]');
      out.resumedDetail.badgeText = badge ? badge.innerText.trim() : null;
      out.resumedDetail.pauseReasonText = pauseReason ? pauseReason.innerText.trim() : null;
      out.resumedDetail.switchText = switchBtn ? switchBtn.innerText.trim() : null;
      out.resumedDetail.switchDisabled = switchBtn ? !!switchBtn.disabled : null;
      out.resumedDetail.fullText = drSection.innerText;
      if (switchBtn && !switchBtn.disabled) {
        switchBtn.click();
        await sleep(120);
        out.resumedDetail.clicked = state.clicked['detail-resumed'] || null;
      }
      out.resumedDetail.logTabFound = clickTabByLabel(drSection, '运行日志');
      await sleep(700);
      out.resumedDetail.logsPanelText = (drSection.querySelector('.trade-tab-panel') || {}).innerText || '';
      out.resumedDetail.logRows = tabPanelRows(drSection);
      clickTabByLabel(drSection, '计划');
      await sleep(600);
      out.resumedDetail.plansRows = tabPanelRows(drSection);
      clickTabByLabel(drSection, '订单');
      await sleep(600);
      out.resumedDetail.ordersRows = tabPanelRows(drSection);
      clickTabByLabel(drSection, '影子订单');
      await sleep(300);
      out.resumedDetail.tabs = Array.from(drSection.querySelectorAll('[role="tab"]')).map(b => b.innerText.trim());
    }
  }

  // ---- ShadowOrdersPanel resumed ----
  const panelResumed = document.getElementById('panel-resumed');
  const rRows = tableRows(panelResumed);
  out.panels.resumed = {
    headers: Array.from(panelResumed.querySelectorAll('thead th')).map(th => th.innerText.trim()),
    rows: rRows,
    reasonCells: rRows.map(r => r[8] ?? null),
    text: panelResumed.innerText,
    capturedCount: (((resumedCap['shadow-orders'] || {}).body || {}).items || []).length,
  };
  out.confirmStub = { installed: true, totalCalls: window.__confirmCalls };
  out.resumeRequests = state.resumeRequests;
  out.enableRequests = state.enableRequests;
  document.getElementById('result').textContent = JSON.stringify(out);
}

run().catch(err => {
  document.getElementById('result').textContent = JSON.stringify({ fatal: String(err && err.stack || err) });
});
"""


class ResultParser(HTMLParser):
    capture = False
    chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.capture = dict(attrs).get("id") == "result"

    def handle_data(self, data):
        if self.capture:
            self.chunks.append(data)


def run_browser(mode: str, data: dict, web_dir: Path) -> dict:
    entry = (
        JS_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False))
        .replace("__MODE__", json.dumps(mode))
    )
    with tempfile.TemporaryDirectory(prefix="r11-ui-", dir=HERE) as tmp:
        root = Path(tmp)
        subprocess.run(
            [
                "node_modules/.bin/esbuild", "--bundle", "--loader=tsx", "--jsx=automatic",
                "--define:import.meta.env={}", '--define:process.env.NODE_ENV="production"',
                "--outfile=" + str(root / "app.js"),
            ],
            cwd=str(web_dir), input=entry, text=True, check=True,
        )
        page = root / "index.html"
        page.write_text(
            '<meta charset="utf-8"><div id="root"></div><pre id="result"></pre>'
            '<script src="app.js"></script>',
            encoding="utf-8",
        )
        run = subprocess.run(
            [
                "/opt/chrome-testing/chrome-wrapper.sh", "--headless",
                "--disable-background-networking",
                "--user-data-dir=" + str(root / "profile"),
                "--virtual-time-budget=30000", "--dump-dom", page.as_uri(),
            ],
            text=True, capture_output=True, check=True, timeout=60,
        )
    parser = ResultParser()
    parser.chunks = []
    parser.feed(run.stdout)
    raw = "".join(parser.chunks).strip()
    if not raw:
        raise SystemExit(f"[FATAL] {mode} 渲染输出为空（未捕获 #result 文本）\n{run.stdout[:1500]}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"[FATAL] {mode} #result 不是合法 JSON：{exc}: {raw[:500]}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="r12-1-review-ui-after.py")
    parser.add_argument("json_path", help="r12-1-legacy-freeze-chain-<stamp>.json 路径")
    parser.add_argument("--web-dir", default="/root/workspace/projects/trade-pulse/apps/web")
    args = parser.parse_args()
    json_path = Path(args.json_path)
    if not json_path.is_file():
        print(f"[FAIL] 输入 JSON 不存在：{json_path}")
        return 1
    data = json.loads(json_path.read_text(encoding="utf-8"))
    paused = extract_capture(data, "paused")
    resumed = extract_capture(data, "resumed")
    resume_resp = (data.get("uiCapture") or {}).get("resumeResponse") or {}
    web_dir = Path(args.web_dir)

    print(f"UTC_START={utc_now()}")
    print(f"COMMAND=python3 -B {Path(__file__).resolve()} {json_path}")
    print(f"CWD={os.getcwd()}")
    print(f"JSON={json_path}")
    print("SCOPE_NOTE=列表页「恢复因冻结暂停的交易」入口通过真实 TradesPage/ResumeModal 走真实 fetch mock："
          "POST /resume-by-reason 请求体与响应体来自捕获的真实数据；TradeDetail 切换按钮点击只验证 "
          "onToggleTask 回调被触发（真正 enable 请求由 TradesPage.onToggleTask 发出），不声称 TradeDetail "
          "点击完成了恢复。")
    print("DATA_NOTE=列表/详情/诊断/各页签/影子订单/账户/策略/options 均为新探测 r12-1-legacy-freeze-chain 捕获的真实响应；"
          "resume 响应为捕获的真实 POST resume-by-reason 响应；未编造数据，PAPER 账户下 TradeDetail 不显示影子订单页签，"
          "故 ShadowOrdersPanel 用捕获的真实影子行单独回放。")

    ui_data = {"paused": paused, "resumed": resumed, "resumeResponse": resume_resp}
    paused_out = run_browser("pausedFlow", ui_data, web_dir)
    resumed_out = run_browser("resumedView", ui_data, web_dir)
    if paused_out.get("fatal"):
        print(f"[FAIL] pausedFlow 渲染致命错误：{paused_out['fatal'][:800]}")
        return 1
    if resumed_out.get("fatal"):
        print(f"[FAIL] resumedView 渲染致命错误：{resumed_out['fatal'][:800]}")
        return 1

    checks: list[tuple[str, bool, str]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append((name, bool(ok), detail))

    task_id = paused_out.get("taskId") or ""
    account_id = paused_out.get("accountId") or ""
    paused_detail = paused["detail"]["body"]
    resumed_detail = resumed["detail"]["body"]
    paused_plan_items = ((paused["plans"] or {}).get("body") or {}).get("items") or []
    paused_shadow_items = ((paused["shadow-orders"] or {}).get("body") or {}).get("items") or []
    resumed_plan_items = ((resumed["plans"] or {}).get("body") or {}).get("items") or []
    resumed_order_items = ((resumed["orders"] or {}).get("body") or {}).get("items") or []

    # ---- 1. Paused TradesPage ----
    t = paused_out.get("trades") or {}
    print()
    print("== 暂停期 TradesPage（真实组件，数据=捕获的 paused.listResponse） ==")
    print(f"rowText={json.dumps(t.get('rowText'), ensure_ascii=False)}")
    print(f"badgeText={t.get('badgeText')!r} pauseReason={t.get('pauseReasonText')!r} "
          f"switch={t.get('switchText')!r} resumeBtn={t.get('resumeBtnFound')!r}/{t.get('resumeBtnText')!r}")
    add("paused-list-row-count", t.get("rowCount") == 1,
        f"列表行数={t.get('rowCount')}（期望 1）")
    add("paused-list-badge", t.get("badgeText") == "已暂停",
        f"状态徽标={t.get('badgeText')!r}（期望 已暂停）")
    add("paused-list-pause-reason-visible",
        t.get("pauseReasonVisible") is True and t.get("pauseReasonText") == "暂停原因账户冻结",
        f"暂停原因可见={t.get('pauseReasonVisible')!r} 文本={t.get('pauseReasonText')!r}（期望可见且=暂停原因账户冻结）")
    add("paused-list-switch-resume",
        t.get("switchText") == "恢复" and t.get("switchDisabled") is False,
        f"切换按钮={t.get('switchText')!r} disabled={t.get('switchDisabled')!r}（期望 恢复/未禁用）")
    add("paused-list-resume-entry",
        t.get("resumeBtnFound") is True and t.get("resumeBtnText") == "恢复因冻结暂停的交易",
        f"恢复入口={t.get('resumeBtnFound')!r}/{t.get('resumeBtnText')!r}")
    add("paused-list-summary-paused",
        "已暂停" in (t.get("summaryText") or "") and "1" in (t.get("summaryText") or ""),
        f"summaryText={json.dumps(t.get('summaryText'), ensure_ascii=False)[:300]}")

    # ---- 2. Paused TradeDetail ----
    pd = paused_out.get("pausedDetail") or {}
    print()
    print("== 暂停期 TradeDetail（真实组件，数据=捕获的 paused.detail 与 paused 页签） ==")
    print(f"badge={pd.get('badgeText')!r} pauseReason={pd.get('pauseReasonText')!r} switch={pd.get('switchText')!r} "
          f"clicked={pd.get('clicked')!r} logTabFound={pd.get('logTabFound')!r}")
    add("paused-detail-badge", pd.get("badgeText") == "已暂停",
        f"状态徽标={pd.get('badgeText')!r}")
    add("paused-detail-pause-reason-visible",
        pd.get("pauseReasonVisible") is True and pd.get("pauseReasonText") == "暂停原因账户冻结",
        f"暂停原因可见={pd.get('pauseReasonVisible')!r} 文本={pd.get('pauseReasonText')!r}")
    add("paused-detail-switch-resume",
        pd.get("switchText") == "恢复" and pd.get("switchDisabled") is False,
        f"切换按钮={pd.get('switchText')!r} disabled={pd.get('switchDisabled')!r}")
    add("paused-detail-switch-click-callback",
        pd.get("clickAttempted") is True and pd.get("clicked") == "yes",
        f"clickAttempted={pd.get('clickAttempted')!r} clicked={pd.get('clicked')!r}（只验证 onToggleTask 回调）")
    log_rows = pd.get("logRows") or []
    log_text = pd.get("logsPanelText") or ""
    print(f"paused logs rows={json.dumps(log_rows, ensure_ascii=False)[:600]}")
    add("paused-detail-log-tab-opened", pd.get("logTabFound") is True and len(log_rows) >= 2,
        f"logTabFound={pd.get('logTabFound')!r} renderedRows={len(log_rows)}")
    add("paused-detail-log-imported-suspended",
        any("存量导入" in " ".join(r) for r in log_rows)
        and any("暂停" in " ".join(r) for r in log_rows)
        and "账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）" in log_text,
        f"含存量导入行={any('存量导入' in ' '.join(r) for r in log_rows)} "
        f"含暂停行={any('暂停' in ' '.join(r) for r in log_rows)} 含暂停说明={'账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）' in log_text}")
    plan_rows = pd.get("plansRows") or []
    print(f"paused plans rows={json.dumps(plan_rows, ensure_ascii=False)[:600]}")
    add("paused-detail-plan-draft-note",
        len(plan_rows) == len(paused_plan_items) and len(plan_rows) >= 1
        and any("草稿" in " ".join(r) and "未自动执行" in " ".join(r) for r in plan_rows),
        f"计划行数={len(plan_rows)}（捕获 {len(paused_plan_items)}） rows={json.dumps(plan_rows, ensure_ascii=False)[:400]}")
    order_rows_paused = pd.get("ordersRows") or []
    add("paused-detail-orders-empty",
        len(order_rows_paused) == 0 and "暂无记录" in (pd.get("ordersPanelText") or ""),
        f"订单行数={len(order_rows_paused)} 文本={json.dumps((pd.get('ordersPanelText') or '')[:120], ensure_ascii=False)}")
    add("paused-detail-paper-shadow-tab-hidden", "影子订单" not in (pd.get("tabs") or []),
        f"tabs={json.dumps(pd.get('tabs'), ensure_ascii=False)}")

    # ---- 3. Paused ShadowOrdersPanel ----
    pp = (paused_out.get("panels") or {}).get("paused") or {}
    print()
    print("== 暂停期 ShadowOrdersPanel（真实组件，输入=捕获的 paused shadow-orders 行） ==")
    print(f"rows={len(pp.get('rows') or [])} reasonCells={json.dumps(pp.get('reasonCells'), ensure_ascii=False)}")
    add("paused-panel-rows-match-capture",
        len(pp.get("rows") or []) == len(paused_shadow_items) and len(pp.get("rows") or []) >= 1,
        f"渲染行数={len(pp.get('rows') or [])} 捕获行数={len(paused_shadow_items)}")
    reason_cells = pp.get("reasonCells") or []
    add("paused-panel-reason-label",
        len(reason_cells) == len(paused_shadow_items)
        and all(c and ("交易未开启或已暂停" in c) for c in reason_cells),
        f"原因列={json.dumps(reason_cells, ensure_ascii=False)}")
    add("paused-panel-reason-detail",
        "交易未开启或已暂停，未自动执行" in (pp.get("text") or ""),
        f"面板文本含 reasonDetail={'交易未开启或已暂停，未自动执行' in (pp.get('text') or '')}")

    # ---- 4. Resume entry flow through real TradesPage/ResumeModal ----
    pf = paused_out.get("pausedFlow") or {}
    print()
    print("== 暂停期 TradesPage 批量恢复入口（真实 ResumeModal；POST 响应=捕获的真实 resumeResponse） ==")
    print(f"modalFound={pf.get('modalFound')!r} title={pf.get('modalTitle')!r} selected={pf.get('selectedAccount')!r} "
          f"requests={json.dumps(pf.get('resumeRequests'), ensure_ascii=False)} result={json.dumps(pf.get('resultText'), ensure_ascii=False)}")
    print(f"afterResume={json.dumps(pf.get('afterResume'), ensure_ascii=False)}")
    resume_expected_body = {"accountPublicId": account_id, "reason": "ACCOUNT_FROZEN"}
    add("resume-modal-opened",
        pf.get("modalFound") is True and pf.get("modalTitle") == "批量恢复",
        f"modalFound={pf.get('modalFound')!r} title={pf.get('modalTitle')!r}")
    add("resume-request-body",
        len(pf.get("resumeRequests") or []) == 1 and pf["resumeRequests"][0] == resume_expected_body,
        f"requests={json.dumps(pf.get('resumeRequests'), ensure_ascii=False)} 期望=[{json.dumps(resume_expected_body, ensure_ascii=False)}]")
    expected_resumed = ((resume_resp.get("body") or {}).get("resumed"))
    expected_failed = len(((resume_resp.get("body") or {}).get("failed") or []))
    add("resume-result-from-captured-response",
        expected_resumed is not None
        and pf.get("resultText") == f"恢复 {expected_resumed} 个，失败 {expected_failed} 个",
        f"resultText={pf.get('resultText')!r} 捕获响应 resumed={expected_resumed} failed={expected_failed}")
    after = pf.get("afterResume") or {}
    add("resume-list-updated-to-running",
        after.get("phase") == "resumed"
        and after.get("badgeText") == "运行中"
        and after.get("pauseReasonText") is None
        and after.get("switchText") == "关闭"
        and after.get("resumeBtnFound") is False,
        f"afterResume={json.dumps(after, ensure_ascii=False)[:500]}")

    # ---- 5. Resumed view ----
    rt = resumed_out.get("trades") or {}
    rd = resumed_out.get("resumedDetail") or {}
    rp = (resumed_out.get("panels") or {}).get("resumed") or {}
    print()
    print("== 恢复后 TradesPage / TradeDetail / 各页签（数据=捕获的 resumed 响应） ==")
    print(f"trades row={json.dumps(rt.get('rowText'), ensure_ascii=False)} badge={rt.get('badgeText')!r} "
          f"pauseReason={rt.get('pauseReasonText')!r} switch={rt.get('switchText')!r} resumeBtn={rt.get('resumeBtnFound')!r}")
    print(f"detail badge={rd.get('badgeText')!r} pauseReason={rd.get('pauseReasonText')!r} switch={rd.get('switchText')!r} "
          f"clicked={rd.get('clicked')!r}")
    add("resumed-list-row-count", rt.get("rowCount") == 1, f"列表行数={rt.get('rowCount')}")
    add("resumed-list-badge-running",
        rt.get("badgeText") == "运行中" and rt.get("pauseReasonText") is None,
        f"徽标={rt.get('badgeText')!r} 暂停原因={rt.get('pauseReasonText')!r}")
    add("resumed-list-switch-disable",
        rt.get("switchText") == "关闭" and rt.get("switchDisabled") is False,
        f"切换按钮={rt.get('switchText')!r} disabled={rt.get('switchDisabled')!r}")
    add("resumed-list-resume-entry-hidden",
        rt.get("resumeBtnFound") is False,
        f"resumeBtnFound={rt.get('resumeBtnFound')!r}")
    add("resumed-detail-badge-running",
        rd.get("badgeText") == "运行中" and rd.get("pauseReasonText") is None,
        f"徽标={rd.get('badgeText')!r} 暂停原因={rd.get('pauseReasonText')!r}")
    add("resumed-detail-switch-disable",
        rd.get("switchText") == "关闭" and rd.get("switchDisabled") is False,
        f"切换按钮={rd.get('switchText')!r} disabled={rd.get('switchDisabled')!r}")
    add("resumed-detail-switch-click-callback",
        rd.get("clicked") == "yes", f"clicked={rd.get('clicked')!r}（只验证 onToggleTask 回调）")
    rd_logs = rd.get("logRows") or []
    rd_log_text = rd.get("logsPanelText") or ""
    print(f"resumed logs rows={json.dumps(rd_logs, ensure_ascii=False)[:600]}")
    add("resumed-detail-log-resumed",
        any("恢复" in " ".join(r) for r in rd_logs) and "恢复交易运行" in rd_log_text
        and any("存量导入" in " ".join(r) for r in rd_logs),
        f"行数={len(rd_logs)} 含恢复={any('恢复' in ' '.join(r) for r in rd_logs)} "
        f"含恢复交易运行={'恢复交易运行' in rd_log_text} 含存量导入={any('存量导入' in ' '.join(r) for r in rd_logs)}")
    rd_plans = rd.get("plansRows") or []
    rd_orders = rd.get("ordersRows") or []
    print(f"resumed plans={json.dumps(rd_plans, ensure_ascii=False)[:500]}")
    print(f"resumed orders={json.dumps(rd_orders, ensure_ascii=False)[:500]}")
    add("resumed-detail-plan-executed",
        len(rd_plans) == len(resumed_plan_items)
        and any("已执行" in " ".join(r) for r in rd_plans),
        f"计划行数={len(rd_plans)}（捕获 {len(resumed_plan_items)}）含已执行={any('已执行' in ' '.join(r) for r in rd_plans)}")
    add("resumed-detail-order-filled",
        len(rd_orders) == len(resumed_order_items) and len(rd_orders) >= 1
        and any("已成交" in " ".join(r) for r in rd_orders),
        f"订单行数={len(rd_orders)}（捕获 {len(resumed_order_items)}）含已成交={any('已成交' in ' '.join(r) for r in rd_orders)}")
    add("resumed-detail-paper-shadow-tab-hidden", "影子订单" not in (rd.get("tabs") or []),
        f"tabs={json.dumps(rd.get('tabs'), ensure_ascii=False)}")
    add("resumed-panel-rows-match-capture",
        len(rp.get("rows") or []) == len(((resumed["shadow-orders"] or {}).get("body") or {}).get("items") or []),
        f"渲染行数={len(rp.get('rows') or [])} 捕获行数={len(((resumed['shadow-orders'] or {}).get('body') or {}).get('items') or [])}")

    print()
    failed = 0
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            failed += 1
    print(f"{len(checks) - failed} PASS / {failed} FAIL")
    print("RESULT: PASS" if failed == 0 else "RESULT: FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
