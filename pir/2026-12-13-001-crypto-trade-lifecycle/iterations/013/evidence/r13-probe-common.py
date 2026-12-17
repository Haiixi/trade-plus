#!/usr/bin/env python3
"""PIR R13 隔离栈探测公共模块。

复用 `scripts/e2e/paper_lifecycle_check.py` 的 ApiClient / IngestClient / make_candle /
utc_now / floor_boundary / iso_z / mask_email / INDICATOR_SOURCE / STRATEGY_SOURCE_TEMPLATE /
snapshot / fetch_page / account_cash / find_subscriptions / poll_until，并提供：

  * ProbeReport：断言、SKIPPED、阶段记录与脱敏输出；
  * 业务对象创建（注册用户、账户、指标、策略、交易、开启、关闭）；
  * 诊断 checks 解析与按 code / level / 子串断言；
  * 只读 SQL（docker exec psql + BEGIN READ ONLY; ... ROLLBACK;）；
    R13-3 故障注入专用 `pg_privilege_exec`（仅允许 GRANT/REVOKE INSERT ON TABLE signals
    (TO|FROM) runtime_sandbox，供 revoke/restore 使用，不包只读事务）；
  * 状态采集（诊断全量、各页签 total 与条目、logs、cash、策略 error_count/last_error、
    进度行、max(open_time)）写入 JSON 的 stages；
  * UI 回放捕获 uiCapture（详情 + 诊断 + options + accounts + strategies + 各页签 + 列表）；
  * 账务核对（成交名义额/费用/现金/持仓/资金桶归属）；
  * finish()：写 `<脚本名>-<UTC>.json`、脱敏扫描、打印 `N PASS / M FAIL` 与最后一行
    `RESULT: PASS|FAIL`。

安全约束：只从环境变量读凭据；绝不打印/落盘 secret、token、DSN、密码；邮箱一律 mask_email。
"""

from __future__ import annotations

import json
import os
import re
import runpy
import secrets
import string
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

REPO = Path("/root/workspace/projects/trade-pulse")
HERE = Path(__file__).resolve().parent
HELPER = REPO / "scripts/e2e/paper_lifecycle_check.py"

# 隔离 PostgreSQL 容器不可变 ID（由 ownership.env 核对；禁止 down/restart，仅只读查询与
# R13-3 的 signals INSERT 权限临时开关）。
PG_CONTAINER_ID = "1f590221b9fa1fcfe7e94d66f2fbaa6b42b433157d923fa54cf906b7cec0a2c4"
PG_PSQL_BASE = [
    "docker", "exec", "-i", PG_CONTAINER_ID, "psql",
    "-U", "tradepulse", "-d", "tradepulse_e2e", "-X", "-q", "-tA", "-F", "\t",
    "-v", "ON_ERROR_STOP=1",
]

BAR = timedelta(minutes=5)
INTERVAL = "5m"
TASKS_PATH = "/api/v1/trade-tasks"
SIGNALS_PATH = "/api/v1/signals"
INDICATORS_PATH = "/api/v1/custom-indicators"
AMOUNT_TOLERANCE = Decimal("1e-6")

# ---- 复用 paper_lifecycle_check.py（不执行其 main） ----
_plc = runpy.run_path(str(HELPER), run_name="r13_plc_helpers")
ApiClient = _plc["ApiClient"]
IngestClient = _plc["IngestClient"]
make_candle = _plc["make_candle"]
utc_now = _plc["utc_now"]
floor_boundary = _plc["floor_boundary"]
iso_z = _plc["iso_z"]
mask_email = _plc["mask_email"]
INDICATOR_SOURCE = _plc["INDICATOR_SOURCE"]
STRATEGY_SOURCE_TEMPLATE = _plc["STRATEGY_SOURCE_TEMPLATE"]
snapshot = _plc["snapshot"]
fetch_page = _plc["fetch_page"]
account_cash = _plc["account_cash"]
find_subscriptions = _plc["find_subscriptions"]
poll_until = _plc["poll_until"]
as_decimal = _plc["as_decimal"]
parse_instant = _plc["parse_instant"]
same_instant = _plc["same_instant"]
RunFailure = _plc["RunFailure"]
HttpError = _plc["HttpError"]
EnvError = _plc["EnvError"]
DEFAULT_API_BASE = _plc["DEFAULT_API_BASE"]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def say(message: str) -> None:
    print(f"{iso_z(now_utc())} {message}", flush=True)


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------

_SECRET_VALUES: list[str] = []


def register_secrets_from_env() -> None:
    """把环境里的真实凭据值登记到脱敏表（只存在于内存，不输出）。"""
    global _SECRET_VALUES
    found: list[str] = []
    for name in ("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "TRADEPULSE_INTERNAL_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value and len(value) >= 4:
            found.append(value)
    dsn = os.environ.get("PG_DSN", "")
    for match in re.finditer(r"password=([^\s']+)", dsn):
        value = match.group(1)
        if value and len(value) >= 4:
            found.append(value)
    # 去重、长串优先替换
    _SECRET_VALUES = sorted(set(found), key=len, reverse=True)


register_secrets_from_env()


def sanitize_text(text: Any) -> str:
    if text is None:
        return ""
    out = str(text)
    for secret in _SECRET_VALUES:
        if secret and secret in out:
            out = out.replace(secret, "***")
    out = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._-]{8,}", r"\1***", out)
    out = re.sub(r"ot_[0-9a-fA-F]{16,}", "ot_***", out)
    out = re.sub(r"(?i)(password\s*=\s*)[^\s,'\"]+", r"\1***", out)
    out = re.sub(r"(?i)(PG_DSN\s*=\s*)[^\n]+", r"\1***", out)
    out = re.sub(r"(?i)(jdbc:postgresql://)[^/\s]*@", r"\1***@", out)

    def _mask(match: re.Match[str]) -> str:
        return str(mask_email(match.group(0)))

    out = re.sub(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", _mask, out)
    return out


def redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return sanitize_text(obj)
    if isinstance(obj, dict):
        return {str(k): redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v) for v in obj]
    if isinstance(obj, Decimal):
        return format(obj, "f")
    if isinstance(obj, (datetime,)):
        return iso_z(obj)
    return obj


def contains_raw_secret(text: str) -> list[str]:
    hits: list[str] = []
    for secret in _SECRET_VALUES:
        if secret and secret in text:
            hits.append("secret-value")
            break
    if re.search(r"(?i)password\s*=\s*(?!\*\*\*)[^\s,'\"]+", text):
        hits.append("password-assignment")
    if re.search(r"Bearer\s+[A-Za-z0-9._-]{8,}", text):
        hits.append("bearer-token")
    if re.search(r"ot_[0-9a-fA-F]{20,}", text):
        hits.append("order-token")
    return sorted(set(hits))


# ---------------------------------------------------------------------------
# 断言与报告
# ---------------------------------------------------------------------------


class ProbeReport:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.skips: list[dict[str, str]] = []
        self.started = utc_now()

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        entry = {"name": name, "ok": bool(ok), "detail": sanitize_text(detail)}
        self.checks.append(entry)
        suffix = f": {entry['detail']}" if entry["detail"] else ""
        say(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
        return bool(ok)

    def require(self, name: str, ok: bool, detail: str = "") -> None:
        if not self.check(name, ok, detail):
            raise RunFailure(f"{name}{': ' + sanitize_text(detail) if detail else ''}")

    def skip(self, name: str, reason: str = "") -> None:
        entry = {"name": name, "reason": sanitize_text(reason)}
        self.skips.append(entry)
        say(f"[SKIPPED] {name}" + (f": {entry['reason']}" if entry["reason"] else ""))

    def note(self, message: str) -> None:
        clean = sanitize_text(message)
        self.notes.append(clean)
        say(f"[NOTE] {clean}")

    def failed(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if not c["ok"]]

    def counts(self) -> tuple[int, int, int]:
        n_fail = len(self.failed())
        n_pass = len(self.checks) - n_fail
        return n_pass, n_fail, len(self.skips)


# ---------------------------------------------------------------------------
# HTTP / 业务对象
# ---------------------------------------------------------------------------


def require_env() -> tuple[str, str]:
    api_base = os.environ.get("API_BASE", DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise EnvError("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    register_secrets_from_env()
    return api_base, secret


def call_raw(api: Any, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
    try:
        return api.call(method, path, payload)
    except HttpError as exc:
        raw = getattr(exc, "body", "") or ""
        try:
            parsed: Any = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = {"raw": raw[:500]}
        return int(getattr(exc, "status", 0)), parsed
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": f"{type(exc).__name__}: {exc}"[:500]}


def body_text(body: Any, limit: int = 400) -> str:
    try:
        return sanitize_text(json.dumps(body, ensure_ascii=False))[:limit]
    except (TypeError, ValueError):
        return sanitize_text(body)[:limit]


def new_symbol() -> str:
    return "PIR" + "".join(
        secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)
    ) + "USDT"


def register_user(scenario: str, started: datetime) -> tuple[Any, dict[str, Any]]:
    api_base, _ = require_env()
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r13-{scenario.lower()}-{started.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R13-pass-" + secrets.token_hex(8)
    api = ApiClient(api_base)
    status, _ = api.register(email, password)
    info = {
        "emailMasked": mask_email(email),
        "registerStatus": status,
        "registered": status == 201,
    }
    return api, info


def create_account(api: Any, report: ProbeReport, label: str, name: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", "/api/v1/accounts", {
        "category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
        "name": name, "cash": "10000",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(
        f"{label} POST /api/v1/accounts 返回 201（PAPER/CRYPTO/BINANCE/cash=10000）",
        ok and body.get("status") == "ACTIVE" and body.get("mode") == "PAPER"
        and body.get("category") == "CRYPTO" and body.get("venue") == "BINANCE"
        and as_decimal(body.get("cash"), "cash") == Decimal("10000"),
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId', 'category', 'mode', 'venue', 'status', 'cash')} if isinstance(body, dict) else body, 300)}",
    )
    return body


def create_indicator(
    api: Any, report: ProbeReport, label: str, name: str, description: str
) -> dict[str, Any]:
    status, body = call_raw(api, "POST", INDICATORS_PATH, {
        "name": name, "description": description, "sourceText": INDICATOR_SOURCE,
    })
    ok = (
        status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE"
        and body.get("overlay") is True and int(body.get("warmup", -1)) == 3
        and bool(body.get("publicId"))
    )
    report.require(
        f"{label} POST /api/v1/custom-indicators 返回 201（ACTIVE/overlay/warmup=3）",
        ok,
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId', 'name', 'status', 'overlay', 'warmup', 'lastError')} if isinstance(body, dict) else body, 300)}",
    )
    return body


def create_strategy(
    api: Any, report: ProbeReport, label: str, name: str, indicator_name: str
) -> dict[str, Any]:
    source = STRATEGY_SOURCE_TEMPLATE.replace("__INDICATOR_NAME__", indicator_name)
    status, body = call_raw(api, "POST", "/api/v1/strategies", {
        "name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": source,
    })
    ok = status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE" and bool(body.get("publicId"))
    report.require(
        f"{label} POST /api/v1/strategies 返回 201（ACTIVE/publicId）",
        ok,
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId', 'status', 'name')} if isinstance(body, dict) else body, 300)}",
    )
    return body


def create_trade(
    api: Any, report: ProbeReport, label: str, account_id: str, strategy_id: str,
    instrument_id: str, name: str,
) -> dict[str, Any]:
    status, body = call_raw(api, "POST", TASKS_PATH, {
        "accountPublicId": account_id,
        "strategyPublicId": strategy_id,
        "instrumentId": instrument_id,
        "interval": INTERVAL,
        "amount": "1000",
        # 默认口径每单名义 = 桶×1%/7% ≈ 142.86，而桶内 SATELLITE 层上限 = 桶×0.8×30% = 240：同一交易第二张同向单
        # 必被既有风控 LAYER_CAP_EXCEEDED 拒绝（见 r13-1-attempt3-layer-cap.txt）。显式单笔风险 0.5% → 每单 ≈ 71.43，三单可容纳。
        "riskPct": "0.5",
        "executionMode": "AUTO",
        "name": name,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(
        f"{label} POST /api/v1/trade-tasks 返回 201（默认 OFF/enabled=false/AUTO）",
        ok and body.get("enabled") is False and body.get("status") == "OFF"
        and body.get("executionMode") == "AUTO",
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId', 'enabled', 'status', 'executionMode', 'riskPct')} if isinstance(body, dict) else body, 300)}",
    )
    return body


def enable_trade(api: Any, report: ProbeReport, label: str, task_id: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/enable", {})
    task = body.get("task") if isinstance(body, dict) else None
    ok = (
        status == 200 and isinstance(body, dict) and body.get("ok") is True
        and isinstance(task, dict) and task.get("status") == "RUNNING"
        and task.get("enabled") is True and bool(task.get("allocationPublicId"))
        and task.get("pauseReason") is None
    )
    report.require(
        f"{label} POST /enable 返回 200（ok=true、RUNNING、allocationPublicId 非空）",
        ok,
        f"status={status} body={body_text({'ok': body.get('ok') if isinstance(body, dict) else None, 'failures': body.get('failures') if isinstance(body, dict) else None, 'task': {k: task.get(k) for k in ('status', 'enabled', 'pauseReason', 'allocationPublicId')} if isinstance(task, dict) else None}, 400)}",
    )
    return task


def get_task(api: Any, task_id: str) -> dict[str, Any]:
    status, body = call_raw(api, "GET", f"{TASKS_PATH}/{task_id}")
    return body if status == 200 and isinstance(body, dict) else {}


def disable_trade(api: Any, report: ProbeReport, label: str, task_id: str) -> dict[str, Any]:
    before = get_task(api, task_id)
    if before.get("enabled") is False and before.get("status") == "OFF":
        after = before
        status = 200
    else:
        status, _ = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/disable", {"closePositions": False})
        after = get_task(api, task_id)
    report.check(
        f"{label} 关闭交易后 OFF/enabled=false",
        status == 200 and after.get("enabled") is False and after.get("status") == "OFF",
        f"status={status} after={after.get('status')}/{after.get('enabled')}/{after.get('pauseReason')}",
    )
    return after


def get_diagnosis_raw(api: Any, task_id: str) -> tuple[int, Any]:
    return call_raw(api, "GET", f"{TASKS_PATH}/{task_id}/diagnosis")


def get_diagnosis(api: Any, task_id: str) -> dict[str, Any]:
    status, body = get_diagnosis_raw(api, task_id)
    if status != 200 or not isinstance(body, dict):
        raise RunFailure(f"GET /diagnosis 失败：status={status} body={body_text(body, 200)}")
    return body


def get_page_raw(api: Any, task_id: str, tab: str, size: int = 50) -> tuple[int, Any]:
    return call_raw(api, "GET", f"{TASKS_PATH}/{task_id}/{tab}?page=0&size={size}")


def get_logs(api: Any, task_id: str, size: int = 100) -> dict[str, Any]:
    status, body = call_raw(api, "GET", f"{TASKS_PATH}/{task_id}/logs?page=0&size={size}")
    if status != 200 or not isinstance(body, dict):
        return {"total": 0, "items": [], "httpStatus": status}
    items = [i for i in (body.get("items") or []) if isinstance(i, dict)]
    return {"total": int(body.get("total") or len(items)), "items": items, "httpStatus": status}


def find_subscription(api: Any, strategy_id: str, instrument_id: str) -> dict[str, Any]:
    subs = find_subscriptions(api, strategy_id, instrument_id, INTERVAL)
    if len(subs) != 1:
        raise RunFailure(f"订阅定位失败：matches={len(subs)} strategy={strategy_id} instrument={instrument_id}")
    return subs[0]


# ---------------------------------------------------------------------------
# 诊断 checks 断言
# ---------------------------------------------------------------------------


def diagnosis_checks(diag: Any) -> list[dict[str, Any]]:
    if not isinstance(diag, dict):
        return []
    out: list[dict[str, Any]] = []
    for check in diag.get("checks") or []:
        if not isinstance(check, dict):
            continue
        out.append({
            "code": check.get("code"),
            "level": check.get("level"),
            "message": check.get("message"),
            "hint": check.get("hint"),
            "at": check.get("at"),
        })
    return out


def _check_matches(
    check: dict[str, Any], code: str, level: str | None,
    message_contains: tuple[str, ...], message_excludes: tuple[str, ...],
    hint_contains: tuple[str, ...],
) -> bool:
    if check.get("code") != code:
        return False
    if level is not None and check.get("level") != level:
        return False
    message = str(check.get("message") or "")
    hint = str(check.get("hint") or "")
    if any(token not in message for token in message_contains):
        return False
    if any(token in message for token in message_excludes):
        return False
    if any(token not in hint for token in hint_contains):
        return False
    return True


def require_check(
    report: ProbeReport, name: str, diag: Any, code: str, level: str | None = None,
    message_contains: tuple[str, ...] = (), message_excludes: tuple[str, ...] = (),
    hint_contains: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    checks = diagnosis_checks(diag)
    same_code = [c for c in checks if c.get("code") == code]
    found = next(
        (c for c in same_code
         if _check_matches(c, code, level, message_contains, message_excludes, hint_contains)),
        None,
    )
    report.check(
        name,
        found is not None,
        f"期望 code={code} level={level} message含{list(message_contains)} message不含{list(message_excludes)} hint含{list(hint_contains)}；"
        f"实际同 code={body_text(same_code, 600) if same_code else '无'}；全部 checks={body_text([{'code': c['code'], 'level': c['level'], 'message': c['message']} for c in checks], 700)}",
    )
    return found


def forbid_check(
    report: ProbeReport, name: str, diag: Any, code: str,
    message_contains: str | None = None, level: str | None = None,
) -> bool:
    checks = diagnosis_checks(diag)
    matched = [
        c for c in checks
        if c.get("code") == code
        and (level is None or c.get("level") == level)
        and (message_contains is None or message_contains in str(c.get("message") or ""))
    ]
    report.check(
        name,
        not matched,
        f"不应出现 code={code} level={level} message含={message_contains!r}；实际={body_text(matched, 500) if matched else '未出现'}",
    )
    return not matched


def find_error_check(diag: Any, code: str, level: str | None,
                     contains: tuple[str, ...]) -> dict[str, Any] | None:
    for check in diagnosis_checks(diag):
        if _check_matches(check, code, level, contains, (), ()):
            return check
    return None


# ---------------------------------------------------------------------------
# 只读 SQL（docker exec psql；只读事务只读查询）
# ---------------------------------------------------------------------------


def sql_literal(value: Any) -> str:
    text = str(value)
    if "\x00" in text:
        raise RunFailure("SQL 字面量含 NUL")
    return "'" + text.replace("'", "''") + "'"


def _assert_single_statement(sql: str) -> str:
    body = sql.strip()
    if not body:
        raise RunFailure("空 SQL")
    if not re.search(r";\s*$", body) or re.search(r";\s*\S", body):
        raise RunFailure("只读 SQL 仅允许单条语句（末尾分号）")
    return body


def _psql(stdin_text: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        PG_PSQL_BASE,
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def pg_readonly_lines(sql: str, timeout: int = 30) -> list[str]:
    """单条只读查询：BEGIN READ ONLY; <sql> ROLLBACK; 返回非空数据行（-tA）。"""
    statement = _assert_single_statement(sql)
    script = "BEGIN READ ONLY;\n" + statement + "\nROLLBACK;\n"
    proc = _psql(script, timeout=timeout)
    if proc.returncode != 0:
        raise RunFailure(f"只读 SQL 失败（rc={proc.returncode}）：{sanitize_text(proc.stderr.strip())[:300]}")
    return [line for line in proc.stdout.splitlines() if line.strip() != ""]


def pg_readonly_rows(sql: str, columns: tuple[str, ...], timeout: int = 30) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in pg_readonly_lines(sql, timeout=timeout):
        parts = line.split("\t")
        rows.append({col: (parts[i] if i < len(parts) else "") for i, col in enumerate(columns)})
    return rows


def pg_readonly_scalar(sql: str, timeout: int = 30) -> str:
    rows = pg_readonly_lines(sql, timeout=timeout)
    return rows[0] if rows else ""


def db_strategy_state(strategy_public_id: str) -> dict[str, str]:
    safe = sql_literal(strategy_public_id)
    rows = pg_readonly_rows(
        "select status, error_count::text, "
        "replace(replace(coalesce(last_error, ''), E'\\n', ' '), E'\\t', ' ') "
        f"from strategies where public_id = {safe}::uuid;",
        ("status", "errorCount", "lastError"),
    )
    return rows[0] if rows else {}


def db_cursor_rows(instrument_id: str) -> list[dict[str, str]]:
    name = f"strategy_runner:{instrument_id}:{INTERVAL}"
    safe = sql_literal(name)
    return pg_readonly_rows(
        "select name, last_id::text, "
        "coalesce(to_char(updated_at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), '') "
        f"from execution_task_cursors where name = {safe};",
        ("name", "lastId", "updatedAt"),
    )


def db_cursor_row(instrument_id: str) -> dict[str, str]:
    rows = db_cursor_rows(instrument_id)
    return rows[0] if rows else {}


def db_max_candle_open(instrument_id: str) -> str:
    safe = sql_literal(instrument_id)
    return pg_readonly_scalar(
        "select coalesce(to_char(max(open_time) at time zone 'UTC', "
        "'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), '') from candles "
        f"where instrument_id = {safe} and interval = {sql_literal(INTERVAL)};"
    )


def db_candle_count(instrument_id: str) -> str:
    safe = sql_literal(instrument_id)
    return pg_readonly_scalar(
        "select count(*)::text from candles "
        f"where instrument_id = {safe} and interval = {sql_literal(INTERVAL)};"
    )


def db_indicator_row(name: str) -> dict[str, str]:
    safe = sql_literal(name)
    rows = pg_readonly_rows(
        "select public_id::text, status, coalesce(last_error, '') from custom_indicators "
        f"where name = {safe} order by id desc limit 1;",
        ("publicId", "status", "lastError"),
    )
    return rows[0] if rows else {}


_PRIV_ALLOW = re.compile(
    r"^(?i:REVOKE)\s+INSERT\s+ON\s+TABLE\s+signals\s+FROM\s+runtime_sandbox\s*;?$"
    r"|^(?i:GRANT)\s+INSERT\s+ON\s+TABLE\s+signals\s+TO\s+runtime_sandbox\s*;?$"
)


def pg_privilege_exec(statements: list[str], timeout: int = 30) -> None:
    """R13-3 专用：唯一允许的非只读 SQL 入口。

    仅接受 `REVOKE INSERT ON TABLE signals FROM runtime_sandbox;` 与
    `GRANT INSERT ON TABLE signals TO runtime_sandbox;`（可带/不带末尾分号）。
    逐条独立执行（不包 BEGIN READ ONLY），失败抛 RunFailure。
    """
    cleaned: list[str] = []
    for raw in statements:
        stmt = raw.strip()
        if not _PRIV_ALLOW.match(stmt):
            raise RunFailure(f"pg_privilege_exec 拒绝非授权语句：{stmt[:120]}")
        cleaned.append(stmt if stmt.endswith(";") else stmt + ";")
    for stmt in cleaned:
        proc = _psql(stmt + "\n", timeout=timeout)
        if proc.returncode != 0:
            raise RunFailure(
                f"权限变更失败（rc={proc.returncode}）：{sanitize_text(proc.stderr.strip())[:300]}"
            )


def has_signals_insert_privilege() -> bool:
    value = pg_readonly_scalar(
        "select has_table_privilege('runtime_sandbox', 'signals', 'INSERT')::text;"
    ).strip().lower()
    return value in ("t", "true", "1")


# ---------------------------------------------------------------------------
# 时间线 / 摄入
# ---------------------------------------------------------------------------


def compute_b0(now: datetime | None = None, min_lead_sec: float = 120.0) -> datetime:
    """对齐 5 分钟边界；离下一边界不足 min_lead_sec 时顺延一个周期。"""
    moment = now or utc_now()
    b = floor_boundary(moment) + BAR
    if (b - moment).total_seconds() < min_lead_sec:
        b += BAR
    return b


def warmup_starts(now: datetime | None = None) -> list[datetime]:
    """预热 6 根 K 线的开盘时间：最后一根 = floor_boundary(now) - 2*BAR，向前每根 -BAR。

    与 B0 无关：最后一根收盘 = floor_boundary(now) - BAR，必然早于 now（一定已收盘），
    避免启动时刻落在 5 分钟块尾部时把未收盘的预热 K 线投给摄入接口。
    """
    moment = now or utc_now()
    last_open = floor_boundary(moment) - BAR * 2
    return [last_open - BAR * (5 - index) for index in range(6)]


def bar_open(b0: datetime, index: int) -> datetime:
    return b0 + BAR * index


def bar_close(open_time: datetime) -> datetime:
    return open_time + BAR


def bar_sma(prev_two_closes: list[Decimal], close: Decimal) -> Decimal:
    if len(prev_two_closes) < 2:
        raise RunFailure("SMA3 需要前两根收盘价")
    return (prev_two_closes[-2] + prev_two_closes[-1] + close) / Decimal("3")


def wait_until(moment: datetime, label: str) -> None:
    delta = (moment - utc_now()).total_seconds()
    if delta > 0:
        say(f"[wait] 等待 {delta:.0f}s 到 {iso_z(moment)}（{label}）")
        time.sleep(delta)
    else:
        say(f"[wait] 已过 {iso_z(moment)}（{label}，已过 {-delta:.0f}s）")


def ingest(
    ingest_client: Any, report: ProbeReport, label: str, candles: list[dict[str, Any]],
    expect_changed: int | None = None, expect_unchanged: int | None = None,
) -> dict[str, Any]:
    status, body = ingest_client.candles(candles)
    ok = status == 200 and isinstance(body, dict) and int(body.get("received", -1)) == len(candles)
    if expect_changed is not None:
        ok = ok and int(body.get("changed", -1)) == expect_changed
    if expect_unchanged is not None:
        ok = ok and int(body.get("unchanged", -1)) == expect_unchanged
    report.require(
        f"{label} 签名摄入返回 200（received={len(candles)}"
        + (f", changed={expect_changed}" if expect_changed is not None else "")
        + (f", unchanged={expect_unchanged}" if expect_unchanged is not None else "")
        + "）",
        ok,
        f"status={status} raw={body_text(body, 300)}",
    )
    return body if isinstance(body, dict) else {}


# ---------------------------------------------------------------------------
# 快照 / 观察
# ---------------------------------------------------------------------------


def signal_bars(snap: dict[str, Any], open_time: datetime) -> list[dict[str, Any]]:
    return [
        item for item in (snap.get("signals", {}).get("items") or [])
        if same_instant(item.get("barTime"), open_time)
    ]


def plan_signature(snap: dict[str, Any]) -> list[dict[str, Any]]:
    items = snap.get("plans", {}).get("items") or []
    out = [
        {
            "publicId": item.get("publicId"),
            "status": item.get("status"),
            "origin": item.get("origin"),
            "orderPublicId": item.get("orderPublicId"),
            "executionNote": item.get("executionNote"),
            "createdAt": item.get("createdAt"),
        }
        for item in items
    ]
    return sorted(out, key=lambda x: str(x.get("publicId")))


def order_ids(snap: dict[str, Any]) -> list[str]:
    return [str(o.get("publicId")) for o in (snap.get("orders", {}).get("items") or [])]


def poll_orders_filled(
    api: Any, task_id: str, expected_orders: int, timeout_sec: float = 120.0
) -> dict[str, Any]:
    def probe() -> dict[str, Any] | None:
        snap = snapshot(api, task_id)
        orders = snap["orders"]["items"]
        fills = snap["fills"]["items"]
        filled = [o for o in orders if o.get("status") == "FILLED"]
        if (
            snap["orders"]["total"] == expected_orders
            and len(filled) == expected_orders
            and snap["fills"]["total"] == expected_orders
        ):
            return snap
        return None

    return poll_until(
        f"orders 恰好 {expected_orders} 张且全部 FILLED、fills={expected_orders}",
        probe,
        timeout_sec,
    )


def watch_counts(
    api: Any, task_id: str, seconds: float, interval: float = 5.0
) -> list[dict[str, Any]]:
    """在 seconds 秒内周期性采样各页签 total（用于「等 N 秒确认无新增」）。"""
    samples: list[dict[str, Any]] = []
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        snap = snapshot(api, task_id)
        samples.append({
            "at": iso_z(utc_now()),
            "signals": snap["signals"]["total"],
            "plans": snap["plans"]["total"],
            "orders": snap["orders"]["total"],
            "fills": snap["fills"]["total"],
            "positions": snap["positions"]["total"],
            "shadowOrders": snap["shadow-orders"]["total"],
        })
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(interval, remaining))
    return samples


# ---------------------------------------------------------------------------
# 状态采集 / UI 捕获
# ---------------------------------------------------------------------------


def capture_state(
    api: Any, ctx: dict[str, Any], label: str, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    task_id = ctx["tradeTaskPublicId"]
    account_id = ctx["accountPublicId"]
    diag_raw = get_diagnosis_raw(api, task_id)
    diag_body = diag_raw[1] if isinstance(diag_raw[1], dict) else {}
    snap = snapshot(api, task_id)
    logs = get_logs(api, task_id)
    state: dict[str, Any] = {
        "label": label,
        "at": iso_z(utc_now()),
        "diagnosis": {
            "httpStatus": diag_raw[0],
            "status": diag_body.get("status"),
            "checks": diagnosis_checks(diag_body),
            "recentFlow": diag_body.get("recentFlow"),
        },
        "snapshot": {
            tab: {"total": snap[tab]["total"], "items": snap[tab]["items"]}
            for tab in ("signals", "plans", "orders", "fills", "positions", "shadow-orders")
        },
        "logs": {"total": logs["total"], "items": [
            {k: row.get(k) for k in ("id", "event", "level", "message", "refType", "refPublicId", "createdAt")}
            for row in logs["items"]
        ]},
        "cash": format(account_cash(api, account_id), "f"),
        "sql": {
            "strategy": db_strategy_state(ctx["strategyPublicId"]),
            "cursor": db_cursor_row(ctx["instrumentId"]),
            "maxOpenTime": db_max_candle_open(ctx["instrumentId"]),
        },
    }
    if extra:
        state.update(extra)
    ctx.setdefault("stages", []).append(state)
    say(
        f"[STATE] {label} signals={snap['signals']['total']} plans={snap['plans']['total']} "
        f"orders={snap['orders']['total']} fills={snap['fills']['total']} "
        f"positions={snap['positions']['total']} cash={state['cash']} "
        f"cursor={state['sql']['cursor'].get('lastId')} diag={state['diagnosis'].get('status')}"
    )
    return state


def capture_ui_capture(api: Any, task_id: str, account_id: str) -> dict[str, Any]:
    """采集 TradeDetail 页面回放所需的真实响应。"""
    out: dict[str, Any] = {}
    st, list_body = call_raw(api, "GET", f"{TASKS_PATH}?accountPublicId={account_id}&page=0&size=20")
    out["listResponse"] = {"httpStatus": st, "body": list_body}
    st, detail = call_raw(api, "GET", f"{TASKS_PATH}/{task_id}")
    out["detail"] = {"httpStatus": st, "body": detail}
    st, diag = get_diagnosis_raw(api, task_id)
    out["diagnosis"] = {"httpStatus": st, "body": diag}
    for tab in ("signals", "plans", "orders", "fills", "positions", "shadow-orders", "logs"):
        st, page = get_page_raw(api, task_id, tab, size=20)
        out[tab] = {"httpStatus": st, "body": page}
    st, options = call_raw(api, "GET", f"{TASKS_PATH}/options")
    out["options"] = {"httpStatus": st, "body": options}
    st, accounts = call_raw(api, "GET", "/api/v1/paper/accounts")
    out["accounts"] = {"httpStatus": st, "body": accounts}
    st, strategies = call_raw(api, "GET", "/api/v1/strategies")
    out["strategies"] = {"httpStatus": st, "body": strategies}
    return out


def capture_ui(api: Any, ctx: dict[str, Any], key: str) -> dict[str, Any]:
    cap = capture_ui_capture(api, ctx["tradeTaskPublicId"], ctx["accountPublicId"])
    ctx.setdefault("uiCapture", {})[key] = cap
    diag_checks = diagnosis_checks((cap.get("diagnosis") or {}).get("body"))
    say(
        f"[UI-CAPTURE] uiCapture.{key} diagnosis.httpStatus={(cap.get('diagnosis') or {}).get('httpStatus')} "
        f"checks={len(diag_checks)} detail.httpStatus={(cap.get('detail') or {}).get('httpStatus')}"
    )
    return cap


# ---------------------------------------------------------------------------
# 账务核对
# ---------------------------------------------------------------------------


def verify_accounting(
    report: ProbeReport, label: str, api: Any, ctx: dict[str, Any],
    expected_orders: int, expected_plans: int, expected_signals: int | None = None,
    side: str = "BUY",
) -> dict[str, Any]:
    """核对成交、现金、持仓、资金桶归属。

    说明：本栈默认分仓杠杆为 2（隔离保证金），`10000 - cash = 名义额 / leverage`；
    当 leverage == 1 时退化为 `10000 - cash = 名义额 + fee`。两种口径都按实测 leverage
    断言，并在 detail 中写出杠杆与原始数值。
    """
    snap = snapshot(api, ctx["tradeTaskPublicId"])
    orders = snap["orders"]["items"]
    fills = snap["fills"]["items"]
    positions = snap["positions"]["items"]
    plans = snap["plans"]["items"]
    signals_total = snap["signals"]["total"]
    expected_positions = 0 if expected_orders == 0 else 1
    signals_ok = expected_signals is None or signals_total == expected_signals
    report.require(
        f"{label} 计数：signals={expected_signals if expected_signals is not None else '任意'} plans={expected_plans} "
        f"orders={expected_orders} fills={expected_orders} positions={expected_positions}",
        snap["plans"]["total"] == expected_plans
        and snap["orders"]["total"] == expected_orders
        and snap["fills"]["total"] == expected_orders
        and snap["positions"]["total"] == expected_positions
        and signals_ok,
        f"signals={signals_total} plans={snap['plans']['total']} orders={snap['orders']['total']} "
        f"fills={snap['fills']['total']} positions={snap['positions']['total']}",
    )

    account_id = str(ctx["accountPublicId"])
    instrument_id = ctx["instrumentId"]
    allocation_id = str(ctx.get("allocationPublicId") or "")

    ids: list[str] = []
    order_ok = True
    order_bad: list[str] = []
    for order in orders:
        pid = str(order.get("publicId") or "")
        ids.append(pid)
        checks = [
            ("publicId", bool(pid)),
            ("status", order.get("status") == "FILLED"),
            ("side", order.get("side") == side),
            ("autoExecuted", order.get("autoExecuted") is True),
            ("mode", order.get("mode") == "PAPER"),
            ("instrumentId", order.get("instrumentId") == instrument_id),
        ]
        if order.get("accountPublicId") is not None:
            checks.append(("accountPublicId", str(order.get("accountPublicId")) == account_id))
        for field, good in checks:
            if not good:
                order_ok = False
                order_bad.append(f"{pid}.{field}={order.get(field)!r}")
    report.check(
        f"{label} 订单归属本交易/账户/标的且 FILLED/AUTO/PAPER/BUY",
        order_ok and len(set(ids)) == len(ids),
        f"orders={len(orders)} bad={order_bad[:6]}",
    )

    notional_sum = Decimal("0")
    fee_sum = Decimal("0")
    qty_sum = Decimal("0")
    fill_bad: list[str] = []
    order_id_set = set(ids)
    for index, fill in enumerate(fills):
        try:
            qty = as_decimal(fill.get("quantity"), f"fills[{index}].quantity")
            price = as_decimal(fill.get("price"), f"fills[{index}].price")
            fee = as_decimal(fill.get("fee"), f"fills[{index}].fee")
        except RunFailure as exc:
            fill_bad.append(str(exc))
            continue
        notional_sum += qty * price
        fee_sum += fee
        qty_sum += qty
        if str(fill.get("orderPublicId")) not in order_id_set:
            fill_bad.append(f"fills[{index}].orderPublicId 不在订单列表")
        if fill.get("instrumentId") not in (None, instrument_id):
            fill_bad.append(f"fills[{index}].instrumentId={fill.get('instrumentId')!r}")
        if fill.get("side") not in (None, side):
            fill_bad.append(f"fills[{index}].side={fill.get('side')!r}")
    report.require(
        f"{label} 成交归属订单/标的且为一致方向，名义额与费用可读",
        not fill_bad and notional_sum > 0 if expected_orders > 0 else not fill_bad,
        f"fills={len(fills)} notional={format(notional_sum, 'f')} fees={format(fee_sum, 'f')} bad={fill_bad[:6]}",
    )

    plan_order_ok = True
    plan_bad: list[str] = []
    for plan in plans:
        if plan.get("status") == "EXECUTED" and str(plan.get("orderPublicId")) not in order_id_set:
            plan_order_ok = False
            plan_bad.append(str(plan.get("orderPublicId")))
    report.check(
        f"{label} 计划 EXECUTED 的 orderPublicId 都对应本交易订单",
        plan_order_ok,
        f"plans={len(plans)} bad={plan_bad[:6]}",
    )

    pos_qty = Decimal("0")
    pos_notional = Decimal("0")
    pos_margin = Decimal("0")
    leverage = 1
    pos_allocation_ok = True
    pos_bad: list[str] = []
    for position in positions:
        pqty = as_decimal(position.get("quantity"), "position.quantity")
        pavg = as_decimal(position.get("avgPrice"), "position.avgPrice")
        pos_qty += pqty
        pos_notional += pqty * pavg
        if position.get("instrumentId") != instrument_id:
            pos_allocation_ok = False
            pos_bad.append(f"instrumentId={position.get('instrumentId')!r}")
        if allocation_id and str(position.get("allocationPublicId")) != allocation_id:
            pos_allocation_ok = False
            pos_bad.append(f"allocationPublicId={position.get('allocationPublicId')!r} expected={allocation_id}")
        lev_raw = position.get("leverage")
        if lev_raw not in (None, ""):
            try:
                leverage = int(lev_raw)
            except (TypeError, ValueError):
                pos_bad.append(f"leverage={lev_raw!r}")
        margin_raw = position.get("margin")
        if margin_raw not in (None, ""):
            pos_margin += as_decimal(margin_raw, "position.margin")
    report.check(
        f"{label} 持仓归属本交易标的/资金桶且数量=成交数量之和",
        pos_allocation_ok and pos_qty == qty_sum and (pos_qty > 0 if expected_orders > 0 else pos_qty == 0),
        f"positions={len(positions)} posQty={format(pos_qty, 'f')} fillsQty={format(qty_sum, 'f')} "
        f"posNotional={format(pos_notional, 'f')} bad={pos_bad[:6]}",
    )
    if expected_orders > 0:
        report.check(
            f"{label} 持仓名义额与成交名义额一致（容差 1e-6）",
            abs(pos_notional - notional_sum) <= AMOUNT_TOLERANCE,
            f"posNotional={format(pos_notional, 'f')} fillsNotional={format(notional_sum, 'f')}",
        )

    cash = account_cash(api, ctx["accountPublicId"])
    spent = Decimal("10000") - cash
    fees_included = notional_sum + fee_sum
    if leverage == 1:
        expected_spent = fees_included
    else:
        expected_spent = fees_included / Decimal(leverage)
    report.check(
        f"{label} 账务核对：fills(price×qty)+fee 按杠杆折算 == 10000 − cash（容差 1e-6）",
        abs(expected_spent - spent) <= AMOUNT_TOLERANCE,
        f"notional={format(notional_sum, 'f')} fees={format(fee_sum, 'f')} leverage={leverage} "
        f"expectedSpent={format(expected_spent, 'f')} actualSpent={format(spent, 'f')} cash={format(cash, 'f')} "
        f"(原始未折算差额={format(fees_included - spent, 'f')})",
    )
    if expected_orders > 0:
        report.check(
            f"{label} 账务恒等式 cash + 持仓 margin == 10000（容差 1e-6）",
            abs(cash + pos_margin - Decimal("10000")) <= AMOUNT_TOLERANCE,
            f"cash={format(cash, 'f')} margin={format(pos_margin, 'f')}",
        )
        expected_margin = pos_notional / Decimal(leverage if leverage > 0 else 1)
        report.check(
            f"{label} 持仓 margin == 名义额 / leverage（容差 1e-6）",
            abs(pos_margin - expected_margin) <= AMOUNT_TOLERANCE,
            f"margin={format(pos_margin, 'f')} expected={format(expected_margin, 'f')} leverage={leverage}",
        )
    else:
        report.check(
            f"{label} 零单时 cash == 10000",
            cash == Decimal("10000"),
            f"cash={format(cash, 'f')}",
        )

    stats: dict[str, Any] = {}
    if allocation_id:
        st, stats_body = call_raw(api, "GET", f"/api/v1/strategy-allocations/{allocation_id}/stats")
        stats = stats_body if st == 200 and isinstance(stats_body, dict) else {}
        used_raw = stats.get("usedAmount")
        used_ok = used_raw is not None and abs(as_decimal(used_raw, "stats.usedAmount") - pos_notional) <= AMOUNT_TOLERANCE
        report.check(
            f"{label} 资金桶统计归属一致（publicId/ordersCount=订单数/usedAmount=持仓名义额）",
            st == 200 and str(stats.get("publicId")) == allocation_id
            and int(stats.get("ordersCount", -1)) == expected_orders
            and used_ok
            and as_decimal(stats.get("allocatedAmount"), "stats.allocatedAmount") == Decimal("1000"),
            f"httpStatus={st} stats={body_text({k: stats.get(k) for k in ('publicId', 'allocatedAmount', 'usedAmount', 'ordersCount')}, 300)} posNotional={format(pos_notional, 'f')}",
        )

    return {
        "cash": format(cash, "f"),
        "notionalSum": format(notional_sum, "f"),
        "feeSum": format(fee_sum, "f"),
        "qtySum": format(qty_sum, "f"),
        "leverage": leverage,
        "positionQty": format(pos_qty, "f"),
        "positionNotional": format(pos_notional, "f"),
        "positionMargin": format(pos_margin, "f"),
        "bucketStats": stats,
    }


# ---------------------------------------------------------------------------
# 输出与收尾
# ---------------------------------------------------------------------------


def finish(
    script_name: str, report: ProbeReport, summary: dict[str, Any],
    out_dir: Path, fatal: str | None = None,
) -> int:
    finished = utc_now()
    n_pass, n_fail, n_skip = report.counts()
    ok = fatal is None and n_fail == 0
    doc: dict[str, Any] = {
        "script": script_name,
        "ok": ok,
        "fatalError": sanitize_text(fatal) if fatal else None,
        "startedAt": iso_z(report.started),
        "finishedAt": iso_z(finished),
        "durationSec": round((finished - report.started).total_seconds(), 1),
        "checks": report.checks,
        "checksSummary": {"total": len(report.checks), "pass": n_pass, "fail": n_fail, "skipped": n_skip},
        "skips": report.skips,
        "notes": report.notes,
    }
    doc.update(summary)
    clean_doc = redact_obj(doc)
    json_text = json.dumps(clean_doc, ensure_ascii=False, indent=2) + "\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = report.started.strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"{script_name}-{stamp}.json"
    counter = 2
    while path.exists():
        path = out_dir / f"{script_name}-{stamp}-{counter}.json"
        counter += 1
    try:
        path.write_text(json_text, encoding="utf-8")
        say(f"结果 JSON：{path}")
    except OSError as exc:
        report.check("结果 JSON 写入", False, sanitize_text(str(exc)))
        ok = False

    scan_hits = contains_raw_secret(json_text)
    if scan_hits:
        report.check("输出脱敏扫描（无原始凭据/未脱敏邮箱）", False, ",".join(scan_hits))
        ok = False
        json_scan = "FAIL categories=" + ",".join(scan_hits)
    else:
        json_scan = "clean"
    n_pass, n_fail, n_skip = report.counts()
    say(f"RESIDUAL_SECRET_SCAN(json)={json_scan}")

    print()
    for item in report.failed():
        print(f"[FAIL] {item['name']}: {item['detail']}")
    for note in report.notes:
        print(f"[NOTE] {note}")
    for skip in report.skips:
        print(f"[SKIPPED] {skip['name']}: {skip['reason']}")
    print(f"UTC_END={iso_z(finished)}")
    print(f"checksSummary: total={len(report.checks)} pass={n_pass} fail={n_fail} skipped={n_skip}")
    if n_skip:
        print(f"skipped: {n_skip}（不计入 FAIL）")
    print(f"{n_pass} PASS / {n_fail} FAIL")
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    if fatal:
        print(f"FATAL={sanitize_text(fatal)}")
    return 0 if ok else 1


def plan_banner(script_name: str, title: str) -> None:
    print(f"== {script_name} --plan: {title} ==")
    print("模式：仅打印场景步骤与时间表；不发 HTTP 请求、不读数据库、不启停进程、不落盘。")
    print("时间：B0 = 开启后第一根收盘 K 线开盘时间（对齐 5 分钟边界）；下表时间均相对 B0。")
    print("投递：收盘时间 + 2 秒（除非另有说明）。")
    print()


def plan_table(rows: list[tuple[str, str, str]]) -> None:
    print(f"{'时间':<18} {'动作':<26} 说明")
    print("-" * 100)
    for when, action, detail in rows:
        print(f"{when:<18} {action:<26} {detail}")
    print()


def print_warmup_plan() -> None:
    """在 --plan 输出里打印按当前时刻计算的预热时间线，并核对最后一根已收盘。"""
    now = utc_now()
    starts = warmup_starts(now)
    last_open = starts[-1]
    last_close = last_open + BAR
    closed = last_close < now
    print("预热时间线（按当前时刻计算，随运行时刻变化；与 B0 无关）：")
    print(f"  now(UTC)         = {iso_z(now)}")
    print(f"  6 根开盘时间      = " + ", ".join(iso_z(t) for t in starts))
    print(f"  最后一根开盘/收盘  = {iso_z(last_open)} / {iso_z(last_close)}")
    print(f"  最后一根收盘早于启动时刻 = {'YES' if closed else 'NO'}（now - 最后收盘 = {(now - last_close).total_seconds():.0f}s）")
    if not closed:
        raise SystemExit("[FATAL] 预热最后一根收盘不早于当前时刻（不应发生）")
    print()
