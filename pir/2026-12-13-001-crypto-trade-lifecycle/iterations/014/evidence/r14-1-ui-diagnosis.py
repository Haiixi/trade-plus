#!/usr/bin/env python3
"""R14-1 页面回放：用探测脚本捕获的真实诊断 / 详情响应回放真实组件 TradeDetail。

输入：同目录最新的 `r14-1-auto-pause-diagnosis-*.json`（排除文件名含 smoke 的）。
JSON 的 `uiCapture.paused` / `uiCapture.errorPaused` 保存真实 API 响应：
详情、诊断、列表、各页签、options、accounts、strategies。

回放方式（与 r13-1-ui-diagnosis.py 相同）：
  用 /tmp 下的临时目录 + apps/web 的 node_modules/.bin/esbuild 离线打包一个 harness，
  挂载真实组件 TradeDetail（真实 apiFetch 逻辑，window.fetch 仅按原路径返回捕获响应），
  用 /opt/chrome-testing/chrome-wrapper.sh --headless --dump-dom 取 #result JSON；
  临时目录结束后自动清理，不放进仓库。

断言（paused / errorPaused 各自执行）：
  * 渲染出 `data-testid="trade-diagnosis"` 诊断卡片，卡片 class 含 is-blocked；
  * 整体状态文案等于中文 i18n 的 trades_diagnosis_status_blocked（「不会下单」）；
  * 卡片内条目数等于捕获 diagnosis.checks 的条数，且每条 message 文本都可见；
  * SIGNAL 条：level 为 WARN，标签等于 trades_diagnosis_level_warn（「注意」），
    文本含「策略未在运行」；paused 含「状态 PAUSED」，errorPaused 含「状态 ERROR」；
  * STRATEGY 条：level 为 BLOCK，标签等于 trades_diagnosis_level_block（「阻断」），
    文本含「策略状态为」；
  * 卡片内任何条目文本都不含「已评估」「无触发」。

不伪造任何响应：捕获缺失或结构不符时直接 FAIL。
默认模式执行回放并写同目录 r14-1-ui-diagnosis.txt（旧文件先轮转为 -attempt-N）；
支持 `--plan`（只打印回放计划，不启动 esbuild / Chrome）；
支持 `--mechanics <某个 r13 探测 JSON>`（只做通用机械自检，首行标 MECHANICS，不写证据文件）。
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import shlex
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_WEB_DIR = "/root/workspace/projects/trade-pulse/apps/web"
TMP_ROOT = "/tmp"

INPUT_PREFIX = "r14-1-auto-pause-diagnosis-"
INPUT_SUFFIX = ".json"
EVIDENCE_PATH = HERE / "r14-1-ui-diagnosis.txt"

CAPTURE_KEYS = ("paused", "errorPaused")
EXPECTED_STATE_TEXT = {
    "paused": "状态 PAUSED",
    "errorPaused": "状态 ERROR",
}
REQUIRED_CAPTURE_SECTIONS = (
    "listResponse",
    "detail",
    "diagnosis",
    "signals",
    "plans",
    "orders",
    "fills",
    "positions",
    "shadow-orders",
    "logs",
    "options",
    "accounts",
    "strategies",
)

# 来源：apps/web/src/shared/i18n.tsx（LanguageProvider 默认 zh）
#   trades_diagnosis_status_blocked: { zh: '不会下单', en: 'Blocked' }
#   trades_diagnosis_level_warn: { zh: '注意', en: 'Warn' }
#   trades_diagnosis_level_block: { zh: '阻断', en: 'Block' }
BLOCKED_STATUS_TEXT = "不会下单"
WARN_LEVEL_LABEL = "注意"
BLOCK_LEVEL_LABEL = "阻断"


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def discover_input() -> Path | None:
    """同目录最新 r14-1-auto-pause-diagnosis-*.json（排除 smoke / attempt 备份）。"""
    candidates: list[Path] = []
    for raw in glob.glob(str(HERE / f"{INPUT_PREFIX}*{INPUT_SUFFIX}")):
        path = Path(raw)
        name = path.name.lower()
        if "smoke" in name or "-attempt-" in name:
            continue
        if not path.is_file():
            continue
        candidates.append(path)
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return candidates[0]


def extract_capture(data: dict, key: str) -> dict:
    ui_capture = data.get("uiCapture")
    if not isinstance(ui_capture, dict):
        raise ValueError("JSON 缺少 uiCapture 对象")
    cap = ui_capture.get(key)
    if not isinstance(cap, dict):
        raise ValueError(f"JSON 缺少 uiCapture.{key}")
    missing = [section for section in REQUIRED_CAPTURE_SECTIONS if section not in cap]
    if missing:
        raise ValueError(f"uiCapture.{key} 缺少字段: {', '.join(missing)}")
    bad_shape = [
        section
        for section in REQUIRED_CAPTURE_SECTIONS
        if not isinstance(cap[section], dict) or "body" not in cap[section]
    ]
    if bad_shape:
        raise ValueError(
            f"uiCapture.{key} 结构不符（应为 {{httpStatus, body}}）: {', '.join(bad_shape)}"
        )
    detail_body = cap["detail"]["body"]
    if (
        not isinstance(detail_body, dict)
        or not isinstance(detail_body.get("publicId"), str)
        or not detail_body["publicId"]
    ):
        raise ValueError(f"uiCapture.{key}.detail.body.publicId 缺失或不是非空字符串")
    diag_body = cap["diagnosis"]["body"]
    if not isinstance(diag_body, dict):
        raise ValueError(f"uiCapture.{key}.diagnosis.body 不是对象")
    if not isinstance(diag_body.get("status"), str) or not diag_body["status"]:
        raise ValueError(f"uiCapture.{key}.diagnosis.body.status 缺失或不是非空字符串")
    diag_checks = diag_body.get("checks")
    if not isinstance(diag_checks, list):
        raise ValueError(f"uiCapture.{key}.diagnosis.body.checks 不是数组")
    for idx, check in enumerate(diag_checks):
        if not isinstance(check, dict):
            raise ValueError(f"uiCapture.{key}.diagnosis.body.checks[{idx}] 不是对象")
        for field in ("code", "level", "message"):
            if not isinstance(check.get(field), str):
                raise ValueError(
                    f"uiCapture.{key}.diagnosis.body.checks[{idx}].{field} 缺失或不是字符串"
                )
    other_sections = [
        section
        for section in REQUIRED_CAPTURE_SECTIONS
        if section not in ("detail", "diagnosis")
    ]
    for section in other_sections:
        if not isinstance(cap[section]["body"], dict):
            raise ValueError(f"uiCapture.{key}.{section}.body 不是对象")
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
    out.cardClass = card.className || null;
    out.statusText = ((card.querySelector('.trade-diagnosis-status') || {}).innerText || '').trim() || null;
    out.titleText = ((card.querySelector('.trade-diagnosis-title strong') || {}).innerText || '').trim() || null;
    out.fullText = card.innerText;
    out.items = Array.from(card.querySelectorAll('.trade-diagnosis-item')).map(li => ({
      className: li.className || null,
      level: ((li.querySelector('.trade-diagnosis-level') || {}).innerText || '').trim() || null,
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
    def __init__(self) -> None:
        super().__init__()
        self.capture = False
        self.chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "pre" and dict(attrs).get("id") == "result":
            self.capture = True

    def handle_endtag(self, tag):
        if tag == "pre" and self.capture:
            self.capture = False

    def handle_data(self, data):
        if self.capture:
            self.chunks.append(data)


def run_browser(key: str, cap: dict, web_dir: Path, emit=None) -> dict:
    payload = {"key": key, "capture": cap}
    entry = JS_TEMPLATE.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    with tempfile.TemporaryDirectory(prefix="r14-ui-", dir=TMP_ROOT) as tmp:
        root = Path(tmp)
        build = subprocess.run(
            [
                "node_modules/.bin/esbuild",
                "--bundle",
                "--loader=tsx",
                "--jsx=automatic",
                "--define:import.meta.env={}",
                '--define:process.env.NODE_ENV="production"',
                "--outfile=" + str(root / "app.js"),
            ],
            cwd=str(web_dir),
            input=entry,
            text=True,
            capture_output=True,
        )
        if emit is not None:
            for stream, text in (("esbuild.stdout", build.stdout), ("esbuild.stderr", build.stderr)):
                for line in text.splitlines():
                    emit(f"{stream}: {line}")
        if build.returncode != 0:
            detail = (build.stderr or build.stdout or "").strip()
            raise RuntimeError(f"esbuild 失败（exit {build.returncode}）: {detail[-1200:]}")
        page = root / "index.html"
        page.write_text(
            '<meta charset="utf-8"><div id="root"></div><pre id="result"></pre>'
            '<script src="app.js"></script>',
            encoding="utf-8",
        )
        run = subprocess.run(
            [
                "/opt/chrome-testing/chrome-wrapper.sh",
                "--headless",
                "--disable-background-networking",
                "--user-data-dir=" + str(root / "profile"),
                "--virtual-time-budget=30000",
                "--dump-dom",
                page.as_uri(),
            ],
            text=True,
            capture_output=True,
            timeout=90,
        )
        if run.returncode != 0:
            detail = (run.stderr or run.stdout or "").strip()
            raise RuntimeError(f"Chrome 失败（exit {run.returncode}）: {detail[-1200:]}")
        stdout = run.stdout
    parser = ResultParser()
    parser.feed(stdout)
    raw = "".join(parser.chunks).strip()
    if not raw:
        raise RuntimeError(f"{key} 渲染输出为空（未捕获 #result 文本）\n{stdout[:1500]}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{key} #result 不是合法 JSON：{exc}: {raw[:500]}")


class EvidenceLog:
    """默认模式：同时输出到 stdout 与 r14-1-ui-diagnosis.txt。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = path.open("w", encoding="utf-8")

    def emit(self, text: str = "") -> None:
        print(text, flush=True)
        self._fh.write(text + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def rotate_evidence(path: Path) -> Path | None:
    if not path.exists():
        return None
    n = 1
    while True:
        candidate = path.with_name(f"{path.stem}-attempt-{n}{path.suffix}")
        if not candidate.exists():
            break
        n += 1
    path.rename(candidate)
    return candidate


def print_plan() -> int:
    inp = discover_input()
    print("== r14-1-ui-diagnosis.py --plan: 非 ACTIVE 策略诊断卡片页面回放 ==")
    print("模式：仅打印回放计划；不启动 esbuild / headless Chrome，不发请求，不写证据文件。")
    print()
    print("输入：同目录最新 r14-1-auto-pause-diagnosis-*.json（排除文件名含 smoke 的）：")
    print("  - 读取 uiCapture.paused 与 uiCapture.errorPaused 的真实响应")
    print("    （detail、diagnosis、options、accounts、strategies、列表与各页签）")
    if inp is None:
        print(
            f"INPUT_STATUS: 未找到 {INPUT_PREFIX}*{INPUT_SUFFIX}"
            "（探测脚本尚未生成捕获；需先生成后再执行默认模式回放）"
        )
    else:
        print(f"INPUT_STATUS: 找到 {inp}")
    print()
    print("回放：apps/web 下用 node_modules/.bin/esbuild 把 harness 打包到 /tmp/r14-ui-*，")
    print("  /opt/chrome-testing/chrome-wrapper.sh --headless --dump-dom 打开页面，")
    print("  window.fetch 按原路径返回捕获的真实响应，真实组件 TradeDetail 渲染；")
    print("  临时目录在 /tmp 下并在结束后清理，不写入仓库。")
    print()
    print("默认模式输出：同目录 r14-1-ui-diagnosis.txt；若已存在，旧文件先改名为 -attempt-N。")
    print()
    print("断言（uiCapture.paused / uiCapture.errorPaused 各一份）：")
    print('  - 渲染 data-testid="trade-diagnosis" 卡片，卡片 class 含 is-blocked')
    print(f"  - 整体状态文案等于中文 i18n trades_diagnosis_status_blocked（{BLOCKED_STATUS_TEXT}）")
    print("  - 卡片条目数=捕获 diagnosis.checks 条数，且每条 message 文本都可见")
    print(
        f"  - SIGNAL：level=WARN，标签={WARN_LEVEL_LABEL}（trades_diagnosis_level_warn），"
        "文本含「策略未在运行」；paused 含「状态 PAUSED」、errorPaused 含「状态 ERROR」"
    )
    print(
        f"  - STRATEGY：level=BLOCK，标签={BLOCK_LEVEL_LABEL}（trades_diagnosis_level_block），"
        "文本含「策略状态为」"
    )
    print("  - 卡片内任何条目文本都不含「已评估」「无触发」")
    print()
    return 0


def check_index(checks: list[dict], code: str) -> int | None:
    for idx, check in enumerate(checks):
        if check.get("code") == code:
            return idx
    return None


def run_default(web_dir: Path, raw_argv: list[str]) -> int:
    rotated = rotate_evidence(EVIDENCE_PATH)
    log = EvidenceLog(EVIDENCE_PATH)
    try:
        if rotated is not None:
            log.emit(f"ROTATED_OLD_EVIDENCE={rotated.name}")
        log.emit(f"UTC_START={utc_now()}")
        command = shlex.join(["python3", "-B", str(Path(__file__).resolve()), *raw_argv])
        log.emit(f"COMMAND={command}")
        inp = discover_input()
        log.emit(f"JSON_INPUTS={[str(inp)] if inp else []}")
        if inp is None:
            log.emit("CAPTURES_FOUND=[]")
            log.emit(
                f"[FAIL] input-present: 未找到可用探测 JSON（需要先运行 R14-1 自动暂停探测脚本生成 "
                f"{INPUT_PREFIX}*{INPUT_SUFFIX}，并排除 smoke）"
            )
            log.emit("0 PASS / 1 FAIL")
            log.emit("RESULT: FAIL")
            return 1
        try:
            data = json.loads(inp.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            log.emit("CAPTURES_FOUND=[]")
            log.emit(f"[FAIL] input-json: 读取/解析失败 {inp}: {exc}")
            log.emit("0 PASS / 1 FAIL")
            log.emit("RESULT: FAIL")
            return 1
        if not isinstance(data, dict):
            log.emit("CAPTURES_FOUND=[]")
            log.emit(f"[FAIL] input-json: 顶层不是 JSON 对象：{inp}")
            log.emit("0 PASS / 1 FAIL")
            log.emit("RESULT: FAIL")
            return 1

        ui_capture = data.get("uiCapture")
        found_keys = (
            sorted(key for key in CAPTURE_KEYS if isinstance(ui_capture.get(key), dict))
            if isinstance(ui_capture, dict)
            else []
        )
        log.emit(f"CAPTURES_FOUND={found_keys}")
        log.emit(
            "DATA_NOTE=诊断/详情/列表/页签/options/accounts/strategies 均为探测脚本捕获的真实响应；未编造数据。"
        )

        checks: list[tuple[str, bool, str]] = []

        def add(name: str, ok: bool, detail: str) -> None:
            checks.append((name, bool(ok), detail))

        parsed: dict[str, dict] = {}
        structure_errors: dict[str, str] = {}
        for key in CAPTURE_KEYS:
            if key not in found_keys:
                continue
            try:
                parsed[key] = extract_capture(data, key)
            except ValueError as exc:
                structure_errors[key] = str(exc)

        for key in CAPTURE_KEYS:
            if key not in found_keys:
                add(
                    f"{key}-capture-present",
                    False,
                    f"缺少 uiCapture.{key}（输入 JSON 中没有该捕获）",
                )
                continue
            log.emit("")
            log.emit(f"== 回放 uiCapture.{key}（来源 {inp.name}） ==")
            add(f"{key}-capture-present", True, f"input={inp.name}")
            if key in structure_errors:
                add(f"{key}-capture-structure", False, structure_errors[key])
                continue
            cap = parsed[key]
            add(
                f"{key}-capture-structure",
                True,
                "detail/diagnosis/options/accounts/strategies/列表与各页签结构完整",
            )
            diag_body = cap["diagnosis"]["body"]
            diag_checks = diag_body["checks"]
            log.emit(
                f"captured status={diag_body.get('status')!r} checks={len(diag_checks)}"
            )
            try:
                out = run_browser(key, cap, web_dir, emit=log.emit)
            except Exception as exc:  # noqa: BLE001
                add(f"{key}-render", False, str(exc)[:1200])
                continue
            if out.get("fatal"):
                add(f"{key}-render", False, f"渲染致命错误：{str(out['fatal'])[:800]}")
                continue
            add(
                f"{key}-render",
                out.get("found") is True,
                f"diagnosisCardFound={out.get('found')!r} detailFound={out.get('detailFound')!r}",
            )
            if not out.get("found"):
                continue
            card_class = out.get("cardClass") or ""
            items = out.get("items") or []
            log.emit(
                f"cardClass={card_class!r} statusText={out.get('statusText')!r} "
                f"title={out.get('titleText')!r} items={len(items)}"
            )
            add(
                f"{key}-card-class-blocked",
                "is-blocked" in card_class.split(),
                f"cardClass={card_class!r}（期望含 is-blocked）",
            )
            add(
                f"{key}-status-blocked-text",
                out.get("statusText") == BLOCKED_STATUS_TEXT,
                f"statusText={out.get('statusText')!r}（期望 {BLOCKED_STATUS_TEXT}，"
                "trades_diagnosis_status_blocked）",
            )
            add(
                f"{key}-item-count",
                len(items) == len(diag_checks) and len(items) >= 1,
                f"渲染条目={len(items)} 捕获 checks={len(diag_checks)}",
            )
            full_text = out.get("fullText") or ""
            missing_msgs = [
                {"index": idx, "message": check.get("message")}
                for idx, check in enumerate(diag_checks)
                if not check.get("message") or check.get("message") not in full_text
            ]
            add(
                f"{key}-all-messages-visible",
                not missing_msgs,
                f"未呈现 message={json.dumps(missing_msgs, ensure_ascii=False)[:500]}",
            )
            offending = [
                {"index": idx, "text": (item.get("text") or "")[:300]}
                for idx, item in enumerate(items)
                if "已评估" in (item.get("text") or "")
                or "无触发" in (item.get("text") or "")
            ]
            add(
                f"{key}-items-no-false-evaluated",
                not offending,
                (
                    f"违规条目={json.dumps(offending, ensure_ascii=False)[:600]}"
                    if offending
                    else "所有条目均不含「已评估」「无触发」"
                ),
            )

            sig_idx = check_index(diag_checks, "SIGNAL")
            add(
                f"{key}-signal-check-present",
                sig_idx is not None,
                f"SIGNAL index={sig_idx}",
            )
            if sig_idx is not None:
                sig_check = diag_checks[sig_idx]
                sig_item = items[sig_idx] if sig_idx < len(items) else {}
                sig_class = sig_item.get("className") or ""
                sig_label = sig_item.get("level")
                sig_text = sig_item.get("text") or ""
                add(
                    f"{key}-signal-level-warn",
                    sig_check.get("level") == "WARN"
                    and "is-warn" in sig_class.split(),
                    f"捕获 level={sig_check.get('level')!r} 渲染 class={sig_class!r}"
                    "（期望 WARN / is-warn）",
                )
                add(
                    f"{key}-signal-level-label",
                    sig_label == WARN_LEVEL_LABEL,
                    f"label={sig_label!r}（期望 {WARN_LEVEL_LABEL}，"
                    "trades_diagnosis_level_warn）",
                )
                add(
                    f"{key}-signal-text-not-running",
                    "策略未在运行" in sig_text,
                    f"contains={'策略未在运行' in sig_text!r} itemText={sig_text[:300]!r}",
                )
                expected_state = EXPECTED_STATE_TEXT[key]
                add(
                    f"{key}-signal-text-state",
                    expected_state in sig_text,
                    f"contains={expected_state in sig_text!r}（期望 {expected_state}）",
                )

            str_idx = check_index(diag_checks, "STRATEGY")
            add(
                f"{key}-strategy-check-present",
                str_idx is not None,
                f"STRATEGY index={str_idx}",
            )
            if str_idx is not None:
                str_check = diag_checks[str_idx]
                str_item = items[str_idx] if str_idx < len(items) else {}
                str_class = str_item.get("className") or ""
                str_label = str_item.get("level")
                str_text = str_item.get("text") or ""
                add(
                    f"{key}-strategy-level-block",
                    str_check.get("level") == "BLOCK"
                    and "is-block" in str_class.split(),
                    f"捕获 level={str_check.get('level')!r} 渲染 class={str_class!r}"
                    "（期望 BLOCK / is-block）",
                )
                add(
                    f"{key}-strategy-level-label",
                    str_label == BLOCK_LEVEL_LABEL,
                    f"label={str_label!r}（期望 {BLOCK_LEVEL_LABEL}，"
                    "trades_diagnosis_level_block）",
                )
                add(
                    f"{key}-strategy-text-status",
                    "策略状态为" in str_text,
                    f"contains={'策略状态为' in str_text!r} itemText={str_text[:300]!r}",
                )

        log.emit("")
        failed = 0
        for name, ok, detail in checks:
            log.emit(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
            if not ok:
                failed += 1
        log.emit(f"{len(checks) - failed} PASS / {failed} FAIL")
        log.emit("RESULT: PASS" if failed == 0 and checks else "RESULT: FAIL")
        return 0 if failed == 0 and checks else 1
    finally:
        log.close()


def run_mechanics(probe_path: Path, web_dir: Path) -> int:
    print("MECHANICS 自检，不作为证据", flush=True)
    print(f"MECHANICS_INPUT={probe_path}", flush=True)
    if not probe_path.is_file():
        print(f"[FAIL] mechanics-input: 文件不存在：{probe_path}")
        print("0 PASS / 1 FAIL")
        print("RESULT: FAIL")
        return 1
    try:
        data = json.loads(probe_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] mechanics-input: 读取/解析失败：{exc}")
        print("0 PASS / 1 FAIL")
        print("RESULT: FAIL")
        return 1
    ui_capture = data.get("uiCapture") if isinstance(data, dict) else None
    if not isinstance(ui_capture, dict) or not ui_capture:
        print("[FAIL] mechanics-input: JSON 中没有 uiCapture 对象")
        print("0 PASS / 1 FAIL")
        print("RESULT: FAIL")
        return 1
    first_key = None
    for key, cap in ui_capture.items():
        if isinstance(cap, dict):
            first_key = key
            break
    if first_key is None:
        print("[FAIL] mechanics-input: uiCapture 下没有对象捕获")
        print("0 PASS / 1 FAIL")
        print("RESULT: FAIL")
        return 1
    print(f"MECHANICS_CAPTURE_KEY={first_key}")
    try:
        cap = extract_capture(data, first_key)
    except ValueError as exc:
        print(f"[FAIL] mechanics-structure: {exc}")
        print("0 PASS / 1 FAIL")
        print("RESULT: FAIL")
        return 1
    diag_checks = cap["diagnosis"]["body"]["checks"]
    print(f"captured checks={len(diag_checks)}")

    checks: list[tuple[str, bool, str]] = []
    try:
        out = run_browser(first_key, cap, web_dir, emit=None)
    except Exception as exc:  # noqa: BLE001
        checks.append(("mechanics-render", False, str(exc)[:1200]))
    else:
        if out.get("fatal"):
            checks.append(
                ("mechanics-render", False, f"渲染致命错误：{str(out['fatal'])[:800]}")
            )
        else:
            found = out.get("found") is True
            checks.append(
                (
                    "mechanics-render",
                    found,
                    f"diagnosisCardFound={out.get('found')!r} "
                    f"detailFound={out.get('detailFound')!r}",
                )
            )
            items = out.get("items") or []
            print(f"rendered items={len(items)}")
            checks.append(
                (
                    "mechanics-item-count",
                    found and len(items) == len(diag_checks) and len(items) >= 1,
                    f"渲染条目={len(items)} 捕获 checks={len(diag_checks)}",
                )
            )
            full_text = out.get("fullText") or ""
            missing_msgs = [
                {"index": idx, "message": check.get("message")}
                for idx, check in enumerate(diag_checks)
                if not check.get("message") or check.get("message") not in full_text
            ]
            checks.append(
                (
                    "mechanics-all-messages-visible",
                    found and not missing_msgs,
                    f"未呈现 message={json.dumps(missing_msgs, ensure_ascii=False)[:500]}",
                )
            )

    failed = 0
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            failed += 1
    print(f"{len(checks) - failed} PASS / {failed} FAIL")
    print("RESULT: PASS" if failed == 0 and checks else "RESULT: FAIL")
    return 0 if failed == 0 and checks else 1


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="r14-1-ui-diagnosis.py")
    parser.add_argument("--web-dir", default=DEFAULT_WEB_DIR)
    parser.add_argument(
        "--plan",
        action="store_true",
        help="只打印回放计划，不启动 esbuild / Chrome",
    )
    parser.add_argument(
        "--mechanics",
        metavar="PROBE_JSON",
        help="对传入探测 JSON 的第一个 uiCapture.* 做通用机械自检（不作为证据）",
    )
    args = parser.parse_args(raw_argv)
    if args.plan and args.mechanics:
        parser.error("--plan 与 --mechanics 不能同时使用")
    if args.plan:
        return print_plan()
    web_dir = Path(args.web_dir)
    if args.mechanics:
        return run_mechanics(Path(args.mechanics), web_dir)
    return run_default(web_dir, raw_argv)


if __name__ == "__main__":
    sys.exit(main())
