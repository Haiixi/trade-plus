"""Render round-8 diagnosis snapshots with the real TradeDetail / ShadowOrdersPanel in offline Chrome.

Adapted from iterations/007/evidence/r7-1-review-ui-after.py: offline Chrome + esbuild +
real apps/web components, reading the NEW round-8 JSON (r8-1-trade-control-<stamp>.json)
and five round-8 cases:
  T1 RUNNING   manualWaiting
  T2 PAUSED    duringFreeze   (account FROZEN)
  T2 PAUSED    afterUnfreeze  (account ACTIVE, pauseReason ACCOUNT_FROZEN)
  T2 RUNNING   afterResume    (history kept, frozen shadow)
  T3 OFF       afterDisable

Diagnosis checks read the FULL rendered diagnosis text of the real TradeDetail (not just one
sentence), the LAST_REJECTION item, and the「最近拦截」flow item's first line.

Shadow-orders checks:
  * The captured shadowOrders response (GET /api/v1/trade-tasks/{id}/shadow-orders?page=0&size=20)
    is returned by the mocked fetch for each case's shadow-orders tab call.
  * TradeDetail only shows the shadow-orders tab for LIVE accounts (timeline accounts are PAPER).
    Both the PAPER view (tab absent) and a LIVE-forced view (tab clicked by its visible label) are
    probed and reported; the TradeDetail shadow table has no reason column, so reason-label
    assertions are evaluated on the real ShadowOrdersPanel (the component changed this round)
    rendered with the same captured rows and its reason cells read per row.

Toggle-button click checks:
  * Each of the five cases clicks the real TradeDetail switch button (关闭 / 恢复 / 开启) and
    asserts that the fixture's onToggleTask callback was invoked (dataset.clicked == 'yes').
  * window.confirm is replaced before render with a stub returning true; the call count is reported
    (TradeDetail itself does not call confirm; the real confirm/request lives in TradesPage).
  * Page-level scope: clicking in TradeDetail only verifies that onToggleTask is invoked. The real
    enable/disable HTTP request is issued by TradesPage.onToggleTask, not by TradeDetail.

Logs-tab checks:
  * The JSON keeps no per-snapshot logs under diagnoses; the only real log rows are task-level final
    logs at final[T1/T2/T3].logs (captured at timeline end). Those rows are returned by the mocked
    /logs tab call, the real TradeDetail「运行日志」tab is clicked by its visible label, and the
    rendered panel text is asserted to contain the SUSPENDED message (T2 cases) and, for afterResume,
    the RESUMED message「恢复交易运行」. No per-snapshot log rows are invented or filtered.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = [
    # (case_id, task_key, snapshot_key, expected_status, expected_enabled, expected_pause)
    ("T1-running-manualWaiting", "T1", "manualWaiting", "RUNNING", True, None),
    ("T2-paused-duringFreeze", "T2", "duringFreeze", "PAUSED", True, "ACCOUNT_FROZEN"),
    ("T2-paused-afterUnfreeze", "T2", "afterUnfreeze", "PAUSED", True, "ACCOUNT_FROZEN"),
    ("T2-running-afterResume", "T2", "afterResume", "RUNNING", True, None),
    ("T3-off-afterDisable", "T3", "afterDisable", "OFF", False, None),
]

LAST_REJECTION = {
    "manualWaiting": {
        "level": "说明",
        "message": "执行方式为人工确认，信号生成计划后等待人工执行",
        "hint": None,
    },
    "duringFreeze": {
        "level": "注意",
        "message": "账户冻结，信号计划未自动执行：账户已冻结，未自动执行",
        "hint": "解冻账户后点「恢复」；冻结期间的信号不会补单",
    },
    "afterUnfreeze": {
        "level": "注意",
        "message": "账户冻结，信号计划未自动执行：账户已冻结，未自动执行",
        "hint": "账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单",
    },
    "afterResume": {
        "level": "注意",
        "message": "账户冻结，信号计划未自动执行：账户已冻结，未自动执行",
        "hint": "查看「运行日志」页签了解详情",
    },
}


def latest_result_json() -> Path:
    files = sorted(HERE.glob("r10-1-trade-control-*.json"))
    if not files:
        raise SystemExit(f"[FATAL] 找不到结果 JSON：{HERE}/r10-1-trade-control-*.json")
    return files[-1]


def shadow_orders_for_panel(captured: dict) -> dict:
    """Map captured trade-task shadow rows to ShadowOrderList for the pure ShadowOrdersPanel."""
    items = []
    for row in captured.get("items") or []:
        items.append({
            "publicId": row.get("publicId"),
            "signalId": None,
            "planId": None,
            "instrumentId": row.get("instrumentId"),
            "barInterval": row.get("interval"),
            "period": "INTRADAY",
            "side": row.get("side"),
            "entryPrice": row.get("entryPrice"),
            "stopPrice": row.get("stopPrice"),
            "targetPrice": row.get("targetPrice"),
            "quantity": row.get("quantity"),
            "notional": row.get("notional"),
            "reason": row.get("reason"),
            "reasonDetail": row.get("reasonDetail"),
            "status": row.get("status"),
            "openedAt": row.get("openedAt"),
            "closePrice": None,
            "closedAt": row.get("closedAt"),
            "closeReason": row.get("closeReason"),
            "pnl": row.get("pnl"),
            "returnPct": row.get("returnPct"),
        })
    n = len(items)
    return {
        "items": items,
        "page": 0,
        "size": 20,
        "total": n,
        "summary": {
            "open": n,
            "closed": 0,
            "wins": 0,
            "losses": 0,
            "winRate": None,
            "totalPnl": None,
            "avgReturnPct": None,
        },
    }


def build_entry(data: dict) -> tuple[str, dict[str, dict]]:
    snapshots: dict[str, dict] = {}
    expectations: dict[str, dict] = {}
    panels: dict[str, dict] = {}
    for case_id, task_key, snap_key, exp_status, exp_enabled, exp_pause in CASES:
        diagnosis = data["diagnoses"][snap_key]
        final_entry = data["final"][task_key]
        task_detail = final_entry["detail"]
        task_logs = final_entry.get("logs") or []
        trade_view = diagnosis.get("tradeView") or {}
        view = dict(task_detail)
        view["status"] = trade_view.get("status", exp_status)
        view["enabled"] = trade_view.get("enabled", exp_enabled)
        view["pauseReason"] = trade_view.get("pauseReason", exp_pause)
        if trade_view.get("accountStatus") is not None:
            view["accountStatus"] = trade_view["accountStatus"]
        shadow_orders = diagnosis.get("shadowOrders") or {"items": [], "page": 0, "size": 20, "total": 0}
        diag_payload = {
            "status": diagnosis.get("status"),
            "checks": diagnosis.get("checks"),
            "recentFlow": diagnosis.get("recentFlow"),
        }
        snapshots[case_id] = {
            "view": view,
            "diagnosis": diag_payload,
            "shadowOrders": {
                "items": shadow_orders.get("items") or [],
                "page": shadow_orders.get("page", 0),
                "size": shadow_orders.get("size", 20),
                "total": shadow_orders.get("total", 0),
            },
            # No per-snapshot logs exist in diagnoses; use the real task-level final logs from
            # final[<taskKey>].logs (captured at timeline end) and disclose this in the output.
            "logs": task_logs,
            "expect": {
                "status": exp_status,
                "enabled": exp_enabled,
                "pauseReason": exp_pause,
                "taskKey": task_key,
                "snapshotKey": snap_key,
            },
        }
        panels[case_id] = shadow_orders_for_panel(shadow_orders)
        expectations[case_id] = snapshots[case_id]["expect"]
    entry = """
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { TradeDetail } from './src/features/trades/components/TradeDetail';
import { ShadowOrdersPanel } from './src/features/position/components/ShadowOrdersPanel';

const snapshots = SNAPSHOTS;
const panels = PANELS;

window.__confirmCalls = 0;
window.__confirmCallsByCase = {};
window.__activeCase = null;
window.confirm = () => {
    window.__confirmCalls += 1;
    if (window.__activeCase) {
        window.__confirmCallsByCase[window.__activeCase] = (window.__confirmCallsByCase[window.__activeCase] || 0) + 1;
    }
    return true;
};

window.fetch = async url => {
    const text = String(url);
    const match = text.match(/trade-tasks\\/([^/?]+)(?:\\/([a-z-]+))?/);
    if (!match) return Response.json({items:[],total:0,page:0,size:20});
    const rawKey = decodeURIComponent(match[1]);
    const tab = match[2];
    const live = rawKey.startsWith('live-');
    const key = live ? rawKey.slice(5) : rawKey;
    const entry = snapshots[key];
    if (!entry) return Response.json({items:[],total:0,page:0,size:20});
    if (!tab) {
        return Response.json(live ? {...entry.view, accountMode: 'LIVE'} : entry.view);
    }
    if (tab === 'diagnosis') return Response.json(entry.diagnosis);
    if (tab === 'shadow-orders') return Response.json(entry.shadowOrders);
    if (tab === 'logs') {
        const logs = entry.logs || [];
        return Response.json({items: logs, page: 0, size: 20, total: logs.length});
    }
    return Response.json({items:[],total:0,page:0,size:20});
};

const keys = Object.keys(snapshots);
createRoot(document.getElementById('root')).render(
  <MemoryRouter>
    <div id="cases">
      {keys.map(key => (
        <div key={key} id={'case-' + key} data-case={key}>
          <TradeDetail publicId={key} refreshToken={0} onBack={()=>{}}
            onToggleTask={()=>{document.getElementById('case-' + key).dataset.clicked='yes';}} />
        </div>
      ))}
    </div>
    <div id="livecases">
      {keys.map(key => (
        <div key={key} id={'live-' + key} data-case={key}>
          <TradeDetail publicId={'live-' + key} refreshToken={0} onBack={()=>{}}
            onToggleTask={()=>{document.getElementById('live-' + key).dataset.clicked='yes';}} />
        </div>
      ))}
    </div>
    <div id="panels">
      {keys.map(key => (
        <div key={key} id={'shadow-' + key} data-case={key}>
          <ShadowOrdersPanel data={panels[key]} loading={false} error={null} filter="ALL"
            page={0} onFilterChange={()=>{}} onPageChange={()=>{}} onRefresh={()=>{}} />
        </div>
      ))}
    </div>
  </MemoryRouter>
);

function extractDiagnosis(section) {
    const button = section.querySelector('[data-testid="trade-detail-switch"]');
    const diag = section.querySelector('[data-testid="trade-diagnosis"]');
    const head = diag ? diag.querySelector('.trade-diagnosis-head') : null;
    const items = diag ? Array.from(diag.querySelectorAll('.trade-diagnosis-item')).map(li => {
        const level = li.querySelector('.trade-diagnosis-level')?.innerText?.trim() ?? null;
        const div = li.querySelector(':scope > div');
        const lines = div
            ? Array.from(div.children).map(el => el.innerText.trim()).filter(t => t.length > 0)
            : [];
        const nonTime = lines.filter(t => !/^\\d{4}\\/\\d{1,2}\\/\\d{1,2}/.test(t));
        return {level, message: nonTime[0] ?? null, hint: nonTime[1] ?? null};
    }) : [];
    const flow = diag ? Array.from(diag.querySelectorAll('.trade-diagnosis-flow-list > li')).map(li => {
        const label = li.querySelector('.trade-diagnosis-flow-label')?.innerText?.trim() ?? null;
        const div = li.querySelector(':scope > div');
        const firstLine = div && div.firstElementChild ? div.firstElementChild.innerText.trim() : null;
        return {label, firstLine};
    }) : [];
    const tabs = Array.from(section.querySelectorAll('[role="tab"]')).map(b => b.innerText.trim());
    return {
        button: button ? button.innerText.trim() : null,
        clicked: section.dataset.clicked ?? null,
        diagnosisHeader: head ? head.innerText.replace(/\\s+/g, ' ').trim() : null,
        diagnosisItems: items,
        flow,
        tabs,
        hasDiagnosis: !!diag,
        diagnosisText: diag ? diag.innerText : null,
        fullText: section.innerText,
    };
}

function extractPanel(section) {
    const rows = Array.from(section.querySelectorAll('tbody tr')).map(tr =>
        Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim()));
    const headers = Array.from(section.querySelectorAll('thead th')).map(th => th.innerText.trim());
    return {
        headers,
        rows,
        reasonCells: rows.map(cells => cells[8] ?? null),
        sectionText: section.innerText,
    };
}

function extractTabPanel(section) {
    const panel = section.querySelector('.trade-tab-panel');
    const rows = panel ? Array.from(panel.querySelectorAll('tbody tr')).map(tr =>
        Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim())) : [];
    const headers = panel ? Array.from(panel.querySelectorAll('thead th')).map(th => th.innerText.trim()) : [];
    return {
        panelText: panel ? panel.innerText : null,
        headers,
        rows,
        rowsCount: rows.length,
    };
}

setTimeout(() => {
    const out = {cases: [], livecases: [], panels: []};
    for (const key of keys) {
        const section = document.getElementById('case-' + key);
        const data = extractDiagnosis(section);
        data.clickedBefore = data.clicked;
        data.case = key;
        data.hasShadowTab = data.tabs.includes('影子订单');
        const button = section.querySelector('[data-testid="trade-detail-switch"]');
        data.buttonDisabled = button ? !!button.disabled : null;
        data.clickAttempted = false;
        if (button && !button.disabled) {
            window.__activeCase = key;
            button.click();
            data.clickAttempted = true;
            window.__activeCase = null;
        }
        const tabs = Array.from(section.querySelectorAll('[role="tab"]'));
        const logTab = tabs.find(b => b.innerText.trim() === '运行日志') || null;
        data.logTabFound = logTab ? 'yes' : 'no';
        if (logTab) logTab.click();
        out.cases.push(data);
    }
    for (const key of keys) {
        const section = document.getElementById('shadow-' + key);
        const data = extractPanel(section);
        data.case = key;
        out.panels.push(data);
    }
    for (const key of keys) {
        const section = document.getElementById('live-' + key);
        const tabs = Array.from(section.querySelectorAll('[role="tab"]'));
        const shadowTab = tabs.find(b => b.innerText.trim() === '影子订单') || null;
        if (shadowTab) shadowTab.click();
        section.dataset.shadowTabFound = shadowTab ? 'yes' : 'no';
    }
    setTimeout(() => {
        for (const key of keys) {
            const caseSection = document.getElementById('case-' + key);
            const entry = out.cases.find(c => c.case === key);
            if (entry) {
                entry.clicked = caseSection.dataset.clicked ?? null;
                entry.confirmCalls = window.__confirmCallsByCase[key] || 0;
                const logPanel = extractTabPanel(caseSection);
                entry.logPanelText = logPanel.panelText;
                entry.logHeaders = logPanel.headers;
                entry.logRows = logPanel.rows;
                entry.logRowsCount = logPanel.rowsCount;
                const activePanel = caseSection.querySelector('.trade-tab-panel');
                entry.activeTabTestId = activePanel ? activePanel.getAttribute('data-testid') : null;
            }
            const liveSection = document.getElementById('live-' + key);
            const data = extractTabPanel(liveSection);
            data.case = key;
            data.shadowTabFound = liveSection.dataset.shadowTabFound ?? 'no';
            out.livecases.push(data);
        }
        out.confirmStub = {
            installed: true,
            returns: true,
            totalCalls: window.__confirmCalls,
            perCase: window.__confirmCallsByCase,
        };
        document.getElementById('result').textContent = JSON.stringify(out);
    }, 1200);
}, 1500);
""".replace("SNAPSHOTS", json.dumps(snapshots, ensure_ascii=False)).replace(
        "PANELS", json.dumps(panels, ensure_ascii=False)
    )
    return entry, expectations


class Result(HTMLParser):
    capture = False
    chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.capture = dict(attrs).get("id") == "result"

    def handle_data(self, data):
        if self.capture:
            self.chunks.append(data)


def find_rej(items: list[dict], message: str | None) -> dict:
    if message is None:
        return {}
    for item in items:
        if item.get("message") == message:
            return item
    for item in items:
        if message in str(item.get("message") or ""):
            return item
    return {}


def flow_item(flow: list[dict], label: str) -> dict:
    for item in flow:
        if item.get("label") == label:
            return item
    return {}


def main() -> int:
    json_path = Path(sys.argv[1]) if len(sys.argv) > 1 else latest_result_json()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    entry, expectations = build_entry(data)
    import datetime, os
    print(f"UTC_START={datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print(f"COMMAND=python3 -B {Path(__file__).resolve()}")
    print(f"CWD={os.getcwd()}")
    print(f"JSON={json_path}")
    print("SCOPE_NOTE=页面层「恢复」验证范围：TradeDetail 点击切换按钮只验证 onToggleTask 回调被触发；"
          "真正的 enable/disable 请求由列表页 TradesPage.onToggleTask 发出，不在 TradeDetail 中；"
          "不声称页面点击完成了恢复。")
    print("LOGS_SOURCE_NOTE=日志页签数据依据：JSON diagnoses 各快照无 logs 字段；使用 "
          "final[<taskKey>].logs（任务级最终日志，时间线结束时保存的真实行），未按快照裁剪、未编造。")
    checks: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory(prefix="r10-ui-", dir=HERE) as tmp:
        root = Path(tmp)
        subprocess.run(
            [
                "node_modules/.bin/esbuild", "--bundle", "--loader=tsx", "--jsx=automatic",
                "--define:import.meta.env={}", '--define:process.env.NODE_ENV="production"',
                "--outfile=" + str(root / "app.js"),
            ],
            cwd="apps/web", input=entry, text=True, check=True,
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
                "--virtual-time-budget=8000", "--dump-dom", page.as_uri(),
            ],
            text=True, capture_output=True, check=True, timeout=40,
        )
    parser = Result()
    parser.chunks = []
    parser.feed(run.stdout)
    raw = "".join(parser.chunks).strip()
    if not raw:
        print("[FAIL] 渲染输出为空（未捕获 #result 文本）")
        print(run.stdout[:2000])
        return 1
    payload = json.loads(raw)
    rows = payload["cases"]
    panels = payload["panels"]
    livecases = payload["livecases"]
    if len(rows) != len(CASES):
        print(f"[FAIL] 病例数量不符：expected={len(CASES)} actual={len(rows)}")
        return 1

    for row in rows:
        key = row["case"]
        exp = expectations[key]
        snap_key = exp["snapshotKey"]
        diag_text = row.get("diagnosisText") or ""
        full_text = row.get("fullText") or ""
        items = row.get("diagnosisItems") or []
        flow = row.get("flow") or []
        expected_lr = LAST_REJECTION.get(snap_key)
        rej = find_rej(items, expected_lr["message"]) if expected_lr else {}
        shadow_flow = flow_item(flow, "最近拦截")
        print(f"[case] {key} task={exp['taskKey']} snapshot={snap_key}")
        print(f"  button={row.get('button')!r} buttonDisabled={row.get('buttonDisabled')!r} "
              f"clickAttempted={row.get('clickAttempted')!r} clickedBefore={row.get('clickedBefore')!r} "
              f"clicked={row.get('clicked')!r} confirmCalls={row.get('confirmCalls')!r}")
        print(f"  diagnosisHeader={row.get('diagnosisHeader')!r}")
        print(f"  tabs={json.dumps(row.get('tabs'), ensure_ascii=False)}")
        print(f"  LAST_REJECTION rendered: {json.dumps(rej, ensure_ascii=False)}")
        print(f"  flow[最近拦截]: {json.dumps(shadow_flow, ensure_ascii=False)}")
        if snap_key == "manualWaiting":
            checks.append((key + ":button", row.get("button") == "关闭", "按钮=关闭"))
            checks.append((key + ":full-manual-text", "等待人工确认" in diag_text and "等待人工确认" in full_text,
                           "完整诊断文本与组件文本含「等待人工确认」"))
            checks.append((key + ":last-rejection", rej.get("level") == "说明"
                           and rej.get("message") == "执行方式为人工确认，信号生成计划后等待人工执行",
                           "LAST_REJECTION=说明/执行方式为人工确认，信号生成计划后等待人工执行"))
            checks.append((key + ":flow-first-line", shadow_flow.get("firstLine") == "等待人工确认",
                           "「最近拦截」首行=等待人工确认"))
            checks.append((key + ":no-freeze", "账户冻结" not in diag_text and "账户冻结" not in full_text,
                           "页面与诊断文本不含「账户冻结」"))
        elif snap_key in ("duringFreeze", "afterUnfreeze"):
            hint = str(rej.get("hint") or "")
            checks.append((key + ":button", row.get("button") == "恢复", "按钮=恢复"))
            checks.append((key + ":no-manual-text",
                           "等待人工确认" not in diag_text and "等待人工确认" not in full_text
                           and "执行方式为人工确认" not in diag_text and "执行方式为人工确认" not in full_text,
                           "完整诊断文本与组件文本不含「等待人工确认」/「执行方式为人工确认」"))
            checks.append((key + ":flow-first-line", shadow_flow.get("firstLine") == "账户冻结",
                           "「最近拦截」首行=账户冻结"))
            checks.append((key + ":last-rejection", rej.get("level") == "注意"
                           and rej.get("message") == "账户冻结，信号计划未自动执行：账户已冻结，未自动执行",
                           "LAST_REJECTION=注意/账户冻结，信号计划未自动执行：账户已冻结，未自动执行"))
            if snap_key == "duringFreeze":
                hint_ok = hint.startswith("解冻账户后点「恢复」") and hint == "解冻账户后点「恢复」；冻结期间的信号不会补单"
                hint_text = "冻结期提示=解冻账户后点「恢复」；冻结期间的信号不会补单"
            else:
                hint_ok = hint.startswith("账户已解冻，点「恢复」") and hint == "账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单"
                hint_text = "解冻后提示=账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单"
            checks.append((key + ":hint-exact", hint_ok, hint_text))
            checks.append((key + ":flow-detail", "账户已冻结，未自动执行" in diag_text,
                           "诊断文本含「账户已冻结，未自动执行」"))
        elif snap_key == "afterResume":
            checks.append((key + ":button", row.get("button") == "关闭", "按钮=关闭"))
            checks.append((key + ":history-kept", "账户冻结，信号计划未自动执行" in diag_text
                           and "账户冻结，信号计划未自动执行" in full_text,
                           "完整文本保留「账户冻结，信号计划未自动执行」"))
            checks.append((key + ":flow-first-line", shadow_flow.get("firstLine") == "账户冻结",
                           "「最近拦截」首行=账户冻结"))
            checks.append((key + ":no-manual", "等待人工确认" not in diag_text and "等待人工确认" not in full_text,
                           "完整文本不含「等待人工确认」"))
            checks.append((key + ":last-rejection", rej.get("level") == "注意"
                           and rej.get("message") == "账户冻结，信号计划未自动执行：账户已冻结，未自动执行",
                           "LAST_REJECTION=注意/账户冻结，信号计划未自动执行：账户已冻结，未自动执行"))
        else:  # afterDisable
            checks.append((key + ":button", row.get("button") == "开启", "按钮=开启（T3 OFF）"))
            checks.append((key + ":blocked-wording", "阻断" in diag_text and "交易未开启" in diag_text,
                           "诊断含「阻断」/「交易未开启」"))
            checks.append((key + ":no-manual-or-freeze",
                           "等待人工确认" not in diag_text
                           and "执行方式为人工确认" not in diag_text and "账户冻结" not in diag_text
                           and "等待人工确认" not in full_text and "账户冻结" not in full_text,
                           "页面与诊断文本不含人工/冻结文案"))

    # ---- TradeDetail toggle-button click probe (onToggleTask callback) ----
    print()
    print("== TradeDetail 切换按钮点击（onToggleTask 回调） ==")
    print("说明：页面层只验证 TradeDetail 按钮点击触发了 onToggleTask 回调；真正的 enable/disable "
          "请求由列表页 TradesPage.onToggleTask 发出，不在 TradeDetail 中；不表示页面点击完成了恢复。")
    confirm_stub = payload.get("confirmStub") or {}
    print(f"CONFIRM_STUB={json.dumps(confirm_stub, ensure_ascii=False)}（window.confirm 已替换为返回 true 的 stub）")
    checks.append(( "confirm-stub-installed",
                    confirm_stub.get("installed") is True and confirm_stub.get("returns") is True,
                    "window.confirm 已替换为返回 true 的 stub；totalCalls="
                    f"{confirm_stub.get('totalCalls')} perCase={json.dumps(confirm_stub.get('perCase'), ensure_ascii=False)}"))
    for row in rows:
        key = row["case"]
        button = row.get("button")
        disabled = row.get("buttonDisabled")
        attempted = row.get("clickAttempted")
        clicked = row.get("clicked")
        confirm_calls = row.get("confirmCalls")
        print(f"[click] {key} button={button!r} disabled={disabled!r} clickAttempted={attempted!r} "
              f"clicked={clicked!r} confirmCalls={confirm_calls!r}")
        if disabled is True:
            click_detail = f"按钮「{button}」在页面上为禁用状态，未点击（不绕过），clicked={clicked!r}"
            click_ok = False
        else:
            click_ok = button is not None and disabled is False and attempted is True and clicked == "yes"
            click_detail = (f"按钮「{button}」未禁用，点击触发 onToggleTask 回调："
                            f"dataset.clicked={clicked!r} confirmCalls={confirm_calls!r}")
        checks.append((key + ":click-callback", click_ok, click_detail))
        if key == "T2-paused-afterUnfreeze":
            checks.append((key + ":resume-click",
                           button == "恢复" and disabled is False and attempted is True and clicked == "yes",
                           "重点场景（账户已解冻、交易仍暂停）：按钮=「恢复」，未禁用，点击触发 onToggleTask 回调"))

    # ---- TradeDetail logs-tab probe (real task-level final logs from final[<taskKey>].logs) ----
    print()
    print("== TradeDetail「运行日志」页签（真实组件，按可见标签点击；数据=final[<taskKey>].logs 任务级最终日志） ==")
    print("说明：diagnoses 各快照无 logs 字段；JSON 仅保存 final[T1/T2/T3].logs（时间线结束时抓取的任务级最终日志）。"
          "回放将这些真实行返回给 GET /logs 页签请求，不按快照裁剪、不编造。")
    for row in rows:
        key = row["case"]
        exp = expectations[key]
        task_key = exp["taskKey"]
        snap_key = exp["snapshotKey"]
        final_logs = data["final"][task_key].get("logs") or []
        log_text = row.get("logPanelText") or ""
        log_rows = row.get("logRows") or []
        print(f"[logs] {key} source=final[{task_key}].logs rowsInJson={len(final_logs)} "
              f"logTabFound={row.get('logTabFound')!r} activeTabTestId={row.get('activeTabTestId')!r} "
              f"renderedRows={row.get('logRowsCount')!r} headers={json.dumps(row.get('logHeaders'), ensure_ascii=False)}")
        print(f"  logPanelText={json.dumps(log_text[:900], ensure_ascii=False)}")
        checks.append((key + ":log-tab-opened",
                       row.get("logTabFound") == "yes" and row.get("activeTabTestId") == "trade-tab-logs",
                       f"点击「运行日志」页签后激活面板 data-testid={row.get('activeTabTestId')!r}"))
        checks.append((key + ":log-rows",
                       len(final_logs) > 0 and row.get("logRowsCount") == len(final_logs)
                       and len(log_rows) == len(final_logs),
                       f"渲染日志行数={row.get('logRowsCount')} 与 JSON final[{task_key}].logs 行数={len(final_logs)} 一致"))
        if snap_key in ("duringFreeze", "afterUnfreeze", "afterResume"):
            checks.append((key + ":log-suspended",
                           "账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）" in log_text,
                           "运行日志渲染文字含「账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）」"))
        if snap_key == "afterResume":
            checks.append((key + ":log-resumed",
                           "恢复交易运行" in log_text,
                           "afterResume 运行日志渲染文字含「恢复交易运行」"))
        if key == "T1-running-manualWaiting":
            checks.append((key + ":log-anchor",
                           "关闭交易：订阅停用、执行模式复位，撤销未成交模拟挂单 0 笔" in log_text,
                           "T1 运行日志渲染 final[T1].logs 真实行（含「撤销未成交模拟挂单 0 笔」）"))
        if key == "T3-off-afterDisable":
            checks.append((key + ":log-anchor",
                           "关闭交易：订阅停用、执行模式复位，撤销未成交模拟挂单 1 笔" in log_text,
                           "T3 运行日志渲染 final[T3].logs 真实行（含「撤销未成交模拟挂单 1 笔」）"))

    # ---- TradeDetail shadow-orders tab probe (PAPER snapshots hide the tab; LIVE-forced clicks it) ----
    print()
    print("== TradeDetail「影子订单」页签探测 ==")
    live_by_case = {row["case"]: row for row in livecases}
    for row in rows:
        key = row["case"]
        snapshot = data["diagnoses"][expectations[key]["snapshotKey"]]
        captured = snapshot.get("shadowOrders") or {"items": [], "total": 0}
        items = captured.get("items") or []
        print(f"[tab] {key} accountMode={data['final'][expectations[key]['taskKey']]['detail'].get('accountMode')!r} "
              f"paperHasShadowTab={row.get('hasShadowTab')} capturedShadowRows={len(items)}")
        # PAPER view: the shadow-orders tab is liveOnly -> hidden. Record this fact as a check of
        # the real component behavior (tab absent when accountMode != LIVE).
        checks.append((key + ":paper-shadow-tab-hidden", row.get("hasShadowTab") is False,
                       "PAPER 账户下 TradeDetail 的「影子订单」页签不可见（liveOnly）"))
        live = live_by_case.get(key) or {}
        print(f"  liveForcedShadowTabFound={live.get('shadowTabFound')!r} headers={json.dumps(live.get('headers'), ensure_ascii=False)} "
              f"rows={live.get('rowsCount')} panelText={json.dumps((live.get('panelText') or '')[:300], ensure_ascii=False)}")
        if items:
            checks.append((key + ":trade-tab-rows", live.get("rowsCount") == len(items),
                           f"LIVE 强制视图页签表格行数={len(items)}"))
        else:
            checks.append((key + ":trade-tab-empty",
                           live.get("rowsCount") == 0 and "暂无记录" in (live.get("panelText") or ""),
                           "空影子列表：页签显示空状态「暂无记录」"))

    # ---- ShadowOrdersPanel reason-cell checks (the component with the new shadowReasonLabel) ----
    print()
    print("== ShadowOrdersPanel 影子原因列（真实组件，输入=各时点捕获的影子列表） ==")
    panel_by_case = {row["case"]: row for row in panels}
    for row in rows:
        key = row["case"]
        panel = panel_by_case.get(key) or {}
        reason_cells = panel.get("reasonCells") or []
        section_text = panel.get("sectionText") or ""
        snapshot = data["diagnoses"][expectations[key]["snapshotKey"]]
        captured = snapshot.get("shadowOrders") or {"items": [], "total": 0}
        items = captured.get("items") or []
        print(f"[panel] {key} rows={len(panel.get('rows') or [])} reasonCells={json.dumps(reason_cells, ensure_ascii=False)}")
        if items:
            checks.append((key + ":panel-rows", len(panel.get("rows") or []) == len(items),
                           f"ShadowOrdersPanel 行数={len(items)}"))
        else:
            checks.append((key + ":panel-empty", "暂无影子订单" in section_text,
                           "空影子列表：ShadowOrdersPanel 显示空状态「暂无影子订单」"))
        if key == "T1-running-manualWaiting":
            checks.append((key + ":panel-manual", all("等待人工确认" in (c or "") for c in reason_cells)
                           and len(reason_cells) >= 1 and len(reason_cells) == len(items),
                           "T1 原因列全部为「等待人工确认」"))
            checks.append((key + ":panel-no-freeze", "账户冻结" not in section_text,
                           "T1 面板不含「账户冻结」"))
        elif key.startswith("T2-"):
            checks.append((key + ":panel-frozen", all("账户冻结" in (c or "") for c in reason_cells)
                           and len(reason_cells) >= 1 and len(reason_cells) == len(items),
                           "T2 原因列全部为「账户冻结」"))
            checks.append((key + ":panel-no-manual", "等待人工确认" not in section_text,
                           "T2 面板不含「等待人工确认」"))

    print()
    failed = 0
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            failed += 1
    print(f"{len(checks) - failed} PASS / {failed} FAIL")
    print("RESULT: PASS" if failed == 0 and bool(rows) else "RESULT: FAIL")
    return 0 if failed == 0 and bool(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
