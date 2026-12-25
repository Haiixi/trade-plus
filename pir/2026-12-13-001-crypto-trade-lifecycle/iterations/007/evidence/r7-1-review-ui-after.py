"""Render round-7 diagnosis snapshots with the real TradeDetail in offline Chrome.

Adapted from iterations/006/evidence/review-ui.py: offline Chrome + esbuild + real
apps/web TradeDetail, but reading the NEW round-7 JSON (r7-1-trade-control-<stamp>.json)
and four round-7 cases:
  T1 RUNNING   manualWaiting
  T2 PAUSED    duringFreeze   (account FROZEN)
  T2 PAUSED    afterUnfreeze  (account ACTIVE, pauseReason ACCOUNT_FROZEN)
  T3 OFF       afterDisable
Prints per case: button text, diagnosis header, and the LAST_REJECTION check as
rendered (level, message, hint), plus explicit PASS/FAIL expectations.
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
    ("T3-off-afterDisable", "T3", "afterDisable", "OFF", False, None),
]


def latest_result_json() -> Path:
    files = sorted(HERE.glob("r7-1-trade-control-*.json"))
    if not files:
        raise SystemExit(f"[FATAL] 找不到结果 JSON：{HERE}/r7-1-trade-control-*.json")
    return files[-1]


def build_entry(data: dict, json_path: Path) -> tuple[str, dict[str, dict]]:
    snapshots: dict[str, dict] = {}
    expectations: dict[str, dict] = {}
    for case_id, task_key, snap_key, exp_status, exp_enabled, exp_pause in CASES:
        diagnosis = data["diagnoses"][snap_key]
        task_detail = data["final"][task_key]["detail"]
        trade_view = diagnosis.get("tradeView") or {}
        view = dict(task_detail)
        # Page replay: force view fields recorded with the snapshot (status/enabled/pauseReason/accountStatus).
        view["status"] = trade_view.get("status", exp_status)
        view["enabled"] = trade_view.get("enabled", exp_enabled)
        view["pauseReason"] = trade_view.get("pauseReason", exp_pause)
        if trade_view.get("accountStatus") is not None:
            view["accountStatus"] = trade_view["accountStatus"]
        last_rej = next(
            (c for c in (diagnosis.get("checks") or []) if isinstance(c, dict) and c.get("code") == "LAST_REJECTION"),
            {},
        )
        # Keep only standard diagnosis fields for the mocked endpoint.
        diag_payload = {
            "status": diagnosis.get("status"),
            "checks": diagnosis.get("checks"),
            "recentFlow": diagnosis.get("recentFlow"),
        }
        snapshots[case_id] = {
            "view": view,
            "diagnosis": diag_payload,
            "lastRejection": {
                "level": last_rej.get("level"),
                "message": last_rej.get("message"),
                "hint": last_rej.get("hint"),
            },
            "expect": {
                "status": exp_status,
                "enabled": exp_enabled,
                "pauseReason": exp_pause,
                "taskKey": task_key,
                "snapshotKey": snap_key,
            },
        }
        expectations[case_id] = snapshots[case_id]["expect"]
    entry = """
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { TradeDetail } from './src/features/trades/components/TradeDetail';
const snapshots = SNAPSHOTS;
window.fetch = async url => {
    const match = String(url).match(/trade-tasks\\/([^/?]+)(?:\\/([a-z-]+))?/);
    const key = match ? match[1] : '';
    const tab = match ? match[2] : undefined;
    const entry = snapshots[key];
    const value = !tab ? entry.view : tab === 'diagnosis' ? entry.diagnosis :
        {items:[],total:0,page:0,size:20};
    return Response.json(value);
};
createRoot(document.getElementById('root')).render(<MemoryRouter>
    {Object.keys(snapshots).map(key => <div key={key} id={key}>
        <TradeDetail publicId={key} refreshToken={0} onBack={()=>{}}
          onToggleTask={()=>document.getElementById(key).dataset.clicked='yes'} />
    </div>)}
</MemoryRouter>);
setTimeout(() => {
    const out = Object.keys(snapshots).map(key => {
        const section = document.getElementById(key);
        const button = section.querySelector('[data-testid="trade-detail-switch"]');
        const diag = section.querySelector('[data-testid="trade-diagnosis"]');
        const head = diag ? diag.querySelector('.trade-diagnosis-head') : null;
        const items = diag ? Array.from(diag.querySelectorAll('.trade-diagnosis-item')) : [];
        const expectedMsg = snapshots[key].lastRejection.message || '';
        const rejItem = items.find(li => li.innerText.includes(expectedMsg)) || null;
        let rejLevel = null, rejMessage = null, rejHint = null;
        if (rejItem) {
            rejLevel = rejItem.querySelector('.trade-diagnosis-level')?.innerText ?? null;
            const div = rejItem.querySelector(':scope > div');
            const lines = div ? Array.from(div.children).map(el => el.innerText).filter(t => t && t.trim()) : [];
            // First non-time line is message; any following non-time line is hint.
            rejMessage = lines.length > 0 ? lines[0].trim() : null;
            for (let i = 1; i < lines.length; i++) {
                const t = lines[i].trim();
                if (!/^\\d{4}\\/\\d{1,2}\\/\\d{1,2}/.test(t)) { rejHint = t; break; }
            }
        }
        button?.click();
        return JSON.stringify({
            case: key,
            clicked: section.dataset.clicked ?? null,
            button: button ? button.innerText.trim() : null,
            diagnosisHeader: head ? head.innerText.replace(/\\s+/g, ' ').trim() : null,
            lastRejection: { level: rejLevel, message: rejMessage, hint: rejHint },
            domHasLastRejection: !!rejItem,
            allDiagnosisText: diag ? diag.innerText : null,
        });
    }).join('\\n');
    document.getElementById('result').textContent = out;
}, 1500);
""".replace("SNAPSHOTS", json.dumps(snapshots, ensure_ascii=False))
    return entry, expectations


class Result(HTMLParser):
    capture = False
    chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.capture = dict(attrs).get("id") == "result"

    def handle_data(self, data):
        if self.capture:
            self.chunks.append(data)


def main() -> int:
    json_path = Path(sys.argv[1]) if len(sys.argv) > 1 else latest_result_json()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    entry, expectations = build_entry(data, json_path)
    print(f"JSON={json_path}")
    print(f"COMMAND=python3 -B {Path(__file__).resolve()}")
    checks: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory(prefix="r7-ui-", dir=HERE) as tmp:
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
                "--virtual-time-budget=4000", "--dump-dom", page.as_uri(),
            ],
            text=True, capture_output=True, check=True, timeout=25,
        )
    parser = Result()
    parser.chunks = []
    parser.feed(run.stdout)
    raw = "".join(parser.chunks).strip()
    if not raw:
        print("[FAIL] 渲染输出为空（未捕获 #result 文本）")
        print(run.stdout[:2000])
        return 1
    rows: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        rows.append(row)
        exp = expectations.get(row["case"], {})
        last = row.get("lastRejection") or {}
        text = row.get("allDiagnosisText") or ""
        print(f"[case] {row['case']} task={exp.get('taskKey')} snapshot={exp.get('snapshotKey')}")
        print(f"  button={row.get('button')!r} clicked={row.get('clicked')!r}")
        print(f"  diagnosisHeader={row.get('diagnosisHeader')!r}")
        print(
            "  LAST_REJECTION rendered: "
            f"level={last.get('level')!r} message={last.get('message')!r} hint={last.get('hint')!r}"
        )
        if row["case"] == "T1-running-manualWaiting":
            ok = (
                row.get("button") == "关闭"
                and "执行方式为人工确认，信号生成计划后等待人工执行" in str(last.get("message"))
                and last.get("level") == "说明"
            )
            checks.append((row["case"], ok, "按钮=关闭，LAST_REJECTION=说明/执行方式为人工确认…"))
            checks.append((
                row["case"] + ":dom-no-freeze-wording",
                "账户冻结，信号计划未自动执行" not in text,
                "T1 页面文本不含冻结说明",
            ))
        elif row["case"] in ("T2-paused-duringFreeze", "T2-paused-afterUnfreeze"):
            hint = str(last.get("hint") or "")
            msg = str(last.get("message") or "")
            ok = (
                row.get("button") == "恢复"
                and last.get("level") == "注意"
                and "账户冻结，信号计划未自动执行" in msg
                and "执行方式为人工确认" not in text
                and "恢复" in hint
            )
            if row["case"] == "T2-paused-duringFreeze":
                wording = "解冻" in hint and "冻结期间的信号不会补单" in hint
                expected_text = "冻结期提示词含“解冻”“恢复”"
            else:
                wording = "账户已解冻" in hint and "恢复" in hint
                expected_text = "解冻后提示词含“账户已解冻”“恢复”"
            checks.append((row["case"], ok, "按钮=恢复，LAST_REJECTION=注意/账户冻结文案，无人工确认文案"))
            checks.append((row["case"] + ":hint-wording", wording, expected_text))
            checks.append((
                row["case"] + ":hint-no-manual",
                "执行方式为人工确认" not in text,
                "页面文本不含“执行方式为人工确认”",
            ))
        else:  # T3 after disable
            ok = row.get("button") == "开启"
            checks.append((row["case"], ok, "按钮=开启（T3 OFF）"))
            checks.append((
                row["case"] + ":no-freeze-or-manual-wording",
                "账户冻结，信号计划未自动执行" not in text
                and "执行方式为人工确认" not in text,
                "T3 关闭后页面不含冻结/人工确认文案",
            ))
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
