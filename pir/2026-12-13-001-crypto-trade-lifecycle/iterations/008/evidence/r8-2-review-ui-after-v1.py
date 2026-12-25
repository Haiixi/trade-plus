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
    files = sorted(HERE.glob("r8-1-trade-control-*.json"))
    if not files:
        raise SystemExit(f"[FATAL] 找不到结果 JSON：{HERE}/r8-1-trade-control-*.json")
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
        task_detail = data["final"][task_key]["detail"]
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
        const button = section.querySelector('[data-testid="trade-detail-switch"]');
        button?.click();
        data.case = key;
        data.hasShadowTab = data.tabs.includes('影子订单');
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
            const section = document.getElementById('live-' + key);
            const data = extractTabPanel(section);
            data.case = key;
            data.shadowTabFound = section.dataset.shadowTabFound ?? 'no';
            out.livecases.push(data);
        }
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
    checks: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory(prefix="r8-ui-", dir=HERE) as tmp:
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
        print(f"  button={row.get('button')!r} clicked={row.get('clicked')!r}")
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
