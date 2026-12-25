"""Unit tests for the signal execution route gate (plan default vs legacy).

需求 §15.3 / D7: by default the Python execution engine must NOT place
signal orders (the backend plan chain does 信号 → 仓位计算 → 计划 → 自动执行);
TRADEPULSE_SIGNAL_EXECUTION_ROUTE=legacy restores the old fixed-qty ordering.
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from tradepulse_runtime.execution_engine import signal_route, signal_flow
from tradepulse_runtime.execution_engine.signal_flow import (
    drain_book_signals,
    drain_signals,
    handle_book_signal,
    handle_signal,
)
from tradepulse_runtime.execution_engine.signal_route import (
    ROUTE_ENV_VAR,
    signal_execution_route,
)

_ROUTE_LOG = "tradepulse_runtime.execution_engine.signal_route"


@pytest.fixture(autouse=True)
def clean_route_env(monkeypatch):
    """Baseline per test: no route env var, fresh invalid-value warning set."""
    monkeypatch.delenv(ROUTE_ENV_VAR, raising=False)
    monkeypatch.setattr(signal_route, "_WARNED_INVALID", set())


def _signal(**overrides):
    base = {
        "id": 1,
        "strategy_id": 10,
        "instrument_id": "BTCUSDT",
        "interval": "1h",
        "side": "BUY",
        "bar_time": datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc),
    }
    base.update(overrides)
    return base


def _book_signal(**overrides):
    base = {
        "id": 2,
        "strategy_id": None,
        "book_id": 20,
        "instrument_id": "BTCUSDT",
        "interval": "1h",
        "side": "BUY",
        "bar_time": datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc),
    }
    base.update(overrides)
    return base


def _paper_signal_env(mock_db):
    """Mock db for a PAPER signal that would otherwise insert an order."""
    mock_db.load_strategy.return_value = {
        "id": 10,
        "public_id": UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
        "user_id": 7,
        "asset_class": "CRYPTO",
        "status": "ACTIVE",
        "execution_json": {
            "mode": "PAPER",
            "accountPublicId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "qty": "0.5",
        },
    }
    mock_db.load_account_by_public_id.return_value = {
        "id": 99,
        "public_id": UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
        "user_id": 7,
        "mode": "PAPER",
        "asset_class": "CRYPTO",
    }
    mock_db.load_candle_close.return_value = Decimal("42000")
    mock_db.load_risk_block.return_value = None
    mock_db.insert_signal_order.return_value = True


def _paper_book_env(mock_db):
    """Mock db for a book signal that would otherwise insert an order."""
    mock_db.load_book.return_value = {
        "id": 20,
        "public_id": UUID("dddddddd-dddd-dddd-dddd-dddddddddddd"),
        "user_id": 7,
        "asset_class": "CRYPTO",
        "execution_enabled": True,
        "account_id": 99,
        "execution_mode": "PAPER",
        "connection_id": None,
    }
    mock_db.load_account.return_value = {
        "id": 99,
        "public_id": UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
        "user_id": 7,
        "mode": "PAPER",
        "asset_class": "CRYPTO",
    }
    mock_db.load_candle_close.return_value = Decimal("42000")
    mock_db.load_risk_block.return_value = None
    mock_db.insert_signal_order.return_value = True


# ---------------------------------------------------------------------------
# ① Default (env unset): handlers return before any DB read / risk call


def test_default_route_handle_signal_returns_before_any_db_or_risk_call():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db, patch(
        "tradepulse_runtime.execution_engine.signal_flow.risk_api"
    ) as mock_risk:
        handle_signal(conn, _signal())

        # 连接对象没有被做任何查询，db 完全未被触碰，风控 API 未被调用。
        assert conn.mock_calls == []
        assert mock_db.mock_calls == []
        assert mock_risk.mock_calls == []


def test_default_route_handle_book_signal_returns_before_any_db_or_risk_call():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db, patch(
        "tradepulse_runtime.execution_engine.signal_flow.risk_api"
    ) as mock_risk:
        handle_book_signal(conn, _book_signal())

        assert conn.mock_calls == []
        assert mock_db.mock_calls == []
        assert mock_risk.mock_calls == []


# ---------------------------------------------------------------------------
# ② Default: drains return 0 without scanning unprocessed signals


def test_default_route_drain_signals_returns_zero_without_scanning():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        assert drain_signals(conn) == 0
        assert drain_book_signals(conn) == 0
        assert mock_db.mock_calls == []
        assert conn.mock_calls == []


# ---------------------------------------------------------------------------
# ③ Explicit legacy: the old ordering behavior is preserved


def test_legacy_route_handle_signal_inserts_paper_order(monkeypatch):
    monkeypatch.setenv(ROUTE_ENV_VAR, "legacy")
    conn = MagicMock()
    pub = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db, patch(
        "tradepulse_runtime.execution_engine.signal_flow.risk_api"
    ) as mock_risk:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = {"allowed": True, "checks": []}

        handle_signal(conn, _signal(bar_time=bar))

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["account_id"] == 99
        assert kwargs["quantity"] == Decimal("0.5")
        assert kwargs["price"] == Decimal("42000")
        assert kwargs["client_order_id"] == (
            f"sig:{pub}:2026-08-10T12:00:00Z"
        )
        mock_risk.evaluate_order.assert_called_once()


def test_legacy_route_handle_book_signal_inserts_paper_order(monkeypatch):
    monkeypatch.setenv(ROUTE_ENV_VAR, "legacy")
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db, patch(
        "tradepulse_runtime.execution_engine.signal_flow.risk_api"
    ) as mock_risk:
        _paper_book_env(mock_db)
        mock_risk.evaluate_order.return_value = {"allowed": True, "checks": []}

        handle_book_signal(conn, _book_signal())

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["book_id"] == 20
        assert kwargs["strategy_id"] is None
        assert kwargs["quantity"] == signal_flow.BOOK_ORDER_QTY
        mock_risk.evaluate_order.assert_called_once()


def test_legacy_route_drain_signals_scans_and_handles(monkeypatch):
    monkeypatch.setenv(ROUTE_ENV_VAR, "legacy")
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db, patch(
        "tradepulse_runtime.execution_engine.signal_flow.risk_api"
    ) as mock_risk:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = {"allowed": True, "checks": []}
        mock_db.list_recent_unprocessed_signals.return_value = [_signal()]

        assert drain_signals(conn) == 1

        mock_db.list_recent_unprocessed_signals.assert_called_once()
        assert mock_db.insert_signal_order.call_count == 1


# ---------------------------------------------------------------------------
# ④ Invalid value: treated as plan, warns once per invalid value per process


def test_invalid_route_value_treated_as_plan_and_warns_once(caplog):
    with patch.dict("os.environ", {ROUTE_ENV_VAR: "foo"}):
        with caplog.at_level(logging.WARNING, logger=_ROUTE_LOG):
            assert signal_execution_route() == "plan"
            assert signal_execution_route() == "plan"

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "foo" in message
    assert ROUTE_ENV_VAR in message
    assert "plan" in message


def test_invalid_route_value_gates_handlers_like_plan():
    with patch.dict("os.environ", {ROUTE_ENV_VAR: "foo"}):
        conn = MagicMock()
        with patch(
            "tradepulse_runtime.execution_engine.signal_flow.db"
        ) as mock_db, patch(
            "tradepulse_runtime.execution_engine.signal_flow.risk_api"
        ) as mock_risk:
            handle_signal(conn, _signal())
            handle_book_signal(conn, _book_signal())
            assert drain_signals(conn) == 0
            assert drain_book_signals(conn) == 0

            assert mock_db.mock_calls == []
            assert mock_risk.mock_calls == []
            assert conn.mock_calls == []


def test_distinct_invalid_values_each_warn_once(caplog):
    with patch.dict("os.environ", {ROUTE_ENV_VAR: "foo"}):
        with caplog.at_level(logging.WARNING, logger=_ROUTE_LOG):
            signal_execution_route()
    with patch.dict("os.environ", {ROUTE_ENV_VAR: "bar"}):
        with caplog.at_level(logging.WARNING, logger=_ROUTE_LOG):
            signal_execution_route()
            signal_execution_route()

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert "foo" in warnings[0].getMessage()
    assert "bar" in warnings[1].getMessage()


# ---------------------------------------------------------------------------
# ⑤ Normalization: case-insensitive, surrounding whitespace stripped


@pytest.mark.parametrize(
    "raw",
    ["LEGACY", " legacy ", "Legacy", "\tlegacy\n"],
)
def test_legacy_values_normalized(raw, monkeypatch):
    monkeypatch.setenv(ROUTE_ENV_VAR, raw)
    assert signal_execution_route() == "legacy"


@pytest.mark.parametrize(
    "raw",
    ["PLAN", " plan ", "Plan", "", "   "],
)
def test_plan_values_normalized_without_warning(raw, monkeypatch, caplog):
    monkeypatch.setenv(ROUTE_ENV_VAR, raw)
    with caplog.at_level(logging.WARNING, logger=_ROUTE_LOG):
        assert signal_execution_route() == "plan"
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]


def test_normalized_legacy_env_enables_ordering(monkeypatch):
    monkeypatch.setenv(ROUTE_ENV_VAR, " LEGACY ")
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db, patch(
        "tradepulse_runtime.execution_engine.signal_flow.risk_api"
    ) as mock_risk:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = {"allowed": True, "checks": []}

        handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_called_once()
