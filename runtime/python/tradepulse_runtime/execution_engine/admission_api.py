"""Java 后端内部真实执行准入接口客户端（fail-closed）。

调用 ``POST {TRADEPULSE_RISK_API_BASE_URL}/internal/v1/execution/admission``，
请求体 ``{"orderId": <orders.id>}``，请求头 ``X-Internal-Token``，超时取
``TRADEPULSE_RISK_API_TIMEOUT_SEC``（默认 3 秒）。任何传输失败、非 200、
不可解析或缺少布尔 ``allowed`` 都按不允许处理，并给出 ``ADMISSION_UNAVAILABLE``
（fail-closed）；不抛异常给调用方。令牌只放请求头，不进日志或异常消息。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from tradepulse_runtime.execution_engine import risk_api

ADMISSION_PATH = "/internal/v1/execution/admission"
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT_SEC = 3.0
TOKEN_ENV_VAR = "TRADEPULSE_INTERNAL_TOKEN"
BASE_URL_ENV_VAR = "TRADEPULSE_RISK_API_BASE_URL"
TIMEOUT_ENV_VAR = "TRADEPULSE_RISK_API_TIMEOUT_SEC"

UNAVAILABLE_CHECK: dict[str, Any] = {"code": "ADMISSION_UNAVAILABLE", "passed": False}


@dataclass(frozen=True)
class AdmissionVerdict:
    allowed: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    snapshot: dict[str, Any] | None = None

    def blocking_code(self) -> str:
        for check in self.checks:
            if isinstance(check, dict) and check.get("passed") is False:
                code = check.get("code")
                if code:
                    return str(code)
        for check in self.checks:
            if isinstance(check, dict) and check.get("code"):
                return str(check["code"])
        return "ADMISSION_UNAVAILABLE" if not self.allowed and not self.checks else "ADMISSION_DENIED"


def _base_url() -> str:
    raw = os.environ.get(BASE_URL_ENV_VAR, "").strip()
    return (raw or risk_api.base_url() or DEFAULT_BASE_URL).rstrip("/")


def _timeout_sec() -> float:
    raw = os.environ.get(TIMEOUT_ENV_VAR, "").strip()
    if not raw:
        return risk_api.timeout_sec() or DEFAULT_TIMEOUT_SEC
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SEC
    return value if value > 0 else DEFAULT_TIMEOUT_SEC


def _post_admission(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> httpx.Response:
    """独立函数便于测试替换；每次新建短连接客户端。"""
    with httpx.Client(timeout=timeout) as client:
        return client.post(url, json=payload, headers=headers)


def _unavailable(detail: str | None = None) -> AdmissionVerdict:
    check: dict[str, Any] = dict(UNAVAILABLE_CHECK)
    if detail:
        check["detail"] = detail[:200]
    return AdmissionVerdict(allowed=False, checks=[check], snapshot=None)


def evaluate_order(order_id: int) -> AdmissionVerdict:
    """询问 Java 准入服务某订单是否允许发送；任何异常都 fail-closed。"""
    token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    if not token:
        return _unavailable(f"not configured: {TOKEN_ENV_VAR} is empty")
    try:
        payload = {"orderId": int(order_id)}
    except (TypeError, ValueError):
        return _unavailable("invalid orderId")
    try:
        response = _post_admission(
            _base_url() + ADMISSION_PATH,
            payload,
            {"X-Internal-Token": token},
            _timeout_sec(),
        )
    except httpx.HTTPError as ex:
        return _unavailable(f"request failed: {type(ex).__name__}")
    except Exception as ex:  # noqa: BLE001 - fetch must never break the worker
        return _unavailable(f"request error: {type(ex).__name__}")

    if response.status_code != 200:
        return _unavailable(f"HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError:
        return _unavailable("bad response: invalid JSON")
    if not isinstance(body, dict) or not isinstance(body.get("allowed"), bool):
        return _unavailable("bad response: missing boolean 'allowed'")
    checks_raw = body.get("checks")
    checks = (
        [item for item in checks_raw if isinstance(item, dict)]
        if isinstance(checks_raw, list)
        else []
    )
    snapshot = body.get("snapshot")
    snapshot_dict = snapshot if isinstance(snapshot, dict) else None
    return AdmissionVerdict(
        allowed=bool(body["allowed"]),
        checks=checks,
        snapshot=snapshot_dict,
    )
