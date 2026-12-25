"""Client for the Java backend's internal risk-limit evaluation API.

The limit matrix (risk tier, merged limits, sub-account quotas, session
windows) lives only in the Java backend; the Python execution engine just
calls ``POST {base}/internal/v1/risk/evaluate`` before creating an order.

Fail-closed by design: every failure mode (missing token, transport error,
timeout, non-200 status other than 422, non-JSON body, missing ``allowed``
field) raises :class:`RiskApiUnavailable` so callers can refuse to place the
order. A 422 response is a definitive risk refusal (``RISK_LIMIT_BREACH`` —
e.g. non-positive equity, trading not allowed), not a service fault: it is
returned as a normal ``allowed=false`` verdict with the refusal message as
the failing check's detail.

Configuration (environment variables):
  - ``TRADEPULSE_RISK_API_BASE_URL``  default ``http://127.0.0.1:8080``
    (read on every call)
  - ``TRADEPULSE_INTERNAL_TOKEN``     required; empty/whitespace = not configured
    (read on every call)
  - ``TRADEPULSE_RISK_API_TIMEOUT_SEC`` default ``3.0``
    (read once when the shared httpx.Client is lazily created; later env
    changes need ``reset_client()`` to take effect)

Besides the order itself the request carries optional context fields used by
the backend for blocked-signal alert dedup and snapshot rendering:
``clientOrderId`` / ``strategyId`` / ``mode`` / ``interval`` (all nullable;
``strategyId`` is a JSON integer, ``mode`` is uppercased, the others are sent
as-is). They are context only: the verdict always comes from the backend.

The token is only ever sent in the ``X-Internal-Token`` request header; it is
never logged and never included in exception messages.
"""

from __future__ import annotations

import os
import threading
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT_SEC = 3.0
EVALUATE_PATH = "/internal/v1/risk/evaluate"
TOKEN_ENV_VAR = "TRADEPULSE_INTERNAL_TOKEN"
BASE_URL_ENV_VAR = "TRADEPULSE_RISK_API_BASE_URL"
TIMEOUT_ENV_VAR = "TRADEPULSE_RISK_API_TIMEOUT_SEC"


class RiskApiUnavailable(RuntimeError):
    """Risk evaluation could not be completed; callers must fail closed.

    ``not_configured`` marks the "token missing" case so callers can log a
    dedicated setup hint. Messages carry only status codes / error type names.
    """

    not_configured: bool = False


_client: httpx.Client | None = None
_client_lock = threading.Lock()


def base_url() -> str:
    raw = os.environ.get(BASE_URL_ENV_VAR, "").strip()
    return raw or DEFAULT_BASE_URL


def timeout_sec() -> float:
    raw = os.environ.get(TIMEOUT_ENV_VAR, "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_SEC
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SEC
    return value if value > 0 else DEFAULT_TIMEOUT_SEC


def _create_client() -> httpx.Client:
    return httpx.Client(timeout=timeout_sec())


def client() -> httpx.Client:
    """Lazily created module-level httpx.Client (thread-safe)."""
    global _client
    if _client is None or _client.is_closed:
        with _client_lock:
            if _client is None or _client.is_closed:
                _client = _create_client()
    return _client


def reset_client() -> None:
    """Close and forget the shared client (tests / config reload)."""
    global _client
    with _client_lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:  # noqa: BLE001
                pass
        _client = None


def decimal_str(value: Any) -> str:
    """Plain decimal string, never scientific notation (``1E+2`` → ``100``)."""
    return format(Decimal(str(value).strip()), "f")


def _unavailable(message: str, *, not_configured: bool = False) -> RiskApiUnavailable:
    err = RiskApiUnavailable(message)
    err.not_configured = not_configured
    return err


def evaluate_order(
    *,
    account_id: int,
    instrument_id: str,
    side: str,
    qty: Any,
    price: Any,
    source: str = "SIGNAL",
    client_order_id: str | None = None,
    strategy_id: int | None = None,
    mode: str | None = None,
    interval: str | None = None,
) -> dict[str, Any]:
    """
    Ask the Java backend whether an order may be created. Returns the parsed
    200-response dict (with a boolean ``allowed`` field); a 422 refusal is
    normalized into an equivalent ``allowed=false`` verdict whose failing
    check carries the refusal message.

    ``client_order_id`` / ``strategy_id`` / ``mode`` / ``interval`` are
    optional context fields sent as ``clientOrderId`` / ``strategyId`` /
    ``mode`` / ``interval``: the backend uses ``clientOrderId`` as the
    dedup key for blocked-signal alerts and ``interval`` to render the
    snapshot chart; ``strategyId`` and ``mode`` are received but never
    influence the verdict. ``strategy_id`` is sent as a JSON integer (null
    when not given), ``mode`` is uppercased, ``client_order_id`` and
    ``interval`` are sent as-is (null when not given).

    Raises :class:`RiskApiUnavailable` on any failure; callers must treat
    "unavailable" as "not allowed" (fail closed).
    """
    token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    if not token:
        raise _unavailable(
            f"not configured: {TOKEN_ENV_VAR} is empty",
            not_configured=True,
        )

    try:
        payload = {
            "accountId": int(account_id),
            "instrumentId": str(instrument_id),
            "side": str(side).upper(),
            "qty": decimal_str(qty),
            "price": decimal_str(price),
            "stop": None,
            "leverage": None,
            "period": None,
            "source": str(source),
            "clientOrderId": client_order_id,
            "strategyId": None if strategy_id is None else int(strategy_id),
            "mode": None if mode is None else str(mode).upper(),
            "interval": interval,
        }
    except (InvalidOperation, ValueError, AttributeError, TypeError) as ex:
        raise _unavailable(f"invalid request value: {type(ex).__name__}") from ex

    try:
        response = client().post(
            base_url().rstrip("/") + EVALUATE_PATH,
            json=payload,
            headers={"X-Internal-Token": token},
        )
    except httpx.HTTPError as ex:
        raise _unavailable(f"request failed: {type(ex).__name__}") from ex

    if response.status_code == 422:
        # Definitive risk refusal ({"code": "RISK_LIMIT_BREACH", "message": …})
        # — not a service fault. Normalize it into an allowed=false verdict so
        # the caller logs a normal limit block with the refusal reason.
        detail = None
        try:
            refusal = response.json()
        except ValueError:
            refusal = None
        if isinstance(refusal, dict):
            raw = refusal.get("message")
            if isinstance(raw, str) and raw.strip():
                detail = raw.strip()
        if detail is None:
            detail = "HTTP 422"
        return {
            "allowed": False,
            "checks": [
                {
                    "code": "RISK_LIMIT_BREACH",
                    "pass": False,
                    "blocking": True,
                    "detail": detail,
                }
            ],
            "suggestions": [],
        }

    if response.status_code != 200:
        # 400 (bad request), 401 (token mismatch), 404 (token/account unknown),
        # 5xx (server error) — none of them is a usable verdict.
        raise _unavailable(f"evaluate rejected: HTTP {response.status_code}")

    try:
        body = response.json()
    except ValueError as ex:
        raise _unavailable("bad response: invalid JSON") from ex
    if not isinstance(body, dict) or not isinstance(body.get("allowed"), bool):
        raise _unavailable("bad response: missing boolean 'allowed'")
    return body
