#!/usr/bin/env python3
"""AC-7 验收准备工具（纯标准库、无网络、无第三方包、无数据库连接）。

功能：
  --plan       打印 AC-7 步骤/检查清单
  --preflight  只读检查环境变量名称是否设置（不打印任何值）、真实开关布尔状态与
               脚本不发起网络；不满足前置时非零退出；--expect-armed 指定期望开关
  --verify     离线核对脱敏证据 JSON（订单/成交/手续费/持仓/保护腿/停用检查）
  --rehearsal  用内置假数据生成临时样例并立即校验，再验证故意损坏的样例被拒绝

安全与边界：
- 不访问任何网络/交易所/数据库；不读取凭据值以外的环境信息，且绝不打印环境变量值。
- 本工具及 --rehearsal 假数据不构成真实 AC-7 证据；AC-7 必须在用户提供的
  Testnet/Demo 环境与另行书面授权下执行，当前保持 UNVERIFIED。

用法：
  runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --plan
  runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --preflight
  runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --preflight --expect-armed armed
  runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --verify path/to/evidence.json
  runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --rehearsal
"""
from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import re
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
EVIDENCE_KIND = "ac7_offline_evidence"

SCRIPT_SOURCE_PATH = Path(__file__).resolve()
APPLICATION_YML_PATH = (
    Path(__file__).resolve().parents[2]
    / "tradepulse-bootstrap"
    / "src"
    / "main"
    / "resources"
    / "application.yml"
)
# R29 F-57：静态分析脚本自身源码时，出现以下任一网络模块导入即 network.none FAIL。
FORBIDDEN_NETWORK_MODULES = frozenset(
    {
        "socket",
        "http",
        "urllib",
        "httpx",
        "requests",
        "ssl",
        "aiohttp",
        "ftplib",
        "smtplib",
        "telnetlib",
        "xmlrpc",
        "websockets",
        "asyncio",
    }
)
REQUIRED_ENV_NAMES = (
    "PG_DSN",
    "TRADEPULSE_DEEPCOIN_BASE_URL",
    "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED",
    "TRADEPULSE_INTERNAL_TOKEN",
    "TRADEPULSE_RISK_API_BASE_URL",
    "TRADEPULSE_SECRETS_AES_KEY",
)
OPTIONAL_ENV_NAMES = (
    "TRADEPULSE_ALLOW_MAINNET",
    "TRADEPULSE_RISK_API_TIMEOUT_SEC",
    "PROTECTION_SCAN_SEC",
    "TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC",
    "TRADEPULSE_PROTECTION_MAX_RETRIES",
    "TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC",
    "TRADEPULSE_PROTECTION_NAKED_ALERT_SEC",
    "TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC",
    "TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC",
    "TRADEPULSE_PROTECTION_SCAN_LIMIT",
    "TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC",
    "TRADEPULSE_PROTECTION_DEFAULT_FALLBACK_MODE",
    "TRADEPULSE_PROTECTION_SCAN_ARMED",
    "TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED",
    "TRADEPULSE_LIVE_TRADING",
    "TRADEPULSE_EXCHANGE_ALLOW_MAINNET",
    "TRADEPULSE_LADDER_ALLOW_BOOK_LIVE",
    "REAL_RECONCILE_SEC",
)

# 开关取值按代码实际解析口径校验，避免把非法拼写静默当作关闭（F-88）。
# live_broker.live_trading_enabled / allow_mainnet 只认精确的 1/true/TRUE；
PY_EXACT_TRUE_TOKENS = ("1", "true", "TRUE")
PY_EXACT_FALSE_TOKENS = ("0", "false", "FALSE")
# real_execution._truthy / protection._env_truthy 先 lower() 再匹配。
PY_CI_TRUE_TOKENS = ("1", "true", "yes", "on")
PY_CI_FALSE_TOKENS = ("0", "false", "no", "off")
# Java @Value boolean 经 Spring 宽松绑定（真/假布尔词均大小写不敏感）。
SPRING_CI_TRUE_TOKENS = ("1", "true", "yes", "on")
SPRING_CI_FALSE_TOKENS = ("0", "false", "no", "off")

PROTECTION_STATUSES = {
    "PENDING", "ATTACHING", "ATTACHED", "TRIGGERED", "RETRY_WAIT",
    "RETRY_EXHAUSTED", "FALLBACK_CLOSE", "MANUAL_REVIEW", "ALERT_ONLY",
    "CLOSED", "VOIDED",
}
LEG_STATUSES = {
    "PENDING", "SUBMITTING", "OPEN", "TRIGGERED", "FILLED",
    "CANCEL_PENDING", "CANCELLED", "REJECTED", "UNKNOWN", "CANCEL_UNKNOWN",
}
ORDER_STATUSES = {
    "NEW", "SUBMITTED", "PARTIAL", "FILLED", "CANCELED", "CANCELLED", "REJECTED",
}
LEG_TYPES = {"STOP_LOSS", "TAKE_PROFIT"}
CLOSE_PATHS = {"PROTECTION_LEG", "FALLBACK_CLOSE", "MANUAL_CLOSE", "NONE"}
LIVE_LEG_STATUSES = {
    "PENDING", "SUBMITTING", "OPEN", "TRIGGERED", "CANCEL_PENDING",
    "UNKNOWN", "CANCEL_UNKNOWN",
}
EXPECTED_SIDE_POS_SIDE = {
    ("LONG", "OPEN"): ("buy", "long"),
    ("LONG", "CLOSE"): ("sell", "long"),
    ("SHORT", "OPEN"): ("sell", "short"),
    ("SHORT", "CLOSE"): ("buy", "short"),
}
EXPECTED_ORDER_SIDE = {
    ("LONG", "OPEN"): "BUY",
    ("LONG", "CLOSE"): "SELL",
    ("SHORT", "OPEN"): "SELL",
    ("SHORT", "CLOSE"): "BUY",
}
CLIENT_ORDER_ID_RE = re.compile(r"^TPP[A-Z0-9]{7}[ST][A-Z0-9]{3}$")

REL_TOL = Decimal("1e-12")

PLAN_TEXT = """AC-7 验收准备计划（真实 Testnet/Demo 环境执行；当前 AC-7 = UNVERIFIED）

重要：本脚本离线运行，不访问网络/交易所/数据库，--rehearsal 的假数据不能作为 AC-7 证据。
真实 AC-7 必须由用户提供 Testnet/Demo 环境、测试账户/测试资产并另行书面授权。

前置条件（见 docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md）：
  1. 用户提供可用 Testnet/Demo 环境与测试账户/资产；确认不是生产主网、不含真实资金。
  2. 凭据只经环境变量/密钥注入，不入库、不入日志、不入证据；API Key 最小权限、禁止提现。
  3. Java/Python 武装开关与基址按授权配置；非回环基址需书面确认 TRADEPULSE_ALLOW_MAINNET=true。
  4. 数据库已迁移到 V71+V72；执行器角色按最小权限授权（position_protections 仅 SELECT, UPDATE；
     protection_legs/protection_actions 仅 SELECT, INSERT, UPDATE；protection_events 仅
     SELECT, INSERT；四表无 DELETE）；Java/Python 执行器与真实提交/对账在运行。
  5. 用户风险告知与另行书面授权（环境/账户/标的/最大数量/时间窗/是否允许触发平仓）。
  6. 离线自检通过：--plan、--preflight --expect-armed armed、--rehearsal。

操作步骤：
  1. 建测试账户（LIVE/CRYPTO/USDT）并绑定 Deepcoin 测试连接（ACTIVE）。
  2. 准备带 stop/target 的指标/策略/信号；创建 REAL 交易（BTC-USDT-SWAP 或 ETH-USDT-SWAP，杠杆 1-10）。
  3. enable 交易：确认 RUNNING、realSubmitArmed=true；记录 enabled 时间。
  4. 等信号 -> 计划（input 带 entry/stop/target）-> 真实开仓单 + order_submit_intents。
  5. 核对入场成交：交易所 ordId/clOrdId/tradeId/fillSz/fillPx/fee 与本地 orders/fills/positions/accounts。
  6. 核对保护登记：position_protections PENDING->ATTACHING->ATTACHED；两腿 STOP_LOSS/TAKE_PROFIT
     clientOrderId 符合 TPP+7位+S/T+3位（14 字符），本地 orders=PROTECTION/MARKET/CLOSE/SUBMITTED
     且无 order_submit_intents；交易所触发挂单可见（ordId/triggerPx/sz/clOrdId 若回显）。
  7. 触发一腿：交易所成交；保护 TRIGGERED -> 另一腿撤销（CANCELLED）-> 成交入账（tradeId 唯一）
     -> 持仓归零 -> 保护 CLOSED；核对手续费/已实现盈亏/余额/持仓/两腿互斥（不超卖）。
  8. 停用交易：记录 disabledAt；等待/触发新信号，确认无新真实 orders/intents（停用后无新提交）。
  9. 导出脱敏证据 ac7-evidence.json（字段见清单 §4/模板 sample）并运行 --verify，要求退出码 0。
 10. 提交证据与完整命令输出给 A 独立评审；AC-7 状态只在真实证据评审后改变。

失败判定（任一即不通过/阻塞）：preflight 非 0；入场未成交；保护未 ATTACHED 或两腿未 OPEN；
触发单被拒/未触发/字段不符；另一腿未撤；成交/手续费/余额/持仓不一致；超卖；停用后仍有新提交；
证据含凭据；--verify 出现 FAIL；超出授权范围。

回滚：立即关闭武装开关并重启服务 -> 停用测试交易 -> 平掉/撤销仅本任务残余测试持仓与触发单
（人工动作按 API 处置）-> 冻结脱敏失败证据 -> 修复后重新授权与重跑；不得改 DB 伪造通过。

未验证项（只能在真实测试网/Demo 完成）：
  真实触发单路径/字段/clOrdId 接受与回显、挂单/历史分页与 triggerTime 语义、触发条件、
  触发后同 ordId 成交查询、真实手续费/余额/持仓变化、停用后交易所侧无新提交、真实波动下兜底表现。
"""


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def _env_set(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def _parse_bool_text(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    text = str(raw).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return default


def _env_truthy(name: str) -> bool:
    return _parse_bool_text(os.environ.get(name, ""), False)


def _env_bool_or_default(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    return _parse_bool_text(raw, False)


def _env_allow_mainnet() -> bool:
    # 与 runtime/python/tradepulse_runtime/execution_engine/live_broker.py 一致
    return os.environ.get("TRADEPULSE_ALLOW_MAINNET", "").strip() in PY_EXACT_TRUE_TOKENS


def _env_switch_state(
    name: str,
    *,
    true_tokens: tuple[str, ...],
    false_tokens: tuple[str, ...],
    case_insensitive: bool = False,
) -> tuple[bool, str]:
    """返回 (有效布尔值, 状态)；状态为 "unset" | "valid" | "invalid"。

    未设置或空值按 unset 处理（由调用方取默认值）；非法取值返回 False + invalid，
    调用方必须记 FAIL。绝不返回或打印原始取值。
    """
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return False, "unset"
    text = str(raw).strip()
    if case_insensitive:
        text = text.lower()
        true_set = tuple(token.lower() for token in true_tokens)
        false_set = tuple(token.lower() for token in false_tokens)
    else:
        true_set, false_set = true_tokens, false_tokens
    if text in true_set:
        return True, "valid"
    if text in false_set:
        return False, "valid"
    return False, "invalid"


def _yaml_switch_state(
    values: dict[str, str], keys: tuple[str, ...]
) -> tuple[bool, str]:
    """读取 YAML 布尔开关默认值，返回 (有效布尔值, 状态：unset|valid|invalid)。"""
    for key in keys:
        if key in values:
            raw = values[key]
            if raw is None or not str(raw).strip():
                return False, "unset"
            text = str(raw).strip().lower()
            if text in PY_CI_TRUE_TOKENS:
                return True, "valid"
            if text in PY_CI_FALSE_TOKENS:
                return False, "valid"
            return False, "invalid"
    return False, "unset"


def _host_from_url(raw_url: str) -> str:
    """手工解析 URL host（不导入 urllib 等网络模块）。"""
    text = str(raw_url or "").strip()
    if "://" in text:
        text = text.split("://", 1)[1]
    authority = re.split(r"[/?#]", text, maxsplit=1)[0]
    if "@" in authority:
        authority = authority.rsplit("@", 1)[1]
    if authority.startswith("["):
        end = authority.find("]")
        return authority[1:end].lower() if end > 0 else ""
    return authority.split(":", 1)[0].lower()


def _base_url_loopback() -> bool:
    raw = os.environ.get("TRADEPULSE_DEEPCOIN_BASE_URL", "").strip()
    if not raw:
        return False
    host = _host_from_url(raw)
    return host in ("127.0.0.1", "localhost", "::1")


def _yaml_scalar(raw: str) -> str:
    text = raw.strip()
    if (text.startswith('"') and text.endswith('"')) or (
        text.startswith("'") and text.endswith("'")
    ):
        text = text[1:-1]
    if text.startswith("${") and text.endswith("}"):
        inner = text[2:-1]
        if ":" in inner:
            return inner.split(":", 1)[1].strip()
        return ""
    return text


def read_application_yaml_defaults(path: Path | None = None) -> dict[str, str]:
    """读取 application.yml 的标量默认值（极简缩进解析，只用于读取已知键）。

    不输出/记录任何秘密值；调用方只展示布尔或键名。读取失败（OSError 等）不在此
    吞掉，由 run_preflight 按 fail-closed 记 FAIL（异常消息含路径也不外显）。
    """
    target = path if path is not None else APPLICATION_YML_PATH
    raw_text = target.read_text(encoding="utf-8")
    values: dict[str, str] = {}
    stack: list[tuple[int, str]] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.startswith("- ") or ":" not in stripped:
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        dotted = ".".join([item[1] for item in stack] + [key])
        if value == "":
            stack.append((indent, key))
        else:
            values[dotted] = _yaml_scalar(value)
    return values


def _yaml_bool(values: dict[str, str], keys: tuple[str, ...]) -> bool:
    for key in keys:
        if key in values:
            return _parse_bool_text(values[key], False)
    return False


def _yaml_protection_scan_default(values: dict[str, str]) -> bool:
    if _yaml_bool(
        values,
        (
            "tradepulse.protection.scan-armed",
            "tradepulse.protection.scan_armed",
        ),
    ):
        return True
    for key, value in values.items():
        if key.startswith("tradepulse.protection.") and key.endswith(
            ("scan-armed", "scan_armed")
        ):
            return _parse_bool_text(value, False)
    return False


def _yaml_protection_auto_fallback_default(values: dict[str, str]) -> bool:
    if _yaml_bool(
        values,
        (
            "tradepulse.protection.auto-fallback-armed",
            "tradepulse.protection.auto_fallback_armed",
        ),
    ):
        return True
    for key, value in values.items():
        if key.startswith("tradepulse.protection.") and key.endswith(
            ("auto-fallback-armed", "auto_fallback_armed")
        ):
            return _parse_bool_text(value, False)
    return False


def analyze_network_imports(source: str) -> list[str]:
    """静态分析源码 import，返回命中的网络模块名列表（空列表表示通过）。"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ["<syntax-error>"]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = str(alias.name).split(".", 1)[0].lower()
                if root in FORBIDDEN_NETWORK_MODULES:
                    found.add(str(alias.name))
        elif isinstance(node, ast.ImportFrom):
            module = str(node.module or "")
            root = module.split(".", 1)[0].lower()
            if root in FORBIDDEN_NETWORK_MODULES:
                found.add(module)
    return sorted(found)


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[bool, str, str]] = []

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        text = " ".join(str(detail).split())
        if len(text) > 500:
            text = text[:497] + "..."
        self.rows.append((bool(ok), name, text))

    @property
    def failed(self) -> bool:
        return any(not ok for ok, _, _ in self.rows)

    def print(self) -> None:
        for ok, name, detail in self.rows:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        passed = sum(1 for ok, _, _ in self.rows if ok)
        failed = len(self.rows) - passed
        print(f"Summary: {passed} passed, {failed} failed, {len(self.rows)} total")


def _short_list(items: list[str], limit: int = 4) -> str:
    if not items:
        return ""
    shown = items[:limit]
    suffix = f" (+{len(items) - limit} more)" if len(items) > limit else ""
    return "; ".join(shown) + suffix


def _dec(value: Any, path: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{path} is missing or not a decimal")
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{path} is not a valid decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{path} is not finite")
    return result


def _dec_or_none(value: Any, path: str) -> Decimal | None:
    if value is None:
        return None
    return _dec(value, path)


def _close(left: Decimal, right: Decimal) -> bool:
    if left == right:
        return True
    scale = max(Decimal(1), abs(left), abs(right))
    return abs(left - right) <= REL_TOL * scale


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# 脱敏扫描
# ---------------------------------------------------------------------------

FORBIDDEN_KEY_PARTS = (
    "apikey", "api_key", "apisecret", "api_secret", "secret", "passphrase",
    "password", "authorization", "accesstoken", "access_token", "refreshtoken",
    "refresh_token", "internaltoken", "x-internal-token", "dc-access",
    "privatekey", "private_key", "jwt", "cookie",
)
FORBIDDEN_VALUE_RE = re.compile(
    r"(?i)(dc-access-|bearer\s+[a-z0-9._\-]{8,}|-----begin [a-z ]*private key-----)"
)


def _scan_forbidden(value: Any, path: str = "$") -> list[str]:
    findings: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            key_norm = key_text.lower().replace("-", "").replace("_", "")
            for part in FORBIDDEN_KEY_PARTS:
                part_norm = part.lower().replace("-", "").replace("_", "")
                if part_norm and part_norm in key_norm:
                    findings.append(f"forbidden field at {path}.{key_text}")
                    break
            findings.extend(_scan_forbidden(item, f"{path}.{key_text}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            findings.extend(_scan_forbidden(item, f"{path}[{index}]"))
    elif isinstance(value, str) and FORBIDDEN_VALUE_RE.search(value):
        findings.append(f"forbidden credential-like value at {path}")
    return findings


# ---------------------------------------------------------------------------
# --preflight
# ---------------------------------------------------------------------------


def run_preflight(expect_armed: str) -> int:
    print("AC-7 preflight (read-only, offline; environment variable values are never printed)")
    report = Report()
    try:
        _run_preflight_checks(expect_armed, report)
    except Exception as exc:  # noqa: BLE001 - fail-closed; never echo paths/values
        report.add(
            "preflight.fail_closed",
            False,
            f"unexpected {type(exc).__name__} during preflight; failing closed "
            "(paths and environment values not printed)",
        )
    report.print()
    return 0 if not report.failed else 1


def _run_preflight_checks(expect_armed: str, report: Report) -> None:
    for name in REQUIRED_ENV_NAMES:
        present = _env_set(name)
        report.add(f"env.{name}", present, "set" if present else "unset or empty (value not printed)")
    for name in OPTIONAL_ENV_NAMES:
        present = _env_set(name)
        print(f"[INFO] env.{name}: {'set' if present else 'unset or empty'}")

    yaml_values: dict[str, str] = {}
    yaml_error: str | None = None
    try:
        yaml_values = read_application_yaml_defaults()
    except Exception as exc:  # noqa: BLE001 - OSError(ENOENT) 等必须 fail-closed
        yaml_error = type(exc).__name__
    report.add(
        "config.application_yml.readable",
        yaml_error is None,
        (
            "application.yml defaults read (paths/values not printed)"
            if yaml_error is None
            else f"failed to read application.yml defaults: {yaml_error} "
            "(path and values not printed)"
        ),
    )
    yaml_real_submit, yaml_real_submit_state = _yaml_switch_state(
        yaml_values, ("tradepulse.deepcoin.real-submit-armed",)
    )
    yaml_scan_armed = _yaml_protection_scan_default(yaml_values)
    yaml_auto_fallback_armed = _yaml_protection_auto_fallback_default(yaml_values)
    yaml_exchange_allow_mainnet, yaml_exchange_allow_mainnet_state = (
        _yaml_switch_state(yaml_values, ("tradepulse.exchange.allow-mainnet",))
    )
    yaml_ladder_allow_book_live, yaml_ladder_allow_book_live_state = (
        _yaml_switch_state(yaml_values, ("tradepulse.ladder.allow-book-live",))
    )
    protection_cfg = {
        key: value
        for key, value in sorted(yaml_values.items())
        if key.startswith("tradepulse.protection.")
        and not any(
            part in key.lower()
            for part in ("secret", "token", "password", "credential")
        )
    }
    print(
        "[INFO] config.application_yml.protection: "
        + (
            ", ".join(f"{key}={value}" for key, value in protection_cfg.items())
            if protection_cfg
            else "none"
        )
    )

    real_submit_value, real_submit_state = _env_switch_state(
        "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED",
        true_tokens=PY_CI_TRUE_TOKENS,
        false_tokens=PY_CI_FALSE_TOKENS,
        case_insensitive=True,
    )
    effective_real_submit = (
        yaml_real_submit if real_submit_state == "unset" else real_submit_value
    )
    scan_value, scan_state = _env_switch_state(
        "TRADEPULSE_PROTECTION_SCAN_ARMED",
        true_tokens=PY_CI_TRUE_TOKENS,
        false_tokens=PY_CI_FALSE_TOKENS,
        case_insensitive=True,
    )
    effective_scan_armed = yaml_scan_armed if scan_state == "unset" else scan_value
    auto_fallback_value, auto_fallback_state = _env_switch_state(
        "TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED",
        true_tokens=PY_CI_TRUE_TOKENS,
        false_tokens=PY_CI_FALSE_TOKENS,
        case_insensitive=True,
    )
    effective_auto_fallback_armed = (
        yaml_auto_fallback_armed
        if auto_fallback_state == "unset"
        else auto_fallback_value
    )
    allow_mainnet_value, allow_mainnet_state = _env_switch_state(
        "TRADEPULSE_ALLOW_MAINNET",
        true_tokens=PY_EXACT_TRUE_TOKENS,
        false_tokens=PY_EXACT_FALSE_TOKENS,
    )
    effective_allow_mainnet = allow_mainnet_value
    live_trading_value, live_trading_state = _env_switch_state(
        "TRADEPULSE_LIVE_TRADING",
        true_tokens=PY_EXACT_TRUE_TOKENS,
        false_tokens=PY_EXACT_FALSE_TOKENS,
    )
    effective_live_trading = live_trading_value
    exchange_mainnet_value, exchange_mainnet_state = _env_switch_state(
        "TRADEPULSE_EXCHANGE_ALLOW_MAINNET",
        true_tokens=SPRING_CI_TRUE_TOKENS,
        false_tokens=SPRING_CI_FALSE_TOKENS,
        case_insensitive=True,
    )
    effective_exchange_allow_mainnet = (
        yaml_exchange_allow_mainnet
        if exchange_mainnet_state == "unset"
        else exchange_mainnet_value
    )
    ladder_value, ladder_state = _env_switch_state(
        "TRADEPULSE_LADDER_ALLOW_BOOK_LIVE",
        true_tokens=SPRING_CI_TRUE_TOKENS,
        false_tokens=SPRING_CI_FALSE_TOKENS,
        case_insensitive=True,
    )
    effective_ladder_allow_book_live = (
        yaml_ladder_allow_book_live if ladder_state == "unset" else ladder_value
    )

    report.add(
        "config.allow_mainnet_valid",
        allow_mainnet_state == "valid",
        (
            "TRADEPULSE_ALLOW_MAINNET set to a valid boolean (value not printed)"
            if allow_mainnet_state == "valid"
            else (
                "TRADEPULSE_ALLOW_MAINNET unset or empty (value not printed)"
                if allow_mainnet_state == "unset"
                else "TRADEPULSE_ALLOW_MAINNET has an invalid boolean value (value not printed)"
            )
        ),
    )
    invalid_switches: list[str] = []
    if real_submit_state == "invalid":
        invalid_switches.append("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED")
    if scan_state == "invalid":
        invalid_switches.append("TRADEPULSE_PROTECTION_SCAN_ARMED")
    if auto_fallback_state == "invalid":
        invalid_switches.append("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED")
    if live_trading_state == "invalid":
        invalid_switches.append("TRADEPULSE_LIVE_TRADING")
    if exchange_mainnet_state == "invalid":
        invalid_switches.append("TRADEPULSE_EXCHANGE_ALLOW_MAINNET")
    if ladder_state == "invalid":
        invalid_switches.append("TRADEPULSE_LADDER_ALLOW_BOOK_LIVE")
    if yaml_real_submit_state == "invalid":
        invalid_switches.append("tradepulse.deepcoin.real-submit-armed")
    if yaml_exchange_allow_mainnet_state == "invalid":
        invalid_switches.append("tradepulse.exchange.allow-mainnet")
    if yaml_ladder_allow_book_live_state == "invalid":
        invalid_switches.append("tradepulse.ladder.allow-book-live")
    report.add(
        "config.switch_values",
        not invalid_switches,
        (
            "all boolean switch values valid"
            if not invalid_switches
            else "invalid boolean value for: "
            + ", ".join(invalid_switches)
            + " (values not printed)"
        ),
    )

    print(
        "[INFO] config.switches: "
        f"real_submit_armed={str(effective_real_submit).lower()} "
        f"(env_set={str(_env_set('TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED')).lower()}, "
        f"yaml_default={str(yaml_real_submit).lower()}), "
        f"allow_mainnet={str(effective_allow_mainnet).lower()}, "
        f"protection_scan_armed={str(effective_scan_armed).lower()} "
        f"(yaml_default={str(yaml_scan_armed).lower()}), "
        f"protection_auto_fallback_armed={str(effective_auto_fallback_armed).lower()} "
        f"(yaml_default={str(yaml_auto_fallback_armed).lower()}), "
        f"live_trading={str(effective_live_trading).lower()}, "
        f"exchange_allow_mainnet={str(effective_exchange_allow_mainnet).lower()}, "
        f"ladder_allow_book_live={str(effective_ladder_allow_book_live).lower()}"
    )

    expected = expect_armed == "armed"
    report.add(
        f"armed.expect_{expect_armed}",
        effective_real_submit == expected,
        f"effective_armed={str(effective_real_submit).lower()} "
        f"(env_set={str(_env_set('TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED')).lower()}, "
        f"yaml_default={str(yaml_real_submit).lower()}; value not printed)",
    )

    base_present = _env_set("TRADEPULSE_DEEPCOIN_BASE_URL")
    loopback = _base_url_loopback()
    print(
        "[INFO] deepcoin.base_url: "
        f"{'set' if base_present else 'unset or empty'}, "
        f"loopback={str(loopback).lower()} (host value not printed)"
    )
    internal_token_empty = not _env_set("TRADEPULSE_INTERNAL_TOKEN")
    credential_env_present = _env_set("TRADEPULSE_SECRETS_AES_KEY")
    print(
        "[INFO] config.internal_token_empty: "
        f"{str(internal_token_empty).lower()}"
    )
    print(
        "[INFO] config.credentials_env: "
        f"secrets_key_present={str(credential_env_present).lower()} "
        "(name/boolean only, value not printed)"
    )

    switches_detail = (
        f"real_submit_armed={str(effective_real_submit).lower()}, "
        f"allow_mainnet={str(effective_allow_mainnet).lower()}, "
        f"protection_scan_armed={str(effective_scan_armed).lower()}, "
        f"protection_auto_fallback_armed={str(effective_auto_fallback_armed).lower()}, "
        f"live_trading={str(effective_live_trading).lower()}, "
        f"exchange_allow_mainnet={str(effective_exchange_allow_mainnet).lower()}, "
        f"ladder_allow_book_live={str(effective_ladder_allow_book_live).lower()}, "
        f"loopback={str(loopback).lower()}, "
        f"internal_token_empty={str(internal_token_empty).lower()}, "
        f"credentials_env_present={str(credential_env_present).lower()}, "
        f"yaml: real-submit-armed={str(yaml_real_submit).lower()}, "
        f"scan-armed={str(yaml_scan_armed).lower()}, "
        f"auto-fallback-armed={str(yaml_auto_fallback_armed).lower()}, "
        f"exchange-allow-mainnet={str(yaml_exchange_allow_mainnet).lower()}, "
        f"ladder-allow-book-live={str(yaml_ladder_allow_book_live).lower()}"
    )
    if expect_armed == "disarmed":
        disarmed = not (
            effective_real_submit
            or effective_allow_mainnet
            or effective_scan_armed
            or effective_auto_fallback_armed
            or effective_live_trading
            or effective_exchange_allow_mainnet
            or effective_ladder_allow_book_live
        )
        report.add(
            "write_path.disarmed_by_design",
            disarmed,
            switches_detail
            + (
                "; all real write switches false"
                if disarmed
                else "; at least one real write switch/config is enabled"
            ),
        )
    else:
        write_allowed = effective_real_submit and (
            loopback or effective_allow_mainnet
        )
        report.add(
            "write_path.send_allowed",
            write_allowed,
            switches_detail
            + f", send_allowed_would_be={str(write_allowed).lower()}",
        )

    protection_switch_on = effective_scan_armed or effective_auto_fallback_armed
    # 扫描真正门控是 real_execution.send_allowed() = 主开关开 且 (回环基址 或 allow_mainnet)。
    scan_would_run = effective_real_submit and (
        loopback or effective_allow_mainnet
    )
    report.add(
        "protection.switch_requires_main_switch",
        (not protection_switch_on) or scan_would_run,
        (
            f"protection_scan_armed={str(effective_scan_armed).lower()}, "
            f"protection_auto_fallback_armed={str(effective_auto_fallback_armed).lower()}, "
            f"real_submit_armed={str(effective_real_submit).lower()}, "
            f"send_allowed_would_be={str(scan_would_run).lower()}"
            + (
                "; protection switch enabled but the scan would not run "
                "(send_allowed() is false: real submit off, or non-loopback base URL "
                "without allow_mainnet); scan would be skipped_not_armed=1"
                if protection_switch_on and not scan_would_run
                else ""
            )
        ),
    )

    try:
        source_text = SCRIPT_SOURCE_PATH.read_text(encoding="utf-8")
        network_imports = analyze_network_imports(source_text)
    except Exception as exc:  # noqa: BLE001 - OSError 等必须 fail-closed，只报类型名
        network_imports = [f"<source-unreadable:{type(exc).__name__}>"]
    report.add(
        "network.none",
        not network_imports,
        (
            "static analysis of this script source: no network modules imported"
            if not network_imports
            else f"forbidden network imports: {', '.join(network_imports)}"
        ),
    )


# ---------------------------------------------------------------------------
# --verify
# ---------------------------------------------------------------------------


def _expected_combo(direction: Any, effect: Any) -> tuple[str, str] | None:
    key = (str(direction or "").upper(), str(effect or "").upper())
    return EXPECTED_SIDE_POS_SIDE.get(key)


def _orders_by_public_id(orders: list[Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    mapping: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for index, order in enumerate(orders):
        if not isinstance(order, dict):
            errors.append(f"orders[{index}] is not an object")
            continue
        public_id = order.get("orderPublicId")
        if not _nonempty(public_id):
            continue
        if public_id in mapping:
            errors.append(f"duplicate orderPublicId {public_id}")
        mapping[public_id] = order
    return mapping, errors


def _fills_by_order(fills: list[Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for fill in fills:
        if not isinstance(fill, dict):
            continue
        order_id = str(fill.get("orderPublicId") or "")
        grouped.setdefault(order_id, []).append(fill)
    return grouped


def _sum_fills(rows: list[dict[str, Any]]) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    contracts = Decimal("0")
    base = Decimal("0")
    fee = Decimal("0")
    realized = Decimal("0")
    weighted = Decimal("0")
    for row in rows:
        c = _dec(row.get("contracts"), "fills.contracts")
        px = _dec(row.get("price"), "fills.price")
        contracts += c
        base += _dec(row.get("baseQuantity"), "fills.baseQuantity")
        fee += _dec(row.get("fee"), "fills.fee")
        realized += _dec(row.get("realizedPnl"), "fills.realizedPnl")
        weighted += c * px
    avg = (weighted / contracts) if contracts > 0 else Decimal("0")
    return contracts, base, fee, realized, avg


def verify_evidence(data: Any) -> Report:
    report = Report()
    if not isinstance(data, dict):
        report.add("evidence.object", False, "top-level JSON must be an object")
        return report

    schema_ok = data.get("schemaVersion") == SCHEMA_VERSION and data.get("kind") == EVIDENCE_KIND
    report.add(
        "schema.version",
        schema_ok,
        f"schemaVersion={data.get('schemaVersion')!r}, kind={data.get('kind')!r}",
    )

    forbidden = _scan_forbidden(data)
    report.add(
        "sanitized.no_secret_fields",
        not forbidden,
        "no forbidden credential fields/patterns" if not forbidden else _short_list(forbidden),
    )

    orders = data.get("orders") if isinstance(data.get("orders"), list) else []
    fills = data.get("fills") if isinstance(data.get("fills"), list) else []
    protections = data.get("protections") if isinstance(data.get("protections"), list) else []
    account = data.get("account") if isinstance(data.get("account"), dict) else {}
    task = data.get("task") if isinstance(data.get("task"), dict) else {}
    accounting = data.get("accounting") if isinstance(data.get("accounting"), dict) else {}
    disable = data.get("disableCheck") if isinstance(data.get("disableCheck"), dict) else {}

    orders_by_id, order_map_errors = _orders_by_public_id(orders)
    fills_grouped = _fills_by_order(fills)

    # 1) task/account basics
    errors: list[str] = []
    if not task:
        errors.append("task object missing")
    else:
        for key in ("publicId", "instrumentId", "instId", "executionConnectionPublicId"):
            if not _nonempty(task.get(key)):
                errors.append(f"task.{key} missing")
        if task.get("executionChannel") != "REAL":
            errors.append(f"task.executionChannel={task.get('executionChannel')!r} != 'REAL'")
        if task.get("direction") not in ("LONG", "SHORT"):
            errors.append(f"task.direction={task.get('direction')!r}")
    if not account:
        errors.append("account object missing")
    else:
        if not _nonempty(account.get("accountPublicId")):
            errors.append("account.accountPublicId missing")
        if account.get("mode") != "LIVE":
            errors.append(f"account.mode={account.get('mode')!r} != 'LIVE'")
        if account.get("assetClass") != "CRYPTO":
            errors.append(f"account.assetClass={account.get('assetClass')!r}")
        if account.get("currency") != "USDT":
            errors.append(f"account.currency={account.get('currency')!r} != 'USDT'")
    report.add("evidence.account_task", not errors, _short_list(errors) or "task/account present")

    # 2) orders identity
    errors = list(order_map_errors)
    if not orders:
        errors.append("orders is empty")
    if not any(isinstance(o, dict) and o.get("positionEffect") == "OPEN" for o in orders):
        errors.append("no OPEN entry order")
    seen_public: set[str] = set()
    seen_client: set[str] = set()
    seen_venue: set[str] = set()
    for index, order in enumerate(orders):
        if not isinstance(order, dict):
            continue
        for key in ("orderPublicId", "clientOrderId", "venueOrderId", "orderSource",
                    "orderType", "positionEffect", "direction", "side", "status"):
            if not _nonempty(order.get(key)):
                errors.append(f"orders[{index}].{key} missing")
        public_id = order.get("orderPublicId")
        if _nonempty(public_id):
            if public_id in seen_public:
                errors.append(f"duplicate orderPublicId {public_id}")
            seen_public.add(public_id)
        client_id = order.get("clientOrderId")
        if _nonempty(client_id):
            if client_id in seen_client:
                errors.append(f"duplicate clientOrderId {client_id}")
            seen_client.add(client_id)
        venue_id = order.get("venueOrderId")
        if _nonempty(venue_id):
            if venue_id in seen_venue:
                errors.append(f"duplicate venueOrderId {venue_id}")
            seen_venue.add(venue_id)
        if order.get("direction") not in ("LONG", "SHORT"):
            errors.append(f"orders[{index}].direction invalid")
        if order.get("positionEffect") not in ("OPEN", "CLOSE"):
            errors.append(f"orders[{index}].positionEffect invalid")
        if order.get("positionEffect") == "OPEN" and task.get("direction") and \
                order.get("direction") != task.get("direction"):
            errors.append(f"orders[{index}] OPEN direction != task.direction")
        if order.get("status") not in ORDER_STATUSES:
            errors.append(f"orders[{index}].status={order.get('status')!r}")
    report.add("orders.present_identity", not errors, _short_list(errors) or f"orders={len(orders)}")

    # 3) fills integrity
    errors = []
    if not fills:
        errors.append("fills is empty")
    seen_trade_ids: dict[str, int] = {}
    for index, fill in enumerate(fills):
        if not isinstance(fill, dict):
            errors.append(f"fills[{index}] is not an object")
            continue
        for key in ("venue", "venueTradeId", "orderPublicId", "clientOrderId",
                    "venueOrderId", "direction", "positionEffect", "side", "posSide",
                    "contracts", "baseQuantity", "price", "fee", "feeCcy", "realizedPnl"):
            if fill.get(key) is None or (isinstance(fill.get(key), str) and not fill.get(key).strip()):
                errors.append(f"fills[{index}].{key} missing")
        if fill.get("venue") != "DEEPCOIN":
            errors.append(f"fills[{index}].venue={fill.get('venue')!r} != 'DEEPCOIN'")
        trade_id = fill.get("venueTradeId")
        if _nonempty(trade_id):
            if trade_id in seen_trade_ids:
                errors.append(
                    f"duplicate venueTradeId {trade_id} (fills[{seen_trade_ids[trade_id]}] & fills[{index}])"
                )
            else:
                seen_trade_ids[trade_id] = index
        if fill.get("feeCcy") != "USDT":
            errors.append(f"fills[{index}].feeCcy={fill.get('feeCcy')!r} != 'USDT'")
        order = orders_by_id.get(str(fill.get("orderPublicId") or ""))
        if order is None:
            errors.append(f"fills[{index}] references unknown orderPublicId {fill.get('orderPublicId')!r}")
        else:
            for key in ("clientOrderId", "venueOrderId", "direction", "positionEffect"):
                if str(fill.get(key)) != str(order.get(key)):
                    errors.append(f"fills[{index}].{key} != order.{key}")
        combo = _expected_combo(fill.get("direction"), fill.get("positionEffect"))
        if combo is None:
            errors.append(f"fills[{index}] unsupported direction/positionEffect")
        else:
            side = str(fill.get("side") or "").lower()
            pos_side = str(fill.get("posSide") or "").lower()
            if (side, pos_side) != combo:
                errors.append(
                    f"fills[{index}] side/posSide={side}/{pos_side} != expected {combo}"
                )
        try:
            contracts = _dec(fill.get("contracts"), f"fills[{index}].contracts")
            if contracts <= 0 or contracts != contracts.to_integral_value():
                errors.append(f"fills[{index}].contracts must be a positive integer")
            price = _dec(fill.get("price"), f"fills[{index}].price")
            if price <= 0:
                errors.append(f"fills[{index}].price must be positive")
            fee = _dec(fill.get("fee"), f"fills[{index}].fee")
            if fee < 0:
                errors.append(f"fills[{index}].fee must be non-negative")
            _dec(fill.get("realizedPnl"), f"fills[{index}].realizedPnl")
            if order is not None:
                cv = _dec(order.get("contractValue"), f"orders[{index}].contractValue")
                base = _dec(fill.get("baseQuantity"), f"fills[{index}].baseQuantity")
                if not _close(base, contracts * cv):
                    errors.append(
                        f"fills[{index}].baseQuantity != contracts*contractValue "
                        f"({base} != {contracts * cv})"
                    )
        except ValueError as exc:
            errors.append(str(exc))
    report.add("fills.integrity", not errors, _short_list(errors) or f"fills={len(fills)}")

    # 4) order amounts/status/fill totals
    errors = []
    for index, order in enumerate(orders):
        if not isinstance(order, dict):
            continue
        public_id = str(order.get("orderPublicId") or f"#{index}")
        try:
            contracts = _dec(order.get("contracts"), f"orders[{index}].contracts")
            cv = _dec(order.get("contractValue"), f"orders[{index}].contractValue")
            quantity = _dec(order.get("quantity"), f"orders[{index}].quantity")
            filled_field = _dec(order.get("filledContracts"), f"orders[{index}].filledContracts")
            fee_field = _dec(order.get("feeTotal"), f"orders[{index}].feeTotal")
            if contracts <= 0 or contracts != contracts.to_integral_value():
                errors.append(f"order {public_id} contracts not positive integer")
            if cv <= 0:
                errors.append(f"order {public_id} contractValue not positive")
            if quantity <= 0:
                errors.append(f"order {public_id} quantity must be positive")
            if order.get("orderSource") == "PROTECTION":
                if not _close(quantity, contracts * cv):
                    errors.append(f"protection order {public_id} quantity != contracts*contractValue")
            if filled_field < 0 or filled_field > contracts:
                errors.append(f"order {public_id} filledContracts out of range")
            if fee_field < 0:
                errors.append(f"order {public_id} feeTotal negative")
            combo = _expected_combo(order.get("direction"), order.get("positionEffect"))
            if combo is not None:
                expected_side = EXPECTED_ORDER_SIDE[(str(order.get("direction")).upper(),
                                                     str(order.get("positionEffect")).upper())]
                if str(order.get("side") or "").upper() != expected_side:
                    errors.append(f"order {public_id} side={order.get('side')!r} != {expected_side}")
            if order.get("orderSource") == "PROTECTION" and order.get("status") == "NEW":
                errors.append(f"protection order {public_id} must never be NEW")
            rows = fills_grouped.get(public_id, [])
            sum_c, sum_base, sum_fee, _sum_r, weighted_avg = _sum_fills(rows)
            if not _close(filled_field, sum_c):
                errors.append(f"order {public_id} filledContracts != fills sum ({filled_field} != {sum_c})")
            if not _close(fee_field, sum_fee):
                errors.append(f"order {public_id} feeTotal != fills fee sum ({fee_field} != {sum_fee})")
            if sum_c > contracts:
                errors.append(f"order {public_id} fills contracts {sum_c} > order contracts {contracts}")
            if order.get("status") == "FILLED":
                if not _close(sum_c, contracts):
                    errors.append(f"order {public_id} FILLED but fills sum {sum_c} != {contracts}")
                if sum_base > quantity and not _close(sum_base, quantity):
                    errors.append(f"order {public_id} FILLED fills base {sum_base} > quantity {quantity}")
            if order.get("status") == "REJECTED" and sum_c != 0:
                errors.append(f"order {public_id} REJECTED but has fills")
            avg_field = _dec_or_none(order.get("avgFillPx"), f"orders[{index}].avgFillPx")
            if sum_c > 0:
                if avg_field is None or not _close(avg_field, weighted_avg):
                    errors.append(
                        f"order {public_id} avgFillPx={avg_field} != fills weighted avg {weighted_avg}"
                    )
            if fee_field > 0 and order.get("feeCcy") != "USDT":
                errors.append(f"order {public_id} feeCcy != USDT")
        except ValueError as exc:
            errors.append(str(exc))
    report.add("orders.amounts_status", not errors, _short_list(errors) or f"orders={len(orders)}")

    # 5) accounting checks
    errors = []
    total_fee = Decimal("0")
    total_realized = Decimal("0")
    try:
        for fill in fills:
            if isinstance(fill, dict):
                total_fee += _dec(fill.get("fee"), "fills.fee")
                total_realized += _dec(fill.get("realizedPnl"), "fills.realizedPnl")
        fees_total = _dec(accounting.get("feesTotal"), "accounting.feesTotal")
        realized_total = _dec(accounting.get("realizedPnlTotal"), "accounting.realizedPnlTotal")
        if not _close(fees_total, total_fee):
            errors.append(f"accounting.feesTotal {fees_total} != fills fee sum {total_fee}")
        if not _close(realized_total, total_realized):
            errors.append(
                f"accounting.realizedPnlTotal {realized_total} != fills realized sum {total_realized}"
            )
    except ValueError as exc:
        errors.append(str(exc))
    report.add("accounting.match_fills", not errors, _short_list(errors) or "fees/realizedPnL match fills")

    errors = []
    try:
        cash_before = _dec(accounting.get("cashBefore"), "accounting.cashBefore")
        cash_after = _dec(accounting.get("cashAfter"), "accounting.cashAfter")
        fees_total = _dec(accounting.get("feesTotal"), "accounting.feesTotal")
        realized_total = _dec(accounting.get("realizedPnlTotal"), "accounting.realizedPnlTotal")
        margin_net = _dec(accounting.get("marginNetChange"), "accounting.marginNetChange")
        expected_cash = cash_before + realized_total - fees_total + margin_net
        if not _close(cash_after, expected_cash):
            errors.append(
                f"cashAfter {cash_after} != cashBefore + realizedPnl - fees + marginNetChange "
                f"({expected_cash})"
            )
        if margin_net != 0:
            errors.append(f"marginNetChange {margin_net} != 0 for flat position evidence")
    except ValueError as exc:
        errors.append(str(exc))
    report.add("accounting.cash_reconcile", not errors, _short_list(errors) or "cash change reconciles")

    errors = []
    try:
        pos_before = _dec(account.get("positionQuantityBefore"), "account.positionQuantityBefore")
        pos_after = _dec(account.get("positionQuantityAfter"), "account.positionQuantityAfter")
        open_base = Decimal("0")
        close_base = Decimal("0")
        for fill in fills:
            if not isinstance(fill, dict):
                continue
            effect = str(fill.get("positionEffect") or "").upper()
            base = _dec(fill.get("baseQuantity"), "fills.baseQuantity")
            if effect == "OPEN":
                open_base += base
            elif effect == "CLOSE":
                close_base += base
        net_position = open_base - close_base
        if not _close(pos_after, Decimal("0")):
            errors.append(f"account.positionQuantityAfter {pos_after} != 0")
        if not _close(net_position, pos_after):
            errors.append(f"openBase-closeBase {net_position} != positionQuantityAfter {pos_after}")
        if not _close(pos_before, open_base):
            errors.append(f"positionQuantityBefore {pos_before} != open fills base {open_base}")
    except ValueError as exc:
        errors.append(str(exc))
    report.add("accounting.position_flat", not errors, _short_list(errors) or "position flows reconcile to zero")

    errors = []
    try:
        venue_before = _dec(account.get("venueBalanceBefore"), "account.venueBalanceBefore")
        venue_after = _dec(account.get("venueBalanceAfter"), "account.venueBalanceAfter")
        venue_delta = venue_after - venue_before
        cash_before = _dec(accounting.get("cashBefore"), "accounting.cashBefore")
        cash_after = _dec(accounting.get("cashAfter"), "accounting.cashAfter")
        cash_delta = cash_after - cash_before
        if not _close(venue_delta, cash_delta):
            errors.append(
                f"venue balance delta {venue_delta} != local cash delta {cash_delta}"
            )
    except ValueError as exc:
        errors.append(str(exc))
    report.add("accounting.venue_balance", not errors, _short_list(errors) or "venue balance delta matches local cash delta")

    # 6) protection checks
    protections_ok = bool(protections) and all(isinstance(p, dict) for p in protections)
    if not protections_ok:
        report.add("protections.present_identity", False, "protections missing or malformed")
        report.add("protections.entry_link", False, "protections missing or malformed")
        report.add("protections.price_direction", False, "protections missing or malformed")
        report.add("protections.legs_integrity", False, "protections missing or malformed")
        report.add("protections.leg_fills_total", False, "protections missing or malformed")
        report.add("protections.two_leg_mutex", False, "protections missing or malformed")
        report.add("protections.close_state", False, "protections missing or malformed")
    else:
        errors = []
        seen_protection_ids: set[str] = set()
        for index, protection in enumerate(protections):
            public_id = protection.get("publicId")
            if not _nonempty(public_id):
                errors.append(f"protections[{index}].publicId missing")
            elif public_id in seen_protection_ids:
                errors.append(f"duplicate protection publicId {public_id}")
            else:
                seen_protection_ids.add(public_id)
            if protection.get("status") not in PROTECTION_STATUSES:
                errors.append(f"protection {public_id} status={protection.get('status')!r}")
            if protection.get("fallbackMode") not in ("FULL_CLOSE", "ALERT_ONLY"):
                errors.append(f"protection {public_id} fallbackMode={protection.get('fallbackMode')!r}")
            if protection.get("direction") not in ("LONG", "SHORT"):
                errors.append(f"protection {public_id} direction invalid")
            if protection.get("closePath") not in CLOSE_PATHS:
                errors.append(f"protection {public_id} closePath={protection.get('closePath')!r}")
            if not isinstance(protection.get("legs"), list):
                errors.append(f"protection {public_id} legs must be list")
            if not isinstance(protection.get("events"), list):
                errors.append(f"protection {public_id} events must be list")
        report.add(
            "protections.present_identity",
            not errors,
            _short_list(errors) or f"protections={len(protections)}",
        )

        # entry link
        errors = []
        for index, protection in enumerate(protections):
            public_id = protection.get("publicId")
            try:
                entry = orders_by_id.get(str(protection.get("entryOrderPublicId") or ""))
                if entry is None:
                    errors.append(f"protection {public_id} entry order not found")
                    continue
                if entry.get("positionEffect") != "OPEN":
                    errors.append(f"protection {public_id} entry order is not OPEN")
                if entry.get("direction") != protection.get("direction"):
                    errors.append(f"protection {public_id} direction != entry order direction")
                if task.get("direction") and protection.get("direction") != task.get("direction"):
                    errors.append(f"protection {public_id} direction != task.direction")
                position_qty = _dec(protection.get("positionQuantity"), f"protection {public_id}.positionQuantity")
                contracts = _dec(protection.get("contracts"), f"protection {public_id}.contracts")
                cv = _dec(protection.get("contractValue"), f"protection {public_id}.contractValue")
                if contracts <= 0 or contracts != contracts.to_integral_value():
                    errors.append(f"protection {public_id} contracts not positive integer")
                if cv <= 0:
                    errors.append(f"protection {public_id} contractValue not positive")
                if not _close(position_qty, contracts * cv):
                    errors.append(f"protection {public_id} positionQuantity != contracts*contractValue")
                entry_rows = fills_grouped.get(str(entry.get("orderPublicId") or ""), [])
                entry_contracts, entry_base, _ef, _er, _ea = _sum_fills(entry_rows)
                if entry_contracts <= 0:
                    errors.append(f"protection {public_id} entry order has no fills")
                if not _close(entry_base, position_qty):
                    errors.append(
                        f"protection {public_id} positionQuantity {position_qty} != entry fills base {entry_base}"
                    )
            except ValueError as exc:
                errors.append(str(exc))
        report.add("protections.entry_link", not errors, _short_list(errors) or "entry links and quantities ok")

        # trigger direction
        errors = []
        for index, protection in enumerate(protections):
            public_id = protection.get("publicId")
            try:
                direction = protection.get("direction")
                entry_price = _dec(protection.get("entryPrice"), f"protection {public_id}.entryPrice")
                stop = _dec_or_none(protection.get("stopPrice"), f"protection {public_id}.stopPrice")
                tp = _dec_or_none(protection.get("takeProfitPrice"), f"protection {public_id}.takeProfitPrice")
                if entry_price <= 0:
                    errors.append(f"protection {public_id} entryPrice must be positive")
                if stop is None and tp is None:
                    errors.append(f"protection {public_id} stopPrice and takeProfitPrice both null")
                if stop is not None and stop <= 0:
                    errors.append(f"protection {public_id} stopPrice must be positive")
                if tp is not None and tp <= 0:
                    errors.append(f"protection {public_id} takeProfitPrice must be positive")
                if direction == "LONG":
                    if stop is not None and not stop < entry_price:
                        errors.append(f"protection {public_id} LONG stop must be < entryPrice")
                    if tp is not None and not tp > entry_price:
                        errors.append(f"protection {public_id} LONG takeProfit must be > entryPrice")
                elif direction == "SHORT":
                    if stop is not None and not stop > entry_price:
                        errors.append(f"protection {public_id} SHORT stop must be > entryPrice")
                    if tp is not None and not tp < entry_price:
                        errors.append(f"protection {public_id} SHORT takeProfit must be < entryPrice")
                else:
                    errors.append(f"protection {public_id} direction invalid")
            except ValueError as exc:
                errors.append(str(exc))
        report.add("protections.price_direction", not errors, _short_list(errors) or "stop/takeProfit direction ok")

        # legs integrity
        errors = []
        seen_leg_client_ids: set[str] = set()
        for protection in protections:
            public_id = protection.get("publicId")
            direction = protection.get("direction")
            cv = Decimal("0")
            try:
                cv = _dec(protection.get("contractValue"), f"protection {public_id}.contractValue")
            except ValueError as exc:
                errors.append(str(exc))
            stop_price = protection.get("stopPrice")
            tp_price = protection.get("takeProfitPrice")
            seen_generation: set[tuple[str, int]] = set()
            legs = protection.get("legs") if isinstance(protection.get("legs"), list) else []
            for leg in legs:
                if not isinstance(leg, dict):
                    errors.append(f"protection {public_id} leg is not object")
                    continue
                leg_type = str(leg.get("legType") or "")
                client_id = leg.get("clientOrderId")
                attempt_raw = leg.get("attemptNo")
                try:
                    if leg_type not in LEG_TYPES:
                        errors.append(f"protection {public_id} invalid legType {leg_type!r}")
                    if not _is_int(attempt_raw) or attempt_raw < 1:
                        errors.append(f"protection {public_id} {leg_type} attemptNo must be positive integer")
                        attempt = -1
                    else:
                        attempt = attempt_raw
                    gen = (leg_type, attempt)
                    if gen in seen_generation:
                        errors.append(f"protection {public_id} duplicate leg generation {gen}")
                    seen_generation.add(gen)
                    if not _nonempty(client_id) or not CLIENT_ORDER_ID_RE.fullmatch(str(client_id)):
                        errors.append(f"protection {public_id} {leg_type} clientOrderId format invalid: {client_id!r}")
                    else:
                        if str(client_id) in seen_leg_client_ids:
                            errors.append(f"duplicate leg clientOrderId {client_id}")
                        seen_leg_client_ids.add(str(client_id))
                        marker = str(client_id)[10]
                        expected_marker = "S" if leg_type == "STOP_LOSS" else "T"
                        if marker != expected_marker:
                            errors.append(
                                f"protection {public_id} {leg_type} clientOrderId marker {marker} != {expected_marker}"
                            )
                    if leg.get("status") not in LEG_STATUSES:
                        errors.append(f"protection {public_id} {leg_type} status={leg.get('status')!r}")
                    trigger_price = _dec(leg.get("triggerPrice"), "leg.triggerPrice")
                    if leg_type == "STOP_LOSS":
                        if stop_price is None or not _close(trigger_price, _dec(stop_price, "protection.stopPrice")):
                            errors.append(f"protection {public_id} STOP_LOSS triggerPrice != stopPrice")
                    elif leg_type == "TAKE_PROFIT":
                        if tp_price is None or not _close(trigger_price, _dec(tp_price, "protection.takeProfitPrice")):
                            errors.append(f"protection {public_id} TAKE_PROFIT triggerPrice != takeProfitPrice")
                    contracts = _dec(leg.get("contracts"), "leg.contracts")
                    if contracts <= 0 or contracts != contracts.to_integral_value():
                        errors.append(f"protection {public_id} {leg_type} contracts not positive integer")
                    base_qty = _dec(leg.get("baseQuantity"), "leg.baseQuantity")
                    if not _close(base_qty, contracts * cv):
                        errors.append(f"protection {public_id} {leg_type} baseQuantity != contracts*contractValue")
                    filled = _dec(leg.get("filledContracts"), "leg.filledContracts")
                    if filled < 0 or filled > contracts:
                        errors.append(f"protection {public_id} {leg_type} filledContracts out of range")
                    if filled != filled.to_integral_value():
                        errors.append(f"protection {public_id} {leg_type} filledContracts not integer")
                    fee_total = _dec(leg.get("feeTotal"), "leg.feeTotal")
                    if fee_total < 0:
                        errors.append(f"protection {public_id} {leg_type} feeTotal negative")
                    realized = _dec(leg.get("realizedPnl"), "leg.realizedPnl")
                    if filled > 0 or fee_total > 0:
                        if leg.get("feeCcy") != "USDT":
                            errors.append(f"protection {public_id} {leg_type} feeCcy != USDT")
                    avg_fill = _dec_or_none(leg.get("avgFillPx"), "leg.avgFillPx")
                    order_public_id = leg.get("orderPublicId")
                    leg_rows = fills_grouped.get(str(order_public_id), []) if _nonempty(order_public_id) else []
                    if not _nonempty(order_public_id) and filled > 0:
                        errors.append(f"protection {public_id} {leg_type} has fills but no orderPublicId")
                    if _nonempty(order_public_id):
                        leg_order = orders_by_id.get(str(order_public_id))
                        if leg_order is None:
                            errors.append(f"protection {public_id} {leg_type} orderPublicId not found")
                        else:
                            if leg_order.get("orderSource") != "PROTECTION":
                                errors.append(f"protection {public_id} {leg_type} orderSource != PROTECTION")
                            if leg_order.get("positionEffect") != "CLOSE":
                                errors.append(f"protection {public_id} {leg_type} order positionEffect != CLOSE")
                            if leg_order.get("orderType") != "MARKET":
                                errors.append(f"protection {public_id} {leg_type} orderType != MARKET")
                            if leg_order.get("status") == "NEW":
                                errors.append(f"protection {public_id} {leg_type} order must never be NEW")
                    sum_c, sum_base, sum_fee, sum_realized, sum_avg = _sum_fills(leg_rows)
                    if not _close(filled, sum_c):
                        errors.append(f"protection {public_id} {leg_type} filledContracts != leg fills sum")
                    if not _close(filled * cv, sum_base):
                        errors.append(f"protection {public_id} {leg_type} filled base != leg fills base sum")
                    if not _close(fee_total, sum_fee):
                        errors.append(f"protection {public_id} {leg_type} feeTotal != leg fills fee sum")
                    if not _close(realized, sum_realized):
                        errors.append(f"protection {public_id} {leg_type} realizedPnl != leg fills sum")
                    leg_status = str(leg.get("status") or "").upper()
                    if filled > 0:
                        if avg_fill is None or not _close(avg_fill, sum_avg):
                            errors.append(f"protection {public_id} {leg_type} avgFillPx != fills weighted avg")
                    if leg_status == "FILLED":
                        if not _close(filled, contracts) or not _close(sum_c, contracts):
                            errors.append(f"protection {public_id} {leg_type} FILLED but filled != contracts")
                    elif leg_status == "TRIGGERED":
                        if filled >= contracts:
                            errors.append(f"protection {public_id} {leg_type} TRIGGERED but fully filled")
                        if filled < 0:
                            errors.append(f"protection {public_id} {leg_type} negative filled")
                    else:
                        if filled != 0 or sum_c != 0:
                            errors.append(
                                f"protection {public_id} {leg_type} status {leg_status} but filledContracts != 0"
                            )
                except ValueError as exc:
                    errors.append(str(exc))
        report.add("protections.legs_integrity", not errors, _short_list(errors) or "legs/order/fill consistency ok")

        # leg fills total per protection
        errors = []
        for protection in protections:
            public_id = protection.get("publicId")
            close_path = protection.get("closePath")
            try:
                position_qty = _dec(protection.get("positionQuantity"), f"protection {public_id}.positionQuantity")
                contracts = _dec(protection.get("contracts"), f"protection {public_id}.contracts")
                legs = protection.get("legs") if isinstance(protection.get("legs"), list) else []
                leg_order_ids = {
                    str(l.get("orderPublicId"))
                    for l in legs
                    if isinstance(l, dict) and _nonempty(l.get("orderPublicId"))
                }
                leg_rows = [
                    f for f in fills
                    if isinstance(f, dict) and str(f.get("orderPublicId") or "") in leg_order_ids
                ]
                leg_contracts, leg_base, _lf, _lr, _la = _sum_fills(leg_rows)
                if leg_contracts > contracts or leg_base > position_qty:
                    errors.append(
                        f"protection {public_id} leg fills exceed protected quantity "
                        f"(contracts {leg_contracts} vs {contracts}, base {leg_base} vs {position_qty})"
                    )
                if close_path == "PROTECTION_LEG":
                    if not _close(leg_base, position_qty) or not _close(leg_contracts, contracts):
                        errors.append(
                            f"protection {public_id} PROTECTION_LEG leg fills total "
                            f"({leg_contracts} contracts / {leg_base} base) != protected "
                            f"({contracts} / {position_qty})"
                        )
                elif close_path == "FALLBACK_CLOSE":
                    fallback_public = protection.get("fallbackOrderPublicId")
                    fallback_order = orders_by_id.get(str(fallback_public or "")) if _nonempty(fallback_public) else None
                    if fallback_order is None:
                        candidates = [
                            o for o in orders
                            if isinstance(o, dict)
                            and o.get("positionEffect") == "CLOSE"
                            and o.get("orderSource") != "PROTECTION"
                        ]
                        fallback_order = candidates[0] if candidates else None
                    if fallback_order is None:
                        errors.append(f"protection {public_id} FALLBACK_CLOSE has no fallback close order")
                    else:
                        fb_rows = fills_grouped.get(str(fallback_order.get("orderPublicId") or ""), [])
                        _fc, fb_base, _ff, _fr, _fa = _sum_fills(fb_rows)
                        if not _close(fb_base, position_qty):
                            errors.append(
                                f"protection {public_id} fallback close fills base {fb_base} != {position_qty}"
                            )
                elif close_path == "MANUAL_CLOSE":
                    candidates = [
                        o for o in orders
                        if isinstance(o, dict)
                        and o.get("positionEffect") == "CLOSE"
                        and o.get("orderSource") != "PROTECTION"
                    ]
                    matched = False
                    for order in candidates:
                        _oc, o_base, _of, _or_, _oa = _sum_fills(
                            fills_grouped.get(str(order.get("orderPublicId") or ""), [])
                        )
                        if _close(o_base, position_qty):
                            matched = True
                            break
                    if not matched:
                        errors.append(f"protection {public_id} MANUAL_CLOSE close fills base != {position_qty}")
                elif close_path == "NONE":
                    errors.append(f"protection {public_id} closePath NONE in flat AC-7 evidence")
                else:
                    errors.append(f"protection {public_id} unknown closePath {close_path!r}")
            except ValueError as exc:
                errors.append(str(exc))
        report.add("protections.leg_fills_total", not errors, _short_list(errors) or "leg fill totals/close path ok")

        # two-leg mutual exclusion
        errors = []
        for protection in protections:
            public_id = protection.get("publicId")
            try:
                cv = _dec(protection.get("contractValue"), f"protection {public_id}.contractValue")
                contracts = _dec(protection.get("contracts"), f"protection {public_id}.contracts")
                position_qty = _dec(protection.get("positionQuantity"), f"protection {public_id}.positionQuantity")
                legs = [l for l in (protection.get("legs") or []) if isinstance(l, dict)]
                filled_legs = []
                for leg in legs:
                    filled = _dec(leg.get("filledContracts"), "leg.filledContracts")
                    if filled > 0:
                        filled_legs.append((leg, filled))
                if not filled_legs:
                    if protection.get("closePath") == "PROTECTION_LEG":
                        errors.append(f"protection {public_id} PROTECTION_LEG but no leg fills")
                elif len(filled_legs) > 1:
                    total_contracts = sum((c for _leg, c in filled_legs), Decimal("0"))
                    total_base = total_contracts * cv
                    if total_contracts > contracts or total_base > position_qty:
                        errors.append(
                            f"protection {public_id} both legs filled exceed protected quantity "
                            f"(total contracts {total_contracts} > {contracts})"
                        )
                    # else: truthfully recorded both-leg fills within position; allowed
                else:
                    filled_leg, _filled = filled_legs[0]
                    for leg in legs:
                        if leg is filled_leg:
                            continue
                        sibling_status = str(leg.get("status") or "").upper()
                        if sibling_status in LIVE_LEG_STATUSES:
                            errors.append(
                                f"protection {public_id} sibling {leg.get('legType')} "
                                f"still {sibling_status} after other leg filled"
                            )
                        elif sibling_status not in ("CANCELLED", "REJECTED"):
                            errors.append(
                                f"protection {public_id} sibling {leg.get('legType')} "
                                f"unexpected status {sibling_status}"
                            )
            except ValueError as exc:
                errors.append(str(exc))
        report.add("protections.two_leg_mutex", not errors, _short_list(errors) or "two-leg mutex/no oversell ok")

        # close state/events
        errors = []
        for protection in protections:
            public_id = protection.get("publicId")
            close_path = protection.get("closePath")
            events = protection.get("events") if isinstance(protection.get("events"), list) else []
            event_types = {
                str(e.get("eventType"))
                for e in events
                if isinstance(e, dict) and _nonempty(e.get("eventType"))
            }
            if not events:
                errors.append(f"protection {public_id} events empty")
            if "registered" not in event_types:
                errors.append(f"protection {public_id} events missing registered")
            if close_path in ("PROTECTION_LEG", "FALLBACK_CLOSE", "MANUAL_CLOSE"):
                if protection.get("status") != "CLOSED":
                    errors.append(f"protection {public_id} status != CLOSED for closed path")
                if not _nonempty(protection.get("closedAt")):
                    errors.append(f"protection {public_id} closedAt missing")
                if "closed" not in event_types:
                    errors.append(f"protection {public_id} events missing closed")
            if close_path == "PROTECTION_LEG":
                for required in ("leg_triggered", "fill_booked"):
                    if required not in event_types:
                        errors.append(f"protection {public_id} events missing {required}")
                legs = [l for l in (protection.get("legs") or []) if isinstance(l, dict)]
                if any(str(l.get("status") or "").upper() == "CANCELLED" for l in legs):
                    if "sibling_cancelled" not in event_types:
                        errors.append(f"protection {public_id} events missing sibling_cancelled")
            if close_path == "FALLBACK_CLOSE":
                if "fallback_filled" not in event_types:
                    errors.append(f"protection {public_id} events missing fallback_filled")
                if not _nonempty(protection.get("fallbackOrderPublicId")):
                    errors.append(f"protection {public_id} fallbackOrderPublicId missing")
        report.add("protections.close_state", not errors, _short_list(errors) or "closed state/events ok")

    # 7) disable check
    errors = []
    if not disable:
        errors.append("disableCheck object missing")
    else:
        if not _nonempty(disable.get("disabledAt")):
            errors.append("disableCheck.disabledAt missing")
        if not _is_int(disable.get("newSubmissionsAfterDisable")):
            errors.append("disableCheck.newSubmissionsAfterDisable must be integer")
        elif disable.get("newSubmissionsAfterDisable") != 0:
            errors.append(
                f"disableCheck.newSubmissionsAfterDisable={disable.get('newSubmissionsAfterDisable')} != 0"
            )
    report.add("disableCheck.no_new_submissions", not errors, _short_list(errors) or "no new submissions after disable")

    return report


def _load_evidence(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    return json.loads(text, parse_float=Decimal)


def verify_file(path: Path, heading: str | None = None) -> int:
    print(heading or f"AC-7 offline evidence verification (no network, no DB): {path}")
    try:
        data = _load_evidence(path)
    except FileNotFoundError:
        print(f"[FAIL] evidence.load: file not found: {path}")
        print("Summary: 0 passed, 1 failed, 1 total")
        return 1
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        # 只输出异常类型/位置，不回显可能含敏感信息的文件内容
        print(f"[FAIL] evidence.load: cannot parse JSON: {type(exc).__name__}")
        print("Summary: 0 passed, 1 failed, 1 total")
        return 1
    report = verify_evidence(data)
    report.print()
    return 0 if not report.failed else 1


# ---------------------------------------------------------------------------
# 内置假数据（--rehearsal；也可作为脱敏样例模板的数据来源）
# ---------------------------------------------------------------------------


def build_rehearsal_evidence() -> dict[str, Any]:
    """全部为占位假数据；不得作为真实 AC-7 证据。"""
    account_pub = "00000000-0000-4000-8000-000000000001"
    task_pub = "00000000-0000-4000-8000-000000000002"
    connection_pub = "00000000-0000-4000-8000-000000000003"
    entry_order_pub = "00000000-0000-4000-8000-000000000101"
    sl_order_pub = "00000000-0000-4000-8000-000000000102"
    tp_order_pub = "00000000-0000-4000-8000-000000000103"
    protection_pub = "00000000-0000-4000-8000-000000000201"
    entry_client = "TP000000000000000001"
    sl_client = "TPP0000001S001"
    tp_client = "TPP0000001T001"
    return {
        "schemaVersion": 1,
        "kind": "ac7_offline_evidence",
        "generatedAt": "2026-12-22T00:10:00Z",
        "environment": "TESTNET_OR_DEMO_PLACEHOLDER",
        "note": "Placeholder fake data only; no real credentials, accounts, orders or network.",
        "account": {
            "accountPublicId": account_pub,
            "mode": "LIVE",
            "assetClass": "CRYPTO",
            "currency": "USDT",
            "venueBalanceBefore": "1000",
            "venueBalanceAfter": "1029.811",
            "positionQuantityBefore": "0.003",
            "positionQuantityAfter": "0",
        },
        "task": {
            "publicId": task_pub,
            "instrumentId": "BINANCE:SWAP:BTC-USDT",
            "instId": "BTC-USDT-SWAP",
            "direction": "LONG",
            "executionChannel": "REAL",
            "executionConnectionPublicId": connection_pub,
        },
        "orders": [
            {
                "orderPublicId": entry_order_pub,
                "clientOrderId": entry_client,
                "venueOrderId": "DEMO-ORD-ENTRY-0001",
                "orderSource": "PLAN",
                "orderType": "MARKET",
                "positionEffect": "OPEN",
                "direction": "LONG",
                "side": "BUY",
                "status": "FILLED",
                "contracts": "3",
                "contractValue": "0.001",
                "quantity": "0.003",
                "filledContracts": "3",
                "price": "100000",
                "avgFillPx": "100000",
                "feeTotal": "0.09",
                "feeCcy": "USDT",
                "createdAt": "2026-12-22T00:00:00Z",
            },
            {
                "orderPublicId": sl_order_pub,
                "clientOrderId": sl_client,
                "venueOrderId": "DEMO-ORD-SL-0001",
                "orderSource": "PROTECTION",
                "orderType": "MARKET",
                "positionEffect": "CLOSE",
                "direction": "LONG",
                "side": "SELL",
                "status": "CANCELLED",
                "contracts": "3",
                "contractValue": "0.001",
                "quantity": "0.003",
                "filledContracts": "0",
                "price": "90000",
                "avgFillPx": None,
                "feeTotal": "0",
                "feeCcy": "USDT",
                "createdAt": "2026-12-22T00:00:05Z",
            },
            {
                "orderPublicId": tp_order_pub,
                "clientOrderId": tp_client,
                "venueOrderId": "DEMO-ORD-TP-0001",
                "orderSource": "PROTECTION",
                "orderType": "MARKET",
                "positionEffect": "CLOSE",
                "direction": "LONG",
                "side": "SELL",
                "status": "FILLED",
                "contracts": "3",
                "contractValue": "0.001",
                "quantity": "0.003",
                "filledContracts": "3",
                "price": "110000",
                "avgFillPx": "110000",
                "feeTotal": "0.099",
                "feeCcy": "USDT",
                "createdAt": "2026-12-22T00:00:05Z",
            },
        ],
        "fills": [
            {
                "venue": "DEEPCOIN",
                "venueTradeId": "DEMO-TRADE-ENTRY-0001",
                "orderPublicId": entry_order_pub,
                "clientOrderId": entry_client,
                "venueOrderId": "DEMO-ORD-ENTRY-0001",
                "direction": "LONG",
                "positionEffect": "OPEN",
                "side": "buy",
                "posSide": "long",
                "contracts": "3",
                "baseQuantity": "0.003",
                "price": "100000",
                "fee": "0.09",
                "feeCcy": "USDT",
                "realizedPnl": "0",
                "tradeTime": "2026-12-22T00:00:01Z",
            },
            {
                "venue": "DEEPCOIN",
                "venueTradeId": "DEMO-TRADE-TP-0001",
                "orderPublicId": tp_order_pub,
                "clientOrderId": tp_client,
                "venueOrderId": "DEMO-ORD-TP-0001",
                "direction": "LONG",
                "positionEffect": "CLOSE",
                "side": "sell",
                "posSide": "long",
                "contracts": "3",
                "baseQuantity": "0.003",
                "price": "110000",
                "fee": "0.099",
                "feeCcy": "USDT",
                "realizedPnl": "30",
                "tradeTime": "2026-12-22T00:05:00Z",
            },
        ],
        "protections": [
            {
                "publicId": protection_pub,
                "status": "CLOSED",
                "fallbackMode": "FULL_CLOSE",
                "direction": "LONG",
                "entryOrderPublicId": entry_order_pub,
                "entryPrice": "100000",
                "stopPrice": "90000",
                "takeProfitPrice": "110000",
                "positionQuantity": "0.003",
                "contracts": "3",
                "contractValue": "0.001",
                "closePath": "PROTECTION_LEG",
                "fallbackOrderPublicId": None,
                "createdAt": "2026-12-22T00:00:00Z",
                "closedAt": "2026-12-22T00:05:00Z",
                "legs": [
                    {
                        "legType": "STOP_LOSS",
                        "attemptNo": 1,
                        "clientOrderId": sl_client,
                        "venueOrderId": "DEMO-ORD-SL-0001",
                        "orderPublicId": sl_order_pub,
                        "status": "CANCELLED",
                        "triggerPrice": "90000",
                        "contracts": "3",
                        "baseQuantity": "0.003",
                        "filledContracts": "0",
                        "avgFillPx": None,
                        "feeTotal": "0",
                        "feeCcy": None,
                        "realizedPnl": "0",
                        "errorCode": None,
                        "lastError": None,
                        "submittedAt": "2026-12-22T00:00:05Z",
                        "openedAt": "2026-12-22T00:00:05Z",
                        "triggeredAt": None,
                        "filledAt": None,
                        "cancelledAt": "2026-12-22T00:05:00Z",
                    },
                    {
                        "legType": "TAKE_PROFIT",
                        "attemptNo": 1,
                        "clientOrderId": tp_client,
                        "venueOrderId": "DEMO-ORD-TP-0001",
                        "orderPublicId": tp_order_pub,
                        "status": "FILLED",
                        "triggerPrice": "110000",
                        "contracts": "3",
                        "baseQuantity": "0.003",
                        "filledContracts": "3",
                        "avgFillPx": "110000",
                        "feeTotal": "0.099",
                        "feeCcy": "USDT",
                        "realizedPnl": "30",
                        "errorCode": None,
                        "lastError": None,
                        "submittedAt": "2026-12-22T00:00:05Z",
                        "openedAt": "2026-12-22T00:00:05Z",
                        "triggeredAt": "2026-12-22T00:05:00Z",
                        "filledAt": "2026-12-22T00:05:00Z",
                        "cancelledAt": None,
                    },
                ],
                "events": [
                    {"eventType": "registered", "actor": "SYSTEM"},
                    {"eventType": "attach_started", "actor": "SYSTEM"},
                    {"eventType": "leg_created", "actor": "SYSTEM"},
                    {"eventType": "leg_submitted", "actor": "SYSTEM"},
                    {"eventType": "leg_accepted", "actor": "SYSTEM"},
                    {"eventType": "attached", "actor": "SYSTEM"},
                    {"eventType": "leg_triggered", "actor": "SYSTEM"},
                    {"eventType": "sibling_cancelled", "actor": "SYSTEM"},
                    {"eventType": "fill_booked", "actor": "SYSTEM"},
                    {"eventType": "closed", "actor": "SYSTEM"},
                ],
            }
        ],
        "accounting": {
            "cashBefore": "1000",
            "cashAfter": "1029.811",
            "feesTotal": "0.189",
            "realizedPnlTotal": "30",
            "marginNetChange": "0",
        },
        "disableCheck": {
            "disabledAt": "2026-12-22T00:06:00Z",
            "newSubmissionsAfterDisable": 0,
            "note": "Placeholder fake data: no new real submissions after disable.",
        },
    }


# ---------------------------------------------------------------------------
# --rehearsal
# ---------------------------------------------------------------------------


def run_rehearsal() -> int:
    print("AC-7 rehearsal: built-in fake evidence only (no PG/network); NOT real AC-7 evidence")
    good_data = build_rehearsal_evidence()
    with tempfile.TemporaryDirectory(prefix="ac7-rehearsal-") as tmp:
        tmp_dir = Path(tmp)
        good_path = tmp_dir / "ac7_rehearsal_good.json"
        good_path.write_text(
            json.dumps(good_data, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        print("")
        print("== rehearsal step 1: verify built-in good fake evidence (must PASS) ==")
        good_exit = verify_file(good_path, heading=f"verify {good_path}")

        bad_data = copy.deepcopy(good_data)
        bad_data["fills"][1]["venueTradeId"] = bad_data["fills"][0]["venueTradeId"]
        bad_data["accounting"]["cashAfter"] = "1000"
        bad_data["disableCheck"]["newSubmissionsAfterDisable"] = 1
        bad_path = tmp_dir / "ac7_rehearsal_corrupted.json"
        bad_path.write_text(
            json.dumps(bad_data, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        print("")
        print("== rehearsal step 2: verify deliberately corrupted evidence (must FAIL) ==")
        bad_exit = verify_file(bad_path, heading=f"verify {bad_path}")

    ok_good = good_exit == 0
    ok_bad_rejected = bad_exit != 0
    print("")
    if ok_good and ok_bad_rejected:
        print(
            "Rehearsal PASS: good fake evidence accepted (exit 0); corrupted evidence rejected "
            f"(exit {bad_exit}). This only proves the checker wiring; it does NOT replace real AC-7."
        )
        return 0
    print(
        f"Rehearsal FAIL: good_exit={good_exit} (expected 0), "
        f"corrupted_exit={bad_exit} (expected non-zero)"
    )
    return 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "AC-7 offline preparation: plan, env preflight, evidence verification, rehearsal. "
            "Pure stdlib; no network; never prints environment variable values."
        )
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", action="store_true", help="print AC-7 steps and checklist")
    group.add_argument("--preflight", action="store_true", help="read-only env preflight (names/booleans only)")
    group.add_argument("--verify", metavar="EVIDENCE_JSON", help="verify exported redacted evidence offline")
    group.add_argument("--rehearsal", action="store_true", help="generate fake evidence to temp and verify (plus corrupted rejection)")
    parser.add_argument(
        "--expect-armed",
        choices=("armed", "disarmed"),
        default="disarmed",
        help="expected TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED state for --preflight (default: disarmed)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.plan:
        print(PLAN_TEXT.rstrip())
        return 0
    if args.preflight:
        return run_preflight(args.expect_armed)
    if args.verify:
        return verify_file(Path(args.verify))
    if args.rehearsal:
        return run_rehearsal()
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
