"""Java 后端内部真实执行准入接口客户端（fail-closed）。

调用：
- ``POST {TRADEPULSE_RISK_API_BASE_URL}/internal/v1/execution/admission``：
  请求体 ``{"orderId": <orders.id>}``，返回短期授权与 gate 快照；
- ``POST {TRADEPULSE_RISK_API_BASE_URL}/internal/v1/execution/admission/consume``：
  请求体 ``{"orderId": <orders.id>, "token": "<permit>"}``，Java 在同一事务内
  复核门禁并 CAS 意图为 SENDING。

请求头 ``X-Internal-Token``，超时取 ``TRADEPULSE_RISK_API_TIMEOUT_SEC``（默认
3 秒）。任何传输失败、非 200、不可解析或缺少布尔 ``allowed`` 都按不允许处理
（evaluate 为 ``ADMISSION_UNAVAILABLE``，consume 为
``ADMISSION_CONSUME_UNAVAILABLE``）；不抛异常给调用方。内部令牌只放请求头，
不进日志或异常消息。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from tradepulse_runtime.execution_engine import risk_api

ADMISSION_PATH = "/internal/v1/execution/admission"
CONSUME_PATH = "/internal/v1/execution/admission/consume"
PROTECTION_ACTIONS_PATH = "/internal/v1/execution/protections/actions"
CONSUME_UNAVAILABLE = "ADMISSION_CONSUME_UNAVAILABLE"
CONSUME_BUSY = "ADMISSION_CONSUME_BUSY"
# 签发阶段行锁冲突（HTTP 200 + allowed=false）：可重试，回滚认领且不拒绝订单。
ISSUE_BUSY = "ADMISSION_ISSUE_BUSY"
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT_SEC = 3.0
# Java consume 的行锁等待上限为 3 秒（SET LOCAL lock_timeout）；HTTP 超时必须更长，
# 否则锁冲突时收不到可重试的 ADMISSION_CONSUME_BUSY，只会按不可用处理。
CONSUME_MIN_TIMEOUT_SEC = 5.0
TOKEN_ENV_VAR = "TRADEPULSE_INTERNAL_TOKEN"
BASE_URL_ENV_VAR = "TRADEPULSE_RISK_API_BASE_URL"
TIMEOUT_ENV_VAR = "TRADEPULSE_RISK_API_TIMEOUT_SEC"

UNAVAILABLE_CHECK: dict[str, Any] = {"code": "ADMISSION_UNAVAILABLE", "passed": False}
PERMIT_MISSING_CHECK: dict[str, Any] = {
    "code": "ADMISSION_PERMIT_MISSING",
    "passed": False,
}


@dataclass(frozen=True)
class Authorization:
    """Java 准入返回的短期发单授权（一次性 token + 门禁快照）。"""

    token: str
    expires_at: str | None = None
    gate: dict[str, Any] | None = None


@dataclass(frozen=True)
class AdmissionVerdict:
    allowed: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    snapshot: dict[str, Any] | None = None
    authorization: Authorization | None = None

    def has_failed_check(self, code: str) -> bool:
        """是否存在 passed=False 且 code 匹配的失败检查项。"""
        target = str(code)
        for check in self.checks:
            if (
                isinstance(check, dict)
                and check.get("passed") is False
                and str(check.get("code") or "") == target
            ):
                return True
        return False

    @property
    def issue_busy(self) -> bool:
        """签发阶段行锁冲突（ADMISSION_ISSUE_BUSY）是否导致本次不允许。"""
        return (not self.allowed) and self.has_failed_check(ISSUE_BUSY)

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


@dataclass(frozen=True)
class ConsumeVerdict:
    """Java consume 接口结果：允许消费或拒绝码/中文消息。"""

    allowed: bool
    code: str | None = None
    message_zh: str | None = None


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


@dataclass(frozen=True)
class ProtectionActionOutcome:
    """Java 保护动作接口结果（R29 C2/F-56）。

    - ``unavailable``：网络错误/超时/5xx，调用方保持动作 PENDING 退避重试；
    - ``permanent_failure``：HTTP 4xx（400/401/403/404/409/422 等）、200 但
      响应体不合约、或本地配置/入参错误，属于永久失败，不得无休止退避；
    - ``is_contract_response``：收到合约 200 响应（``applied`` 与 ``retryable``
      均为布尔）；此时按 ``applied``/``retryable``/``code`` 矩阵处理。
    """

    applied: bool
    code: str | None = None
    retryable: bool = False
    status_before: str | None = None
    status_after: str | None = None
    order_public_id: str | None = None
    unavailable_reason: str | None = None
    permanent_failure_reason: str | None = None
    http_status: int | None = None
    response_valid: bool = False
    raw: dict[str, Any] | None = None

    @property
    def unavailable(self) -> bool:
        return self.unavailable_reason is not None

    @property
    def permanent_failure(self) -> bool:
        return self.permanent_failure_reason is not None

    @property
    def is_contract_response(self) -> bool:
        return self.response_valid


def _action_unavailable(
    detail: str, *, http_status: int | None = None
) -> ProtectionActionOutcome:
    return ProtectionActionOutcome(
        applied=False,
        unavailable_reason=(detail or "UNAVAILABLE")[:200],
        http_status=http_status,
    )


def _action_permanent(
    detail: str,
    *,
    code: str | None = None,
    http_status: int | None = None,
) -> ProtectionActionOutcome:
    return ProtectionActionOutcome(
        applied=False,
        code=code,
        retryable=False,
        permanent_failure_reason=(detail or "PERMANENT_FAILURE")[:200],
        http_status=http_status,
    )


def _post_protection_action(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Response:
    """独立函数便于测试替换/注入 MockTransport；每次新建短连接客户端。"""
    with httpx.Client(timeout=timeout, transport=transport) as client:
        return client.post(url, json=payload, headers=headers)


def _response_code(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    raw = body.get("code")
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (str, int)) and str(raw).strip():
        return str(raw)
    return None


def request_protection_action(
    protection_public_id: Any,
    action: str,
    reason: str | None = None,
    idempotency_key: str | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
    base_url: str | None = None,
    token: str | None = None,
    timeout: float | None = None,
) -> ProtectionActionOutcome:
    """调用 Java 内部保护动作接口。

    HTTP 4xx 与 200 但响应体不合约是永久失败（``permanent_failure``）；
    仅 5xx/超时/网络错误按 ``unavailable`` 返回以便调用方退避重试。
    """
    internal_token = (
        str(token).strip()
        if token is not None
        else os.environ.get(TOKEN_ENV_VAR, "").strip()
    )
    if not internal_token:
        return _action_permanent(
            f"not configured: {TOKEN_ENV_VAR} is empty",
            code="NOT_CONFIGURED",
        )
    protection_text = str(protection_public_id or "").strip()
    action_text = str(action or "").strip()
    if not protection_text or not action_text:
        return _action_permanent(
            "invalid protectionPublicId or action",
            code="REQUEST_INVALID",
        )
    payload: dict[str, Any] = {
        "protectionPublicId": protection_text,
        "action": action_text,
        "reason": str(reason or ""),
    }
    if idempotency_key is not None:
        payload["idempotencyKey"] = str(idempotency_key)
    url_base = (
        str(base_url).rstrip("/") if base_url is not None else _base_url()
    )
    timeout_value = timeout if timeout is not None else _timeout_sec()
    try:
        response = _post_protection_action(
            url_base + PROTECTION_ACTIONS_PATH,
            payload,
            {"X-Internal-Token": internal_token},
            timeout_value,
            transport=transport,
        )
    except httpx.HTTPError as ex:
        return _action_unavailable(f"request failed: {type(ex).__name__}")
    except Exception as ex:  # noqa: BLE001
        return _action_unavailable(f"request error: {type(ex).__name__}")
    status_code = int(response.status_code)
    if 400 <= status_code < 500:
        body: Any = None
        try:
            body = response.json()
        except ValueError:
            body = None
        body_code = _response_code(body)
        return _action_permanent(
            f"HTTP {status_code}",
            code=body_code or f"HTTP_{status_code}",
            http_status=status_code,
        )
    if 500 <= status_code < 600:
        return _action_unavailable(
            f"HTTP {status_code}", http_status=status_code
        )
    if status_code != 200:
        # 仅 5xx/超时/网络错误可重试；其余非 200（如 3xx/204）按永久失败处理。
        return _action_permanent(
            f"unexpected HTTP {status_code}",
            code=f"HTTP_{status_code}",
            http_status=status_code,
        )
    try:
        body = response.json()
    except ValueError:
        return _action_permanent(
            "bad response: invalid JSON", http_status=status_code
        )
    if not isinstance(body, dict) or not isinstance(body.get("applied"), bool):
        return _action_permanent(
            "bad response: missing boolean 'applied'",
            http_status=status_code,
        )
    if not isinstance(body.get("retryable"), bool):
        return _action_permanent(
            "bad response: missing boolean 'retryable'",
            http_status=status_code,
        )
    code_raw = body.get("code")
    status_before_raw = body.get("statusBefore")
    status_after_raw = body.get("statusAfter")
    order_public_raw = body.get("orderPublicId")
    return ProtectionActionOutcome(
        applied=bool(body["applied"]),
        code=str(code_raw)
        if isinstance(code_raw, (str, int)) and not isinstance(code_raw, bool)
        else None,
        retryable=bool(body["retryable"]),
        status_before=(
            str(status_before_raw) if status_before_raw is not None else None
        ),
        status_after=(
            str(status_after_raw) if status_after_raw is not None else None
        ),
        order_public_id=(
            str(order_public_raw) if order_public_raw is not None else None
        ),
        http_status=status_code,
        response_valid=True,
        raw=body,
    )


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


def _parse_authorization(raw: Any) -> Authorization | None:
    """解析响应 authorization 对象；结构不合法返回 None（调用方 fail-closed）。"""
    if not isinstance(raw, dict):
        return None
    token = raw.get("token")
    if (
        not isinstance(token, str)
        or not token
        or token != token.strip()
        or len(token) > 512
        or any(ch.isspace() or ord(ch) < 32 for ch in token)
    ):
        return None
    if "expiresAt" in raw:
        expires_raw = raw.get("expiresAt")
    else:
        expires_raw = raw.get("expires_at")
    if expires_raw is not None and not isinstance(expires_raw, str):
        return None
    expires_at = expires_raw.strip() if isinstance(expires_raw, str) else None
    if isinstance(expires_raw, str) and not expires_at:
        return None
    gate_raw = raw.get("gate")
    if gate_raw is not None and not isinstance(gate_raw, dict):
        return None
    gate = dict(gate_raw) if isinstance(gate_raw, dict) else None
    return Authorization(token=token, expires_at=expires_at, gate=gate)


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
    authorization = _parse_authorization(body.get("authorization"))
    allowed = bool(body["allowed"])
    if allowed and authorization is None:
        check: dict[str, Any] = dict(PERMIT_MISSING_CHECK)
        check["detail"] = "allowed=true but authorization missing or invalid"
        checks = [check, *checks]
        allowed = False
    return AdmissionVerdict(
        allowed=allowed,
        checks=checks,
        snapshot=snapshot_dict,
        authorization=authorization,
    )


def _consume_unavailable(detail: str | None = None) -> ConsumeVerdict:
    return ConsumeVerdict(
        allowed=False,
        code=CONSUME_UNAVAILABLE,
        message_zh=detail[:200] if detail else None,
    )


def consume_order(order_id: int, token: str) -> ConsumeVerdict:
    """调用 Java 原子消费接口；任何传输/响应异常均 fail-closed。"""
    internal_token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    if not internal_token:
        return _consume_unavailable(f"not configured: {TOKEN_ENV_VAR} is empty")
    try:
        normalized_order_id = int(order_id)
    except (TypeError, ValueError):
        return _consume_unavailable("invalid orderId")
    if (
        not isinstance(token, str)
        or not token
        or token != token.strip()
        or len(token) > 512
        or any(ch.isspace() or ord(ch) < 32 for ch in token)
    ):
        return _consume_unavailable("invalid permit token")
    try:
        response = _post_admission(
            _base_url() + CONSUME_PATH,
            {"orderId": normalized_order_id, "token": token},
            {"X-Internal-Token": internal_token},
            max(_timeout_sec(), CONSUME_MIN_TIMEOUT_SEC),
        )
    except httpx.HTTPError as ex:
        return _consume_unavailable(f"request failed: {type(ex).__name__}")
    except Exception as ex:  # noqa: BLE001 - consume must never break the worker
        return _consume_unavailable(f"request error: {type(ex).__name__}")

    if response.status_code != 200:
        return _consume_unavailable(f"HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError:
        return _consume_unavailable("bad response: invalid JSON")
    if not isinstance(body, dict) or not isinstance(body.get("allowed"), bool):
        return _consume_unavailable("bad response: missing boolean 'allowed'")
    if body["allowed"]:
        return ConsumeVerdict(allowed=True)
    code_raw = body.get("code")
    code = (
        str(code_raw).strip()
        if isinstance(code_raw, str) and code_raw.strip()
        else "ADMISSION_CONSUME_DENIED"
    )
    message_raw = body.get("messageZh")
    if message_raw is None:
        message_raw = body.get("message")
    message_zh = str(message_raw) if message_raw is not None else None
    return ConsumeVerdict(allowed=False, code=code, message_zh=message_zh)
