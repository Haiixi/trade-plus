#!/usr/bin/env python3
"""R13-1 页面回放：用探测脚本保存的真实诊断 / 详情响应回放真实组件 TradeDetail。

输入：探测 JSON（可多个；默认读取同目录最新的 r13-1-stale-market-*.json、
r13-2-indicator-ref-*.json、r13-3-notify-restart-*.json 中存在的那些）。
每个 JSON 的 `uiCapture.{stale,runnerPending,strategyError}` 保存真实 API 响应：
详情、诊断、列表、各页签、options、accounts、strategies。

回放方式（与 r12-1-review-ui-after.py 相同）：
  用临时目录 + apps/web 的 node_modules/.bin/esbuild 离线打包一个 harness，
  挂载真实组件 TradeDetail（真实 apiFetch 逻辑，window.fetch 仅按原路径返回捕获响应），
  用 /opt/chrome-testing/chrome-wrapper.sh --headless --dump-dom 取 #result JSON。

断言：
  * 每个捕获的 TradeDetail 都渲染出 `data-testid="trade-diagnosis"` 诊断卡片；
  * 诊断卡片内展示与捕获 diagnosis.checks 等量的条目，且每条 message 文本都可见；
  * stale：含「K 线数据陈旧」「等待行情」；
  * runnerPending：含「尚未被策略处理」；
  * strategyError：含「报错」（STRATEGY_ERROR WARN）与「策略报错」（SIGNAL INFO）；
  * WARN 条目显示「注意」标签，INFO 条目显示「说明」标签；
  * 整体状态文案为「有风险」（WARNING）。

不伪造任何响应：捕获缺失或结构不符时直接 FAIL。
支持 `--plan`（只打印回放计划，不启动 esbuild / Chrome）。
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_WEB_DIR = "/root/workspace/projects/trade-pulse/apps/web"

CAPTURE_EXPECTATIONS = {
    "stale": ["K 线数据陈旧", "等待行情"],
    "runnerPending": ["尚未被策略处理"],
    "strategyError": ["报错", "策略报错"],
}


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract_capture(data: dict, key: str) -> dict:
    cap = (data.get("uiCapture") or {}).get(key)
    if not isinstance(cap, dict):
        raise SystemExit(f"[FATAL] JSON 缺少 uiCapture.{key}")
    for required in ("detail", "diagnosis", "options", "accounts", "strategies"):
        if required not in cap:
            raise SystemExit(f"[FATAL] uiCapture.{key} 缺少 {required}")
    if not isinstance((cap.get("diagnosis") or {}).get("body"), dict):
        raise SystemExit(f"[FATAL] uiCapture.{key}.diagnosis.body 不是对象")
    return cap


JS_TEMPLATE = r"""
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { TradeDetail } from './src/features/trades/components/TradeDetail';
import { AuthProvider } from './src/features/auth/AuthContext';
import { LanguageProvider } from './src/shared/i18n';

const DATA = __DATA__;
const CAP = DATA.capture;
const KEY = DATA.key;

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body === undefined ? null : body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

window.fetch = async (url, init) => {
  const text = String(url);
  let path = text;
  try {
    const u = new URL(text, 'http://127.0.0.1:18080');
    path = u.pathname;
  } catch (e) {
    // keep raw
  }
  if (path === '/api/v1/trade-tasks/options') return jsonResponse((CAP.options || {}).body);
  if (path === '/api/v1/paper/accounts') return jsonResponse((CAP.accounts || {}).body);
  if (path === '/api/v1/strategies') return jsonResponse((CAP.strategies || {}).body);
  if (path === '/api/v1/trade-tasks' || path === '/api/v1/trade-tasks/') {
    const resp = CAP.listResponse || {};
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  let m = path.match(/^\/api\/v1\/trade-tasks\/([^/]+)$/);
  if (m) {
    const resp = CAP.detail || {};
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  m = path.match(/^\/api\/v1\/trade-tasks\/([^/]+)\/diagnosis$/);
  if (m) {
    const resp = CAP.diagnosis || {};
    return jsonResponse(resp.body, resp.httpStatus || 200);
  }
  m = path.match(/^\/api\/v1\/trade-tasks\/([^/]+)\/(signals|plans|orders|fills|positions|shadow-orders|logs)$/);
  if (m) {
    const tab = m[2];
    const page = CAP[tab] && CAP[tab].body ? CAP[tab].body : { items: [], page: 0, size: 20, total: 0 };
    return jsonResponse(page, 200);
  }
  return jsonResponse({ items: [], page: 0, size: 20, total: 0 }, 404);
};

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
async function waitFor(fn, timeoutMs = 6000, interval = 80) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try { const v = fn(); if (v) return v; } catch (e) {}
    await sleep(interval);
  }
  return null;
}

const taskId = (CAP.detail && CAP.detail.body && CAP.detail.body.publicId) || '';
const root = createRoot(document.getElementById('root'));
root.render(
  <LanguageProvider>
    <AuthProvider>
      <MemoryRouter initialEntries={['/trades']}>
        <div id="detail-wrap">
          {taskId ? (
            <TradeDetail publicId={taskId} refreshToken={0} onBack={() => {}}
              onToggleTask={() => {}} toggleBusyId={null} />
          ) : null}
        </div>
      </MemoryRouter>
    </AuthProvider>
  </LanguageProvider>
);

async function run() {
  const out = { key: KEY, taskId, found: false };
  const card = await waitFor(() => document.querySelector('[data-testid="trade-diagnosis"]'), 8000);
  if (card) {
    out.found = true;
    out.statusText = (card.querySelector('.trade-diagnosis-status') || {}).innerText || null;
    out.titleText = (card.querySelector('.trade-diagnosis-title strong') || {}).innerText || null;
    out.fullText = card.innerText;
    out.items = Array.from(card.querySelectorAll('.trade-diagnosis-item')).map(li => ({
      level: (li.querySelector('.trade-diagnosis-level') || {}).innerText || null,
      text: li.innerText.trim(),
    }));
  }
  const detail = document.querySelector('[data-testid="trade-detail"]');
  out.detailFound = !!detail;
  out.detailText = detail ? detail.innerText.slice(0, 2000) : null;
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


def run_browser(key: str, cap: dict, web_dir: Path) -> dict:
    payload = {"key": key, "capture": cap}
    entry = JS_TEMPLATE.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    with tempfile.TemporaryDirectory(prefix="r13-ui-", dir=HERE) as tmp:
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
            text=True, capture_output=True, check=True, timeout=90,
        )
    parser = ResultParser()
    parser.chunks = []
    parser.feed(run.stdout)
    raw = "".join(parser.chunks).strip()
    if not raw:
        raise SystemExit(f"[FATAL] {key} 渲染输出为空（未捕获 #result 文本）\n{run.stdout[:1500]}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"[FATAL] {key} #result 不是合法 JSON：{exc}: {raw[:500]}")


def discover_inputs(explicit: list[str]) -> list[Path]:
    if explicit:
        return [Path(p) for p in explicit]
    found: list[Path] = []
    for pattern in ("r13-1-stale-market-*.json", "r13-2-indicator-ref-*.json", "r13-3-notify-restart-*.json"):
        matches = sorted(
            [Path(p) for p in glob.glob(str(HERE / pattern)) if "-attempt-" not in p],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if matches:
            found.append(matches[0])
    return found


def print_plan() -> None:
    print("== r13-1-ui-diagnosis.py --plan: TradeDetail 诊断卡片页面回放 ==")
    print("模式：仅打印回放步骤；不启动 esbuild / headless Chrome，不发请求。")
    print()
    print("输入：探测 JSON 的 uiCapture.stale / runnerPending / strategyError（真实响应）：")
    print("  - r13-1-stale-market-*.json   → uiCapture.stale（B0+24m 停更观察）")
    print("  - r13-3-notify-restart-*.json → uiCapture.runnerPending（K3 收到但写失败 +7s）")
    print("  - r13-2-indicator-ref-*.json  → uiCapture.strategyError（路径A 指标改名 K1 报错）")
    print()
    print("回放：apps/web 下用 node_modules/.bin/esbuild 把 harness 打到临时目录，")
    print("  /opt/chrome-testing/chrome-wrapper.sh --headless --dump-dom 打开页面，")
    print("  window.fetch 按原路径返回捕获的真实响应，真实组件 TradeDetail 渲染。")
    print()
    print("断言：")
    print("  - 每个捕获渲染出 data-testid=\"trade-diagnosis\" 卡片，整体状态=有风险")
    print("  - 诊断条目数=捕获 checks 数，每条 message 在卡片文本中可见")
    print("  - stale：含「K 线数据陈旧」「等待行情」")
    print("  - runnerPending：含「尚未被策略处理」")
    print("  - strategyError：含「报错」与「策略报错」")
    print("  - WARN→「注意」、INFO→「说明」标签存在")
    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r13-1-ui-diagnosis.py")
    parser.add_argument("json_paths", nargs="*", help="探测 JSON 路径（缺省自动发现最新三份）")
    parser.add_argument("--web-dir", default=DEFAULT_WEB_DIR)
    parser.add_argument("--plan", action="store_true", help="只打印回放计划，不启动 esbuild / Chrome")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan()
        return 0

    paths = discover_inputs(args.json_paths)
    if not paths:
        print("[FAIL] 未找到可用探测 JSON（需要先运行 R13-1/R13-2/R13-3 探测脚本生成 uiCapture）")
        print("RESULT: FAIL")
        return 1

    captures: dict[str, tuple[Path, dict]] = {}
    for path in paths:
        if not path.is_file():
            print(f"[FAIL] 输入 JSON 不存在：{path}")
            print("RESULT: FAIL")
            return 1
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in CAPTURE_EXPECTATIONS:
            if isinstance((data.get("uiCapture") or {}).get(key), dict):
                captures.setdefault(key, (path, extract_capture(data, key)))

    web_dir = Path(args.web_dir)
    print(f"UTC_START={utc_now()}")
    print(f"COMMAND=python3 -B {Path(__file__).resolve()} {' '.join(str(p) for p in paths)}")
    print(f"JSON_INPUTS={[str(p) for p in paths]}")
    print(f"CAPTURES_FOUND={sorted(captures.keys())}")
    print("DATA_NOTE=诊断/详情/列表/页签/options/accounts/strategies 均为探测脚本捕获的真实响应；未编造数据。")

    checks: list[tuple[str, bool, str]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append((name, bool(ok), detail))

    for key, expected in CAPTURE_EXPECTATIONS.items():
        if key not in captures:
            add(f"{key}-capture-present", False, f"缺少 uiCapture.{key}（输入 JSON 中没有该捕获）")
            continue
        src_path, cap = captures[key]
        diag_body = cap["diagnosis"]["body"]
        diag_checks = diag_body.get("checks") or []
        print()
        print(f"== 回放 uiCapture.{key}（来源 {src_path.name}） ==")
        try:
            out = run_browser(key, cap, web_dir)
        except SystemExit as exc:
            add(f"{key}-render", False, str(exc)[:600])
            continue
        if out.get("fatal"):
            add(f"{key}-render", False, f"渲染致命错误：{out['fatal'][:800]}")
            continue
        add(f"{key}-render", out.get("found") is True,
            f"diagnosisCardFound={out.get('found')!r} detailFound={out.get('detailFound')!r}")
        if not out.get("found"):
            continue
        full_text = out.get("fullText") or ""
        items = out.get("items") or []
        print(f"statusText={out.get('statusText')!r} title={out.get('titleText')!r} items={len(items)}")
        add(f"{key}-diagnosis-title",
            out.get("titleText") == "运行诊断",
            f"title={out.get('titleText')!r}（期望 运行诊断）")
        add(f"{key}-diagnosis-status-warning",
            out.get("statusText") == "有风险",
            f"statusText={out.get('statusText')!r}（期望 有风险）")
        add(f"{key}-diagnosis-item-count",
            len(items) == len(diag_checks) and len(items) >= 1,
            f"渲染条目={len(items)} 捕获 checks={len(diag_checks)}")
        missing_msgs = [
            c.get("message") for c in diag_checks
            if c.get("message") and c.get("message") not in full_text
        ]
        add(f"{key}-diagnosis-all-messages-visible",
            not missing_msgs,
            f"未呈现 message={json.dumps(missing_msgs, ensure_ascii=False)[:400]}")
        for token in expected:
            add(f"{key}-diagnosis-text-contains-{token}",
                token in full_text,
                f"contains={token in full_text!r}")
        warn_expected = any(c.get("level") == "WARN" for c in diag_checks)
        info_expected = any(c.get("level") == "INFO" for c in diag_checks)
        level_labels = [item.get("level") for item in items]
        if warn_expected:
            add(f"{key}-warn-level-label", "注意" in level_labels,
                f"levelLabels={json.dumps(level_labels, ensure_ascii=False)}")
        if info_expected:
            add(f"{key}-info-level-label", "说明" in level_labels,
                f"levelLabels={json.dumps(level_labels, ensure_ascii=False)}")

    print()
    failed = 0
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            failed += 1
    print(f"{len(checks) - failed} PASS / {failed} FAIL")
    print("RESULT: PASS" if failed == 0 and checks else "RESULT: FAIL")
    return 0 if failed == 0 and checks else 1


if __name__ == "__main__":
    sys.exit(main())
